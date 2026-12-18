; Copyright (C) 2026 Sascha Ittner
; SPDX-License-Identifier: GPL-3.0-or-later
; The boot ROM of the D-550 clone (docs/system.md 7.4, 7.4.2 "The boot"; hdl/boot/README.md 4, 5): our own 78K/3
; program, the only code in the bitstream. The CPU starts here in boot mode (/EA forced low, this ROM at 0000-1FFF, the
; boot devices at FC00-FC0F; hdl/boot/rtl/boot.vhd has the registers). Every flash access is the flash CPU's
; (7.4.2): it loads the images and the slot store while this program shows its progress on the LCD, polling the
; command channel (FC10-FC1F; no interrupt). When the flash CPU reports "loaded" this program reads the keys and
; decides: CARD + COPY held, RESULT 3 - 7 (no directory, its CRC, a bad entry, an image missing, an image's CRC: dc1)
; or "loader requested" -> the MIDI loader (in this file, `loader`); else RESULT 0 -> "done" (the board's /RESET; the
; CPU then starts the mask ROM's reset vector), any other RESULT -> a failure (dc3, `fail`).
;   make build/boot/boot.bin       (ASL, then model/tools/aslcheck.py; the VHDL package: hdl/boot/tools/gen_bootrom.py)
; A failure never leaves boot mode and never jumps out of this ROM: it shows its state on FC06 (bits 7-4), the LCD
; (through the gate array, not held in reset in boot mode: hdl/boot/README.md 1) and the LED D14 (blinks n times, then a
; pause; C14 off):
;   n  FC06  meaning                                     n  FC06  meaning
;   (and on MIDI OUT, once per blink cycle: F0 7D 42 0n F7)
;   1  8xH   an interrupt or BRK (none is enabled)       5  CxH   a directory entry out of range
;   2  9xH   the HyperRAM controller never ready         6  DxH   an image missing (any of the four)
;   3  AxH   no directory                                7  ExH   CRC32 of the flash stream wrong (a read error)
;   4  BxH   the directory's CRC32 wrong                 8  FxH   CRC32 of the RAM read back wrong (a write error)
; Codes 3-8 are the flash CPU's RESULT behind "loaded" (7.4's list); 1 and 2 this program's own. RESULT 3 - 7 enter
; the loader (FC06 7xH, the reason on line 2, the code once on MIDI OUT; dc1) instead of a failure state: only 1, 2
; and 8 end there, with the FC06 value of the table.
; Running states (FC06 bits 7-4): 1 waiting for the HyperRAM, 2 the flash CPU loading, 3 the keys, 6 done, 7 the
; loader waits. Interrupts stay off; everything is polled. CPU at 6 MHz (STBC = 00H).
; Registers: X=R0 A=R1 C=R2 B=R3, E=R12 D=R13 L=R14 H=R15; variables in the internal RAM (FE40-FE5F); the stack in the
; work RAM.

        cpu     78310
        page    0
        include "reg78310.inc"
        ifndef  BOOTFAULT
BOOTFAULT equ   0
        endif

LEDST   equ     0fc06h                  ; bits 1-0 D14, C14; bits 7-4 state
DONE    equ     0fc07h                  ; A5H: done
HRST    equ     0fc08h                  ; bit 0 HyperRAM ready
CMD     equ     0fc10h                  ; the command channel (docs/system.md 7.4.2): a command code
STATUS  equ     0fc11h                  ; bit 7 busy, 6 error, 5 overrun, 4 failure state, 3 power-fail seen,
                                        ; 1 loader requested (cleared by its first read), 0 loaded
RESULT  equ     0fc12h                  ; the last command's result; behind "loaded": the boot's (0, 3 ... 8)
PROGR   equ     0fc1ah                  ; the running job's progress (hdl/boot/README.md 5)

LCDB    equ     0f840h                  ; the gate array's LCD buffer (F840 instruction, F841... data), F87F send
REPORT  equ     0f9bfh                  ; one pending report per read: 04H = an LCD send ended
KEYS    equ     0f93fh                  ; write: the scan lines (a 0 selects); read: the return lines (0 = pressed)

CODE    equ     0fe4ah                  ; the failure code (1 ... 8)
LDRQ    equ     0fe4bh                  ; STATUS bit 1 ("loader requested") as seen by any read
T1      equ     0fe4ch                  ; delay counters
T2      equ     0fe4dh
LASTP   equ     0fe4eh                  ; the progress byte shown
STS     equ     0fe4fh                  ; STATUS as last read
WHY     equ     0fe50h                  ; the loader's reason (word: its text)
NUM     equ     0fe52h                  ; two decimal digits (the LCD text's number)
T3      equ     0fe54h                  ; wait200's counter
PREVK   equ     0fe55h                  ; the numbered template on line 2: 0 none, 1 loading the records, 2 writing
;                                         a record, 3 the slots to prepare
; the loader (hdl/boot/README.md 4.1: the message format)
RXLEN   equ     0fe56h                  ; (word) the bytes received between F0 and F7
CNTW    equ     0fe58h                  ; (word) a count
GNW     equ     0fe5ah                  ; (word) a group's byte count (high byte 0)
PW      equ     0fe5ch                  ; (word) dec5's power of ten
NUMW    equ     0fe5eh                  ; (word) dec5's number
S1      equ     0fe60h                  ; the check's two sums
S2      equ     0fe61h
NB      equ     0fe62h                  ; the request's nbuf (buffer bytes / 8)
WANT    equ     0fe63h                  ; the request's want (buffer bytes / 8 wanted back)
CMDC    equ     0fe64h                  ; the request's cmd
SEQ     equ     0fe65h                  ; the request's seq
RES     equ     0fe66h                  ; the answer's res
NOUT    equ     0fe67h                  ; the answer's nbuf
RERR    equ     0fe68h                  ; 1: the message had a receive error (SEF, a status byte, too long)
WHYN    equ     0fe69h                  ; the loader's reason: 1 the keys, 2 the boot's RESULT 3 - 7, 3 requested
CMDX    equ     0fe6ah                  ; the command in chan
LVOK    equ     0fe6bh                  ; 1: LEAVE's RELOAD returned 0: done behind the answer
ACT     equ     0fe6ch                  ; D14: toggled per message
L1SET   equ     0fe6dh                  ; line 1 changed to the loader's
DIG     equ     0fe70h                  ; dec5's five digits
RXBUF   equ     0d000h                  ; the message received (behind F0, without F7), 512 bytes at most
RAW     equ     0d200h                  ; its packed part unpacked: ARG0-ARG4 and the buffer bytes
TXRAW   equ     0d400h                  ; the answer's buffer bytes before packing
ARG0    equ     0fc13h
BUFPTR  equ     0fc18h
BUFDATA equ     0fc19h
LDVER   equ     01h                     ; the loader's version (HELLO)

        org     0000h
        dw      start                   ; the reset vector (/EA low: this ROM)
        rept    31
        dw      trap                    ; every other vector (none is enabled)
        endm

        org     0040h
start:
        mov     mm,#07h                 ; no wait states (docs/system.md 7.6: the first instruction, as the firmware)
        mov     rfm,#00h                ; no refresh cycles
        mov     stbc,#00h               ; fCLK = 6 MHz
        di
        movw    sp,#0dfffh
        mov     LDRQ,#00h
        mov     LASTP,#00h
        mov     PREVK,#00h
        mov     a,#10h                  ; state 1, LEDs off
        mov     !LEDST,a
        mov     c,#00h                  ; the HyperRAM: about 3 x 65 536 polls (> 0.5 s) at most
        mov     b,#00h
        mov     T1,#03h
hr1:    mov     a,!HRST
        bt      a.0,hr2
        dbnz    c,hr1
        dbnz    b,hr1
        dbnz    T1,hr1
        mov     a,#2                    ; the HyperRAM never ready
        br      !fail
hr2:    call    !lcdinit                ; the LCD: init and "loading"
        movw    hl,#t_load
        call    !lcdl1

; ---- the flash CPU loads: its progress on line 2 until "loaded" ------------------------------------------------------
        mov     a,#21h                  ; state 2, C14 on
        mov     !LEDST,a
wl1:    call    !rdst
        bt      a.0,wl3                 ; loaded
        mov     a,!PROGR
        cmp     a,LASTP
        bz      wl1
        mov     LASTP,a
        call    !showp                  ; line 2: what the flash CPU does
        br      wl1
wl3:    mov     a,!RESULT
        if      BOOTFAULT == 1
        mov     a,#0                    ; the planted fault 11 (hdl/boot/README.md 7): RESULT ignored
        endif
        mov     CODE,a

; ---- the keys and the decision (7.4.2 "The boot" step 4) ------------------------------------------------------------
        mov     a,#31h                  ; state 3
        mov     !LEDST,a
        call    !cardcopy               ; Z: CARD + COPY and no other key
        bnz     dc1
        mov     WHYN,#1
        movw    ax,#w_keys
        br      loader
dc1:    mov     a,CODE                  ; RESULT 3 - 7 (no directory, its CRC, a bad entry, an image missing, an
        cmp     a,#3                    ; image's CRC): the loader by itself (a new unit, a store broken off; 7.4.1;
        bc      dc2                     ; decided for the clone)
        cmp     a,#8
        bnc     dc2
        mov     WHYN,#2
        cmp     a,#3
        bnz     dc8
        movw    ax,#w_nodir
        br      loader
dc8:    add     a,a                     ; 4 - 7: line 2 "boot error n: <reason>" (errtab)
        mov     c,a
        mov     b,#0
        movw    hl,#errtab-2
        addw    hl,bc
        mov     a,[hl+0]
        mov     x,a
        mov     a,[hl+1]
        br      loader
dc2:    cmp     LDRQ,#00h               ; "loader requested" (the command LOADER of a patched firmware)
        bz      dc3
        mov     WHYN,#3
        movw    ax,#w_req
        br      loader
dc3:    mov     a,CODE
        cmp     a,#0
        bz      dc4
        cmp     a,#9
        bc      dc5
        mov     a,#1                    ; (a RESULT outside 3 ... 8: counted as 1, never "done")
dc5:    br      !fail
dc4:    mov     a,STS                   ; the flash CPU's failure state (7.4.2 "Tries"): shown 2 s, then done
        bf      a.4,dn1
        movw    hl,#t_ffail
        call    !lcdl2
        mov     T2,#10
dc6:    call    !wait200
        dbnz    T2,dc6

; ---- done ------------------------------------------------------------------------------------------------------------
dn1:    mov     a,#60h                  ; state 6, LEDs off
        mov     !LEDST,a
        mov     a,#0a5h
        mov     !DONE,a                 ; boot mode ends: the /RESET pulse follows
bdone:  br      bdone

; ---- the loader over MIDI (docs/system.md 7.4.1 "The loader over MIDI"; hdl/boot/README.md 4.1 the format) --------
; AX = the reason's text (40 bytes). The LCD says that the loader waits and why; C14 on. Then one request, one answer,
; for ever: the request is received whole (polled, RxB at every SRF: the host sends the next request only behind the
; answer, so no byte arrives while a command runs, and the loop takes a byte in well under its 320 us), its length,
; check and receive error judged before anything is written; then the command (the flash CPU's channel, or HELLO /
; LEAVE), line 2, the answer.
loader: movw    WHY,ax
        mov     a,#72h                  ; state 7, C14 on
        mov     !LEDST,a
        movw    hl,#t_loader
        call    !lcdl1
        movw    ax,WHY
        movw    hl,ax
        call    !lcdl2
        mov     ACT,#00h
        mov     L1SET,#00h
        mov     scm,#49h                ; asynchronous, 8 bits, no parity, 1 stop bit, RXE on (the manual 4.4.2, PDF
        mov     scc,#00h                ; p. 148: SCM bits 7-0 TXRDY RXE PEN EP CL SL 0 1); 31 250 baud at 6 MHz
        mov     brg,#30h
        mov     stic,#40h               ; the flags cleared, the interrupts masked (interrupts stay off: DI)
        mov     sric,#40h
        mov     seic,#40h
        mov     pm2,#0cfh
        mov     pmc2,#0ffh
        set1    scm.7
        cmp     WHYN,#2                 ; entered for the boot's RESULT n (3 - 7): F0 7D 42 0n F7 once on MIDI OUT,
        bnz     ld1                     ; the code a failure state sends (a MIDI monitor sees why the boot
        mov     a,#0f0h                 ; entered the loader); HELLO carries it too
        call    !mtx
        mov     a,#7dh
        call    !mtx
        mov     a,#42h
        call    !mtx
        mov     a,CODE
        call    !mtx
        mov     a,#0f7h
        call    !mtx
ld1:    call    !rxmsg
        call    !doreq
        br      ld1

; getrx: A = the next received byte (waits for SRF)
getrx:  bf      sric.7,getrx
        clr1    sric.7
        mov     a,rxb
        ret

; rxmsg: wait for F0, then the bytes up to F7 into RXBUF (RXLEN of them); real-time bytes F8-FF are passed over; a new
; F0 starts again; RERR = 1 for another status byte, more than 511 bytes, or SEF (an overrun or a framing error)
rxmsg:
rm0:    call    !getrx
rm1:    cmp     a,#0f0h
        bnz     rm0
        clr1    seic.7                  ; an error before this message does not count
        mov     RERR,#00h
        movw    RXLEN,#0000h
        movw    hl,#RXBUF
rm2:    call    !getrx
        mov     x,a
        cmp     a,#0f8h
        bnc     rm2                     ; real-time
        cmp     a,#0f7h
        bz      rm9
        cmp     a,#0f0h
        bz      rm1                     ; a new message
        bf      a.7,rm3
        mov     RERR,#01h               ; another status byte inside the message
rm3:    mov     a,RXLEN+1
        cmp     a,#02h
        bnc     rm4
        mov     a,x
        mov     [hl+],a
        incw    RXLEN
        br      rm2
rm4:    mov     RERR,#01h               ; too long
        br      rm2
rm9:    bf      seic.7,rm10
        mov     RERR,#01h               ; SEF: a byte lost (overrun) or a low stop bit
rm10:   ret

; doreq: a received message: ours (7D 4C) or ignored; the answer 42 / 40 / 41 without any write when it is broken
doreq:  cmpw    RXLEN,#0004h
        bc      dq9                     ; too short to name seq and cmd: no answer
        mov     a,!RXBUF
        cmp     a,#7dh
        bnz     dq9
        mov     a,!RXBUF+1
        cmp     a,#4ch
        bnz     dq9                     ; not ours: another device's exclusive message
        mov     a,!RXBUF+2
        and     a,#7fh
        mov     SEQ,a
        mov     a,!RXBUF+3
        and     a,#7fh
        mov     CMDC,a
        mov     NOUT,#00h
        mov     LVOK,#00h
        call    !rdst
        mov     a,#42h
        cmp     RERR,#00h
        bnz     dq5
        call    !chk
        mov     a,#40h
        bnz     dq5
        call    !unpk
        mov     a,#41h
        bnz     dq5
        call    !exec                   ; A = res
dq5:    mov     RES,a
        xor     ACT,#01h                ; D14 toggles per message
        mov     a,ACT
        or      a,#72h
        mov     !LEDST,a
        call    !show
        call    !answer
        cmp     LVOK,#00h
        bz      dq9
        movw    hl,#t_leave             ; LEAVE: the answer out (its last byte leaves the shift register), then done
        call    !lcdl2
        call    !wait200
        br      !dn1
dq9:    ret

; chk: Z when the check bytes are the sums over RXBUF+2 ... RXBUF+RXLEN-3 (seq to the last packed byte)
chk:    movw    ax,RXLEN
        subw    ax,#0004h
        movw    CNTW,ax
        movw    hl,#RXBUF+2
        mov     S1,#00h
        mov     S2,#00h
ck1:    cmpw    CNTW,#0000h
        bz      ck2
        mov     a,[hl+]
        add     a,S1
        and     a,#7fh
        mov     S1,a
        add     a,S2
        and     a,#7fh
        mov     S2,a
        decw    CNTW
        br      ck1
ck2:    if      BOOTFAULT == 3
        cmp     a,a                     ; the planted fault 3: the check not compared
        ret
        endif
        mov     a,[hl+]
        cmp     a,S1
        bnz     ck3
        mov     a,[hl]
        cmp     a,S2
ck3:    ret

; unpk: nbuf, want (32 at most) and the packed part (RXBUF+6 to the check bytes) into RAW, 7 bytes from 8: the first
; byte of a group holds the MSBs (bit k: byte k); Z when the bytes unpacked are 5 + 8 x nbuf
unpk:   mov     a,!RXBUF+4
        cmp     a,#33
        bnc     up8
        mov     NB,a
        mov     a,!RXBUF+5
        cmp     a,#33
        bnc     up8
        mov     WANT,a
        movw    ax,RXLEN
        subw    ax,#0008h
        bc      up8
        movw    CNTW,ax
        movw    de,#RXBUF+6
        movw    hl,#RAW
up0:    cmpw    CNTW,#0000h
        bz      up9
        mov     a,[de+]
        mov     x,a                     ; the group's MSBs
        decw    CNTW
        mov     T1,#07h
up1:    cmpw    CNTW,#0000h
        bz      up9
        mov     a,[de+]
        decw    CNTW
        ror     x,1                     ; CY = this byte's MSB
        if      BOOTFAULT == 2
        mov1    a.6,cy                  ; the planted fault 2: the MSB one bit off
        elseif
        mov1    a.7,cy
        endif
        mov     [hl+],a
        dbnz    T1,up1
        br      up0
up9:    movw    ax,hl
        subw    ax,#RAW
        movw    CNTW,ax                 ; the bytes unpacked
        mov     a,NB
        mov     x,#08h
        mulu    x
        addw    ax,#0005h
        cmpw    ax,CNTW
        ret
up8:    mov     a,#01h                  ; NZ
        cmp     a,#00h
        ret

; exec: the request's command; A = res. HELLO and LEAVE are the loader's own; every other code goes to the channel
exec:   mov     a,CMDC
        cmp     a,#7eh
        bz      ex1
        cmp     a,#7fh
        bz      ex2
        cmp     a,#03h                  ; a command that may run long: line 2 says so first
        bc      ex0
        mov     RES,#0ffh
        call    !show
ex0:    mov     a,CMDC
        br      !chan
ex1:    movw    hl,#TXRAW               ; HELLO: version, reason, the boot's RESULT, FC09, FC0A, 0, 0, 0
        mov     a,#LDVER
        mov     [hl+],a
        mov     a,WHYN
        mov     [hl+],a
        mov     a,CODE
        mov     [hl+],a
        mov     a,!0fc09h
        mov     [hl+],a
        mov     a,!0fc0ah
        mov     [hl+],a
        mov     a,#00h
        mov     [hl+],a
        mov     [hl+],a
        mov     [hl+],a
        mov     NOUT,#01h
        ret                             ; A = 0
ex2:    mov     RES,#0ffh               ; LEAVE: RELOAD, done only behind a RELOAD that returned 0
        call    !show
        mov     NB,#00h
        mov     WANT,#00h
        mov     a,#08h
        call    !chan
        if      BOOTFAULT == 4
        mov     a,#00h                  ; the planted fault 4: RELOAD's result ignored
        endif
        cmp     a,#00h
        bnz     ex3
        mov     LVOK,#01h
ex3:    ret

; chan: the channel's command A (docs/system.md 7.4.2: BUSY 0, the arguments and the buffer, CMD, BUSY 0 again,
; RESULT); ARG0-ARG4 = RAW+0 ... +4, the buffer from 0 = the 8 x NB bytes behind them; then 8 x WANT bytes of the
; buffer from 0 into TXRAW (NOUT = WANT). A = RESULT, STS = STATUS
chan:   mov     CMDX,a
ch0:    call    !rdst
        bt      a.7,ch0
        movw    hl,#RAW
        movw    de,#ARG0
        mov     T1,#05h
ch1:    mov     a,[hl+]
        mov     [de+],a
        dbnz    T1,ch1
        cmp     NB,#00h
        bz      ch3
        mov     a,#00h
        mov     !BUFPTR,a
        mov     a,NB
        shl     a,3                     ; 8 x NB (256: 0, dbnz's 256)
        mov     T1,a
ch2:    mov     a,[hl+]
        mov     !BUFDATA,a
        dbnz    T1,ch2
ch3:    mov     a,CMDX
        mov     !CMD,a
ch4:    call    !rdst
        bt      a.7,ch4
        mov     a,WANT
        mov     NOUT,a
        cmp     a,#00h
        bz      ch6
        mov     a,#00h
        mov     !BUFPTR,a
        mov     a,WANT
        shl     a,3
        mov     T1,a
        movw    hl,#TXRAW
ch5:    mov     a,!BUFDATA
        mov     [hl+],a
        dbnz    T1,ch5
ch6:    mov     a,!RESULT
        ret

; answer: F0 7D 6C seq cmd res st nbuf <8 x NOUT bytes of TXRAW packed> s1 s2 F7
answer: mov     S1,#00h
        mov     S2,#00h
        mov     a,#0f0h
        call    !mtx
        mov     a,#7dh
        call    !mtx
        mov     a,#6ch
        call    !mtx
        mov     a,SEQ
        call    !txc
        mov     a,CMDC
        call    !txc
        mov     a,RES
        call    !txc
        mov     a,STS
        and     a,#7fh
        call    !txc
        mov     a,NOUT
        call    !txc
        mov     a,NOUT
        mov     x,#08h
        mulu    x
        movw    CNTW,ax
        movw    hl,#TXRAW
an1:    cmpw    CNTW,#0000h
        bz      an9
        movw    GNW,#0007h              ; the group: 7 bytes, or what is left
        cmpw    CNTW,#0007h
        bnc     an2
        movw    ax,CNTW
        movw    GNW,ax
an2:    movw    de,hl
        mov     x,#00h
        mov     T1,GNW
an3:    mov     a,[hl+]
        rolc    a,1                     ; CY = its MSB
        rorc    x,1
        dbnz    T1,an3
        mov     a,#08h
        sub     a,GNW
        mov     T1,a
an4:    shr     x,1                     ; byte k's MSB to bit k
        dbnz    T1,an4
        mov     a,x
        call    !txc
        mov     T1,GNW
an5:    mov     a,[de+]
        and     a,#7fh
        call    !txc
        dbnz    T1,an5
        movw    ax,CNTW
        subw    ax,GNW
        movw    CNTW,ax
        br      an1
an9:    mov     a,S1
        call    !mtx
        mov     a,S2
        call    !mtx
        mov     a,#0f7h
        br      !mtx
; txc: A summed into the check, then sent
txc:    mov     T2,a
        add     a,S1
        and     a,#7fh
        mov     S1,a
        add     a,S2
        and     a,#7fh
        mov     S2,a
        mov     a,T2
        br      !mtx

; show: LCD line 2 = the command's name (16), its number (6), a space, the result (17); RES FFH "working ...". A
; LEAVE refused shows the boot's failure text. Line 1 becomes "D-550 loader over MIDI" at the first message.
show:   cmp     L1SET,#00h
        bnz     sh0
        mov     L1SET,#01h
        movw    hl,#t_ldmidi
        call    !lcdl1
sh0:    cmp     CMDC,#7fh
        bnz     sh1
        mov     a,RES
        cmp     a,#03h
        bc      sh1
        cmp     a,#09h
        bnc     sh1
        add     a,a                     ; LEAVE refused: "boot error n: ..."
        mov     c,a
        mov     b,#0
        movw    hl,#errtab-2
        addw    hl,bc
        mov     a,[hl+0]
        mov     x,a
        mov     a,[hl+1]
        movw    hl,ax
        br      !lcdl2
sh1:    mov     a,#0c0h
        mov     !LCDB,a
        mov     a,CMDC                  ; the name's index: 01-08 itself, 10-15 9-14, 7E 15, 7F 16, else 0
        mov     x,#00h
        cmp     a,#09h
        bnc     sh2
        cmp     a,#01h
        bc      sh4
        mov     x,a
        br      sh4
sh2:    cmp     a,#10h
        bc      sh4
        cmp     a,#16h
        bnc     sh3
        sub     a,#07h
        mov     x,a
        br      sh4
sh3:    cmp     a,#7eh
        bc      sh4
        sub     a,#6fh
        mov     x,a
sh4:    mov     a,x
        mov     x,#10h
        mulu    x
        addw    ax,#names
        movw    hl,ax
        movw    de,#LCDB+1
        mov     T1,#10h
sh5:    mov     a,[hl+]
        mov     [de+],a
        dbnz    T1,sh5
        mov     a,CMDC                  ; the number: none for HELLO, LEAVE and a message not taken (40-42)
        cmp     a,#7eh
        bnc     sh15
        mov     a,RES
        cmp     a,#40h
        bc      sh6
        cmp     a,#0ffh
        bz      sh6
sh15:   mov     a,#' '
        mov     T1,#07h
sh7:    mov     [de+],a
        dbnz    T1,sh7
        br      sh9
sh6:    mov     a,!RAW                  ; ARG0-1 for 01, 02, 05, 06 (a page, an id); else ARG0
        mov     x,a
        mov     a,CMDC
        cmp     a,#01h
        bz      sh8
        cmp     a,#02h
        bz      sh8
        cmp     a,#05h
        bz      sh8
        cmp     a,#06h
        bz      sh8
        mov     a,#00h
        br      sh10
sh8:    mov     a,!RAW+1
sh10:   call    !dec5
        mov     a,#' '
        mov     [de+],a
        movw    hl,#DIG
        mov     T1,#05h
sh11:   mov     a,[hl+]
        mov     [de+],a
        dbnz    T1,sh11
        mov     a,#' '
        mov     [de+],a
sh9:    mov     a,RES                   ; the result's index: 00-06 itself, 40-42 7-9, FF 10, else 11
        mov     x,a
        cmp     a,#07h
        bc      sh13
        mov     x,#0bh
        cmp     a,#0ffh
        bnz     sh12
        mov     x,#0ah
        br      sh13
sh12:   cmp     a,#40h
        bc      sh13
        cmp     a,#43h
        bnc     sh13
        sub     a,#39h
        mov     x,a
sh13:   mov     a,x
        mov     x,#11h
        mulu    x
        addw    ax,#rtexts
        movw    hl,ax
        mov     T1,#11h
sh14:   mov     a,[hl+]
        mov     [de+],a
        dbnz    T1,sh14
        br      !lcdsend

; dec5: AX (0 ... 65535) as five ASCII digits into DIG; keeps DE
dec5:   push    de
        movw    NUMW,ax
        movw    hl,#p10
        movw    de,#DIG
        mov     T2,#05h
d51:    mov     a,[hl+]
        mov     PW,a
        mov     a,[hl+]
        mov     PW+1,a
        mov     T1,#'0'
d52:    movw    ax,NUMW
        subw    ax,PW
        bc      d53
        movw    NUMW,ax
        inc     T1
        br      d52
d53:    mov     a,T1
        mov     [de+],a
        dbnz    T2,d51
        pop     de
        ret
p10:    dw      10000, 1000, 100, 10, 1
names:
        db      "command         "
        db      "write block     "
        db      "read block      "
        db      "store image     "
        db      "settings        "
        db      "store record    "
        db      "read record     "
        db      "list            "
        db      "reload images   "
        db      "select card     "
        db      "card label      "
        db      "card flags      "
        db      "reset card      "
        db      "card info       "
        db      "flush           "
        db      "hello           "
        db      "leave           "
rtexts:
        db      "ok               "
        db      "refused          "
        db      "bad argument     "
        db      "flash failure    "
        db      "CRC wrong        "
        db      "unknown command  "
        db      "failure state    "
        db      "check wrong      "
        db      "length wrong     "
        db      "receive error    "
        db      "working ...      "
        db      "?                "

; ---- STATUS: A = the byte; "loader requested" kept in LDRQ (the bit is cleared by its first read) --------------------
rdst:   mov     a,!STATUS
        mov     STS,a
        bf      a.1,rs1
        mov     LDRQ,#01h
rs1:    ret

; ---- the keys: Z = exactly CARD (S2 / R1, key code 11H) and COPY (S3 / R3, 1BH) down (docs/firmware.md "The key
; matrix"; 7.4.1: two keys on two scan lines, no ghost key); a read 5.1 us behind its write at the earliest
; (hdl/d550/README.md 1.4): about 20 us here
cardcopy:
        movw    hl,#keyexp
        mov     b,#0feh                 ; S0 first
cc1:    mov     a,b
        mov     !KEYS,a
        mov     c,#20h
cc2:    dbnz    c,cc2
        mov     a,!KEYS
        cmp     a,[hl+0]
        bnz     cc3
        incw    hl
        mov     a,b                     ; the next scan line
        rol     a,1
        mov     b,a
        cmp     a,#0dfh                 ; S5: past the board's lines
        bnz     cc1
        cmp     a,a                     ; Z
cc3:    ret
keyexp: db      0ffh, 0ffh, 0fdh, 0f7h, 0ffh    ; S0 ... S4: R1 on S2, R3 on S3

; ---- line 2 from the progress byte A (hdl/boot/README.md 5) ---------------------------------------------------------
;   01-0F starting   10-13 the fixed images   21-3B the slots' repair, more than two slots: 20H + ceil(left / 3)
;   (shown as "at most nn" slots to prepare, nn = 3 x (code - 20H), 80 at most)   20, 3C-3F not sent:
;   the format's text   40-7F loading the records (card nn)   80-BF writing a record (the repair, the format: id nn)
;   C0 loading the tone RAM's record   C1 writing the tone RAM's record (fw/flash/hw.h R_CH_PROGRESS)
;   FF loaded; the rest (14H: one or two slots to repair) "working"
showp:  movw    hl,#p_start
        cmp     a,#10h
        bc      sp9
        cmp     a,#14h
        bnc     sp1
        sub     a,#10h                  ; 10-13: the image's text (40 bytes each)
        mov     x,#28h
        mulu    x
        movw    bc,ax
        movw    hl,#p_mrom
        movw    ax,hl
        addw    ax,bc
        movw    hl,ax
        br      sp9
sp1:    movw    hl,#p_work
        cmp     a,#20h
        bc      sp9
        movw    hl,#p_fmt
        cmp     a,#21h
        bc      sp9                     ; 20H: not sent, the format's text
        cmp     a,#3ch
        bc      sps                     ; 21-3B: the slots still to prepare
        cmp     a,#40h
        bc      sp9                     ; 3C-3F: not sent, the format's text
        cmp     a,#0ffh
        bnz     sp2
        movw    hl,#p_done
        br      sp9
sp2:    movw    hl,#p_tload
        cmp     a,#0c0h
        bz      sp9
        movw    hl,#p_trec
        cmp     a,#0c1h
        bz      sp9
        movw    hl,#p_work
        cmp     a,#0c0h
        bnc     sp9
        br      spn                     ; 40-BF: a numbered text
sp9:    mov     PREVK,#00h              ; any other text: the next number draws its template again
        br      !lcdl2
sps:    sub     a,#20h                  ; the slots to prepare, at most 3 x (code - 20H): 3 ... 81, shown 80 at most
        mov     x,#3                    ; (the store has 80 slots: 3BH stands for 79 or 80)
        mulu    x
        mov     a,x
        cmp     a,#81
        bc      sp5
        mov     a,#80
sp5:    movw    hl,#p_slots
        mov     b,#3
        br      sp6
spn:    movw    hl,#p_load
        mov     b,#1
        cmp     a,#80h
        bc      sp3
        movw    hl,#p_rec
        mov     b,#2
        sub     a,#40h
sp3:    sub     a,#40h                  ; A = the index 0 ... 63 (64: the tone RAM)
sp6:    call    !dec2
        mov     a,b                     ; the template drawn once (no flicker of "nn" before each
        cmp     a,PREVK                 ; number), then only its two digits
        bz      sp4
        mov     PREVK,a
        mov     a,#0c0h
        call    !lcdfill                ; the template into the buffer, not sent yet
        mov     a,NUM                   ; the number into the text's last two places
        mov     !LCDB+39,a
        mov     a,NUM+1
        mov     !LCDB+40,a
        br      !lcdsend                ; one send: the template with its number
sp4:    mov     a,#0e6h                 ; set the DDRAM address: line 2, place 38
        mov     !LCDB,a
        mov     a,NUM
        mov     !LCDB+1,a
        mov     a,NUM+1
        mov     !LCDB+2,a
        br      !lcdsend                ; the two digits alone

; dec2: A (0 ... 99) as two ASCII digits into NUM, NUM+1
dec2:   mov     x,#'0'
d21:    cmp     a,#10
        bc      d22
        sub     a,#10
        inc     x
        br      d21
d22:    add     a,#'0'
        mov     NUM+1,a
        mov     a,x
        mov     NUM,a
        ret

; ---- failure: the code A (1 ... 8) on FC06, the LCD, D14 blinking; never returns ------------------------------------
trap:   mov     a,#1
fail:   mov     CODE,a
        add     a,#07h                  ; FC06 bits 7-4 = 7 + n, LEDs off
        mov     x,#10h
        mulu    x
        mov     a,x
        mov     !LEDST,a
        mov     a,CODE                  ; the text: "boot error n: <reason>"
        add     a,a
        mov     c,a
        mov     b,#0
        movw    hl,#errtab-2
        addw    hl,bc
        mov     a,[hl+0]
        mov     x,a
        mov     a,[hl+1]
        movw    hl,ax                   ; HL = the reason's text (40 bytes)
        call    !lcdl2
        mov     scm,#49h                ; MIDI OUT as the monitor sets it up (31 250 baud at 6 MHz): the failure is
        mov     scc,#00h                ; also reported there, so that a host can judge it (hdl/boot/README.md 5)
        mov     brg,#30h
        mov     stic,#40h
        mov     pm2,#0cfh
        mov     pmc2,#0ffh
        set1    scm.7
fl3:    mov     a,#0f0h                 ; every cycle: F0 7D 42 0n F7 (n = the failure, 1 ... 8)
        call    !mtx
        mov     a,#7dh
        call    !mtx
        mov     a,#42h
        call    !mtx
        mov     a,CODE
        call    !mtx
        mov     a,#0f7h
        call    !mtx
        mov     a,CODE                  ; blink D14 n times, then a pause
        mov     b,a
fl4:    mov     a,CODE
        add     a,#07h
        mov     x,#10h
        mulu    x
        mov     a,x
        or      a,#01h
        mov     !LEDST,a
        call    !wait200
        mov     a,x
        mov     !LEDST,a
        call    !wait200
        dbnz    b,fl4
        call    !wait200
        call    !wait200
        call    !wait200
        br      fl3

; mtx: send A on MIDI OUT (wait for the transmitter's flag STIC.7, at most about 0.1 s; as fw/remon's tx); keeps X
mtx:    mov     c,#00h
        mov     b,#00h
mt1:    bt      stic.7,mt2
        dbnz    c,mt1
        dbnz    b,mt1
mt2:    clr1    stic.7
        clr1    scm.7
        mov     txb,a
        set1    scm.7
        ret

; about 200 ms at 6 MHz (3 x 256 x 256 loops); keeps AX, B
wait200:
        mov     T3,#03h
w1:     mov     T1,#00h
w2:     mov     c,#00h
w3:     dbnz    c,w3
        dbnz    T1,w2
        dbnz    T3,w1
        ret

; ---- the LCD through the gate array: the firmware's init sequence, lines of 40 characters ---------------------------
lcdinit:
        movw    hl,#lcdtab
li1:    mov     a,[hl+]
        cmp     a,#00h
        bz      li2
        mov     !LCDB,a
        push    hl
        call    !lcdsend
        pop     hl
        br      li1
li2:    mov     T1,#0ah                 ; about 3 ms behind Clear display (the controller needs 1.52 ms at 270 kHz)
li3:    dbnz    c,li3
        dbnz    T1,li3
        mov     a,#06h                  ; entry mode
        mov     !LCDB,a
        call    !lcdsend
        mov     a,#0ch                  ; display on
        mov     !LCDB,a
        br      !lcdsend
lcdtab: db      38h, 38h, 38h, 38h, 08h, 01h, 00h
; lcdl1 / lcdl2: line 1 / 2 = the 40 bytes at HL
lcdl2:  mov     a,#0c0h
        br      ll0
lcdl1:  mov     a,#80h
ll0:    call    !lcdfill
        br      lcdsend
; lcdfill: the instruction A and the 40 characters at HL into the buffer (not sent)
lcdfill:
        movw    de,#LCDB
        mov     [de+],a
        mov     c,#28h
ll1:    mov     a,[hl+]
        mov     [de+],a
        dbnz    c,ll1
        ret
; lcdsend: send the buffer (F840 to the last address written), wait for its report (F9BF 04H), at most about 65 ms
lcdsend:
        mov     !0f87fh,a
        mov     c,#00h
        mov     T1,#00h
ls1:    mov     a,!REPORT
        cmp     a,#04h
        bz      ls2
        dbnz    c,ls1
        dbnz    T1,ls1
ls2:    ret

; ---- texts (40 characters each) -------------------------------------------------------------------------------------
t_load:   db    "D-550 boot: loading images from flash   "
t_loader: db    "D-550 loader: waiting for MIDI data     "
w_keys:   db    "(CARD + COPY held at power-on)          "
w_nodir:  db    "(no images in flash)                    "
w_req:    db    "(requested by the firmware)             "
t_ldmidi: db    "D-550 loader over MIDI                  "
t_leave:  db    "D-550 loader: leaving, the unit starts  "
t_ffail:  db    "flash: saving failed, changes not saved "
p_start:  db    "flash CPU: starting                     "
p_mrom:   db    "flash CPU: loading the mask ROM         "
          db    "flash CPU: loading the EPROM            "
          db    "flash CPU: loading PCM A                "
          db    "flash CPU: loading PCM B                "
p_work:   db    "flash CPU: working                      "
p_fmt:    db    "flash CPU: formatting the slot store    "
p_load:   db    "flash CPU: loading the records, id    nn"
p_slots:  db    "flash CPU: slots to prepare: at most  nn"
p_rec:    db    "flash CPU: writing a record, id       nn"
p_tload:  db    "flash CPU: loading the tone RAM         "
p_trec:   db    "flash CPU: writing the tone RAM record  "
p_done:   db    "flash CPU: loaded                       "
errtab: dw      e1, e2, e3, e4, e5, e6, e7, e8
e1:     db      "boot error 1: interrupt                 "
e2:     db      "boot error 2: HyperRAM not ready        "
e3:     db      "boot error 3: no images in flash        "
e4:     db      "boot error 4: directory CRC             "
e5:     db      "boot error 5: bad dir. entry            "
e6:     db      "boot error 6: image missing             "
e7:     db      "boot error 7: flash CRC                 "
e8:     db      "boot error 8: RAM check                 "

        end
