; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; Loaded through the monitor (fw/remon): toggles one 16-bit LA32 register between two values in a loop, for the smoothing slew
; test (model/tools/la32/slew.py; docs/la32_registers.md, "Smoothing slew").  Like the firmware: low byte (even address) first,
; the high byte (odd address) commits.  Between the writes a delay of about PAR+7 x 0.35 ms plus 0..7 short loops, so the
; write moves against the 32 kHz frame.  Parameters at C0C0 (written by the host):
;   +0 / +1 even address low / high, +2 / +3 odd address low / high, +4 / +5 value 1 low / high, +6 / +7 value 0 low / high,
;   +8 number of toggle pairs, +9 delay (outer loops)
        cpu     78310
        page    0
        include "reg78310.inc"

PAR     equ     0c0c0h
CNT     equ     0fe30h
OUTER   equ     0fe31h

        org     0c000h
        mov     a,!PAR+0
        mov     l,a
        mov     a,!PAR+1
        mov     h,a
        mov     a,!PAR+2
        mov     e,a
        mov     a,!PAR+3
        mov     d,a
        mov     a,!PAR+8
        mov     CNT,a
        mov     b,#00h
loop:
        mov     a,!PAR+4
        mov     [hl],a
        mov     a,!PAR+5
        mov     [de],a                  ; commit value 1
        call    !delay
        mov     a,!PAR+6
        mov     [hl],a
        mov     a,!PAR+7
        mov     [de],a                  ; commit value 0
        call    !delay
        inc     b
        dbnz    CNT,loop
        ret
delay:
        mov     a,!PAR+9
        mov     OUTER,a
dl0:
        mov     c,#00h
dl1:
        dbnz    c,dl1
        dbnz    OUTER,dl0
        mov     a,b                     ; 1..8 more short loops, so that the write moves against the sample frame
        and     a,#07h
        inc     a
        mov     c,a
dl2:
        dbnz    c,dl2
        ret
