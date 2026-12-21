; ---------------------------------------------------------------------------
; enemies.s - the three horrors, emerging from the nest, and the spitter's shots
;   kind 0 wanderer - slow, picks a random way at junctions
;   kind 1 hunter   - fast, heads for the nearer trooper (with some randomness)
;   kind 2 spitter  - wanders and spits along a corridor when a trooper is in line (level 3+)
; Creatures walk pixel by pixel on the cell lanes (fig_move in players.s, slots 2-6) and choose their way only
; when they stand exactly on a cell. Creature index c = figure slot - 2.
; ---------------------------------------------------------------------------

; rand - 8 bit Galois LFSR, A = result
rand:
        lda rng
        asl
        bcc rn_ok
        eor #$1d
rn_ok:
        sta rng
        rts

absval:
        bpl av_ok
        eor #$ff
        clc
        adc #1
av_ok:
        rts

kind_pattern: .byte 0,0,1,0,1,2,0,1

; pick_kind - -> A = kind for the next creature to emerge (uses spawned count and level)
pick_kind:
        lda spawned
        clc
        adc level
        and #7
        tax
        lda kind_pattern,x
        cmp #2
        bne pk_notspit
        ldx level
        cpx #3
        bcs pk_ok               ; spitters from level 3
        lda #1
pk_notspit:
        cmp #1
        bne pk_ok
        ldx level
        cpx #2
        bcs pk_ok               ; hunters from level 2
        lda #0
pk_ok:
        rts

; set_speed - X = creature - its speed from its kind and the level. The bonus (level_bonus, 1/256 pixel per tick) keeps
; rising until level 10 - wanderer 0.75 to 0.95, hunter 1.25 to 1.45 (still slower than a trooper at 1.5, so a hunter can be
; outrun and the game stays fair), spitter 0.82 to 1.02
set_speed:
        lda level
        sec
        sbc #1
        cmp #10
        bcc ss_ok
        lda #9
ss_ok:
        tay
        lda level_bonus,y
        sta zp_t0
        ldy e_kind,x
        lda spd_lo,y
        clc
        adc zp_t0
        sta f_spl+2,x
        lda spd_hi,y
        adc #0
        sta f_spi+2,x
        rts

; spit_cooldown - returns A = ticks a spitter reloads at the current level. It is 90 minus twice the level and never
; below 60 - a shot needs at most 59 ticks to cross the maze, and the 8 bit arithmetic must not wrap at high levels
spit_cooldown:
        lda level
        cmp #15
        bcs sc_min              ; 90 - 2 * 15 = 60
        asl
        sta zp_t0
        lda #90
        sec
        sbc zp_t0
        rts
sc_min:
        lda #60
        rts

; spawn_gap - returns A = ticks between two creatures emerging. It is 80 minus six times the level and never below
; 24 (reached at level 10) - the test is made before multiplying, so the 8 bit product cannot wrap
spawn_gap:
        lda level
        cmp #10
        bcs sg_min
        asl
        sta zp_t0
        asl
        clc
        adc zp_t0               ; 6 * level (at most 54)
        sta zp_t0
        lda #80
        sec
        sbc zp_t0
        cmp #24
        bcs sg_ret
sg_min:
        lda #24
sg_ret:
        rts

update_enemies:
        jsr try_spawn
        ldx #4
ue_loop:
        stx zp_c
        lda e_alive,x
        beq ue_next
        cmp #2
        beq ue_burst
        lda e_cool,x
        beq ue_nocool
        dec e_cool,x
ue_nocool:
        inx
        inx                     ; figure slot
        jsr fig_move
        ldx zp_c
        jsr set_e_frame
        jmp ue_next
ue_burst:
        dec e_timer,x
        bne ue_next
        inc e_anim,x
        lda e_anim,x
        cmp #4
        beq ue_gone
        lda #4
        sta e_timer,x
        clc
        lda e_anim,x
        adc #FR_B0
        sta e_frame,x
        jmp ue_next
ue_gone:
        lda #0
        sta e_alive,x
        lda e_x,x               ; remains on the floor until the level ends
        lsr
        lsr
        lsr
        sta zp_x
        lda e_y,x
        lsr
        lsr
        lsr
        sta zp_y
        lda #CH_REM0
        jsr place_decal
ue_next:
        ldx zp_c
        dex
        bpl ue_loop
        rts

; try_spawn - a creature emerges from the nest when it is free and no trooper stands near it
try_spawn:
        lda e_spawn
        beq ts_ret
        lda spawn_timer
        beq ts_go
        dec spawn_timer
ts_ret:
        rts
ts_go:
        ldx #4
ts_f:
        lda e_alive,x
        beq ts_have
        dex
        bpl ts_f
        rts
ts_have:
        stx zp_c
        ldy #1
ts_p:
        lda p_alive,y
        beq ts_pn
        lda p_x,y
        sec
        sbc #NEST_X
        jsr absval
        cmp #48
        bcs ts_pn
        lda p_y,y
        sec
        sbc #NEST_Y
        jsr absval
        cmp #48
        bcs ts_pn
        lda spawn_block         ; a trooper is too close - try again next tick, but a camper must not stop the level
        cmp #SPAWN_PATIENCE     ; for ever - after SPAWN_PATIENCE ticks (2 s) the creature emerges anyway
        bcs ts_force
        inc spawn_block
        rts
ts_pn:
        dey
        bpl ts_p
ts_force:
        lda #0
        sta spawn_block
        jsr pick_kind
        ldx zp_c
        sta e_kind,x
        lda #NEST_X
        sta e_x,x
        lda #NEST_Y
        sta e_y,x
        jsr rand
        and #3
        sta e_dir,x
        lda #1
        sta e_alive,x
        lda #0
        sta f_dist+2,x
        sta f_acc+2,x
        sta e_anim,x            ; (es_active is left alone - a spit shot of the creature that used this slot before keeps
        jsr rand                ; flying until it hits a wall or a trooper)
        and #1
        sta e_face,x
        lda #60
        sta e_cool,x
        jsr set_speed
        jsr set_e_frame
        dec e_spawn
        inc spawned
        jsr spawn_gap
        sta spawn_timer
        rts

; set_e_frame - X = creature - frame number from kind, facing and the distance walked
set_e_frame:
        lda e_kind,x
        asl
        asl
        asl
        sta zp_t0
        lda e_face,x
        asl
        asl
        ora zp_t0
        sta zp_t0
        lda f_dist+2,x
        lsr
        lsr
        and #3
        ora zp_t0
        clc
        adc #FR_C0_L0
        sta e_frame,x
        rts

; dec_creature - X = figure slot of a creature standing on a cell. Chooses the way (and may spit), C=1.
dec_creature:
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
        jsr choose_dir
        ldx zp_i
        sta p_dir,x
        cmp #2
        bcc dc_nf
        and #1
        sta e_face-2,x          ; left = 0, right = 1
dc_nf:
        lda e_kind-2,x
        cmp #2
        bne dc_go
        lda e_cool-2,x
        bne dc_go
        lda s_active,x          ; (a spitter never overwrites its own shot that is still flying)
        bne dc_go
        jsr spitter_fire
dc_go:
        sec
        rts

; choose_dir - zp_i = creature slot, zp_fx/zp_fy its cell -> A = direction
choose_dir:
        lda #0
        sta opt_cnt
        sta zp_t2
cd_loop:
        lda zp_t2
        jsr cell_open
        bcc cd_next
        ldx zp_i
        ldy p_dir,x
        lda dir_rev,y
        cmp zp_t2
        beq cd_next             ; no turning back (unless there is no other way)
        ldx opt_cnt
        lda zp_t2
        sta opt_dir,x
        inc opt_cnt
cd_next:
        inc zp_t2
        lda zp_t2
        cmp #4
        bne cd_loop
        lda opt_cnt
        bne cd_have
        ldx zp_i                ; a dead end - turn round
        ldy p_dir,x
        lda dir_rev,y
        sta opt_dir
        lda #1
        sta opt_cnt
cd_have:
        ldx zp_i
        lda e_kind-2,x
        cmp #1
        bne cd_random
        jsr rand
        and #3
        beq cd_random           ; one time in four the hunter takes a random way
        jmp cd_chase
cd_random:
        jsr rand
        and #3
cd_mod:
        cmp opt_cnt
        bcc cd_pick
        sec
        sbc opt_cnt
        jmp cd_mod
cd_pick:
        tax
        lda opt_dir,x
        rts
cd_chase:
        jsr find_target
        bcc cd_random
        lda #$ff
        sta zp_t3               ; best distance so far
        lda opt_dir
        sta zp_t1               ; best direction
        ldy #0
cc_loop:
        sty zp_t2
        ldx opt_dir,y
        lda zp_fx
        clc
        adc dir_dx,x
        sec
        sbc tgt_x
        jsr absval
        sta zp_t0
        lda zp_fy
        clc
        adc dir_dy,x
        sec
        sbc tgt_y
        jsr absval
        clc
        adc zp_t0
        cmp zp_t3
        bcs cc_next
        sta zp_t3
        stx zp_t1
cc_next:
        ldy zp_t2
        iny
        cpy opt_cnt
        bne cc_loop
        lda zp_t1
        rts

; troop_cell - Y = trooper -> zp_t0,zp_t1 = the cell its centre is in
troop_cell:
        lda p_x,y
        clc
        adc #8
        lsr
        lsr
        lsr
        lsr
        sta zp_t0
        lda p_y,y
        clc
        adc #8
        lsr
        lsr
        lsr
        lsr
        sta zp_t1
        rts

; find_target - nearest live trooper to cell zp_fx,zp_fy -> tgt_x,tgt_y (cells), C=1 if there is one
find_target:
        lda #$ff
        sta zp_t3
        lda #0
        sta zp_t2               ; found flag
        ldy #1
ft_loop:
        lda p_alive,y
        cmp #1
        bne ft_next
        jsr troop_cell
        lda zp_t0
        sec
        sbc zp_fx
        jsr absval
        sta zp_e
        lda zp_t1
        sec
        sbc zp_fy
        jsr absval
        clc
        adc zp_e
        cmp zp_t3
        bcs ft_next
        sta zp_t3
        lda zp_t0
        sta tgt_x
        lda zp_t1
        sta tgt_y
        lda #1
        sta zp_t2
ft_next:
        dey
        bpl ft_loop
        lda zp_t2
        lsr                     ; C = found
        rts

; spitter_fire - zp_i = creature slot standing on cell zp_fx,zp_fy - spit along a corridor when a trooper
; is in line (same row or column of cells) and every cell edge on the way is open
spitter_fire:
        ldy #1
sf_p:
        sty zp_e
        lda p_alive,y
        cmp #1
        beq sf_alive
        jmp sf_next
sf_alive:
        jsr troop_cell
        lda zp_t1
        cmp zp_fy
        beq sf_row
        lda zp_t0
        cmp zp_fx
        beq sf_col
        jmp sf_next
sf_col:
        lda zp_t1               ; same column
        sec
        sbc zp_fy
        bcs sf_down
        eor #$ff
        clc
        adc #1
        ldy #DIR_UP
        jmp sf_have
sf_down:
        ldy #DIR_DOWN
        jmp sf_have
sf_row:
        lda zp_t0
        sec
        sbc zp_fx
        bcs sf_right
        eor #$ff
        clc
        adc #1
        ldy #DIR_LEFT
        jmp sf_have
sf_right:
        ldy #DIR_RIGHT
sf_have:
        sta zp_t3               ; number of cells to the trooper
        sty zp_d                ; direction
        lda zp_t3
        beq sf_next             ; the same cell
        lda zp_fx
        sta zp_sx
        lda zp_fy
        sta zp_sy
sf_walk:
        lda zp_sx
        sta zp_fx
        lda zp_sy
        sta zp_fy
        lda zp_d
        jsr cell_open
        bcc sf_blocked
        ldy zp_d
        lda zp_sx
        clc
        adc dir_dx,y
        sta zp_sx
        lda zp_sy
        clc
        adc dir_dy,y
        sta zp_sy
        dec zp_t3
        bne sf_walk
        ; the line is clear - spit
        ldx zp_i
        ldy zp_d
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
        jsr spit_cooldown
        sta e_cool-2,x
        lda #SND_ESHOT
        jmp snd_play
sf_blocked:
        ldx zp_i                ; (the cell scratch was overwritten - restore the creature's cell)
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
sf_next:
        ldx zp_i
        ldy zp_e
        dey
        bmi sf_end
        jmp sf_p
sf_end:
        rts
