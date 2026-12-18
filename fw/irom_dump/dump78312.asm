; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; uPD78312 internal ROM dumper for Roland D-550 / D-50 (ASL, cpu 78310)
;   make build/irom_dump/dump78312.bin   (assembles, then cross-checks against MAME's disassembler)
;   needs ASL with the code78k3.c BR fix (asm/asl-current); aslcheck.py fails on an unpatched ASL
;
; Sends CPU address space 0x0000-0x7FFF via MIDI OUT as SysEx, forever:
;   F0 7D 55 01 a2 a1 a0 <128 nibbles = 64 bytes, high nibble first> sum F7
;   address = a2<<14 | a1<<7 | a0, sum = (sum of the 64 raw bytes) & 7F
; 0x0000-0x1FFF is the internal mask ROM; 0x2000-0x7FFF must equal this EPROM image (transfer check).
;
; Registers (RSS=0): X=R0 A=R1 C=R2 B=R3, R4-R7 scratch, E=R12 D=R13 L=R14 H=R15 (HL=RP7).
; Scratch saddr: 0FE80H, 0FE81H.  Every unused EPROM byte is 00 (NOP) -> slides into a catch-all.

        cpu     78310
        page    0
        include "reg78310.inc"

        org     7e00h
start:
        di
        movw    sp,#0dfffh
        mov     mm,#07h                 ; the board's memory map (fixed by its wiring)
        mov     rfm,#00h                ; no refresh
        mov     stbc,#20h               ; ASL emits the protected 4-byte form (09 44 DF 20)
        mov     scm,#49h                ; serial = MIDI (asynchronous, 8 bits, no parity, one stop bit, reception on)
        mov     scc,#00h
        mov     brg,#0ch
        mov     seic,#00h
        mov     sric,#00h
        mov     stic,#00h
        mov     intm,#00h               ; ports (fixed by the board's wiring)
        mov     p0,#00h
        mov     pm0,#10h
        mov     pm1,#60h
        mov     p0,#08h
        mov     pm2,#0cfh
        mov     pmc2,#0ffh
        mov     pmc3,#0fh
        mov     pm3,#40h
        set1    scm.7                   ; transmitter on

main:
        movw    hl,#0000h
blk:
        mov     a,#0f0h
        call    !tx
        mov     a,#7dh                  ; non-commercial manufacturer ID
        call    !tx
        mov     a,#55h                  ; 'U' = uPD78312 dump
        call    !tx
        mov     a,#01h                  ; format version
        call    !tx
        movw    ax,hl                   ; A = H, X = L
        shr     a,6                     ; a2 = H >> 6
        call    !tx
        movw    ax,hl
        shlw    ax,1                    ; a1 = (HL >> 7) & 7F = high byte of HL<<1
        and     a,#7fh
        call    !tx
        movw    ax,hl
        mov     a,x                     ; a0 = L & 7F
        and     a,#7fh
        call    !tx
        mov     r5,#00h                 ; R5 = checksum
        mov     c,#40h                  ; 64 bytes per block
byte:
        mov     a,[hl+]
        add     r5,a
        mov     x,a
        shr     a,4
        call    !tx
        mov     a,x
        and     a,#0fh
        call    !tx
        dbnz    c,byte
        mov     a,r5
        and     a,#7fh
        call    !tx
        mov     a,#0f7h
        call    !tx
        call    !delay                  ; gap between messages
        movw    ax,hl
        cmp     a,#80h                  ; H = 80h -> 0x8000 reached
        bz      done
        br      !blk
done:
        mov     c,#64h                  ; ~1 s pause, then send everything again
pause:
        call    !delay
        dbnz    c,pause
        br      !main

; send A; waits for the transmit-request flag (STIC.7) or a timeout of >~1 ms,
; so it also works if the flag behaves differently than assumed. Clobbers B, 0FE80H.
tx:
        mov     0fe80h,#04h
txw:
        mov     b,#00h
txw2:
        bt      stic.7,txgo
        dbnz    b,txw2
        dbnz    0fe80h,txw
txgo:
        clr1    stic.7
        clr1    scm.7                   ; TXRDY cleared, the byte in, TXRDY set (SCM.7)
        mov     txb,a
        set1    scm.7
        ret

; ~10 ms delay. Clobbers B, 0FE81H.
delay:
        mov     0fe81h,#20h
dly1:
        mov     b,#00h
dly2:
        dbnz    b,dly2
        dbnz    0fe81h,dly1
        ret

; catch-alls at the end of the fixed area and of both bank windows
        org     7ffdh
        br      !start
        org     0bffdh                  ; EPROM 0x8000-0xBFFF window
        br      !start
        org     0fffdh                  ; EPROM 0xC000-0xFFFF window
        br      !start
