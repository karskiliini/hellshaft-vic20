; ---------------------------------------------------------------------------
; HELLSHAFT - an original raw two-player co-operative maze shooter for the Commodore VIC-20
; (16K or more RAM expansion). Loads at $1201 with a BASIC stub - 10 SYS8192.
;
; Memory map
;   $1201        BASIC stub
;   $1300        game variables (zero padded area of the PRG)
;   $1500        background character map, 22 x 20
;   $1C00-$1FFF  custom character set (128 characters; codes 128-255 show the ROM set)
;   $2000        code and data
; The game runs with interrupts disabled, one logic tick per video frame (raster sync on $9004).
; ---------------------------------------------------------------------------

#include "defs.s"
#include "chars_equ.inc"

        * = $11ff
        .word $1201             ; PRG load address
basic:
        .word basic_end         ; next line pointer
        .word 10                ; line number
        .byte $9e,"8192",0      ; SYS 8192
basic_end:
        .word 0
        .dsb $1300-*,0
#include "vars.s"
        .dsb $1500-*,0          ; (build error if the variables outgrow their area)
        .dsb $1700-*,0          ; background map ($1500-$16b7) - zero padding
#include "sid.s"                ; the SID driver uses the free RAM below the character set
        .dsb $1c00-*,0          ; (build error if the SID driver outgrows its area)
#include "charset.s"
        * = $2000
        jmp start
        .dsb $2100-*,0
#include "shifts.inc"           ; 14 pages of shift lookup tables - $2100-$2eff
        .dsb $2f00-*,0

start:
        sei
        cld
        ldx #$ff
        txs
        lda #$cf                ; screen at $1000, characters at $1C00 (128..255 wrap to the ROM set)
        sta VIC_CHARS
        lda #$08                ; black background and border; $9000-$9003 are left alone
        sta VIC_COLOUR
        lda #0
        ldx #2
st_zp:
        sta $00,x               ; clear the zero page ($02-$7f) - this also clears the test hooks p1_override and
        inx                     ; p2_override, which a BASIC program that ran before us may have left non-zero
        cpx #$80
        bne st_zp
        tax
st_clr:
        sta vars_start,x        ; clear the whole variable area (the two pages $1300-$14ff - vars.s is
        sta vars_start+256,x    ; larger than one page, so one page would leave the tail with load-time junk)
        inx
        bne st_clr
        lda #$a7
        sta rng
        jsr detect_video
        jsr snd_init
        jsr title_enter
main_loop:
        jsr wait_frame
        lda #$ff                ; start the cycle counter at the sync line (timing probes)
        sta VIA2_T2L
        sta VIA2_T2H
        lda is_ntsc
        beq ml_go
        ; NTSC has 60 frames a second but the game runs 50 ticks a second. Every frame earns 5 credits and a tick costs 6,
        ; so on 5 frames of 6 a tick runs and on the sixth the machine idles. A tick that overran its frame (the frames
        ; it swallowed are in ntsc_miss) earns the credits of those frames too - the frame it swallowed takes the place of
        ; the idle frame, so a busy tick does not make the game slower. The credit is capped at 11; credit beyond that is
        ; lost time (tick_lost counts it - that is the only way the game gets slower than 50 ticks a second).
        ldx ntsc_miss
        lda #0
        sta ntsc_miss
        lda ntsc_cnt
nl_add:
        clc
        adc #5
        dex
        bpl nl_add
        cmp #12
        bcc nl_cap
        lda #11
        ldx tick_lost
        cpx #255
        beq nl_cap
        inc tick_lost
nl_cap:
        cmp #6
        bcc nl_idle
        sbc #6                  ; (carry is set)
        sta ntsc_cnt
        jmp ml_go
nl_idle:
        sta ntsc_cnt
        jmp main_loop
ml_go:
        lda game_state
        beq ml_norender
        jsr render_frame        ; first thing after the raster sync - the beam is below the picture
ml_norender:
        jsr read_inputs
        jsr rand                ; keep the random state moving
        inc frame
        bne ml_nf
        inc frame_hi
ml_nf:
        jsr run_state
        jsr snd_tick
        jsr tick_probe
        jmp main_loop

; tick_probe - the whole tick so far (render, input, logic, sound) in cycles - keep the longest and count the
; ticks that were longer than a video frame (those would make the game miss a frame)
tick_probe:
        jsr tm_read
        lda zp_t1
        cmp frame_cyc+1
        bcc tp_fit
        bne tp_late
        lda zp_t0
        cmp frame_cyc
        bcc tp_fit
tp_late:
        lda tick_late
        cmp #255
        beq tp_fit
        inc tick_late
tp_fit:
        lda zp_t1
        cmp tick_cyc+1
        bcc tp_ret
        bne tp_new
        lda zp_t0
        cmp tick_cyc
        bcc tp_ret
tp_new:
        lda zp_t0
        sta tick_cyc
        lda zp_t1
        sta tick_cyc+1
tp_ret:
        lda is_ntsc
        beq tp_done
        ldx #0                  ; NTSC - how many whole video frames did this tick swallow? (at most 2 are counted)
tp_miss:
        lda zp_t0
        cmp frame_cyc
        lda zp_t1
        sbc frame_cyc+1
        bcc tp_mdone            ; the time since the sync line is below one frame
        lda zp_t0
        sec
        sbc frame_cyc
        sta zp_t0
        lda zp_t1
        sbc frame_cyc+1
        sta zp_t1
        inx
        cpx #2
        bcc tp_miss
tp_mdone:
        stx ntsc_miss
tp_done:
        rts

; wait_frame - leave the sync raster line if we are still on it, then wait for it again
wait_frame:
wf_leave:
        lda VIC_RASTER
        cmp sync_line
        beq wf_leave
wf_wait:
        lda VIC_RASTER
        cmp sync_line
        bne wf_wait
        rts

; detect_video - PAL has 312 lines ($9004 reaches 155), NTSC 261 lines (it stops at 130)
detect_video:
        lda #0
        sta zp_t0
        sta zp_t1
        sta zp_t2               ; highest raster value seen
dv_loop:
        lda VIC_RASTER
        cmp zp_t2
        bcc dv_no
        sta zp_t2
dv_no:
        inc zp_t0
        bne dv_loop
        inc zp_t1
        lda zp_t1
        cmp #20                 ; 20 * 256 loops of ~14 cycles = about 4 PAL frames
        bne dv_loop
        lda #0
        sta is_ntsc
        lda #$84                ; PAL - just below the picture (the display ends at $9004 = 130)
        sta sync_line
        lda #<22152             ; 312 lines of 71 cycles
        sta frame_cyc
        lda #>22152
        sta frame_cyc+1
        lda zp_t2
        cmp #140
        bcs dv_done
        lda #1
        sta is_ntsc
        lda #$76                ; NTSC - just below the picture (the display ends at 117, the frame at 130)
        sta sync_line
        lda #<16965             ; 261 lines of 65 cycles
        sta frame_cyc
        lda #>16965
        sta frame_cyc+1
dv_done:
        rts

run_state:
        lda game_state
        beq rs_title
        cmp #1
        beq rs_play
        cmp #2
        beq rs_clear
        jmp over_tick
rs_title:
        jmp title_tick
rs_play:
        jmp play_tick
rs_clear:
        jmp clear_tick

; ---------------------------------------------------------------------------
; title screen
; ---------------------------------------------------------------------------
title_enter:
        lda #0
        sta game_state
        sta title_armed
        sta snd_pace
        sta e_spawn
        sta e_left
        sta s_active
        sta s_active+1
        sta p_alive
        sta p_alive+1
        ldx #4
te_e:
        sta e_alive,x
        sta es_active,x
        dex
        bpl te_e
        lda #1
        sta freeze
        sta title_dir           ; a direction still held from the game must be released first
        jsr forget_slots
        jsr clear_screen
        jsr show_sound
        ; the emblem - six by four custom characters
        lda #0
        sta zp_t2               ; emblem row
te_row:
        ldx zp_t2
        lda emb_colour,x
        sta zp_pcol
        lda zp_t2
        asl
        sta zp_t0
        asl
        clc
        adc zp_t0               ; row * 6
        sta zp_t3
        lda #0
        sta zp_t1               ; emblem column
te_col:
        lda zp_t3
        clc
        adc zp_t1
        clc
        adc #CH_EMB
        pha
        lda zp_t1
        clc
        adc #8                  ; screen column
        tax
        lda zp_t2
        clc
        adc #1                  ; screen row
        tay
        pla
        jsr plot
        inc zp_t1
        lda zp_t1
        cmp #EMB_COLS
        bne te_col
        inc zp_t2
        lda zp_t2
        cmp #EMB_ROWS
        bne te_row
        ldx #<t_name
        ldy #>t_name
        jsr print_msg
        ldx #<t_sub
        ldy #>t_sub
        jsr print_msg
        ldx #<t_p1a
        ldy #>t_p1a
        jsr print_msg
        ldx #<t_p1b
        ldy #>t_p1b
        jsr print_msg
        ldx #<t_p2a
        ldy #>t_p2a
        jsr print_msg
        ldx #<t_p2b
        ldy #>t_p2b
        jsr print_msg
        ldx #<t_join1
        ldy #>t_join1
        jsr print_msg
        ldx #<t_join2
        ldy #>t_join2
        jsr print_msg
        ldx #<t_fire
        ldy #>t_fire
        jsr print_msg
        ldx #<t_hi
        ldy #>t_hi
        jsr print_msg
        lda #<hi_score
        sta gp
        lda #>hi_score
        sta gp+1
        lda #13
        sta hx
        lda #20
        sta hy
        lda #7
        sta zp_pcol
        jsr draw_bcd3
        rts

t_name: .byte 6,6,2,"HELLSHAFT",0
t_sub:  .byte 0,7,6,"TWO TROOPERS, NO MERCY",0
t_p1a:  .byte 0,9,P1_COL,"PLAYER 1  JOYSTICK",0
t_p1b:  .byte 0,10,1,"  STICK MOVES, FIRE",0
t_p2a:  .byte 0,12,P2_COL,"PLAYER 2  KEYBOARD",0
t_p2b:  .byte 0,13,1,"  WASD MOVE, SPACE",0
t_join1:.byte 0,15,1,"BLAST THE DEMONS.",0
t_join2:.byte 0,16,1,"FIRE JOINS ANY TIME.",0
t_fire: .byte 4,18,7,"FIRE TO START",0
t_hi:   .byte 4,20,1,"HI-SCORE",0

; the sound chip menu (row 22). SID is never detected - a SwinSID cannot be read back - so the player chooses.
t_snd_lo: .byte <t_snd0,<t_snd1,<t_snd2
t_snd_hi: .byte >t_snd0,>t_snd1,>t_snd2
t_snd0: .byte 1,22,3,"< > SOUND: VIC      ",0
t_snd1: .byte 1,22,5,"< > SOUND: SID $9800",0
t_snd2: .byte 1,22,5,"< > SOUND: SID $9C00",0

show_sound:
        ldy snd_mode
        ldx t_snd_lo,y
        lda t_snd_hi,y
        tay
        jmp print_msg

; title_sound - left / right (either player) steps through the sound chips and plays a sample on the new one
title_sound:
        lda in_p
        ora in_p+1
        and #IN_LEFT+IN_RIGHT
        tax
        lda title_dir
        stx title_dir
        bne tso_ret              ; wait for the release
        txa
        beq tso_ret
        ldy snd_mode
        and #IN_RIGHT
        beq tso_left
        iny
        cpy #3
        bcc tso_set
        ldy #0
        beq tso_set
tso_left:
        dey
        bpl tso_set
        ldy #2
tso_set:
        tya
        jsr snd_select
        jsr show_sound
        lda #SND_CLEAR
        jmp snd_play
tso_ret:
        rts

title_tick:
        jsr title_sound
        ; the flames lick - the colour of the emblem's bottom row flickers
        lda frame
        lsr
        lsr
        sta zp_t0
        ldy #0
tt_flame:
        tya
        clc
        adc zp_t0
        and #1
        beq tt_fa
        lda #7
        jmp tt_fb
tt_fa:
        lda #2
tt_fb:
        sta COLRAM+22*4+8,y
        iny
        cpy #6
        bne tt_flame
        ; blink "FIRE TO START" - colour RAM only
        lda frame
        and #16
        beq tt_c1
        lda #7
        jmp tt_c2
tt_c1:
        lda #1
tt_c2:
        ldy #4
tt_col:
        sta COLRAM+22*18,y
        iny
        cpy #17
        bne tt_col
        ; fire starts the game, but only after every fire button was released once
        lda in_p
        ora in_p+1
        and #IN_FIRE
        bne tt_pressed
        lda #1
        sta title_armed
        rts
tt_pressed:
        lda title_armed
        beq tt_ret
        lda in_p
        and #IN_FIRE
        beq tt_nop1
        lda #1
tt_nop1:
        sta zp_t0               ; join mask - bit0 player 1, bit1 player 2
        lda in_p+1
        and #IN_FIRE
        beq tt_nop2
        lda zp_t0
        ora #2
        sta zp_t0
tt_nop2:
        lda zp_t0
        jmp game_start
tt_ret:
        rts

; ---------------------------------------------------------------------------
; starting a game and a level
; ---------------------------------------------------------------------------
; game_start - A = join mask (bit0 player 1, bit1 player 2)
game_start:
        pha
        lda #0
        ldx #5
gs_sc:
        sta p_score,x
        dex
        bpl gs_sc
        sta p_joined
        sta p_joined+1
        sta p_lives
        sta p_lives+1
        sta p_alive
        sta p_alive+1
        sta p_fbtn
        pla
        lsr
        bcc gs_no1
        pha
        lda #1
        sta p_joined
        sta p_fbtn
        lda #START_LIVES
        sta p_lives
        pla
gs_no1:
        lsr
        bcc gs_no2
        lda #1
        sta p_joined+1
        sta p_fbtn+1
        lda #START_LIVES
        sta p_lives+1
gs_no2:
        lda #1
        sta level
        lda frame
        eor VIC_RASTER
        ora #1
        sta rng                 ; the moment of the key press seeds the random numbers
        lda #SND_JOIN
        jsr snd_play
        ; fall through

; level_begin - build and draw the maze for `level`, reset creatures, put the troopers at their corners
level_begin:
        jsr set_level_data
        jsr build_bg
        jsr clear_screen
        jsr draw_bg
        jsr forget_slots
        lda #0
        sta freeze
        sta s_active
        sta s_active+1
        sta spawned
        ldx #4
lb_e:
        sta e_alive,x
        sta es_active,x
        dex
        bpl lb_e
        ldx #1
lb_p:
        lda p_lives,x
        bne lb_pl
        sta p_alive,x           ; no lives left - the trooper is out (also ends a death animation that was still
        sta p_danim,x           ; running when the level was cleared, so it cannot leave a pool in the new maze)
        beq lb_pn
lb_pl:
        jsr spawn_player
lb_pn:
        dex
        bpl lb_p
        lda level
        clc
        adc #4
        cmp #17
        bcc lb_cap
        lda #16                 ; at most 16 creatures per level
lb_cap:
        sta e_left
        sta e_spawn
        lda #40
        sta spawn_timer
        lda #0
        sta spawn_block
        lda #1
        sta hud_dirty
        sta game_state
        jsr draw_hud
        rts

; ---------------------------------------------------------------------------
; playing
; ---------------------------------------------------------------------------
play_tick:
        jsr update_players
        jsr update_shots
        jsr update_enemies
        jsr collide
        lda e_left
        sta snd_pace
        jsr check_progress
        lda hud_dirty
        beq pt_nohud
        jsr draw_hud
pt_nohud:
        rts

; check_progress - level cleared? everybody out?
check_progress:
        lda game_state
        cmp #1
        bne cp_done
        ; a trooper is still in the game when he stands (1) or is dying with a life left (he will respawn).
        ; One who is dying with no life left is already out.
        lda #0
        sta zp_t0               ; counts the troopers whose last death animation is still running
        ldx #1
cp_in:
        lda p_alive,x
        cmp #1
        beq cp_alive
        cmp #2
        bne cp_inn
        lda p_lives,x
        bne cp_alive
        inc zp_t0
cp_inn:
        dex
        bpl cp_in
        lda zp_t0
        bne cp_done             ; nobody stands, but the last one is still dying - the game ends when it is over
        ; both troopers are out
        lda #3
        sta game_state
        lda #0
        sta snd_pace
        sta st_timer+1
        sta msg_done
        lda #200
        sta st_timer
        lda #SND_OVER
        jmp snd_play
cp_alive:
        lda e_left
        bne cp_done
        ldx #4
cp_e:
        lda e_alive,x
        bne cp_done             ; wait for the last burst to finish
        dex
        bpl cp_e
        ; level cleared
        lda #2
        sta game_state
        lda #0
        sta snd_pace
        sta st_timer+1
        sta msg_done
        lda #150
        sta st_timer
        ldx #1
cp_bonus:
        lda p_alive,x
        cmp #1
        bne cp_nb
        lda #$00
        sta zp_sa
        lda #$05                ; 500 points for each trooper still standing
        sta zp_sb
        stx zp_i
        jsr add_score
        ldx zp_i
cp_nb:
        dex
        bpl cp_bonus
        lda #SND_CLEAR
        jmp snd_play
cp_done:
        rts

msg_clear: .byte 5,10,1,"LEVEL CLEAR!",0
msg_over:  .byte 6,10,2,"GAME OVER",0
msg_blank: .byte 0,10,1,"                      ",0

; show_msg - print the state's message once, after the last picture was rendered, then freeze the picture
show_msg:
        lda msg_done
        bne sm_ret
        lda #1
        sta msg_done
        sta freeze
        jsr draw_hud
        lda game_state
        cmp #2
        beq sm_clear
        ldx #<msg_over
        ldy #>msg_over
        jmp print_msg
sm_clear:
        ldx #<msg_clear
        ldy #>msg_clear
        jmp print_msg
sm_ret:
        rts

clear_tick:
        jsr show_msg
        lda st_timer
        bne ct_dec
        dec st_timer+1
ct_dec:
        dec st_timer
        lda st_timer
        ora st_timer+1
        bne ct_done
        lda level
        cmp #MAX_LEVEL
        bcs ct_nolvl
        inc level
ct_nolvl:
        jmp level_begin
ct_done:
        rts

over_tick:
        jsr show_msg
        lda st_timer
        bne ot_dec
        dec st_timer+1
ot_dec:
        dec st_timer
        lda st_timer
        ora st_timer+1
        bne ot_done
        jmp title_enter
ot_done:
        rts

#include "input.s"
#include "levels.s"
#include "render.s"
#include "players.s"
#include "enemies.s"
#include "sound.s"
