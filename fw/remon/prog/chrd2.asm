; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; Loaded through the monitor (fw/remon): how far apart must two reads of the chorus read port be for the second to return
; what the first selected?  Selects the address at C0F0 (write to F007), then reads F002, F007, F007, F007, F002, F007 with a
; delay of C0F3 x dbnz (about 5 us each) before every read; the six bytes go to D100.
; write C000, write C0F0 <addr> 00 00 <delay>, call C000, read D100 6.
        cpu     78310
        page    0
        include "reg78310.inc"

        org     0c000h
        movw    hl,#0d100h
        mov     a,!0c0f0h
        mov     !0f007h,a
        call    !dly
        mov     a,!0f002h
        mov     [hl+],a
        call    !dly
        mov     a,!0f007h
        mov     [hl+],a
        call    !dly
        mov     a,!0f007h
        mov     [hl+],a
        call    !dly
        mov     a,!0f007h
        mov     [hl+],a
        call    !dly
        mov     a,!0f002h
        mov     [hl+],a
        call    !dly
        mov     a,!0f007h
        mov     [hl+],a
        ret
dly:
        mov     a,!0c0f3h
        mov     c,a
d1:
        dbnz    c,d1
        ret
