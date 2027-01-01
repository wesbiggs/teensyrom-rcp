"""The screen from a server that keeps a copy of it, without reading the C64's memory (stdlib only).

Reading by DMA halts the CPU, can't reach a C128's 80-column chip, and can crash a C128 at 2 MHz. A computer that
follows the C64's bus knows what is on the screen anyway. This asks it, with GET /screen (see "Screen server" in
README.md for the format), and gives the answer the methods of trlib.TR that the tools read the screen with.
"""
import os
import struct
import urllib.error
import urllib.request

from trlib import TRError, is_serial, split_host

PORT = 6586
STALE = 2000  # ms without news from the C64, after which the copy isn't taken for the screen
OPTION_HELP = ("server with a copy of the screen: host[:port], or none (default: $TR_SCREEN, or else port 6586 of the "
               "TR's host if there is one)")


class CopyError(TRError):
    """There is no usable copy of the screen now."""


class Copy:
    """What a reply holds: the part of trlib.TR that reading the screen takes."""

    sees_ram = True  # also under the chips and the ROMs, as the VIC does

    def __init__(self, data):
        try:
            magic, flags, self.age = struct.unpack_from("<4sBxH", data)
            if magic != b"SCR1":
                raise CopyError("the screen server's answer is in an unknown format")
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
            raise CopyError("the screen server's answer is cut short")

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


class Server:
    def __init__(self, host, port, timeout=3.0):
        self.name, self.timeout = f"{host}:{port}", timeout
        # Never through a proxy: this is a machine on the same network
        self.open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def get(self, columns="auto"):
        """A fresh copy of the screen; columns picks one of a C128's."""
        try:
            with self.open(f"http://{self.name}/screen?columns={columns}", timeout=self.timeout) as reply:
                copy = Copy(reply.read())
        except urllib.error.HTTPError as e:
            raise CopyError("the screen server hasn't heard from the C64 yet" if e.code == 503
                            else f"the screen server answers: {e}") from e
        except OSError as e:
            raise CopyError(f"no answer from the screen server {self.name}: {getattr(e, 'reason', e)}") from e
        if copy.age > STALE:
            raise CopyError("the screen server doesn't hear from the C64")
        return copy


def find(option, host, columns="auto"):
    """The server to use and a first copy from it, or (None, None) to read the C64's memory instead.

    option is the one that was asked for, if any: then it has to work. Otherwise a server on the TR's own host is
    taken if it is there, which is the case when the TR is reached through the computer that follows the bus.
    """
    asked = option or os.environ.get("TR_SCREEN")
    if asked == "none":
        return None, None
    if asked:
        name, port = split_host(asked)
        server = Server(name, int(port or PORT))
        return server, server.get(columns)
    name = split_host(host)[0] or os.environ.get("TR_HOST")
    if not name:
        return None, None
    server = Server("localhost" if is_serial(name) else name, PORT, timeout=1.0)
    try:
        return server, server.get(columns)
    except CopyError:
        return None, None
