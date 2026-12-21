; ---------------------------------------------------------------------------
; levels.s - maze layouts, wall tests, background map
;
; A layout is 11 x 10 logical cells; each cell is one byte (16 byte rows) of wall bits
;   N = 1, S = 2, W = 4, E = 8     (bit = 1 << direction number - up 0, down 1, left 2, right 3)
; Walls lie on the EDGES between cells (2 pixel lines at the north and west pixels of a cell and on the
; border). Pixel (x,y) of the maze area belongs to cell (x/16, y/16).
; ---------------------------------------------------------------------------

#include "mazes.inc"

layout_lo:  .byte <maze_data, <(maze_data+160), <(maze_data+320), <(maze_data+480)
layout_hi:  .byte >maze_data, >(maze_data+160), >(maze_data+320), >(maze_data+480)

; wall colours by level, cycle of 4 - red, purple, blue, green
wall_cols:  .byte 2,4,6,5

; creature speed - 8.8 fixed point pixels per tick at level 1 (slow wanderer about 0.75, hunter 1.25, spitter 0.8),
; plus level_bonus (a little more every level up to level 10)
spd_lo:     .byte $c0,$40,$d0
spd_hi:     .byte 0,1,0
level_bonus:.byte 0,8,16,24,32,38,44,48,50,52
kind_col:   .byte 4,5,1             ; purple wanderer, green hunter, white spitter
kind_pts:   .byte 1,2,3             ; BCD hundreds

dir_dx:     .byte 0,0,$ff,1
dir_dy:     .byte $ff,1,0,0
dir_rev:    .byte 1,0,3,2
dir_bit:    .byte 1,2,4,8           ; wall bit of a direction (same as the input bit of the direction)

; shots - pixel geometry per direction (up, down, left, right)
; The bolt pictures are 2 pixels wide and sit in the picture's first two columns (up / down) or rows (left / right), and
; a shot is born at pixel offset 8 across its flight, so its pixels are 8-9 of the 16 pixel cell - the middle of the
; corridor between the 2 pixel wall lines at pixels 0-1 and the next cell's wall.
shot_ox:    .byte 8,8,2,8           ; where a shot is born relative to the shooter's top left (the muzzle)
shot_oy:    .byte 2,8,8,8
ctr_x:      .byte 1,1,4,4           ; the point of the bolt that collides, relative to its 8 x 8 picture
ctr_y:      .byte 4,4,1,1
lead_off:   .byte 0,7,0,7           ; leading pixel of the bolt relative to its top left, along the way it flies
shot_max:   .byte $ff,158,$ff,174   ; the border walls start at these pixels (down, right)
shot_wbit:  .byte 1,1,4,4           ; wall bit whose pixel lines a shot meets - north wall going up/down, west going left/right
shot_spd:   .byte 4,4,3,3,3,3,3     ; pixels per tick - trooper shots 4, creature shots 3

#include "tables.inc"
#include "chars_data.inc"
#include "figures.inc"

; set_level_data - level -> mz (layout pointer) and wallcol
set_level_data:
        lda level
        sec
        sbc #1
        and #3
        tax
        lda layout_lo,x
        sta mz
        lda layout_hi,x
        sta mz+1
        lda wall_cols,x
        sta wallcol
        rts

; cell_open - zp_fx,zp_fy = logical cell (0..10, 0..9), A = direction -> C=1 when that edge is open.
; Clobbers A, X, Y.
cell_open:
        tax
        lda zp_fy
        asl
        asl
        asl
        asl
        ora zp_fx
        tay
        lda (mz),y
        and dir_bit,x
        beq co_yes
        clc
        rts
co_yes:
        sec
        rts

; fig_open - X = figure slot standing exactly on a cell, A = direction -> C=1 when that edge is open.
; Clobbers A, X, Y, zp_fx, zp_fy.
fig_open:
        pha
        lda p_x,x
        lsr
        lsr
        lsr
        lsr
        sta zp_fx
        lda p_y,x
        lsr
        lsr
        lsr
        lsr
        sta zp_fy
        pla
        jmp cell_open

; build_bg - background map (22 x 20 character codes) from the walls of the current layout
build_bg:
        lda #0
        sta zp_cy
bb_row:
        lda #0
        sta zp_cx
bb_cell:
        lda zp_cy
        asl
        asl
        asl
        asl
        clc
        adc zp_cx
        tay                     ; cell index
        lda (mz),y
        sta zp_w
        ; --- top left character - T = N wall, L = W wall, P = corner post
        and #1
        sta zp_m                ; T = 1
        lda zp_w
        and #4
        lsr                     ; L = 2
        ora zp_m
        sta zp_m
        bne bb_tl
        ; no T, no L - is there a post at this vertex?
        lda zp_cx
        beq bb_nowest
        dey
        lda (mz),y              ; cell to the west - its N wall continues here
        iny
        and #1
        bne bb_post
bb_nowest:
        lda zp_cy
        beq bb_nopost
        tya
        sec
        sbc #16
        tay
        lda (mz),y              ; cell to the north - its W wall continues here
        and #4
        bne bb_post
bb_nopost:
        jmp bb_tl
bb_post:
        lda #16
        sta zp_m
bb_tl:
        ; place the four characters
        lda zp_cx
        asl
        sta zp_x
        lda zp_cy
        asl
        sta zp_y
        jsr set_ptrs
        ldx zp_m
        lda wallcode,x
        ldy #0
        sta (bg),y              ; top left
        ; top right - T | R (right border, last column only)
        lda zp_w
        and #1
        sta zp_m
        lda zp_cx
        cmp #10
        bne bb_tr
        lda zp_w
        and #8
        lsr                     ; R = 4
        ora zp_m
        sta zp_m
bb_tr:
        ldx zp_m
        lda wallcode,x
        ldy #1
        sta (bg),y
        ; bottom left - L | B (bottom border, last row only)
        lda zp_w
        and #4
        lsr
        sta zp_m
        lda zp_cy
        cmp #9
        bne bb_bl
        lda zp_w
        and #2
        asl
        asl                     ; B = 8
        ora zp_m
        sta zp_m
bb_bl:
        ldx zp_m
        lda wallcode,x
        ldy #22
        sta (bg),y
        ; bottom right - R | B
        lda #0
        sta zp_m
        lda zp_cx
        cmp #10
        bne bb_br1
        lda zp_w
        and #8
        lsr
        sta zp_m
bb_br1:
        lda zp_cy
        cmp #9
        bne bb_br2
        lda zp_w
        and #2
        asl
        asl
        ora zp_m
        sta zp_m
bb_br2:
        ldx zp_m
        lda wallcode,x
        ldy #23
        sta (bg),y
        inc zp_cx
        lda zp_cx
        cmp #11
        beq bb_rowdone
        jmp bb_cell
bb_rowdone:
        inc zp_cy
        lda zp_cy
        cmp #10
        beq bb_done
        jmp bb_row
bb_done:
        rts

; draw_bg - copy the background map to screen and colour RAM (rows 1..20)
draw_bg:
        lda #<BGMAP
        sta gp
        lda #>BGMAP
        sta gp+1
        lda #<(SCREEN+22)
        sta sp
        lda #>(SCREEN+22)
        sta sp+1
        lda #<(COLRAM+22)
        sta cp
        lda #>(COLRAM+22)
        sta cp+1
        lda #<440
        sta zp_t2
        lda #>440
        sta zp_t3
        ldy #0
db_loop:
        lda (gp),y
        sta (sp),y
        jsr bg_colour
        sta (cp),y
        iny
        bne db_nopage
        inc gp+1
        inc sp+1
        inc cp+1
db_nopage:
        lda zp_t2
        bne db_dec
        dec zp_t3
db_dec:
        dec zp_t2
        lda zp_t2
        ora zp_t3
        bne db_loop
        rts

; bg_colour - A = background character code -> A = its colour (Y preserved)
bg_colour:
        beq bgc_blank
        cmp #CH_REM0
        bcs bgc_decal
        lda wallcol
        rts
bgc_decal:
        lda #2                  ; blood red
        rts
bgc_blank:
        lda #1
        rts
