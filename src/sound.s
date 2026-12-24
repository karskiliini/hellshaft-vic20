; ---------------------------------------------------------------------------
; sound.s - the ONLY file that touches the VIC sound registers $900A-$900E. (sid.s does the same for a SID.)
; Interface -
;   snd_init          silence everything, set the volume
;   snd_play          A = effect number (SND_xxx in defs.s)
;   snd_tick          call once per logic tick
;   snd_pace          variable - creatures left; > 0 runs the ambient pulse, faster as it falls
;   snd_select        A = sound chip (snd_mode) - silences both chips and switches
; With snd_mode <> 0 the effects go to the SID driver in sid.s and the VIC voices stay silent.
; snd_play clobbers A, X, Y and gp.
;
; Effects are table driven. An effect has two script slots (second may be empty). A script is -
;   voice (0 bass $900A, 1 mid $900B, 2 high $900C, 3 noise $900D), then events of 3 bytes -
;   duration in ticks, start value (1..127, 0 = silence), delta added every tick (signed);
;   a duration of 0 ends the script.
; The effects are deliberately harsh - low growls, noise bursts, a heavy gun thump.
; ---------------------------------------------------------------------------

VIC_V0      = $900a
VIC_VOL     = $900e

snd_init:
        lda #0
        ldx #3
si_loop:
        sta sv_on,x
        sta VIC_V0,x
        dex
        bpl si_loop
        sta snd_pace
        sta snd_ptimer
        sta snd_phase
        lda #$0e
        sta VIC_VOL
        rts

; snd_select - A = 0 VIC-I, 1 SID at $9800, 2 SID at $9C00
snd_select:
        pha
        lda snd_mode
        beq sl_vic
        lda #0
        jsr sid_reset           ; the old SID goes silent, volume 0
sl_vic:
        jsr snd_init
        pla
        sta snd_mode
        beq sl_ret
        tax
        lda sid_page-1,x
        sta sidp+1
        lda #0
        sta sidp
        lda #$0f
        jmp sid_reset
sl_ret:
        rts

; snd_play - A = effect number
snd_play:
        ldx snd_mode
        beq sp_vic
        jmp sid_play
sp_vic:
        asl
        asl                     ; 4 bytes per effect - two script pointers
        tax
        lda eff_table,x
        sta gp
        lda eff_table+1,x
        sta gp+1
        lda eff_table+3,x
        pha
        lda eff_table+2,x
        pha
        jsr snd_start           ; first script (gp)
        pla
        sta gp
        pla
        sta gp+1
        lda gp+1
        beq sp_done             ; no second script
        jsr snd_start
sp_done:
        rts

; snd_start - gp -> script. Takes over the script's voice.
snd_start:
        ldy #0
        lda (gp),y
        tax                     ; voice
        lda gp
        clc
        adc #1
        sta sv_lo,x
        lda gp+1
        adc #0
        sta sv_hi,x
        lda #1
        sta sv_on,x
        lda #1
        sta sv_cnt,x            ; load the first event on the next tick
        lda #0
        sta sv_val,x
        sta sv_dlt,x
        rts

snd_tick:
        ; ambient pulse - a slow heartbeat that speeds up as the creatures get fewer
        lda snd_pace
        beq st_nopulse
        lda snd_ptimer
        beq st_pulse
        dec snd_ptimer
        jmp st_nopulse
st_pulse:
        lda snd_phase
        eor #1
        sta snd_phase
        clc
        adc #SND_PULSE_A
        jsr snd_play
        lda snd_pace
        cmp #19
        bcc st_p_ok
        lda #18
st_p_ok:
        asl
        clc
        adc #6                  ; 8 ticks with one creature .. 42 with many
        sta snd_ptimer
st_nopulse:
        lda snd_mode
        beq st_vic
        jmp sid_tick
st_vic:
        ; run the four voices
        ldx #3
st_voice:
        lda sv_on,x
        beq st_next
        dec sv_cnt,x
        bne st_play
        ; load the next event
        lda sv_lo,x
        sta gp
        lda sv_hi,x
        sta gp+1
        ldy #0
        lda (gp),y
        beq st_end              ; duration 0 = end of script
        sta sv_cnt,x
        iny
        lda (gp),y
        sta sv_val,x
        iny
        lda (gp),y
        sta sv_dlt,x
        lda sv_lo,x
        clc
        adc #3
        sta sv_lo,x
        bcc st_play
        inc sv_hi,x
st_play:
        lda sv_val,x
        beq st_write            ; 0 = silence
        ora #$80
st_write:
        sta VIC_V0,x
        lda sv_val,x
        beq st_next
        clc
        adc sv_dlt,x
        sta sv_val,x
        jmp st_next
st_end:
        lda #0
        sta sv_on,x
        sta VIC_V0,x
st_next:
        dex
        bpl st_voice
        rts

snd_pace:   .byte 0
snd_ptimer: .byte 0
snd_phase:  .byte 0
sv_on:      .byte 0,0,0,0
sv_cnt:     .byte 0,0,0,0
sv_val:     .byte 0,0,0,0
sv_dlt:     .byte 0,0,0,0
sv_lo:      .byte 0,0,0,0
sv_hi:      .byte 0,0,0,0

eff_table:                      ; effect -> script, script (0 = none)
        .word scr_shot_n, scr_shot_b
        .word scr_hit_n, scr_hit_t
        .word scr_die_n, scr_die_t
        .word scr_clear, scr_clear_b
        .word scr_over,  scr_over_n
        .word scr_eshot, 0
        .word scr_join,  scr_join_b
        .word scr_pulse_a, 0
        .word scr_pulse_b, 0

; gun thump - noise crack plus a low boom
scr_shot_n: .byte 3,  3,125,256-4,  8, 60,256-6, 0
scr_shot_b: .byte 0,  2, 70,256-4,  8, 40,256-3, 0
scr_eshot:  .byte 3,  6, 70,  8, 0
; creature hit - wet noise burst and a low growl
scr_hit_n:  .byte 3,  4,110,256-4, 10, 90,256-7, 0
scr_hit_t:  .byte 0,  6, 60,256-2,  8, 45,  2,  8, 38,256-2, 0
; player death - long noise and a falling groan
scr_die_n:  .byte 3, 14,100,256-3, 24, 70,256-2, 0
scr_die_t:  .byte 0, 10, 80,256-5, 14, 40,256-1, 14, 25, 1, 0
scr_clear:  .byte 2,  6, 70, 0,  6, 80, 0,  6, 90, 0,  6,100, 0,  16,115, 0, 0
scr_clear_b:.byte 0,  6, 40, 0,  6, 50, 0,  6, 55, 0,  6, 65, 0,  16, 75, 0, 0
scr_over:   .byte 0, 14, 60, 0, 14, 50, 0, 14, 42, 0, 40, 30,256-1, 0
scr_over_n: .byte 3,  4, 90, 0, 60, 50, 1, 0
scr_join:   .byte 0,  4, 50, 0,  4, 60, 0, 0
scr_join_b: .byte 3,  3, 80,256-8, 0
scr_pulse_a:.byte 0,  3, 40,256-3, 0
scr_pulse_b:.byte 0,  3, 33,256-2, 0
