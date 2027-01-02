# teensyrom-rcp

Small command-line tools for reading and writing a TeensyROM+ (TR+) SD card and USB drive, and for controlling the attached C64, over TCP or USB serial. Requires Python 3, standard library only.

They speak the [TeensyROM remote command protocol](https://github.com/SensoriumEmbedded/TeensyROM/blob/main/docs/ControlComms.md) on port 2112.

## Setup

1. On the TR+, open `TeensyROM Settings Menu` and set **Enable TCP Listener** to **On** (under `Config: Startup Options`, type `b`).
2. Tell the tools where the TR+ is. There is **no default host**: every command that talks to the TR+ fails with `No TR_HOST value set or --host specified` unless you give one of:

   | Setting | How | Default |
   |---|---|---|
   | Host | `-H host[:port]` / `--host host[:port]`, or the `TR_HOST` environment variable | none (required) |
   | Port | the `:port` part of `-H`, or the `TR_PORT` environment variable | `2112` |

   `-H` takes precedence over `TR_HOST`. For example:

   ```bash
   export TR_HOST=192.168.1.50      # or your .local name, once, in your shell profile
   ./trls sd:/
   ./trls -H 192.168.1.50:2112 sd:/    # or per command
   ```

   `trpng` works on local files only and needs no host.

   **USB serial instead of TCP:** if the host value starts with `/`, it is taken as a serial device and used in place of TCP (no network or TCP listener needed; just the USB cable to the Teensy). macOS and Linux only; no extra packages.

   ```bash
   export TR_HOST=/dev/cu.usbmodem1101    # macOS; Linux is usually /dev/ttyACM0
   ./trstat
   ```

   Only one program can use the port at a time (close any serial monitor first). `TR_PORT` and `:port` do not apply.

3. Run the scripts from this directory (they are executable), or put the directory on your `PATH`.

```bash
./trls -l sd:/
```

## Paths

Remote paths look like `[drive:]/path/to/file`, where `drive` is `sd` or `usb`. The drive defaults to `sd`. `tr:` (the TR's own built-in menu items) is also accepted by `trrun` only. Paths may be up to 357 bytes.

Numbers for `trpeek` and `trpoke` accept decimal (`1024`, `53280`), hex (`0x400`) or C64-style hex (`$400`). Plain digits are always decimal, so `0400` means 400.

All commands exit 0 on success and 1 on any error, printing a message to stderr.

## Commands

### File access

| Command | Usage | Description |
|---|---|---|
| `trls` | `trls [-l] [drive:]path` | List a directory. Directories first, then files, sorted by name. `-l` adds type and size. Large directories are fetched in pages of 200. |
| `trget` | `trget [-f] [drive:]/file [local]` | Download a file. The local name defaults to the remote file name; `-` writes to stdout. Verifies the 16-bit checksum, writes to `<name>.part` and renames on success. Refuses to overwrite a local file unless `-f`. |
| `trput` | `trput [-f] local... [drive:]/dest` | Upload one or more files (so `trput *.prg usb:` works). A destination ending in `/` (or a bare `usb:`) keeps the local names and is required for several files; `-` as the local file reads stdin (then give a full remote path). Missing folders are created. The TR refuses to write over an existing file ("File already exists"); `-f` deletes the old one first, so the replacement is not atomic. The TR verifies the checksum. |
| `trrm` | `trrm [drive:]/file ...` | Delete one or more files. No undo. Files only; the firmware cannot remove directories. |
| `trcp` | `trcp [drive:]/src [drive:]/dst` | Copy a file on the TR+ itself (no data crosses the network). Both paths must be on the same drive. Creates missing folders and overwrites the destination. A destination ending in `/` keeps the name. |
| `trmv` | `trmv [drive:]/src [drive:]/dst` | Move or rename a file: copy on the TR+, confirm the copy's size, then delete the source. Same rules as `trcp`. Refuses to move a file onto itself. Not atomic, so an interrupted move can leave the file in both places. |

Examples:

```bash
./trls -l sd:/Demos
./trget "sd:/Demos/2 of 5 Swirler.prg"
./trput game.prg sd:/Games/
./trput *.prg usb:
cat notes.txt | ./trput - sd:/notes.txt
./trcp sd:/Games/game.prg sd:/Backup/
./trmv sd:/Games/game.prg sd:/Games/old/game.prg
./trrm sd:/Games/old/game.prg
```

### Machine control

| Command | Usage | Description |
|---|---|---|
| `trrun` | `trrun [drive:]/file` | Launch a PRG, CRT, SID, etc. on the C64. The drive may be `sd`, `usb` or `tr` (a built-in menu item, e.g. `trrun tr:/Games/name`). For `.sid` files it waits up to 3 s for the TR's SID header verdict, prints `SID header ok`, and fails if the header is bad. |
| `trreset` | `trreset [-w]` | Reset the C64 and return to the TR menu. `-w` waits (up to 60 s) until the menu reports `Boot: complete`; this needs firmware that sends that line. |
| `trstat` | `trstat` | Print firmware version, build date and Teensy clock/temperature, plus machine type and boot state on firmware that reports them, and whether the TR is running its `full` or `minimal` firmware (minimal answers only a few commands). |
| `trpause` | `trpause [-r]` | Freeze the C64 via DMA. `-r` resumes it. |
| `trsid` | `trsid pause` / `song N` / `speed [--log] PCT` / `mute [voice ...]` | Control the SID that is playing at the TR menu. `pause` toggles pause/resume. `song N` selects sub-song N (1-based). `speed PCT` sets playback speed as a percent change from normal (-68 to just under 128; `0` is normal); `--log` uses the firmware's log scale instead (-127 to 99; +50 is double speed, -100 half speed). `mute 1 3` mutes those voices (1-3) and unmutes the rest; `mute` with no voices unmutes all. The TR refuses with a bare failure when no SID is playing. Put `-H` before the subcommand. |
| `trcolor` | `trcolor element color` | Set a color in the TR menu UI: element is `background border banner time option sources names`, color is a name (`black white red cyan purple green blue yellow orange brown ltred dkgrey grey ltgreen ltblue ltgrey`) or 0-15. Saved in the TR's EEPROM, so it is permanent; reset the menu to see it. |

### C64 memory (TR+ only)

| Command | Usage | Description |
|---|---|---|
| `trpeek` | `trpeek [-o file] addr [len]` | Read C64 memory by DMA. Length defaults to 256. Prints a hex dump; `-o file` writes raw bytes instead (`-` for stdout). |
| `trpoke` | `trpoke addr byte [byte ...]` or `trpoke -f file addr` | Write bytes, or a file (`-` for stdin), into C64 memory by DMA. |
| `trspans` | `trspans [-s slice] [-g gap] span...` | Write up to 64 memory regions in one DMA job (TR+ only). A span is `ADDR:FILE` or `ADDR=b1,b2,...`. Each DMA moves at most `-s` bytes (0 = whole span, max 255) and the C64 runs for `-g` microseconds (0-255) between slices, so interrupt-driven code isn't starved; smaller slices and longer gaps are gentler but slower. Limits: 64 KiB total, 1024 slices, nothing in `$DE00`-`$DFFF`. Refused while REU emulation runs or the C64 is paused. Needs span-capable firmware (older firmware answers `Unk cmd`). |
| `trscreendump` | `trscreendump [-a [-b]] [-c auto\|upper\|lower] [-w auto\|40\|80]` | Print the text screen (40x25, or a C128's 80 columns, see below) as ASCII, one line per row with trailing spaces trimmed. Fails if the VIC is in bitmap mode (`$D011`). Finds the screen address from the VIC bank (`$DD00`) and screen pointer (`$D018`). Reverse video is shown as normal text, graphics characters become `#`, and `£`/arrows become `[ \ ] ^ _`. `-c` picks the letter set; the default `auto` reads `$D018`. Refuses a screen located under I/O (`$D000`-`$DFFF`). `-a` adds color as 24-bit ANSI escapes in the C64 palette: foreground from color RAM (`$D800`), background from `$D021`, reverse-video cells swapped; `-b` omits the background. The border and multicolor text mode are not shown. |
| `trscreenshot` | `trscreenshot [-o file] [--png file] [-s n] [-f] [-p]` | Save the C64 bitmap screen as a file. Reads the VIC registers to find the mode and addresses: multicolor bitmap writes a Koala `.kla` (10003 bytes, load address `$6000`), hires bitmap writes an Art Studio `.art` (9002 bytes, load address `$2000`). Fails in text mode (use `trscreendump`) and in extended-color bitmap mode. The file defaults to `screenshot.kla`/`screenshot.art` and is not overwritten without `-f`; `-o -` writes to stdout. `--png file` also writes a PNG of the picture, scaled by `-s` (default 3). `-p` pauses the C64 during the capture. A bitmap or screen under I/O (`$D000`-`$DFFF`) is refused; one overlapping BASIC/KERNAL ROM space gets a warning, because DMA may read the ROM instead of the RAM the VIC sees. FLI, interlace and raster tricks are not captured. On a C128 in 128 mode, see below. |
| `trtype` | `trtype [-r] [-s] [-n] [-m auto\|64\|128] text...` | Type on the C64 or C128 by filling the KERNAL keyboard buffer (`$0277`, count at `$C6`; in 128 mode `$034A` and `$D0`). By default it peeks at the CPU vectors (`$FFFC`) first to see whether a C128 is in 128 mode; `-m 64` or `-m 128` skips that. In 128 mode `{F1}`-`{F8}` arrive as plain key codes, not as the strings BASIC 7 has on those keys. Special keys in braces: `{F1}`-`{F8}`, `{RETURN}`, `{DEL}`, `{INST}`, `{HOME}`, `{CLR}`, `{UP}`, `{DOWN}`, `{LEFT}`, `{RIGHT}`, `{SPACE}`, or a raw PETSCII code such as `{147}`; `{{` and `}}` are literal braces; a newline is Return. `-r` presses Return at the end, `-s` sends upper-case letters shifted (default: all letters as unshifted keys, so `RUN` and `run` both work), `-n` prints the PETSCII codes without sending. Sends 10 keys at a time, waiting for the C64 to consume them. Only works for programs that read keys through the KERNAL. |

```bash
./trscreendump > screen.txt
./trscreendump -a           # colored, for a truecolor terminal
./trscreenshot -p -o pic.kla --png pic.png   # capture a graphics screen
./trtype -r 'load"*",8'     # then {F1}.. for function keys
./trpeek '$0400' 64          # quote $ so the shell doesn't expand it
./trpoke 0xd020 2            # red border
./trpoke -f sprite.bin 0x2000
```

Ranges must fit within `$0000`-`$FFFF`. Writes are sent in 4 KB chunks; reads in 256-byte chunks. The TR+ occasionally fails to answer a read, so `trpeek` and `trscreendump` retry a timed-out chunk on a new connection (up to 4 attempts).

### C128 in 128 mode (TR+ only)

The tools see for themselves whether a C128 is in 128 mode, from the CPU vectors at `$FFFC`. `trtype` then fills the C128's keyboard buffer, and `trscreendump` shows the screen the KERNAL prints to (bit 7 of `$D7`): 40 or 80 columns. `-w 40` or `-w 80` picks one.

The 80-column chip has memory of its own that DMA can't reach. So [c128.py](c128.py) puts a small routine in front of the KERNAL's interrupt routine, which copies the screen to RAM in pieces of 250 bytes, one per interrupt (about 0.6 s for a screen with its colors), and then takes it out again. It uses `$0B00`-`$0DFF` (tape and RS-232 buffers) and puts back what was there. Limits:

- The program has to keep the KERNAL's interrupt running and use BASIC or the KERNAL's ROM now and then. Otherwise the tool gives up after 2 seconds and changes nothing.
- A program with code of its own in `$0B00`-`$0DFF` can crash.
- In `FAST` mode (2 MHz) the C128 can crash while `trmon` runs. `trtype`'s few bytes seem to do no harm. Type `SLOW` first, or connect through something that answers [ReadScreen](#readscreen).
- The 80-column bitmap mode (GEOS, for example) can only be had through [ReadScreen](#readscreen).

`trscreenshot` takes the 40-column picture in 128 mode, whichever screen the text goes to. With `GRAPHIC 2` and `4` that includes the part behind the text. Colors of BASIC's multicolor pictures are in a color RAM that only the CPU can select, so the same routine copies them. `-p` is refused, because a C128 whose CPU is held can lose RAM contents.

DMA sees what the C128's MMU shows the running program, and BASIC 7 often leaves ROM in the place of the chips at `$D000`. `trscreendump`, `trscreenshot` and `trmon` wait for a moment when the chips are there; `trpeek` doesn't.

### ReadScreen

Whatever answers at `TR_HOST` may know what is on the screen without reading the C64's memory: a computer that shares the TR's port between programs, for example, and also follows the C64's bus. The tools don't need to be told. `trmon`, `trscreendump` and `trscreenshot` ask for the screen with one command, and `trtype` looks the same way whether the keys have been read. The TR+ itself doesn't know the command and answers `Unk cmd`, and then the tools read the memory as described above. A copy doesn't halt the CPU, works in `FAST` mode, and also has 80-column bitmaps and screens under ROM or the chips. Keys are still written by DMA.

If there is no copy any more while `trmon` runs, it says so and waits, and doesn't go back to reading the memory. What a copy has wrong, for example after a byte was missed on the bus, stays wrong until the C64 writes it again. For a C128's 40 columns it has only one of the two color RAMs, so colors of BASIC's multicolor pictures can differ.

The command, on the same connection as the TR's others:

1. Send `0x64F4`, and get AckToken. Anything else means that the command isn't known.
2. Send one byte: 40 or 80 for that screen of a C128, 0 for the one it prints to.
3. Get AckToken, the length (4 bytes, low byte first) and the data; or FailToken and a line of text if there is no copy now.

The data (16-bit numbers low byte first):

| Bytes | Content |
|---|---|
| 4 | `SCR1` |
| 1 | Flags: 1 C128 in 128 mode, 2 it prints to the 80 columns, 4 the CPU is at 2 MHz, 8 the 80-column chip follows and not the VIC |
| 1 | 0 |
| 2 | Milliseconds since something came from the bus |
| 1024 | RAM `$0000`-`$03FF` |
| 64, 2, 16384, 1024 | Without flag 8: the VIC's registers as written, the address of its bank, the RAM of that bank, and color RAM |
| 64, 16384 or 65536 | With flag 8: the 80-column chip's registers, and its memory |

### Live monitor (TR+ only)

`trmon [-t SECONDS] [-d SECONDS] [-b] [-s] [--hb N] [--vb N] [-g] [-S N] [--no-image] [-c auto|upper|lower] [-w auto|40|80]` shows the C64's 40x25 text screen live in your terminal and passes your keystrokes through to the C64. It redraws the screen as `trscreendump -a` does (truecolor, so use a terminal that supports it), then waits up to `-t` seconds (default 0.5) for a key. A key is typed on the C64 as `trtype` would, and the screen is redrawn at once; on timeout it is just redrawn. It needs a real terminal on stdin.

| Key | Effect |
|---|---|
| Letters, digits, punctuation | Typed on the C64 (`-s` sends upper-case letters shifted) |
| Arrows | Cursor keys |
| Home, End | HOME, CLR |
| Delete, Backspace | DEL |
| Insert | INST |
| Return | RETURN |
| F1-F8 | C64 function keys |
| Ctrl-C | Breaks a running BASIC program, as RUN/STOP would: it briefly points the KERNAL STOP vector at a stub that reports the key as held |
| Ctrl-R | Resets the C64, as `trreset` does, and reconnects |
| Ctrl-J | Sends RETURN, drops the TCP connection at once, waits `-d` seconds (default 1), then reconnects. Meant for launching a PRG from the TR menu, which the TR+ may not do while a client is connected. Most terminals send Ctrl-Return as Ctrl-J (LF), so use Ctrl-J if Ctrl-Return does nothing |
| Ctrl-\, then a key | Like Ctrl-Return, but sends that key instead of RETURN, then drops the connection, waits `-d` seconds and reconnects. Any key `trmon` can send works, including letters, arrows and F1-F8. A key that can't be mapped cancels it |
| Ctrl-] | Quit |

`-d SECONDS` sets how long Ctrl-Return stays disconnected (default 1). Launching CCGMS worked at 0.25 s but not at 0 or 0.1 s, so 1 s leaves some margin.

Options: `-b` omits the background color, `--hb N` and `--vb N` add N border columns or rows around the screen in the border color (`$D020`), `-g` shows every character as its C64 Pro Mono glyph (needs that font in your terminal), and `-c` forces the upper or lower character set instead of reading it from the VIC.

In hires or multicolor bitmap mode, `trmon` captures the screen as `trscreenshot` does and shows it as a picture using the iTerm2 inline-image escape (`OSC 1337;File=`, supported by iTerm2, WezTerm and some others; under tmux it needs passthrough). The picture is scaled to fit the terminal window and redrawn only when it changes; `--hb`/`--vb` add the border around it, `-S N` sets the PNG pixel scale (default 3), and `--no-image` turns this off. When the C64 returns to text mode, the text screen comes back. If the screen can't be shown (the screen or bitmap sits under I/O, extended-color bitmap mode, or `--no-image`), `trmon` displays the reason in place of the screen and keeps going. After a bad reply or a reset it reconnects on its own. Keyboard input uses the KERNAL keyboard buffer, so it only works while the C64 is running something that reads the keyboard through the KERNAL.

On a C128 in 128 mode, `trmon` follows the screen the KERNAL prints to, 40 or 80 columns (or the one picked with `-w`), and Ctrl-C breaks BASIC 7 programs too. Reading the 80 columns takes about 0.6 s and up to a third of the C128's time while it lasts, so give a longer `-t` if a program has to run at full speed.

**Warning:** `trmon` doesn't play well with the TR+ launching programs, possibly because the necessary PEEKs steal too many cycles. Exit `trmon` and use `trrun` instead, or try `Ctrl-J` or `Ctrl-\ <key>` with the `-d` option as noted above.

### Utilities

| Command | Usage | Description |
|---|---|---|
| `trpng` | `trpng [-s n] [-f] file [out.png]` | Convert a Koala `.kla` or Art Studio `.art` file to a PNG (default scale 3, so 960x600), using the Pepto C64 palette. Format is taken from the extension, load address or size; works with or without the 2-byte load address. Runs locally and needs no TR+. |

```bash
./trpng pic.kla             # output goes to pic.png
./trpng pic.art mypic.png
```

## Library

[c64img.py](c64img.py) decodes Koala/Art files and writes PNGs (standard library only).

[c128.py](c128.py) reads the C128's chips and its 80-column screen. [screencopy.py](screencopy.py) gets the screen with [ReadScreen](#readscreen).

[trlib.py](trlib.py) holds the protocol client (`TR` class, over TCP or, for a host that is a `/dev/...` path, USB serial: `list_dir`, `list_all`, `get_file`, `put_file`, `delete_file`, `copy_file`, `launch`, `reset`, `version`, `pause`, `read_mem`, `write_mem`) and is easy to reuse from your own scripts:

```python
from trlib import TR
with TR() as tr:
    for e in tr.list_all("sd", "/"):
        print(e["type"], e["name"])
```

## Notes and limitations

- **Busy TR:** most file commands only work while the TR is idle at its menu; otherwise the TR answers `Busy!`. A reset clears this. While the ASID Player runs, TCP does not answer at all.
- **After errors:** the TR may be briefly unresponsive after a failed command, so the next call can time out once. Retrying works.
- **Directories:** the protocol has no make-directory, remove-directory or rename command. Folders are created as a side effect of `trput`, `trcp` and `trmv`, and cannot be removed remotely.
- **Protocol doc gaps:** `trcp` sends a storage-type byte before the paths that the protocol document omits; this was taken from the firmware source.
- **Not implemented:** only the deprecated JSON directory listing (`0x64DD`); everything else in the protocol has a command (ping and debug are left out on purpose).
- **Status:** developed against a TR+ on firmware v0.8. Verified on the real device: `trls`, `trget`, `trput`, `trrm`, `trcp`, `trmv` (SD card and USB drive), `trstat`, `trpeek`, `trpoke`, `trpause`, `trtype` (F3), `trscreendump`. `trspans` was tried and firmware v0.8 does not have the span command (it answers `Unk cmd: 0x64fc`, which `trspans` reports as "firmware doesn't support span writes"); its encoding was checked only against a mock, so it needs newer firmware to be proven. Also checked only against mocks: `trsid`, `trcolor`, `trscreenshot` graphics modes, and the `trrun` handshake and SID verdict. The 128 mode support works with 40 columns on a real C128; reading the 80 columns was fixed after a first try there, and the fix was checked only on an emulated one (VICE) so far. Not tried: `trreset`, and a real launch with `trrun`. `trls tr:/` was tried and stalls (see above); after it and a launch of a nonexistent `tr:` item, the test TR+ stopped answering reads of more than about 200 bytes until it was power-cycled, so avoid both on a machine you care about.

## License

[Apache-2.0](LICENSE)
