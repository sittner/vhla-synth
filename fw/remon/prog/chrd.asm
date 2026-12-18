; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; Loaded through the monitor (fw/remon): what does F007 return around a register write?  The firmware's sequence
; (B4:B033: poll F007, write F007 / F000 / F001) with four raw reads of F007 logged at each point instead of the poll:
; before, after the address write, after the high byte, after the low byte.  Register address at C0F0, value at C0F1 (high),
; C0F2 (low); 16 bytes to D100.   write C000, write C0F0, call C000, read D100 16.
        cpu     78310
        page    0
        include "reg78310.inc"

        org     0c000h
        movw    hl,#0d100h
        call    !rd4
        mov     a,!0c0f0h
        mov     !0f007h,a
        call    !rd4
        mov     a,!0c0f1h
        mov     !0f000h,a
        call    !rd4
        mov     a,!0c0f2h
        mov     !0f001h,a
        call    !rd4
        ret
rd4:
        mov     a,!0f007h
        mov     [hl+],a
        mov     a,!0f007h
        mov     [hl+],a
        mov     a,!0f007h
        mov     [hl+],a
        mov     a,!0f007h
        mov     [hl+],a
        ret
