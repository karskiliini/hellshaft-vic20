#!/usr/bin/env python3
"""Minimal client for the VICE binary monitor (API v2), adapted for xvic (VIC-20).

Adapted from firmware-avr/sim/vice_bin.py (written for x64sc) and trimmed to what the HELLSHAFT
probes need: start xvic headless on a PRG (autostart), read/write memory, registers, joystick
port, screen dump to PNG.  Every emulator run is started under `timeout -k 5 <seconds>`.
"""
import os, socket, struct, subprocess, sys, time, zlib

R_A, R_X, R_Y, R_PC, R_SP, R_FL = 0, 1, 2, 3, 4, 5


def free_port():
    ls = socket.socket()
    ls.bind(("127.0.0.1", 0))
    p = ls.getsockname()[1]
    ls.close()
    return p


def load_labels(path):
    """xa -l label file -> {name: address}"""
    d = {}
    for line in open(path):
        p = [x.strip() for x in line.split(",")]
        if len(p) >= 2:
            try:
                d[p[0]] = int(p[1], 0)
            except ValueError:
                pass
    return d


class Xvic:
    START_TRIES = 4             # starting the emulator and opening the monitor connection is retried this often

    def __init__(self, prg=None, seconds=120, model=None, extra=(), log="xvic.out", warp=True):
        """Start xvic and connect to its binary monitor. The start-up is the only part that is retried: the port that
        free_port() found can be taken by another process before xvic binds it, and a second emulator starting at the
        same time (two test runs, two reviewers) can make the monitor connection drop during the first commands
        (ConnectionResetError). Each failed attempt kills its emulator, waits a little longer and uses a new port."""
        last = None
        for attempt in range(self.START_TRIES):
            try:
                self._start(prg, seconds, model, extra, log, warp)
                return
            except (OSError, EOFError, RuntimeError) as e:       # (ConnectionResetError, timeouts and a refused connection are OSErrors)
                last = e
                self.close()
                time.sleep(0.5 * (attempt + 1))
        raise RuntimeError("xvic did not start after %d tries: %r" % (self.START_TRIES, last))

    def _start(self, prg, seconds, model, extra, log, warp):
        self.port = free_port()
        cmd = ["timeout", "-k", "5", str(seconds), "xvic", "-console", "-default", "-sounddev", "dump",
               "-soundarg", "/dev/null",
               # control port 1 = "Joyport I/O simulation": the binary monitor joyport command then sets the
               # raw pin levels (set bit = released), so the game's real joystick read routine is exercised
               "-controlport1device", "37"]
        if model:
            cmd += ["-model", model]            # before -memory - a model change resets the memory expansion
        cmd += ["-memory", "all", "-binarymonitor", "-binarymonitoraddress", "ip4://127.0.0.1:%d" % self.port]
        if warp:
            cmd.append("-warp")
        cmd += list(extra)
        if prg:
            cmd.append(os.path.abspath(prg))
        self.p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=open(log, "w"), stderr=subprocess.STDOUT)
        self.s = None
        for _ in range(300):
            try:
                self.s = socket.create_connection(("127.0.0.1", self.port))
                break
            except OSError:
                time.sleep(0.05)
        if self.s is None:
            raise RuntimeError("cannot connect to the VICE monitor (see %s)" % log)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.s.settimeout(60)
        self.rid = 0
        self.buf = b""
        self.regs = {}
        self.stops = 0          # stopped events seen but not consumed yet
        self.joy_pins(0)        # all joystick pins released before the game runs
        self.resume()           # the monitor connection stops the machine; let it run

    # ---- transport -------------------------------------------------------
    def _need(self, n):
        while len(self.buf) < n:
            c = self.s.recv(1 << 16)
            if not c:
                raise EOFError("VICE closed the monitor connection")
            self.buf += c

    def recv(self):
        self._need(12)
        _, _, ln, typ, err, rq = struct.unpack("<BBIBBI", self.buf[:12])
        self._need(12 + ln)
        body = self.buf[12:12 + ln]
        self.buf = self.buf[12 + ln:]
        return typ, err, rq, body

    def send(self, cmd, body=b""):
        self.rid += 1
        self.s.sendall(struct.pack("<BBIIB", 2, 2, len(body), self.rid, cmd) + body)
        return self.rid

    def call(self, cmd, body=b""):
        r = self.send(cmd, body)
        while True:
            t, e, q, b = self.recv()
            if q == r:
                return t, e, b
            if t == 0x31:
                self.regs = self._parse_regs(b)
            elif t == 0x62:
                self.stops += 1

    @staticmethod
    def _parse_regs(b):
        n = struct.unpack("<H", b[:2])[0]
        o, d = 2, {}
        for _ in range(n):
            sz = b[o]
            d[b[o + 1]] = struct.unpack("<H", b[o + 2:o + 4])[0]
            o += 1 + sz
        return d

    # ---- commands --------------------------------------------------------
    def mem(self, start, end, resume=True):
        t, e, b = self.call(0x01, struct.pack("<BHHBH", 0, start, end, 0, 0))
        if resume:
            self.resume()       # a monitor command leaves the machine stopped
        n = struct.unpack("<H", b[:2])[0]
        return b[2:2 + n]

    def peek(self, addr):
        return self.mem(addr, addr)[0]

    def poke(self, addr, data, resume=True):
        if isinstance(data, int):
            data = bytes([data])
        self.call(0x02, struct.pack("<BHHBH", 0, addr, addr + len(data) - 1, 0, 0) + bytes(data))
        if resume:
            self.resume()

    def get_regs(self):
        t, e, b = self.call(0x31, b"\x00")
        self.regs = self._parse_regs(b)
        self.resume()
        return self.regs

    def set_regs(self, **regs):
        """set CPU registers while the machine is stopped (names: A X Y PC SP FL); no resume"""
        ids = {"A": R_A, "X": R_X, "Y": R_Y, "PC": R_PC, "SP": R_SP, "FL": R_FL}
        body = struct.pack("<BH", 0, len(regs))
        for k, v in regs.items():
            body += struct.pack("<BBH", 3, ids[k], v)
        t, e, b = self.call(0x32, body)
        if e:
            raise RuntimeError("register set failed (error %d)" % e)
        self.regs = self._parse_regs(b)

    def joyport(self, port, value):
        """raw value of the joyport I/O simulation device (port 0 = the VIC-20 control port)"""
        self.call(0xa2, struct.pack("<HH", port, value))
        self.resume()

    def joy_pins(self, pressed):
        """press joystick directions: bits 1 up, 2 down, 4 left, 8 right, 16 fire (0 = nothing pressed).
        The simulated pins are active low, so the value is inverted. Does not resume the machine."""
        t, e, b = self.call(0xa2, struct.pack("<HH", 0, (~pressed) & 0x1f))
        if e:
            raise RuntimeError("joyport command failed (error %d)" % e)

    def checkpoint(self, addr):
        """execute checkpoint (stop when hit) at addr; returns its number"""
        for body in (struct.pack("<HHBBBBB", addr, addr, 1, 1, 4, 0, 0), struct.pack("<HHBBBB", addr, addr, 1, 1, 4, 0)):
            t, e, b = self.call(0x12, body)
            if not e:
                return struct.unpack("<I", b[:4])[0]
        raise RuntimeError("cannot set a checkpoint")

    def wait_stop(self, timeout=20):
        """wait for a stopped event (checkpoint hit, JAM...); returns the PC"""
        t0 = time.time()
        self.s.settimeout(timeout)
        try:
            while self.stops == 0:
                t, e, q, b = self.recv()
                if t == 0x62:
                    self.stops += 1
                elif t == 0x31:
                    self.regs = self._parse_regs(b)
        except socket.timeout:
            return None
        finally:
            self.s.settimeout(60)
        self.stops -= 1
        return self.get_regs_stopped().get(R_PC)

    def get_regs_stopped(self):
        """registers while the machine is stopped (no resume)"""
        t, e, b = self.call(0x31, b"\x00")
        self.regs = self._parse_regs(b)
        return self.regs

    def resume(self):
        self.call(0xaa)

    def display(self):
        """-> (width, height, RGBA bytes) of the emulated screen, or None"""
        t, e, b = self.call(0x84, struct.pack("<BB", 1, 2))
        if e or len(b) < 21:
            return None
        info = struct.unpack("<I", b[:4])[0]
        dw, dh, xo, yo, iw, ih, bpp = struct.unpack("<HHHHHHB", b[4:17])
        n = struct.unpack("<I", b[17:21])[0]
        return dw, dh, b[21:21 + n], bpp

    def close(self):
        s, p = getattr(self, "s", None), getattr(self, "p", None)
        if s is not None:
            try:
                s.close()
            except Exception:
                pass
        if p is not None:
            try:
                p.terminate()
                p.wait(10)
            except Exception:
                p.kill()


def write_png(path, w, h, rgba):
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\x00" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


# VIC-20 PAL-ish palette for the rendering from memory
PALETTE = [(0, 0, 0), (255, 255, 255), (170, 40, 40), (90, 220, 220), (170, 70, 190), (60, 190, 60),
           (50, 50, 200), (230, 230, 80)]


def render_screen(vm, chargen="/opt/homebrew/share/vice/VIC20/chargen-901460-03.bin", scale=3):
    """Draw the 22x23 text screen from RAM like the VIC would (hires characters; codes <128 from $1C00,
    codes >=128 from the ROM set). Returns (w, h, rgba)."""
    scr = vm.mem(0x1000, 0x1000 + 22 * 23 - 1, resume=False)     # the machine stays stopped between the
    col = vm.mem(0x9400, 0x9400 + 22 * 23 - 1, resume=False)     # three reads, so the picture is coherent
    ram = vm.mem(0x1c00, 0x1fff)
    rom = open(chargen, "rb").read()
    W, H = 22 * 8, 23 * 8
    px = bytearray(W * H * 4)
    for r in range(23):
        for c in range(22):
            code = scr[r * 22 + c]
            fg = PALETTE[col[r * 22 + c] & 7]
            glyph = ram[code * 8:code * 8 + 8] if code < 128 else rom[(code - 128) * 8:(code - 128) * 8 + 8]
            for y in range(8):
                for x in range(8):
                    on = glyph[y] & (0x80 >> x)
                    o = ((r * 8 + y) * W + c * 8 + x) * 4
                    px[o:o + 4] = bytes(fg + (255,)) if on else b"\x00\x00\x00\xff"
    if scale > 1:
        big = bytearray()
        for y in range(H):
            row = b"".join(bytes(px[(y * W + x) * 4:(y * W + x) * 4 + 4]) * scale for x in range(W))
            big += row * scale
        return W * scale, H * scale, bytes(big)
    return W, H, bytes(px)
