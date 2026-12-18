; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; Loaded through the monitor (fw/remon): how long is the chorus chip busy (F007.7) after a register write?
; 256 writes of register 98 = 0x400 at sweeping phases against the sample frame; after each one the number of polls until the
; busy bit is clear goes to D100.. and the first raw read of F007 to D200.. (one poll loop = PL clocks, see the listing / the emulator).  write C000, call C000, read D100.
        cpu     78310
        page    0
        include "reg78310.inc"

        org     0c000h
        movw    hl,#0d100h
        movw    de,#0d200h
        mov     b,#00h                  ; 256 iterations
loop:
        mov     a,#98h
        mov     !0f007h,a
        mov     a,#04h
        mov     !0f000h,a
        mov     a,#00h
        mov     !0f001h,a               ; commits the write
        mov     a,!0f007h               ; first read, raw, to D200..
        mov     [de+],a
        mov     c,#00h
poll:
        mov     a,!0f007h
        bf      a.7,pdone
        inc     c
        bnz     poll
pdone:
        mov     a,c
        mov     [hl+],a
        mov     a,b                     ; delay of 1..16 short loops: sweeps the phase
        and     a,#0fh
        inc     a
        mov     c,a
d1:
        dbnz    c,d1
        dbnz    b,loop
        ret
