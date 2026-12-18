; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; Loaded through the monitor (fw/remon): runs a list of bus accesses and nothing else, for the bench round of the
; gate array IC28 and the LA32's CPU side (host side: model/tools/gabench.py, which
; builds the list, refuses every address from FF00 on and 8000-BFFF, and reads the log back).
; The monitor's poke does the firmware's handshake by itself (P2.2, F9BF, F800); a test of the handshake needs
; code that does only what the list says.  Runs as every called routine: interrupts off, 6 MHz.
; List at C100 (written by the host), log at D100.  Returns AX = the log's end.  One entry:
;   00                 end
;   01 lo hi v         write v to hi:lo
;   02 lo hi           read hi:lo, the byte to the log
;   03 n               wait n turns of dbnz (n = 0: 256); about 2.0 us each at 6 MHz
;   04 n               n samples of P2 to the log (bit 1 = INTE0 = the LA32's /INT, bit 2 = INTE1 = IC28's INT2),
;                      one per turn of the loop
;   05                 EXIC1 to the log (bit 7 = EXIF1: an edge on INTE1 since it was cleared), then EXIC0 (EXIF0)
;   06                 clear EXIF1 and EXIF0 (the request flags only: both stay masked as the monitor has them)
;   07 n               wait n * 256 turns
;   08 lo hi v1 v2     write v1, then v2 to hi:lo with nothing between (two bus writes, one instruction apart)
;   09 lo hi v         write v to hi:lo, then read F007 (the chorus chip's status) in the next instruction, to the log
;   0A lo hi v n       write v to hi:lo, then n samples of P2 at once (the first one a few us behind the write, not
;                      the ~23 us of the dispatch in front of 04)
; Registers: DE = list, HL = log, VP = the address of an access.  No port, no mode register and no stack use
; but the calls; nothing here runs from the internal RAM.
        cpu     78310
        page    0
        include "reg78310.inc"

        org     0c000h
        movw    de,#0c100h
        movw    hl,#0d100h
next:
        mov     a,[de+]
        cmp     a,#01h
        bz      op_w
        cmp     a,#02h
        bz      op_r
        cmp     a,#03h
        bz      op_d
        cmp     a,#04h
        bz      op_s
        cmp     a,#05h
        bz      op_x
        cmp     a,#06h
        bz      op_c
        cmp     a,#07h
        bz      op_dl
        cmp     a,#08h
        bz      op_w2
        cmp     a,#09h
        bz      op_wr
        cmp     a,#0ah
        bz      op_ws
        movw    ax,hl                   ; 00 (and every unknown byte): end
        ret
op_w:
        call    !getvp
        mov     a,[de+]
        mov     [vp],a
        br      next
op_r:
        call    !getvp
        mov     a,[vp]
        mov     [hl+],a
        br      next
op_d:
        mov     a,[de+]
        mov     b,a
d1:
        dbnz    b,d1
        br      next
op_s:
        mov     a,[de+]
        mov     b,a
s1:
        mov     a,P2
        mov     [hl+],a
        dbnz    b,s1
        br      next
op_x:
        mov     a,EXIC1
        mov     [hl+],a
        mov     a,EXIC0
        mov     [hl+],a
        br      next
op_c:
        clr1    EXIC1.7
        clr1    EXIC0.7
        br      next
op_dl:
        mov     a,[de+]
        mov     c,a
        mov     b,#00h
dl1:
        dbnz    b,dl1
        dbnz    c,dl1
        br      next
op_w2:
        call    !getvp
        mov     a,[de+]
        mov     c,a
        mov     a,[de+]
        xch     a,c
        mov     [vp],a
        xch     a,c
        mov     [vp],a
        br      next
op_wr:
        call    !getvp
        mov     a,[de+]
        mov     [vp],a
        mov     a,!0f007h
        mov     [hl+],a
        br      next
op_ws:
        call    !getvp
        mov     a,[de+]
        mov     c,a
        mov     a,[de+]
        mov     b,a
        mov     a,c
        mov     [vp],a
        br      s1
getvp:
        mov     a,[de+]
        mov     x,a
        mov     a,[de+]
        movw    vp,ax
        ret
