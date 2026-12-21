; ---------------------------------------------------------------------------
; render.s - everything that writes to screen RAM, colour RAM or the dynamic characters.
;
; PIXEL-SMOOTH SOFTWARE SPRITES. Every moving object (slot) owns dynamic characters of its own -
;   slots 0-1 troopers, 2-6 creatures   6 characters each, codes DYN_BASE + 6*slot + k
;   slots 7-8 trooper shots, 9-13 creature shots   2 characters each, codes DYN_BASE + 42 + 2*(slot-7) + k
; An object at a pixel position covers a few characters, depending on its sub-character offsets (the "shape") -
;   shape 0  figure on a character boundary on both axes  2 x 2 characters
;   shape 1  figure at an x offset (walking sideways)     3 x 2
;   shape 2  figure at a y offset (walking up / down)     2 x 3
;   shape 3  bolt on a character                          1 x 1
;   shape 4  bolt flying sideways at an x offset          2 x 1
;   shape 5  bolt flying up / down at a y offset          1 x 2
; (a figure never has an offset on both axes - it walks on the cell lanes). The characters of a footprint are numbered
; column by column, k = column * rows + row, so the 8 byte bitmaps of one column lie one after the other in
; character RAM. Each frame, for an object whose picture changed, every character is composited -
;   bitmap of the background character under it  OR  the figure frame shifted by the sub-character offset.
; Sideways shifts use the 256 byte lookup tables at $2100 (shr / shl per offset) - no bit shifting loops.
; The screen cells are rewritten only when the footprint changes; the background characters are put back where
; an object left, and a neighbour that was drawn there is written again. Objects are handled in rank order
; (rord) - later ones win a shared cell - troopers over creatures over shots.
; The render code runs first after the raster sync (the beam is below the picture), the game logic after.
; ---------------------------------------------------------------------------

; set_ptrs - zp_x,zp_y = maze area character position -> bg, sp, cp point at it in the
; background map, screen RAM and colour RAM. Clobbers A, Y.
set_ptrs:
        ldy zp_y
        lda zp_x
        clc
        adc mrs_lo,y            ; (colour RAM is screen RAM + $8400 - same low byte)
        sta sp
        sta cp
        lda mrs_hi,y
        adc #0
        sta sp+1
        adc #>(COLRAM-SCREEN)
        sta cp+1
        lda zp_x
        clc
        adc mr_lo,y             ; offset of the character in the 22 column map (BGMAP is page aligned)
        sta bg
        lda mr_hi,y
        adc #>BGMAP
        sta bg+1
        rts

; bg_put - put the background character at offset Y back on screen (with its colour)
bg_put:
        lda (bg),y
        sta (sp),y
        beq bp_ret
        cmp #CH_REM0
        bcs bp_decal
        lda wallcol
        jmp bp_set
bp_decal:
        lda #2
bp_set:
        sta (cp),y
bp_ret:
        rts

; ---- tables -----------------------------------------------------------------
; first dynamic character of every slot
slot_code0: .byte DYN_BASE,DYN_BASE+6,DYN_BASE+12,DYN_BASE+18,DYN_BASE+24,DYN_BASE+30,DYN_BASE+36
            .byte DYN_BASE+42,DYN_BASE+44,DYN_BASE+46,DYN_BASE+48,DYN_BASE+50,DYN_BASE+52,DYN_BASE+54
; order the slots are handled in (lowest rank first) and the rank of each slot
rord:       .byte 7,8,9,10,11,12,13,2,3,4,5,6,0,1
rank:       .byte 12,13,7,8,9,10,11,0,1,2,3,4,5,6
; shapes - width, height, number of characters, index of the first offset in sh_off
sh_w:       .byte 2,3,2,1,2,1
sh_h:       .byte 2,2,3,1,1,2
sh_n:       .byte 4,6,6,1,2,2
sh6:        .byte 0,6,12,18,24,30
; screen offsets of the characters of a footprint, in character number order (column by column)
sh_off:     .byte 0,22,1,23,0,0
            .byte 0,22,1,23,2,24
            .byte 0,22,44,1,23,45
            .byte 0,0,0,0,0,0
            .byte 0,1,0,0,0,0
            .byte 0,22,0,0,0,0
pcol:       .byte P1_COL,P2_COL
bolt_base:  .byte FR_BOLT_U0,FR_BOLT_D0,FR_BOLT_H0,FR_BOLT_H0

; write_cells - zp_ws = slot - write the screen and colour cells of a drawn slot (from its r_ values)
write_cells:
        ldx zp_ws
        ldy r_cy,x
        lda r_cx,x
        clc
        adc mrs_lo,y
        sta sp
        sta cp
        lda mrs_hi,y
        adc #0
        sta sp+1
        adc #>(COLRAM-SCREEN)
        sta cp+1
        lda r_col,x
        sta zp_pcol
        lda slot_code0,x
        sta zp_t2               ; code of the next character
        ldy r_sh,x
        lda sh_n,y
        clc
        adc sh6,y
        sta zp_t1               ; end index
        ldx sh6,y
wc_l:
        ldy sh_off,x
        lda zp_t2
        sta (sp),y
        lda zp_pcol
        sta (cp),y
        inc zp_t2
        inx
        cpx zp_t1
        bne wc_l
        rts

; vacate - zp_o = slot - put the background back in every cell of the slot's drawn footprint
vacate:
        ldx zp_o
        lda r_cx,x
        sta zp_x
        lda r_cy,x
        sta zp_y
        jsr set_ptrs
        ldx zp_o
        ldy r_sh,x
        lda sh_n,y
        clc
        adc sh6,y
        sta zp_t3               ; end index
        ldx sh6,y
va_l:
        ldy sh_off,x
        lda (bg),y              ; (bg_put, written out)
        sta (sp),y
        beq va_n                ; a blank cell - the colour does not matter
        cmp #CH_REM0
        bcs va_d
        lda wallcol
        bne va_c
va_d:
        lda #2                  ; blood red
va_c:
        sta (cp),y
va_n:
        inx
        cpx zp_t3
        bne va_l
        rts

; overlay - zp_rx,zp_ry = first character column / row of a rectangle, zp_rx2,zp_ry2 = first column / row after it.
; Writes the screen and colour cells of every drawn slot that touches the rectangle, lowest rank first, so the slot
; with the highest rank owns a shared cell (troopers over creatures over shots) and cells that were given back to the
; background are covered again by the slots that stand on them. One pass does what a restore and two refreshes did.
overlay:
        ldy #0
overlay_y:                      ; (entry with Y = the first position in rord to write - rank order)
ov_l:
        ldx rord,y
        lda r_ex,x              ; (r_ex is 0 for a slot that is not drawn, so that fails the first test)
        ; overlap when  T.ex > x  and  T.cx < x2  (same for the rows)
        cmp zp_rx
        beq ov_n
        bcc ov_n
        lda r_cx,x
        cmp zp_rx2
        bcs ov_n
        lda r_ey,x
        cmp zp_ry
        beq ov_n
        bcc ov_n
        lda r_cy,x
        cmp zp_ry2
        bcs ov_n
        sty zp_ri
        stx zp_ws
        jsr write_cells
        ldy zp_ri
ov_n:
        iny
        cpy #14
        bne ov_l
        rts

; ---------------------------------------------------------------------------
; composite - zp_o = slot - build the slot's dynamic characters for the wanted picture (d_x, d_y, d_fr)
; ---------------------------------------------------------------------------
composite:
        ldx zp_o
        lda d_x,x
        sta zp_px
        and #7
        sta zp_ox
        lda d_y,x
        sta zp_py
        and #7
        sta zp_oy
        ; footprint start - zp_gx,zp_gy (first character) and the background map pointer at it
        lda zp_px
        lsr
        lsr
        lsr
        sta zp_gx
        lda zp_py
        lsr
        lsr
        lsr
        sta zp_gy
        tay
        lda mr_lo,y
        clc
        adc zp_gx
        sta bg                  ; (BGMAP is page aligned - the map offset is the low byte, the page is added below)
        lda mr_hi,y
        adc #>BGMAP
        sta bg+1
        ; frame data
        ldy d_fr,x
        lda fr_lo,y
        sta fp
        lda fr_hi,y
        sta fp+1
        ; destination - the slot's dynamic characters in character RAM
        ldy slot_code0,x
        lda chr_lo,y
        sta zdb
        lda chr_hi,y
        sta zdb+1
        cpx #7
        bcs cp_shot
        lda #2
        sta zp_ncol
        lda zp_ox
        beq cp_nox
        lda #1                  ; shape 1 - 3 x 2 characters
        sta zp_sh
        jmp comp_h
cp_nox:
        lda zp_oy
        bne cp_v
        lda #0                  ; shape 0 - 2 x 2
        sta zp_sh
        lda #2
        sta zp_h
        jmp comp_fv
cp_v:
        lda #2                  ; shape 2 - 2 x 3
        sta zp_sh
        lda #3
        sta zp_h
        jmp comp_fv
cp_shot:
        lda #1
        sta zp_ncol
        sta zp_h
        lda d_fr,x
        cmp #FR_BOLT_U0
        bcs cps_v
        lda #0
        sta zp_oy
        lda zp_ox
        beq cps_al
        lda #4                  ; shape 4 - a bolt flying sideways at an x offset, 2 x 1
        sta zp_sh
        jmp comp_sh
cps_al:
        lda #3                  ; shape 3 - 1 x 1
        sta zp_sh
        jmp comp_av
cps_v:
        lda zp_oy
        beq cps_one
        lda #5                  ; shape 5 - 1 x 2
        sta zp_sh
        lda #2
        sta zp_h
        jmp comp_av
cps_one:
        lda #3
        sta zp_sh
        jmp comp_av

; comp_fv - figure on a character boundary on x - 2 columns of zp_h (2 or 3) characters, vertical offset zp_oy 0..7.
; Frame data per column - 8 zero bytes, 16 picture bytes, 8 zero bytes (32), so rows outside the picture read as zero.
; Self modifying, one character row (8 rows) at a time with x = the row index inside the column (8j+7 down to 8j) -
;   source      = frame column base + 8 - oy        destination = the slot's characters (column after column)
;   background  = address of the background character minus 8j, so the same index reads its rows
comp_fv:
        lda fp
        clc
        adc #8
        sta cf_s0+1
        lda fp+1
        adc #0
        sta cf_s0+2
        lda cf_s0+1
        sec
        sbc zp_oy
        sta cf_s0+1
        lda cf_s0+2
        sbc #0
        sta cf_s0+2
        lda cf_s0+1             ; right column - 32 bytes on
        clc
        adc #32
        sta cf_s1+1
        lda cf_s0+2
        adc #0
        sta cf_s1+2
        lda zdb                 ; destination - the second column starts 8 * zp_h bytes after the first
        sta cf_d0+1
        ldy zp_h
        clc
        adc h8,y
        sta cf_d1+1
        lda zdb+1
        sta cf_d0+2
        adc #0
        sta cf_d1+2
        lda #0
        sta zp_j                ; 8 * the character row
        sta zp_mo               ; background map offset of the character row
cf_row:
        ldy zp_mo
        lda (bg),y
        tax
        lda chr_lo,x
        sec
        sbc zp_j
        sta cf_b0+1
        lda chr_hi,x
        sbc #0
        sta cf_b0+2
        iny
        lda (bg),y
        tax
        lda chr_lo,x
        sec
        sbc zp_j
        sta cf_b1+1
        lda chr_hi,x
        sbc #0
        sta cf_b1+2
        ldx zp_j
        dex
        stx zp_t0               ; the loop ends when x passes 8j - 1 ($ff for the first row)
        lda zp_j
        clc
        adc #7
        tax
cf_loop:
cf_s0:  lda $ff00,x
cf_b0:  ora $ff00,x
cf_d0:  sta $ff00,x
cf_s1:  lda $ff00,x
cf_b1:  ora $ff00,x
cf_d1:  sta $ff00,x
        dex
        cpx zp_t0
        bne cf_loop
        lda zp_mo
        clc
        adc #22
        sta zp_mo
        lda zp_j
        clc
        adc #8
        sta zp_j
        ldy zp_h
        cmp h8,y
        bne cf_row
        rts
h8:         .byte 0,0,16,24

; comp_av - figure on a character boundary on x (2 columns) or shot - copy rows with a vertical offset zp_oy.
; zp_ncol columns of zp_h characters each. Frame data is padded - 8 zero bytes, 16 bytes of picture, 8 zero bytes -
; per column (32 bytes; a bolt has one column of 24 bytes), so rows outside the picture read as zero.
comp_av:
        lda fp
        clc
        adc #8
        sta zs
        lda fp+1
        adc #0
        sta zs+1
        lda zs
        sec
        sbc zp_oy
        sta zs
        bcs cav_a
        dec zs+1
cav_a:
        lda zdb
        sta zd
        lda zdb+1
        sta zd+1
        lda #0
        sta zp_c
cav_col:
        lda zp_c
        sta zp_mo               ; background map offset of the first character of the column
        lda #0
        sta zp_j
cav_row:
        ldy zp_mo
        lda (bg),y
        tay
        lda chr_lo,y
        sta zb
        lda chr_hi,y
        sta zb+1
        ldy #7
cav_b:
        lda (zs),y
        ora (zb),y
        sta (zd),y
        dey
        bpl cav_b
        lda zs
        clc
        adc #8
        sta zs
        bcc cav_n1
        inc zs+1
cav_n1:
        lda zd
        clc
        adc #8
        sta zd
        bcc cav_n2
        inc zd+1
cav_n2:
        lda zp_mo
        clc
        adc #22
        sta zp_mo
        inc zp_j
        lda zp_j
        cmp zp_h
        bne cav_row
        inc zp_c
        lda zp_c
        cmp zp_ncol
        beq cav_done
        lda zp_h                ; next column of the frame - 32 bytes on, minus the 8 * h already walked
        asl
        asl
        asl
        sta zp_t0
        lda #32
        sec
        sbc zp_t0
        clc
        adc zs
        sta zs
        bcc cav_col
        inc zs+1
        jmp cav_col
cav_done:
        rts

; comp_h - figure at an x offset zp_ox (1..7) - 3 columns x 2 rows of characters. The loop runs 16 rows as two halves
; (row index 7..0, then 15..8) and is patched once with the addresses of the frame columns, the destination columns, the
; shift tables, and for each half with the three background characters (self modifying code - the operands $ff00
; below are replaced). Per row -
;   out0 = bg0 | shr[L]      out1 = bg1 | shl[L] | shr[R]      out2 = bg2 | shl[R]
comp_h:
        lda #$20
        clc
        adc zp_ox               ; shr table page = $20 + ox
        sta hl_s1+2
        sta hl_s2+2
        lda #$27
        clc
        adc zp_ox               ; shl table page = $27 + ox
        sta hl_l1+2
        sta hl_l2+2
        lda fp                  ; left column of the frame - 16 picture bytes after 8 zero bytes
        clc
        adc #8
        sta hl_L+1
        lda fp+1
        adc #0
        sta hl_L+2
        lda fp                  ; right column - 32 bytes on
        clc
        adc #40
        sta hl_R+1
        lda fp+1
        adc #0
        sta hl_R+2
        lda zdb                 ; destination - three columns of 16 bytes
        sta hl_d0+1
        clc
        adc #16
        sta hl_d1+1
        lda zdb+1
        sta hl_d0+2
        adc #0
        sta hl_d1+2
        lda hl_d1+1
        clc
        adc #16
        sta hl_d2+1
        lda hl_d1+2
        adc #0
        sta hl_d2+2
        ; ---- upper characters, rows 0..7 ----
        ldy #0
        lda (bg),y
        tax
        lda chr_lo,x
        sta hl_b0+1
        lda chr_hi,x
        sta hl_b0+2
        iny
        lda (bg),y
        tax
        lda chr_lo,x
        sta hl_b1+1
        lda chr_hi,x
        sta hl_b1+2
        iny
        lda (bg),y
        tax
        lda chr_lo,x
        sta hl_b2+1
        lda chr_hi,x
        sta hl_b2+2
        ldx #7
        lda #$ff
        sta zp_t0               ; the loop ends when x passes this
        jsr hl_loop
        ; ---- lower characters, rows 8..15 (background tables minus 8) ----
        ldy #22
        lda (bg),y
        tax
        lda chr8_lo,x
        sta hl_b0+1
        lda chr8_hi,x
        sta hl_b0+2
        iny
        lda (bg),y
        tax
        lda chr8_lo,x
        sta hl_b1+1
        lda chr8_hi,x
        sta hl_b1+2
        iny
        lda (bg),y
        tax
        lda chr8_lo,x
        sta hl_b2+1
        lda chr8_hi,x
        sta hl_b2+2
        ldx #15
        lda #7
        sta zp_t0
hl_loop:
hl_L:   ldy $ff00,x
hl_s1:  lda $ff00,y
hl_b0:  ora $ff00,x
hl_d0:  sta $ff00,x
hl_l1:  lda $ff00,y
hl_R:   ldy $ff00,x
hl_s2:  ora $ff00,y
hl_b1:  ora $ff00,x
hl_d1:  sta $ff00,x
hl_l2:  lda $ff00,y
hl_b2:  ora $ff00,x
hl_d2:  sta $ff00,x
        dex
        cpx zp_t0
        bne hl_loop
        rts

; comp_sh - bolt flying sideways at an x offset zp_ox (1..7) - two characters
comp_sh:
        lda #$20
        clc
        adc zp_ox
        sta hs_s+2
        lda #$27
        clc
        adc zp_ox
        sta hs_l+2
        lda fp
        clc
        adc #8
        sta zs
        lda fp+1
        adc #0
        sta zs+1
        ldy #0
        lda (bg),y
        tax
        lda chr_lo,x
        sta zb
        lda chr_hi,x
        sta zb+1
        iny
        lda (bg),y
        tax
        lda chr_lo,x
        sta zb2
        lda chr_hi,x
        sta zb2+1
        lda zdb
        sta zd
        clc
        adc #8
        sta zd2
        lda zdb+1
        sta zd+1
        adc #0
        sta zd2+1
        ldy #7
hs_r:
        lda (zs),y
        tax
hs_s:   lda $ff00,x
        ora (zb),y
        sta (zd),y
hs_l:   lda $ff00,x
        ora (zb2),y
        sta (zd2),y
        dey
        bpl hs_r
        rts

; ---------------------------------------------------------------------------
; collect - what the render needs besides the logic arrays. d_x, d_y, d_fr are the logic arrays themselves (p_x ...);
; d_on of the shots is s_active; only the figures' d_on and d_col and the shots' frames are worked out here.
; ---------------------------------------------------------------------------
collect:
        ldx #1
co_p:
        lda p_alive,x
        beq co_poff
        cmp #2
        beq co_pdead
        lda p_inv,x
        and #4
        bne co_poff             ; blink while invulnerable
        lda pcol,x
        bne co_pcol             ; (colours are never 0)
co_pdead:
        lda #2                  ; blood red
        ldy p_danim,x
        bne co_pcol
        lda #1                  ; the first frame - the lamp flares white
co_pcol:
        sta d_col,x
        lda #1
        bne co_pset
co_poff:
        lda #0
co_pset:
        sta d_on,x
        dex
        bpl co_p
        ldx #4
co_e:
        lda e_alive,x
        beq co_eset             ; (a = 0 - not wanted)
        cmp #2
        beq co_eblood
        ldy e_kind,x
        lda kind_col,y
        jmp co_ecol
co_eblood:
        lda #2
co_ecol:
        sta d_col+2,x
        lda #1
co_eset:
        sta d_on+2,x
        dex
        bpl co_e
        ; shots - the frame from the direction and the tick (two bolt pictures alternate)
        lda frame
        and #1
        sta zp_t0
        ldx #6
co_s:
        lda s_active,x
        beq co_sn
        ldy s_dir,x
        lda zp_t0
        clc
        adc bolt_base,y
        sta sf_fr,x
co_sn:
        dex
        bpl co_s
        rts

; ---------------------------------------------------------------------------
; timing probes - VIA 2 timer 2 is started at the sync line (main loop) and counts down once per cycle
; ---------------------------------------------------------------------------
; tm_read - zp_t0/zp_t1 = cycles since the sync line (16 bit). Clobbers A.
tm_read:
tm_again:
        lda VIA2_T2H
        sta zp_t1
        lda VIA2_T2L
        sta zp_t0
        lda VIA2_T2H
        cmp zp_t1
        bne tm_again
        lda zp_t0
        eor #$ff
        sta zp_t0
        lda zp_t1
        eor #$ff
        sta zp_t1
        rts

; render_frame - the render pass, with the render time probe
render_frame:
        lda freeze
        beq rf_go
        rts
rf_go:
        jsr render_body
        jsr tm_read
        lda zp_t1
        cmp rf_cyc+1
        bcc rf_ret
        bne rf_new
        lda zp_t0
        cmp rf_cyc
        bcc rf_ret
rf_new:
        lda zp_t0
        sta rf_cyc
        lda zp_t1
        sta rf_cyc+1
rf_ret:
        rts

render_body:
        jsr collect
        ldy #0
rb_loop:
        sty zp_k
        ldx rord,y
        stx zp_o
        lda d_on,x
        beq rb_off
        lda r_on,x
        beq rb_draw
        lda d_fr,x              ; nothing changed since the last picture - nothing to do (most empty slots and
        cmp r_fr,x              ; standing figures leave here)
        bne rb_draw
        lda d_x,x
        cmp r_x,x
        bne rb_draw
        lda d_y,x
        cmp r_y,x
        bne rb_draw
        lda d_col,x
        cmp r_col,x
        beq rb_next
rb_draw:
        jsr su_draw
        jmp rb_next
rb_off:
        lda r_on,x
        beq rb_next             ; nothing wanted, nothing drawn
        jsr su_remove
rb_next:
        ldy zp_k
        iny
        cpy #14
        bne rb_loop
        rts

; su_remove - zp_o = slot that is no longer wanted - the background goes back, slots that stood on those cells are
; written again. Nothing waits for the beam or for a time budget - the render runs right after the sync line and is
; kept small enough to fit (see the README).
su_remove:
        lda r_ex,x
        sta zp_rx2
        lda r_ey,x
        sta zp_ry2
        lda r_cx,x
        sta zp_rx
        lda r_cy,x
        sta zp_ry
        jsr vacate
        ldx zp_o
        lda #0
        sta r_on,x
        sta r_ex,x              ; (the overlay pass tests r_ex only)
        jmp overlay

; su_draw - zp_o = slot with a changed (or new) picture. It composites the slot characters and, when the footprint
; changed, writes the screen cells.
su_draw:
        jsr composite           ; the dynamic characters for the wanted picture; also zp_gx,zp_gy,zp_sh = new footprint
        ldx zp_o
        lda r_on,x
        bne su_old
        jmp su_fresh
su_old:
        lda zp_gx
        cmp r_cx,x
        bne su_move
        lda zp_gy
        cmp r_cy,x
        bne su_move
        lda zp_sh
        cmp r_sh,x
        bne su_move
        lda d_col,x
        cmp r_col,x
        bne su_move
        lda d_x,x               ; same cells, same colour - only the characters changed (that is most ticks)
        sta r_x,x
        lda d_y,x
        sta r_y,x
        lda d_fr,x
        sta r_fr,x
        rts
su_move:
        ldy zp_sh
        lda zp_gx
        clc
        adc sh_w,y
        sta zp_t0               ; first column after the new footprint
        lda zp_gy
        clc
        adc sh_h,y
        sta zp_t1               ; first row after it
        ldx zp_o
        lda zp_gx               ; the new footprint covers the old one (it only grew)? Then no cell is given back to the
        cmp r_cx,x              ; background, and only the slots that outrank this one can be on the new cells
        beq su_g0
        bcs su_shift
su_g0:
        lda zp_gy
        cmp r_cy,x
        beq su_g00
        bcs su_shift
su_g00:
        lda r_ex,x
        cmp zp_t0
        beq su_g1
        bcs su_shift
su_g1:
        lda r_ey,x
        cmp zp_t1
        beq su_g2
        bcs su_shift
su_g2:
        lda zp_gx               ; growth - the rectangle is the new footprint
        sta zp_rx
        lda zp_gy
        sta zp_ry
        lda zp_t0
        sta zp_rx2
        lda zp_t1
        sta zp_ry2
        jsr store_state
        ldx zp_o
        ldy rank,x
        jmp overlay_y
su_shift:
        jsr vacate              ; the old cells go back to the background; the overlay pass writes the new ones
        ldx zp_o                ; rectangle = old footprint and new footprint together
        lda r_cx,x
        cmp zp_gx
        bcc su_u1
        lda zp_gx
su_u1:
        sta zp_rx
        lda r_cy,x
        cmp zp_gy
        bcc su_u2
        lda zp_gy
su_u2:
        sta zp_ry
        lda r_ex,x
        cmp zp_t0
        bcs su_u3
        lda zp_t0
su_u3:
        sta zp_rx2
        lda r_ey,x
        cmp zp_t1
        bcs su_u4
        lda zp_t1
su_u4:
        sta zp_ry2
        jsr store_state
        jmp overlay
su_fresh:
        jsr store_state
        ldx zp_o
        lda r_cx,x
        sta zp_rx
        lda r_cy,x
        sta zp_ry
        lda r_ex,x
        sta zp_rx2
        lda r_ey,x
        sta zp_ry2
        jmp overlay

; store_state - the wanted picture is now drawn (zp_gx,zp_gy,zp_sh = its footprint)
store_state:
        ldx zp_o
        lda d_x,x
        sta r_x,x
        lda d_y,x
        sta r_y,x
        lda d_fr,x
        sta r_fr,x
        lda d_col,x
        sta r_col,x
        lda zp_gx
        sta r_cx,x
        lda zp_gy
        sta r_cy,x
        lda zp_sh
        sta r_sh,x
        tay
        lda zp_gx
        clc
        adc sh_w,y
        sta r_ex,x
        lda zp_gy
        clc
        adc sh_h,y
        sta r_ey,x
        lda #1
        sta r_on,x
        rts

; forget_slots - nothing is drawn (called after the screen was cleared)
forget_slots:
        lda #0
        ldx #13
fs_l:
        sta r_on,x
        sta r_ex,x
        dex
        bpl fs_l
        ldx #6
fs_d:
        sta d_on,x              ; (the figures - the shots are s_active, cleared by the level start)
        dex
        bpl fs_d
        lda #1                  ; shot colours - trooper shots white, creature shots yellow
        sta d_col+7
        sta d_col+8
        lda #7
        ldx #4
fs_c:
        sta d_col+9,x
        dex
        bpl fs_c
        rts

; ---------------------------------------------------------------------------
; text and numbers
; ---------------------------------------------------------------------------

; plot - A = screen code, X = column, Y = row, colour in zp_pcol. Trashes A, X, Y, sp.
plot:
        sta zp_pch
        lda row_lo,y
        sta sp
        lda row_hi,y
        sta sp+1
        txa
        tay
        lda zp_pch
        sta (sp),y
        lda sp+1
        clc
        adc #$84                ; colour RAM = screen + $8400
        sta sp+1
        lda zp_pcol
        sta (sp),y
        rts

; clear_screen - blank characters, white colour, all 23 rows
clear_screen:
        lda #<SCREEN
        sta sp
        lda #>SCREEN
        sta sp+1
        lda #<COLRAM
        sta cp
        lda #>COLRAM
        sta cp+1
        ldx #2                  ; two pages = 512 bytes covers the 506 cells
cs_page:
        ldy #0
cs_loop:
        lda #CH_BLANK
        sta (sp),y
        lda #1
        sta (cp),y
        iny
        bne cs_loop
        inc sp+1
        inc cp+1
        dex
        bne cs_page
        rts

; print_msg - X/Y = low/high address of a message record - column, row, colour, text..., 0
; Text is ASCII upper case; it is shown with the ROM character set (screen code | $80).
print_msg:
        stx gp
        sty gp+1
        ldy #0
        lda (gp),y
        sta pm_col
        iny
        lda (gp),y
        tax
        iny
        lda (gp),y
        sta zp_pcol
        lda row_lo,x
        clc
        adc pm_col
        sta sp
        lda row_hi,x
        adc #0
        sta sp+1
        lda sp
        sta cp
        lda sp+1
        clc
        adc #$84
        sta cp+1
        lda #3
        sta pm_si
        lda #0
        sta pm_di
pm_loop:
        ldy pm_si
        lda (gp),y
        beq pm_done
        cmp #64
        bcc pm_conv
        cmp #96
        bcs pm_conv
        sec
        sbc #64                 ; letters - ASCII 65.. -> screen code 1..
pm_conv:
        ora #$80                ; codes >= 128 come from the ROM character set
        ldy pm_di
        sta (sp),y
        lda zp_pcol
        sta (cp),y
        inc pm_si
        inc pm_di
        jmp pm_loop
pm_done:
        rts

; put_char - A = ASCII char, X = column, Y = row (screen row), colour in zp_pcol
put_char:
        cmp #64
        bcc pc_conv
        cmp #96
        bcs pc_conv
        sec
        sbc #64
pc_conv:
        ora #$80
        jmp plot

; draw_bcd3 - gp -> 3 BCD bytes (least significant first); hx,hy = screen position of the first
; (most significant) digit; colour in zp_pcol. Draws 6 digits.
draw_bcd3:
        lda #2
        sta bcd_idx
db3_loop:
        ldy bcd_idx
        lda (gp),y
        pha
        lsr
        lsr
        lsr
        lsr
        clc
        adc #$b0                ; digit + '0' + $80
        ldx hx
        ldy hy
        jsr plot
        inc hx
        pla
        and #$0f
        clc
        adc #$b0
        ldx hx
        ldy hy
        jsr plot
        inc hx
        dec bcd_idx
        bpl db3_loop
        rts

; draw_hud - HUD row 0, lives row 21, hi-score row 22
draw_hud:
        lda #P1_COL
        sta zp_pcol
        lda #<p_score
        sta gp
        lda #>p_score
        sta gp+1
        lda #0
        sta hx
        sta hy
        jsr draw_bcd3
        lda #P2_COL
        sta zp_pcol
        lda #<(p_score+3)
        sta gp
        lda #>(p_score+3)
        sta gp+1
        lda #16
        sta hx
        lda #0
        sta hy
        jsr draw_bcd3
        ; level - "LV nn"
        lda #2
        sta zp_pcol
        ldx #8
        ldy #0
        lda #'L'
        jsr put_char
        ldx #9
        ldy #0
        lda #'V'
        jsr put_char
        lda level
        ldx #0
dh_tens:
        cmp #10
        bcc dh_tens_done
        sbc #10                 ; carry is set by the compare
        inx
        bne dh_tens
dh_tens_done:
        pha
        txa
        clc
        adc #$b0
        ldx #11
        ldy #0
        jsr plot
        pla
        clc
        adc #$b0
        ldx #12
        ldy #0
        jsr plot
        ; row 22 - hi-score
        lda #1
        sta zp_pcol
        ldx #<msg_hi
        ldy #>msg_hi
        jsr print_msg
        lda #<hi_score
        sta gp
        lda #>hi_score
        sta gp+1
        lda #9
        sta hx
        lda #22
        sta hy
        lda #7
        sta zp_pcol
        jsr draw_bcd3
        ldx #0
        jsr draw_lives
        ldx #1
        jsr draw_lives
        lda #0
        sta hud_dirty
        rts

msg_hi: .byte 6,22,1,"HI",0

; draw_lives - X = player. Life icons, or a join hint while the player has not joined.
draw_lives:
        stx zp_t0
        lda pcol,x
        sta zp_pcol
        lda hint_x,x
        sta zp_t1               ; blank the cells under the icons / hint first
        lda #4
        sta zp_t2
dl_clr:
        ldx zp_t1
        ldy #21
        lda #CH_BLANK
        jsr plot
        inc zp_t1
        dec zp_t2
        bne dl_clr
        ldx zp_t0
        lda lives_x0,x
        sta zp_t1               ; first column of the 3 slots
        lda #0
        sta zp_t2               ; slot number
dl_loop:
        ldx zp_t0
        lda p_lives,x
        cmp zp_t2
        beq dl_blank            ; lives == slot -> no icon
        bcc dl_blank            ; lives <  slot
        lda #CH_LIFE
        bne dl_put
dl_blank:
        lda #CH_BLANK
dl_put:
        ldx zp_t1
        ldy #21
        jsr plot
        inc zp_t1
        inc zp_t2
        lda zp_t2
        cmp #3
        bne dl_loop
        ; join hint - "FIRE" in the free corner while that player is not in the game
        ldx zp_t0
        lda p_joined,x
        bne dl_done
        lda zp_t0
        bne dl_hint2
        ldx #<msg_join1
        ldy #>msg_join1
        jmp print_msg
dl_hint2:
        ldx #<msg_join2
        ldy #>msg_join2
        jmp print_msg
dl_done:
        rts
lives_x0:   .byte 0,19
hint_x:     .byte 0,18
msg_join1:  .byte 0,21,P1_COL,"FIRE",0
msg_join2:  .byte 18,21,P2_COL,"FIRE",0
