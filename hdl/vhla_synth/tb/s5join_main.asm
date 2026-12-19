; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; s5join_main: the main CPU's program for the joined bench's second run (hdl/vhla_synth/tb/tb_s5join.vhd, run "j2";
; hdl/vhla_synth/README.md 7.6). SIMULATION ONLY: the test flash CPU program (tb/s5join_fc.c) writes these bytes
; into the mask ROM's block RAM through the core's second port while the boot ROM runs; behind done the CPU starts
; here (/EA high: the mask ROM). It sets P0.2 (the MIDI LED's port bit) as the one output, high, and then reads the tone
; RAM window (bank 0: HyperRAM 100000H on, docs/system.md 6.2) without end: every read is a HyperRAM read with its
; wait states, beside the flash CPU's load.
        cpu     78310
        page    0
        include "reg78310.inc"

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
        mov     a,#04h                  ; P0.2 high
        mov     P0,a
        mov     a,#0fbh                 ; P0.2 alone an output (P0.4 stays an input: /EA high, the mask ROM;
        mov     PM0,a                   ; PM0 = FFH from reset; P0.6 / P0.7 the bank bits stay inputs: bank 0)
rd1:    mov     a,!8000h                ; HyperRAM reads at three addresses (two in one row, one apart)
        mov     a,!8123h
        mov     a,!9abch
        br      rd1
