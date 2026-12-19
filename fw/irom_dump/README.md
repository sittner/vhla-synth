<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# Internal ROM dump EPROM (µPD78312, IC25)

**Superseded by the monitor EPROM (`fw/remon`, command `dump-irom`), which does the same on request and much more; this
send-only dumper remains as the fallback if MIDI IN does not work with the monitor. The monitor
dumped the real chip on 2026-11-13: identical to MAME's `d78312g-022`.**

**Optional.** MAME's `d78312g-022` dump (CRC `9564903f`) fits the D-550 firmware. This dumper only serves as confirmation on real hardware.

Reads the CPU's internal 8 KiB mask ROM on a running D-550 and sends it out of MIDI OUT as SysEx.
Nothing on the board is changed: only the program EPROM (IC22, socketed) is temporarily swapped.
The program writes only to CPU-internal RAM and the working RAM (stack). The battery-backed tone RAM is not touched.

## Build
```sh
make build/irom_dump/dump78312.bin          # 64 KiB image for a 27C512
```
Needs ASL (`asl`, `p2bin`; `ASLINC` defaults to the include folder of the ASL submodule when that is checked out). After assembling, `vhdl78312/model/tools/aslcheck.py`
disassembles the image with MAME's µPD78312 disassembler and checks every instruction against ASL's listing:
same length, same mnemonic, same branch target, no illegal opcodes.

### Assembler
Needs the patched ASL in `vhdl78312/asm/asl-current` (`code78k3.c`); build it with `make -C vhdl78312/asm/asl-current asl p2bin`. The project
Makefile uses `vhdl78312/asm/asl-current/asl` when it exists, otherwise the installed `asl`. Fixes against stock ASL 1.42, each checked
against NEC's encoding tables (NEC's µPD7831xA data sheet with the instruction encodings,
p. 7-36 ff.) and MAME's disassembler:
- `br !addr16` is `2C lo hi` (stock: `14`, the 2-byte relative BR); `R10` register mapping.
- **rp1 operands** use NEC's code table (000 = RP0, 001 = RP4, 010 = RP1, 011 = RP5, 100 = RP2, 101 = RP6, 110 = RP3, 111 = RP7),
  not the register pair's number: `MOVW rp1,#word`, the source of `MOVW / XCHW / ADDW / SUBW / CMPW rp,rp1`, `SHRW / SHLW`,
  `MULUW`, `DIVUX`, `CALL / BR rp1` and `[rp1]`, `ROR4 / ROL4 [rp1]`. Stock ASL was right only for AX and HL (codes 0 and 7),
  e.g. `movw de,#word` came out as `66` (RP3 = R6/R7) instead of `65`.
- `ADDW / SUBW / CMPW AX,#word` have a 16-bit operand (stock: one byte).
- `ROR4` is `05 88+Q`, `ROL4` is `05 98+Q` (stock: swapped).
- Added: NEC's mnemonic `DIVUW` for `DIVU`.
- **The µPD78312A-only forms are refused** (`ErrorA16` in `code78k3.c`). `MOVW rp1,!addr16` (`09 80+Q lo hi`)
  and `MOVW !addr16,rp1` (`09 90+Q lo hi`) are the µPD78312A's / 78310A's additions: "16-bit data transfer instructions
  between memory and register pair · MOVW rp1, !addr16 instruction · MOVW !addr16, rp1 instruction: µPD78312A Yes,
  µPD78312 No" (NEC IEU-1265D, Table 1-2, p. 1-21 = PDF 40; the table is the only difference in the instruction set,
  the others are counter mode 4 and the timer's external trigger start). An earlier patch here had added them, and ASL
  reached them for any 16-bit address that is no saddrp / sfrp operand of the instruction, e.g. `movw hl,0fe80h`
  (a saddrp, but MOVW rp,saddrp exists for AX only: p. 10-9 / 10-10 = PDF 256 / 257, codes p. 10-44 = PDF 291) came
  out as `09 87 80 FE` (met in the test program `hdl/vhla_synth/tb/s5int.asm`). Cpu 78310 stops with "MOVW rp,!addr16 /
  !addr16,rp (09 8x / 09 9x) is uPD78312A-only (NEC IEU-1265D Table 1-2); the uPD78312 has MOVW AX,saddrp /
  saddrp,AX only, else byte moves" and emits no bytes; there is no µPD78312 encoding to emit instead. MAME's µPD78312
  disassembler decodes them (as the A chip), so `aslcheck.py` has its own rule: an instruction `09 80-87` / `09 90-97`
  is a problem (a lost assembler fix is caught on every build). Tests: `vhdl78312/asm/test78k3/aform_fail.txt` (each form, every
  register pair, and the spellings that reached them: must be refused with the message), `aforms.asm` / `aforms.expect`
  (the µPD78312's own 16-bit moves: must assemble to their bytes), `aslcheck.py --selftest` (the rule flags the bytes the
  old patch emitted; the plant, the rule off, misses them).
- **From the round trip of the firmware source** (`make check-fw-src`, not in this repository; test
  `vhdl78312/asm/test78k3/forms.asm`): a register written by number keeps the general form (`MOV R1,R0` = `24 10`, not `D0` =
  `MOV A,R0`; same for `XCH`); `XCH r,r1` is `25`, r << 4 | r1 (data sheet p. 7-38; stock: nibbles swapped);
  `ADD … CMP saddr,saddr` in bytes is `78 + op` (stock: the word form's opcode). `include/reg78310.inc`: NEC's names
  `EXIC0–2` / `EXMS0–2`, the word names `CR00` … `MD1`, `P0L` / `P0H`, `UF`.

`make check-asl` assembles `vhdl78312/asm/test78k3/regs.asm` (every register-pair form with every register, the memory modes, `MOV r,r1`;
655 instructions) and compares it with MAME's disassembler. `vhdl78312/model/tools/aslcheck.py`, which runs on every firmware build,
compares lengths, mnemonics, branch targets, **register operands and immediate values**; an unpatched ASL fails it.
Register names: H/L/HL are R15/R14/RP7, not R7/R6/RP3.

## How it works
- The whole EPROM is filled with `00` (NOP). The program sits at 0x7E00, and 0x7FFD, 0xBFFD and 0xFFFD hold `BR !7E00` (`2C 00 7E`). Wherever the internal ROM enters the EPROM after reset (the normal firmware's reset slot is 0x2000), execution slides into the dumper.
- Init is copied from the D-550 firmware (MM, RFM, STBC, serial = MIDI, port modes). Then it sends CPU 0x0000–0x7FFF in 512 SysEx messages and repeats every ~30 s:
  `F0 7D 55 01 a2 a1 a0 <128 nibbles> sum F7`
- 0x2000–0x7FFF is this EPROM itself, which gives a built-in check of the transfer.

## Procedure
1. Power off. Note the orientation of IC22, swap in the burned 27C512 and keep the original safe.
2. D-550 MIDI OUT → MIDI interface IN. Start recording raw MIDI, e.g. `amidi -l` to find the port, then
   `amidi -p hw:X,0,0 -r dump.syx`.
3. Power on. The LCD stays blank or shows garbage; that is expected. Wait ~90 s (≥ 2 passes), then stop recording.
4. Power off and put the original EPROM back.
5. `python3 fw/irom_dump/decode_dump.py dump.syx`
   - prints the transfer check, CRC/SHA1, and comparisons with MAME's -022 dump and our EPROM's low 8K
   - writes the internal ROM's image (`-o`; the default is the place the project's tools read it from, outside git)

## If nothing arrives
- Check whether any bytes arrive at all (`amidi -d -p …`). If they arrive but are garbled, the baud rate or serial setup is off.
- If nothing at all: put a scope on CPU pin 21 (TxD) and on the EPROM /CE. Possible causes: the internal ROM does not branch into the EPROM the way we assumed, or the transmit flag/handshake is wrong. `tx` has a ~1–2 ms timeout per byte, so it should send even if the flag never sets.
- Not yet tested on hardware or in an emulator. Every instruction was verified against MAME's disassembler, and all opcode forms also occur in Roland's firmware.
