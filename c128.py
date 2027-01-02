"""Read a C128 in 128 mode through the TeensyROM+ (stdlib only): its chips, and its 80-column screen.

DMA sees what the MMU shows the running program, and BASIC 7 often leaves the character ROM at $D000, even while it
waits for a key. Only the KERNAL's interrupt has the chips there in any case. read_io() waits for that.

The VDC (the 80-column chip) has 16 or 64 KB of memory of its own that no DMA reaches: a program selects one of its
registers at $D600, waits until the chip is ready, and then uses $D601. Doing that by DMA would change the selected
register under a program that is doing the same. So the C128 does it: a small routine (STUB) is put in front of the
KERNAL's interrupt routine, and copies a piece of that memory to RAM, where a DMA can fetch it.

It only does so when the interrupt came while BASIC or the KERNAL's ROM was running, outside of the screen editor (or
while that waits for a key), because those are never halfway through with the VDC. It puts back the VDC's address
registers, and read_screen() puts back the interrupt vector and the RAM it used ($0B00-$0DFF, the tape and RS-232
buffers). A program that has its own code there can crash.
"""
import sys
import time
from collections import namedtuple

from trlib import TR, TRError

COLUMNS_FLAG = 0x00D7  # the KERNAL's: bit 7 set when it prints to the 80-column screen
IRQ_VECTOR = 0x0314
MMU_CONFIG = 0xFF00  # bit 0 clear: the chips are at $D000
GRAPHM = 0x00D8  # the KERNAL's: bit 5 bitmap, 6 split screen, 7 multicolor
VM1 = 0x0A2C  # what it puts in $D018 for text, and after that for a bitmap
STUB_PAGE = 0x0B00  # the stub starts in this page, at the same low byte as the routine it goes in front of
BUFFER = 0x0D00  # a byte that says which request was done, then the data
CHUNK = 250
REPLY = 1 + CHUNK + 3  # after the data: the VDC's address after reading it, and the first byte inverted
TRIES = 12
REGISTERS = 37
READ_MEMORY, READ_REGISTERS, READ_COLORS = range(3)

# The source, for the xa assembler with * = $0B65 (b is the start):
#   entry  lda req:bne check
#   out    jmp old
#   check  tsx:lda $0101,x:and #$3e:bne out          ; the MMU setting: not BASIC and the KERNAL
#          lda $0107,x:cmp #$40:bcc out              ; the interrupted address: in RAM
#          and #$f0:cmp #$c0:bne go                  ; not in the screen editor
#          lda $0107,x:cmp #>idle:bne out
#          lda $0106,x:cmp #<idle:bcc out:cmp #<idle+6:bcs out
#   go     ldx kind:beq memory
#          dex:bne colors
#   regs   jsr get:sta buf,x:inx:cpx #37:bne regs:beq ready
#   memory ldx #19:jsr get:pha:dex:jsr get:pha       ; keep the VDC's address, and set ours. Low byte last, because
#          lda addrhi:jsr put:inx:lda addrlo:jsr put ; writing that one makes the chip fetch the first byte
#          ldx #31:stx $d600:ldy #0
#   next   bit $d600:bpl next:lda $d601:sta buf,y:iny:cpy #250:bne next
#          ldx #18:jsr get:sta buf+250:inx:jsr get:sta buf+251    ; where the chip is now, for _ask() to check
#          ldx #18:pla:jsr put:inx:pla:jsr put
#   ready  lda req:eor #$ff:sta buf+252:eor #$ff:ldx #0:stx req:sta done:jmp out  ; done last, the next request can come right after it
#   colors lda addrlo:sta cnext+1:lda addrhi:sta cnext+2
#          lda $01:pha:and #$fe:sta $01:ldy #0       ; the bitmap's color RAM, not the text's
#   cnext  lda $d800,y:sta buf,y:iny:cpy #250:bne cnext
#          pla:sta $01:jmp ready
#   get    stx $d600
#   get1   bit $d600:bpl get1:lda $d601:rts
#   put    stx $d600
#   put1   bit $d600:bpl put1:sta $d601:rts
#   kind   .byt 0
#   addrhi .byt 0
#   addrlo .byt 0
#   req    .byt 0
STUB = bytes.fromhex(
    "ad e3 0b d0 03 4c 65 fa ba bd 01 01 29 3e d0 f5"
    "bd 07 01 c9 40 90 ee 29 f0 c9 c0 d0 12 bd 07 01"
    "c9 c2 d0 e1 bd 06 01 c9 5e 90 da c9 64 b0 d6 ae"
    "e0 0b f0 10 ca d0 6b 20 c8 0b 9d 01 0d e8 e0 25"
    "d0 f5 f0 49 a2 13 20 c8 0b 48 ca 20 c8 0b 48 ad"
    "e1 0b 20 d4 0b e8 ad e2 0b 20 d4 0b a2 1f 8e 00"
    "d6 a0 00 2c 00 d6 10 fb ad 01 d6 99 01 0d c8 c0"
    "fa d0 f0 a2 12 20 c8 0b 8d fb 0d e8 20 c8 0b 8d"
    "fc 0d a2 12 68 20 d4 0b e8 68 20 d4 0b ad e3 0b"
    "49 ff 8d fd 0d 49 ff a2 00 8e e3 0b 8d 00 0d 4c"
    "05 0b ad e2 0b 8d b8 0b ad e1 0b 8d b9 0b a5 01"
    "48 29 fe 85 01 a0 00 b9 00 d8 99 01 0d c8 c0 fa"
    "d0 f5 68 85 01 4c 8d 0b 8e 00 d6 2c 00 d6 10 fb"
    "ad 01 d6 60 8e 00 d6 2c 00 d6 10 fb 8d 01 d6 60"
    "00 00 00 00")
STUB_BASE = 0x0B00  # what it was assembled for, and where it has addresses inside itself
RELOCATE = (1, 48, 56, 71, 76, 80, 83, 87, 90, 118, 125, 134, 139, 142, 154, 160, 163, 166, 169, 172, 198)
OLD, IDLE_HI, IDLE_LO, IDLE_END = 6, 33, 40, 44  # where to put these in it
REQUEST = len(STUB) - 4  # kind, address (high byte first), request number
IDLE_LOOP = bytes([0xA5, 0xD0, 0x05, 0xD1, 0xF0, 0xFA])  # LDA $D0 / ORA $D1 / BEQ: the editor waits for a key

# What went wrong and was read again, for whoever looks for the cause: bytes that the chip skipped, and ones lost in DMA
retries = {"chip": 0, "dma": 0}

Screen = namedtuple("Screen", "cols rows codes attrs background reverse")

# The chip's colors (RGBI, as on a Commodore 1902 monitor, with brown for dark yellow)
PALETTE = [
    (0x00, 0x00, 0x00), (0x55, 0x55, 0x55), (0x00, 0x00, 0xAA), (0x55, 0x55, 0xFF),
    (0x00, 0xAA, 0x00), (0x55, 0xFF, 0x55), (0x00, 0xAA, 0xAA), (0x55, 0xFF, 0xFF),
    (0xAA, 0x00, 0x00), (0xFF, 0x55, 0x55), (0xAA, 0x00, 0xAA), (0xFF, 0x55, 0xFF),
    (0xAA, 0x55, 0x00), (0xFF, 0xFF, 0x55), (0xAA, 0xAA, 0xAA), (0xFF, 0xFF, 0xFF),
]


class C128Error(TRError):
    """The program running doesn't let us read this now; the connection itself is fine."""


def uses_80_columns(tr, columns="auto"):
    """Which screen to show: columns is '40', '80', or 'auto' for the one the KERNAL prints to."""
    if columns == "40":
        return False
    if tr.sees_ram and tr.c128_mode:  # a copy, which has the one it was asked for
        return tr.vdc is not None
    if not tr.is_c128():
        if columns == "80":
            raise C128Error("this isn't a C128 in 128 mode, so there is no 80-column screen")
        return False
    return columns == "80" or bool(tr.read_mem(COLUMNS_FLAG, 1)[0] & 0x80)


def read_io(tr, addr, n, timeout=2.0):
    """Read from the chips ($D000-$DFFF) in 128 mode, at a moment when they are there and not RAM or ROM."""
    out, deadline = b"", time.time() + timeout
    while len(out) < n:
        before = tr.read_mem(MMU_CONFIG, 1)[0]
        part = tr.read_mem(addr + len(out), min(256, n - len(out)))
        if not (before | tr.read_mem(MMU_CONFIG, 1)[0]) & 0x01:
            out += part
        elif time.time() > deadline:
            raise C128Error("can't read the C128's chips: the program running has RAM or ROM in their place")
    return out


def read_vic(tr, prefer="text"):
    """The VIC's registers $D000-$D021 in 128 mode, as bytes.

    On a split screen (GRAPHIC 2 and 4) the KERNAL changes them twice per frame: prefer says which part's to give,
    'text' or 'bitmap'.
    """
    regs = bytearray(b"\xff" * 0x22)
    for _ in range(3):  # wrong bits in DMA reads of the VIC are always set ones: see TR.read_vic
        regs = bytearray(a & b for a, b in zip(regs, read_io(tr, 0xD000, len(regs))))
    graphm = tr.read_mem(GRAPHM, 1)[0]
    if graphm != 0xFF and graphm & 0x40:  # $FF: the program does without the KERNAL's help
        text, bitmap = tr.read_mem(VM1, 2)
        regs[0x11] &= ~0x20
        regs[0x16] &= ~0x10
        regs[0x18] = text
        if prefer == "bitmap":
            regs[0x11] |= graphm & 0x20
            regs[0x16] |= (graphm & 0x80) >> 3
            regs[0x18] = bitmap
    return bytes(regs)


def _make_stub(old, idle):
    base = STUB_PAGE | (old & 0xFF)
    code = bytearray(STUB)
    for at in RELOCATE:
        addr = (code[at] | code[at + 1] << 8) - STUB_BASE + base
        code[at], code[at + 1] = addr & 0xFF, addr >> 8
    code[OLD], code[OLD + 1] = old & 0xFF, old >> 8
    code[IDLE_HI], code[IDLE_LO], code[IDLE_END] = idle >> 8, idle & 0xFF, (idle & 0xFF) + len(IDLE_LOOP)
    return base, bytes(code)


class _Reader:
    """Has the C128 copy pieces of the VDC's memory, its registers, or color RAM, while it is entered (with ...)."""

    def __init__(self, tr, timeout, what="the 80-column screen"):
        self.tr, self.timeout, self.what, self.number = tr, timeout, what, 0

    def __enter__(self):
        tr = self.tr
        vector = tr.read_mem(IRQ_VECTOR, 2)
        self.old = vector[0] | vector[1] << 8
        if STUB_PAGE <= self.old < BUFFER + 0x100:
            raise C128Error("the interrupt vector points to where the helper routine has to go")
        editor = tr.read_mem(0xC200, 0x100)
        at = editor.find(IDLE_LOOP)  # its place differs between ROM versions; without it, only wait for other code
        idle = 0xC200 + at if 0 <= at <= 0xF9 - len(IDLE_LOOP) else 0xC200
        self.base, code = _make_stub(self.old, idle)
        self.saved = [(self.base, tr.read_mem(self.base, len(code))), (BUFFER, tr.read_mem(BUFFER, REPLY))]
        tr.write_mem(BUFFER, b"\0")
        tr.write_mem(self.base, code)
        if tr.read_mem(self.base, len(code)) != code:
            self._put_back()
            raise C128Error("the helper routine didn't arrive in the C128's RAM")
        # Only the vector's high byte changes, so an interrupt can't get half of the old and half of the new one
        self.vector = bytes([vector[0], self.base >> 8])
        try:
            tr.write_mem(IRQ_VECTOR + 1, self.vector[1:])
        except BaseException:
            self._restore()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self._restore()
        except TRError:
            self.tr.reconnect()
            self._restore()

    def _restore(self):
        tr = self.tr
        now = tr.read_mem(IRQ_VECTOR, 2)
        if now == self.vector:
            tr.write_mem(IRQ_VECTOR + 1, bytes([self.old >> 8]))
        elif now != bytes([self.old & 0xFF, self.old >> 8]):
            return  # a program has put its own routine there, which may go on to the stub: leave that where it is
        time.sleep(0.05)  # the stub may be running
        self._put_back()

    def _put_back(self):
        for addr, data in self.saved:
            self.tr.write_mem(addr, data)

    def _ask(self, kind, addr, n):
        """Ask for a piece, until it is whole.

        The chip moves on to the next byte whenever $D601 is read, and a CPU that is halted in the middle of that
        (by a DMA, or by the VIC) may read it more than once. Then bytes are missing, and the chip has gone too far.
        """
        last, same = None, 0
        for _ in range(TRIES):
            reply = self._reply(kind, addr)
            if reply is None:
                retries["dma"] += 1
                continue
            went = ((reply[CHUNK] << 8 | reply[CHUNK + 1]) - addr) & 0xFFFF
            # The same wrong distance five times in a row isn't chance: then that's how this chip counts
            same = same + 1 if went == last else 1
            if kind != READ_MEMORY or went == CHUNK or same == 5:
                return reply[:n]
            last = went
            retries["chip"] += 1
        raise C128Error("the 80-column chip's memory can't be read reliably now")

    def _reply(self, kind, addr):
        self.number = self.number % 255 + 1
        request = bytes([kind, addr >> 8, addr & 0xFF, self.number])
        self.tr.write_mem(self.base + REQUEST, request[:3])
        self.tr.write_mem(self.base + REQUEST + 3, request[3:])
        deadline = time.time() + self.timeout
        while True:
            time.sleep(0.008)  # the routine runs once per frame, and every look halts it
            reply = self.tr.read_mem(BUFFER, REPLY)
            if reply[0] == self.number:
                return reply[1:-1] if reply[-1] == self.number ^ 0xFF else None
            if time.time() > deadline:
                raise C128Error(f"can't read {self.what} while this program runs "
                                "(it has to use the KERNAL's interrupt, and BASIC or the KERNAL now and then)")

    def registers(self):
        return self._ask(READ_REGISTERS, 0, REGISTERS)

    def memory(self, addr, n):
        out = b""
        while len(out) < n:
            out += self._ask(READ_MEMORY, (addr + len(out)) & 0xFFFF, CHUNK)
        return out[:n]

    def colors(self):
        return b"".join(self._ask(READ_COLORS, 0xD800 + at, CHUNK) for at in range(0, 1000, CHUNK))


class _Copy:
    """In place of a _Reader, when the chip's registers and memory are here already."""

    def __init__(self, regs, mem):
        self.regs, self.mem = regs, mem

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def registers(self):
        return self.regs

    def memory(self, addr, n):
        size = len(self.mem)
        addr %= size
        return (self.mem[addr:] + self.mem * (n // size + 1))[:n]


def bitmap_rows(regs, mem):
    """The 80-column chip's bitmap as rows of color numbers, or None when it shows text."""
    if not regs[25] & 0x80:
        return None
    vdc = _Copy(regs, mem)
    cols, rows, each, stride = regs[1], regs[6], (regs[9] & 0x1F) + 1, regs[1] + regs[27]
    bits = vdc.memory(regs[12] << 8 | regs[13], stride * rows * each)
    attrs = vdc.memory(regs[20] << 8 | regs[21], stride * rows) if regs[25] & 0x40 else None
    invert = 0xFF if regs[24] & 0x40 else 0
    out = []
    for y in range(rows * each):
        row = []
        for x in range(cols):
            b = bits[y * stride + x] ^ invert
            if attrs:
                on, off = attrs[y // each * stride + x] & 0x0F, attrs[y // each * stride + x] >> 4
            else:
                on, off = regs[26] >> 4, regs[26] & 0x0F
            row += [on if b & m else off for m in (128, 64, 32, 16, 8, 4, 2, 1)]
        out.append(row)
    return out


def read_bitmap_colors(tr, timeout=2.0):
    """The color RAM that BASIC's multicolor pictures use. The C128 has two of them, selected at $01, which is
    inside the CPU: a DMA gets the one the program uses, normally the text's."""
    if tr.sees_ram:  # a copy, which has only one
        return bytes(b & 0x0F for b in tr.read_mem(0xD800, 1000))
    with _Reader(tr, timeout, "the picture's color RAM") as c128:
        return bytes(b & 0x0F for b in c128.colors())


def read_screen(tr, with_attrs=True, timeout=2.0):
    """The 80-column text screen as a Screen: codes and attrs are lists of rows (bytes), one byte per character.

    An attribute has the color in bits 0-3 (RGBI), and bit 4 blink, 5 underline, 6 reverse, 7 the second character
    set (lower/upper case). attrs is None without with_attrs.
    """
    copy = getattr(tr, "vdc", None)  # from screencopy.py
    with _Reader(tr, timeout) if copy is None else _Copy(*copy) as vdc:
        r = vdc.registers()
        if r[25] & 0x80:
            raise C128Error("the 80-column screen is in bitmap mode; not a text screen")
        cols, rows, stride = r[1], r[6], r[1] + r[27]
        if not 1 <= cols <= 132 or not 1 <= rows <= 66:
            raise C128Error(f"the 80-column screen has a strange size: {cols}x{rows}")

        def read(base):
            data = vdc.memory(base, stride * rows)
            return [data[y * stride:y * stride + cols] for y in range(rows)]

        codes = read(r[12] << 8 | r[13])
        attrs = None
        if with_attrs:
            attrs = read(r[20] << 8 | r[21]) if r[25] & 0x40 else [bytes([r[26] >> 4]) * cols] * rows
    return Screen(cols, rows, codes, attrs, r[26] & 0x0F, bool(r[24] & 0x40))


def main():
    """Read the 80-column screen over and over, and say how often a piece had to be read again, and why."""
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    try:
        with TR() as tr:
            start = time.time()
            for _ in range(count):
                scr = read_screen(tr)
            took = (time.time() - start) / count
    except TRError as e:
        print(f"c128: {e}", file=sys.stderr)
        return 1
    print(f"{count} screens of {scr.cols}x{scr.rows}, {took:.2f} s each. Pieces read again: "
          f"{retries['chip']} where the chip skipped bytes, {retries['dma']} damaged on the way to the TR")
    return 0


if __name__ == "__main__":
    sys.exit(main())
