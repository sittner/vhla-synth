; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; Loaded through the monitor (fw/remon): toggles two chorus registers in a loop, for the write timing test
; (model/tools/ramprog/chtime.py; docs/mb87137.md, "Write timing").  Event 1: register A = A1, then B = B1; event 2 (about half
; a period later): A = A0, then B = B0.  The two commits (writes to F001) of an event are a fixed number of CPU clocks apart.
; No busy wait: F007.7 was never seen set after a write (prog/chbusy.asm).  Parameters at C0C0 (written by the host):
;   +0 register A, +1 / +2 A1 high / low, +3 register B, +4 / +5 B1, +6 / +7 A0, +8 / +9 B0, +10 events / 256, +11 delay
        cpu     78310
        page    0
        include "reg78310.inc"

PAR     equ     0c0c0h
CNT     equ     0fe30h

        org     0c000h
        mov     a,!PAR+10
        mov     CNT,a
        mov     b,#00h
loop:
        mov     a,!PAR+0
        mov     !0f007h,a
        mov     a,!PAR+1
        mov     !0f000h,a
        mov     a,!PAR+2
        mov     !0f001h,a               ; commit A1
        mov     a,!PAR+3
        mov     !0f007h,a
        mov     a,!PAR+4
        mov     !0f000h,a
        mov     a,!PAR+5
        mov     !0f001h,a               ; commit B1
        call    !delay
        mov     a,!PAR+0
        mov     !0f007h,a
        mov     a,!PAR+6
        mov     !0f000h,a
        mov     a,!PAR+7
        mov     !0f001h,a               ; commit A0
        mov     a,!PAR+3
        mov     !0f007h,a
        mov     a,!PAR+8
        mov     !0f000h,a
        mov     a,!PAR+9
        mov     !0f001h,a               ; commit B0
        call    !delay
        dbnz    b,next
        dbnz    CNT,next
        ret
next:
        br      !loop
delay:
        mov     a,!PAR+11
        mov     c,a
dl1:
        dbnz    c,dl1
        mov     a,b                     ; 1..8 more loops, so that the phase against the sample frame keeps moving
        and     a,#07h
        inc     a
        mov     c,a
dl2:
        dbnz    c,dl2
        ret
