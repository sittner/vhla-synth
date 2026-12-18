; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; Loaded through the monitor (fw/remon) by hdl/stage1/tools/stage1test.py: the HyperRAM windows through d550_bus
; (hdl/stage1/README.md 9). The monitor refuses the window 8000-BFFF and keeps the EPROM bank (P0 = 28H); this routine
; selects the banks itself (bank = P0.5 * 4 + P0.7 * 2 + P0.6: docs/system.md 3.2) and switches /EA low the way the
; L.A. chip test does (P0.4 an output at 0: 3.2).
;   PARM+0 n (bytes per window, 1 .. 255), PARM+1 / +2 the offset in the window (low, high: 0000-3FFF), PARM+3 loops
;   SRC (C408H): the n source bytes (the host's); STAT (C5FFH) returns the card's status byte (bank 3, BFFFH)
; Per loop: write phase: window k = 0 .. 3 (tone RAM low = bank 0, P0 = 08H; tone RAM high = bank 1, 48H; card low =
; bank 2, 88H; card high = bank 3, C8H) gets SRC[i] xor X_k at 8000H + offset + i, X_k = the window's P0 byte (so that
; the four windows hold different bytes: an alias between them is a mismatch); then the read phase: each window read
; back and compared, a mismatch counted (saturating at 255). Then /EA low: 0000H + offset ... read into EPL (the
; EPROM's low 8 KiB, HyperRAM 110000H + A: 7.6); /EA high, P0 = 28H again. Returns A = the mismatches, X = 00H.
; Interrupts are off (the monitor's `call`); scratch in the internal RAM FE30-FE34 (the monitor uses FE20-FE29).
        cpu     78310
        page    0
        include "reg78310.inc"

PARM    equ     0c400h
SRC     equ     0c408h                  ; (right behind PARM: one write)
EPL     equ     0c600h
STAT    equ     0c5ffh                  ; the card's status byte (right in front of EPL: one read)
NB      equ     0fe30h                  ; bytes per window
KW      equ     0fe31h                  ; window 0 .. 3
KX      equ     0fe32h                  ; its xor byte (= its P0 byte)
LCNT    equ     0fe33h                  ; loops left
ERRS    equ     0fe34h                  ; mismatches

        org     0c000h
        mov     a,!PARM
        mov     NB,a
        mov     a,!PARM+3
        mov     LCNT,a
        mov     ERRS,#00h
outer:
        mov     KW,#00h                 ; ---- write phase
wk:
        call    !selwin
        movw    hl,#SRC
        mov     a,NB
        mov     c,a
wi:
        mov     a,[hl+]
        xor     a,KX
        mov     [de+],a                 ; a HyperRAM write (tone RAM, or the card if mounted and writable)
        dbnz    c,$wi
        inc     KW
        cmp     KW,#04h
        bnz     $wk
        mov     KW,#00h                 ; ---- read phase
rk:
        call    !selwin
        movw    hl,#SRC
        mov     a,NB
        mov     c,a
ri:
        mov     a,[de+]                 ; a HyperRAM read (bus_wait: hdl/upd78312/README.md 4.5)
        mov     r4,a
        mov     a,[hl+]
        xor     a,KX
        cmp     a,r4
        bz      $rok
        cmp     ERRS,#0ffh
        bz      $rok
        inc     ERRS
rok:
        dbnz    c,$ri
        inc     KW
        cmp     KW,#04h
        bnz     $rk
        dbnz    LCNT,$outer
        mov     p0,#28h                 ; ---- the EPROM's 0000-1FFF: /EA low (P0.4 latch 0, PM0.4 = 0)
        mov     pm0,#00h
        mov     a,!PARM+2
        mov     h,a
        mov     a,!PARM+1
        mov     l,a
        movw    de,#EPL
        mov     a,NB
        mov     c,a
ei:
        mov     a,[hl+]                 ; with /EA low: the HyperRAM at 110000H + A
        mov     [de+],a
        dbnz    c,$ei
        mov     pm0,#10h                ; /EA high again (the R40 pull-up), as the monitor left it
        mov     p0,#0c8h                ; ---- the card's status byte: bank 3, BFFFH (d550_card)
        mov     a,!0bfffh
        mov     !STAT,a
        mov     p0,#28h
        mov     a,ERRS
        mov     x,#00h
        ret

; P0 for window KW, KX = that P0 byte, DE = 8000H + the offset. Clobbers A.
selwin:
        mov     a,KW
        shl     a,6
        or      a,#08h                  ; P0.3 high (the reverb chip's INCK, as the monitor keeps it)
        mov     p0,a
        mov     KX,a
        mov     a,!PARM+2
        or      a,#80h
        mov     d,a
        mov     a,!PARM+1
        mov     e,a
        ret
