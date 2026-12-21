#!/usr/bin/env python3
"""Build-time data generator for HELLSHAFT.

Inputs (art/):
  charset.txt   8x8 static characters (ASCII art, '#' set, '.' clear)
  figures.txt   16x16 figure frames, 8x8 bolts and 16x16 floor tiles
  emblem.txt    the title emblem (pixel art, multiple of 8 in both directions)
  mazes.txt     maze layouts drawn as block walls (23 x 21 characters each)
Outputs (build/):
  charset.inc   1024 bytes: the 128 character set at $1C00
  chars_equ.inc CH_xxx equates
  figures.inc   frame data, frame pointer tables, FR_xxx equates. A figure frame is two columns (left, right 8 pixels)
                of 32 bytes each - 8 zero bytes, the 16 picture rows, 8 zero bytes - so the renderer can shift the
                picture down by any 0..7 rows by reading at an offset. A bolt is one column of 24 bytes.
  shifts.inc    the 14 sideways shift tables (shr and shl for 1..7 pixels), 256 bytes each, page aligned at $2100
  mazes.inc     wall bits per logical cell, 4 layouts x 160 bytes (stride 16), wall character table
  tables.inc    screen address tables, address of every character in character RAM
  sprites.png   contact sheet of every frame  (also maze_preview.txt)
Exits non-zero when something breaks a rule, so build.sh fails.
"""
import os
import struct
import sys
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "build")

CW, CH = 11, 10            # logical cells
MIN_LANE = 8               # longest straight lane (in cells) a layout must have
MIN_LOOPS = 8
START = {"P1": (0, 9), "P2": (10, 9)}
NEST = (5, 4)


def die(msg):
    print("mkdata: error: " + msg, file=sys.stderr)
    sys.exit(1)


def read_blocks(path):
    """-> list of (kind, name, args, rows)"""
    blocks = []
    cur = None
    for ln, line in enumerate(open(path), 1):
        line = line.rstrip("\n")
        s = line.strip()
        if not s or s.startswith("#") and len(s) > 0 and not set(s) <= set("#.") :
            continue
        if line.split()[0] in ("frame", "bolt", "tile", "char", "emblem", "rowcol"):
            p = line.split()
            cur = {"kind": p[0], "name": p[1] if len(p) > 1 else "", "args": p[2:], "rows": [], "ln": ln}
            blocks.append(cur)
            continue
        if set(s) <= set("#."):
            if cur is None:
                die("%s:%d: pixel row outside a block" % (path, ln))
            cur["rows"].append(s)
            continue
        die("%s:%d: cannot parse %r" % (path, ln, line))
    return blocks


def rows_to_bytes(rows, w, h):
    """pixel rows -> list of h rows of w/8 bytes"""
    out = []
    for r in rows:
        out.append([int(r[i:i + 8].replace("#", "1").replace(".", "0"), 2) for i in range(0, w, 8)])
    return out


# ---------------------------------------------------------------- characters
def build_charset():
    chars = []                       # (name, 8 bytes)
    names = {}

    def add(name, data):
        names[name] = len(chars)
        chars.append((name, list(data)))

    add("BLANK", [0] * 8)
    # wall characters: features T (top line) L (left line) R (right line) B (bottom line) P (corner post)
    wall_of_mask = [0] * 32
    seen = {tuple([0] * 8): 0}

    def render(mask):
        rows = [0] * 8
        if mask & 1:
            rows[0] |= 0xFF
            rows[1] |= 0xFF
        if mask & 2:
            rows = [r | 0xC0 for r in rows]
        if mask & 4:
            rows = [r | 0x03 for r in rows]
        if mask & 8:
            rows[6] |= 0xFF
            rows[7] |= 0xFF
        if mask & 16:
            rows[0] |= 0xC0
            rows[1] |= 0xC0
        return tuple(rows)

    for mask in range(32):
        if mask & 3 and mask & 16:
            wall_of_mask[mask] = None          # P is implied by T or L; never used
            continue
        d = render(mask)
        if d not in seen:
            seen[d] = len(chars)
            add("WALL%d" % len(chars), d)
        wall_of_mask[mask] = seen[d]
    for mask in range(32):
        if wall_of_mask[mask] is None:
            wall_of_mask[mask] = wall_of_mask[mask & ~16]
    add_static = read_blocks(os.path.join(ROOT, "art", "charset.txt"))
    first_static = len(chars)
    return chars, names, wall_of_mask, add_static, first_static


def build_all():
    os.makedirs(OUT, exist_ok=True)
    chars, names, wall_of_mask, statics, first_static = build_charset()
    wall_end = len(chars)

    # figure file
    fblocks = read_blocks(os.path.join(ROOT, "art", "figures.txt"))
    tiles = [b for b in fblocks if b["kind"] == "tile"]
    # floor tiles first (they are decals - the render code restores them in red)
    for b in tiles:
        if len(b["rows"]) != 16 or any(len(r) != 16 for r in b["rows"]):
            die("tile %s must be 16x16" % b["name"])
        bm = rows_to_bytes(b["rows"], 16, 16)
        for q in range(4):
            qy, qx = q >> 1, q & 1
            data = [bm[qy * 8 + r][qx] for r in range(8)]
            names["%s%d" % (b["name"], q)] = len(chars)
            chars.append(("%s%d" % (b["name"], q), data))
    decal_end = len(chars)
    # 8x8 statics from charset.txt
    for b in statics:
        if b["kind"] != "char":
            die("charset.txt: only 'char' blocks allowed")
        if b["args"][:1] == ["mirror"]:
            src = dict(chars)[b["args"][1]]
            data = [int(format(v, "08b")[::-1], 2) for v in src]
        else:
            if len(b["rows"]) != 8 or any(len(r) != 8 for r in b["rows"]):
                die("char %s must be 8x8 (line %d)" % (b["name"], b["ln"]))
            data = [r[0] for r in rows_to_bytes(b["rows"], 8, 8)]
        names[b["name"]] = len(chars)
        chars.append((b["name"], data))
    # emblem
    eblocks = read_blocks(os.path.join(ROOT, "art", "emblem.txt"))
    eb = [b for b in eblocks if b["kind"] == "emblem"][0]
    rowcol = [b for b in eblocks if b["kind"] == "rowcol"]
    ecols = int(len(eb["rows"][0]) / 8)
    erows = int(len(eb["rows"]) / 8)
    if any(len(r) != ecols * 8 for r in eb["rows"]) or len(eb["rows"]) % 8:
        die("emblem must be a multiple of 8 in both directions")
    emb_first = len(chars)
    bm = rows_to_bytes(eb["rows"], ecols * 8, erows * 8)
    for r in range(erows):
        for c in range(ecols):
            chars.append(("EMB_%d_%d" % (r, c), [bm[r * 8 + k][c] for k in range(8)]))
    names["EMB"] = emb_first
    ecolour = [int(x) for x in eb["args"]] if eb["args"] else [1] * erows
    if len(ecolour) != erows:
        die("emblem needs %d row colours on its header line" % erows)

    DYN_BASE = 64
    if len(chars) > DYN_BASE:
        die("static characters (%d) run into the dynamic area at %d" % (len(chars), DYN_BASE))
    data = bytearray(1024)
    for i, (n, d) in enumerate(chars):
        data[i * 8:i * 8 + 8] = bytes(d)
    with open(os.path.join(OUT, "charset.inc"), "w") as f:
        f.write("; generated by tools/mkdata.py\n")
        for i in range(0, 1024, 8):
            idx = i // 8
            label = chars[idx][0] if idx < len(chars) else ("dynamic" if idx >= DYN_BASE else "unused")
            f.write("  .byte " + ",".join("$%02x" % b for b in data[i:i + 8]) + "   ; %d %s\n" % (idx, label))
    with open(os.path.join(OUT, "chars_equ.inc"), "w") as f:
        f.write("; generated by tools/mkdata.py\n")
        f.write("CH_WALL_END = %d\n" % wall_end)
        f.write("CH_DECAL_END = %d\n" % decal_end)
        f.write("DYN_BASE = %d\n" % DYN_BASE)
        for n in ("REM0", "POOL0", "LIFE", "EMB"):
            if n not in names:
                die("missing character " + n)
        for n, i in names.items():
            if not n.startswith("EMB_"):
                f.write("CH_%s = %d\n" % (n, i))
        f.write("EMB_COLS = %d\nEMB_ROWS = %d\n" % (ecols, erows))
    with open(os.path.join(OUT, "chars_data.inc"), "w") as f:
        f.write("; generated by tools/mkdata.py\n")
        f.write("emb_colour:\n  .byte " + ",".join(str(c) for c in ecolour) + "\n")
        f.write("wallcode:\n  .byte " + ",".join(str(c) for c in wall_of_mask) + "\n")

    # ------------------------------------------------------------ figures
    frames = []                # (name, kind, bytes)
    byname = {}
    for b in fblocks:
        if b["kind"] == "frame":
            if b["args"][:1] == ["mirror"]:
                src = byname[b["args"][1]]
                rows = [r[::-1] for r in src]
            else:
                rows = b["rows"]
            if len(rows) != 16 or any(len(r) != 16 for r in rows):
                die("frame %s must be 16x16 (line %d)" % (b["name"], b["ln"]))
            bm = rows_to_bytes(rows, 16, 16)
            d = [0] * 8 + [bm[r][0] for r in range(16)] + [0] * 8 + [0] * 8 + [bm[r][1] for r in range(16)] + [0] * 8
            byname[b["name"]] = rows
            frames.append((b["name"], "frame", d, rows))
        elif b["kind"] == "bolt":
            rows = b["rows"]
            if len(rows) != 8 or any(len(r) != 8 for r in rows):
                die("bolt %s must be 8x8" % b["name"])
            d = [0] * 8 + [r[0] for r in rows_to_bytes(rows, 8, 8)] + [0] * 8
            frames.append((b["name"], "bolt", d, rows))
    with open(os.path.join(OUT, "figures.inc"), "w") as f:
        f.write("; generated by tools/mkdata.py from art/figures.txt\n")
        for i, (n, k, d, rows) in enumerate(frames):
            f.write("FR_%s = %d\n" % (n, i))
        f.write("FR_COUNT = %d\n" % len(frames))
        f.write("fr_lo:\n  .byte " + ",".join("<fr_%s" % n for n, k, d, r in frames) + "\n")
        f.write("fr_hi:\n  .byte " + ",".join(">fr_%s" % n for n, k, d, r in frames) + "\n")
        for n, k, d, rows in frames:
            f.write("fr_%s:\n" % n)
            for i in range(0, len(d), 8):
                f.write("  .byte " + ",".join("$%02x" % b for b in d[i:i + 8]) + "\n")
    write_sheet(frames, chars, names, ecols, erows, ecolour, emb_first)
    return wall_of_mask


# ---------------------------------------------------------------- png sheet
PALETTE = [(0, 0, 0), (255, 255, 255), (170, 40, 40), (90, 220, 220), (170, 70, 190), (60, 190, 60),
           (50, 50, 200), (230, 230, 80)]


def write_png(path, w, h, px):
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\x00" + bytes(px[y * w * 3:(y + 1) * w * 3]) for y in range(h))
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def write_sheet(frames, chars, names, ecols, erows, ecolour, emb_first):
    S = 5                       # scale
    COLS = 12
    cell = 18 * S
    figs = [fr for fr in frames if fr[1] == "frame"]
    rows_n = (len(figs) + COLS - 1) // COLS
    W = COLS * cell
    H = rows_n * cell + 14 * S + erows * 8 * S + 8 * S
    px = bytearray(W * H * 3)

    def put(x, y, col):
        if 0 <= x < W and 0 <= y < H:
            o = (y * W + x) * 3
            px[o:o + 3] = bytes(col)

    def box(x0, y0, w, h, col):
        for y in range(h):
            for x in range(w):
                put(x0 + x, y0 + y, col)

    def colour_for(n):
        if n.startswith("P_D") and n[3:].isdigit():
            return (255, 255, 255) if n.endswith("0") else (200, 30, 30)
        if n.startswith("P_"):
            return PALETTE[3]
        if n.startswith("C0"):
            return PALETTE[4]
        if n.startswith("C1"):
            return PALETTE[5]
        if n.startswith("C2"):
            return PALETTE[1]
        if n.startswith("B"):
            return (200, 30, 30)
        return PALETTE[7]

    for i, (n, k, d, rows) in enumerate(figs):
        gx, gy = (i % COLS) * cell + S, (i // COLS) * cell + S
        box(gx - 1, gy - 1, 16 * S + 2, 16 * S + 2, (30, 30, 30))
        col = colour_for(n)
        for y, r in enumerate(rows):
            for x, ch in enumerate(r):
                if ch == "#":
                    box(gx + x * S, gy + y * S, S, S, col)
    # bolts and tiles and the emblem under the figures
    y0 = rows_n * cell
    x = 0
    for n, k, d, rows in frames:
        if k == "bolt":
            for yy, r in enumerate(rows):
                for xx, ch in enumerate(r):
                    if ch == "#":
                        box(x + xx * S, y0 + yy * S, S, S, PALETTE[1])
            x += 10 * S
    for nm in ("REM", "POOL", "LIFE"):
        i0 = names[nm + "0"] if nm + "0" in names else names[nm]
        cnt = 4 if nm + "0" in names else 1
        for q in range(cnt):
            d = chars[i0 + q][1]
            for yy in range(8):
                for xx in range(8):
                    if d[yy] & (0x80 >> xx):
                        box(x + ((q & 1) * 8 + xx) * S, y0 + ((q >> 1) * 8 + yy) * S, S, S, (200, 30, 30))
        x += 18 * S
    y1 = y0 + 14 * S
    for r in range(erows):
        for c in range(ecols):
            d = chars[emb_first + r * ecols + c][1]
            for yy in range(8):
                for xx in range(8):
                    if d[yy] & (0x80 >> xx):
                        box((c * 8 + xx) * S, y1 + (r * 8 + yy) * S, S, S, PALETTE[ecolour[r] & 7])
    write_png(os.path.join(OUT, "sprites.png"), W, H, px)


# ---------------------------------------------------------------- mazes
def parse_mazes(path):
    mazes = []
    cur = None
    for ln, line in enumerate(open(path), 1):
        line = line.rstrip("\n")
        if line.startswith("maze "):
            cur = {"name": line[5:].strip(), "rows": []}
            mazes.append(cur)
            continue
        if not line.strip() or line.lstrip().startswith("--"):
            continue
        if cur is None:
            die("%s:%d: text before the first 'maze' line" % (path, ln))
        if len(line) != 2 * CW + 1 or set(line) - set("# "):
            die("%s:%d: layout rows are %d characters of '#' and ' '" % (path, ln, 2 * CW + 1))
        cur["rows"].append(line)
    return mazes


def cell_bits(rows):
    """block drawing -> per cell wall bits N=1 S=2 W=4 E=8 (grid[cy][cx])"""
    g = [[0] * CW for _ in range(CH)]
    for cy in range(CH):
        for cx in range(CW):
            x, y = 2 * cx + 1, 2 * cy + 1
            b = 0
            if rows[y - 1][x] == "#":
                b |= 1
            if rows[y + 1][x] == "#":
                b |= 2
            if rows[y][x - 1] == "#":
                b |= 4
            if rows[y][x + 1] == "#":
                b |= 8
            g[cy][cx] = b
    return g


def check_maze(m, g):
    errs = []
    name = m["name"]
    if len(m["rows"]) != 2 * CH + 1:
        errs.append("%d rows, need %d" % (len(m["rows"]), 2 * CH + 1))
        return errs, name
    for cx in range(CW):
        if not (g[0][cx] & 1 and g[CH - 1][cx] & 2):
            errs.append("border open at column %d" % cx)
    for cy in range(CH):
        if not (g[cy][0] & 4 and g[cy][CW - 1] & 8):
            errs.append("border open at row %d" % cy)
    opens = 0
    adj = {}
    for cy in range(CH):
        for cx in range(CW):
            b = g[cy][cx]
            nb = []
            if not b & 1:
                nb.append((cx, cy - 1))
            if not b & 2:
                nb.append((cx, cy + 1))
            if not b & 4:
                nb.append((cx - 1, cy))
            if not b & 8:
                nb.append((cx + 1, cy))
            adj[(cx, cy)] = nb
            if len(nb) < 2:
                errs.append("dead end / closed cell at %d,%d" % (cx, cy))
            opens += len(nb)
    # symmetry of edges
    for (cx, cy), nb in adj.items():
        for q in nb:
            if (cx, cy) not in adj.get(q, []):
                errs.append("one-sided wall between %d,%d and %d,%d" % (cx, cy, q[0], q[1]))
    seen = {(0, 0)}
    todo = [(0, 0)]
    while todo:
        c = todo.pop()
        for q in adj[c]:
            if q not in seen:
                seen.add(q)
                todo.append(q)
    if len(seen) != CW * CH:
        errs.append("%d cells are not connected" % (CW * CH - len(seen)))
    edges = opens // 2
    loops = edges - CW * CH + 1
    if loops < MIN_LOOPS:
        errs.append("only %d loops (need %d)" % (loops, MIN_LOOPS))
    best = 0
    for cy in range(CH):
        run = 1
        for cx in range(1, CW):
            run = run + 1 if not g[cy][cx - 1] & 8 else 1
            best = max(best, run)
    for cx in range(CW):
        run = 1
        for cy in range(1, CH):
            run = run + 1 if not g[cy - 1][cx] & 2 else 1
            best = max(best, run)
    if best < MIN_LANE:
        errs.append("longest straight lane is %d cells (need %d)" % (best, MIN_LANE))
    return errs, "%s: %d loops, longest lane %d cells" % (name, loops, best)


def write_mazes(mazes):
    prev = []
    with open(os.path.join(OUT, "mazes.inc"), "w") as f:
        f.write("; generated by tools/mkdata.py from art/mazes.txt\n")
        f.write("; per layout 10 rows x 16 bytes, byte = wall bits of the cell (N=1 S=2 W=4 E=8)\n")
        f.write("maze_data:\n")
        for m in mazes:
            g = m["grid"]
            f.write("  ; layout: %s\n" % m["name"])
            for cy in range(CH):
                f.write("  .byte " + ",".join("$%02x" % g[cy][cx] for cx in range(CW)) + ",0,0,0,0,0\n")
            prev.append("maze " + m["name"])
            prev += m["rows"]
            prev.append("")
        f.write("MAZE_COUNT = %d\n" % len(mazes))
    with open(os.path.join(OUT, "maze_preview.txt"), "w") as f:
        f.write("\n".join(prev))


def write_shifts():
    """14 pages - shr for 1..7 pixels ($2100 + 256 * (ox - 1)), then shl for 1..7 ($2800 + ...)"""
    with open(os.path.join(OUT, "shifts.inc"), "w") as f:
        f.write("; generated by tools/mkdata.py - shr[ox][v] = v >> ox, shl[ox][v] = (v << (8 - ox)) & 255\n")
        for kind in ("shr", "shl"):
            for ox in range(1, 8):
                f.write("; %s %d\n" % (kind, ox))
                for hi in range(16):
                    vals = []
                    for v in range(hi * 16, hi * 16 + 16):
                        vals.append(v >> ox if kind == "shr" else (v << (8 - ox)) & 255)
                    f.write("  .byte " + ",".join("$%02x" % x for x in vals) + "\n")


def write_tables():
    with open(os.path.join(OUT, "tables.inc"), "w") as f:
        f.write("; generated by tools/mkdata.py\n")
        f.write("; address of every character of the set in character RAM ($1C00 + 8 * code)\n")
        f.write("chr_lo:\n  .byte " + ",".join("$%02x" % ((0x1c00 + 8 * c) & 255) for c in range(128)) + "\n")
        f.write("chr_hi:\n  .byte " + ",".join("$%02x" % ((0x1c00 + 8 * c) >> 8) for c in range(128)) + "\n")
        # the same minus 8 - the second half of a shifted figure runs its row index 8..15
        f.write("chr8_lo:\n  .byte " + ",".join("$%02x" % ((0x1c00 + 8 * c - 8) & 255) for c in range(128)) + "\n")
        f.write("chr8_hi:\n  .byte " + ",".join("$%02x" % ((0x1c00 + 8 * c - 8) >> 8) for c in range(128)) + "\n")
        f.write("row_lo:\n  .byte " + ",".join("$%02x" % ((0x1000 + 22 * r) & 255) for r in range(23)) + "\n")
        f.write("row_hi:\n  .byte " + ",".join("$%02x" % ((0x1000 + 22 * r) >> 8) for r in range(23)) + "\n")
        f.write("; maze rows (0..19) as offsets 22*r into the background map / screen+22 / colour+22\n")
        f.write("mr_lo:\n  .byte " + ",".join("$%02x" % ((22 * r) & 255) for r in range(20)) + "\n")
        f.write("mr_hi:\n  .byte " + ",".join("$%02x" % ((22 * r) >> 8) for r in range(20)) + "\n")
        f.write("; screen RAM address of column 0 of maze row r (row 0 of the maze is screen row 1)\n")
        f.write("mrs_lo:\n  .byte " + ",".join("$%02x" % ((0x1000 + 22 * (r + 1)) & 255) for r in range(20)) + "\n")
        f.write("mrs_hi:\n  .byte " + ",".join("$%02x" % ((0x1000 + 22 * (r + 1)) >> 8) for r in range(20)) + "\n")


def main():
    build_all()
    mazes = parse_mazes(os.path.join(ROOT, "art", "mazes.txt"))
    bad = False
    for m in mazes:
        if len(m["rows"]) != 2 * CH + 1:
            die("layout %s has %d rows" % (m["name"], len(m["rows"])))
        m["grid"] = cell_bits(m["rows"])
        errs, info = check_maze(m, m["grid"])
        print("mkdata: " + info)
        g = m["grid"]
        for who, (cx, cy) in list(START.items()) + [("nest", NEST)]:
            pass
        for e in errs[:12]:
            print("mkdata:   ERROR " + e, file=sys.stderr)
        bad = bad or bool(errs)
    if len(mazes) != 4:
        die("expected exactly 4 layouts, found %d" % len(mazes))
    write_mazes(mazes)
    write_tables()
    write_shifts()
    print("mkdata: written to %s" % OUT)
    if bad:
        print("mkdata: layout errors, see build/maze_preview.txt", file=sys.stderr)
        sys.exit(1)


main()
