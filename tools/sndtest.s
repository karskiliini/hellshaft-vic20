; sndtest.s - standalone sound audition for HELLSHAFT (used by tools/render_sounds.sh).
; Plays one effect of src/sound.s, three times, on the real sound driver, so VICE can record it to a WAV.
; Assemble with -DEFFECT=n (SND_xxx number), add -DSID=1 for the SID driver, or -DPACE=n to hear the ambient pulse at "n creatures left".
#include "defs.s"

#ifdef C64
; The same driver on a C64 (SID at $D400) - xvic 3.10 emulates the registers of a SID cartridge but its sound output
; stays silent, so the SID recordings are made in x64sc. sid.s and its data are used unchanged.
RASTER      = $d012
SYNC        = $f8
        * = $07ff
        .word $0801             ; PRG load address
#else
RASTER      = $9004
SYNC        = $84
        * = $11ff
        .word $1201             ; PRG load address
#endif
basic:
        .word basic_end
        .word 10
        .byte $9e,"8192",0      ; SYS 8192
basic_end:
        .word 0
        .dsb $2000-*,0
start:
        sei
        jsr snd_init
        lda #0
        sta snd_mode
#ifdef SID
#ifdef C64
        lda #$d4
        sta sid_page
#endif
        lda #SID                ; 1 = SID at $9800, 2 = SID at $9C00
        jsr snd_select
#endif
        ldx #25                 ; half a second of silence first
        jsr wait_ticks
#ifdef PACE
        lda #PACE
        sta snd_pace
forever:
        ldx #250
        jsr wait_ticks
        jmp forever
#else
        ldy #3
again:
        tya
        pha
        lda #EFFECT
        jsr snd_play
        ldx #75                 ; 1.5 s per take
        jsr wait_ticks
        pla
        tay
        dey
        bne again
hang:
        ldx #250
        jsr wait_ticks
        jmp hang
#endif

; wait_ticks - X video frames, one snd_tick per frame (PAL, raster line 264)
wait_ticks:
        txa
        pha
wt_a:   lda RASTER
        cmp #SYNC
        bne wt_a
wt_b:   lda RASTER
        cmp #SYNC
        beq wt_b
        jsr snd_tick
        pla
        tax
        dex
        bne wait_ticks
        rts

#include "sound.s"
#include "sid.s"
