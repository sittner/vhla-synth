; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; The LA32's /INT into the CPU's INTE0 as the D-550's firmware uses it (hdl/vhla_synth/README.md 7.4: the board's hang
; reproduced): tb_s5int runs it on upd78312_chip with the LA32 core. The firmware's pattern: the
; EPROM silences voices before a patch set-up and `voice_start` silences one voice before a note (`voice_silence`,
; L:0FBB: ramp words that arrive at once), then waits with interrupts on and writes nothing until `la32_int` (L:0BAA)
; has answered every arrival with a hold word (`voice_start`'s L:06C0, the EPROM's wait for all of voice_busy); the
; handler tests P2.1 first (L:0BAE), reads the status byte and answers that one report; its hold word's high byte
; clears the LA32's pending request, and the other arrived ramps report again in their slots' tests.
; Per round k (ROUNDS of them):
;   1. with interrupts off, the file 0 ramp of all 32 partials "down, speed 127, target 0" (from level 0: each arrives
;      at once and reports again in every frame until held, la32_registers.md "Interrupt status byte"); then a delay
;      of k + 1 loops (the rounds start at different places of the frame);
;   2. interrupts on (the first report's edge under DI left EXIF0 set: the handler is entered at once), and the wait until the handler has answered 32 reports (a count in the internal RAM), with a time-out: a ramp that
;      has arrived reports within a frame (31.25 us) and the handler takes about 0.1 ms, so 10 x that is "no
;      interrupt came" (the loop below: 48 x 4 passes of about 20 states, about 0.6 ms, restarted by every answer).
;      On a time-out the round is "hung" and the main code holds the 32 ramps (as the firmware never does: its waits
;      have no time-out). Every answer's clear is followed by another pending ramp's test within a slot, so over the
;      rounds the clear falls at every distance in front of a test (the board's stops: 10 and 21 clocks).
;   The result port D000H (the work RAM; tb_s5int logs every write there): D000H = k, D001H = 1 (all answered) or 2
;   (hung) per round, D002H = AAH at the end.
        cpu     78310
        page    0
        include "reg78310.inc"

ROUNDS  equ     8
LEFT    equ     0fe80h                  ; reports still to answer (saddr)
KCNT    equ     0fe81h                  ; the round
LASTN   equ     0fe82h                  ; LEFT as the time-out loop saw it last

        org     2000h
        br      !start
        org     2006h                   ; INTE0 (vector 0004H through the mask ROM's table, as L:2006)
        br      !la_isr

        org     2100h
start:
        di
        movw    sp,#0dfffh
        mov     mm,#07h
        mov     rfm,#00h
        mov     stbc,#00h               ; fCLK = fXX / 2 (6 MHz states, the D-550's)
        mov     exic0,#07h              ; INTE0 unmasked, level 7, falling edge (INTM = 00H); DI / EI gate it
        mov     KCNT,#00h
round:
        di
        movw    hl,#0e000h              ; 1. file 0 of partials 0 - 31: down, speed 127, target 0
        mov     c,#32
wr:     mov     a,#0ffh
        mov     [hl+],a
        mov     a,#00h
        mov     [hl+],a
        dbnz    c,$wr
        mov     a,KCNT                  ; the delay: k + 1 loops
        inc     a
        mov     c,a
dly:    dbnz    c,$dly
        mov     LEFT,#32                ; 2. 32 answers due
        mov     LASTN,#32
        ei                              ; the request the reports made under DI is taken now
tout0:  mov     b,#30h                  ; the time-out, restarted by every answer
tout:   mov     c,#04h
tin:    cmp     LEFT,#00h
        bz      done
        mov     a,LEFT
        cmp     a,LASTN
        bnz     moved
        dbnz    c,$tin
        dbnz    b,$tout
        di                              ; no interrupt came: hung; hold all 32
        movw    hl,#0e000h
        mov     c,#32
wr2:    mov     a,#00h
        mov     [hl+],a
        mov     [hl+],a
        dbnz    c,$wr2
        mov     a,KCNT
        mov     !0d000h,a
        mov     a,#02h
        mov     !0d001h,a
        br      next
moved:  mov     LASTN,a
        br      tout0
done:   di
        mov     a,KCNT
        mov     !0d000h,a
        mov     a,#01h
        mov     !0d001h,a
next:   inc     KCNT
        cmp     KCNT,#ROUNDS
        bz      fin
        br      !round
fin:
        mov     a,#0aah
        mov     !0d002h,a
halt1:  br      halt1

la_isr: bf      p2.1,$isr1              ; as L:0BAE: no request any more
        reti
isr1:   push    ax
        push    hl
        mov     a,!0e000h               ; the status byte: C0H + p for a file 0 arrival
        and     a,#1fh
        add     a,a
        mov     l,a                     ; HL = E000H + 2 p: the reporting ramp
        mov     a,#0e0h
        mov     h,a
        mov     a,#00h                  ; its hold word; the high byte clears the request
        mov     [hl+],a
        mov     [hl],a
        dec     LEFT
        pop     hl
        pop     ax
        reti
