; ---------------------------------------------------------------------------
; players.s - the two troopers, the shared pixel mover for all figures, shots, deaths, scoring, collisions
;
; Every figure (slot 0-1 troopers, 2-6 creatures) moves PIXEL BY PIXEL along the cell lanes. Each tick fig_move adds the
; figure's 8.8 fixed point speed to its fraction accumulator; the whole pixels that fall out are walked one at a time.
; Before every pixel the figure may decide a new direction, but only a figure standing exactly on a cell (x and y both
; multiples of 16) may turn - so a step can never overshoot an alignment point - and a trooper may reverse anywhere.
; ---------------------------------------------------------------------------

; start corners - the top left and top right cell (the lives of both troopers are shown at the bottom of the screen)
start_x:    .byte 0,160
start_y:    .byte 0,0

; spawn_player - X = player - put the trooper in its start corner, invulnerable
spawn_player:
        lda start_x,x
        sta p_x,x
        lda start_y,x
        sta p_y,x
        lda #DIR_DOWN           ; (facing into the maze)
        sta p_dir,x
        lda #1
        sta p_alive,x
        lda #INVULN_TIME
        sta p_inv,x
        lda #0
        sta p_fire,x
        sta p_danim,x
        sta f_dist,x
        sta f_acc,x
        lda #P_SPEED_LO
        sta f_spl,x
        lda #P_SPEED_HI
        sta f_spi,x
        lda #FR_P_DN0
        sta p_frame,x
        rts

; ---------------------------------------------------------------------------
; fig_move - X = figure slot 0-6 - walk this tick's pixels
; ---------------------------------------------------------------------------
fig_move:
        stx zp_i
        lda f_acc,x
        clc
        adc f_spl,x
        sta f_acc,x
        lda f_spi,x
        adc #0
        sta zp_n                ; whole pixels this tick
fm_loop:
        lda zp_n
        beq fm_done
        ldx zp_i
        lda p_x,x
        ora p_y,x
        and #15
        bne fm_mid
        ; --- standing on a cell
        cpx #2
        bcs fm_cr
        jsr dec_player_cell
        jmp fm_dec
fm_cr:
        jsr dec_creature
fm_dec:
        bcc fm_stop
        jmp fm_step
fm_mid:
        cpx #2
        bcs fm_step             ; a creature never changes its mind between two cells
        jsr dec_player_mid
        bcc fm_stop
fm_step:
        ldx zp_i
        ldy p_dir,x
        lda p_x,x
        clc
        adc dir_dx,y
        sta p_x,x
        lda p_y,x
        clc
        adc dir_dy,y
        sta p_y,x
        inc f_dist,x
        dec zp_n
        bne fm_loop
fm_done:
        rts
fm_stop:
        ldx zp_i
        lda #0
        sta f_acc,x
        rts

; dec_player_mid - X = trooper between two cells. C=1 keep walking (the direction may have been reversed), C=0 stand still.
dec_player_mid:
        lda in_p,x
        and #$0f
        beq dpm_stop
        ldy p_dir,x
        lda dir_bit,y
        and in_p,x
        bne dpm_go              ; the way he walks is still held - keep going
        lda dir_rev,y
        tay
        lda dir_bit,y
        and in_p,x
        beq dpm_go              ; only a side turn is held - it waits for the next cell (buffered turn)
        tya
        sta p_dir,x             ; the opposite way is held - turn round right here
dpm_go:
        sec
        rts
dpm_stop:
        clc
        rts

; dec_player_cell - X = trooper standing on a cell. C=1 walk on (in p_dir), C=0 stand still.
; A held direction other than the current one is taken as soon as that edge is open; otherwise the trooper keeps
; walking the old way while that is open (buffered turns); if both are closed he just faces the wanted way.
dec_player_cell:
        lda in_p,x
        and #$0f
        beq dpc_stop
        sta zp_t1               ; held directions
        ldy p_dir,x
        lda dir_bit,y
        eor #$ff
        and zp_t1
        sta zp_t2               ; held directions other than the current one
        beq dpc_cur
        ldy #0
dpc_try:
        lda dir_bit,y
        and zp_t2
        beq dpc_next
        sty zp_t0
        tya
        ldx zp_i
        jsr fig_open
        ldx zp_i
        bcc dpc_closed
        lda zp_t0
        sta p_dir,x
        sec
        rts
dpc_closed:
        ldy zp_t0
dpc_next:
        iny
        cpy #4
        bne dpc_try
dpc_cur:
        ldx zp_i
        lda p_dir,x
        jsr fig_open
        ldx zp_i
        bcs dpc_go
        lda zp_t2               ; blocked - face the first wanted way
        beq dpc_stop
        ldy #0
dpc_face:
        lsr
        bcs dpc_faced
        iny
        bne dpc_face
dpc_faced:
        tya
        sta p_dir,x
dpc_stop:
        clc
        rts
dpc_go:
        sec
        rts

; ---------------------------------------------------------------------------
; the troopers
; ---------------------------------------------------------------------------
update_players:
        ldx #0
        jsr upd_player
        ldx #1
upd_player:
        stx zp_i
        lda p_alive,x
        bne up_isin
        jmp up_out
up_isin:
        cmp #2
        bne up_alive
        jmp up_dying
up_alive:
        lda p_inv,x
        beq up_noinv
        dec p_inv,x
up_noinv:
        lda p_fire,x
        beq up_nof
        dec p_fire,x
up_nof:
        lda in_p,x
        and #IN_FIRE
        beq up_nofire
        lda p_fbtn,x
        bne up_move             ; still held from the last shot
        lda #1
        sta p_fbtn,x
        lda s_active,x
        bne up_move             ; one shot on screen at a time
        jsr fire_shot
        jmp up_move
up_nofire:
        lda #0
        sta p_fbtn,x
up_move:
        ldx zp_i
        jsr fig_move
up_frame:
        ldx zp_i
        lda p_fire,x
        beq up_f_walk
        lda p_dir,x
        clc
        adc #FR_P_FUP
        sta p_frame,x
        rts
up_f_walk:                      ; the legs follow the distance walked - four frames per 16 pixels
        lda p_dir,x
        asl
        asl
        sta zp_t0
        lda f_dist,x
        lsr
        lsr
        and #3
        ora zp_t0
        clc
        adc #FR_P_UP0
        sta p_frame,x
        rts

; a player who is out may join by pressing fire - once, if he never played
up_out:
        lda p_lives,x
        bne up_ret
        lda p_joined,x
        bne up_ret
        lda in_p,x
        and #IN_FIRE
        beq up_ret
        lda #1
        sta p_joined,x
        sta p_fbtn,x
        sta hud_dirty
        lda #START_LIVES
        sta p_lives,x
        jsr spawn_player
        lda #SND_JOIN
        jmp snd_play
up_ret:
        rts

up_dying:
        dec p_dtimer,x
        bne up_df
        inc p_danim,x
        lda p_danim,x
        cmp #6
        beq up_dead
        lda #6
        sta p_dtimer,x
up_df:
        lda p_danim,x
        clc
        adc #FR_P_D0
        sta p_frame,x
        rts
up_dead:
        lda p_x,x               ; leave the pool of blood on the floor
        lsr
        lsr
        lsr
        sta zp_x
        lda p_y,x
        lsr
        lsr
        lsr
        sta zp_y
        lda #CH_POOL0
        jsr place_decal
        ldx zp_i
        lda p_lives,x
        beq up_gone
        jmp spawn_player
up_gone:
        lda #0
        sta p_alive,x
        rts

; ---------------------------------------------------------------------------
; shots
; ---------------------------------------------------------------------------
; fire_shot - X = player (zp_i) - the shot is born at the muzzle
fire_shot:
        ldy p_dir,x
        lda p_x,x
        clc
        adc shot_ox,y
        sta s_x,x
        lda p_y,x
        clc
        adc shot_oy,y
        sta s_y,x
        tya
        sta s_dir,x
        lda #1
        sta s_active,x
        lda #FIRE_FLASH
        sta p_fire,x
        lda #SND_SHOT
        jmp snd_play

; update_shots - X = shot 0..6. A shot flies shot_spd pixels per tick, one pixel at a time. The bolt is an 8 x 8 picture;
; its leading pixel (lead_off) meets a wall when it reaches one of the two pixel lines of a wall - the pixel
; lines of the north / west wall of cell k are pixels 16k and 16k+1 of that axis (the border walls are the
; pixels 174-175 and 158-159). The shot stops with its tip touching the wall.
update_shots:
        ldx #6
us_loop:
        stx zp_i
        lda s_active,x
        bne us_act
        jmp us_next
us_act:
        lda shot_spd,x
        sta zp_n
us_step:
        ldx zp_i
        ldy s_dir,x
        sty zp_d
        lda s_x,x
        clc
        adc dir_dx,y
        sta zp_t0               ; new x
        lda s_y,x
        clc
        adc dir_dy,y
        sta zp_t1               ; new y
        cpy #2
        bcs us_h
        lda zp_t1               ; vertical - lead row
        clc
        adc lead_off,y
        sta zp_t2
        cmp shot_max,y
        bcs us_blocked
        and #14
        bne us_move             ; not on a wall line
        lda zp_t2
        and #$f0                ; cell row * 16
        sta zp_t3
        lda s_x,x
        lsr
        lsr
        lsr
        lsr
        clc
        adc zp_t3
        jmp us_wall
us_h:
        lda zp_t0               ; horizontal - lead column
        clc
        adc lead_off,y
        sta zp_t2
        cmp shot_max,y
        bcs us_blocked
        and #14
        bne us_move
        lda s_y,x
        and #$f0
        sta zp_t3
        lda zp_t2
        lsr
        lsr
        lsr
        lsr
        clc
        adc zp_t3
us_wall:
        tay                     ; cell index
        ldx zp_d
        lda (mz),y
        and shot_wbit,x
        bne us_blocked
us_move:
        ldx zp_i
        lda zp_t0
        sta s_x,x
        lda zp_t1
        sta s_y,x
        dec zp_n
        bne us_step
        jmp us_next
us_blocked:
        ldx zp_i
        lda #0
        sta s_active,x
us_next:
        ldx zp_i
        dex
        bmi us_end
        jmp us_loop
us_end:
        rts

; place_decal - A = first of four characters, zp_x,zp_y = character position - blood on the floor
; (only on empty floor characters - never over a wall)
place_decal:
        sta zp_t2
        jsr set_ptrs
        ldx #0
pdc_l:
        ldy qoff,x
        lda (bg),y
        bne pdc_skip
        txa
        clc
        adc zp_t2
        sta (bg),y
pdc_skip:
        inx
        cpx #4
        bne pdc_l
        ; the background changed - only the drawn slots that stand on one of the four characters must be composited again
        ; over the new background (r_fr = $ff makes their next update do it); every other slot is left alone
        lda zp_x
        clc
        adc #2
        sta zp_t0               ; first column after the block
        lda zp_y
        clc
        adc #2
        sta zp_t1               ; first row after the block
        ldx #13
pdc_inv:
        lda r_on,x
        beq pdc_next
        lda r_ex,x              ; overlap when  T.ex > x  and  T.cx < x + 2  (same for the rows)
        cmp zp_x
        beq pdc_next
        bcc pdc_next
        lda r_cx,x
        cmp zp_t0
        bcs pdc_next
        lda r_ey,x
        cmp zp_y
        beq pdc_next
        bcc pdc_next
        lda r_cy,x
        cmp zp_t1
        bcs pdc_next
        lda #$ff
        sta r_fr,x
pdc_next:
        dex
        bpl pdc_inv
        rts
qoff:       .byte 0,1,22,23         ; offsets of the four characters of a 2 x 2 block

; kill_player - X = player (only an alive, visible trooper can die)
kill_player:
        lda p_alive,x
        cmp #1
        bne kp_done
        lda p_inv,x
        bne kp_done
        lda #2
        sta p_alive,x
        lda #0
        sta p_danim,x
        sta s_active,x
        sta p_fire,x
        lda #6
        sta p_dtimer,x
        lda #FR_P_D0
        sta p_frame,x
        dec p_lives,x
        lda #1
        sta hud_dirty
        lda #SND_DEATH
        jmp snd_play
kp_done:
        rts

; add_score - X = player, zp_sa/zp_sb = BCD amount (low, middle byte)
add_score:
        lda score_off,x
        tax
        sed
        lda p_score,x
        clc
        adc zp_sa
        sta p_score,x
        lda p_score+1,x
        adc zp_sb
        sta p_score+1,x
        lda p_score+2,x
        adc #0
        sta p_score+2,x
        cld                     ; (cld leaves the carry alone)
        bcc as_fit
        lda #$99                ; past 999999 - stay at the top instead of wrapping to 000000
        sta p_score,x
        sta p_score+1,x
        sta p_score+2,x
as_fit:
        ; hi-score follows the best live score
        lda p_score+2,x
        cmp hi_score+2
        bcc as_done
        bne as_new
        lda p_score+1,x
        cmp hi_score+1
        bcc as_done
        bne as_new
        lda p_score,x
        cmp hi_score
        bcc as_done
as_new:
        lda p_score,x
        sta hi_score
        lda p_score+1,x
        sta hi_score+1
        lda p_score+2,x
        sta hi_score+2
as_done:
        lda #1
        sta hud_dirty
        rts

score_off:  .byte 0,3

; ---------------------------------------------------------------------------
; collisions - all by pixel distance
;   figure against figure  - the 10 x 10 pixel cores of the two figures overlap (|dx| < 10 and |dy| < 10)
;   shot against figure    - the collision point of the bolt (ctr_x/ctr_y) lies inside the 16 x 16 figure
; A shot moves 4 pixels per tick at most and the figure it can meet moves at most 2, while the figure is 15 pixels
; wide to a point, so a shot cannot jump over a figure between two ticks.
; ---------------------------------------------------------------------------
; near_fig - C=1 when figure (zp_fx,zp_fy) and figure (zp_sx,zp_sy) overlap
near_fig:
        lda zp_fx
        sec
        sbc zp_sx
        clc
        adc #9
        cmp #19
        bcs nf_no
        lda zp_fy
        sec
        sbc zp_sy
        clc
        adc #9
        cmp #19
        bcs nf_no
        sec
        rts
nf_no:
        clc
        rts

; in_fig - C=1 when the point (zp_sx,zp_sy) lies inside the 16 x 16 figure at (zp_fx,zp_fy)
in_fig:
        lda zp_sx
        sec
        sbc zp_fx
        sec
        sbc #1
        cmp #15
        bcs if_no
        lda zp_sy
        sec
        sbc zp_fy
        sec
        sbc #1
        cmp #15
        bcs if_no
        sec
        rts
if_no:
        clc
        rts

; kill_creature - Y = creature, zp_i = the player who shot it
kill_creature:
        lda #2
        sta e_alive,y
        lda #4
        sta e_timer,y
        lda #0
        sta e_anim,y
        lda #FR_B0
        sta e_frame,y
        dec e_left
        lda e_kind,y
        tax
        lda kind_pts,x
        sta zp_sb
        lda #0
        sta zp_sa
        ldx zp_i
        jsr add_score
        lda #SND_HIT
        jmp snd_play

; shot_point - X = shot -> zp_sx,zp_sy = its collision point
shot_point:
        ldy s_dir,x
        lda s_x,x
        clc
        adc ctr_x,y
        sta zp_sx
        lda s_y,x
        clc
        adc ctr_y,y
        sta zp_sy
        rts

collide:
        ; ---- trooper shots against creatures ----
        ldx #1
cl_s:
        stx zp_i
        lda s_active,x
        beq cl_sn
        jsr shot_point
        lda #4
        sta zp_t3
cl_se:
        ldy zp_t3
        lda e_alive,y
        cmp #1
        bne cl_sen
        lda e_x,y
        sta zp_fx
        lda e_y,y
        sta zp_fy
        jsr in_fig
        bcc cl_sen
        ldy zp_t3
        jsr kill_creature
        ldx zp_i
        lda #0
        sta s_active,x
        jmp cl_sn
cl_sen:
        dec zp_t3
        bpl cl_se
cl_sn:
        ldx zp_i
        dex
        bpl cl_s
        ; ---- creatures against troopers - the 10 x 10 pixel cores overlap (|dx| < 10 and |dy| < 10); tested inline, most
        ; pairs are far apart and leave on the first compare
        lda #4
        sta zp_t3
cl_e:
        ldy zp_t3
        lda e_alive,y
        cmp #1
        bne cl_en
        ldx #1
cl_ep:
        lda p_alive,x
        cmp #1
        bne cl_epn
        lda p_inv,x
        bne cl_epn
        lda e_x,y
        sec
        sbc p_x,x
        clc
        adc #9
        cmp #19
        bcs cl_epn
        lda e_y,y
        sec
        sbc p_y,x
        clc
        adc #9
        cmp #19
        bcs cl_epn
        stx zp_i
        jsr kill_player
        ldy zp_t3
        ldx zp_i
cl_epn:
        dex
        bpl cl_ep
cl_en:
        dec zp_t3
        bpl cl_e
        ; ---- creature shots against troopers ----
        lda #4
        sta zp_t3
cl_es:
        ldy zp_t3
        lda es_active,y
        beq cl_esn
        ldx zp_t3
        inx
        inx                     ; shot index 2..6
        jsr shot_point
        ldx #1
cl_esp:
        stx zp_i
        lda p_alive,x
        cmp #1
        bne cl_espn
        lda p_inv,x
        bne cl_espn
        lda p_x,x
        sta zp_fx
        lda p_y,x
        sta zp_fy
        jsr in_fig
        bcc cl_espn
        ldy zp_t3
        lda #0
        sta es_active,y
        ldx zp_i
        jsr kill_player
        jmp cl_esn
cl_espn:
        ldx zp_i
        dex
        bpl cl_esp
cl_esn:
        dec zp_t3
        bpl cl_es
        rts
