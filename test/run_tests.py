#!/usr/bin/env python3
"""HELLSHAFT closed-loop test suite (python3 standard library only).

Drives the real build/hellshaft.prg in headless xvic (-console, -warp, -memory all, sound dumped to /dev/null) through the
VICE binary monitor. All addresses come from build/hellshaft.lbl - nothing is hard coded except the VIC-20 hardware map.

The emulator is run STEPPED: an execute checkpoint on the main loop (label ml_go) stops the machine once per logic tick, so
the tests set the inputs, look at the whole state and decide the next tick - a closed loop, deterministic, no wall clock
races. Player 1 is driven through the VICE joyport command (the game's real joystick read routine runs, including the
right direction on VIA 2), player 2 through the p2_override hook (VICE cannot press keys in the matrix; the matrix
positions are checked statically against the KERNAL ROM instead).

Every test prints PASS or FAIL with what it observed; the script exits 0 only if every test passed.
Usage: run_tests.py [test numbers...]   e.g. run_tests.py 3 8      (default: all)
Environment: SOAK_TICKS (default 9000 = 3 emulated minutes at 50 ticks per second), NTSC_TICKS (default 3000)."""
import os, random, re, struct, sys, time, traceback, zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vice_bin import Xvic, load_labels, write_png, R_A, R_X, R_Y, R_PC, R_SP, R_FL

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "build")
PRG = os.path.join(BUILD, "hellshaft.prg")
LBL = os.path.join(BUILD, "hellshaft.lbl")
LOG = os.path.join(BUILD, "xvic.out")
VICE_DATA = "/opt/homebrew/share/vice/VIC20"

IN_UP, IN_DOWN, IN_LEFT, IN_RIGHT, IN_FIRE = 1, 2, 4, 8, 16
UP, DOWN, LEFT, RIGHT = 0, 1, 2, 3
DIR_BIT = [1, 2, 4, 8]
DIR_IN = [IN_UP, IN_DOWN, IN_LEFT, IN_RIGHT]
DX = [0, 0, -1, 1]
DY = [-1, 1, 0, 0]
DNAME = ["up", "down", "left", "right"]
PALETTE = [(0, 0, 0), (255, 255, 255), (170, 40, 40), (90, 220, 220), (170, 70, 190), (60, 190, 60),
           (50, 50, 200), (230, 230, 80)]
WALL_COLS = [2, 4, 6, 5]                  # level 1 red, then purple, blue, green
SOAK_TICKS = int(os.environ.get("SOAK_TICKS", "9000"))
NTSC_TICKS = int(os.environ.get("NTSC_TICKS", "3000"))
DEBUG = bool(os.environ.get("SOAK_DEBUG"))
FIRE_P = float(os.environ.get("SOAK_FIRE", "0.35"))      # chance that a player holds fire in a random input phase


def read_equ(path):
    d = {}
    for m in re.finditer(r"^\s*(\w+)\s*=\s*(\d+)\s*$", open(path).read(), re.M):
        d[m.group(1)] = int(m.group(2))
    return d


FR = read_equ(os.path.join(BUILD, "figures.inc")) if os.path.exists(os.path.join(BUILD, "figures.inc")) else {}
CH = read_equ(os.path.join(BUILD, "chars_equ.inc")) if os.path.exists(os.path.join(BUILD, "chars_equ.inc")) else {}


class Fail(Exception):
    pass


class T:
    """one test - collects checks, a failed check does not stop the test (all observed values are reported)"""

    def __init__(self, num, name):
        self.num, self.name = num, name
        self.bad = []
        self.notes = []
        self.n = 0

    def check(self, cond, msg):
        self.n += 1
        if not cond:
            self.bad.append(msg)
            if len(self.bad) <= 25:
                print("    FAIL: %s" % msg)
        return bool(cond)

    def note(self, msg):
        self.notes.append(msg)
        print("    " + msg)

    @property
    def ok(self):
        return not self.bad


# ---------------------------------------------------------------------------------------------------------------------
# mazes - parsed here from art/mazes.txt independently of tools/mkdata.py
# ---------------------------------------------------------------------------------------------------------------------
class Maze:
    def __init__(self, name, rows):
        self.name, self.rows = name, rows
        self.bits = [[0] * 11 for _ in range(10)]
        for cy in range(10):
            for cx in range(11):
                b = 0
                if rows[2 * cy][2 * cx + 1] == "#":
                    b |= 1
                if rows[2 * cy + 2][2 * cx + 1] == "#":
                    b |= 2
                if rows[2 * cy + 1][2 * cx] == "#":
                    b |= 4
                if rows[2 * cy + 1][2 * cx + 2] == "#":
                    b |= 8
                self.bits[cy][cx] = b

    def bytes160(self):
        out = bytearray()
        for cy in range(10):
            out += bytes(self.bits[cy]) + bytes(5)
        return bytes(out)

    def open(self, cx, cy, d):
        if cx < 0 or cy < 0 or cx > 10 or cy > 9:
            return False
        if self.bits[cy][cx] & DIR_BIT[d]:
            return False
        nx, ny = cx + DX[d], cy + DY[d]
        if nx < 0 or ny < 0 or nx > 10 or ny > 9:
            return False
        return not (self.bits[ny][nx] & DIR_BIT[d ^ 1])

    def run_len(self, cx, cy, d):
        n = 0
        while self.open(cx, cy, d):
            cx, cy, n = cx + DX[d], cy + DY[d], n + 1
        return n

    def lane_error(self, x, y):
        """None when pixel position (x,y) of a figure is on a cell lane and between two cells only across an open edge"""
        if x < 0 or y < 0 or x > 160 or y > 144:
            return "outside the maze area"
        if x % 16 == 0 and y % 16 == 0:
            return None
        if y % 16 == 0:
            cx, cy = x // 16, y // 16
            if not (self.open(cx, cy, RIGHT) and self.open(cx + 1, cy, LEFT)):
                return "stands across a wall edge between cells (%d,%d) and (%d,%d)" % (cx, cy, cx + 1, cy)
            return None
        if x % 16 == 0:
            cx, cy = x // 16, y // 16
            if not (self.open(cx, cy, DOWN) and self.open(cx, cy + 1, UP)):
                return "stands across a wall edge between cells (%d,%d) and (%d,%d)" % (cx, cy, cx, cy + 1)
            return None
        return "is off the cell lanes"

    def pixels(self):
        """expected wall pixels of the maze area, 160 rows of 176 (0/1) - walls are 2 pixel lines on the north / west edge
        of a cell, plus the east and south border lines inside the last column / row, plus a 2x2 post where a wall ends
        at a cell corner without own north / west wall"""
        px = [[0] * 176 for _ in range(160)]

        def fill(x0, y0, x1, y1):
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    px[y][x] = 1
        for cy in range(10):
            for cx in range(11):
                b = self.bits[cy][cx]
                X, Y = 16 * cx, 16 * cy
                if b & 1:
                    fill(X, Y, X + 15, Y + 1)
                if b & 4:
                    fill(X, Y, X + 1, Y + 15)
                if cx == 10 and b & 8:
                    fill(174, Y, 175, Y + 15)
                if cy == 9 and b & 2:
                    fill(X, 158, X + 15, 159)
                if not (b & 5):
                    if (cx > 0 and self.bits[cy][cx - 1] & 1) or (cy > 0 and self.bits[cy - 1][cx] & 4):
                        fill(X, Y, X + 1, Y + 1)
        return px

    def char_bytes(self):
        """expected 8 byte bitmap of every character of the maze area: [row 0..19][col 0..21] -> list of 8 ints"""
        px = self.pixels()
        out = []
        for r in range(20):
            line = []
            for c in range(22):
                line.append([sum(px[r * 8 + k][c * 8 + b] << (7 - b) for b in range(8)) for k in range(8)])
            out.append(line)
        return out


def parse_mazes():
    mazes, cur = [], None
    for line in open(os.path.join(ROOT, "art", "mazes.txt")):
        line = line.rstrip("\n")
        if line.startswith("--"):
            continue
        if line.startswith("maze "):
            cur = (line.split()[1], [])
            mazes.append(cur)
        elif cur is not None and line.startswith("#"):
            cur[1].append(line)
    return [Maze(n, r) for n, r in mazes]


# ---------------------------------------------------------------------------------------------------------------------
# the emulator, stepped one logic tick at a time
# ---------------------------------------------------------------------------------------------------------------------
class Sim:
    SNAP_END = 0x16ff                 # zero page, variables, screen RAM and the background map in one read

    def __init__(self, model="vic20pal", seconds=420, extra=()):
        self.lab = load_labels(LBL)
        self.model = model
        self.vm = Xvic(PRG, seconds=seconds, model=model, extra=["-jamaction", "2"] + list(extra), log=LOG)   # JAM -> the monitor stops
        self.ml_go = self.lab["ml_go"]
        self.ticks = 0
        self.sp_seen = set()
        self.snap_cache = None
        t0 = time.time()                                # let it boot: VIC character register set, frame counter moving
        while time.time() - t0 < 60:
            if self.vm.peek(0x9005) == 0xcf and self.vm.peek(self.lab["sync_line"]) != 0:
                f = self.vm.peek(self.lab["frame"])
                time.sleep(0.2)
                if self.vm.peek(self.lab["frame"]) != f:
                    break
            time.sleep(0.2)
        regs = self.vm.get_regs()                       # free running: where is the CPU? (a JAM would show here)
        self.boot_pc = regs[R_PC]
        self.boot_op = self.vm.mem(self.boot_pc, self.boot_pc)[0]
        self.vm.checkpoint(self.ml_go)
        self.vm.resume()
        self.vm.stops = 0
        self.running = True
        self.tick(first=True)
        self.sp_seen.clear()
        self.ticks = 0
        self.fig_cache = {}
        self.maze_labels()

    def maze_labels(self):
        self.maze_data = self.lab["maze_data"]

    def close(self):
        self.vm.close()

    # ---- stepping --------------------------------------------------------------------------------------------------
    def tick(self, first=False):
        """run to the next main loop pass (one logic tick); raises Fail if the machine stops anywhere else (JAM)"""
        if not self.running:
            self.vm.resume()
        self.running = False
        pc = self.vm.wait_stop(40)
        if pc is None:
            raise Fail("the machine did not reach the next tick (hung?)")
        if pc != self.ml_go:
            op = self.vm.mem(pc, pc, resume=False)[0]
            raise Fail("stopped at $%04x, opcode $%02x (CPU JAM or crash), not at the main loop" % (pc, op))
        self.sp_seen.add(self.vm.regs.get(R_SP))
        self.ticks += 1
        self.snap_cache = None

    def run_until(self, label, max_ticks=400):
        """step until the machine stops at `label` (a second checkpoint is set on first use)"""
        addr = self.lab[label]
        if not hasattr(self, "_cps"):
            self._cps = set()
        if addr not in self._cps:
            self.vm.checkpoint(addr)
            self._cps.add(addr)
        for _ in range(max_ticks):
            if not self.running:
                self.vm.resume()
            self.running = False
            pc = self.vm.wait_stop(40)
            if pc is None:
                raise Fail("no stop while waiting for %s" % label)
            if pc == addr:
                self.snap_cache = None
                return True
            if pc != self.ml_go:
                raise Fail("stopped at $%04x (JAM or crash)" % pc)
            self.ticks += 1
            self.snap_cache = None
        return False

    def call(self, label, a=0, x=0, y=0):
        """call a routine of the game with the machine stopped at the main loop (a trampoline in the free tail of the
        variable pages: jsr label / jmp *), run it to its return and put every register back; returns A"""
        tramp = 0x14f0
        done = tramp + 3
        saved = dict(self.vm.get_regs_stopped())
        self.vm.poke(tramp, bytes([0x20, self.lab[label] & 255, self.lab[label] >> 8, 0x4c, done & 255, done >> 8]), resume=False)
        if not hasattr(self, "_tramp_cp"):
            self.vm.checkpoint(done)
            self._tramp_cp = True
        self.vm.set_regs(A=a, X=x, Y=y, PC=tramp)
        self.vm.resume()
        pc = self.vm.wait_stop(40)
        if pc != done:
            raise Fail("routine %s did not return (stopped at %r)" % (label, pc))
        res = self.vm.get_regs_stopped()[R_A]
        self.vm.set_regs(A=saved[R_A], X=saved[R_X], Y=saved[R_Y], PC=saved[R_PC], SP=saved[R_SP], FL=saved[R_FL])
        self.snap_cache = None
        self.running = False
        return res

    def tickn(self, n):
        for _ in range(n):
            self.tick()

    def until(self, cond, max_ticks, what="condition"):
        """tick until cond() is true (checked after every tick); returns the number of ticks used, or None"""
        for i in range(max_ticks):
            if cond():
                return i
            self.tick()
        return i + 1 if cond() else None

    # ---- memory ----------------------------------------------------------------------------------------------------
    def snap(self):
        if self.snap_cache is None:
            self.snap_cache = self.vm.mem(0, self.SNAP_END, resume=False)
        return self.snap_cache

    def b(self, name, i=0):
        return self.snap()[self.lab[name] + i]

    def bs(self, name, n):
        a = self.lab[name]
        return list(self.snap()[a:a + n])

    def w(self, name, val, i=0):
        a = self.lab[name] + i
        data = bytes(val) if not isinstance(val, int) else bytes([val])
        self.vm.poke(a, data, resume=False)
        self.snap_cache = None

    def reseed(self, seed=0x5a):
        """make a run reproducible: the game seeds its random numbers from the frame counter and the raster line at the
        moment fire is pressed (so a real game differs every time); the tests overwrite that seed and the frame counter
        right after the game has started, so the same inputs always give the same game"""
        self.w("rng", seed | 1)
        self.w("frame", 0)
        self.w("frame_hi", 0)

    def raw(self, a0, a1):
        return bytes(self.vm.mem(a0, a1, resume=False))

    def screen(self):
        return list(self.snap()[0x1000:0x1000 + 22 * 23])

    def colour(self):
        return list(self.raw(0x9400, 0x9400 + 22 * 23 - 1))

    def charram(self):
        return list(self.raw(0x1c00, 0x1fff))

    def bgmap(self):
        return list(self.snap()[0x1500:0x1500 + 440])

    def frame_data(self, fr):
        if fr not in self.fig_cache:
            lo = self.raw(self.lab["fr_lo"] + fr, self.lab["fr_lo"] + fr)[0]
            hi = self.raw(self.lab["fr_hi"] + fr, self.lab["fr_hi"] + fr)[0]
            a = hi * 256 + lo
            n = 24 if fr >= FR["FR_BOLT_H0"] else 64
            self.fig_cache[fr] = list(self.raw(a, a + n - 1))
        return self.fig_cache[fr]

    # ---- inputs ----------------------------------------------------------------------------------------------------
    def joy(self, mask):
        """player 1: the VICE joyport command presses the real joystick pins (bit layout = IN_*)"""
        self.vm.joy_pins(mask)

    def kb2(self, mask):
        """player 2: the p2_override test hook"""
        self.w("p2_override", mask)

    def inp(self, player, mask):
        if player == 0:
            self.joy(mask)
        else:
            self.kb2(mask)

    # ---- state helpers ---------------------------------------------------------------------------------------------
    def maze_index(self):
        mz = self.b("mz") + 256 * self.b("mz", 1)
        return (mz - self.maze_data) // 160

    def pos(self, i):
        return self.b("p_x", i), self.b("p_y", i)

    def cpos(self, c):
        return self.b("e_x", c), self.b("e_y", c)

    def score(self, i):
        s = self.bs("p_score", 6)[3 * i:3 * i + 3]
        return int("%02x%02x%02x" % (s[2], s[1], s[0]))

    def wait_title_armed(self):
        self.until(lambda: self.b("game_state") == 0 and self.b("title_armed") == 1, 50)

    def start_game(self, p1=True, p2=False, max_ticks=20):
        """from the title screen: press fire (joystick for player 1, hook for player 2) until the game runs"""
        self.wait_title_armed()
        self.joy(IN_FIRE if p1 else 0)
        self.kb2(IN_FIRE if p2 else 0)
        n = self.until(lambda: self.b("game_state") == 1, max_ticks)
        self.joy(0)
        self.kb2(0)
        if n is None:
            raise Fail("the game did not start from the title screen")
        self.reseed()
        self.tick()
        return n

    def calm(self, creatures=0):
        """no creature will emerge by itself (test control); e_left = creatures that must be placed by hand"""
        self.w("e_spawn", 0)
        self.w("e_left", creatures)

    def place_player(self, i, cx, cy, d, inv=0):
        self.w("p_x", 16 * cx, i)
        self.w("p_y", 16 * cy, i)
        self.w("p_dir", d, i)
        self.w("f_acc", 0, i)
        self.w("p_inv", inv, i)

    def place_creature(self, c, kind, cx, cy, d=LEFT, moving=False):
        self.w("e_kind", kind, c)
        self.w("e_x", 16 * cx, c)
        self.w("e_y", 16 * cy, c)
        self.w("e_dir", d, c)
        self.w("p_dir", d, 2 + c)
        self.w("e_alive", 1, c)
        self.w("e_anim", 0, c)
        self.w("e_cool", 255, c)
        self.w("es_active", 0, c)
        self.w("f_acc", 0, 2 + c)
        if not moving:
            self.w("f_spl", 0, 2 + c)
            self.w("f_spi", 0, 2 + c)

    def pic_ok_after(self, ticks=2):
        self.tickn(ticks)


def find_lane(mz, d, n, avoid=()):
    """a cell from which n open cell edges follow in direction d: -> (cx, cy)"""
    for cy in range(10):
        for cx in range(11):
            if (cx, cy) in avoid:
                continue
            if mz.run_len(cx, cy, d) >= n:
                return cx, cy
    raise Fail("no lane of %d cells going %s in maze %s" % (n, DNAME[d], mz.name))


# ---------------------------------------------------------------------------------------------------------------------
# picture checks
# ---------------------------------------------------------------------------------------------------------------------
def footprint_cells(sim_snap_arrays, slot):
    r_on, r_cx, r_cy, r_sh = sim_snap_arrays
    if not r_on[slot]:
        return []
    w = [2, 3, 2, 1, 2, 1][r_sh[slot]]
    h = [2, 2, 3, 1, 1, 2][r_sh[slot]]
    return [(r_cx[slot] + i, r_cy[slot] + j) for i in range(w) for j in range(h)]


def check_lag(sim, ref):
    """no lag: the render has no budget and nothing waits, so after the render pass of a tick every slot shows the state the
    game was in at the start of that tick. `ref` is what the test read at the previous stop (the stop is at the start of the
    tick, before its render pass) - x, y of the 14 slots, the 7 figure frames and the 7 shot flags. The drawn picture
    (r_*) must be exactly that: on or off, position, frame (the shots' frames are worked out by the render pass itself) and
    colour (the wanted colours of the figures are worked out by the render pass too). Returns a list of problems."""
    xs, ys, frs, sact = ref
    r = {n: sim.bs("r_" + n, 14) for n in ("on", "x", "y", "fr", "col")}
    d_on, d_col, sf_fr = sim.bs("d_on", 7), sim.bs("d_col", 14), sim.bs("sf_fr", 7)
    bad = []
    for s in range(14):
        want_on = bool(d_on[s]) if s < 7 else bool(sact[s - 7])
        if bool(r["on"][s]) != want_on:
            bad.append("slot %d wanted on=%d drawn on=%d" % (s, want_on, bool(r["on"][s])))
        elif want_on and r["fr"][s] != 255:        # (r_fr = $ff: a blood decal was put under the slot - redrawn next tick)
            fr = frs[s] if s < 7 else sf_fr[s - 7]
            for n, w in (("x", xs[s]), ("y", ys[s]), ("fr", fr), ("col", d_col[s])):
                if r[n][s] != w:
                    bad.append("slot %d wanted %s=%d, drawn %d" % (s, n, w, r[n][s]))
                    break
    return bad


def check_picture(sim, t, label=""):
    """pixel exact: the maze area the VIC shows (screen RAM + character RAM) must equal the picture rebuilt from the
    background map, the figure frame data and the wanted positions d_x/d_y/d_fr - except in character cells where two
    objects overlap (a brief clipping there is allowed). Also colours outside the footprints and no stray dynamic
    characters. Returns the number of bad cells."""
    scr, ram, bgmap = sim.screen(), sim.charram(), sim.bgmap()
    col = sim.colour()
    # what the screen must show is what the game has DRAWN (r_*); that the drawn state equals the game state of the tick
    # (nothing is deferred) is checked separately for every tick (check_lag)
    d_on, d_x, d_y, d_fr = (sim.bs(n, 14) for n in ("r_on", "r_x", "r_y", "r_fr"))
    wallcol = sim.b("wallcol")
    exp = [[0] * 176 for _ in range(160)]
    for cy in range(20):
        for cx in range(22):
            ch = ram[bgmap[cy * 22 + cx] * 8:bgmap[cy * 22 + cx] * 8 + 8]
            for r in range(8):
                for b in range(8):
                    if ch[r] & (0x80 >> b):
                        exp[cy * 8 + r][cx * 8 + b] = 1
    cover = {}
    bolt0 = FR["FR_BOLT_H0"]
    for s in range(14):
        if not d_on[s]:
            continue
        x, y, fr = d_x[s], d_y[s], d_fr[s]
        data = sim.frame_data(fr)
        if fr >= bolt0:
            w = h = 8
            cols = [data[8:16]]
        else:
            w = h = 16
            cols = [data[8:24], data[40:56]]
        for r in range(h):
            for c, cdat in enumerate(cols):
                for b in range(8):
                    if cdat[r] & (0x80 >> b):
                        exp[y + r][x + c * 8 + b] = 1
        for cy in range(y >> 3, ((y + h - 1) >> 3) + 1):
            for cx in range(x >> 3, ((x + w - 1) >> 3) + 1):
                cover.setdefault((cx, cy), []).append(s)
    bad = []
    for cy in range(20):
        for cx in range(22):
            code = scr[(cy + 1) * 22 + cx]
            if len(cover.get((cx, cy), [])) > 1:
                continue
            if (cx, cy) not in cover:
                if code != bgmap[cy * 22 + cx]:
                    bad.append(("screen code %d, background map %d" % (code, bgmap[cy * 22 + cx]), cx, cy))
                    continue
                if bgmap[cy * 22 + cx]:
                    want = wallcol if bgmap[cy * 22 + cx] < CH["CH_REM0"] else 2
                    if col[(cy + 1) * 22 + cx] & 7 != want:
                        bad.append(("colour %d, wanted %d" % (col[(cy + 1) * 22 + cx] & 7, want), cx, cy))
                        continue
            if code >= 128:
                bad.append(("text character %d in the maze area" % code, cx, cy))
                continue
            ch = ram[code * 8:code * 8 + 8]
            for r in range(8):
                row = 0
                for b in range(8):
                    row |= exp[cy * 8 + r][cx * 8 + b] << (7 - b)
                if row != ch[r]:
                    bad.append(("pixel rows differ", cx, cy))
                    break
    return bad


def check_bg_vs_layout(sim, mz):
    """the background map (and the screen, outside object footprints) must hold exactly the layout's walls; the only
    additions allowed are blood decals on blank floor characters. Returns a list of problems."""
    ram, bgmap, scr = sim.charram(), sim.bgmap(), sim.screen()
    want = mz.char_bytes()
    probs = []
    for cy in range(20):
        for cx in range(22):
            code = bgmap[cy * 22 + cx]
            got = ram[code * 8:code * 8 + 8]
            w = want[cy][cx]
            if CH["CH_REM0"] <= code < CH["CH_DECAL_END"]:
                if any(w):
                    probs.append("decal %d over a wall piece at char (%d,%d)" % (code, cx, cy))
            elif got != w:
                probs.append("char (%d,%d) code %d is %s, layout wants %s" % (cx, cy, code, got, w))
    return probs


# ---------------------------------------------------------------------------------------------------------------------
# small PNG helpers (own renderer from screen RAM + colour RAM + character set)
# ---------------------------------------------------------------------------------------------------------------------
def render_png_pixels(scr, col, ram, scale=3):
    rom = open(os.path.join(VICE_DATA, "chargen-901460-03.bin"), "rb").read()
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
    big = bytearray()
    for y in range(H):
        row = b"".join(bytes(px[(y * W + x) * 4:(y * W + x) * 4 + 4]) * scale for x in range(W))
        big += row * scale
    return W * scale, H * scale, bytes(big)


def read_png(path):
    """-> (w, h, rgba bytes) for the 8 bit RGBA, non interlaced PNGs this project writes"""
    d = open(path, "rb").read()
    if d[:8] != b"\x89PNG\r\n\x1a\n":
        raise Fail("%s is not a PNG" % path)
    o, idat, w = 8, b"", None
    while o < len(d):
        ln, typ = struct.unpack(">I4s", d[o:o + 8])
        body = d[o + 8:o + 8 + ln]
        if zlib.crc32(typ + body) & 0xffffffff != struct.unpack(">I", d[o + 8 + ln:o + 12 + ln])[0]:
            raise Fail("%s: bad CRC in chunk %r" % (path, typ))
        if typ == b"IHDR":
            w, h, bd, ct = struct.unpack(">IIBB", body[:10])
            if bd != 8 or ct not in (2, 6):
                raise Fail("%s: unsupported PNG type" % path)
            bpp = 4 if ct == 6 else 3
        elif typ == b"IDAT":
            idat += body
        o += 12 + ln
    raw = zlib.decompress(idat)
    stride = w * bpp
    out = bytearray()
    prev = bytearray(stride)
    p = 0
    for _ in range(h):
        ft = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if ft == 0:
            pass
        elif ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        else:
            raise Fail("%s: unsupported PNG filter %d" % (path, ft))
        out += line
        prev = line
    if bpp == 3:
        rgba = bytearray()
        for i in range(0, len(out), 3):
            rgba += out[i:i + 3] + b"\xff"
        out = rgba
    return w, h, bytes(out)


# =====================================================================================================================
# tests
# =====================================================================================================================
def new_sim(model="vic20pal", seconds=420, extra=()):
    return Sim(model=model, seconds=seconds, extra=extra)


def screen_text(scr, row):
    """text of a screen row: ROM screen codes with bit 7 set (print text is ROM code | $80)"""
    out = ""
    for c in range(22):
        v = scr[row * 22 + c]
        if v >= 128:
            v -= 128
            out += chr(v + 64) if v < 32 else chr(v)
        else:
            out += "."
    return out


def test_boot(t):
    sim = new_sim()
    try:
        # free running first: the PRG autostarted and runs without stopping (JAMs would have stopped the machine)
        regs = {R_PC: sim.boot_pc}
        op = sim.boot_op
        t.check(op not in (0x02, 0x12, 0x22, 0x32, 0x42, 0x52, 0x62, 0x72, 0x92, 0xb2, 0xd2, 0xf2),
                "PC $%04x holds a JAM opcode $%02x" % (regs[R_PC], op))
        f0 = sim.b("frame") + 256 * sim.b("frame_hi")
        sim.tickn(100)
        f1 = sim.b("frame") + 256 * sim.b("frame_hi")
        t.check(f1 - f0 == 100, "frame counter advanced by %d for 100 ticks" % (f1 - f0))
        t.check(sim.b("game_state") == 0, "game_state = %d, wanted 0 (title)" % sim.b("game_state"))
        t.check(sim.raw(0x9005, 0x9005)[0] == 0xcf, "VIC $9005 = $%02x, wanted $cf" % sim.raw(0x9005, 0x9005)[0])
        scr = sim.screen()
        alltext = " | ".join(screen_text(scr, r) for r in range(23))
        t.check("HELLSHAFT" in alltext, "title text: %r" % alltext)
        t.check("FIRE TO START" in " ".join(screen_text(scr, r) for r in range(23)), "FIRE TO START not on screen")
        t.check(sim.b("sync_line") in (0x84, 0x76), "sync_line $%02x" % sim.b("sync_line"))
        t.check(sim.sp_seen == {0xff}, "stack pointer values at the main loop: %s" % sorted(sim.sp_seen))
        prg = open(PRG, "rb").read()
        t.check(prg[:2] == b"\x01\x12", "PRG load address %02x%02x" % (prg[1], prg[0]))
        t.check(b"\x9e8192\x00" in prg[:20], "BASIC stub is not SYS8192")
        t.note("title screen seen after %d ticks, PC $%04x, frame counter %d" % (sim.ticks, regs[R_PC], f1))
    finally:
        sim.close()


def level_screen_check(t, sim, level, what):
    mz = MAZES[(level - 1) & 3]
    probs = check_bg_vs_layout(sim, mz)
    t.check(not probs, "%s: background map differs from layout %s: %s" % (what, mz.name, probs[:3]))
    t.check(sim.maze_index() == (level - 1) & 3, "%s: layout pointer index %d, wanted %d" % (what, sim.maze_index(), (level - 1) & 3))
    t.check(sim.b("wallcol") == WALL_COLS[(level - 1) & 3], "%s: wall colour %d, wanted %d" % (what, sim.b("wallcol"), WALL_COLS[(level - 1) & 3]))
    scr, col = sim.screen(), sim.colour()
    bad = 0
    for cy in range(20):
        for cx in range(22):
            i = (cy + 1) * 22 + cx
            code = scr[i]
            if CH["CH_WALL1"] <= code < CH["CH_WALL_END"] and col[i] & 7 != WALL_COLS[(level - 1) & 3]:
                bad += 1
    t.check(bad == 0, "%s: %d wall characters have the wrong colour" % (what, bad))
    badpic = check_picture(sim, 0)
    t.check(not badpic, "%s: picture check, %d bad cells, first %s" % (what, len(badpic), badpic[:2]))


def check_hud(t, sim, what):
    scr = sim.screen()
    for i, x0 in ((0, 0), (1, 16)):
        want = "%06d" % sim.score(i)
        got = "".join(chr(scr[x0 + k] - 0x80) if scr[x0 + k] >= 0xb0 else "?" for k in range(6))
        t.check(got == want, "%s: HUD score of player %d shows %r, p_score is %s" % (what, i + 1, got, want))
        lives = sum(1 for k in range((0, 19)[i], (0, 19)[i] + 3) if scr[21 * 22 + k] == CH["CH_LIFE"])
        t.check(lives == sim.b("p_lives", i), "%s: HUD shows %d life icons for player %d, p_lives is %d" % (what, lives, i + 1, sim.b("p_lives", i)))


def test_start(t):
    sim = new_sim()
    try:
        sim.wait_title_armed()
        n = sim.start_game(p1=True)
        t.check(sim.b("game_state") == 1, "game_state %d, wanted 1 (playing)" % sim.b("game_state"))
        t.check(sim.b("level") == 1, "level %d" % sim.b("level"))
        t.check(sim.bs("p_alive", 2) == [1, 0], "p_alive %s, wanted [1, 0] (player 1 only)" % sim.bs("p_alive", 2))
        t.check(sim.bs("p_lives", 2) == [3, 0], "p_lives %s" % sim.bs("p_lives", 2))
        t.check(sim.pos(0) == (0, 0), "player 1 starts at %s, wanted (0, 0)" % (sim.pos(0),))
        sim.tickn(3)
        level_screen_check(t, sim, 1, "level 1")
        check_hud(t, sim, "level 1")
        t.check(sim.b("e_left") == 5 and sim.b("e_spawn") == 5, "e_left %d e_spawn %d, wanted 5, 5" % (sim.b("e_left"), sim.b("e_spawn")))
        # creatures emerge one by one from the nest
        sim.until(lambda: sim.bs("e_alive", 5).count(1) >= 1, 100)
        alive = [i for i in range(5) if sim.b("e_alive", i) == 1]
        cpos0 = sim.cpos(alive[0]) if alive else None
        t.check(len(alive) == 1 and abs(cpos0[0] - 80) + abs(cpos0[1] - 64) <= 2, "first creature emerged at %s, wanted the nest (80, 64)" % (cpos0,))
        t.note("game started %d ticks after the fire press; maze equals layout %s" % (n, MAZES[0].name))
    finally:
        sim.close()


def walk_suite(t, sim, player, pname):
    """walking: every direction (open and blocked), exact stops at walls and cells, buffered turn, reversal, animation"""
    mz = MAZES[0]
    sim.calm(9)
    frame0 = FR["FR_P_UP0"]
    pos_hist = []

    def record(check_axis=None):
        x, y = sim.pos(player)
        err = mz.lane_error(x, y)
        t.check(err is None, "%s tick %d: trooper at (%d,%d) %s" % (pname, sim.ticks, x, y, err))
        if pos_hist:
            px, py = pos_hist[-1]
            t.check(abs(x - px) + abs(y - py) <= 2, "%s tick %d: moved (%d,%d) in one tick (a jump)" % (pname, sim.ticks, x - px, y - py))
        pos_hist.append((x, y))

    for d in range(4):
        # ---- open: a cell with a run of at least 3 open edges (or the longest there is)
        best = None
        for cy in range(10):
            for cx in range(11):
                n = mz.run_len(cx, cy, d)
                if n >= 3 and (best is None or n > best[0]) and (cx, cy) not in ((0, 0), (10, 0)):
                    best = (n, cx, cy)
        n, cx, cy = best
        sim.place_player(player, cx, cy, d ^ 1, inv=0)
        sim.tick()
        pos_hist[:] = []
        record()
        sim.inp(player, DIR_IN[d])
        frames = []
        need = int(16 * n / 1.5) + 6
        start = sim.pos(player)
        for k in range(need):
            sim.tick()
            record()
            frames.append(sim.b("p_frame", player))
        fx, fy = cx + n * DX[d], cy + n * DY[d]
        end = sim.pos(player)
        t.check(end == (16 * fx, 16 * fy), "%s %s from cell (%d,%d): ended at %s, wanted the end of the lane (%d,%d)" % (
            pname, DNAME[d], cx, cy, end, 16 * fx, 16 * fy))
        t.check(sim.b("p_dir", player) == d, "%s p_dir %d after walking %s" % (pname, sim.b("p_dir", player), DNAME[d]))
        # moved only along the wanted axis
        t.check(all((p[0] == start[0]) if DX[d] == 0 else (p[1] == start[1]) for p in pos_hist),
                "%s %s: left its lane (axis changed)" % (pname, DNAME[d]))
        # speed: 1.5 px per tick on average while it walks (not a cell per step)
        steps = [abs(b[0] - a[0]) + abs(b[1] - a[1]) for a, b in zip(pos_hist, pos_hist[1:])]
        mv = [s for s in steps if s]
        t.check(set(mv) <= {1, 2} and 1 in mv and 2 in mv, "%s %s per-tick steps %s, wanted 1 and 2 pixels (1.5 average)" % (pname, DNAME[d], sorted(set(steps))))
        # animation: legs follow the distance, frame numbers stay in this direction's walk cycle and cycle in order
        base = frame0 + 4 * d
        walk = [f for f in frames[:int(16 * n / 1.5) - 2]]
        t.check(all(base <= f < base + 4 for f in walk), "%s %s frames %s outside the walk cycle %d..%d" % (pname, DNAME[d], sorted(set(walk)), base, base + 3))
        t.check(len(set(walk)) == 4, "%s %s: walk frames seen %s, wanted all 4" % (pname, DNAME[d], sorted(set(walk))))
        seq = [f - base for f in walk]
        order_ok = all((b - a) % 4 in (0, 1) for a, b in zip(seq, seq[1:]))
        t.check(order_ok, "%s %s: walk frames do not advance in order: %s" % (pname, DNAME[d], seq[:24]))
        # frame changes with distance: one frame per 4 pixels walked (legs do not slide)
        changes = sum(1 for a, b in zip(seq, seq[1:]) if a != b)
        t.check(abs(changes - (16 * n) // 4) <= 2, "%s %s: %d frame changes for %d pixels, wanted about %d" % (pname, DNAME[d], changes, 16 * n, 4 * n))
        # standing against the wall: no jitter, no animation
        held = []
        for k in range(8):
            sim.tick()
            record()
            held.append((sim.pos(player), sim.b("p_frame", player)))
        t.check(len(set(held)) == 1, "%s %s: trooper moves or animates while pushing against the wall: %s" % (pname, DNAME[d], set(held)))
        sim.inp(player, 0)
        sim.tick()
        # ---- blocked: a cell whose edge in direction d is closed
        found = None
        for cy in range(10):
            for cx in range(11):
                if not mz.open(cx, cy, d) and (found is None or (cx, cy) in ((3, 4),)):
                    found = (cx, cy)
        cx, cy = found
        sim.place_player(player, cx, cy, d ^ 1, inv=0)
        sim.tick()
        pos_hist[:] = []
        record()
        sim.inp(player, DIR_IN[d])
        for k in range(12):
            sim.tick()
            record()
        t.check(sim.pos(player) == (16 * cx, 16 * cy), "%s %s into a wall at cell (%d,%d): moved to %s" % (pname, DNAME[d], cx, cy, sim.pos(player)))
        t.check(sim.b("p_dir", player) == d, "%s facing %d after pressing %s into a wall, wanted %d" % (pname, sim.b("p_dir", player), DNAME[d], d))
        sim.inp(player, 0)
        sim.tick()
    # ---- buffered turn: hold RIGHT+UP on a lane where UP is blocked for the first cells
    found = None
    for cy in range(10):
        for cx in range(11):
            run = mz.run_len(cx, cy, RIGHT)
            for k in range(2, run + 1):
                if mz.open(cx + k, cy, UP) and not any(mz.open(cx + j, cy, UP) for j in range(0, k)) and found is None:
                    found = (cx, cy, k)
    cx, cy, k = found
    sim.place_player(player, cx, cy, DOWN, inv=0)
    sim.tick()
    pos_hist[:] = []
    record()
    sim.inp(player, IN_RIGHT | IN_UP)
    turned = None
    for i in range(int(16 * (k + 3) / 1.5) + 10):
        sim.tick()
        record()
        x, y = sim.pos(player)
        if y != 16 * cy and turned is None:
            turned = (x, y, i)
    t.check(turned is not None and turned[0] == 16 * (cx + k) and sim.pos(player)[0] == 16 * (cx + k),
            "%s buffered turn: right+up from cell (%d,%d), UP is first open %d cells on; turned at %s, final %s" % (pname, cx, cy, k, turned, sim.pos(player)))
    t.check(sim.b("p_dir", player) == UP, "%s buffered turn: facing %d, wanted up" % (pname, sim.b("p_dir", player)))
    # ---- reversal anywhere: walk right 8 ticks (12 px, between cells), then hold left - turns round at once
    sim.inp(player, 0)
    sim.tick()
    found = None
    for cy in range(10):
        for cx in range(11):
            if mz.run_len(cx, cy, RIGHT) >= 2 and not mz.open(cx, cy, LEFT):
                found = (cx, cy)
    cx, cy = found
    sim.place_player(player, cx, cy, UP, inv=0)
    sim.tick()
    pos_hist[:] = []
    record()
    sim.inp(player, IN_RIGHT)
    for _ in range(8):
        sim.tick()
        record()
    xmid = sim.pos(player)[0]
    t.check(xmid % 16 != 0, "reversal test: not between cells after 8 ticks (x=%d)" % xmid)
    sim.inp(player, IN_LEFT)
    for _ in range(2):
        sim.tick()
        record()
    t.check(sim.pos(player)[0] < xmid and sim.b("p_dir", player) == LEFT, "%s reversal mid lane: x %d -> %d, dir %d" % (pname, xmid, sim.pos(player)[0], sim.b("p_dir", player)))
    for _ in range(14):
        sim.tick()
        record()
    t.check(sim.pos(player) == (16 * cx, 16 * cy), "%s reversal: back at the start cell, now %s" % (pname, sim.pos(player)))
    # ---- release between cells: stands still there; a side turn is only taken on a cell
    sim.inp(player, IN_RIGHT)
    sim.tickn(5)
    sim.inp(player, 0)
    sim.tickn(2)
    p1 = sim.pos(player)
    sim.tickn(4)
    t.check(sim.pos(player) == p1 and p1[0] % 16 != 0, "%s released between cells: stays at %s" % (pname, p1))
    sim.inp(player, 0)
    return len(pos_hist)


def test_p1_walk(t):
    sim = new_sim()
    try:
        sim.start_game(p1=True)
        walk_suite(t, sim, 0, "P1(joystick)")
        t.check(sim.bs("p_lives", 2)[0] == 3, "P1 lost a life while walking in an empty maze")
        t.check(sim.sp_seen == {0xff}, "stack pointer values at the main loop: %s" % sorted(sim.sp_seen))
    finally:
        sim.close()


def test_p2_walk(t):
    sim = new_sim()
    try:
        sim.start_game(p1=False, p2=True)
        t.check(sim.bs("p_alive", 2) == [0, 1], "P2 alone: p_alive %s" % sim.bs("p_alive", 2))
        t.check(sim.pos(1) == (160, 0), "player 2 starts at %s, wanted (160, 0)" % (sim.pos(1),))
        walk_suite(t, sim, 1, "P2(p2_override)")
        # player 1 joins during the game with the joystick fire
        sim.joy(IN_FIRE)
        sim.tickn(3)
        sim.joy(0)
        t.check(sim.bs("p_alive", 2) == [1, 1] and sim.b("p_lives", 0) == 3, "P1 joining during play: p_alive %s p_lives %s" % (sim.bs("p_alive", 2), sim.bs("p_lives", 2)))
        t.check(sim.pos(0) == (0, 0), "joined player 1 stands at %s" % (sim.pos(0),))
    finally:
        sim.close()


def test_shooting(t):
    sim = new_sim()
    try:
        sim.start_game(p1=True, p2=True)
        sim.tick()
        sim.calm(3)
        mz = MAZES[0]
        # ---- player 1 shoots right along a lane; player 2 stands in the line (shots do not hurt a trooper)
        cx, cy = find_lane(mz, RIGHT, 4)
        sim.place_player(0, cx, cy, RIGHT)
        sim.place_player(1, cx + 2, cy, LEFT, inv=0)
        sim.place_creature(0, 0, cx + 4, cy, LEFT)
        sim.tick()
        sim.joy(IN_FIRE)
        xs = []
        n = None
        for i in range(40):
            sim.tick()
            if sim.b("s_active", 0):
                xs.append((sim.b("s_x", 0), sim.b("s_y", 0), sim.b("s_dir", 0)))
            sim.joy(0)
            if sim.b("e_alive", 0) == 2:
                n = i
                break
        t.check(n is not None, "P1 shot did not kill a creature four cells ahead")
        t.check(xs and xs[0][2] == RIGHT, "shot direction %s" % (xs[:1],))
        deltas = [b[0] - a[0] for a, b in zip(xs, xs[1:])]
        t.check(deltas and set(deltas) == {4} and all(a[1] == xs[0][1] for a in xs), "shot moves %s pixels per tick on a straight line, wanted 4" % sorted(set(deltas)))
        t.check(sim.score(0) == 100 and sim.score(1) == 0, "scores %d / %d, wanted 100 / 0" % (sim.score(0), sim.score(1)))
        t.check(sim.b("e_left") == 2, "e_left %d, wanted 2" % sim.b("e_left"))
        t.check(sim.b("s_active", 0) == 0, "the shot is still active after the kill")
        t.check(sim.b("p_alive", 1) == 1 and sim.b("p_lives", 1) == 3, "player 2 standing in the line was hurt: alive %d lives %d" % (sim.b("p_alive", 1), sim.b("p_lives", 1)))
        t.check(sim.b("p_alive", 0) == 1 and sim.b("p_lives", 0) == 3, "player 1 hurt")
        # burst: four frames, then remains on the floor
        frames = []
        for i in range(30):
            frames.append(sim.b("e_frame", 0))
            if sim.b("e_alive", 0) == 0:
                break
            sim.tick()
        want = [FR["FR_B0"] + k for k in range(4)]
        seen = []
        for f in frames:
            if f in want and f not in seen:
                seen.append(f)
        t.check(seen == want, "burst frames seen %s, wanted %s" % (seen, want))
        t.check(sim.b("e_alive", 0) == 0, "the burst never ended")
        sim.tickn(3)
        bg = sim.bgmap()
        ccx = cx + 4                                    # the creature's cell
        rem = [bg[(cy * 2 + r) * 22 + ccx * 2 + c] for r in (0, 1) for c in (0, 1)]
        t.check(any(CH["CH_REM0"] <= v < CH["CH_REM0"] + 4 for v in rem), "no remains on the floor after the burst: background chars %s" % rem)
        scr = sim.screen()
        scr_rem = [scr[(cy * 2 + 1 + r) * 22 + ccx * 2 + c] for r in (0, 1) for c in (0, 1)]
        t.check(any(CH["CH_REM0"] <= v < CH["CH_REM0"] + 4 for v in scr_rem), "remains not on the screen: %s" % scr_rem)
        check_hud(t, sim, "after P1 kill")
        # ---- shot stops at a wall (never through it)
        mx = None
        for yy in range(10):
            for xx in range(11):
                if mz.open(xx, yy, RIGHT) and not mz.open(xx + 1, yy, RIGHT) and xx + 1 <= 10 and xx >= 1 and mx is None and xx + 1 < 10:
                    mx = (xx - 1, yy, xx + 1)
        sim.place_player(0, mx[0], mx[1], RIGHT)
        sim.place_player(1, 0, 9, UP, inv=0)
        sim.tick()
        sim.joy(IN_FIRE)
        sim.tick()
        sim.joy(0)
        last = None
        for i in range(30):
            if sim.b("s_active", 0):
                last = (sim.b("s_x", 0), sim.b("s_y", 0))
            else:
                break
            sim.tick()
        wall_x = 16 * (mx[0] + 3)         # the east edge of the third cell going right
        t.check(last is not None and not sim.b("s_active", 0), "shot at a wall: still flying or never fired")
        t.check(last is not None and last[0] + 7 < wall_x, "shot reached x=%s (tip %d), the wall is at pixel %d" % (last, (last or (0,))[0] + 7, wall_x))
        # ---- player 2 shoots down a lane at a hunter
        cx, cy = find_lane(mz, DOWN, 4, avoid=((cx, cy),))
        sim.place_player(1, cx, cy, DOWN)
        sim.place_player(0, 10 if cx != 10 else 0, 9, UP, inv=0)
        sim.place_creature(1, 1, cx, cy + 4, UP)
        sim.tick()
        sim.kb2(IN_FIRE)
        n = None
        for i in range(40):
            sim.tick()
            sim.kb2(0)
            if sim.b("e_alive", 1) == 2:
                n = i
                break
        t.check(n is not None, "P2 shot did not kill the hunter four cells below")
        t.check(sim.score(1) == 200 and sim.score(0) == 100, "scores %d / %d, wanted 100 / 200" % (sim.score(0), sim.score(1)))
        t.check(sim.b("e_left") == 1, "e_left %d, wanted 1" % sim.b("e_left"))
        sim.tickn(30)
        check_hud(t, sim, "after P2 kill")
        t.check(sim.sp_seen == {0xff}, "stack pointer values at the main loop: %s" % sorted(sim.sp_seen))
    finally:
        sim.close()


def cheat_clear(sim):
    sim.w("e_spawn", 0)
    sim.w("e_left", 0)
    for c in range(5):
        sim.w("e_alive", 0, c)
        sim.w("es_active", 0, c)


def test_win(t):
    sim = new_sim()
    try:
        sim.start_game(p1=True, p2=True)
        sim.tick()
        sim.calm(1)
        mz = MAZES[0]
        cx, cy = find_lane(mz, RIGHT, 3)
        sim.place_player(0, cx, cy, RIGHT, inv=0)
        sim.place_player(1, 10 if cx != 10 else 0, 9, UP, inv=0)
        sim.place_creature(0, 2, cx + 3, cy, LEFT)
        sim.tick()
        sim.joy(IN_FIRE)
        sim.tick()
        sim.joy(0)
        n = sim.until(lambda: sim.b("game_state") == 2, 80)
        t.check(n is not None, "killing the last creature did not clear the level (state %d, e_left %d)" % (sim.b("game_state"), sim.b("e_left")))
        t.check(sim.score(0) == 300 + 500 and sim.score(1) == 500, "scores after the clear %d / %d, wanted 800 / 500 (spitter 300 + 500 bonus each)" % (sim.score(0), sim.score(1)))
        sim.tickn(3)
        t.check("LEVEL CLEAR" in " ".join(screen_text(sim.screen(), 10) for _ in (0,)), "no LEVEL CLEAR message: %r" % screen_text(sim.screen(), 10))
        n = sim.until(lambda: sim.b("game_state") == 1, 200)
        t.check(n is not None and 140 <= n <= 160, "next level started after %s ticks, wanted about 150" % n)
        t.check(sim.b("level") == 2, "level %d, wanted 2" % sim.b("level"))
        t.check(sim.b("e_left") == 6 and sim.b("e_spawn") == 6, "level 2 creatures: e_left %d e_spawn %d, wanted 6" % (sim.b("e_left"), sim.b("e_spawn")))
        t.check(sim.pos(0) == (0, 0) and sim.pos(1) == (160, 0), "troopers back in their corners: %s %s" % (sim.pos(0), sim.pos(1)))
        sim.tickn(3)
        level_screen_check(t, sim, 2, "level 2")
        check_hud(t, sim, "level 2")
        # further levels by cheating the creature count away: layouts cycle through four, wall colours too, cap of 16
        for lv in (3, 4, 5, 6):
            cheat_clear(sim)
            sim.until(lambda: sim.b("game_state") == 2, 20)
            sim.until(lambda: sim.b("game_state") == 1, 200)
            sim.tickn(3)
            t.check(sim.b("level") == lv, "level %d, wanted %d" % (sim.b("level"), lv))
            level_screen_check(t, sim, lv, "level %d" % lv)
        sim.w("level", 12)
        cheat_clear(sim)
        sim.until(lambda: sim.b("game_state") == 2, 20)
        sim.until(lambda: sim.b("game_state") == 1, 200)
        t.check(sim.b("level") == 13 and sim.b("e_left") == 16, "level 13: e_left %d, wanted the cap 16 (level %d)" % (sim.b("e_left"), sim.b("level")))
        t.check(sim.sp_seen == {0xff}, "stack pointer values at the main loop: %s" % sorted(sim.sp_seen))
        t.note("level clear message, then level 2 started %s ticks later (about 150)" % n)
    finally:
        sim.close()


def test_lose(t):
    sim = new_sim()
    try:
        sim.start_game(p1=True)
        sim.tick()
        sim.calm(4)
        mz = MAZES[0]
        # ---- a kill first, so that there is a score and a hi-score to keep
        cx, cy = find_lane(mz, RIGHT, 3)
        sim.place_player(0, cx, cy, RIGHT, inv=0)
        sim.place_creature(0, 0, cx + 3, cy, LEFT)
        sim.tick()
        sim.joy(IN_FIRE)
        sim.tick()
        sim.joy(0)
        sim.until(lambda: sim.b("e_alive", 0) == 2, 40)
        sim.until(lambda: sim.b("e_alive", 0) == 0, 40)
        t.check(sim.score(0) == 100, "score %d before dying" % sim.score(0))
        # ---- a hunter walks up to a standing trooper (natural approach, speed from the game)
        sim.place_player(0, cx, cy, RIGHT, inv=0)
        sim.place_creature(1, 1, cx + 2, cy, LEFT, moving=True)
        sim.w("e_left", 3)
        sim.w("f_spl", 0x40, 3)
        sim.w("f_spi", 1, 3)
        sim.tick()
        n = sim.until(lambda: sim.b("p_alive", 0) == 2, 400)
        t.check(n is not None, "a hunter never reached a standing trooper in 400 ticks")
        t.check(sim.b("p_lives", 0) == 2, "lives %d after the first touch, wanted 2" % sim.b("p_lives", 0))
        sim.w("e_alive", 0, 1)
        sim.w("e_left", 3)
        # death sequence: six frames, then respawn at the corner with invulnerability, a pool of blood left
        frames = []
        deathcell = sim.pos(0)
        for i in range(60):
            frames.append(sim.b("p_frame", 0))
            if sim.b("p_alive", 0) == 1:
                break
            sim.tick()
        want = [FR["FR_P_D0"] + k for k in range(6)]
        seen = []
        for f in frames:
            if f in want and f not in seen:
                seen.append(f)
        t.check(seen == want, "death frames seen %s, wanted %s" % (seen, want))
        t.check(sim.b("p_alive", 0) == 1 and sim.pos(0) == (0, 0), "respawn: alive %d at %s, wanted the corner (0, 0)" % (sim.b("p_alive", 0), sim.pos(0)))
        t.check(sim.b("p_inv", 0) >= 90, "respawn invulnerability %d ticks, wanted about 100" % sim.b("p_inv", 0))
        bg = sim.bgmap()
        dcx, dcy = deathcell[0] // 8, deathcell[1] // 8
        pool = [bg[(dcy + r) * 22 + dcx + c] for r in (0, 1) for c in (0, 1)]
        t.check(any(CH["CH_POOL0"] <= v < CH["CH_POOL0"] + 4 for v in pool), "no pool of blood left where the trooper died: %s" % pool)
        # invulnerable: a creature standing on the trooper for the whole blinking time does nothing
        sim.place_creature(2, 0, 0, 0, UP)
        sim.w("e_left", 3)
        inv = sim.b("p_inv", 0)
        sim.tickn(inv - 3)
        t.check(sim.b("p_alive", 0) == 1 and sim.b("p_lives", 0) == 2, "died while invulnerable (alive %d lives %d)" % (sim.b("p_alive", 0), sim.b("p_lives", 0)))
        n = sim.until(lambda: sim.b("p_alive", 0) == 2, 20)
        t.check(n is not None and sim.b("p_lives", 0) == 1, "a creature standing on the trooper after the invulnerability: lives %d" % sim.b("p_lives", 0))
        # third life
        sim.w("e_alive", 0, 2)
        sim.until(lambda: sim.b("p_alive", 0) == 1, 60)
        sim.w("p_inv", 0, 0)
        # the last life goes to a creature shot: a spitter three cells away in the same row spits at the trooper
        sim.place_creature(2, 2, cx + 3, cy, LEFT, moving=True)
        sim.place_player(0, cx, cy, RIGHT, inv=0)
        sim.w("f_spl", 0x40, 4)
        sim.w("f_spi", 0, 4)
        sim.w("e_cool", 0, 2)
        sim.w("e_left", 3)
        n = sim.until(lambda: sim.b("es_active", 2) == 1, 30)
        t.check(n is not None, "the spitter did not spit at a trooper standing in its corridor")
        shots = []
        for i in range(40):
            if sim.b("es_active", 2):
                shots.append((sim.b("s_x", 4), sim.b("s_y", 4), sim.b("s_dir", 4)))      # creature 2 = shot slot 4
            if sim.b("p_alive", 0) == 2:
                break
            sim.tick()
        t.check(shots and shots[0][2] == LEFT, "creature shot direction %s, wanted left" % (shots[:1],))
        dxs = [b[0] - a[0] for a, b in zip(shots, shots[1:])]
        t.check(dxs and set(dxs) == {-3}, "creature shot steps %s, wanted 3 pixels left per tick" % sorted(set(dxs)))
        t.check(sim.b("p_alive", 0) == 2 and sim.b("es_active", 2) == 0, "a creature shot did not kill the trooper (alive %d, shot active %d)" % (sim.b("p_alive", 0), sim.b("es_active", 2)))
        sim.w("e_alive", 0, 2)
        n = sim.until(lambda: sim.b("game_state") == 3, 100)
        t.check(n is not None and sim.b("p_alive", 0) == 0, "game over not reached after the last life (state %d, alive %d)" % (sim.b("game_state"), sim.b("p_alive", 0)))
        sim.tickn(3)
        t.check("GAME OVER" in screen_text(sim.screen(), 10), "no GAME OVER message: %r" % screen_text(sim.screen(), 10))
        hi_before = sim.bs("hi_score", 3)
        n = sim.until(lambda: sim.b("game_state") == 0, 400)
        t.check(n is not None and 190 <= n <= 215, "back to the title after %s ticks, wanted about 200" % n)
        sim.tickn(2)
        t.check("HELLSHAFT" in screen_text(sim.screen(), 6), "title screen not shown: %r" % screen_text(sim.screen(), 6))
        t.check(hi_before == [0, 1, 0] and sim.bs("hi_score", 3) == [0, 1, 0], "hi-score %s, wanted 000100 kept" % sim.bs("hi_score", 3))
        scr = sim.screen()
        t.check("".join(chr(scr[20 * 22 + 13 + k] - 0x80) for k in range(6)) == "000100", "title hi-score digits %r" % [scr[20 * 22 + 13 + k] for k in range(6)])
        # ---- a new game starts clean
        sim.start_game(p1=True)
        t.check(sim.score(0) == 0 and sim.score(1) == 0, "new game scores %d / %d, wanted 0" % (sim.score(0), sim.score(1)))
        t.check(sim.bs("p_lives", 2) == [3, 0] and sim.b("level") == 1 and sim.b("game_state") == 1, "new game: lives %s level %d state %d" % (sim.bs("p_lives", 2), sim.b("level"), sim.b("game_state")))
        t.check(sim.bs("hi_score", 3) == [0, 1, 0], "hi-score lost on a new game: %s" % sim.bs("hi_score", 3))
        sim.tickn(3)
        level_screen_check(t, sim, 1, "new game")
        check_hud(t, sim, "new game")
        t.check(sim.sp_seen == {0xff}, "stack pointer values at the main loop: %s" % sorted(sim.sp_seen))
    finally:
        sim.close()


def describe_cells(sim, bad):
    """debug output for a bad picture cell - the slots around it"""
    scr, bg = sim.screen(), sim.bgmap()
    arrs = {n: sim.bs(n, 14) for n in ("d_on", "d_x", "d_y", "d_fr", "d_col", "r_on", "r_x", "r_y", "r_fr", "r_cx", "r_cy", "r_sh", "r_col")}
    for what, cx, cy in bad:
        print("      cell (%d,%d) %s: screen code %d, background %d" % (cx, cy, what, scr[(cy + 1) * 22 + cx], bg[cy * 22 + cx]))
        for sl in range(14):
            near = (arrs["d_on"][sl] and abs(arrs["d_x"][sl] // 8 - cx) <= 3 and abs(arrs["d_y"][sl] // 8 - cy) <= 3) or \
                   (arrs["r_on"][sl] and abs(arrs["r_cx"][sl] - cx) <= 3 and abs(arrs["r_cy"][sl] - cy) <= 3)
            if near:
                print("        slot %2d  want on %d (%3d,%3d) fr %2d col %d | drawn on %d (%3d,%3d) fr %2d chars (%d,%d) shape %d col %d" % (
                    sl, arrs["d_on"][sl], arrs["d_x"][sl], arrs["d_y"][sl], arrs["d_fr"][sl], arrs["d_col"][sl], arrs["r_on"][sl],
                    arrs["r_x"][sl], arrs["r_y"][sl], arrs["r_fr"][sl], arrs["r_cx"][sl], arrs["r_cy"][sl], arrs["r_sh"][sl], arrs["r_col"][sl]))


def bolt_pixels(sim, sx, sy, sd):
    """lit pixels (x, y) of a shot at (sx, sy) flying in direction sd - the picture rows of both of its animation frames,
    read from the frame data in the PRG"""
    base = FR["FR_BOLT_H0"] if sd in (LEFT, RIGHT) else FR["FR_BOLT_U0"] if sd == UP else FR["FR_BOLT_D0"]
    out = set()
    for fr in (base, base + 1):
        rows = sim.frame_data(fr)[8:16]
        for r in range(8):
            for b in range(8):
                if rows[r] & (0x80 >> b):
                    out.add((sx + b, sy + r))
    return {(min(x, 175), min(y, 159)) for x, y in out}


# ---- soak -----------------------------------------------------------------------------------------------------------
_PX_CACHE = {}


def maze_px(mz):
    if mz.name not in _PX_CACHE:
        _PX_CACHE[mz.name] = mz.pixels()
    return _PX_CACHE[mz.name]


STICKS = [0, IN_UP, IN_DOWN, IN_LEFT, IN_RIGHT, IN_UP | IN_RIGHT, IN_DOWN | IN_LEFT, IN_UP | IN_LEFT, IN_DOWN | IN_RIGHT]


def soak(t, sim, ticks, seed, picture_every=50, stop_every=250, label="soak"):
    """pseudo-random play for both players. Per tick (cheap invariants, from one memory snapshot):
    valid state, every live figure on a lane and across open edges only, never a jump, creature count bookkeeping,
    shots inside the maze and never inside a wall, BCD scores, stack pointer. Every `picture_every` ticks the
    pixel exact picture check; every `stop_every` ticks a stop where the run is helped along (level clear cheat,
    life refill) so that levels, spitters and game overs all happen."""
    rnd = random.Random(seed)
    t0 = time.time()
    lab = sim.lab
    ring = []
    st = {"states": set(), "levels": set(), "kinds": set(), "deaths": 0, "gameovers": 0, "tshots": 0, "eshots": 0,
          "layouts": set(), "maxcreat": 0, "late_steady": 0, "late_trans": 0, "steady": 0, "pics": 0, "late_info": [],
          "kills": 0, "level_clears": 0, "by_level": {}, "digest": 0}
    prev = None                  # (state, level, positions, alive states, late counter, e_alive)
    keys = [0, 0]
    # an independent clock for the real time between two ticks: VIA 2 timer 1 (the game does not use it) is started here and
    # free runs, 16 bit, one count per CPU cycle; the difference between two stops at the main loop is the exact length of
    # the tick in cycles, however the test steps the emulator. A video frame is PAL 22152 / NTSC 16965 cycles.
    sim.vm.poke(0x9124, b"\xff", resume=False)
    sim.vm.poke(0x9125, b"\xff", resume=False)
    frame_cycles = 22152 if sim.model == "vic20pal" else 16965
    last_clk = None
    st["frames_steady"] = st["ticks_steady"] = st["slow_ticks"] = st["frames_all"] = 0
    st["period_hist"] = {}
    fprev = None
    lagref = None
    pic_due = False
    sim.wait_title_armed()
    watch = os.environ.get("SOAK_WATCH")          # "tick,addr,addr..." - debug: print the program counter of every store to those addresses
    for k in range(ticks):
        if watch and k == int(watch.split(",")[0]):
            import struct
            addrs = [int(a, 0) for a in watch.split(",")[1:]]
            for a in addrs:
                sim.vm.call(0x12, struct.pack("<HHBBBBB", a, a, 1, 1, 2, 0, 0))
            hits = []
            sim.vm.resume()
            while True:
                pc = sim.vm.wait_stop(40)
                if pc == sim.ml_go:
                    break
                spv = sim.vm.regs.get(R_SP)
                stk = sim.vm.mem(0x100 + spv + 1, 0x100 + spv + 8, resume=False)
                hits.append((pc, [stk[i] + 256 * stk[i + 1] - 2 for i in (0, 2, 4, 6)]))
                sim.vm.resume()
            sim.snap_cache = None
            sim.running = False
            names = sorted(sim.lab.items(), key=lambda kv: kv[1])
            def nm(pc):
                best = None
                for n, a in names:
                    if a <= pc and not n.startswith(("zp_", "IN_")):
                        best = (n, a)
                    if a > pc:
                        break
                return "%s+%d" % (best[0], pc - best[1]) if best else "?"
            print("      store hits in tick %d: %s" % (k, [(nm(h), [nm(r) for r in rs]) for h, rs in hits]))
        else:
            sim.tick()
        s = sim.snap()
        clk = sim.vm.mem(0x9124, 0x9125, resume=False)
        now_clk = clk[0] + 256 * clk[1]
        nfr = None
        if last_clk is not None:
            nfr = int(round(((last_clk - now_clk) & 0xffff) / float(frame_cycles)))
            st["frames_all"] += nfr
            st["period_hist"][nfr] = st["period_hist"].get(nfr, 0) + 1
        last_clk = now_clk

        def B(name, i=0):
            return s[lab[name] + i]
        gs, lv = B("game_state"), B("level")
        for nm_, ln_ in (("p_x", 7), ("p_y", 7), ("e_alive", 5), ("p_score", 6), ("s_x", 7), ("s_y", 7), ("game_state", 1), ("level", 1)):
            st["digest"] = zlib.crc32(bytes(s[lab[nm_]:lab[nm_] + ln_]), st["digest"])      # (what the run did, tick by tick)
        if DEBUG:
            ring.append((k, [(B("d_on", n), B("d_x", n), B("d_y", n), B("d_fr", n), B("r_on", n), B("r_cx", n), B("r_cy", n), B("r_sh", n)) for n in range(14)],
                         [(B("p_x", i), B("p_y", i), B("p_dir", i), B("in_p", i) if False else 0) for i in range(2)]))
            del ring[:-8]
            tr = os.environ.get("SOAK_TRACE")
            if tr:
                a, b, cx0, cy0 = (int(v) for v in tr.split(","))
                if a <= k <= b:
                    scr = sim.screen()
                    print("      tick %d screen cols %d..%d rows %d..%d:" % (k, cx0, cx0 + 3, cy0, cy0 + 4), [[scr[(cy + 1) * 22 + cx] for cx in range(cx0, cx0 + 4)] for cy in range(cy0, cy0 + 5)])
        t.check(gs in (0, 1, 2, 3), "tick %d: invalid game_state %d" % (k, gs))
        st["states"].add(gs)
        late = B("tick_late")
        if late:
            sim.w("tick_late", 0)                  # (the game's counter stops at 255 - restart it, count here)
        if prev is not None:
            st["steady"] += prev[0] == 1 and gs == 1
            if prev[0] == 1 and gs == 1 and prev[1] == lv and nfr is not None:
                st["ticks_steady"] += 1                 # (the tick that ran between the two stops: nfr video frames long)
                st["frames_steady"] += nfr
                st["slow_ticks"] += nfr >= 2
            if prev[0] == 1 and gs == 1:
                bl = st["by_level"].setdefault(prev[1], [0, 0])
                bl[0] += 1
                bl[1] += 1 if late else 0
            if late:
                cause = "steady" if (prev[0] == 1 and gs == 1 and prev[1] == lv) else "transition"
                st["late_" + ("steady" if cause == "steady" else "trans")] += 1
                if cause == "steady" and len(st["late_info"]) < 12:
                    st["late_info"].append((k, sum(prev[6]), prev[7]))
        fnow = B("frame") + 256 * B("frame_hi")
        if prev is not None and prev[0] == 0 and gs == 1:
            sim.reseed(rnd.randrange(1, 256))            # (a deterministic game - see Sim.reseed)
            fnow = 0
        elif fprev is not None:
            # the frame counter keeps up: exactly one count per logic tick (the game's own late-tick counter and the
            # timing probes say whether a tick fitted in a video frame)
            t.check(fnow == (fprev + 1) & 0xffff, "tick %d: frame counter %d after %d - not one count per tick" % (k, fnow, fprev))
        fprev = fnow
        if gs == 1:
            st["levels"].add(lv)
            mi = sim.maze_index()
            st["layouts"].add(mi)
            mz = MAZES[mi]
            pal = [B("p_alive", i) for i in range(2)]
            eal = [B("e_alive", c) for c in range(5)]
            state = pal + eal
            pos = [(B("p_x", i), B("p_y", i)) for i in range(2)] + [(B("e_x", c), B("e_y", c)) for c in range(5)]
            for i in range(7):
                if state[i] == 0:
                    continue
                err = mz.lane_error(*pos[i])
                if err:
                    t.check(False, "tick %d: figure %d %s at %s (level %d, %s)" % (k, i, err, pos[i], lv, mz.name))
                if prev is not None and prev[0] == 1 and prev[1] == lv and prev[3][i] == 1 and state[i] == 1:
                    dx, dy = pos[i][0] - prev[2][i][0], pos[i][1] - prev[2][i][1]
                    if abs(dx) + abs(dy) > 2:
                        t.check(False, "tick %d: figure %d jumped (%d,%d) to %s" % (k, i, dx, dy, pos[i]))
            if lagref is not None:
                lagbad = check_lag(sim, lagref)
                t.check(not lagbad, "tick %d: picture lags the game state: %s" % (k, lagbad[:2]))
            lagref = (list(s[lab["p_x"]:lab["p_x"] + 14]), list(s[lab["p_y"]:lab["p_y"] + 14]),
                      list(s[lab["p_frame"]:lab["p_frame"] + 7]), list(s[lab["s_active"]:lab["s_active"] + 7]))
            alive_c = [c for c in range(5) if eal[c] == 1]
            for c in alive_c:
                st["kinds"].add(B("e_kind", c))
            st["maxcreat"] = max(st["maxcreat"], len(alive_c))
            t.check(B("e_left") == len(alive_c) + B("e_spawn"), "tick %d: e_left %d but %d creatures alive + %d not yet emerged" % (
                k, B("e_left"), len(alive_c), B("e_spawn")))
            t.check(all(B("p_lives", i) <= 3 for i in range(2)), "tick %d: lives %s" % (k, [B("p_lives", i) for i in range(2)]))
            px = maze_px(mz)
            for si in range(7):
                act = B("s_active", si)
                if not act:
                    continue
                sx, sy, sd = B("s_x", si), B("s_y", si), B("s_dir", si)
                st["tshots" if si < 2 else "eshots"] += 1
                if not (0 <= sx <= 168 and 0 <= sy <= 152):
                    t.check(False, "tick %d: shot %d at (%d,%d) outside the maze" % (k, si, sx, sy))
                    continue
                # the pixels the bolt really draws (both animation frames of its picture) - none on a wall pixel, and
                # they run in the middle of the corridor: pixels 8-9 of the cell across the flight
                for bx, by in bolt_pixels(sim, sx, sy, sd):
                    if px[by][bx]:
                        t.check(False, "tick %d: shot %d draws pixel (%d,%d) on a wall (dir %s, at %d,%d)" % (k, si, bx, by, DNAME[sd], sx, sy))
                        break
                    across = (bx if sd in (UP, DOWN) else by) % 16
                    if across not in (8, 9):
                        t.check(False, "tick %d: shot %d (dir %s) is drawn at pixel %d of the cell across its flight, wanted 8-9" % (k, si, DNAME[sd], across))
                        break
            for i in range(2):
                if prev is not None and prev[0] == 1 and prev[3][i] == 1 and pal[i] == 2:
                    st["deaths"] += 1
            for c in range(5):
                if prev is not None and prev[0] == 1 and prev[1] == lv and prev[3][2 + c] == 1 and eal[c] == 2:
                    st["kills"] += 1
            # input - a new random stick position / fire now and then (player 1 through the joystick pins, player 2 hook)
            if k % 9 == 0:
                keys = [rnd.choice(STICKS) | (IN_FIRE if rnd.random() < FIRE_P else 0) for _ in range(2)]
                sim.joy(keys[0])
                sim.kb2(keys[1])
            elif k % 9 == 4:
                keys = [(kk & 15) | (IN_FIRE if rnd.random() < FIRE_P else 0) for kk in keys]
                sim.joy(keys[0])
                sim.kb2(keys[1])
            prev = (1, lv, pos, state, late, eal, [B("d_on", n) for n in range(14)], B("hud_dirty"))
        else:
            if prev is not None and prev[0] == 3 and gs == 0:
                st["gameovers"] += 1
            if prev is not None and prev[0] == 1 and gs == 2:
                st["level_clears"] += 1
            prev = (gs, lv, None, None, late, None, [0] * 14, 0)
            lagref = None
            if gs == 0:
                keys = [0, 0]
                sim.kb2(0)
                sim.joy(IN_FIRE if (B("title_armed") and rnd.random() < 0.5) else 0)       # start a new game
            else:
                keys = [0, 0]
                sim.joy(0)
                sim.kb2(0)
        for chunk in (list(s[lab["p_score"]:lab["p_score"] + 6]), list(s[lab["hi_score"]:lab["hi_score"] + 3])):
            t.check(all((v >> 4) < 10 and (v & 15) < 10 for v in chunk), "tick %d: score bytes are not BCD: %s" % (k, chunk))
        if k % picture_every == picture_every - 1:
            pic_due = True
        if gs != 1:
            pic_due = False
        # the picture is only judged when no slot is waiting for a forced redraw (the game invalidates every drawn slot,
        # r_fr = $ff, in the tick a blood decal was put into the background map - the next render redraws them, so
        # for that one tick the screen legitimately lags the map)
        if pic_due and not any(B("r_on", n) and B("r_fr", n) == 255 for n in range(14)):
            pic_due = False
            st["pics"] += 1
            bad = check_picture(sim, k)
            t.check(not bad, "tick %d: picture differs in %d cells, first %s" % (k, len(bad), bad[:2]))
            if bad and DEBUG:
                describe_cells(sim, bad[:2])
                for kk, sl, pp in ring:
                    print("      tick %d: slots (on x y fr | drawn cx cy sh) %s" % (kk, [(n, *v) for n, v in enumerate(sl) if v[0] or v[4]]))
        if k % stop_every == stop_every - 1:
            n = (k + 1) // stop_every
            t.check(sim.sp_seen == {0xff}, "tick %d: stack pointer values seen at the main loop: %s" % (k, sorted(sim.sp_seen)))
            if gs == 1:
                if n % 4 == 3:
                    cheat_clear(sim)                      # level clear
                if n % 9 in (1, 4):
                    for i in range(2):                    # refill lives (a player who is out may rejoin by fire)
                        sim.w("p_lives", 3, i)
                if n % 9 == 7:
                    for i in range(2):                    # one life each left - the game will end soon
                        if sim.b("p_alive", i) == 1:
                            sim.w("p_lives", 1, i)
        if k % 2000 == 1999:
            print("      %s: %d/%d ticks, %.0f s, state %d level %d, deaths %d, kills %d" % (label, k + 1, ticks, time.time() - t0, gs, lv, st["deaths"], st["kills"]))
    return st


def test_soak(t):
    sim = new_sim()
    try:
        hist = soak(t, sim, SOAK_TICKS, seed=int(os.environ.get("SOAK_SEED", "2")))
        npic = hist["pics"]
        late = hist["late_steady"]
        t.note("%d ticks (%.1f emulated minutes at 50 ticks/s) of random play: levels %s, layouts %s, creature kinds %s, max creatures %d, "
               "trooper deaths %d, game overs %d, trooper shot ticks %d, creature shot ticks %d, %d pixel exact picture checks" % (
                   SOAK_TICKS, SOAK_TICKS / 3000.0, sorted(hist["levels"]), sorted(hist["layouts"]), sorted(hist["kinds"]), hist["maxcreat"],
                   hist["deaths"], hist["gameovers"], hist["tshots"], hist["eshots"], npic))
        t.note("kills %d, level clears %d; ticks longer than a video frame: %d in steady play (of %d), %d at state changes / level starts" % (
            hist["kills"], hist["level_clears"], hist["late_steady"], hist["steady"], hist["late_trans"]))
        t.note("late ticks by level (level: late of steady): " + ", ".join("%d: %d of %d" % (lv, v[1], v[0]) for lv, v in sorted(hist["by_level"].items())))
        # (a late tick takes two video frames, so the emulated time is ticks + late ticks frames, at 50 frames/s)
        t.note("emulated time %.1f minutes (%d ticks + %d late ticks as frames, at 50 frames/s)" % (
            (SOAK_TICKS + late + hist["late_trans"]) / 3000.0, SOAK_TICKS, late + hist["late_trans"]))
        t.check(hist["tshots"] > 0 and hist["eshots"] > 0, "shots seen - trooper %d, creature %d (the bolt geometry checks need both)" % (hist["tshots"], hist["eshots"]))
        t.check(hist["states"] >= {0, 1, 2, 3}, "game states visited %s, wanted 0,1,2,3" % sorted(hist["states"]))
        t.check(len(hist["levels"]) >= 3, "levels reached %s" % sorted(hist["levels"]))
        t.check(hist["maxcreat"] >= 3, "never more than %d creatures alive" % hist["maxcreat"])
        # the frame counter keeps up with the video frames: ticks that took longer than a PAL frame are counted by the game
        # PAL: one logic tick per video frame. Measured with the independent clock (not the game's own counters): at most
        # 0.5 % of the ticks may take two frames, and no tick three.
        t.check(hist["slow_ticks"] <= max(2, hist["ticks_steady"] // 200),
                "%d of %d steady play ticks took 2 or more video frames on PAL (more than 0.5 %%)" % (hist["slow_ticks"], hist["ticks_steady"]))
        t.check(all(n <= 2 for n in hist["period_hist"]), "a tick took 3 or more video frames: %s" % sorted(hist["period_hist"].items()))
        t.check(hist["frames_steady"] <= hist["ticks_steady"] * 1.01 + 2,
                "%d ticks took %d video frames on PAL (more than 1 %% over one per frame)" % (hist["ticks_steady"], hist["frames_steady"]))
        t.note("independent clock: %d steady ticks took %d video frames (%d of them 2 or more frames); length of all ticks in frames: %s" % (
            hist["ticks_steady"], hist["frames_steady"], hist["slow_ticks"], sorted(hist["period_hist"].items())))
        rf = sim.b("rf_cyc") + 256 * sim.b("rf_cyc", 1)
        tk = sim.b("tick_cyc") + 256 * sim.b("tick_cyc", 1)
        fc = sim.b("frame_cyc") + 256 * sim.b("frame_cyc", 1)
        t.note("timing (PAL): render worst %d, whole tick worst %d cycles, video frame %d cycles, ticks over a frame: %d" % (rf, tk, fc, late))
        # ---- at the end: remove every object and the maze area must equal the layout again
        sim.joy(0)
        sim.kb2(0)
        if sim.b("game_state") != 1:
            sim.until(lambda: sim.b("game_state") == 0, 600)
            sim.start_game(p1=True, p2=True)
        sim.tickn(5)
        for c in range(5):
            sim.w("e_alive", 0, c)
            sim.w("es_active", 0, c)
        sim.w("e_spawn", 0)
        sim.w("e_left", 5)
        for i in range(2):
            sim.w("s_active", 0, i)
            sim.w("p_lives", 3, i)
        sim.tickn(6)
        bad = check_picture(sim, 0)
        t.check(not bad, "after removing creatures and shots: picture differs in %d cells, first %s" % (len(bad), bad[:2]))
        # both troopers out: the next render restores the background; stop right after that render, before the message
        sim.w("p_alive", 0, 0)
        sim.w("p_alive", 0, 1)
        ok = sim.run_until("show_msg", 6)
        t.check(ok, "game over did not come after removing the troopers")
        sim.run_until("show_msg", 1) if False else None
        probs = check_bg_vs_layout(sim, MAZES[sim.maze_index()])
        t.check(not probs, "maze after the soak differs from the layout (background map): %s" % probs[:3])
        scr = sim.screen()
        bg = sim.bgmap()
        bad = [(c, r) for r in range(20) for c in range(22) if scr[(r + 1) * 22 + c] != bg[r * 22 + c]]
        t.check(not bad, "after the soak, %d maze characters on the screen differ from the background map, first %s" % (len(bad), bad[:4]))
        col = sim.colour()
        wc = sim.b("wallcol")
        badc = [(c, r) for r in range(20) for c in range(22) if bg[r * 22 + c] and col[(r + 1) * 22 + c] & 7 != (wc if bg[r * 22 + c] < CH["CH_REM0"] else 2)]
        t.check(not badc, "after the soak, %d maze characters have a wrong colour, first %s" % (len(badc), badc[:4]))
        decals = sum(1 for v in bg if CH["CH_REM0"] <= v < CH["CH_DECAL_END"])
        t.note("maze area after the soak equals the layout; %d blood / remains characters on the floor" % decals)
        t.check(sim.sp_seen == {0xff}, "stack pointer values at the main loop: %s" % sorted(sim.sp_seen))
    finally:
        sim.close()


def test_regressions(t):
    """bugs that review found: start-up hygiene, 8 bit arithmetic at high levels, level clear with a dying trooper"""
    sim = new_sim()
    try:
        lab = sim.lab
        # ---- 1. a restart from `start` must clear the zero page test hooks and the whole variable area -------------
        vs, ve = lab["vars_start"], lab["vars_end"]
        t.check(ve - vs > 256, "vars.s is %d bytes - the test only means something if it is larger than a page" % (ve - vs))
        sim.w("p1_override", 0x5d)                       # what `A=5*7:B%=9:RUN` leaves in BASIC's FORPNT
        sim.w("p2_override", 0xb6)                       # what `X=33/7:POKE828,X*9:RUN` leaves in RESHO
        sim.vm.poke(vs + 256, bytes([0xaa] * (ve - vs - 256)), resume=False)
        sim.vm.set_regs(PC=lab["start"])
        sim.running = False
        sim.tick()
        t.check(sim.b("p1_override") == 0 and sim.b("p2_override") == 0,
                "test hooks after start: p1_override $%02x, p2_override $%02x, wanted 0" % (sim.b("p1_override"), sim.b("p2_override")))
        tail = sim.raw(vs + 256, ve - 1)
        fc = lab["frame_cyc"] - (vs + 256)               # (frame_cyc is set by the video detection - the only legit byte)
        dc = lab["d_col"] - (vs + 256)                   # (d_col of the shots - set by forget_slots to their fixed colours)
        junk = [i for i, v in enumerate(tail) if v and i not in (fc, fc + 1) and not dc + 7 <= i < dc + 14]
        t.check(not junk, "%d variables beyond the first page still hold junk after start (first at vars_start+%d)" % (len(junk), 256 + junk[0] if junk else 0))
        t.check(sim.b("game_state") == 0, "game_state %d after a restart, wanted the title" % sim.b("game_state"))
        n = sim.start_game(p1=True)
        t.check(sim.b("game_state") == 1, "joystick fire did not start the game after the restart (state %d)" % sim.b("game_state"))
        sim.tick()
        # ---- 2. spawn gap and spitter reload over every level 1..99 ------------------------------------------------
        bad = []
        for lv in range(1, 100):
            sim.w("level", lv)
            g = sim.call("spawn_gap")
            c = sim.call("spit_cooldown")
            if g != max(24, 80 - 6 * lv) or c != max(60, 90 - 2 * lv):
                bad.append((lv, g, c))
        t.check(not bad, "spawn_gap / spit_cooldown wrong at (level, gap, cooldown): %s" % bad[:6])
        sim.w("level", 1)
        # ---- 3. the last creature dies while the only other trooper is dying with no life left --------------------
        def setup(dying, other_alive):
            sim.calm(1)
            mz = MAZES[0]
            cx, cy = find_lane(mz, RIGHT, 3)
            sim.place_player(0, cx, cy, RIGHT, inv=0)
            sim.w("p_alive", 1, 0)
            sim.w("p_lives", 3, 0)
            # trooper 1 is half way through its last death
            sim.place_player(1, 10, 9, UP)
            sim.w("p_alive", 2, 1)
            sim.w("p_lives", 0, 1)
            sim.w("p_danim", 1, 1)
            sim.w("p_dtimer", 6, 1)
            sim.w("p_frame", FR["FR_P_D0"] + 1, 1)
            return cx, cy
        cx, cy = setup(True, True)
        sim.place_creature(0, 2, cx + 3, cy, LEFT)
        sim.tick()
        sim.joy(IN_FIRE)
        sim.tick()
        sim.joy(0)
        n = sim.until(lambda: sim.b("game_state") == 2, 80)
        t.check(n is not None, "level not cleared with one trooper standing and one dying (state %d)" % sim.b("game_state"))
        n = sim.until(lambda: sim.b("game_state") == 1, 220)
        t.check(n is not None and sim.b("level") == 2, "level 2 did not start (state %d level %d)" % (sim.b("game_state"), sim.b("level")))
        t.check(sim.b("p_alive", 1) == 0, "the trooper that died on the last life is still p_alive=%d in the next level" % sim.b("p_alive", 1))
        sim.tickn(60)                                    # long enough for any stale death animation to finish
        bg = sim.bgmap()
        stains = [i for i, v in enumerate(bg) if CH["CH_REM0"] <= v < CH["CH_DECAL_END"]]
        t.check(not stains, "blood / remains in the new maze at map offsets %s (a stale death animation)" % stains[:6])
        t.check(sim.b("game_state") == 1, "state %d 60 ticks into level 2, wanted playing" % sim.b("game_state"))
        # both troopers on their last life: the second one is dying and the first one was already out ->
        # the last creature's death must not declare the level cleared; the game ends when the death is over
        sim.calm(1)
        sim.w("p_alive", 0, 0)
        sim.w("p_lives", 0, 0)
        sim.place_player(1, 10, 9, UP)
        sim.w("p_alive", 2, 1)
        sim.w("p_lives", 0, 1)
        sim.w("p_danim", 0, 1)
        sim.w("p_dtimer", 6, 1)
        sim.w("p_frame", FR["FR_P_D0"], 1)
        sim.w("e_left", 0)
        states = set()
        for i in range(50):
            sim.tick()
            states.add(sim.b("game_state"))
            if sim.b("game_state") == 3:
                break
        t.check(2 not in states and 3 in states, "everybody out, last creature gone: game states seen %s, wanted game over (3) and never level clear (2)" % sorted(states))
        t.check(sim.b("p_danim", 1) >= 5 or sim.b("p_alive", 1) == 0, "game over came before the death animation finished (danim %d)" % sim.b("p_danim", 1))
    finally:
        sim.close()


def test_review_fixes(t):
    """fixes that review asked for: speed ramp to level 10, score clamp, camper cannot block the level, a spit shot
    survives slot reuse, a blood decal redraws only the slots it touches, joystick right never drives PB7"""
    sim = new_sim()
    try:
        lab = sim.lab
        sim.start_game(p1=True)
        sim.calm(0)
        # ---- 1. the creature speed rises with every level up to level 10 and then stays --------------------------
        lb = sim.raw(lab["level_bonus"], lab["level_bonus"] + 9)
        t.check(all(lb[i] < lb[i + 1] for i in range(9)), "level_bonus does not rise strictly over levels 1..10: %s" % list(lb))
        spd = {}
        for kind in range(3):
            sim.w("e_kind", kind, 0)
            lo, hi = sim.raw(lab["spd_lo"] + kind, lab["spd_lo"] + kind)[0], sim.raw(lab["spd_hi"] + kind, lab["spd_hi"] + kind)[0]
            for lv in list(range(1, 13)) + [50, 99]:
                sim.w("level", lv)
                sim.call("set_speed", x=0)
                got = sim.b("f_spl", 2) + 256 * sim.b("f_spi", 2)
                want = lo + 256 * hi + lb[min(lv, 10) - 1]
                spd[(kind, lv)] = got
                t.check(got == want, "kind %d level %d speed %d, wanted %d" % (kind, lv, got, want))
            t.check(all(spd[(kind, lv)] < spd[(kind, lv + 1)] for lv in range(1, 10)), "kind %d speed does not rise over levels 1..10" % kind)
        sim.w("level", 1)
        # ---- 2. the score stops at 999999 -----------------------------------------------------------------------
        for before, amount, want in (((0x90, 0x99, 0x99), (0x20, 0), 999999), ((0x99, 0x99, 0x99), (0x01, 0), 999999),
                                     ((0x00, 0x00, 0x00), (0x15, 0), 15), ((0x95, 0x99, 0x99), (0x04, 0), 999999),
                                     ((0x50, 0x01, 0x00), (0x50, 0x01), 300)):
            sim.w("p_score", list(before) + [0, 0, 0])
            sim.w("zp_sa", amount[0])
            sim.w("zp_sb", amount[1])
            sim.call("add_score", x=0)
            got = sim.score(0)
            t.check(got == want, "score %s + %s = %d, wanted %d" % (["%02x" % v for v in before], ["%02x" % v for v in amount], got, want))
        t.check(sim.bs("hi_score", 3) == [0x99, 0x99, 0x99] or sim.score(0) < 999999, "hi score did not follow the clamped score")
        sim.w("p_score", [0] * 6)
        # ---- 3. a trooper camping in the nest cannot hold the level for ever ------------------------------------
        sim.w("e_left", 3)
        sim.w("e_spawn", 3)
        sim.w("spawn_timer", 0)
        sim.w("spawn_block", 0)
        for c in range(5):
            sim.w("e_alive", 0, c)
        sim.place_player(0, 5, 4, UP, inv=255)
        sim.w("p_alive", 1, 0)
        sim.w("p_x", 80, 0)
        sim.w("p_y", 64, 0)
        n = None
        for k in range(1, 130):
            sim.w("p_inv", 255, 0)
            sim.tick()
            if any(sim.b("e_alive", c) for c in range(5)):
                n = k
                break
        t.check(n is not None and 90 <= n <= 115, "creature emerged after %r ticks with a trooper in the nest, wanted about 100 (SPAWN_PATIENCE)" % n)
        sim.w("p_alive", 0, 0)
        # ---- 4. a spit shot keeps flying when its creature slot is reused ---------------------------------------
        for c in range(1, 5):
            sim.w("e_alive", 1, c)
        sim.w("e_alive", 0, 0)
        sim.w("es_active", 1, 0)
        sim.w("e_spawn", 2)
        sim.w("spawn_timer", 0)
        sim.call("try_spawn")
        t.check(sim.b("e_alive", 0) == 1 and sim.b("es_active", 0) == 1,
                "slot 0 reused: e_alive %d, es_active %d - the old spit shot must go on flying" % (sim.b("e_alive", 0), sim.b("es_active", 0)))
        # ---- 5. a blood decal only invalidates the drawn slots on its four characters ---------------------------
        for sl in range(14):
            sim.w("r_on", 1 if sl in (2, 3, 4) else 0, sl)
            sim.w("r_fr", 5, sl)
        for sl, (cx, cy) in ((2, (4, 4)), (3, (5, 5)), (4, (8, 8))):
            sim.w("r_cx", cx, sl)
            sim.w("r_cy", cy, sl)
            sim.w("r_ex", cx + 2, sl)
            sim.w("r_ey", cy + 2, sl)
        sim.w("zp_x", 4)
        sim.w("zp_y", 4)
        sim.call("place_decal", a=CH["CH_REM0"])
        frs = sim.bs("r_fr", 14)
        t.check(frs[2] == 255 and frs[3] == 255 and frs[4] == 5 and frs[0] == 5 and frs[13] == 5,
                "decal invalidation touched the wrong slots: r_fr = %s (wanted 2 and 3 only)" % frs)
        # ---- 6. input.s: PB7 is never driven, the ghost rows are ORed into the keyboard rows --------------------
        src = open(os.path.join(ROOT, "src", "input.s")).read()
        code = "\n".join(l.split(";")[0] for l in src.splitlines())
        ddr = re.findall(r"lda\s+#(\S+)\s*\n\s*sta\s+VIA2_DDRB", code)
        t.check(ddr and all(v.lower() == "$7f" for v in ddr), "VIA2_DDRB written with %s - bit 7 must stay an input" % ddr)
        t.check("ora kb_g" in code and "sta kb_g" in code, "kb_settle does not apply the ghost rows (kb_g)")
    finally:
        sim.close()


def test_deterministic(t):
    """the same inputs give the same game: two runs of the random soak (fixed seed) must visit exactly the same states"""
    digests = []
    for seed in (7, 7, 8):
        sim = new_sim()
        try:
            hist = soak(t, sim, 1500, seed=seed, label="determinism")
            digests.append(hist["digest"])
        finally:
            sim.close()
    t.check(digests[0] == digests[1], "two runs with the same seed differ (digests %08x and %08x) - the game is not reproducible" % (digests[0], digests[1]))
    t.check(digests[0] != digests[2], "a different input seed gave the same game (digest %08x) - the digest does not look at the run" % digests[0])
    t.note("digests %s" % ["%08x" % d for d in digests])


def test_soak_ntsc(t):
    sim = new_sim(model="vic20ntsc")
    try:
        hist = soak(t, sim, NTSC_TICKS, seed=7, label="ntsc soak")
        npic = hist["pics"]
        late = hist["late_steady"]
        t.check(sim.b("is_ntsc") == 1 and sim.b("sync_line") == 0x76, "NTSC not detected: is_ntsc %d sync_line $%02x" % (sim.b("is_ntsc"), sim.b("sync_line")))
        t.note("NTSC %d ticks, levels %s, %d pixel exact picture checks; ticks over a video frame (16965 cycles): %d in steady play (of %d), %d at state changes" % (NTSC_TICKS, sorted(hist["levels"]), npic, late, hist["steady"], hist["late_trans"]))
        t.note("late ticks by level (level: late of steady): " + ", ".join("%d: %d of %d" % (lv, v[1], v[0]) for lv, v in sorted(hist["by_level"].items())))
        t.note("independent clock: %d steady ticks took %d video frames (ideal %d); game counters: ticks over a frame %d, lost time %d; length of all ticks in frames: %s" % (
            hist["ticks_steady"], hist["frames_steady"], hist["ticks_steady"] * 6 // 5, late, sim.b("tick_lost"), sorted(hist["period_hist"].items())))
        rf = sim.b("rf_cyc") + 256 * sim.b("rf_cyc", 1)
        tk = sim.b("tick_cyc") + 256 * sim.b("tick_cyc", 1)
        t.note("timing (NTSC): render worst %d, whole tick worst %d cycles" % (rf, tk))
        # NTSC: 50 ticks in 60 frames, so 1.2 frames a tick. A busy tick (more than one frame) is paid back by the credit
        # pacing in main.s, so the measure is the total time: at most 4 % over the ideal 1.2 frames a tick, and no tick of 4 frames.
        t.check(hist["frames_steady"] <= hist["ticks_steady"] * 1.2 * 1.04,
                "%d ticks took %d video frames on NTSC (ideal %d, more than 4 %% over)" % (hist["ticks_steady"], hist["frames_steady"], hist["ticks_steady"] * 6 // 5))
        t.check(all(n <= 3 for n in hist["period_hist"]), "a tick took 4 or more video frames: %s" % sorted(hist["period_hist"].items()))
    finally:
        sim.close()


# ---- static ---------------------------------------------------------------------------------------------------------
# ---------------------------------------------------------------------------------------------------------------------
# SID sound (src/sid.s)
# ---------------------------------------------------------------------------------------------------------------------
# (the option -sidcart of xvic 3.10 leaves the resource SidCart at 0, so a config file switches the cartridge on)
SID_ARGS = {1: ["-addconfig", os.path.join(ROOT, "test", "sid9800.cfg")], 2: ["-addconfig", os.path.join(ROOT, "test", "sid9c00.cfg")]}
SID_BASE = {1: 0x9800, 2: 0x9c00}


class WriteTrap:
    """a store checkpoint that does not stop the machine; VICE counts the hits"""

    def __init__(self, vm, a0, a1):
        self.vm = vm
        t, e, b = vm.call(0x12, struct.pack("<HHBBBBB", a0, a1, 0, 1, 2, 0, 0))
        if e:
            raise Fail("cannot set a store checkpoint (error %d)" % e)
        self.num = struct.unpack("<I", b[:4])[0]

    def hits(self):
        t, e, b = self.vm.call(0x11, struct.pack("<I", self.num))
        return struct.unpack("<I", b[13:17])[0]


def sid_scripts(sim, effect):
    """the scripts of an effect, decoded from memory: [(voice, ad, sr, pw, [(ticks, ctrl, freq, delta)...])...]"""
    a = sim.lab["sid_eff"] + 4 * effect
    tab = sim.raw(a, a + 3)
    out = []
    for i in (0, 2):
        a = tab[i] | tab[i + 1] << 8
        if a < 256:
            continue
        d = sim.raw(a, a + 80)
        ev, k = [], 4
        while d[k]:
            ev.append((d[k], d[k + 1], d[k + 2] | d[k + 3] << 8, d[k + 4] | d[k + 5] << 8))
            k += 6
        out.append((d[0], d[1], d[2], d[3], ev))
    return out


def sid_expected(script):
    """(control, frequency) the voice must show after each tick; the first tick has the gate off"""
    out = [(0, None)]
    for ticks, ctrl, f, d in script[4]:
        out += [(ctrl, (f + i * d) & 0xffff) for i in range(ticks)]
    return out + [(script[4][-1][1] & 0xfe, None)]


def press(sim, player, key, ticks=2):
    sim.inp(player, key)
    sim.tickn(ticks)
    sim.inp(player, 0)
    sim.tickn(2)


def pick_sound(sim, mode):
    """choose the sound chip on the title screen with the joystick, one press to the right per step"""
    sim.joy(0)
    sim.tickn(2)
    for _ in range(mode):
        press(sim, 0, IN_RIGHT)
    if sim.b("snd_mode") != mode:
        raise Fail("snd_mode %d after %d presses" % (sim.b("snd_mode"), mode))


def test_sid_menu(t):
    sim = new_sim(extra=SID_ARGS[1])
    try:
        sid = WriteTrap(sim.vm, 0x9800, 0x9fff)
        vic = WriteTrap(sim.vm, 0x900a, 0x900d)
        t.check(sim.b("snd_mode") == 0, "snd_mode %d at start, wanted 0 (VIC)" % sim.b("snd_mode"))
        t.check("SOUND: VIC" in screen_text(sim.screen(), 22), "menu row %r" % screen_text(sim.screen(), 22))
        for e in range(9):
            sim.call("snd_play", a=e)
            sim.tickn(6)
        t.check(sid.hits() == 0, "VIC mode wrote %d times to $9800-$9FFF" % sid.hits())
        t.check(vic.hits() > 0, "the store trap saw no VIC sound writes - the trap does not work")
        want = ["SOUND: VIC ", "SOUND: SID $9800", "SOUND: SID $9C00"]
        for player in (0, 1):                       # joystick, then player 2
            mode = 0
            sim.tickn(2)
            for key in (IN_RIGHT, IN_RIGHT, IN_RIGHT, IN_LEFT, IN_LEFT, IN_LEFT):
                mode = (mode + (1 if key == IN_RIGHT else 2)) % 3
                press(sim, player, key, 12)         # held for 12 ticks: still only one step
                t.check(sim.b("snd_mode") == mode, "snd_mode %d after key $%02x of player %d, wanted %d" % (sim.b("snd_mode"), key, player + 1, mode))
                row = screen_text(sim.screen(), 22)
                t.check(want[mode] in row, "menu row %r for mode %d" % (row, mode))
        t.check(sid.hits() > 0, "the trap saw no SID writes in SID mode")
        # the choice survives a game; a direction held on the way back to the title does not change it
        pick_sound(sim, 1)
        sim.start_game()
        t.check(sim.b("snd_mode") == 1, "snd_mode %d in the game, wanted 1" % sim.b("snd_mode"))
        sim.joy(IN_LEFT)
        sim.tick()
        sim.call("title_enter")
        sim.tickn(5)
        t.check(sim.b("game_state") == 0 and sim.b("snd_mode") == 1, "a held direction changed the sound on the title")
        t.check(want[1] in screen_text(sim.screen(), 22), "menu row after a game %r" % screen_text(sim.screen(), 22))
        t.note("default VIC with no write to $9800-$9FFF; both players step VIC / $9800 / $9C00; the choice survives a game")
    finally:
        sim.close()


def test_sid_registers(t):
    for mode in (1, 2):
        sim = new_sim(extra=SID_ARGS[mode])
        try:
            base, other = SID_BASE[mode], SID_BASE[3 - mode]
            pick_sound(sim, mode)
            sim.tickn(60)
            trap = WriteTrap(sim.vm, other, other + 0x3ff)

            def regs():
                return sim.raw(base, base + 0x18)
            r = regs()
            t.check(r[0x18] == 0x0f and r[0x17] == 0, "volume/filter $%02x $%02x" % (r[0x18], r[0x17]))
            n = 0
            for e in range(9):
                exp = {s[0]: (s, sid_expected(s)) for s in sid_scripts(sim, e)}
                sim.call("snd_play", a=e)
                for k in range(max(len(x) for s, x in exp.values())):
                    sim.tick()
                    r = regs()
                    vic = sim.raw(0x900a, 0x900d)
                    t.check(not any(v & 0x80 for v in vic), "effect %d: a VIC voice is on in SID mode %s" % (e, vic.hex()))
                    for v, (s, x) in exp.items():
                        if k >= len(x):
                            continue
                        o = v * 7
                        ctrl, f = x[k]
                        what = "$%04x effect %d voice %d tick %d" % (base, e, v, k)
                        t.check(r[o + 4] == ctrl, "%s: control $%02x, wanted $%02x" % (what, r[o + 4], ctrl))
                        if f is not None:
                            got = r[o] | r[o + 1] << 8
                            t.check(got == f, "%s: frequency $%04x, wanted $%04x" % (what, got, f))
                            t.check((r[o + 3], r[o + 5], r[o + 6]) == (s[3], s[1], s[2]), "%s: pulse width / envelope %s" % (what, r[o:o + 7].hex()))
                            n += 1
                sim.tickn(3)
            sim.call("snd_play", a=5)               # the heartbeat must not cut off a creature's shot, but plays when it is over
            sim.tickn(3)
            sim.call("snd_play", a=7)
            sim.tick()
            t.check(regs()[2 * 7 + 4] == 0x21, "the heartbeat cut off a creature's shot")
            sim.tickn(12)
            sim.call("snd_play", a=7)
            sim.tickn(2)
            t.check(regs()[2 * 7 + 4] == 0x41, "no heartbeat after the shot")
            t.check(trap.hits() == 0, "%d writes to the other I/O block" % trap.hits())
            press(sim, 0, IN_LEFT if mode == 1 else IN_RIGHT)       # back to VIC: the SID is silent
            r = regs()
            t.check(sim.b("snd_mode") == 0 and not any(r), "registers after leaving SID mode: %s" % r.hex())
            t.note("$%04x: 9 effects, %d voice ticks of control, frequency, pulse width and envelope as the scripts say" % (base, n))
        finally:
            sim.close()


def test_sid_play(t):
    """the same random game with VIC and with SID sound: same game, no hang, and the cost in cycles"""
    res = {}
    for mode in (0, 1):
        sim = new_sim(extra=SID_ARGS[1])
        try:
            pick_sound(sim, mode)
            sim.start_game(p1=True, p2=True)
            sim.w("tick_cyc", [0, 0])
            sim.w("tick_late", 0)
            rnd = random.Random(7)
            seen = set()
            for i in range(1500):
                if i % 8 == 0:
                    sim.joy(rnd.choice([1, 2, 4, 8]) | (IN_FIRE if rnd.random() < 0.5 else 0))
                    sim.kb2(rnd.choice([1, 2, 4, 8]) | (IN_FIRE if rnd.random() < 0.5 else 0))
                sim.tick()
                if mode:
                    r = sim.raw(0x9800, 0x9818)
                    seen |= {v for v in range(3) if r[v * 7 + 4] & 1}
            res[mode] = (sim.b("tick_cyc") + 256 * sim.b("tick_cyc", 1), sim.b("tick_late"), sim.score(0), sim.score(1), sim.b("level"))
        finally:
            sim.close()
        if mode:
            t.check(seen == {0, 1, 2}, "voices used in the game: %s" % seen)
    t.check(res[0][2:] == res[1][2:], "the game went differently with SID sound: %s / %s" % (res[0], res[1]))
    t.check(res[1][0] <= res[0][0] + 1000, "worst tick VIC %d, SID %d cycles" % (res[0][0], res[1][0]))
    t.note("1500 ticks, worst tick / late ticks: VIC %d / %d, SID %d / %d" % (res[0][0], res[0][1], res[1][0], res[1][1]))


def test_static(t):
    # ---- every layout: closed border, connected, no dead ends, corners and nest reachable
    for mz in MAZES:
        rows = mz.rows
        t.check(len(rows) == 21 and all(len(r) == 23 for r in rows), "%s: layout is not 23 x 21" % mz.name)
        closed = (all(c == "#" for c in rows[0]) and all(c == "#" for c in rows[20]) and all(r[0] == "#" and r[22] == "#" for r in rows))
        t.check(closed, "%s: the outer border is not closed" % mz.name)
        seen = {(0, 0)}
        todo = [(0, 0)]
        while todo:
            x, y = todo.pop()
            for d in range(4):
                if mz.open(x, y, d):
                    n = (x + DX[d], y + DY[d])
                    if n not in seen:
                        seen.add(n)
                        todo.append(n)
        t.check(len(seen) == 110, "%s: flood fill reaches %d of 110 cells" % (mz.name, len(seen)))
        for nm, c in (("start corner of player 1", (0, 0)), ("start corner of player 2", (10, 0)), ("nest", (5, 4))):
            t.check(c in seen, "%s: %s %s not reachable" % (mz.name, nm, c))
        dead = [(x, y) for y in range(10) for x in range(11) if sum(mz.open(x, y, d) for d in range(4)) < 2]
        t.check(not dead, "%s: dead ends / sealed cells at %s" % (mz.name, dead))
        # symmetric wall bits (every edge seen the same from both sides)
        asym = [(x, y, d) for y in range(10) for x in range(11) for d in range(4)
                if 0 <= x + DX[d] <= 10 and 0 <= y + DY[d] <= 9 and bool(mz.bits[y][x] & DIR_BIT[d]) != bool(mz.bits[y + DY[d]][x + DX[d]] & DIR_BIT[d ^ 1])]
        t.check(not asym, "%s: one-sided walls at %s" % (mz.name, asym[:3]))
    t.note("4 layouts: closed, connected (110 of 110 cells), no dead ends, start corners and nest reachable")
    # ---- the maze data inside the PRG equals the art
    prg = open(PRG, "rb").read()
    lab = load_labels(LBL)
    off = lab["maze_data"] - 0x1201 + 2
    got = prg[off:off + 640]
    want = b"".join(m.bytes160() for m in MAZES)
    t.check(got == want, "maze_data in the PRG differs from art/mazes.txt (first difference at byte %s)" % next((i for i in range(640) if got[i] != want[i]), None))
    # ---- PRG layout: stub, zero padding, character set at $1C00
    t.check(prg[2 + 0x1c00 - 0x1201 - 4:2 + 0x1c00 - 0x1201] == bytes(4), "padding before the character set is not zero")
    t.check(len(prg) > 2 + 0x2000 - 0x1201 and prg[2 + 0x2000 - 0x1201] == 0x4c, "no JMP at $2000")
    t.check(lab["start"] >= 0x2000, "code label start at $%04x" % lab["start"])
    # ---- hardware access rules: nothing touches $9000-$9003 (screen position); only sound.s touches $900A-$900E
    srcdir = os.path.join(ROOT, "src")
    bad03, badsnd = [], []
    for fn in sorted(os.listdir(srcdir)):
        for ln, line in enumerate(open(os.path.join(srcdir, fn)), 1):
            code = line.split(";")[0].lower()
            if re.search(r"\$900[0-3]\b", code):
                bad03.append("%s:%d" % (fn, ln))
            if fn != "sound.s" and re.search(r"\$900[a-e]\b", code):
                badsnd.append("%s:%d" % (fn, ln))
    t.check(not bad03, "source touches $9000-$9003: %s" % bad03)
    badsid = ["%s:%d" % (fn, ln) for fn in sorted(os.listdir(srcdir)) if fn != "sid.s"
              for ln, line in enumerate(open(os.path.join(srcdir, fn)), 1) if re.search(r"\(sidp\)|\$9[89c-f][0-9a-f]{2}\b", re.sub(r'"[^"]*"', "", line).split(";")[0].lower())]
    t.check(not badsid, "source outside sid.s touches the SID: %s" % badsid)
    t.check(lab["sid_page"] >= 0x16b8 and lab["sid_end"] <= 0x1c00, "SID driver outside the free area $16B8-$1BFF")
    t.check(0x1201 + len(prg) - 2 <= 0x6000, "the PRG needs more than the 16K expansion")
    t.check(not badsnd, "source outside sound.s touches $900A-$900E: %s" % badsnd)
    # ---- keyboard matrix: derive W A S D SPACE from the KERNAL scan routine and its decode table, compare with input.s
    for rom in ("kernal.901486-07.bin", "kernal.901486-06.bin"):
        k = open(os.path.join(VICE_DATA, rom), "rb").read()
        base = 0xe000
        sig = bytes([0xa9, 0xfe, 0x8d, 0x20, 0x91, 0xa0, 0x00, 0xa9])       # LDA #$FE, STA $9120, LDY #0, LDA #<table
        at = k.find(sig)
        t.check(at >= 0, "%s: keyboard scan routine not found" % rom)
        if at < 0:
            continue
        tab = k[at + 8] | (k[at + 12] << 8)         # LDA #lo ; STA $F5 ; LDA #hi ; STA $F6
        t.check(k[at + 9:at + 11] == bytes([0x85, 0xf5]) and k[at + 11] == 0xa9 and k[at + 13:at + 15] == bytes([0x85, 0xf6]),
                "%s: table pointer set-up not as expected" % rom)
        scan = k[at + 15:at + 15 + 64]
        t.check(b"\x4a\xb0" in scan and b"\xc8" in scan and b"\x2e\x20\x91" in scan,
                "%s: scan loop is not LSR/BCS per row, INY, ROL $9120 per column" % rom)
        table = k[tab - base:tab - base + 64]
        want = {}
        for name, ch, bit in (("W", 0x57, IN_UP), ("A", 0x41, IN_LEFT), ("S", 0x53, IN_DOWN), ("D", 0x44, IN_RIGHT), ("SPACE", 0x20, IN_FIRE)):
            t.check(table.count(bytes([ch])) == 1, "%s: key %s appears %d times in the decode table" % (rom, name, table.count(bytes([ch]))))
            idx = table.index(bytes([ch]))
            col, row = idx // 8, idx % 8                # index = column * 8 + row, column select = ~(1 << col), row bit = 1 << row
            want[bit] = (name, (~(1 << col)) & 0xff, 1 << row)
        # constants of src/input.s: column select value, row mask and the input bit they set
        src = open(os.path.join(srcdir, "input.s")).read().split("\n")
        have, cur_col, last_and, pend = {}, None, None, None
        for line in src:
            code = line.split(";")[0].strip().lower()
            m = re.match(r"lda\s+#\$([0-9a-f]{2})$", code)
            if m:
                pend = int(m.group(1), 16)
                continue
            if re.match(r"sta\s+via2_pb$", code):
                cur_col = pend if pend != 0xff else None
                continue
            m = re.match(r"and\s+#\$([0-9a-f]{2})$", code)
            if m:
                last_and = int(m.group(1), 16)
                continue
            m = re.match(r"ora\s+#(in_\w+)$", code)
            if m and cur_col is not None:
                have[{"in_up": IN_UP, "in_down": IN_DOWN, "in_left": IN_LEFT, "in_right": IN_RIGHT, "in_fire": IN_FIRE}[m.group(1)]] = (cur_col, last_and)
        for bit, (name, sel, rowmask) in sorted(want.items()):
            got = have.get(bit)
            t.check(got == (sel, rowmask), "%s: key %s - KERNAL says column select $%02x row mask $%02x, src/input.s has %s" % (
                rom, name, sel, rowmask, ("$%02x/$%02x" % got) if got else None))
        if rom.endswith("07.bin"):
            t.note("keyboard matrix from the KERNAL (decode table $%04x): " % tab + ", ".join(
                "%s = select $%02x row $%02x" % (n, s, r) for b, (n, s, r) in sorted(want.items())) + " - all match src/input.s")
    t.check(open(os.path.join(srcdir, "input.s")).read().count("VIA1_PA") >= 1 and "VIA1_PA     = $9111" in open(os.path.join(srcdir, "defs.s")).read(),
            "joystick port register not VIA1 $9111")
    # ---- no stray Finder copies ("name 2.prg") in build/, no leftover names of the folder this project came from
    stray = [f for f in os.listdir(BUILD) if re.search(r" \d+(\.\w+)?$", f)]
    t.check(not stray, "stray duplicate files in build/: %s" % stray)
    old_names = ["vic20" + "-maze", "vic20" + "_maze", "tunnel" + "twins"]
    hits = []
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "build", "__pycache__")]
        for f in files:
            if f.endswith((".py", ".s", ".sh", ".md", ".txt", ".inc")) or f == ".gitignore":
                txt = open(os.path.join(base, f), errors="replace").read()
                hits += [(os.path.relpath(os.path.join(base, f), ROOT), n) for n in old_names if n in txt]
    t.check(not hits, "leftover names of the old project: %s" % hits)


# ---- screenshots ----------------------------------------------------------------------------------------------------
def test_screens(t):
    sim = new_sim()
    try:
        sim.tickn(30)
        disp = None
        try:
            disp = sim.vm.display()
        except Exception as e:
            disp = None
        t.note("binary monitor display-get in headless -console mode: %s -> rendering the PNG from screen RAM + colour RAM + character set" % (
            "available" if disp else "returns nothing"))
        scr, col, ram = sim.screen(), sim.colour(), sim.charram()
        w, h, rgba = render_png_pixels(scr, col, ram)
        p_title = os.path.join(BUILD, "title.png")
        write_png(p_title, w, h, rgba)
        sim.start_game(p1=True, p2=True)
        sim.tick()
        sim.calm(2)
        cx, cy = find_lane(MAZES[0], RIGHT, 3, avoid=((0, 0),))
        sim.place_creature(0, 0, 8, 0, LEFT)
        sim.place_creature(1, 1, 5, 4, UP)
        sim.tickn(40)
        scr, col, ram = sim.screen(), sim.colour(), sim.charram()
        w, h, rgba = render_png_pixels(scr, col, ram)
        p_game = os.path.join(BUILD, "game.png")
        write_png(p_game, w, h, rgba)
        # read the files back and check that they show the real screens
        for path, wantcols, text in ((p_title, {(170, 40, 40), (230, 230, 80), (255, 255, 255)}, "title"),
                                     (p_game, {(170, 40, 40), (90, 220, 220), (230, 230, 80), (255, 255, 255)}, "game")):
            rw, rh, data = read_png(path)
            t.check((rw, rh) == (22 * 8 * 3, 23 * 8 * 3), "%s.png is %dx%d" % (text, rw, rh))
            cols = {}
            for i in range(0, len(data), 4 * 7):
                c = data[i:i + 3]
                cols[tuple(c)] = cols.get(tuple(c), 0) + 1
            t.check(wantcols <= set(cols), "%s.png lacks colours %s (has %s)" % (text, sorted(wantcols - set(cols)), sorted(cols)))
            lit = sum(v for k2, v in cols.items() if k2 != (0, 0, 0))
            t.check(lit > 1500, "%s.png nearly empty (%d lit samples)" % (text, lit))
        # the game picture shows both troopers and the walls of layout 1 in red
        rw, rh, data = read_png(p_game)

        def count(color, x0, y0, x1, y1):
            n = 0
            for y in range(y0, y1):
                for x in range(x0, x1):
                    o = (y * rw + x) * 4
                    if tuple(data[o:o + 3]) == color:
                        n += 1
            return n
        t.check(count((90, 220, 220), 0, 20 * 8 * 3, 40, 21 * 8 * 3 + 24) > 20, "no cyan trooper in the lower left corner of game.png")
        t.check(count((230, 230, 80), 160 * 3, 20 * 8 * 3, 176 * 3, 21 * 8 * 3 + 24) > 20, "no yellow trooper in the lower right corner of game.png")
        t.check(count((170, 40, 40), 0, 8 * 3, rw, 21 * 8 * 3) > 800, "red walls of level 1 missing from game.png")
        sheet = os.path.join(BUILD, "sprites.png")
        t.check(os.path.exists(sheet), "build/sprites.png missing (written by ./build.sh)")
        if os.path.exists(sheet):
            sw, sh, sdata = read_png(sheet)
            used = len({sdata[i:i + 3] for i in range(0, len(sdata), 4 * 5)})
            t.check(sw >= 200 and sh >= 100 and used >= 6, "sprites.png is %dx%d with %d colours" % (sw, sh, used))
            t.note("build/title.png, build/game.png and build/sprites.png (%dx%d, %d colours) written and read back" % (sw, sh, used))
    finally:
        sim.close()


# =====================================================================================================================
MAZES = parse_mazes()

TESTS = [
    (1, "boot: autostart, title screen, no JAM", test_boot),
    (2, "start: joystick fire starts the game, level 1 layout on screen", test_start),
    (3, "player 1 walks with the joystick (4 directions, walls, animation, turns)", test_p1_walk),
    (4, "player 2 walks through p2_override, player 1 joins by fire", test_p2_walk),
    (5, "both players shoot, kills score, shots never hurt a trooper", test_shooting),
    (6, "win: last creature clears the level, level 2..13 layouts and colours", test_win),
    (7, "lose: lives, invulnerability, game over, title, new game", test_lose),
    (8, "soak: 3 emulated minutes of random play, invariants (PAL)", test_soak),
    (9, "static: layouts, PRG layout, source rules, keyboard matrix vs KERNAL", test_static),
    (10, "screenshots: title.png, game.png, sprites.png", test_screens),
    (11, "soak on NTSC: invariants and tick timing", test_soak_ntsc),
    (12, "regressions: restart clears hooks and variables, 8 bit wraps, level clear with a dying trooper", test_regressions),
    (13, "determinism: the same seed plays the same game", test_deterministic),
    (14, "review fixes: speed ramp, score clamp, camper, spit shot reuse, decal slots, PB7", test_review_fixes),
    (15, "SID menu: default VIC, no stray writes, choice by both players", test_sid_menu),
    (16, "SID registers: every effect at $9800 and $9C00, tick by tick", test_sid_registers),
    (17, "the same game with VIC and SID sound, frame time", test_sid_play),
]


def main():
    want = set(int(a) for a in sys.argv[1:]) or {n for n, _, _ in TESTS}
    if not os.path.exists(PRG) or not os.path.exists(LBL):
        print("build/hellshaft.prg or build/hellshaft.lbl missing - run ./build.sh first")
        return 2
    results = []
    t00 = time.time()
    for num, name, fn in TESTS:
        if num not in want:
            continue
        t = T(num, name)
        print("[%2d] %s" % (num, name))
        sys.stdout.flush()
        t0 = time.time()
        try:
            fn(t)
        except Fail as e:
            t.bad.append("aborted: %s" % e)
            print("    FAIL: aborted: %s" % e)
        except Exception as e:
            t.bad.append("exception %s: %s" % (type(e).__name__, e))
            print("    FAIL: exception\n" + traceback.format_exc())
        status = "PASS" if t.ok else "FAIL"
        print("%s [%2d] %s (%d checks, %d problems, %.1f s)" % (status, num, name, t.n, len(t.bad), time.time() - t0))
        sys.stdout.flush()
        results.append((num, name, t.ok, len(t.bad)))
    print()
    for num, name, ok, nb in results:
        print("%s %2d %s" % ("PASS" if ok else "FAIL", num, name))
    failed = [r for r in results if not r[2]]
    print("\n%d of %d tests passed in %.0f s" % (len(results) - len(failed), len(results), time.time() - t00))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
