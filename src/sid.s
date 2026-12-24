; ---------------------------------------------------------------------------
; sid.s - sound driver for a SID (or SwinSID) fitted to the VIC-20 at $9800 (I/O2) or $9C00 (I/O3).
; The ONLY file that writes to the SID. sound.s calls it when snd_mode is not 0 -
;   sid_reset   A = volume; clears every register, then sets the volume
;   sid_play    A = effect number (SND_xxx)
;   sid_tick    once per logic tick
; The SID is only written, never used as an input (a SwinSID does not support reading registers).
;
; An effect has one or two scripts. A script is -
;   voice (0..2), attack/decay, sustain/release, pulse width high nibble, then events of 6 bytes -
;   duration in ticks, control register, start frequency (16 bit), signed change per tick (16 bit);
;   a duration of 0 ends the script and releases the note.
; A note starts one tick (20 ms) after sid_play. In between the gate is off with the fastest release, so the
; envelope restarts from zero. The script's sustain / release is written after the gate has opened - with a slow
; release and the gate off the SID's rate counter runs past the period of a fast attack and must wrap (33 ms), which
; would swallow the crack at the start of a shot.
; Frequencies are for a SID clock of 985 kHz (PAL C64). A SID clocked by the VIC-20 (1.108 MHz PAL) sounds two
; semitones higher and its envelopes run 12 % faster - harmless for these effects.
; ---------------------------------------------------------------------------

sid_page:   .byte $98,$9c
sid_base:   .byte 0,7,14        ; first register of a voice

sid_reset:
        pha
        lda #0
        ldy #$18
sr_loop:
        sta (sidp),y
        dey
        bpl sr_loop
        ldx #2
sr_v:
        sta sd_on,x
        dex
        bpl sr_v
        pla
        ldy #$18
        sta (sidp),y
        rts

sid_play:
        cmp #SND_PULSE_A
        bcc sdp_go
        ldx sd_on+2             ; the heartbeat never cuts off a creature's shot - skip this beat
        bne sdp_ret
sdp_go:
        asl
        asl
        tax
        lda sid_eff,x
        sta gp
        lda sid_eff+1,x
        sta gp+1
        lda sid_eff+3,x
        beq sid_start           ; only one script
        pha
        lda sid_eff+2,x
        pha
        jsr sid_start
        pla
        sta gp
        pla
        sta gp+1
; sid_start - gp -> script. Takes over the script's voice.
sid_start:
        ldy #0
        lda (gp),y
        tax                     ; voice
        lda gp
        sta sd_lo,x
        lda gp+1
        sta sd_hi,x
        lda #4
        sta sd_pos,x            ; offset of the first event
        lda #2                  ; one tick with the gate off, then the first event
        sta sd_cnt,x
        sta sd_on,x
        ldy sid_base,x
        iny
        iny
        iny
        iny
        lda #0
        sta sd_ctl,x
        sta sd_dl,x
        sta sd_dh,x
        sta (sidp),y            ; control - gate off
        iny
        sta (sidp),y            ; attack / decay
        iny
        sta (sidp),y            ; sustain / release - fastest release
sdp_ret:
        rts

sid_tick:
        ldx #2
        bne sdt_voice           ; (always)
sdt_next:
        dex
        bpl sdt_voice
        rts
sdt_voice:
        lda sd_on,x
        beq sdt_next
        dec sd_cnt,x
        beq sdt_event
        lda sd_ctl,x
        beq sdt_next            ; still waiting for the envelope to fall
        ; slide
        clc
        lda sd_fl,x
        adc sd_dl,x
        sta sd_fl,x
        lda sd_fh,x
        adc sd_dh,x
        sta sd_fh,x
        jmp sdt_freq
sdt_event:
        lda sd_lo,x
        sta gp
        lda sd_hi,x
        sta gp+1
        lda sd_ctl,x
        bne sdt_ev              ; not the first event
        ldy #1
        lda (gp),y
        pha                     ; attack / decay
        iny
        iny
        lda (gp),y              ; pulse width
        ldy sid_base,x
        iny
        iny
        iny
        sta (sidp),y
        iny
        iny
        pla
        sta (sidp),y
sdt_ev:
        ldy sd_pos,x
        lda (gp),y
        beq sdt_end
        sta sd_cnt,x
        iny
        lda (gp),y
        sta sd_ctl,x
        iny
        lda (gp),y
        sta sd_fl,x
        iny
        lda (gp),y
        sta sd_fh,x
        iny
        lda (gp),y
        sta sd_dl,x
        iny
        lda (gp),y
        sta sd_dh,x
        iny
        tya
        sta sd_pos,x
        jsr sid_freq
        iny
        iny
        iny
        lda sd_ctl,x            ; the gate opens after the frequency is set
        sta (sidp),y
        lda sd_on,x
        cmp #2
        beq sdt_first
        jmp sdt_next
sdt_first:
        dec sd_on,x             ; first event - only now, with the gate open, set the real release (see the header)
        iny
        iny
        tya
        pha
        ldy #2
        lda (gp),y
        sta sd_ptmp
        pla
        tay
        lda sd_ptmp
        sta (sidp),y
        jmp sdt_next
sdt_freq:
        jsr sid_freq
        jmp sdt_next
sdt_end:
        sta sd_on,x             ; (A = 0)
        ldy sid_base,x
        iny
        iny
        iny
        iny
        lda sd_ctl,x
        and #$fe                ; release the note
        sta (sidp),y
        jmp sdt_next

; sid_freq - write the frequency of voice X; returns Y = its frequency high register
sid_freq:
        ldy sid_base,x
        lda sd_fl,x
        sta (sidp),y
        iny
        lda sd_fh,x
        sta (sidp),y
        rts

sd_on:      .byte 0,0,0         ; 0 idle, 2 gate off before the first event, 1 sounding
sd_ptmp:    .byte 0
sd_cnt:     .byte 0,0,0
sd_ctl:     .byte 0,0,0
sd_pos:     .byte 0,0,0
sd_lo:      .byte 0,0,0
sd_hi:      .byte 0,0,0
sd_fl:      .byte 0,0,0
sd_fh:      .byte 0,0,0
sd_dl:      .byte 0,0,0
sd_dh:      .byte 0,0,0

sid_eff:                        ; effect -> script, script (0 = none), same order as SND_xxx
        .word sid_shot, 0
        .word sid_hit, 0
        .word sid_die_n, sid_die_t
        .word sid_clr_a, sid_clr_b
        .word sid_over_t, sid_over_n
        .word sid_eshot, 0
        .word sid_join_t, sid_join_n
        .word sid_beat_a, 0
        .word sid_beat_b, 0

; control register - $81 noise, $41 pulse, $21 sawtooth, $11 triangle (gate on)
; gun thump - a crack that drops into a low boom
sid_shot:   .byte 0,$08,$04,8
            .byte 1,$81
            .word $3400,0
            .byte 2,$81
            .word $1600,$fb00
            .byte 9,$41
            .word $0560,$ffa8
            .byte 0
; creature hit - wet burst, growl, a last splatter
sid_hit:    .byte 1,$0a,$05,4
            .byte 3,$81
            .word $2200,$fa00
            .byte 9,$21
            .word $03c0,$ffd8
            .byte 5,$81
            .word $0700,$ff40
            .byte 0
; trooper death - long falling noise over a groan
sid_die_n:  .byte 1,$0b,$08,8
            .byte 14,$81
            .word $1e00,$ff00
            .byte 24,$81
            .word $0a00,$ffd0
            .byte 0
sid_die_t:  .byte 0,$1a,$99,3
            .byte 10,$21
            .word $0980,$ffa0
            .byte 14,$41
            .word $0540,$ffe8
            .byte 14,$21
            .word $0340,$fff0
            .byte 0
; level clear - a climbing A minor line in octaves
sid_clr_a:  .byte 0,$09,$88,8
            .byte 6,$41
            .word $0752,0
            .byte 6,$41
            .word $08b4,0
            .byte 6,$41
            .word $0af8,0
            .byte 6,$41
            .word $0d0b,0
            .byte 16,$41
            .word $0ea4,0
            .byte 0
sid_clr_b:  .byte 1,$09,$88,8
            .byte 6,$21
            .word $03a9,0
            .byte 6,$21
            .word $045a,0
            .byte 6,$21
            .word $057c,0
            .byte 6,$21
            .word $0686,0
            .byte 16,$21
            .word $0752,0
            .byte 0
; game over - four falling steps, the last one sinks, over a swelling rumble
sid_over_t: .byte 0,$0a,$aa,6
            .byte 14,$21
            .word $0752,0
            .byte 14,$21
            .word $0685,0
            .byte 14,$21
            .word $05cf,0
            .byte 40,$41
            .word $057c,$ffec
            .byte 0
sid_over_n: .byte 1,$8a,$4a,8
            .byte 4,$81
            .word $1800,0
            .byte 60,$81
            .word $0400,8
            .byte 0
; creature shot - a spit that whips upwards
sid_eshot:  .byte 2,$07,$03,4
            .byte 1,$81
            .word $2800,0
            .byte 7,$21
            .word $0900,$0140
            .byte 0
sid_join_t: .byte 0,$08,$66,8
            .byte 4,$41
            .word $0752,0
            .byte 4,$41
            .word $0af8,0
            .byte 0
sid_join_n: .byte 1,$05,$03,8
            .byte 3,$81
            .word $1800,$f800
            .byte 0
; heartbeat
sid_beat_a: .byte 2,$06,$04,8
            .byte 3,$41
            .word $0400,$ffa0
            .byte 0
sid_beat_b: .byte 2,$06,$04,8
            .byte 3,$41
            .word $0330,$ffc0
            .byte 0
sid_end:
