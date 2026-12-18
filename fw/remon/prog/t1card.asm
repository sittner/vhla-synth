; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; Loaded through the monitor (fw/remon): card test T1, the empty card slot (docs/firmware.md, "The card on the bench";
; the bench round of probe set w17). The monitor refuses the window 8000-BFFF and always selects the EPROM bank
; (P0 = 28H); this routine selects the card's banks exactly as the firmware does and reads them into the work RAM.
;   bank = P0.5 * 4 + P0.7 * 2 + P0.6: 3 = the card's high half (C3), 2 = its low half (C2), 4 = the EPROM's 8000H
;   C3: `or P0,#0C0H ; clr1 P0.5`  = bank_card_high (L:38E1)   (bank 7 for one instruction: the EPROM's C000H, as there)
;   C2: `and P0,#1FH ; set1 P0.7`  = bank_card_low (L:38DB)    (bank 0 for one instruction: the tone RAM, not read)
;   back: `and P0,#1FH ; or P0,#20H` = the firmware's stubs for bank 4 (chorus_init_call L:27E6, reverb_init_call L:27F3, effects_update_call L:2800): P0 = 28H again
; P0's other bits (P0.3 high: the reverb chip's INCK; the lamp bits) are written as they stand (read-modify-write, as
; the firmware does). No other SFR is written; interrupts are off (PSW saved, DI, PSW restored).
; write C000, call C000, read DE00 46:
;   DE00 P0 at entry | DE01 P0 with C3 selected | DE02-DE0B C3:BFFF ten times | DE0C-DE1B C3:B100-B10F
;   DE1C P0 with C2 selected | DE1D-DE2C C2:8000-800F | DE2D P0 at the end
        cpu     78310
        page    0
        include "reg78310.inc"

        org     0c000h
        push    psw
        di
        movw    de,#0de00h
        mov     a,P0                    ; P0 as found (the bench: 38H, P0.4 an input high)
        mov     [de+],a
; the card's high half (bank 3)
        or      P0,#0c0h                ; bank_card_high
        clr1    P0.5
        mov     a,P0
        mov     [de+],a
        mov     c,#10
st:     mov     a,!0bfffh               ; the status byte (card_status), ten times
        mov     [de+],a
        dbnz    c,$st
        movw    hl,#0b100h              ; C3:B100-B10F: the card's reverb types 17-32 (what reverb_type_load reads)
        mov     c,#16
hi:     mov     a,[hl+]
        mov     [de+],a
        dbnz    c,$hi
; the card's low half (bank 2)
        and     P0,#1fh                 ; bank_card_low
        set1    P0.7
        mov     a,P0
        mov     [de+],a
        movw    hl,#08000h              ; C2:8000-800F: the card's header (card_header_test compares twelve bytes)
        mov     c,#16
lo:     mov     a,[hl+]
        mov     [de+],a
        dbnz    c,$lo
; back to the EPROM bank (bank 4, P0 = 28H)
        and     P0,#1fh
        or      P0,#20h
        mov     a,P0
        mov     [de+],a
        pop     psw
        ret
