; sndtest.s - standalone sound audition for HELLSHAFT (used by tools/render_sounds.sh).
; Plays one effect of src/sound.s, three times, on the real sound driver, so VICE can record it to a WAV.
; Assemble with -DEFFECT=n (SND_xxx number), or -DPACE=n to hear the ambient pulse at "n creatures left".
#include "defs.s"

        * = $11ff
        .word $1201             ; PRG load address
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
wt_a:   lda $9004
        cmp #$84
        bne wt_a
wt_b:   lda $9004
        cmp #$84
        beq wt_b
        jsr snd_tick
        pla
        tax
        dex
        bne wait_ticks
        rts

#include "sound.s"
