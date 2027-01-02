"""The screen as a copy, in one reply, without reading the C64's memory (stdlib only).

Reading by DMA halts the CPU, can't reach a C128's 80-column chip, and can crash a C128 at 2 MHz. Whatever is at the
other end of the connection may know what is on the screen without that, for example by following the C64's bus. The
ReadScreen command asks for it (see "ReadScreen" in README.md); if it isn't known there, the memory is read instead.
view() decides that, and what it returns has the methods of trlib.TR that the tools read the screen with.
"""
import struct

from trlib import ACK, TRError

READ_SCREEN = 0x64F4


class CopyError(TRError):
    """There is no usable copy of the screen now."""


class Copy:
    """What a reply holds: the part of trlib.TR that reading the screen takes."""

    sees_ram = True  # also under the chips and the ROMs, as the VIC does

    def __init__(self, data):
        try:
            magic, flags, self.age = struct.unpack_from("<4sBxH", data)
            if magic != b"SCR1":
                raise CopyError("the copy of the screen is in an unknown format")
            self.c128_mode, self.prints_to_80, self.fast = bool(flags & 1), bool(flags & 2), bool(flags & 4)
            self.low, at = data[8:1032], 1032
            self.vdc = None
            if flags & 8:
                self.vdc = data[at:at + 64], data[at + 64:]
                whole = len(self.vdc[1]) in (0x4000, 0x10000)
            else:
                self.regs, (self.bank,) = data[at:at + 64], struct.unpack_from("<H", data, at + 64)
                self.ram, self.color = data[at + 66:at + 66 + 0x4000], data[at + 66 + 0x4000:]
                whole = len(self.color) == 1024
        except struct.error:
            whole = False
        if not whole:
            raise CopyError("the copy of the screen is cut short")

    def is_c128(self):
        return self.c128_mode

    def read_ram(self, addr, length):
        """RAM, as the VIC sees it."""
        if addr + length <= len(self.low):
            return self.low[addr:addr + length]
        if self.vdc is None and self.bank <= addr and addr + length <= self.bank + 0x4000:
            return self.ram[addr - self.bank:addr - self.bank + length]
        raise CopyError(f"${addr:04x} isn't in the copy of the screen")

    def read_mem(self, addr, length):
        """As the CPU sees it, with the chips in place."""
        if addr == 0xFF00:  # a C128's MMU: the chips are there
            return bytes(length)
        if self.vdc is None:
            if 0xD000 <= addr and addr + length <= 0xD040:
                return self.regs[addr - 0xD000:addr - 0xD000 + length]
            if 0xD800 <= addr and addr + length <= 0xDC00:
                return self.color[addr - 0xD800:addr - 0xD800 + length]
            if addr == 0xDD00 and length == 1:
                return bytes([3 - (self.bank >> 14)])
        return self.read_ram(addr, length)

    def read_vic(self, addr):
        return self.read_mem(addr, 1)[0]


def _ask(tr, columns):
    """The reply to ReadScreen, or None if the command isn't known. CopyError: known, but there is no copy now."""
    tr.sock.sendall(struct.pack(">H", READ_SCREEN))
    (token,) = struct.unpack("<H", tr._recv(2))
    if token != ACK:  # "Unk cmd", or a refusal
        try:
            tr._fail_text()
        finally:
            tr.sock.settimeout(tr.timeout)
        tr.reconnect()  # some close the connection after that
        return None
    tr.sock.sendall(bytes([0 if columns == "auto" else int(columns)]))
    try:
        tr._expect_ack("screen")
    except TRError as e:
        tr.sock.settimeout(tr.timeout)
        raise CopyError(str(e)) from e
    return tr._recv(struct.unpack("<I", tr._recv(4))[0])


def view(tr, columns="auto"):
    """What to read the screen from: a fresh Copy, or tr itself if there is none to be had.

    columns picks one of a C128's screens. After one copy has come over this TR, CopyError is raised when there is
    none: reading the memory instead could crash a C128 in FAST mode that was fine until then.
    """
    if tr.gives_screen is False:
        return tr
    try:
        data = _ask(tr, columns)
    except CopyError:
        if tr.gives_screen:
            raise
        return tr  # it may have one later
    if data is None:
        tr.gives_screen = False
        return tr
    copy = Copy(data)
    tr.gives_screen = True
    return copy
