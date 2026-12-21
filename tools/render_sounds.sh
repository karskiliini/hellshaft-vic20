#!/bin/sh
# Render every HELLSHAFT sound effect to a WAV file with VICE (xvic, PAL), so the sounds can be heard and
# judged without a real VIC-20. Each file holds the effect three times; the pulse files run for a few seconds.
# Output: build/sounds/*.wav. Every emulator runs under a watchdog (timeout -k).
set -e
cd "$(dirname "$0")/.."
out=build/sounds
mkdir -p "$out"
render() {      # name, xa define, emulated seconds
    xa -I src -I build "-D$2" -o "$out/$1.prg" tools/sndtest.s
    rm -f "$out/$1.wav"
    timeout -k 5 90 xvic -console -default -pal -memory all -autostartprgmode 1 \
        -sounddev wav -soundarg "$out/$1.wav" -limitcycles $((1108405 * $3)) "$out/$1.prg" >/dev/null 2>&1 || true
    rm -f "$out/$1.prg"
    [ -s "$out/$1.wav" ] || { echo "render_sounds: no output for $1" >&2; exit 1; }
    python3 tools/trimwav.py "$out/$1.wav"
}
render 0_shot        EFFECT=0 9
render 1_hit         EFFECT=1 9
render 2_death       EFFECT=2 9
render 3_level_clear EFFECT=3 9
render 4_game_over   EFFECT=4 9
render 5_enemy_shot  EFFECT=5 9
render 6_join        EFFECT=6 9
render 7_pulse_many_creatures PACE=18 10
render 8_pulse_one_creature   PACE=1 10
ls -l "$out"
