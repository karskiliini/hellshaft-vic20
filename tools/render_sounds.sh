#!/bin/sh
# Render every HELLSHAFT sound effect to a WAV file with VICE (xvic, PAL), so the sounds can be heard and
# judged without a real VIC-20. Each file holds the effect three times; the pulse files run for a few seconds.
# Output: build/sounds/*.wav (VIC-I) and build/sounds/sid_*.wav (SID, 985 kHz). xvic 3.10 has no
# audible SID cartridge, so the SID files come from the same driver running in x64sc.
# Every emulator runs under a watchdog (timeout -k), three at a time.
set -e
cd "$(dirname "$0")/.."
mkdir -p build/sounds
render() {      # name, xa define, emulated seconds, chip (vic or sid)
    if [ "$4" = sid ]; then
        n=sid_$1; def="-DSID=1 -DC64=1"; emu="x64sc -console -default -pal"      # (see tools/sndtest.s)
    else
        n=$1; def=-DVIC=1; emu="xvic -console -default -pal -memory all"
    fi
    xa -I src -I build "-D$2" $def -o "build/sounds/${n:?}.prg" tools/sndtest.s
    : > "build/sounds/${n:?}.wav"       # an old recording must not pass for a new one
    timeout -k 5 90 $emu -autostartprgmode 1 \
        -sounddev wav -soundarg "build/sounds/${n:?}.wav" -limitcycles $((1108405 * $3)) "build/sounds/${n:?}.prg" >/dev/null 2>&1 || true
    rm -f "build/sounds/${n:?}.prg"
    [ -s "build/sounds/${n:?}.wav" ] || { echo "render_sounds: no output for $n" >&2; return 1; }
    python3 tools/trimwav.py "build/sounds/${n:?}.wav"
}
pids=; k=0
for chip in vic sid; do
    while read -r name def secs; do
        render "$name" "$def" "$secs" "$chip" & pids="$pids $!"
        k=$((k + 1))
        if [ $((k % 3)) = 0 ]; then for p in $pids; do wait "$p"; done; pids=; fi
    done <<LIST
0_shot EFFECT=0 9
1_hit EFFECT=1 9
2_death EFFECT=2 9
3_level_clear EFFECT=3 9
4_game_over EFFECT=4 9
5_enemy_shot EFFECT=5 9
6_join EFFECT=6 9
7_pulse_many_creatures PACE=18 10
8_pulse_one_creature PACE=1 10
LIST
done
for p in $pids; do wait "$p"; done
ls -l build/sounds
