; ---------------------------------------------------------------------------
; HELLSHAFT - game variables. They live in the zero padded area of the PRG ($1300..$14ff),
; so they are zero at load; start clears them again. Names are stable and listed in the README.
;
; All positions are in PIXELS relative to the top left corner of the maze area (176 x 160 pixels,
; screen row = pixel y / 8 + 1). A figure is 16 x 16 pixels, x,y = its top left pixel; it is aligned to
; a logical cell when both coordinates are multiples of 16 (cell = x / 16, y / 16).
; Speeds are 8.8 fixed point pixels per tick - f_spi (whole pixels) and f_spl (fraction) - and f_acc
; collects the fraction.
;
; The figure arrays p_x/e_x, p_y/e_y and p_dir/e_dir follow each other directly, so "figure slot" 0-1 are the
; troopers and 2-6 the creatures (p_x indexed by 2 + creature index is e_x). The shot arrays work the
; same way - s_* index 0-1 are the trooper shots, 2-6 the creature shots (es_* = s_* + 2).
; ---------------------------------------------------------------------------
vars_start:
; ---- the 14 render slots - 0-1 troopers, 2-6 creatures, 7-8 trooper shots, 9-13 creature shots. The arrays of the
; troopers, the creatures and the shots follow each other, so the same index is valid for them all and the render
; code reads the wanted picture straight from them (d_x, d_y, d_fr, d_on below are only other names).
p_x:        .dsb 2,0
e_x:        .dsb 5,0            ; (must follow p_x)
s_x:        .dsb 2,0            ; shots - top left pixel of the 8 x 8 bolt picture (must follow e_x)
es_x:       .dsb 5,0
p_y:        .dsb 2,0
e_y:        .dsb 5,0            ; (must follow p_y)
s_y:        .dsb 2,0
es_y:       .dsb 5,0
p_frame:    .dsb 2,0            ; figure frame number currently shown (FR_xxx)
e_frame:    .dsb 5,0            ; (must follow p_frame)
sf_fr:      .dsb 7,0            ; frame of every shot, set by the render code for an active shot (bolt frame numbers)
d_on:       .dsb 7,0            ; wanted this frame - figures (the render code sets them); slots 7-13 are s_active below
s_active:   .dsb 2,0
es_active:  .dsb 5,0            ; (must follow s_active)
d_x = p_x
d_y = p_y
d_fr = p_frame
p_dir:      .dsb 2,0            ; 0 up, 1 down, 2 left, 3 right
e_dir:      .dsb 5,0            ; (must follow p_dir)
f_acc:      .dsb 7,0            ; fraction accumulator per figure slot
f_spl:      .dsb 7,0            ; speed, fraction (1/256 pixel per tick)
f_spi:      .dsb 7,0            ; speed, whole pixels per tick
f_dist:     .dsb 7,0            ; pixels walked - the walk animation follows it
; troopers, index 0 = player 1 (joystick), 1 = player 2 (keyboard)
p_alive:    .dsb 2,0            ; 0 out, 1 alive, 2 dying
p_lives:    .dsb 2,0
p_joined:   .dsb 2,0
p_inv:      .dsb 2,0            ; invulnerability ticks left
p_fire:     .dsb 2,0            ; firing pose / muzzle flash ticks left
p_fbtn:     .dsb 2,0            ; fire button was down last tick
p_danim:    .dsb 2,0            ; death animation frame 0..5
p_dtimer:   .dsb 2,0            ; ticks left in this death frame
p_score:    .dsb 6,0            ; 3 BCD bytes per player, least significant byte first
hi_score:   .dsb 3,0
; shots, index 0-1 = trooper shots (owner = trooper), 2-6 = creature shots (owner = creature + 2).
; s_x,s_y = top left pixel of the 8 x 8 bolt picture
s_dir:      .dsb 2,0
es_dir:     .dsb 5,0
; creatures, index 0..4
e_kind:     .dsb 5,0            ; 0 wanderer, 1 hunter, 2 spitter
e_alive:    .dsb 5,0            ; 0 free, 1 alive, 2 bursting
e_timer:    .dsb 5,0            ; ticks left in this burst frame
e_anim:     .dsb 5,0            ; burst frame
e_face:     .dsb 5,0            ; 0 looks left, 1 looks right
e_cool:     .dsb 5,0            ; spitter reload
; render bookkeeping per slot - 0-1 troopers, 2-6 creatures, 7-8 trooper shots, 9-13 creature shots
r_on:       .dsb 14,0           ; drawn
r_x:        .dsb 14,0           ; what is drawn - pixel position, frame, colour
r_y:        .dsb 14,0
r_fr:       .dsb 14,0
r_col:      .dsb 14,0
r_cx:       .dsb 14,0           ; first character column / row it covers and the shape (see render.s)
r_cy:       .dsb 14,0
r_ex:       .dsb 14,0           ; first character column / row after the footprint (r_cx + width, r_cy + height)
r_ey:       .dsb 14,0
r_sh:       .dsb 14,0
d_col:      .dsb 14,0
; timing probes - cycles counted with VIA 2 timer 2 from the sync line (see main.s)
rf_cyc:     .dsb 2,0            ; longest render time seen (cycles)
tick_cyc:   .dsb 2,0            ; longest whole tick seen (render + input + logic + sound)
frame_cyc:  .dsb 2,0            ; cycles in one video frame (PAL 22152, NTSC 16965)
tick_late:  .dsb 1,0            ; ticks that took longer than a video frame (counts up to 255)
tick_lost:  .dsb 1,0            ; NTSC - times the pacing credit ran over its cap, i.e. real lost time (counts up to 255)
ntsc_miss:  .dsb 1,0            ; NTSC - video frames the last tick swallowed beyond its own (0-2)
spawned:    .dsb 1,0            ; creatures emerged so far this level
spawn_block:.dsb 1,0            ; ticks a creature has been kept in the nest because a trooper stood near it
opt_dir:    .dsb 4,0
vars_end:
