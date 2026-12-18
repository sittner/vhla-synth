; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; ldhello: a made-up mask ROM program for the loader's tests (hdl/boot/tools/ldtest.py; no Roland byte): it starts
; from the reset vector after "done" and sends F0 7D 48 nn F7 on MIDI OUT once (nn = the mark byte at 0100H, which
; the test sets per image so that the old and the new image can be told apart), then waits.
        cpu     78310
        page    0
        include "reg78310.inc"
        org     0000h
        dw      start
        org     0040h
start:  mov     mm,#07h
        mov     stbc,#00h
        di
        mov     scm,#49h
        mov     scc,#00h
        mov     brg,#30h
        mov     stic,#40h
        mov     pm2,#0cfh
        mov     pmc2,#0ffh
        set1    scm.7
        mov     a,#0f0h
        call    !tx
        mov     a,#7dh
        call    !tx
        mov     a,#48h
        call    !tx
        mov     a,!mark
        call    !tx
        mov     a,#0f7h
        call    !tx
halt1:  br      halt1
tx:     mov     txb,a                   ; TxB, then wait until it moved on (STF)
tx1:    bf      stic.7,tx1
        clr1    stic.7
        ret
        org     0100h
mark:   db      00h
        end
