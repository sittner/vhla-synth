; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; s5simboot: the boot ROM of the full design's firmware bench only (hdl/vhla_synth/tb/tb_s5fw.vhd; hdl/vhla_synth/README.md 7.2).
; SIMULATION ONLY, never in a bitstream: the bench's mask ROM and EPROM block RAMs hold their images from the start
; (MROM_INIT / EP_INIT, the core's simulation generics) and its HyperRAM model holds the tone RAM and the PCM ROMs, so the
; boot's copy (3.7 s with the PCM ROMs, hours of simulation) is left out. What it keeps of fw/boot/boot.asm: MM first,
; the wait for the HyperRAM's ready (FC08 bit 0), the settings FC09 and the card FC0A as the real boot writes them from
; the directory (here: 00H, no card), then done (FC07 = A5H): boot mode ends with the /RESET pulse of docs/system.md 7.1.
        cpu     78310
        page    0
        include "reg78310.inc"

LEDST   equ     0fc06h
DONE    equ     0fc07h
HRST    equ     0fc08h
SETS    equ     0fc09h
CARD    equ     0fc0ah

        org     0000h
        dw      start
        rept    31
        dw      start
        endm

        org     0040h
start:
        mov     mm,#07h
        mov     rfm,#00h
        mov     stbc,#00h
        di
hr1:    mov     a,!HRST                 ; the HyperRAM ready
        bf      a.0,hr1
        mov     a,#00h                  ; settings 00H: 48 kHz with the half-sample offset (docs/system.md 7.5)
        mov     !SETS,a
        mov     a,#00h                  ; no card
        mov     !CARD,a
        mov     a,#60h
        mov     !LEDST,a
        mov     a,#0a5h
        mov     !DONE,a
idle:   br      idle
