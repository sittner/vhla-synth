; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; The external program of the mask ROM port's bench (hdl/boot/tb/tb_mrom.vhd): /EA low, a loop, while the bench writes
; the internal ROM through the core's second port (its writes are committed at H: the core must run).
        cpu     78310
        page    0
        include "reg78310.inc"

        org     0000h
        dw      start
        org     0040h
start:  mov     mm,#07h
loop:   br      loop
        end
