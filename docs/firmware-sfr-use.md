<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# µPD78312 peripherals, part: The D-550 firmware's use of every SFR

An inventory of every access of the D-550 firmware (v1.02 EPROM and mask ROM µPD78312G-022) to the CPU's special
function registers, made by searching and reading the commented source, with the register list
`vhdl78312/fw/periph/sfr_manual.tsv`. Its limits are in its first section.

**File names and line numbers.** `irom`, `eprom_low`, `main`, `bank4`, `bank6` and `d550` (with or without `.asm`)
and `d550.inc` are the files of the commented source that `model/tools/fwann.py generate` writes from your own images
and `fw/ann` (`fw/ann/main.asm.ann` and so on; `fw/ann/README.md`). A citation `main:4600` is a line of that source
as it stood when this inventory was taken and checked; the source's comments have grown since, so a cited line now
lies some lines further down (`set1 UDCC0.7`, cited `bank6:345`, is line 349 today): find it by the routine and the
quoted text. Every row was checked once against the source by the same search: each of the 214 code lines with an SFR
operand is a row of section 1 and each row a line; kind and value of every row agree with its instruction. Not
re-read row by row: the `Runs` fields (quoted from the routine headers of the time, when the coverage set had 33
runs: "all 33" there is "all 42" in today's headers), the meaning of the 62 UF sites (listed, not read), and the quoted comment texts word for word.

## How this was made, and its limits

- Every symbol of the assembler's register file `reg78310.inc` (the vendored ASL's include for the µPD78310 family) and of `sfr_manual.tsv` (word names, the L / H byte names
  such as `TM0L`, `CR11H`, the spellings `RxB` / `TxB`, `EIC0` / `EXIC0`, `POL` / `P0L`) was searched
  case-insensitively as a whole word in the five `.asm` files; code part and comment part of each line were
  separated at the first `;`. 214 code lines hold an SFR operand (5 in `irom`, 40 in `eprom_low`, 147 in
  `main`, 6 in `bank4`, 16 in `bank6`). Each was read in its context.
- **No access by raw address exists.** The only `0FFxxH` numbers in a code part are `0FFFFH` (data words `dw 0ffffh`,
  and `movw` immediates into RAM cells: main:4600, 14079, 14115, 14116, 14638; no `cmpw` with 0FFFFH is in the source); no instruction has an operand `0FF00H` ... `0FFFEH`, and no `movw rp,#0FFxxH` loads a pointer into the SFR
  area. No L / H byte name of a word register is used anywhere: word registers are only accessed as words
  (`movw MD0,#...`, `movw AX,TM0`).
- Not counted in the 214 lines: SP (FFFCH) and the PSW (FFFEH), which are outside the manual's Table 3-3, but named in `reg78310.inc` (`SPL`, `SPH`, `UF bit
  PSWL.3`; PSWL is an assembler built-in at 0FFFEH, reg78310.inc:152-153). Their 66 code lines are listed in section
  1, "SP and PSW", for completeness.
- Limits. (1) Blocks marked `; data, not yet read` are bytes; if one of them were code it is not in this list.
  (2) An indirect access through a computed pointer (`[HL]`, `[DE]`, table index) could reach FF00-FFFF without a
  symbol; none was seen, and `main:411` states for the count unit "[E: no access in a run but these writes]",
  but this inventory is a text search, not a trace. (3) Large parts of `main` (about L:2800-2E00, L:3208-4400,
  L:5800-5E90) and all of `eprom_low` had no routine headers when the table was written; rows there carry the nearest label and
  "no header", and their meaning in the last column is mine, read from the instructions, marked *(read)*.
- "Runs" in the tables is the header's `Runs` field of the routine: which of the emulator's coverage runs execute
  it ("all 33" = every run). Where the source has no header there is no such statement.
- Kinds: read, write (immediate or register), rmw-and / rmw-or (`and P0,#..`, `or P0,#..`: read-modify-write of the
  whole byte), bit set (`set1`), bit clear (`clr1`), bit toggle (`not1`), bit write (`mov1 X.n,CY`), bit test
  (`bt`, `bf`, `xor1 CY,X.n`).

### The three bodies of code

| File | What it is | Executed? (the source's words) |
|---|---|---|
| `irom` | mask ROM µPD78312G-022, 0000-1FFF | `irom:3-5`: "the CPU's two tables, tables of the sound engine, the reset entry (six bytes: the mask ROM has no other power-on code) and the first routines of the sound engine, the ones the EPROM calls for a voice". Its five SFR accesses are all in routines whose `Runs` field says they run (below). |
| `eprom_low` | the EPROM's own 0000-1FFF, the "L.A. Chip Test" | `eprom_low:1`: "what the CPU reads at 0000-1FFF while /EA is low (P0.4 driven low at 21A5: the L.A. chip test)". Reached only through `chip_test_enter` (`main:243`, Write + PATCH BANK 2 + PATCH NUMBER 6 held at power-on; `Runs test-write`). No routine headers. |
| `main`, `bank4`, `bank6` | the program EPROM 2000-7FFF and its two banks in the window 8000-BFFF | the normal firmware |

P0 bank bits, used all over section 1 (`d550:95`: bank4 runs with P0 = 2xH, bank6 (EPROM C000-FFFF) with P0 =
AxH; `d550.inc:508`: "tone RAM, high bank (P0 = 4xH)"; `d550.inc:514`: "memory card in the window (bank 2 / 3)";
`main:15386`: "the tone RAM, P0's bank bits 40H, or the card, C0H"): P0.7-5 = 00H tone RAM low (bank 0), 40H
tone RAM high (bank 1), 80H / C0H card (bank 2 / 3), 20H EPROM bank 4, A0H EPROM bank 6.

---

## 1. The table: one row per (SFR, routine, kind of access)

Order of `sfr_manual.tsv`. SFRs without a row are in section 2. File names and line numbers: as at the head of this page.

### P0 (FF00)

| SFR | Addr | Routine | file:line | Kind | Value / bit | The source's comment (few words) |
|---|---|---|---|---|---|---|
| P0 | FF00 | E_0080, chip test entry (no header) | eprom_low:143-144 | rmw-and, rmw-or | and #18H, or #20H | *(read)* keeps P0.4 (/EA low) and P0.3, clears the LEDs, selects bank 4. **Chip test** |
| P0 | FF00 | E_0467 (no header) | eprom_low:445-446 | rmw-and, rmw-or | and #1FH, or #80H | *(read)* card bank 2, under di / ei. Chip test |
| P0 | FF00 | E_055A (no header) | eprom_low:493-494, 499-500 | rmw-and, rmw-or | and #1FH, or #0C0H; and #1FH, or #80H | *(read)* card bank 3 (reads `C3_BFFF`), then bank 2. Chip test |
| P0 | FF00 | E_0617 (no header) | eprom_low:543-544 | rmw-and, rmw-or | and #1FH, or #20H | *(read)* bank 4, then `call !E_1FFA`. Chip test |
| P0 | FF00 | E_06E1 (no header) | eprom_low:575-576 | rmw-and, rmw-or | and #1FH, or #20H | *(read)* bank 4, then `call !E_1FFD` (stub to reverb_update, `bank4:1095`). Chip test |
| P0 | FF00 | E_0713 (no header) | eprom_low:601-602 | rmw-and, rmw-or | and #1FH, or #20H | *(read)* bank 4, `call !E_1FFD`. Chip test |
| P0 | FF00 | chip_test_enter (L:21A5) | main:245 | bit clear | P0.4 | "`clr1 P0.4` writes the latch again and `clr1 PM0.4` makes the pin an output: /EA goes low" (main:234-236). Runs test-write |
| P0 | FF00 | ports_init (L:2263) | main:441 | write | #00H | "the latch first, then the mode: P0.7-5 = bank 0, P0.3 = 0, the three LED bits 0". Runs all 33 |
| P0 | FF00 | ports_init (L:2263) | main:444 | write | #08H | "P0.3 = 1: the reverb chip's INCK (pin 22), low only around its configuration word" |
| P0 | FF00 | tick_chase (L:276F) | main:1857 | bit test | P0.0 | "P0.0 = chase on (the output latch is read back as the flag; it also drives one of the three LEDs" (main:1846). In tick_int. Runs all 33 |
| P0 | FF00 | midi_led_off (L:2793) | main:1911 | bit clear | P0.2 | "P0.2 off again, when nothing sounds"; the MIDI LED. Runs all 33 |
| P0 | FF00 | engine_init_call (L:27CF) | main:1987-1988, 1990 | rmw-and, rmw-or | and #1FH, or #0A0H; and #1FH | bank 6 around `call !B6_8000`; "bank bits of P0 = 0" at the end. Runs all 33 |
| P0 | FF00 | chorus_init_call (L:27E6) | main:2004-2005, 2007 | rmw-and, rmw-or | and #1FH, or #20H; and #1FH | "The form of every call into a bank: clear P0.7-5, set the bank, call, clear again." Runs all 33 |
| P0 | FF00 | reverb_init_call (L:27F3) | main:2020-2021, 2023 | rmw-and, rmw-or | and #1FH, or #20H; and #1FH | bank 4 around `call !reverb_init`. Runs all 33 |
| P0 | FF00 | L_2800 (no header) | main:2027-2028, 2030 | rmw-and, rmw-or | and #1FH, or #20H; and #1FH | *(read)* bank 4 around `call !effects_update` |
| P0 | FF00 | L_280D (no header) | main:2036 | read | whole byte, under di | `mov A,P0`; `and A,#0E0H`; stored in `W_CDB2`: *(read)* the bank bits saved. main:15386: "the window is switched by L_280D" |
| P0 | FF00 | L_280D / L_2825 (no header) | main:2049-2051 | rmw-and, read, write | and #1FH; `or A,P0`; `mov P0,A` (A = 40H or C0H by `IR_FE10`) | "the tone RAM, P0's bank bits 40H, or the card, C0H, by IR_FE10" (main:15386-15387); under di |
| P0 | FF00 | L_2832 (no header) | main:2060-2062 | rmw-and, read, write | and #1FH; `or A,P0`; `mov P0,A` (A = `W_CDB2`) | "bank 4 is selected again (L_2832)" (main:15388): the saved bank bits back; under di |
| P0 | FF00 | voice_update, the voice update | main:2098-2099 | rmw-and, rmw-or | and #1FH, or #0A0H | *(read)* bank 6 selected for the voice update ("L:04B3 (bank 6 selected: L:287E)", d550:162) |
| P0 | FF00 | voice_update / L_294B | main:2211 | rmw-and | and #1FH | *(read)* bank bits 0 at the end of the voice update |
| P0 | FF00 | L_2972, L_298C, L_29A6, L_2B1E (no headers; voice assignment) | main:2221, 2237, 2253, 2510 | bit test | P0.0 | *(read)* chase-on flag selects the assignment path |
| P0 | FF00 | L_2A0B, L_2A2A, L_2D6D (in L_2D5F) (no headers) | main:2310, 2328, 2901 | bit test | P0.1 | *(read)* "mono mode with omni off" flag (main:10671, 10746) |
| P0 | FF00 | L_2CAD (no header) | main:2787 | bit test | P0.0 | "the chase function's delayed notes, only with P0.0 set" (main:934) |
| P0 | FF00 | L_2DB9, L_2DDB (no headers) | main:2942, 2966 | bit test | P0.0 | *(read)* chase lists handled only with chase on |
| P0 | FF00 | L_377D (no header) | main:5220 | bit test | P0.7 | *(read)* the bank bit "card" read back: card path or internal path (battery_check_int) |
| P0 | FF00 | L_37D4 (no header) | main:5275, 5280 | bit clear, bit set | P0.6 | *(read)* low / high half of the 32 K memory chosen by the patch number (HL = 8040H / 8000H) |
| P0 | FF00 | L_37F0 / L_3800 (no header) | main:5303 | bit set | P0.7 | *(read)* card selected, then copy (L_3888) and verify (L_38A9) |
| P0 | FF00 | L_382C / L_3832 (no header) | main:5336 | bit clear | P0.7 | *(read)* tone RAM selected, then copy and verify |
| P0 | FF00 | L_3888 with L_389C (no header) | main:5393, 5397 | rmw-and, bit set | and #9FH (P0.6, P0.5 = 0); P0.6 | *(read)* low half, then high half of the memory; P0.7 kept |
| P0 | FF00 | L_3888 / L_389C (no header) | main:5405, 5407 | bit toggle | P0.7, twice per byte | *(read)* each byte read from one memory and written to the other at the same address, P0.7 toggled before and after the write: copy between tone RAM and card |
| P0 | FF00 | L_38A9 (no header) | main:5414, 5419 | rmw-and, bit set | and #9FH; P0.6 | *(read)* the same two halves for the compare |
| P0 | FF00 | L_38C1 / L_38C3 (no header) | main:5430, 5432 | bit set, bit clear | P0.7 | *(read)* read with the card selected, compare with the tone RAM byte |
| P0 | FF00 | L_38D1 (no header) | main:5442 | rmw-and | and #1FH | "the low tone RAM bank (L_38D1)" (main:13711) |
| P0 | FF00 | L_38D5 (no header) | main:5446-5447 | rmw-and, bit set | and #1FH; P0.6 | "L_38D5 (select bank 1)" (main:714); "bank 1 = tone RAM high" (main:713) |
| P0 | FF00 | L_38DB (no header) | main:5451-5452 | rmw-and, bit set | and #1FH; P0.7 | *(read)* bank 2: card, low half |
| P0 | FF00 | L_38E1 (no header) | main:5456-5457 | rmw-or, bit clear | or #0C0H; P0.5 | *(read)* bank 3: card, high half (`C3_BFFF` is read behind it) |
| P0 | FF00 | L_38E7 (no header) | main:5461 | rmw-or | or #0A0H | *(read)* bank 6 (no clear in front: from bank 0 or 2 / 4) |
| P0 | FF00 | L_39D0 / L_39DE (no header) | main:5578-5579, 5581-5582 | rmw-and, rmw-or | and #1FH, `or P0,RB0_R5`; and #1FH, `or P0,RB0_R4` | *(read)* a copy between two banks, byte by byte: source bank from R5, destination bank from R4 |
| P0 | FF00 | show_pcm (L:3EF2) | main:6713 | rmw-or | or #0A0H | "`or P0,#0A0H` selects bank 6 without the routine L_38E7" (main:6706); for the table `B6_BC00` (main:6709) |
| P0 | FF00 | copy_tone (L:4161), patch_fetch (L:4191) | main:7363, 7400 | bit write | P0.7 = CY (bit 0 of `tcopy_card` = C5D6H, main:7361-7362; bit 6 of `W_C5D0`, main:7398-7399) | *(read)* the card bit of a patch / memory selection put into the bank bit, after L_38D1 ("bit 6 = on the card", d550.inc:337) |
| P0 | FF00 | chase_from_patch (L:420C) | main:7495 | bit clear | P0.0 | chase off when the patch's switch is on but the key mode is not Whole / Dual (`bt key_mode_flags.2` in front, main:7494) |
| P0 | FF00 | chase_from_patch (L:420C), at L_421A | main:7500, 7502 | bit test, bit toggle | P0.0 | *(read)* `xor1 CY,P0.0`: compare the wanted state with the latch, toggle if different |
| P0 | FF00 | chase_off_for_mode (L:4228) | main:7519, 7521 | bit test, bit clear | P0.0 | *(read)* chase off if it was on |
| P0 | FF00 | key_chase (L:4235) | main:7539 | bit toggle | P0.0 | *(read)* the chase key: toggles, if the key mode allows (`key_mode_flags.2`) |
| P0 | FF00 | chase_from_cc (L:424D) | main:7562, 7564 | bit test, bit toggle | P0.0 | *(read)* chase controller: `mov1 CY,X.6`, toggle if different |
| P0 | FF00 | chase_set (L:425F) | main:7580 | bit test | P0.0 | the latch copied as 0 / 1 into `tmp_chase_switch` (C5A8H, "the patch block's offset 40", d550.inc:318) by `mov !tmp_chase_switch,A` (main:7584) |
| P0 | FF00 | test_panel_show (L:42C3), at L_42E5 / L_42EF | main:7690, 7696, 7702 | bit toggle | P0.0, P0.2, P0.1 | *(read)* a test page toggles the three LED bits by key code (`IR_FE43` = 25H, 23H, 24H) |
| P0 | FF00 | test_tram (L:431D) | main:7754 | bit clear | P0.7 | tone RAM selected, then `call !ram_bank_test` (main:7755) |
| P0 | FF00 | ram_bank_test (L:433A) | main:7791-7792, 7796 | bit clear, bit set | P0.6, P0.5 clear; P0.6 set | *(read)* memory test: low half, then high half |
| P0 | FF00 | ram_bank_differ (L:437D) | main:7845, 7850, 7855, 7860 | bit clear, bit set | P0.6 | *(read)* under di: 55H / AAH written at 8000H of the two halves and read back, old bytes restored |
| P0 | FF00 | bender_msg (L:4D0D), at L_4D1E | main:10700 | bit test | P0.1 | "P0.1 (mono mode with omni off)" (main:10671). Runs play, envelopes, chase, channels, control, separate, sepoff |
| P0 | FF00 | mode_all_notes_off (L:4F41) | main:11259 | bit test | P0.0 | "P0.0 (the chase function is on)" (main:11246): the message is ignored then |
| P0 | FF00 | mode_poly (L:4F61) | main:11298 | bit clear | P0.1 | "IR_FE34.1 set, P0.1 clear, mono_span = 0" (main:11280) |
| P0 | FF00 | mode_mono (L:4F92), at L_4FBC | main:11348 | bit set | P0.1 | "Omni off and not in mono mode before: P0.1 set" (main:11319); "P0.1 is also the MONO LED" (main:11327) |
| P0 | FF00 | mode_omni_on (L:4FE6) | main:11414 | bit clear | P0.1 | "in mono mode: P0.1 clear, L_5036" (main:11395) |
| P0 | FF00 | mode_omni_off (L:500E) | main:11444 | bit set | P0.1 | "mono mode: P0.1 set, L_5036" (main:11428) |
| P0 | FF00 | midi_led_on (L:5387) | main:12553 | bit set | P0.2 | "P0.2 set (the MIDI LED [F])" (main:12543) |
| P0 | FF00 | L_589F / L_58AA (no header) | main:13838, 13840 | bit set, bit clear | P0.1 | *(read)* P0.1 = mono mode and not omni (`set_omni.0`) |
| P0 | FF00 | L_58F6, L_5906 (no headers) | main:13887, 13894 | bit test | P0.1 | *(read)* mono / omni-off flag |
| P0 | FF00 | L_5A64 (no header) | main:14111 | bit clear | P0.1 | *(read)* mono mode off (`mono_span` = 0, `IR_FE34` bits 0, 1 cleared) |
| P0 | FF00 | L_5E7A (no header) | main:14865 | bit test | P0.0 | *(read)* chase-on flag |
| P0 | FF00 | reverb_init (B4:ADD5) | bank4:974 | bit clear | P0.3 | "the reverb chip's INCK low [S]". Runs all 33 |
| P0 | FF00 | reverb_init (B4:ADD5) | bank4:1006 | bit set | P0.3 | "INCK high: 3.1 ms after it fell [E: cycle mode]" |
| P0 | FF00 | reverb_init (B4:ADD5), error way B4_AE4F | bank4:1018 | bit set | P0.3 | (no comment) INCK high on the give-up path; "in the run fxrev only" |
| P0 | FF00 | reverb_update (B4:AE7A) | bank4:1097 | bit set | P0.3 | "INCK high: it is anyway; at every call". Runs all 33 (main loop, every pass) |

The mask ROM never names P0: `irom` has it in one comment only (line 241, PM0 / P0.4 after reset).

### P1 (FF01) - chip test only

| SFR | Addr | Routine | file:line | Kind | Value / bit | Comment |
|---|---|---|---|---|---|---|
| P1 | FF01 | E_0270 (no header) | eprom_low:316-317 | bit set | P1.3, P1.4 | none. main:443: "P1.3 / P1.4 go to IC21a and are driven by the chip test only [S]". The text block behind (E_02D4 ...) is "/* Audio Signal Path Check */" *(read from the db bytes)* |
| P1 | FF01 | E_0325 (no header) | eprom_low:360-361 | bit clear, bit set | P1.3 = 0, P1.4 = 1 | none; text "/* D/A Adjustment */" *(read)* |
| P1 | FF01 | E_0402 (no header) | eprom_low:418-419 | bit set, bit clear | P1.3 = 1, P1.4 = 0 | none; text "/* Muting */" *(read)* |
| P1 | FF01 | E_0467 (no header) | eprom_low:437-438 | bit clear | P1.3, P1.4 | none |

### P2 (FF02)

| SFR | Addr | Routine | file:line | Kind | Value / bit | Comment |
|---|---|---|---|---|---|---|
| P2 | FF02 | la32_int (L:0BAA) **mask ROM** | irom:1803 | bit test (`bf`) | P2.1 | "P2.1 = the LA32's /INT, low while it requests [S: hardware.md]". Runs all 33 |
| P2 | FF02 | E_0779 (no header; the chip test's INTE0 handler, vector slot E_0046) | eprom_low:675 | bit test (`bf`) | P2.1 | none; same form as la32_int with two `mulu R0` in front. Chip test |
| P2 | FF02 | reverb_init (B4:ADD5), at B4_AE2B | bank4:996 | bit test (`bt`, loop) | P2.2 | "the INTE1 pin = the gate array's INT2, as a port bit [M: NEC manual PDF 46]: wait for low. No limit [F]". Runs all 33 |
| P2 | FF02 | engine_init (B6:81AC), end | bank6:505 | bit test (`bt`) | P2.1 | "/INT high: A = 00H, good. Low: ... A = FFH -> \"Syn Chip Err\"". Runs all 33 |

### CR11 (FF0E, word)

| SFR | Addr | Routine | file:line | Kind | Value | Comment |
|---|---|---|---|---|---|---|
| CR11 | FF0E | timers_init (L:2248) | main:421 | write (word) | #0D40H | header: "counter 1 started with a compare value that nothing uses"; "3393 counts = 6.8 ms here" (main:409-410). Runs all 33 |
| CR11 | FF0E | engine_init (B6:81AC) | bank6:340 | write (word) | #4E20H | "counter 1's compare value for 6 MHz: 20 001 counts of fCLK / 3 = 10.0 ms. Nothing uses the counter (findings O18)" |

### PM0 ... PMC3 (FF20-FF33)

| SFR | Addr | Routine | file:line | Kind | Value / bit | Comment |
|---|---|---|---|---|---|---|
| PM0 | FF20 | chip_test_enter (L:21A5) | main:246 | bit clear | PM0.4 | "`clr1 PM0.4` makes the pin an output: /EA goes low and the CPU reads 0000-1FFF from the EPROM instead of the mask ROM [M: 2.1.10, PDF 52]". Runs test-write |
| PM0 | FF20 | ports_init (L:2263) | main:442 | write | #10H | "P0.4 input (it is the /EA net: R40 holds it high [S]), the other seven outputs" |
| PM1 | FF21 | ports_init (L:2263) | main:443 | write | #60H | "P1.5 / P1.6 inputs (pull-ups, unused by this code [S][F]), the others outputs ... their latches are not written here (undefined after reset [M])" |
| PM2 | FF22 | ports_init (L:2263) | main:445 | write | #0CFH | "P2.7 / P2.6 inputs, P2.5 / P2.4 outputs (P2.3-0 are inputs always)" |
| PM3 | FF23 | ports_init (L:2263) | main:448 | write | #40H | "P3.6 input (IC16d: constant high [S]; no instruction of the five files reads P3 [F]), P3.7 / P3.5 / P3.4 outputs with undefined latches [M]; what they drive [O]" |
| PMC2 | FF32 | ports_init (L:2263) | main:446 | write | #0FFH | "all four in control mode: P2.4 = TxD, P2.5 = RxD, P2.6 = /SCK, P2.7 = /CTS ... /CTS must be low for the transmitter" |
| PMC3 | FF33 | ports_init (L:2263) | main:447 | write | #0FH | "P3.4-3.7 plain port pins: the reset value" |

### MM, RFM, STBC, INTM (FF40-FF48)

| SFR | Addr | Routine | file:line | Kind | Value | Comment |
|---|---|---|---|---|---|---|
| MM | FF40 | reset_entry (L:0351) **mask ROM** | irom:254 | write | #07H | "MM2-0 = 111: P4 = AD0-7, P5 = A8-15, \"expansion mode, 56K bytes\"; PW1-0 = 00: no wait in an external cycle". Runs all 33 (the first instruction after reset) |
| MM | FF40 | power_on (L:20D9) | main:121 | write | #07H | "again (reset_entry L:0351 wrote it) ... Needed on no path that reaches this place [F]; why it is here [O]" |
| RFM | FF41 | power_on (L:20D9) | main:122 | write | #00H | "refresh pulses off (reset: on) ... the board has no pseudo-static RAM [S]" |
| STBC | FF44 | sfr_init (L:2227) | main:377 | write | #20H | "CK1 = 1: fCLK = fXX / 8 = 1.5 MHz, the value reset left ... written all the same (a restart from the chip test arrives with 00H)" |
| STBC | FF44 | engine_init (B6:81AC) | bank6:330 | write | #00H | "CK1 = CK0 = 0: fCLK = fXX / 2 = 6 MHz ...; 184.7 ms after reset"; six `nop` follow |
| INTM | FF48 | ports_init (L:2263) | main:438 | write | #00H | header: "NMI, INTE0, INTE1, INTE2 on the falling edge ... (the reset value)" (main:432) |

### Serial interface (FF50-FF57)

| SFR | Addr | Routine | file:line | Kind | Value / bit | Comment |
|---|---|---|---|---|---|---|
| SCM | FF50 | serial_init (L:2235) | main:391 | write | #49H | "bit 0 = 1 asynchronous; CL (3) = 1 eight bits; PEN (5) = 0 no parity; SL (2) = 0 one stop bit; RXE (6) = 1 reception on; TXRDY (7) = 0" |
| SCM | FF50 | tx_int (L:2757) | main:1831 | bit clear | SCM.7 | "SCM.7 is TXRDY ... cleared first and set only behind a byte" (main:1821) |
| SCM | FF50 | tx_int (L:2757) | main:1838 | bit set | SCM.7 | behind `mov TXB,A`; "an empty ring ends the chain" |
| SCM | FF50 | tx_msg (L:566E) | main:13343 | bit set | SCM.7 | "TXRDY: with the chain at rest this requests STF and tx_int takes the first byte [M: PDF 158]" |
| SCM | FF50 | tx_msg_txch (L:5690) | main:13373 | bit set | SCM.7 | (as tx_msg) |
| SCM | FF50 | tx_bytes (L:56F8) | main:13474 | bit set | SCM.7 | header: "tx_wr written once at the end; SCM.7 set" |
| SCM | FF50 | tx_byte (L:5716) | main:13495 | bit set | SCM.7 | header: "tx_ring[tx_wr] = X, tx_wr + 1, SCM.7 set" |
| SCC | FF52 | serial_init (L:2235) | main:392 | write | #00H | "PRS = 0: fCLK / 2 into the baud rate generator" |
| BRG | FF53 | serial_init (L:2235) | main:393 | write | #0CH | "1 500 000 / (4 x 12) = 31 250" |
| BRG | FF53 | engine_init (B6:81AC) | bank6:337 | write | #30H | header: "BRG = 30H keeps 31 250 baud (6 000 000 / (4 x 48))" (bank6:304) |
| RXB | FF56 | rx_int (L:4B92) | main:10287 | read | - | (no line comment) the byte of the SRF interrupt; one read per interrupt |
| TXB | FF57 | tx_int (L:2757) | main:1836 | write | A = `tx_ring[tx_rd]` | "the handler's own write to TXB is what starts the next frame" (main:1822) |

### A/D converter (FF68, FF6A)

| SFR | Addr | Routine | file:line | Kind | Value / bit | Comment |
|---|---|---|---|---|---|---|
| ADM | FF68 | battery_check_int (L:2E72) | main:3120 | write | #13H | "select AN1, conversion stopped". Runs all 33 |
| ADM | FF68 | battery_check_card (L:2E7E) | main:3144 | write | #15H | "select AN2, conversion stopped". Runs pchange, card |
| ADM | FF68 | battery_low (L:2E92) | main:3181 | bit set | ADM.7 | "CS = 1: start" |
| ADCR | FF6A | battery_low (L:2E92) | main:3180 | read | - | "read and dropped" (before the start) |
| ADCR | FF6A | battery_low (L:2E92) | main:3183 | read | - | the result, compared with 84H |

### Count unit (FF70-FF7A)

| SFR | Addr | Routine | file:line | Kind | Value / bit | Comment |
|---|---|---|---|---|---|---|
| CUIM | FF70 | timers_init (L:2248) | main:419 | write | #00H | "the counter inputs are plain port pins: the reset value ...; P3.0-3.3 are grounded [S]" |
| UDCC0 | FF72 | engine_init (B6:81AC) | bank6:345 | bit set | UDCC0.7 | "counter 0 started (up, fCLK / 3, free running); nothing reads UDC0 [F]: O18" |
| CRC | FF74 | timers_init (L:2248) | main:418 | write | #00H | "all four capture / compare registers in compare mode: the reset value" |
| CRC | FF74 | engine_init (B6:81AC) | bank6:344 | bit set | CRC.0 | "CR00 to capture mode: it would take UDC0 at a rising edge of the CLR0 pin ...; nothing reads CR00 [F]" |
| UDCC1 | FF7A | timers_init (L:2248) | main:417 | write | #81H | header: "UDC1 counts fCLK / 3 up and is cleared at CR11 (UDCC1 = 81H: count, modulo mode" (main:408-409) |

### Timer unit (FF80-FF8E)

| SFR | Addr | Routine | file:line | Kind | Value / bit | Comment |
|---|---|---|---|---|---|---|
| TMC0 | FF80 | timers_init (L:2248) | main:415 | write | #0C0H | "TS = 1 start, TCLK = 1: fCLK / 128, MOD = 0: interval timer" |
| TMC1 | FF82 | engine_init (B6:81AC) | bank6:341 | rmw-and | and #7FH | header: "Timer 1 is stopped, loaded ... and started on fCLK / 6" (bank6:309) |
| TMC1 | FF82 | engine_init (B6:81AC) | bank6:346 | rmw-or | or #80H | started (TMC1 = 80H; the other bits stay at the reset value 0) |
| TM0 | FF88 | lfo_wave (L:16C1), at L_16DC **mask ROM** | irom:3753 | read (word) | - | "timer 0's counter: what the time happens to be [F]": the random LFO's index into the mask ROM's own code bytes. Runs all 33 |
| MD0 | FF8A | timers_init (L:2248) | main:414 | write (word) | #0074H | header: "(74H + 1) x 128 / 1.5 MHz = 9.984 ms" |
| MD0 | FF8A | engine_init (B6:81AC) | bank6:339 | write (word) | #01D3H | header: "(467 + 1) x 128 / 6 MHz = 9.984 ms" |
| TM1 | FF8C | engine_init (B6:81AC) | bank6:342 | write (word) | #2800H | header: "loaded (TM1 and MD1 = 2800H)" |
| MD1 | FF8E | engine_init (B6:81AC) | bank6:343 | write (word) | #2800H | "(2800H + 1) x 1 us = 10.241 ms" |

### Interrupt control registers (FFC0-FFE2)

| SFR | Addr | Routine | file:line | Kind | Value / bit | Comment |
|---|---|---|---|---|---|---|
| CRIC00 | FFC0 | E_0080 (no header) | eprom_low:114 | write | #47H | none (the reset value). Chip test |
| CRIC00 | FFC0 | engine_init (B6:81AC) | bank6:494 | bit clear | CRIC00.7 | "the request flag of CRF00 cleared; it stays masked (47H from reset)" |
| CRIC01 | FFC2 | E_0080 (no header) | eprom_low:115 | write | #47H | none. Chip test only |
| CRIC10 | FFC4 | E_0080 (no header) | eprom_low:116 | write | #47H | none. Chip test only |
| CRIC11 | FFC6 | E_0080 (no header) | eprom_low:117 | write | #47H | none. Chip test |
| CRIC11 | FFC6 | timers_init (L:2248) | main:420 | write | #47H | header: "its interrupt CRF11 is masked (47H)" |
| EXIC0 | FFC8 | E_0080 (no header) | eprom_low:121 | write | #47H | none. Chip test |
| EXIC0 | FFC8 | E_0080 (no header) | eprom_low:129 | bit clear | EXIC0.6 | none: *(read)* INTE0 unmasked for the chip test's handler E_0779 |
| EXIC0 | FFC8 | engine_init (B6:81AC) | bank6:338 | write | #46H | "INTE0, the LA32: still masked, level 6; and with it the level of INTE1 and INTE2" |
| EXIC0 | FFC8 | engine_init (B6:81AC) | bank6:492 | bit clear | EXIC0.7 | "the request the set-up left is dropped ..." |
| EXIC0 | FFC8 | engine_init (B6:81AC) | bank6:493 | bit clear | EXIC0.6 | "... and the LA32's interrupt unmasked: taken from engine_init_call's EI on" |
| EXIC1 | FFCA | E_0080 (no header) | eprom_low:122 | write | #47H | none. Chip test |
| EXIC1 | FFCA | E_0080 (no header) | eprom_low:130 | bit clear | EXIC1.6 | none: *(read)* INTE1 unmasked (slot E_0049 = `br !L_2009`, the firmware's ga_int) |
| EXIC1 | FFCA | ports_init (L:2263) | main:439 | write | #07H | header: "EXIC1 / EXIC2 = 07H unmask INTE1 (the gate array) and INTE2; **their level bits cannot be written**" |
| EXIC1 | FFCA | reverb_init (B4:ADD5), error way | bank4:1019 | bit clear | EXIC1.7 | "the request the word left in EXIF1 dropped: no ga_int for it"; "in the run fxrev only" |
| EXIC2 | FFCC | E_0080 (no header) | eprom_low:123 | write | #47H | none. Chip test |
| EXIC2 | FFCC | ports_init (L:2263) | main:440 | write | #07H | "INTE2 has no handler (slot L_200C erased): findings S3" (main:435) |
| TMIC0 | FFCE | E_0080 (no header) | eprom_low:118 | write | #47H | none. Chip test |
| TMIC0 | FFCE | timers_init (L:2248) | main:416 | write | #07H | header: "unmasked, level 7, and that is the level of the whole timer group, timer 1 included" |
| TMIC1 | FFD0 | lfo1_key_sync_upper (L:1610), at L_1623 **mask ROM** | irom:3585 | bit clear | TMIC1.6 | "timer 1 unmasked again (TMMK1)", under di / ei. Runs envelopes (L:1623-162B also through lfo1_key_sync_lower in pchange) |
| TMIC1 | FFD0 | lfo_restart_upper (L:164C), at L_16AF **mask ROM** | irom:3709 | bit clear | TMIC1.6 | "timer 1 unmasked [F]", under di / ei. Runs play, params, envelopes, ... (12 runs) |
| TMIC1 | FFD0 | E_0080 (no header) | eprom_low:119 | write | #47H | none. Chip test |
| TMIC1 | FFD0 | voice_update, the voice update | main:2130, 2134, 2148, 2152, 2166, 2175, 2185, 2195 | bit set | TMIC1.6 | timer 1 masked (`set1 TMIC1.6`, with interrupts disabled around it) before each call of one of the mask ROM's four LFO restart routines. main:1930: "the main code sets TMIC1.6 under DI before it calls the mask ROM's four LFO restart routines" |
| TMIC1 | FFD0 | engine_init (B6:81AC) | bank6:347 | write | #00H | header: "TMIC1 = 00H unmasks it (it has no level bits: level 7 with timer 0)" |
| TMIC2 | FFD2 | E_0080 (no header) | eprom_low:120 | write | #47H | none. Chip test only |
| SEIC | FFDA | E_0080 (no header) | eprom_low:124 | write | #47H | none. Chip test |
| SEIC | FFDA | serial_init (L:2235) | main:394 | write | #00H | header: "the three serial interrupts unmasked at level 0"; "Only SEIC has level bits" |
| SRIC | FFDC | E_0080 (no header) | eprom_low:125 | write | #47H | none. Chip test |
| SRIC | FFDC | serial_init (L:2235) | main:395 | write | #00H | "the 00H in SRIC and STIC is their mask and mode bits" |
| STIC | FFDE | E_0080 (no header) | eprom_low:126 | write | #47H | none. Chip test |
| STIC | FFDE | serial_init (L:2235) | main:396 | write | #00H | (as SRIC) |
| ADIC | FFE0 | E_0080 (no header) | eprom_low:127 | write | #47H | none. Chip test |
| ADIC | FFE0 | battery_low (L:2E92) | main:3179 | write | #47H | "A/D interrupt: request cleared, masked" |
| TBIC | FFE2 | E_0080 (no header) | eprom_low:128 | write | #47H | none. Chip test only |

Note on the mask ROM's two TMIC1 sites: `lfo1_key_sync_lower` and `lfo_restart_lower` have no `clr1` of their
own. `lfo1_key_sync_lower` "ends in its last instructions (L_1623)" (irom:3594; `br $L_1623` at irom:3608);
`lfo_restart_lower` (L:1641, irom:3620) stands directly in front of `lfo_restart_upper` and its header's Out
says "TMIC1.6 = 0" for the common tail (irom:3636). So the two `clr1 TMIC1.6` serve all four routines against the
eight `set1 TMIC1.6` of voice_update.

### SP and PSW (FFFC, FFFE; outside Table 3-3)

| SFR | Addr | Routine | file:line | Kind | Value / bit | Comment |
|---|---|---|---|---|---|---|
| SP | FFFC (word) | power_on (L:20D9) | main:120 | write (word) | #W_DFFF (DFFFH) | "the stack grows down from the top of the work RAM; a push writes below SP, so DFFFH itself is never written". The only named access of SP; no `SPL` / `SPH` anywhere |
| PSWL | FFFE | voice_start (L:0545), at L_05B0 **mask ROM** | irom:671 | read (byte) | then `and A,#08H` | "PSWL.3 is UF [M]": the user flag as a table index (upper / lower tone) |
| PSWL.2 | FFFE | parity_count (B4:AF2A) | bank4:1205 | bit test (`mov1 CY,PSWL.2`) | P/V | "P/V: 1 = an even number of ones" |
| PSWL.6 | FFFE | whole_test_uf (B4:B48F) | bank4:2110 | bit test (`mov1 CY,PSWL.6`) | Z | "Z is read as PSWL.6 [M: NEC manual, PSW]" (bank4:2104); then `mov1 UF,CY` (bank4:2111) |
| UF (PSWL.3) | FFFE | mask ROM, 33 sites | irom | bit clear 331; bit set 339; `mov1 UF,CY` 2548, 2644, 3176, 3854, 3908, 3964; `mov1 CY,UF` 469, 488, 541, 777, 793, 858, 1394, 1449, 2126, 2189, 2203, 2216; `bf` 434, 525, 665, 845, 2564, 2591, 2618, 3860, 3914, 3980; `bt` 3187, 3213, 4143 | UF | (not read per row) |
| UF (PSWL.3) | FFFE | bank 4, 15 sites | bank4 | bit clear 762; bit set 785; `mov1 UF,CY` 2111; `bt` 2237, 2665, 2805, 2893, 2937, 2961; `bf` 2610, 2690, 2750, 2830, 2918, 2986 | UF | (not read per row) |
| UF (PSWL.3) | FFFE | bank 6, 10 sites | bank6 | bit clear 49, 95, 139; bit set 72, 118, 162; `bf` 83, 129, 173; `bt` 265 | UF | (not read per row) |
| UF (PSWL.3) | FFFE | reverb_type_load (L:60D6), reverb_record_load (L:60E7), reverb_type_step (L:6131) | main:15402, 15459, 15550, 15615 | `mov1 UF,CY`; `bt`; bit set; bit set | UF | (not read per row) |

No `push PSW` / `pop PSW` operand form and no other SP access appears in a code part (grep of the five files).

### Comment-only mentions (no access)

| SFR | Where | What the comment says |
|---|---|---|
| WDM | irom:33 | "watchdog timer (nonmaskable): slot erased; WDM is never written, the watchdog does not run [F][M: 4.6.3]" |
| TBIC | irom:34 | "time base counter (TBF), priority 14: slot erased; masked (TBIC never written) [F]" - true for the firmware proper; the chip test writes 47H (eprom_low:128) |
| TMIC2 | irom:37 | "masked (TMIC2 never written) [F]" - same remark (eprom_low:120) |
| CRIC01, CRIC10 | irom:42-43 | "masked (CRIC01 / CRIC10 never written) [F]" - same remark (eprom_low:115-116) |
| CCW | irom:66-67 | "CCW.1 (TPF) would move both tables to 8000-807F [M]; CCW is never written [F]." |
| ISPR | main:1934 | "(its level is in service [M: ISPR, PDF 191 (5-10)])" - the register itself is never read |
| UDC1 | main:408-411 | "UDC1 counts fCLK / 3 up and is cleared at CR11 ... no instruction reads UDC1, CR11 or the flag [F: search of the five files; E: no access in a run but these writes]" |
| P4, P5 | irom:241, 254 | MM's effect on the pins ("P4 an input port, P5 a port: no external bus"; "P4 = AD0-7, P5 = A8-15") |
| P3 | main:419, 447-448 | "P3.0-3.3 are grounded [S]"; "no instruction of the five files reads P3 [F]" |
| ADM | main:3101, 3131 | "ADM = 93H: the converter is left running on AN1" / "ADM = 95H ... on AN2" (the value after `set1 ADM.7`) |
| SCM | main:13323 | "[E: SCM = C9H at L:568A, then tx_int]" (an emulator run) |

---

## 2. SFRs of `sfr_manual.tsv` the firmware never touches

No instruction in any of the five files names them (34 of the table's 80):

| Group | Registers |
|---|---|
| Ports | P3 (FF03), P4 (FF04), P5 (FF05), PM5 (FF25) - P4 / P5 are the bus by MM = 07H; PM3 and PMC3 are written, P3 itself never read or written |
| Real-time output port | RTPC (FF38), P0L (FF3A), P0H (FF3B) |
| Count unit, data registers | CR00 (FF08), CR01 (FF0A), CR10 (FF0C), UDC0 (FF1C), UDC1 (FF1E) - although both counters are started (UDCC0.7, UDCC1 = 81H) and CR00 is switched to capture (CRC.0) |
| Capture / PWM unit | CPT0 (FF10), CPT1 (FF12), PWM0 (FF14), PWM1 (FF16), FRCC (FF60), CPTM (FF64), PWMM (FF66) |
| System | WDM (FF42), TBM (FF46), ISPR (FF4A), CCW (FF4E) |
| Macro service control | CRMS00 (FFC1), CRMS10 (FFC5), EXMS0 (FFC9), EXMS1 (FFCB), EXMS2 (FFCD), TMMS0 (FFCF), TMMS1 (FFD1), TMMS2 (FFD3), SRMS (FFDD), STMS (FFDF), ADMS (FFE1) - no macro service anywhere: the source decodes 47H as "no macro service, no context switch" (main:3163), and the other values written (46H, 07H, 00H) differ from it only in the mask bit 6 and the level bits 2-0 |

Touched by the chip test (`eprom_low`) only, never by the firmware proper: P1 (FF01; four bit sites),
CRIC01 (FFC2), CRIC10 (FFC4), TMIC2 (FFD2), TBIC (FFE2) - the last four only as `mov xxIC,#47H`, the reset value.

Written but never read back: every register but P0 (read: `mov A,P0`, `or A,P0`, and the read half of every
`and` / `or` / `set1` / `clr1` / `not1`), P2 (bit tests only), RXB, ADCR, TM0 (one word read), and the
read-modify-write sites of TMC1, SCM.7, ADM.7, CRC.0, UDCC0.7, PM0.4, TMIC1.6, EXIC0.6 / .7, EXIC1.6 / .7, CRIC00.7.
No interrupt request flag (bit 7 of an xxIC) is ever tested by a `bt` / `bf` / `btclr`.

---

## 3. Initialisation order: reset to the main loop

Execution order as the source establishes it: `power_on`'s header (`main:98-118`: "Calls in this order:
sfr_init, delay_120 (60 ms at 1.5 MHz [E]), ram_init, power_on_cells_init, devices_init (which switches to 6 MHz in
engine_init), lcd_init, settings_load, patch_restore, L_59FA ..., power_on_keys, message_show"), `sfr_init`
(`main:373-378`: serial_init, timers_init, ports_init, then STBC), `devices_init` (`main:332-340`:
reverb_init_call, engine_init_call, chorus_init_call). Within a routine the order is the order of the lines. Reset
values in the first column of remarks are those the headers quote from the manual.

| # | file:line | Routine | Write | Remark of the source |
|---|---|---|---|---|
| 0 | - | reset | MM = 30H, PM0 = FFH, STBC = 2xH, RFM = 10H ("reset: on"), every xxIC = 47H | irom:240-242 (MM, PM0, STBC); main:122 (RFM "reset: on"); irom:26-27 ("its reset value 47H (masked)") |
| 1 | irom:254 | reset_entry (L:0351), mask ROM | MM = 07H | bus on; "until MM is written the CPU cannot read the EPROM" (irom:250); then `br !L_2000` -> `br !power_on` |
| 2 | main:120 | power_on (L:20D9) | (SP = DFFFH; not an SFR in scope) | |
| 3 | main:121 | power_on | MM = 07H | "again" |
| 4 | main:122 | power_on | RFM = 00H | refresh pulses off |
| 5 | main:391 | serial_init (L:2235) | SCM = 49H | async, 8 bits, no parity, 1 stop, RXE = 1, TXRDY = 0 |
| 6 | main:392 | serial_init | SCC = 00H | fCLK / 2 into the baud rate generator |
| 7 | main:393 | serial_init | BRG = 0CH | 31 250 baud at 1.5 MHz |
| 8 | main:394 | serial_init | SEIC = 00H | serial group: unmasked, level 0 |
| 9 | main:395 | serial_init | SRIC = 00H | |
| 10 | main:396 | serial_init | STIC = 00H | |
| 11 | main:414 | timers_init (L:2248) | MD0 = 0074H | 9.984 ms at 1.5 MHz |
| 12 | main:415 | timers_init | TMC0 = C0H | timer 0 started, fCLK / 128, interval timer |
| 13 | main:416 | timers_init | TMIC0 = 07H | unmasked, level 7 (timer group) |
| 14 | main:417 | timers_init | UDCC1 = 81H | counter 1 counting, modulo mode |
| 15 | main:418 | timers_init | CRC = 00H | reset value |
| 16 | main:419 | timers_init | CUIM = 00H | reset value |
| 17 | main:420 | timers_init | CRIC11 = 47H | masked (reset value) |
| 18 | main:421 | timers_init | CR11 = 0D40H | 6.8 ms; unused |
| 19 | main:438 | ports_init (L:2263) | INTM = 00H | falling edges (reset value) |
| 20 | main:439 | ports_init | EXIC1 = 07H | INTE1 (gate array) unmasked; level = EXIC0's |
| 21 | main:440 | ports_init | EXIC2 = 07H | INTE2 unmasked, no handler (findings S3) |
| 22 | main:441 | ports_init | P0 = 00H | "the latch first, then the mode" |
| 23 | main:442 | ports_init | PM0 = 10H | P0.4 input (/EA net), the rest outputs |
| 24 | main:443 | ports_init | PM1 = 60H | P1 latches not written |
| 25 | main:444 | ports_init | P0 = 08H | P0.3 = INCK high |
| 26 | main:445 | ports_init | PM2 = CFH | |
| 27 | main:446 | ports_init | PMC2 = FFH | TxD, RxD, /SCK, /CTS |
| 28 | main:447 | ports_init | PMC3 = 0FH | reset value |
| 29 | main:448 | ports_init | PM3 = 40H | |
| 30 | main:377 | sfr_init (L:2227) | STBC = 20H | 1.5 MHz, "the value reset left" |
| - | main:124-126 | power_on | (delay_120: 60 ms; ram_init; power_on_cells_init) | no SFR access found in them |
| 31 | main:2020-2021 | reverb_init_call (L:27F3) | P0 and 1FH, or 20H | bank 4 |
| 32 | bank4:974 | reverb_init (B4:ADD5) | P0.3 = 0 | INCK low; `di` since bank4:956 |
| - | bank4:996 | reverb_init | (read: wait while P2.2 = 1) | "No limit [F]" |
| 33 | bank4:1006 | reverb_init | P0.3 = 1 | "3.1 ms after it fell" (error way instead: bank4:1018 P0.3 = 1, bank4:1019 EXIC1.7 = 0) |
| 34 | bank4:1097 | reverb_update (B4:AE7A) | P0.3 = 1 | "it is anyway"; interrupts are enabled inside reverb_update (bank4:921) |
| 35 | main:2023 | reverb_init_call | P0 and 1FH | bank 0 |
| 36 | main:1987-1988 | engine_init_call (L:27CF) | P0 and 1FH, or A0H | bank 6; `di` at main:1984 |
| 37 | bank6:330 | engine_init (B6:81AC) | STBC = 00H | 6 MHz, "184.7 ms after reset"; six `nop` |
| 38 | bank6:337 | engine_init | BRG = 30H | 31 250 baud at 6 MHz |
| 39 | bank6:338 | engine_init | EXIC0 = 46H | LA32 masked, level 6 (also INTE1 / INTE2's level) |
| 40 | bank6:339 | engine_init | MD0 = 01D3H | 9.984 ms at 6 MHz |
| 41 | bank6:340 | engine_init | CR11 = 4E20H | unused |
| 42 | bank6:341 | engine_init | TMC1 and 7FH | timer 1 stopped |
| 43 | bank6:342 | engine_init | TM1 = 2800H | |
| 44 | bank6:343 | engine_init | MD1 = 2800H | 10.241 ms on fCLK / 6 |
| 45 | bank6:344 | engine_init | CRC.0 = 1 | CR00 capture mode; unused |
| 46 | bank6:345 | engine_init | UDCC0.7 = 1 | counter 0 started; unused |
| 47 | bank6:346 | engine_init | TMC1 or 80H | timer 1 started |
| 48 | bank6:347 | engine_init | TMIC1 = 00H | timer 1 unmasked |
| - | bank6:348-491 | engine_init | (RAM, the LA32's registers) | |
| 49 | bank6:492 | engine_init | EXIC0.7 = 0 | request dropped |
| 50 | bank6:493 | engine_init | EXIC0.6 = 0 | LA32 interrupt unmasked |
| 51 | bank6:494 | engine_init | CRIC00.7 = 0 | flag cleared, stays masked |
| - | bank6:505 | engine_init | (read P2.1) | result for `syn_chip_error` |
| 52 | main:1990 | engine_init_call | P0 and 1FH | bank 0; then `ei` (main:1991): "the first moment an interrupt can arrive after reset" (main:1979) |
| 53 | main:2004-2007 | chorus_init_call (L:27E6) | P0 and 1FH, or 20H; ...; and 1FH | bank 4 and back; `di` again at main:339 |
| - | main:128 | lcd_init | - | no SFR access found in it |
| 54 | main:5446-5447 | settings_load -> L_38D5 | P0 and 1FH, P0.6 = 1 | "L_38D5 (select bank 1)" (main:714); "P0 (bank 1 = tone RAM high, left selected)" (main:713) |
| 55 | main:3120, 3179-3183 | patch_restore -> patch_select -> ... patch_load (L:2565) -> battery_check_int / battery_low | ADM = 13H; ADIC = 47H; read ADCR; ADM.7 = 1; delay_1; read ADCR | "patch_load for a patch of the internal memory (so at power-on and at every patch change)" (main:3111); "at power-on, where patch_restore calls it with interrupts still off" (main:3116) |
| - | main:1249 | patch_load | further P0 bank changes (L_38EB, L_3916, L_38D5, patch_fetch = L:4191) | header only ("Calls"); order inside patch_load not followed here |
| 56 | main:135 | power_on | `ei` | "interrupts on: timer 0 (10 ms), timer 1, the LA32, the gate array and MIDI are all unmasked by now" |
| - | main:138 | power_on | `br !main_loop` | "From reset to the first pass of the loop 303 ms [E]" (main:117) |

`main:117-118` points to `docs/firmware.md`, "Power-on" for "the sequence with every SFR write"; that table
(docs/firmware.md:293-322) has the same order with emulator times (SCM at 87 us, ports at 327 us, STBC = 20H at
423 us, STBC = 00H at 184.68 ms, EXIC0 unmasked at 192.22 ms, first `ei` at 192.3 ms, final `ei` at 297.14 ms).
Not established by the source lines read here: the exact P0 sequence inside `settings_load` / `patch_load`
(steps 54-55 are from headers), and whether `power_on_cells_init` / `L_59FA` / `power_on_keys` touch P0 through helpers (none
of them holds an SFR operand itself).

If the chip test is entered (`power_on_keys` -> `chip_test_enter`, main:244-251): `di`, P0.4 = 0, PM0.4 = 0,
four `mulu`, `br !E_0080`; there (eprom_low:106-144): fifteen `mov xxIC,#47H` in the order CRIC00, CRIC01,
CRIC10, CRIC11, TMIC0, TMIC1, TMIC2, EXIC0, EXIC1, EXIC2, SEIC, SRIC, STIC, ADIC, TBIC; EXIC0.6 = 0; EXIC1.6 = 0;
`ei`; later P0 and 18H, or 20H. The chip test writes no MM, STBC, TMCx, SCM or port mode register: it runs on
what the firmware left (6 MHz, timers running but masked, serial interface on but masked). Its exits go to
L_2000 = `power_on` (eprom_low:47-99; main:108), which is why `sfr_init` writes STBC = 20H "all the same (a
restart from the chip test arrives with 00H)" (main:377).

---

## 4. Specific points, with the source's lines

### (a) P2.1 and P2.2 read as port bits

Four sites, all bit tests; no instruction reads P2 as a byte.

- `irom:1801-1804` (la32_int, L:0BAA, mask ROM):
  ```
  la32_int:
  	sel	RB3	; the handler's own registers [M: 3.2.2]
  	divux	RP0	; a delay: the quotient is not used (see Notes) [F]
  	bf	P2.1,$L_0BB3	; P2.1 = the LA32's /INT, low while it requests [S: hardware.md]
  	reti	; no request any more: a write since the edge dropped it [F]; taken in the coverage runs [E]
  ```
  Header, `irom:1791-1794`: "The two `divux RP0` (L:0BAC, L:0C92) compute nothing that is used. DIVUX is the
  CPU's longest instruction [M: Table 5-1, "max. 50 (DIVUX instruction)"]: a delay before P2.1 is read and before
  one of the RETIs [F]; what it must cover [O: the LA32's /INT timing is not measured ...]".
- `bank6:505` (engine_init, end): `bt P2.1,$B6_8338 ; /INT high: A = 00H, good. Low: the chip asks for service
  although every ramp holds: A = FFH -> "Syn Chip Err"`. Header `bank6:303`: "In no run [F only]: B6:8336 (the
  result FFH: the LA32 model's /INT is high at that moment)".
- `eprom_low:671-676` (E_0779, the chip test's INTE0 handler; no comments):
  ```
  E_0779:
  	sel	RB3
  	mulu	R0
  	mulu	R0
  	bf	P2.1,$E_0784
  	reti
  ```
- `bank4:995-996` (reverb_init): `B4_AE2B: bt P2.2,$B4_AE2B ; the INTE1 pin = the gate array's INT2, as a port
  bit [M: NEC manual PDF 46]: wait for low. No limit [F]`. Header `bank4:935-936`: "**the wait for P2.2 low
  without a limit** (the pin is the gate array's INT2; interrupts are off, so the edge only sets EXIF1)".
  Also `main:1618` (ga_int): "the interrupt (vector 0006): the falling edge of P2.2 [M: INTM = 00H]".

So P2.1 (INTE0 pin) is read while INTE0 is in service or masked, and P2.2 (INTE1 pin) is polled under `di` with
EXIC1 unmasked: the pin level is read through P2 while the same pin's edge sets the request flag.

### (b) MIDI

Set-up, `main.asm:390-397`:
```
serial_init:
	mov	SCM,#49H	; bit 0 = 1 asynchronous; CL (3) = 1 eight bits; PEN (5) = 0 no parity; SL (2) = 0 one stop bit; RXE (6) = 1 reception on; TXRDY (7) = 0: the transmitter is switched on per byte by the sender and tx_int [M: Figure 4-47, PDF 151 (4-72)]
	mov	SCC,#00H	; PRS = 0: fCLK / 2 into the baud rate generator [M: Figure 4-49, PDF 153 (4-74)]
	mov	BRG,#0CH	; B x G = 10^6 x fCLK / 2^(n+2): 1 500 000 / (4 x 12) = 31 250 [M: PDF 154 (4-75)]
	mov	SEIC,#00H
	mov	SRIC,#00H
	mov	STIC,#00H
```
`main:387-389`: "Level 0 is the highest: MIDI interrupts everything, also la32_int and timer1_int where they
have enabled interrupts [M: 5.1.1, PDF 188 (5-7)]. Only SEIC has level bits; the 00H in SRIC and STIC is their
mask and mode bits". Pins: `main:445-446` (PM2 = CFH, PMC2 = FFH: "P2.4 = TxD, P2.5 = RxD, P2.6 = /SCK, P2.7 =
/CTS ...: MIDI out and in [S]; /CTS must be low for the transmitter [M: Figure 4-47] (pull-up / ground on the
board [S][O])"). Second baud value: `bank6:337` `mov BRG,#30H`; `bank6:305-308`: "between the STBC write
and the two stores, about 20 us, a MIDI byte would be sampled at four times the rate: nothing guards that [F]".
Vector slots: `main:60` `br !rx_error_int ; vector 0022, serial reception error (SEF)`, `main:63`
`br !rx_int ; vector 0024 ... (SRF)`, `main:66` `br !tx_int ; vector 0026 ... (STF)`.

**Transmit.** The only write to TXB and the only clear of SCM.7, `main.asm:1829-1842`:
```
tx_int:
	sel	RB4
	clr1	SCM.7
	mov	A,tx_rd
	cmp	A,tx_wr
	bz	$L_276D
	mov	A,tx_ring[A]
	mov	TXB,A
	inc	tx_rd
	set1	SCM.7

L_276D:
	ei
	reti
```
Header `main:1821-1828`: "SCM.7 is TXRDY, "transmission enable" [M: Figure 4-47]: cleared first and set only
behind a byte, so the handler's own write to TXB is what starts the next frame, and an empty ring ends the
chain. The sender (tx_msg, tx_bytes, tx_byte) stores its bytes, advances tx_wr with one instruction and then
sets SCM.7: with the chain at rest that requests this interrupt [M: PDF 158 (4-79), method (i)], with the chain
running it changes nothing. Clearing SCM.7 here while a frame is being sent does not cut it: "the entire frame
of the data being transmitted is transmitted" [M: PDF 159 (4-80)]. ... Level 0."

The four senders (main code), each ending in `set1 SCM.7`:
- `main:13343` (tx_msg): `set1 SCM.7 ; TXRDY: with the chain at rest this requests STF and tx_int takes the
  first byte [M: PDF 158]`; header `main:13320-13324`: ""By setting the transmission enable state when the
  transmit buffer (TxB) is empty, a transmission completion interrupt request is generated and send data is
  written into the transmit buffer in the interrupt service" [M: PDF 158 (4-79)]: tx_int takes the first byte; if
  the chain is running the instruction changes nothing [E: SCM = C9H at L:568A, then tx_int]".
- `main:13373` (tx_msg_txch), `main:13474` (tx_bytes), `main:13495` (tx_byte): `set1 SCM.7`, no line
  comment.

STIC is written twice in all: 00H in serial_init (`main:396`) and 47H in the chip test (`eprom_low:126`).
The firmware never touches STIC's request flag by hand and never tests it: the transmit path relies entirely on
"set TXRDY with TxB empty -> STF request". The main code's `set1 SCM.7` and the handler's `clr1 SCM.7` /
`set1 SCM.7` are bit operations on the same register at different interrupt levels (main code vs. level 0).

**Receive.** The only read of RXB, `main.asm:10284-10288`:
```
rx_int:
	sel	RB4
	mov	sensing_timer,#00H	; a byte: the 0.43 s of tick_sensing start again
	mov	A,RXB
	btclr	IR_FE31.0,$L_4BB3
```
(`L_4BB3: mov R1,#0FEH`, `main:10303-10304`: after an error the mark FEH goes into the ring instead of the byte;
header `main:10266`.) Header `main:10278`: "Level 0: nothing interrupts it, and it interrupts every handler
that has enabled interrupts."

The error handler, `main.asm:10257-10260`, touches no SFR at all:
```
rx_error_int:
	set1	IR_FE31.0
	ei
	reti
```
Header `main:10253-10256`: "Parity is off (serial_init), so the errors are framing and overrun [M: 4.4]. No
register bank is selected: the handler uses no register. SEF has a higher default priority than SRF (10 before
11 [M: Table 5-2]): with both pending the flag is set before the byte is read [F]." So the firmware never reads
an error status bit (no byte read and no bit test of SCM or SCC anywhere) and does not read RXB in the error handler: it relies on an
SRF interrupt following the SEF one for the same byte.

SEIC and SRIC: written 00H in serial_init (`main:394-395`) and 47H in the chip test (`eprom_low:124-125`);
nothing else.

### (c) A/D converter

`main:3119-3121` `battery_check_int: mov ADM,#13H ; select AN1, conversion stopped`, then `call !battery_low`.
`main:3143-3145` `battery_check_card: mov ADM,#15H ; select AN2, conversion stopped`, then the same call.
`main.asm:3178-3185`:
```
battery_low:
	mov	ADIC,#47H	; A/D interrupt: request cleared, masked
	mov	A,ADCR	; read and dropped
	set1	ADM.7	; CS = 1: start
	call	!delay_1	; 125 us: six conversions of 20 us
	mov	A,ADCR
	cmp	A,#84H	; CY = below 132
	ret
```
- Mode: `main:3108-3109`: "ADM = 13H = 0001 0011B: CS = 0 (a running conversion is stopped), TRG = 0 (no
  external trigger), FR = 1, ANI1 ANI0 = 01 and MS = 1: select mode, input AN1 [M: Figure 4-58, PDF 168 (4-89)]";
  `main:3137`: "ADM = 15H ...: as 13H with ANI1 ANI0 = 10: input AN2". Left at 93H / 95H (`main:3101,
  3131`: "the converter is left running").
- The delay between start and read, `main:3165-3170`: "The converter is polled by time, not by its request:
  from `set1 ADM.7` to the read are 137.6 us [E: run boot, --watch FF68-FF6A]. FR = 1 makes a conversion 120
  states = 20 us at 6 MHz, so the value read is that of the sixth conversion since the start [M: PDF 167 (4-88):
  "FR = 1: Conversion speed = 120 / fCLK (us)"; PDF 169: in select mode "conversion operation of the same analog
  input is started again"]. The manual asks for FR = 0 above 4 MHz (180 states, 30 us; sampling 36 states instead
  of 24: PDF 168, PDF 476): findings O22."
- ADIC, `main:3163-3164`: "ADIC = 47H = 0100 0111B: request flag ADF cleared, ADMK = 1 masked, no macro
  service, no context switch, level 7: the register's reset value"; `main:3170-3174`: "CS is never cleared
  again, so from the first check on the converter runs for ever and sets ADF 50 000 times a second, masked:
  findings O23. The read of ADCR in front of the start has no use for its value, and the write of ADIC changes
  nothing but ADF, which nothing reads [O: why either is there; the same sequence would be needed if the request
  were polled]." (In fact CS is cleared at the next check by `mov ADM,#13H` / `#15H` and set again 3 instructions
  later; "never cleared again" holds between checks.)
- Vector: `irom:48`: "A/D converter (ADF), priority 13: slot erased; masked (ADIC = 47H at L:2E92: the
  converter is polled)".
- When: `main:3111-3113` (patch_load, i.e. power-on and every patch change, and around memory writes); at
  power-on fCLK is already 6 MHz (header In: "fCLK = 6 MHz").

### (d) The two timers

Timer 0, `main.asm:413-416`:
```
timers_init:
	movw	MD0,#0074H
	mov	TMC0,#0C0H	; TS = 1 start, TCLK = 1: fCLK / 128, MOD = 0: interval timer
	mov	TMIC0,#07H
```
`main:406-408`: "Timer 0: interval timer on fCLK / 128, started; period (74H + 1) x 128 / 1.5 MHz = 9.984 ms
[M: Figure 4-38, PDF 131 (4-52)] [D: hardware.md, 100 Hz measured]. TMIC0 = 07H: unmasked, level 7, and that is
the level of the whole timer group, timer 1 included [M: PDF 188]." Second value, `bank6:339`
`movw MD0,#01D3H`; `bank6:305`: "MD0 = 01D3H keeps the tick at (467 + 1) x 128 / 6 MHz = 9.984 ms". MD0 is
rewritten while timer 0 runs (TMC0 is written once only). TM0 is never written; it is read once, in the mask ROM
(`irom:3753` `movw AX,TM0 ; timer 0's counter: what the time happens to be [F]`; `irom:3732`: "TM0 counts
within 0 ... 01D3H [D: hardware.md, MD0]") - a word read of a running down counter from the timer 1 handler's
call chain (lfo_tick), as a random number.

Timer 1, `bank6.asm:341-347`:
```
	and	TMC1,#7FH
	movw	TM1,#2800H
	movw	MD1,#2800H
	set1	CRC.0	; ...
	set1	UDCC0.7	; ...
	or	TMC1,#80H
	mov	TMIC1,#00H
```
`bank6:309-311`: "Timer 1 is stopped, loaded (TM1 and MD1 = 2800H) and started on fCLK / 6: (2800H + 1) x 1
us = 10.241 ms [M: Figure 4-39, PDF 132 (4-53)] [E: --mark, median 10 241.0 us]. TMIC1 = 00H unmasks it (it has
no level bits: level 7 with timer 0)." TMC1 is never written as a whole: its value is the reset 00H with bit 7
set (80H).

Handlers: `main:34` `L_2015: br !tick_int ; vector 000E, timer unit (TMF0): the 10 ms tick`;
`main:37` `L_2018: br !timer1_int ; vector 0010, timer unit (TMF1)`; `main:39-41`: "slot of vector 0012
(timer unit (TMF2)) in the EPROM: erased, no handler"; `irom:37`: "TMF2 ...: slot erased; masked (TMIC2 never
written)".
- TMF0 -> `tick_int` (`main:1668-1680`): "timer 0, every 9.984 ms: eight software timers of the EPROM";
  "In the interrupt (vector 000E): TM0 has counted down from MD0 [M: 4.3.4]" (main:1644); "Level 7, the lowest in
  use ... Interrupts stay off for its whole length but the last boundary (`ei` directly in front of `reti`)"
  (main:1659-1661).
- TMF1 -> `timer1_int` (`main:1940-1966`): "timer 1, every 10.241 ms: the sound engine's clock (portamento,
  pitch envelopes, LFOs)"; "TM1 has counted down from MD1 = 2800H on fCLK / 6" (main:1918); "Level 7 as tick_int
  (TMIC1 has no level bits; timers_init). It enables interrupts at once ... tick_int (same level) does not
  [interrupt it]" (main:1926-1928).
- TMIC2 (the flag TMF2): not used; which hardware event sets TMF2 the source does not say.

TMIC1's mask bit as a lock, `main:1930-1934`: "the main code sets TMIC1.6 under DI before it calls the mask
ROM's four LFO restart routines, which write lfo_phase and the cells of lfo_tick; this handler never runs inside
them, and a tick that falls there is served when they clear the mask." Set: eight sites of the form
(`main.asm:2129-2132`)
```
	di
	set1	TMIC1.6
	ei
	call	!lfo_restart_upper
```
at main:2130, 2134, 2148, 2152, 2166, 2175, 2185, 2195. Clear, in the mask ROM (`irom.asm:3584-3587`):
```
	di
	clr1	TMIC1.6	; timer 1 unmasked again (TMMK1) [M: manual 5.1.1][F]
	ei
	ret
```
and `irom:3708-3711` (`clr1 TMIC1.6 ; timer 1 unmasked [F]`). `irom:3571-3573`: "a tick that fell into the
routine is taken afterwards (the request flag stays set [M: manual 5.1.1]). The mask bit is changed under `di`".

### (e) Every write to P0 and PM0, and what the bits mean

Bit meanings as the source gives them:

| Bit | Meaning | Where said |
|---|---|---|
| P0.7, P0.6, P0.5 | bank of the window 8000-BFFF: 00H tone RAM low, 40H tone RAM high, 80H / C0H card, 20H EPROM bank 4, A0H EPROM bank 6 (no immediate ever makes 60H or E0H) | d550:95; d550.inc:507-521; main:713, 2002, 15386-15388; bank4:1; bank6:1 |
| P0.4 | the /EA net: input in normal operation (R40 pulls it high), driven low as an output for the chip test | main:233-236, 442; eprom_low:1, 7 |
| P0.3 | the reverb chip's INCK (pin 22): high, low only around the configuration word | main:444; bank4:932-934, 974, 1006 |
| P0.2 | the MIDI LED; also read back by nothing (only set / cleared / toggled) | main:1899-1900, 12543 |
| P0.1 | flag "mono mode with omni off", read back; "also the MONO LED" | main:10671, 10746, 11325-11327 |
| P0.0 | flag "chase on", read back ("the output latch is read back as the flag; it also drives one of the three LEDs [S: "CHASE"; which bit drives which LED was not read from the schematic]") | main:1846-1847 |

Byte writes (`mov`):

| file:line | Routine | Instruction | Meaning |
|---|---|---|---|
| main:441 | ports_init | `mov P0,#00H` | latch before mode: bank 0, INCK 0, LEDs 0 |
| main:444 | ports_init | `mov P0,#08H` | INCK = 1 (PM0 = 10H is written between the two) |
| main:2051 | L_280D / L_2825 | `mov P0,A` | A = (P0 and 1FH) or 40H / C0H: tone RAM high or card, by `IR_FE10`; under di |
| main:2062 | L_2832 | `mov P0,A` | A = (P0 and 1FH) or `W_CDB2`: the saved bank bits back; under di |

Byte read-modify-writes (`and` / `or`):

| file:line | Routine | Instruction(s) | Bank selected |
|---|---|---|---|
| eprom_low:143-144 | E_0080 (chip test) | `and P0,#18H` / `or P0,#20H` | 4; LED bits cleared too |
| eprom_low:445-446 | E_0467 | `and P0,#1FH` / `or P0,#80H` | 2 (card) |
| eprom_low:493-494 | E_055A | `and P0,#1FH` / `or P0,#0C0H` | 3 (card) |
| eprom_low:499-500 | E_055A | `and P0,#1FH` / `or P0,#80H` | 2 |
| eprom_low:543-544, 575-576, 601-602 | E_0617, E_06E1, E_0713 | `and P0,#1FH` / `or P0,#20H` | 4 |
| main:1987-1988, 1990 | engine_init_call | `and #1FH` / `or #0A0H` ... `and #1FH` | 6, then 0 |
| main:2004-2005, 2007 | chorus_init_call | `and #1FH` / `or #20H` ... `and #1FH` | 4, then 0 |
| main:2020-2021, 2023 | reverb_init_call | the same | 4, then 0 |
| main:2027-2028, 2030 | L_2800 | the same | 4, then 0 |
| main:2049, 2060 | L_2825, L_2832 | `and P0,#1FH` (then `or A,P0` / `mov P0,A`) | bank 0 for two instructions, under di |
| main:2098-2099, 2211 | voice_update ... L_294B | `and #1FH` / `or #0A0H` ... `and #1FH` | 6, then 0 |
| main:5393, 5414 | L_3888, L_38A9 | `and P0,#9FH` | P0.6 = P0.5 = 0, P0.7 kept: low half of tone RAM or card |
| main:5442 | L_38D1 | `and P0,#1FH` | 0 |
| main:5446 | L_38D5 | `and P0,#1FH` (+ `set1 P0.6`) | 1 |
| main:5451 | L_38DB | `and P0,#1FH` (+ `set1 P0.7`) | 2 |
| main:5456 | L_38E1 | `or P0,#0C0H` (+ `clr1 P0.5`) | 3 |
| main:5461 | L_38E7 | `or P0,#0A0H` | 6 (from bank 0) |
| main:5578-5579, 5581-5582 | L_39DE | `and P0,#1FH` / `or P0,RB0_R5`; `and P0,#1FH` / `or P0,RB0_R4` | from registers, twice per byte copied |
| main:6713 | show_pcm (L:3EF2) | `or P0,#0A0H` | 6 |

Every bank change outside `di` goes through an intermediate state (bank 0 between the `and` and the `or`, or one
bit at a time). The chip test and L_280D / L_2832 wrap theirs in `di` / `ei`; the others do not. Whether a
handler can read the window in that gap (the mask ROM does read bank 6: "L:04B3 (bank 6 selected: L:287E)",
d550:162) the lines read here do not say: open.

Bit writes (`set1`, `clr1`, `not1`, `mov1`):

| Bit | Set | Cleared | Toggled / written from CY |
|---|---|---|---|
| P0.7 | main:5303, 5430, 5452 | main:5336, 5432, 7754 | `not1`: main:5405, 5407; `mov1 P0.7,CY`: main:7363, 7400 |
| P0.6 | main:5280, 5397, 5419, 5447, 7796, 7850, 7860 | main:5275, 7791, 7845, 7855 | - |
| P0.5 | - | main:5457, 7792 | - |
| P0.4 | - | main:245 (chip_test_enter) | - |
| P0.3 | bank4:1006, 1018, 1097 | bank4:974 | - |
| P0.2 | main:12553 (midi_led_on) | main:1911 (midi_led_off) | `not1`: main:7696 |
| P0.1 | main:11348, 11444, 13838 | main:11298, 11414, 13840, 14111 | `not1`: main:7702 |
| P0.0 | - (only by `not1`) | main:7495, 7521 | `not1`: main:7502, 7539, 7564, 7690 |

Since P0.4 is an input in normal operation, every one of these read-modify-write instructions reads the P0.4
position too and writes it back into the latch. `main:233-236` relies on the latch being 0 there ("ports_init
left P0.4 an input with its latch at 0 (P0 = 08H, PM0 = 10H); `clr1 P0.4` writes the latch again"): what a
read-modify-write of P0 reads for an input bit (pin, held high by R40, or latch) decides whether the latch of
P0.4 is still 0 by then; with the explicit `clr1 P0.4` in front of `clr1 PM0.4` it does not matter for the chip
test entry. In the chip test the bit is an output at 0 and `and P0,#18H` / `and P0,#1FH` keep it.

PM0, all writes:

| file:line | Routine | Instruction | Meaning |
|---|---|---|---|
| main:442 | ports_init | `mov PM0,#10H` | "P0.4 input (it is the /EA net: R40 holds it high [S]), the other seven outputs [M: Figure 4-5, PDF 86 (4-7): 0 = output]" |
| main:246 | chip_test_enter | `clr1 PM0.4` | "makes the pin an output: /EA goes low and the CPU reads 0000-1FFF from the EPROM instead of the mask ROM [M: 2.1.10, PDF 52]" |

`eprom_low:7`: "a reset makes P0.4 an input (PM0 = FFH), /EA is high and the mask ROM's vector is read". The
chip test never sets PM0.4 again: it leaves through `br !L_2000` with /EA still low (eprom_low:47 ff.), and
`ports_init` then writes PM0 = 10H - at that moment the CPU is executing from the EPROM at 22xx, which /EA does
not move (main:237-238).

### (f) Every write to STBC, MM, RFM, INTM, CCW

| SFR | file:line | Instruction and comment |
|---|---|---|
| STBC | main:377 (sfr_init) | `mov STBC,#20H ; CK1 = 1: fCLK = fXX / 8 = 1.5 MHz, the value reset left [M: Figure 6-1, PDF 211 (6-2)]; written all the same (a restart from the chip test arrives with 00H). 6 MHz comes at B6:81AC` |
| STBC | bank6:330 (engine_init) | `mov STBC,#00H ; CK1 = CK0 = 0: fCLK = fXX / 2 = 6 MHz [M: Figure 6-1, PDF 211 (6-2)]; 184.7 ms after reset [E: run boot, --watch FF00-FFFF]`, followed by six `nop` (bank6:331: "chapter 6 of the manual asks for no wait behind a change of the clock [M: PDF 210 / 211]; why they are here [O]") |
| MM | irom:254 (reset_entry, mask ROM) | `mov MM,#07H ; MM2-0 = 111: P4 = AD0-7, P5 = A8-15, "expansion mode, 56K bytes"; PW1-0 = 00: no wait in an external cycle [M: Figure 8-2]` |
| MM | main:121 (power_on) | `mov MM,#07H ; again (reset_entry L:0351 wrote it): 56 K expansion, no wait cycle [M: Figure 4-6, PDF 87 (4-8)]. Needed on no path that reaches this place [F]; why it is here [O]` |
| RFM | main:122 (power_on) | `mov RFM,#00H ; refresh pulses off (reset: on) [M: Figure 8-8, PDF 238 (8-14): "disable the refresh function during program initialization"]; the board has no pseudo-static RAM [S]` |
| INTM | main:438 (ports_init) | `mov INTM,#00H`; header main:432: "INTM = 00H: NMI, INTE0, INTE1, INTE2 on the falling edge [M: Figure 4-65, PDF 179 (4-100)] (the reset value)" |
| CCW | - | never written, never read. irom:66-67: "CCW.1 (TPF) would move both tables to 8000-807F [M]; CCW is never written [F]." |

STBC is only ever written with the STP and HLT bits 0: **the firmware never enters HALT or STOP** (no `mov
STBC,#..` with bit 0 or 1 set, no bit operation on STBC). Both writes use the plain `mov sfr,#byte` form as far
as the mnemonic shows; whether the assembler emits the manual's special STBC write instruction is not visible in
the source text. The two MM writes are the same case.

### (g) TBM / TBIC, WDM, UDCx / CRxx / CRICxx, PWM, RTPC, CPTM / FRCC

- **TBM**: no access. **TBIC**: one write, chip test only: `eprom_low:128` `mov TBIC,#47H` (no comment; the
  reset value). `irom:34`: "time base counter (TBF), priority 14: slot erased; masked (TBIC never written) [F]";
  `main:29-31`: "slot of vector 000C (time base counter (TBF)) in the EPROM: erased, no handler [F]". The time
  base counter is never configured; whatever it does at TBM = 00H after reset stays masked.
- **WDM**: no access. `irom:33`: "watchdog timer (nonmaskable): slot erased; WDM is never written, the watchdog
  does not run [F][M: 4.6.3]".
- **Count unit** (all writes; nothing is read):
  - `main:417` `mov UDCC1,#81H` - "UDC1 counts fCLK / 3 up and is cleared at CR11 (UDCC1 = 81H: count, modulo
    mode [M: Figure 4-13, PDF 100 (4-21)]), 3393 counts = 6.8 ms here and 20 001 counts = 10.0 ms after
    engine_init; its interrupt CRF11 is masked (47H) and no instruction reads UDC1, CR11 or the flag [F: search of
    the five files; E: no access in a run but these writes]: docs/firmware-findings.md, O18." (main:408-412)
  - `main:418` `mov CRC,#00H ; all four capture / compare registers in compare mode: the reset value [M: Figure
    4-14, PDF 103 (4-24)]`
  - `main:419` `mov CUIM,#00H ; the counter inputs are plain port pins: the reset value [M: Figure 4-15, PDF 105
    (4-26)]; P3.0-3.3 are grounded [S]`
  - `main:420` `mov CRIC11,#47H`
  - `main:421` `movw CR11,#0D40H`
  - `bank6:340` `movw CR11,#4E20H ; counter 1's compare value for 6 MHz: 20 001 counts of fCLK / 3 = 10.0 ms.
    Nothing uses the counter (findings O18)` - written while counter 1 runs.
  - `bank6:344` `set1 CRC.0 ; CR00 to capture mode: it would take UDC0 at a rising edge of the CLR0 pin [M:
    Figure 4-14, PDF 103 (4-24)]; nothing reads CR00 [F]`
  - `bank6:345` `set1 UDCC0.7 ; counter 0 started (up, fCLK / 3, free running); nothing reads UDC0 [F]: O18`
  - `bank6:494` `clr1 CRIC00.7 ; the request flag of CRF00 cleared; it stays masked (47H from reset)`
  - chip test: `eprom_low:114-117` `mov CRIC00,#47H` / `CRIC01` / `CRIC10` / `CRIC11`.
  - UDC0, UDC1, CR00, CR01, CR10: no access. So in the running instrument: counter 1 runs in modulo mode against
    CR11 = 4E20H and sets CRF11 every 10.0 ms (masked); counter 0 runs free from 6 MHz / 3 with CR00 in capture
    mode on the CLR0 pin (grounded by main:419's "[S]", if CLR0 is one of P3.0-3.3) and CR01 undefined in compare
    mode; CRF00 / CRF01 / CRF10 stay masked. All of this is dead as far as the code goes, but it is live hardware
    state a clone would show on the request flags.
- **PWM0, PWM1, PWMM**: no access. **RTPC, P0L, P0H**: no access (P0 is used as a plain port only; RTPC keeps its
  reset value 08H). **CPTM, FRCC, CPT0, CPT1**: no access.
- **Macro service** (xxMS registers): no access, and no xxIC is ever written with the macro service bit set.
- **ISPR**: never read (only named in the comment main:1934).

---

## 5. Things worth a second look (mine, not the source's)

1. The mask ROM touches only four SFRs of Table 3-3 in five instructions (besides the PSW: `mov A,PSWL` and 33
   UF sites, section 1 "SP and PSW"): MM (reset), P2.1 (la32_int), TMIC1.6 (two `clr1`),
   TM0 (one word read used as a random number). Everything else - including the whole peripheral set-up - is
   EPROM code.
2. The firmware depends on three specific behaviours of the chip's peripherals that a clone must have exactly:
   (i) setting SCM.7 (TXRDY) with TxB empty raises STF, and clearing it mid-frame does not cut the frame;
   (ii) a reception error raises SEF *and* SRF for the same byte, SEF first (the error handler reads nothing);
   (iii) a masked timer request (TMIC1.6 = 1) stays pending and is taken when the mask is cleared.
3. EXIC1 / EXIC2 are written 07H and "their level bits cannot be written" (main:433): the group level comes from
   EXIC0 (46H). Same for TMIC1 (level from TMIC0) and SRIC / STIC (level from SEIC). The firmware's values are
   consistent with this, so it cannot show whether the level bits of the non-leading registers read back.
4. INTE2 is unmasked (EXIC2 = 07H) with an erased handler slot; NMI's slot is erased too. Both pins must never
   fall (findings S3 in the source's words).
5. The A/D converter is started with FR = 1 at 6 MHz (outside the manual's range, findings O22), left running
   for ever in select mode (ADM = 93H / 95H), and polled by a fixed 137.6 us delay; ADF is cleared by writing
   ADIC = 47H but never read.
6. Both up/down counters run from power-on with nothing reading them; CR00 is in capture mode. The chip test and
   the firmware together write every xxIC register of the table at least once, but TBIC, TMIC2, CRIC01, CRIC10
   only with the reset value 47H in the chip test.
7. P0's output latch doubles as RAM: P0.0 (chase) and P0.1 (mono) are read back by 20 bit tests in the main code
   and in tick_int (main:1857), and P0.7 once (main:5220); `mov A,P0` (main:2036) reads the bank bits back. A
   clone must return the latch (or the pin, equal for outputs) for these, and must define what bit 4 reads while
   it is an input.
8. MD0 and CR11 are rewritten while their counters run (the clock switch); BRG likewise while the receiver is on.
9. The chip test enters with `clr1 PM0.4` driving /EA low under program control and returns into `power_on`
   without a reset, with /EA still low until `mov PM0,#10H` (main:442) releases it. It runs at whatever STBC the
   firmware left (00H = 6 MHz) and never writes MM.
