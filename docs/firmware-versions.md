<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# Firmware versions: D-550 v1.01 against v1.02

What changed between the two dumped D-550 EPROMs, at routine level. v1.02 is the version the commented source
assembles to (generated from your own images and the annotation `fw/ann` by `model/tools/fwann.py generate`); v1.01
gets no commented source of its own: it is described here by its differences. The tool is `model/tools/fwver.py`, the check `make check-fw-versions` (the table below between the
marks must equal the tool's output; the tool's planted faults must each be found).

(`make` targets named here that this repository does not have: `docs/firmware.md`, "How to read this document".)

| Image | File (your own dumps; not in this repository) | CRC32 | Version text (L:7FB0) |
|---|---|---|---|
| v1.01 | `D550-V1.01.bin` | `c267019f` | "D-550   Ver 1.01", "… 20G7 D.000/0.9" |
| v1.02 | `D550-V1.02.bin` (= `build/fw/eprom.bin`) | `11b54d24` | "D-550   Ver 1.02", "… 20G7 D.000/1.0" |
| third witness | `D50-V2.22.bin` (the D-50, another program) | `e92c69f9` | "D-50    Ver 2.22" |

## How the two are aligned

Byte for byte, the regions outside the main area: the low 8 KiB (E:0000–1FFF) are **equal** (CRC `a00e91b5` both),
bank 4 (EPROM 8000–BFFF) is **equal**, bank 6 (C000–FFFF) differs in **two bytes**.

The main area (L:2000–7FFF) moves, so it is compared statement by statement (`fwver.py`; its docstring has the
rule): every statement of the source's main area (`fw/ann/main.asm.ann`) with its bytes and its operand text. A statement *corresponds* to the old image
at its address minus an offset when its bytes are equal there, or equal after every ROM address its operand names by
a label (`!label`, `#label`, `label[..]`, `dw label`, label + n; the displacement of a `$label` branch) is replaced by
the old address of the same place; an operand written as a number is compared as it stands. The walk keeps the
current offset; where a statement does not correspond it looks for the nearest place from which four statements
(at least 12 bytes) correspond again, the old side never going back; what lies between is a *change block*. The old
addresses of the labels come from the walk's own offsets, so it is repeated until they do not change (stable after
the walk). The tool contains no address of this firmware.

Segments of the walk (v1.02 range, offset v1.02 − v1.01, statements):

| v1.02 | offset | statements |
|---|---|---|
| L:2000–2332 | 0 | 233 |
| L:234D–5689 | +18 | 5208 |
| L:568A–56A9 | +15 | 15 |
| L:56AA–570F | +12 | 47 |
| L:5710–5726 | +9 | 10 |
| L:5727–69AF | +6 | 1521 |
| L:69B0–7FAF | 0 | 1068 |

The change blocks and the counts (written by `fwver.py align`, checked by `make check-fw-versions`):

<!-- fwver: begin -->
| v1.02 (L:) | v1.01 (L:) | bytes v1.02 / v1.01 | in (v1.02 name) |
|---|---|---|---|
| 2333-234C | 2333-233A | 26 / 8 | `lcd_init` |
| none (at 568A) | 5678-567A | 0 / 3 | `tx_msg` |
| none (at 56AA) | 569B-569D | 0 / 3 | `tx_msg_txch` |
| none (at 5710) | 5704-5706 | 0 / 3 | `tx_bytes` |
| none (at 5727) | 571E-5720 | 0 / 3 | `tx_byte` |
| none (at 69B0) | 69AA-69AF | 0 / 6 | the fill 66DF-69AF |
| 7FB0-7FFF | 7FB0-7FFF | 80 / 80 | `text_version` |

Statements of main.asm: 8114; equal: 6482; shift only: 1620; in change blocks: 12. Other regions: B6:8F80 FF -> 00, B6:BF00 01 -> 00.
<!-- fwver: end -->

**The shift-only statements** (1620) are the proof that nothing else changed: each is a statement whose bytes differ
between the versions only in ROM addresses that name the same place in both (its words and displacements relocated
by the walk's offsets), not one byte more. The check fails if a planted change of one byte in a place the alignment
calls equal or shift only is not found as a new change block (`fwver.py selftest`: an opcode byte, a call word, a
branch displacement), and if the document's count differs (the selftest plants it one off).

## Every change

### 1. `lcd_init` (L:231A): the display's initialization (2333–234C against 2333–233A)

v1.01 [F: the bytes, disassembled]: from 231E, each command sent through `lcd_command`: three function sets (38H),
the first followed by 12.5 ms (`delay_100`), the second by 0.63 ms (`delay_5`); at 2333 the two glyphs (CGRAM 0, 1,
`lcd_glyphs_load`); a fourth function set (38H); display on (0CH) at 233B, and the routine's end.

v1.02 (`lcd_init` in `fw/ann/main.asm.ann`): the same three function sets, then 38H, **08H (display off), 01H (clear display),
12.5 ms, 06H (entry mode: increment, no shift)**, the glyphs, 0CH. That is the HD44780U's "Initializing by
Instruction" for the 8-bit interface step for step [M: HD44780U data sheet, Figure 23, PDF 45]; v1.01 left out the
display off, the clear and the entry mode set, and put the glyphs before the fourth function set.

Effect: v1.01 relies on what the controller's internal reset leaves: "1. Display clear ... 4. Entry mode set: I/D = 1;
Increment by 1" [M: HD44780U, "Reset Function", PDF 23], with the note "If the electrical characteristics conditions
listed under the table Power Supply Conditions Using Internal Reset Circuit are not met, the internal reset circuit
will not operate normally ... initial-ization must be performed by the MPU" [M: PDF 23; the same at Figure 23, PDF 45]. On
a unit whose LCD came up without that reset, v1.01's display could start with old contents or another entry mode;
v1.02's cannot [F: the instructions][M]. In the emulator (whose LCD model starts clear) both show the same screens,
v1.02 with one more empty screen 34 ms after reset [E: run bulkdump on both images, `--lcd-log`]. Whether units
showed it [O].

### 2. The four MIDI senders: one instruction less each (tx_msg, tx_msg_txch, tx_bytes, tx_byte)

v1.01 ends each sender with `CLR1 SCM.7 ; SET1 SCM.7` (at 5678H, 569BH, 5704H, 571EH of the v1.01 image); v1.02 with `SET1 SCM.7` alone
(L:568A, L:56AA, L:5710, L:5727 are the statements behind the removed three bytes) [F]. SCM.7 is TXRDY, transmission
enable [M: Figure 4-47]. The handler `tx_int` (L:2757) clears it first and sets it again only behind a byte it
writes, so it is clear whenever the chain of transmit interrupts is at rest, and setting it then requests the
interrupt [M: PDF 158, method (i)]; clearing it while a frame is sent does not cut the frame [M: PDF 159]. The
`CLR1` therefore changes nothing in either state: at rest the bit is already clear, in a running chain the `SET1`
right behind restores it before anything can read it (`tx_int` is the only reader, and the senders run in main code
with interrupts on, one instruction apart) [F][M]. **Equal MIDI out** [E: run bulkdump (Bulk Dump of the whole memory,
36 067 bytes) on v1.01 and v1.02: the two MIDI out files are byte for byte the same]. No user-visible effect.

### 3. The fill L:66DF–69AF: six bytes shorter

Change 1 adds 18 bytes, change 2 takes 12 away: from L:5727 v1.02 stands six bytes behind v1.01. The fill behind the
effect code is six bytes shorter (721 against 727), so that everything from L:69B0 (`assign_tab_midi`) to the end
stands at the same address in both [F: the segments: offset 0 from L:69B0]. No effect: no instruction or word names an address in the fill.

### 4. The version text (L:7FB0–7FFF)

"Ver 1.01" → "Ver 1.02", "20G7 D.000/0.9" → "20G7 D.000/1.0" (`text_version`, `text_thanks`; shown by
`show_version` with Edit held at power-on). The keys that call it are the same in both (`power_on_keys` and
its keyed table `L_2192` correspond): the service notes' PATCH BANK 6 + EXIT [S: PDF 10] fits neither version.

### 5. B6:8F80: FF → 00

One byte in bank 6's erased space, read by nothing in v1.02 (findings O53) and so by nothing in v1.01 [F: the
alignment: no reader changed]. No effect; why [O].

### 6. B6:BF00, `pcm_length_tab`[0]: 01 → 00 (PCM wave 1, Marimba)

The length code of wave 1: 01H in v1.01 (and in the D-50's v2.22, image FF00), 00H in v1.02 [F: the bytes]. `partial_ctrl_set`
(L:045E) reads it at the note start for the LA32's CTRL word (findings O7); code n plays 2048 << n samples [D:
`model/tools/d50pcm.py`]. Wave 1 starts at unit 40H and wave 2 at 42H (`pcm_start_tab`), two units of 2048 = 4096
samples: v1.01 plays all of them, **v1.02 the first half**. The second half is sound, a decay (rms per 512 samples
from 1472 down to 301, against 2351 at the start) [F: d50pcm.py's decode of the PCM ROM]. User-visible: a partial on
wave 1 (one-shot) ends earlier in v1.02, at half the length. Whether on purpose (a click at the end, a level) [O]
(findings B14 (O59)).

## Fixes and findings

- **Fixed in v1.02:** v1.01's incomplete display initialization (change 1).
- **New in v1.02:** the half-length wave 1 (change 6, findings B14 (O59)).
- **Every finding of `firmware-findings.md` (bugs, suspects, oddities) is in v1.01 as well:** none lies in a change
  block or in the two bytes of bank 6 but O53 (the byte B6:8F80 itself) and B14 (O59) [F: the addresses of the findings
  against the table above]. v1.02 fixed none of them.
- **Every table** of L:2000–7FFF is compared statement by statement: from L:69B0 on at offset 0 and equal (the
  shared lists, `page_field_tab` with its entries FAH–FDH, the texts, `text_record_tab` at L:7880), in front of it
  equal after relocation (the word tables); bank 4 equal, bank 6 equal but the two bytes [F: `make check-fw-versions`].
  No table has another length in v1.01.

## What v1.01 says to the open questions of v1.02's code

Everything outside the seven blocks and two bytes is the same program, so a question about v1.02's code that lies
outside them has the same answer in v1.01 [F: the alignment]. In particular:
- **Callers of L:429D and L:408D** (findings O41, O15): none in v1.01 either. The D-50's v2.22 has the routine of
  L:429D (38 bytes, its own call targets) at 4451H of its image and no word 4451H anywhere: uncalled there too [F: a byte
  search]. L:408D has no byte-equal piece in the D-50 image; v2.22 has a setter of its form with its own message
  cells at image 41B9, called at 3AF0 (findings O15).
- **The format 43H parameter, the pointers of L:7880 (`text_record_tab`), the pages E8H / F5H, the cursor table's
  fourth byte, the table lengths (shared lists, `page_field_tab` FAH–FDH)**: the same bytes and the
  same readers in v1.01 [F]; v1.01 gives no other answer.
- **O49** (the unreached all-notes-off twin L:5D42) and **O50** (`start_mask2` without a writer): the same in v1.01.
- **The version display keys**: the same table in v1.01 (change 4).
- **The returns B6:8339 / L:66DE, the fill L:66DF–69AF**: B6 equal but two bytes; the fill is change 3.
- **The low 8 KiB**: equal, so the chip test is the same in both; the service notes' remark "with ROM Ver. 1.00 the
  display automatically shows a test title" (DAC adjustment, PDF 10) belongs to an undumped v1.00.

## Runs on v1.01

| Run | Emulator | Duration | Result |
|---|---|---|---|
| bulkdump (fw/cov/bulkdump.txt / .keys, 53 s emulated) | `build/d550emu --eprom D550-V1.01.bin` (your own v1.01 image), the same on v1.02 | 27 s each | MIDI out equal (36 067 bytes); LCD: v1.02 has the cleared screen of change 1 at 34 ms, otherwise the same texts, shifted by its 3.6 ms longer initialization |
