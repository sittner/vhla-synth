; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; Loaded through the monitor (fw/remon) by hdl/stage2/tools/stage2test.py: the LA32's preamble (hdl/stage2/README.md
; 6.2). It brings the LA32 into the state a fresh reference (model/tools/la32 la32sim --sched) has after the same
; writes, whatever the LA32 did before:
;   1. FD02 = 05H: stepped mode, capture off, the LA32 held in reset (its registers: control, W46, SM0-2, INTF, INTV,
;      the latch, the accumulators, the words, the bank: 0, as the reference's constructor); FD02 = 01H releases it;
;      one frame run arms it (the LA32 starts at a frame start it sees with its ce high: it then stands at slot 0
;      clock 0, as the reference before its first frame)
;   2. every word of the register file written (files 0-5, 32 entries each, low byte first): the ramps (files 0, 2)
;      00FFH (towards 0, down, the fastest: every ramp arrives from any level within 141 frames, the arrival clears
;      its low 16 bits), WAVE 0000H, PITCH 8000H (not held), CTRL 0000H; file 5 per group of 8 entries: the targets
;      8000H, 8000H, F5FFH (no pulse-width or cutoff modulation, the firmware's resting level: docs/la32_registers.md
;      "Register files"), the unused entries 3, 4 0000H, the working copies 4000H, 4000H, 7AFFH (the targets' halves:
;      where the slew rests)
;   3. 160 frames
;   4. files 0-4 again: the ramps 0000H (speed 0: no more reports), PITCH FFFFH (held: the phase 0, the levels
;      cleared), WAVE and CTRL 0000H; 2 frames
; Then the state RAM (phase, ramps), the ring store (silent for two frames), the register file and the registers are
; the reference's after the same writes. Each run: FD2F / FD30 = the frames, then FD04 bit 3 polled until clear (the
; run done). Returns A = 00H, X = 00H. Interrupts are off (the monitor's `call`).
        cpu     78310
        page    0
        include "reg78310.inc"

T_CTL   equ     0fd02h                  ; stage2_test: control (bit 0 stepped, 1 capture, 2 the LA32 in reset)
T_ST    equ     0fd04h                  ; status (bit 3 a run pending or under way)
T_RUNL  equ     0fd2fh                  ; the frames to run (low, then high: loads)
T_RUNH  equ     0fd30h
LA32    equ     0e000h                  ; file f, entry p: E000H + f * 100H + p * 2 (low), + 1 (high)
LO      equ     0fe30h                  ; scratch (the monitor uses FE20-FE29)
HI      equ     0fe31h

        org     0c000h
        mov     a,#05h
        mov     !T_CTL,a                ; stepped, the LA32 in reset
        mov     c,#0ffh
dly:
        dbnz    c,$dly                  ; (a millisecond: some frames)
        mov     a,#01h
        mov     !T_CTL,a                ; released, stepped
        mov     a,#01h
        call    !run                    ; arm
        movw    de,#vals1
        call    !fill                   ; files 0-4
        movw    de,#vals5
        call    !fill5                  ; file 5
        mov     a,#160
        call    !run
        movw    de,#vals2
        call    !fill
        mov     a,#02h
        call    !run
        mov     a,#00h
        mov     x,#00h
        ret

; run A frames (A > 0) and wait until done. Clobbers A.
run:
        mov     !T_RUNL,a
        mov     a,#00h
        mov     !T_RUNH,a
rw:
        mov     a,!T_ST
        and     a,#08h
        bnz     $rw
        ret

; files 0-4 from the table at DE (per file: low byte, high byte). Clobbers AX, B, C, HL, DE, LO, HI.
fill:
        movw    hl,#LA32
        mov     b,#05h
ff:
        mov     a,[de+]
        mov     LO,a
        mov     a,[de+]
        mov     HI,a
        mov     c,#20h
fp:
        mov     a,LO
        mov     [hl+],a                 ; low byte (the LA32's latch)
        mov     a,HI
        mov     [hl+],a                 ; high byte (commits the word)
        dbnz    c,$fp
        movw    ax,hl                   ; the next file: E000H + f * 100H (HL is at the file's 40H)
        addw    ax,#00c0h
        movw    hl,ax
        dbnz    b,$ff
        ret

; file 5: the 8 words at DE (low, high) four times. Clobbers A, B, C, HL, DE.
fill5:
        movw    hl,#LA32+500h
        mov     b,#04h
f5g:
        push    de
        mov     c,#10h
f5b:
        mov     a,[de+]
        mov     [hl+],a                 ; low, high, low, ... (16 bytes: 8 words)
        dbnz    c,$f5b
        pop     de
        dbnz    b,$f5g
        ret

; (low, high) for files 0 - 4
vals1:  db      0ffh, 00h, 00h, 00h, 0ffh, 00h, 00h, 80h, 00h, 00h
vals2:  db      00h, 00h, 00h, 00h, 00h, 00h, 0ffh, 0ffh, 00h, 00h
; file 5, one group: targets 0-2, unused 3-4, working copies 5-7
vals5:  dw      8000h, 8000h, 0f5ffh, 0000h, 0000h, 4000h, 4000h, 7affh
        db      0a5h                    ; (an end mark: the host strips trailing zero bytes of the image)
