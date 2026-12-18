; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; The mask ROM port's bench program (hdl/boot/tb/tb_mrom.vhd; hdl/boot/README.md 6): written into the internal ROM
; through the core's second port (with the rest of the 8 KiB), run from the internal ROM's reset vector (/EA high):
; it reads every byte 0000-1FFF of the internal ROM (data reads through the RA port: both bytes of every word) and
; writes it to the external memory at 8000-9FFF, which the bench compares with what it wrote.
        cpu     78310
        page    0
        include "reg78310.inc"

        org     0000h
        dw      start
        org     0040h
start:  mov     mm,#07h
        mov     rfm,#00h
        mov     stbc,#00h
        movw    hl,#0000h
        movw    de,#8000h
cp:     mov     a,[hl+]
        mov     [de+],a
        movw    ax,hl
        cmpw    ax,#2000h
        bnz     cp
        mov     a,#5ah
        mov     !0c000h,a               ; the end mark
fin:    br      fin
        end
