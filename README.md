# HELLSHAFT (working title)

An original, deliberately raw two-player co-operative maze shooter for the Commodore VIC-20 with a 16K or
larger RAM expansion (blocks 1 and 2, $2000-$5FFF; 24K is the usual full configuration). Two armoured troopers with heavy guns clear an infernal bunker of three kinds of horror.
Gore, blood, skulls and fire; the mood is inspired by 90s industrial shooters, but every character, creature,
layout, graphic and sound is original (no names, monsters, logos or sounds taken from any existing game).

Look: black background, thin 2-pixel line walls on the edges between cells (red on level 1, then purple,
blue, green), big 16x16 pixel animated figures drawn as software sprites out of dynamic characters. Everything moves
pixel by pixel (1-2 pixels per frame), not a character at a time.

## Controls

| | Player 1 | Player 2 |
|---|---|---|
| Move | joystick (port) | W A S D |
| Fire | joystick fire | SPACE |

* Hold a direction to keep moving (1.5 pixels per frame). If the wanted turn is not possible yet (wall, or not
  aligned to a 16x16 cell), the trooper keeps going the old way until the turn opens (buffered turns). The step is
  clamped, so a turn is taken exactly on the cell. You may turn back anywhere.
* One shot per trooper on screen, fired in the facing direction. It kills creatures, never the other trooper.
* Touching a creature or a creature shot tears the trooper apart (6 frame death sequence, a pool of blood stays
  on the floor). 3 lives each, respawn at the own corner with about 2 s of blinking invulnerability.
* Creatures burst in a 4 frame splash and leave remains on the floor until the level ends.
* **One or two players**: on the title screen press the joystick fire (player 1) or SPACE (player 2). Whoever
  pressed starts; the other one can join at any time during the game by pressing fire (the HUD shows `FIRE`
  in the free corner). A trooper who never joined and a trooper who lost all lives are out. When both are out:
  GAME OVER and back to the title screen (the hi-score is kept).
* **Sound chip**: left / right on the title screen (either player) steps through VIC (the default), SID at $9800 and
  SID at $9C00, and plays a sample. See "SID sound".
* Creatures: purple skull crawler (wanderer, 100 points), green horned hunter (fast, heads for the nearer
  trooper, 200, from level 2), white bloated spitter (spits along corridors when a trooper is in line, 300,
  from level 3). Up to 5 are alive at once; they emerge one by one from the nest in the middle of the maze.
  Level N has 4+N creatures (at most 16). Speeds in pixels per frame - wanderer 0.75, hunter 1.25, spitter 0.8,
  plus a little per level for the first levels; trooper shots 4, creature shots 3. Clearing a level gives a
  jingle and 500 points for each trooper still standing.

## Build

Needs `xa` (xa65 2.4.1) and `python3`.

    ./build.sh

writes `build/hellshaft.prg` (load address $1201, BASIC stub `10 SYS8192`), `build/hellshaft.lbl` (xa label
file) and `build/sprites.png` (contact sheet of every figure frame and the emblem). It exits non-zero on any error,
including a maze layout that breaks a rule. `tools/mkdata.py` turns the art in `art/` into assembler includes:

* `art/figures.txt` - 16x16 figure frames (`frame NAME [mirror OTHER]`), 8x8 shots (`bolt`), floor decals (`tile`)
* `art/charset.txt` - 8x8 static characters, `art/emblem.txt` - the 48x32 title skull
* `art/mazes.txt` - the four layouts as 23x21 block drawings (checked for closed border, no dead ends, connected,
  loops and a long straight firing lane). The drafts came from a seeded left-right symmetric script and were
  then checked by the tool; they are plain text, edit them freely.

## Run

Emulator (VICE):

    xvic -memory all build/hellshaft.prg

Real VIC-20 (16K or more expansion; untested on hardware): put the PRG on a disk image or SD2IEC and
`LOAD"*",8,1` then `RUN`. With any 8K or bigger block fitted BASIC starts at $1201, also on the full 35K
machine (checked in `xvic -memory all`), so `RUN` works there too. PAL first; NTSC is detected at start (not touching $9000-$9003) and runs at the same speed
(50 logic ticks a second, see "How it works").

## Memory map

| | |
|---|---|
| $1201 | BASIC stub |
| $1300-$14FF | game variables (zero padded in the PRG) |
| $1500-$16B7 | background character map 22 x 20 |
| $1700-$19A1 | SID driver and its effect data (`src/sid.s`; free up to $1BFF) |
| $1C00-$1FFF | custom character set, 128 characters (codes 128-255 show the ROM set, text is ROM code or $80) |
| $2000 | `jmp start` (the BASIC stub says SYS8192) |
| $2100-$2EFF | 14 shift lookup tables of 256 bytes (right and left shift for 1..7 pixels, page $20+n and $27+n) |
| $2F00-$5E9D | code and data (the 16K expansion ends at $5FFF) |

Characters 0-63 are static (blank, wall pieces, blood decals, life icon, emblem), 64-119 are the dynamic
characters of the software sprites (6 per figure, 2 per shot).

## Code layout (`src/`)

`main.s` (boot, main loop, title, game flow), `input.s`, `enemies.s`, `players.s`, `render.s`, `sound.s`,
`levels.s` (walls, `cell_open`, background map, speed tables), `charset.s`, `defs.s`, `vars.s`.
All sound register access ($900A-$900E) lives in `sound.s` behind `snd_init`, `snd_play` (A = effect),
`snd_tick` (once per frame); `snd_select` switches the chip. All SID access lives in `sid.s`.

## Test hooks and state variables

All names are in `build/hellshaft.lbl`. **All positions are in PIXELS** relative to the top left of the maze
area (x 0..175, y 0..159; screen row = y/8 + 1); `x,y` is the top left pixel of the 16x16 figure (a shot is an
8x8 picture). Logical cell = (x/16, y/16); an object is aligned to a cell when both coordinates are multiples of
16. Objects only move along the cell lanes, so at least one coordinate is always a multiple of 16.

| Label | Meaning |
|---|---|
| `game_state` (zp $26) | 0 title, 1 playing, 2 level clear, 3 game over |
| `level` (zp $27), `e_left` (zp $28) | level number; creatures still to kill (alive plus not yet emerged) |
| `frame` (zp $24), `frame_hi` | logic tick counter (50 per second) |
| `p_x p_y p_dir p_frame p_lives p_alive` | index 0 = player 1, 1 = player 2. dir 0 up, 1 down, 2 left, 3 right. alive 0 out, 1 alive, 2 dying. `p_frame` = figure frame number (`FR_` numbers in `build/figures.inc`) |
| `p_score` | 3 BCD bytes per player, least significant first (6 digits); `hi_score` 3 bytes |
| `p_inv p_joined p_fire p_danim p_dtimer` | invulnerability ticks, joined flag, firing pose ticks, death frame and its timer |
| `f_spl f_spi f_acc f_dist` | per figure (index 0-1 troopers, 2-6 creatures) - speed fraction and integer part (8.8 fixed point pixels per tick), fraction accumulator, pixels walked (the animation frame follows it) |
| `s_active s_x s_y s_dir` | player shot, index = owner (pixels of the 8x8 picture) |
| `e_x e_y e_dir e_kind e_alive e_frame` | creatures 0..4. kind 0 wanderer, 1 hunter, 2 spitter. alive 0 free, 1 alive, 2 bursting |
| `es_active es_x es_y es_dir` | creature (spitter) shot, index = owner |
| `p1_override`, `p2_override` (zp $4a, $29) | when non-zero they replace the joystick / the keyboard for that player. Same bit layout as the internal input byte: bit0 up, bit1 down, bit2 left, bit3 right, bit4 fire (active high) |
| `rf_cyc`, `tick_cyc` (16 bit) | longest time seen from the sync line to the end of the render pass, and to the end of the whole tick, in cycles (VIA 2 timer 2 is started at the sync line); write 0 to restart the measurement |
| `frame_cyc` (16 bit), `tick_late` | cycles in one video frame (PAL 22152, NTSC 16965), and the number of ticks that ran longer than a frame (that tick then takes two frames) |
| `tick_lost`, `ntsc_miss` | NTSC pacing - times the frame credit overflowed (real lost time, counts up to 255), and whole frames the last tick swallowed |
| `spawn_block`, `kb_g` | ticks a creature was held back by a trooper near the nest; keyboard rows that are only ghosts of a held column 7 key while joystick right is held |
| `d_on d_x d_y d_fr d_col`, `r_on r_x r_y r_fr r_col` | per render slot (0-1 troopers, 2-6 creatures, 7-13 shots) - the wanted picture and the picture that is on the screen. `d_x d_y d_fr` are only other names of the logic arrays (`p_x`, `e_x`, `s_x`, `es_x` ... follow each other), `d_on` of the shots is `s_active` |

`test/vice_bin.py` is the VICE binary monitor client (adapted for xvic, with a start-up retry); the test suite below drives the emulator through it.
Scratch output (`build/xvic.out`, `build/shot_*.png`) is not part of the product and is ignored by git.

## How it works, briefly

* One logic tick per frame in a SEI main loop. The loop waits for a fixed `$9004` line just below the picture
  (`sync_line`, PAL $84, NTSC $76), starts a cycle timer, runs the render code first (the beam is below the
  picture), then reads the inputs and runs the game logic for the next frame. If render plus logic take longer than
  a frame, the next tick starts one frame late (`tick_late` counts them) - the game then runs a little slower for
  that tick. NTSC has 60 frames a second, and the logic runs at 50 ticks a second on both (a deliberate departure
  from "one tick per video frame" - without it the NTSC game would run 20 % faster than PAL, as all speeds are per
  tick). The pacing is a credit: every NTSC frame earns 5, a tick costs 6, so a frame without a tick follows every fifth
  tick; frames that a long tick swallows (`ntsc_miss`) are paid back as credit (cap 11, the overflow is counted in
  `tick_lost`), so one busy tick does not slow the game down for good. There is no render budget and nothing is
  deferred: the render pass draws exactly the state of the tick, see "Timing".
* Walls are edge bits per logical cell (N=1 S=2 W=4 E=8). A background map holds the character code of every
  maze position (about 10 wall pieces, floor decals).
* Movement - speeds are 8.8 fixed point pixels per tick. A figure walks whole pixels, one at a time, for the
  integer part plus a carry from the fraction accumulator. Before each pixel: if it stands on a cell (both
  coordinates multiples of 16), the trooper takes the buffered or held direction if the wall bits allow it, or
  stops at a wall; a creature picks its next direction; between cells a trooper can only reverse. So turns happen
  exactly on cells and nothing overshoots. Shots walk up to 4 pixels per tick, testing the wall bit once per
  character on the leading pixel. Collisions are by pixel distance (figure against figure within 10 pixels on
  both axes, a shot's centre point inside the 16x16 figure); a shot is at most 4 pixels per tick, so it cannot
  tunnel through a 15 pixel wide figure.
* Software sprites - an object covers 2x2, 3x2 (walking sideways, x offset) or 2x3 (walking up/down) characters;
  every figure owns 6 dynamic characters, every shot 2. For an object whose position or frame changed, each
  character is composited as `bitmap of the background character OR the figure frame shifted by the sub-character
  offset`. A vertical shift is only an offset into the frame data (stored with zero padding); a horizontal shift
  uses 256 byte lookup tables ($2100-$2EFF), with the shifting loop self-modified for the addresses. The screen
  and colour cells are rewritten only when the footprint changes; the background characters are put back where
  an object left, and neighbours that overlap are drawn again (troopers over creatures over shots). Where a
  figure stands on a wall piece, that piece takes the figure's colour for as long as it stays there (one colour
  per character cell).

## What has been tested

Run everything with `test/run_tests.sh` (python3 standard library only; the wrapper uses `timeout -k 5 600`; it needs
the built `build/hellshaft.prg`, so run `./build.sh` first). `test/run_tests.py [numbers]` runs single tests. The exit
code is 0 only if every test passes. Emulator only: VICE 3.10 `xvic`, headless, `-memory all`, warp mode.

Method: the machine is stopped once per logic tick by an execute checkpoint on the label `ml_go`, so a run is
reproducible: the game seeds its random numbers from the frame counter and the raster line at the moment fire is pressed (so a real game differs every time), and the tests overwrite that seed and the frame counter right after the game has started (`Sim.reseed`), so the same inputs always give the same game - test 13 checks this by running the same seeded random play twice. About 1300 ticks per second. At each stop the tests set the inputs and read RAM.
Player 1 is driven through the VICE joyport command (the real joystick read path, including right through VIA 2),
player 2 through the `p2_override` hook. The picture is checked pixel by pixel against an independent model that is
built from `art/mazes.txt`, the frame data and the wanted positions. `display-get` returns nothing in headless mode,
so the PNG files are drawn from screen RAM, colour RAM and the VICE character ROM.

| # | Test | What it checks |
|---|---|---|
| 1 | boot | the PRG boots on PAL and NTSC to the title screen, the stack and the main loop are sane |
| 2 | start | joystick fire starts the game, level 1 layout and HUD on the screen |
| 3 | P1 walk | 4 directions with the joystick, walls, turns only on cells, one pixel per tick steps, animation follows distance walked, pixel exact picture |
| 4 | P2 walk | the same through `p2_override` |
| 5 | shooting | both players' shots, kills and score, wall stops, a trooper's shot never hurts a trooper |
| 6 | win | the last creature clears the level, levels 2-13 layouts and colours |
| 7 | lose | lives, invulnerability, game over, back to the title, new game |
| 8 | soak (PAL) | 9000 ticks (3 emulated minutes) of random play with a fixed seed: lane and wall checks, no jumps, BCD scores, the frame counter advances exactly once per tick, every shot's drawn pixels (not a computed tip) are off the walls and run at pixels 8-9 of the cell across the flight (the middle of the corridor), after every render pass every slot shows exactly the state the tick started with (on or off, x, y, frame, colour), a pixel exact picture of what has been drawn every 50 ticks, stack pointer, kills and level clears, game over and restart, plus tick timing |
| 9 | static | maze connectivity (closed border, no dead ends, symmetric walls), `maze_data` in the PRG equals the art, PRG header, no use of the VIC/VIA registers the game must not touch, and the keyboard matrix used in `input.s` against the decode table of the KERNAL ROMs |
| 10 | screenshots | writes `build/title.png`, `build/game.png`, `build/sprites.png` and checks they are valid PNG files with the expected content |
| 11 | soak (NTSC) | 3000 ticks of the same random play on the NTSC model, timing with the independent clock |
| 12 | regressions | a restart from `start` clears the test hooks `p1_override` / `p2_override` and the whole variable area (hooks poked to the values BASIC leaves behind, junk poked beyond the first page of variables); `spawn_gap` and `spit_cooldown` over levels 1-99 against a model (no 8 bit wrap); the last creature dying while the other trooper is dying with no life left (no level clear, no stale death animation in the next maze, game over only after the animation) |
| 14 | review fixes | creature speed rises over levels 1-10 and then stays; the score stops at 999999; a trooper camping in the nest delays a creature about 100 ticks, not for ever; a spit shot survives its creature slot being reused; a blood decal invalidates only the drawn slots on its four characters; `input.s` never drives PB7 and applies the ghost rows |
| 13 | determinism | the seeded random play run twice gives the same digest of every tick's positions, scores and states, and another seed gives a different one |
| 15 | SID menu | VIC is the default and VIC mode never writes to $9800-$9FFF; both players can step through the chips; the choice survives a game |
| 16 | SID registers | every effect at $9800 and at $9C00: control, frequency, pulse width and envelope registers after every tick equal the scripts; the VIC voices stay off; nothing is written to the other I/O block; the SID is silent after switching back |
| 17 | SID in play | the same 1500 tick game with VIC and with SID sound ends the same, and the worst tick is at most 1000 cycles longer (measured: no difference) |

Environment variables: `SOAK_TICKS` (default 9000), `NTSC_TICKS` (3000), `SOAK_FIRE` (fire probability, 0.35), `SOAK_SEED` (input seed, default 2);
`SOAK_DEBUG=1` prints the slots near a wrong cell and the last ticks. `test/profile_tick.py [ticks] [level] [model]`
is a cycle profiler (per routine, from the VIA 2 timer).

Mutation check (done once by hand, not part of the suite): 14 injected bugs (player speed, shot speed, points,
start lives, creature count, the keyboard column of W, the shot wall mask, a missing background restore, the nest
position, invulnerability time, game over time, level bonus, a wrong wall bit, a dead end in the art) were each
caught by at least one test (one more mutation of the art turned out to be a valid maze and was dropped).

**Timing.** The requirement is one logic tick per video frame on PAL and NTSC (22152 and 16965 cycles). The render has no
budget any more (the earlier version deferred slot updates when the tick was busy, which made figures lag and tear and hid
the real cost from the tests). A render pass only redraws slots whose picture, position or colour changed, a slot whose
footprint grew is only overlaid, and the overlay pass redraws neighbouring slots in rank order. The tests measure with an
independent clock (VIA 2 timer 1, started by the test, free running) so the game's own counters are not trusted:

* PAL, 9000 ticks: 24 of 7025 steady ticks (0.3 %) took two frames, none three; the 7025 ticks took 7049 frames. Test 8
  asserts at most 0.5 % two-frame ticks, none longer, and at most 1 % more frames than ticks.
* NTSC, 3000 ticks: 109 of 2545 steady ticks (4 %) are longer than a frame; the credit pacing turns this into 3116 frames
  for 2545 ticks against the ideal 3054, that is the game runs about 2 % slow on NTSC in the busiest scenes (level 3
  and 4 with seven objects on the screen). **The "one tick per frame, never late" requirement is not met on NTSC**: the
  mean tick there is about 14-15K cycles, but the busy ones reach 20-25K. Test 11 asserts at most 4 % over the ideal and no
  tick of four frames.

Known leftovers: the logic after the render can touch the HUD rows while the beam is on them (a one-frame glitch in the
score digits at most); the render of a busy tick can run into the next frame's picture (a tick longer than the frame
leaves the VIC beam on rows that are being rewritten, so a figure can tear for one frame on NTSC).

**Not tested**: real hardware, a real joystick and real key presses (only the joyport and the `p2_override` hook were
exercised, plus the static check of the keyboard matrix against the KERNAL), sound by ear (only that the effects
play without errors), levels beyond 10 in the random soak (levels 2-13 are only checked by the win test),
a 3K-only expansion, how the game feels with a real stick.

## Hearing the sounds without a VIC-20

    tools/render_sounds.sh

assembles `tools/sndtest.s` (the real `src/sound.s` driver, one effect at a time) and records each effect in
xvic (PAL) to `build/sounds/*.wav`: shot, hit, death, level clear, game over, enemy shot, join, and the ambient
pulse with many creatures and with one creature left. Each effect is played three times. This is VICE's VIC-I
emulation, not a recording of a real machine.

The `sid_*.wav` files are the SID effects. xvic 3.10 emulates the registers of a SID cartridge but its sound output stayed
silent with it, so they are recorded in x64sc (6581, 985 kHz) from the same, unchanged `src/sid.s`.

## SID sound

The game can play its effects on a SID, or a SID replacement such as a SwinSID, connected to the expansion port.
There is no automatic detection: a SwinSID cannot be read back, so choose the chip on the title screen.
Without a SID, stay on VIC. Do not choose a SID address that another cartridge (serial, RAM, clock...) uses.

Hardware, from published pinouts, **not tried on a real machine**:

* The VIC-20 has no SID socket. An adapter on the expansion port is needed: D0-D7, A0-A4, R/W, /RES, phi 2, and as chip
  select /I/O2 ($9800-$9BFF, menu `SID $9800`) or /I/O3 ($9C00-$9FFF, menu `SID $9C00`). VICE uses the same two addresses.
* The port supplies only +5 V. A real 6581 also needs +12 V and an 8580 +9 V. Whether a given SwinSID runs from 5 V alone
  depends on the board, check its documentation.
* The port has no audio line: the SID's audio output needs its own wire to an amplifier or a mixer.
* Clock: phi 2 of a PAL VIC-20 is 1.108 MHz, not the 0.985 MHz of a C64, so a real SID on phi 2 sounds two semitones
  higher. A SwinSID has its own crystal; it should keep the C64 pitch. Whether it follows the faster bus is not tested.

## Not done (next steps)

* Cheaper rendering so that busy NTSC ticks also fit in a frame (the main open point) - pre-shifted frame tables
  (about 6K), a faster vertical composite (`comp_fv` and `comp_h` are about half of the render), a cheaper
  footprint-change event, and a cheaper score/HUD redraw (it is part of the logic spikes).
* The game needs the 16K expansion (the PRG ends at $5E9D, so 8K does not fit); the 3K-only machine is not supported.
* Art and look (review notes, not done) - figures are 16x16 inside 16x16 cells whose pixels 0-1 are the north / west
  wall lines, so a figure overlaps the wall lines by up to 2 pixels (the corridor is really 14 pixels wide; fixing it
  means redrawing 36 of the 54 frames at 14x14); the spitter and the hunter read as cute rather than infernal; the
  last two death frames are a single-colour heap; the title emblem is only 6 x 4 characters; the colour of a figure is one
  per character, so the figures in the start corners clash with the wall colour; the 4 layouts are mirror symmetric.
  (Done after review: the troopers start in the top corners, the lives are under the maze; creature speeds rise up to
  level 10; a trooper camping at the nest delays the next creature only for 100 ticks.)
* A second joystick through a user-port adapter (player 2 uses the keyboard).
* Hand-tuned layouts and more art polish; blood decals are skipped where a wall piece occupies the character.

## License

Copyright (C) 2026 Tero Maaranen

GNU General Public License, version 3 or later (see `LICENSE`). You may use, change and build upon the code,
graphics, maze layouts and sounds, but if you distribute a changed version you must offer its source to others
under the same license. The program comes with no warranty.
