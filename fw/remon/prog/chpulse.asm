; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; Loaded through the monitor (fw/remon): toggles one chorus register in a loop with a constant period, for the write timing
; test with the CPU's write strobe on the scope (model/tools/ramprog/chwr.py; docs/mb87137.md, "Write timing").
; The loop makes no other external write (no call, the counter is in internal RAM), so the write strobe shows bursts of three
; pulses: F007 (register select), F000 (high nibble), F001 (low byte: commits).
; Parameters at C0C0 (written by the host): +0 register, +1 / +2 value 1 high / low, +3 / +4 value 0, +5 periods / 256, +6 delay
        cpu     78310
        page    0
        include "reg78310.inc"

PAR     equ     0c0c0h
CNT     equ     0fe30h

        org     0c000h
        mov     a,!PAR+5
        mov     CNT,a
        mov     b,#00h
loop:
        mov     a,!PAR+0
        mov     !0f007h,a
        mov     a,!PAR+1
        mov     !0f000h,a
        mov     a,!PAR+2
        mov     !0f001h,a               ; commit value 1
        mov     a,!PAR+6
        mov     c,a
w1:
        dbnz    c,w1
        mov     a,!PAR+0
        mov     !0f007h,a
        mov     a,!PAR+3
        mov     !0f000h,a
        mov     a,!PAR+4
        mov     !0f001h,a               ; commit value 0
        mov     a,!PAR+6
        mov     c,a
w2:
        dbnz    c,w2
        dbnz    b,next
        dbnz    CNT,next
        ret
next:
        br      !loop
