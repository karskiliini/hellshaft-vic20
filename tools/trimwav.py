#!/usr/bin/env python3
"""Cut the silent lead-in (emulator boot) and tail from a WAV written by VICE, and report its peak level."""
import sys, wave, array

path = sys.argv[1]
with wave.open(path, "rb") as w:
    par = w.getparams()
    data = w.readframes(par.nframes)
if par.sampwidth != 2:
    sys.exit("trimwav: expected 16 bit samples")
s = array.array("h", data)
ch = par.nchannels
# VICE idles at a constant level, so silence = no change from the first sample
base = s[0]
loud = [i // ch for i, v in enumerate(s) if abs(v - base) > 200]
if not loud:
    print("%s: SILENT" % path)
    sys.exit(1)
pad = par.framerate // 4
a = max(0, loud[0] - pad)
b = min(len(s) // ch, loud[-1] + pad)
cut = s[a * ch:b * ch]
with wave.open(path, "wb") as w:
    w.setparams(par)
    w.writeframes(cut.tobytes())
print("%s: %.1f s, peak %d" % (path, (b - a) / par.framerate, max(abs(v - base) for v in cut)))
