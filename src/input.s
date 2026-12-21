; ---------------------------------------------------------------------------
; input.s - joystick (player 1) and keyboard matrix (player 2)
;
; Input byte layout (active high, same for both players and for p2_override) -
;   bit0 up   bit1 down   bit2 left   bit3 right   bit4 fire
;
; Player 1 - joystick on VIA1 $9111 (bit2 up, bit3 down, bit4 left, bit5 fire, 0 = pressed);
;           right is VIA2 $9120 bit7 (read as an input pin - see below).
; Player 2 - keys W A S D and SPACE read straight from the matrix. The KERNAL scan routine
;           selects column n by writing a 0 in bit n of $9120, reads the rows from
;           $9121 and uses index column*8+row into the decode table at $EC5E (checked
;           against the VICE kernal ROM) -
;             W = column 1 row 1, A = column 2 row 1, D = column 2 row 2,
;             S = column 5 row 1, SPACE = column 4 row 0.
;
; The joystick right switch and keyboard column 7 share PB7 of VIA 2. PB7 is therefore never driven here (bit 7 of the
; data direction register stays an input), so a closed right switch is never a short against an output that is driven
; high. Columns 0-6 are selected as usual (a 0 in the bit). But a closed switch pulls PB7 low by itself, which selects
; column 7 in every column read - the keys 2 4 6 8 0 - HOME F7 - and those would show up as W A S D SPACE (2, 4 and 6
; sit on rows 0, 1 and 2). So first, with no column selected by the program, the rows are read once. A low row is a
; column 7 key that is held (only possible while right is held). kb_g has a 1 in those row bits and every later row
; read is ORed with it. This cannot be tested in VICE, which does not model the switch selecting a column.
; ---------------------------------------------------------------------------

; read_inputs - fills in_p (player 1) and in_p+1 (player 2)
read_inputs:
        lda #$7f
        sta VIA2_DDRB           ; PB7 stays an input for ever (joystick right line)
        lda #$ff
        sta VIA2_PB             ; no column selected by the program
        lda #0
        sta kb_g
        jsr kb_settle           ; rows - low only for column 7 keys, and only while the right switch selects column 7
        eor #$ff
        sta kb_g                ; ghost rows
        lda VIA2_PB
        sta joy_r               ; bit 7 low = joystick right
        lda #0
        sta kb_a
        lda #$fd                ; column 1 - W
        sta VIA2_PB
        jsr kb_settle
        and #$02
        bne ri_nw
        lda kb_a
        ora #IN_UP
        sta kb_a
ri_nw:
        lda #$fb                ; column 2 - A (row 1), D (row 2)
        sta VIA2_PB
        jsr kb_settle
        sta joy_t
        and #$02
        bne ri_na
        lda kb_a
        ora #IN_LEFT
        sta kb_a
ri_na:
        lda joy_t
        and #$04
        bne ri_nd
        lda kb_a
        ora #IN_RIGHT
        sta kb_a
ri_nd:
        lda #$df                ; column 5 - S (row 1)
        sta VIA2_PB
        jsr kb_settle
        and #$02
        bne ri_ns
        lda kb_a
        ora #IN_DOWN
        sta kb_a
ri_ns:
        lda #$ef                ; column 4 - SPACE (row 0)
        sta VIA2_PB
        jsr kb_settle
        and #$01
        bne ri_nsp
        lda kb_a
        ora #IN_FIRE
        sta kb_a
ri_nsp:
        lda #$ff
        sta VIA2_PB             ; deselect every column
        ; ---- joystick ----
        lda VIA1_PA
        eor #$ff
        sta joy_t               ; active high - bit2 up, bit3 down, bit4 left, bit5 fire
        lda joy_t
        lsr
        lsr                     ; bit0 up, bit1 down, bit2 left, bit3 fire
        tax
        and #$07
        sta joy_t
        txa
        and #$08
        asl                     ; fire -> bit 4
        ora joy_t
        sta joy_t
        lda joy_r
        bmi ri_noright
        lda joy_t
        ora #IN_RIGHT
        sta joy_t
ri_noright:
        lda joy_t
        sta in_p
        lda p1_override         ; test hook
        beq ri_nop1
        sta in_p
ri_nop1:
        ; ---- player 2 - test override or keyboard ----
        lda p2_override
        bne ri_p2
        lda kb_a
ri_p2:
        sta in_p+1
        rts

; kb_settle - read the rows twice until two reads agree (like the KERNAL); returns A = rows (ghost rows set)
kb_settle:
        lda VIA2_PA
ks_again:
        cmp VIA2_PA
        beq ks_ok
        lda VIA2_PA
        jmp ks_again
ks_ok:
        ora kb_g                ; (rows that only show a held column 7 key through the joystick right switch are not ours)
        rts
