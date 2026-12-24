; ---------------------------------------------------------------------------
; HELLSHAFT - shared definitions (no code, no output bytes)
; ---------------------------------------------------------------------------

; ---- zero page ------------------------------------------------------------
zp_i        = $02       ; loop index (player / creature)
zp_o        = $03       ; render slot
zp_x        = $04       ; scratch coordinates for set_ptrs
zp_y        = $05
zp_d        = $06       ; direction scratch (fig_can_move)
zp_t0       = $07       ; temporaries
zp_t1       = $08
zp_t2       = $09
zp_t3       = $0a
zp_pcol     = $0b       ; colour for plot
zp_pch      = $0c       ; character for plot
zp_sa       = $0d       ; BCD amount (low byte)
zp_sb       = $0e       ; BCD amount (middle byte)
zp_fx       = $0f       ; cell / pixel position scratch (see the routine that uses it)
zp_fy       = $10
zp_sx       = $11
zp_sy       = $12
mz          = $13       ; pointer to the current maze layout (2)
sp          = $15       ; pointer into screen RAM (2)
cp          = $17       ; pointer into colour RAM (2)
bg          = $19       ; pointer into the background map (2)
gp          = $1b       ; general pointer (2)
fp          = $1d       ; pointer to figure frame data (2)
dp          = $1f       ; pointer to the destination character (2)
srp         = $21       ; pointer to a source character (2)
rng         = $23       ; random state
frame       = $24       ; logic tick counter, low byte
frame_hi    = $25
game_state  = $26       ; 0 title, 1 playing, 2 level clear, 3 game over
level       = $27       ; current level 1..99
e_left      = $28       ; creatures still to kill (alive + not yet emerged)
p2_override = $29       ; test hook - non-zero replaces the keyboard for player 2
in_p        = $2a       ; input byte per player (2 bytes - $2a, $2b)
hud_dirty   = $2c       ; non-zero - redraw the HUD this tick
is_ntsc     = $2d       ; 0 PAL, 1 NTSC (detected at start)
ntsc_cnt    = $2e       ; NTSC - pacing credit (every frame earns 5, a tick costs 6) so logic runs on 5 of every 6 frames
st_timer    = $2f       ; state timer (16 bit - $2f, $30)
e_spawn     = $31       ; creatures that have not emerged from the nest yet
spawn_timer = $32       ; ticks until the next creature may emerge
title_armed = $33       ; title - set once all fire buttons were released
joy_t       = $34       ; input scratch
joy_r       = $35
kb_a        = $36
sync_line   = $37       ; $9004 value that starts a tick (below the picture)
rf_moved    = $38       ; render - something was restored this frame
freeze      = $39       ; non-zero - the render code leaves the picture alone
wallcol     = $3a       ; colour of the wall characters this level
zp_cx       = $3b       ; cell loop variables (build_bg)
zp_cy       = $3c
zp_w        = $3d
zp_m        = $3e
kb_g        = $3f       ; keyboard rows to ignore - column 7 keys shown by the joystick right switch
pm_si       = $40
pm_di       = $41
pm_col      = $42
hx          = $43
hy          = $44
bcd_idx     = $45
opt_cnt     = $46       ; creature direction options
tgt_x       = $47
tgt_y       = $48
msg_done    = $49
p1_override = $4a       ; test hook - non-zero replaces the joystick for player 1 (same bit layout)
zp_n        = $4b       ; pixels left to move this tick
zp_ws       = $4c       ; write_cells - slot
zp_rx       = $4d       ; refresh region (cell coordinates and size)
zp_ry       = $4e
zp_rw       = $4f
zp_rh       = $50
zp_rk       = $51       ; refresh only slots of at least this rank
zp_ri       = $52       ; refresh loop slot
zp_k        = $53       ; render order index
zp_gx       = $54       ; wanted footprint - first character column / row and shape
zp_gy       = $55
zp_sh       = $56
zp_px       = $57       ; composite - pixel position of the object
zp_py       = $58
zp_ox       = $59       ; sub-character offsets
zp_oy       = $5a
zp_ncol     = $5b       ; composite - columns and rows of characters
zp_h        = $5c
zp_c        = $5d
zp_j        = $5e
zp_mo       = $5f
zp_hf       = $60
zs          = $62       ; composite pointers (2 bytes each)
zb          = $64
zb2         = $66
zd          = $68
zd2         = $6a
zdb         = $6c
zp_a        = $6e
zp_e        = $70       ; creature index scratch
zp_rx2      = $72       ; refresh region - first column / row after it
zp_ry2      = $73
zp_n1x      = $74       ; restore_vac - first column / row after the new footprint
zp_n1y      = $75
zp_vac      = $76       ; restore_vac - a cell was given back to the background

title_dir   = $77       ; title - left / right was down last tick (sound menu)
snd_mode    = $78       ; sound chip - 0 VIC-I (default), 1 SID at $9800, 2 SID at $9C00
sidp        = $79       ; base address of the SID (2)

; ---- directions -----------------------------------------------------------
DIR_UP      = 0
DIR_DOWN    = 1
DIR_LEFT    = 2
DIR_RIGHT   = 3

; ---- input byte layout (also used by p2_override) -------------------------
IN_UP       = $01
IN_DOWN     = $02
IN_LEFT     = $04
IN_RIGHT    = $08
IN_FIRE     = $10

; ---- hardware / memory ----------------------------------------------------
VIA1_PA     = $9111     ; joystick - bit2 up, bit3 down, bit4 left, bit5 fire (0 = pressed)
VIA2_PB     = $9120     ; keyboard column select; bit7 = joystick right (0 = pressed)
VIA2_PA     = $9121     ; keyboard rows
VIA2_DDRB   = $9122
VIC_RASTER  = $9004
VIC_CHARS   = $9005
VIC_COLOUR  = $900f
VIA2_T2L    = $9128     ; VIA 2 timer 2 - free running cycle counter for the timing probes
VIA2_T2H    = $9129
SCREEN      = $1000
COLRAM      = $9400
BGMAP       = $1500     ; background character map, 22 x 20 bytes (maze area)
CHARRAM     = $1c00

; ---- game constants -------------------------------------------------------
NEST_X      = 80        ; the nest is logical cell (5,4) - pixel position (80,64)
NEST_Y      = 64
P1_COL      = 3         ; cyan
P2_COL      = 7         ; yellow
START_LIVES = 3
P_SPEED_LO  = $80       ; trooper speed 1.5 pixels per tick (8.8 fixed point)
P_SPEED_HI  = 1
INVULN_TIME = 100       ; 2 s
FIRE_FLASH  = 6
MAX_LEVEL   = 99
SPAWN_PATIENCE = 100    ; ticks a creature waits for a trooper to leave the nest before it emerges anyway

; sound effects (src/sound.s)
SND_SHOT    = 0
SND_HIT     = 1
SND_DEATH   = 2
SND_CLEAR   = 3
SND_OVER    = 4
SND_ESHOT   = 5
SND_JOIN    = 6
SND_PULSE_A = 7
SND_PULSE_B = 8
