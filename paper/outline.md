<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# Outline and source map of the research document

Step 2 of the plan (paper/README.md). For each chapter: the sections, and for each section the story in short, the
repository sources a chapter session reads, the captures a figure can come from, candidate figures, and
what must not appear in a public document. Written from five read-only surveys of the repository; capture sets
were reported by the surveys, a chapter session checks them before citing.

Conventions: **Story** = the question, how it was answered, the result, with dated corrections and dead ends (the
document describes the process, so the dead ends are content). **Fig** = candidate figure; ✓ = exists in paper/.
**Risk** = Roland content to keep out (paper/README.md "Rules"). [O] = open in the repository's sense.

## Chapter order (revised)

| # | chapter | file | change against the skeleton |
|---|---|---|---|
| 1 | Introduction | introduction.tex | |
| 2 | Method and bench | method.tex | |
| 3 | The instrument | system.tex | sections from the top-level survey |
| 4 | The firmware as evidence | firmware.tex | **new**: the firmware-source track (17 sessions) needs its own framing and carries the largest content risk |
| 5 | The emulator as reference model | emulator.tex | **new**: every chip chapter and the validation judge against it |
| 6 | The CPU: NEC µPD78312 | cpu.tex | |
| 7 | The sound generator: LA32 | la32.tex | |
| 8 | The reverb chip: MB87126 | reverb.tex | |
| 9 | The chorus chip: MB87137 | chorus.tex | |
| 10 | Gate arrays and the board | gatearray.tex | |
| 11 | The FPGA clone | clone.tex | 11.4 rewritten as the boot without ROMs (the brief "paper-boot" (private)) |
| 12 | The battery RAM in flash | nvram.tex | **new**: the flash CPU, the slot store, its judge, the board's power cuts; the MIDI loader as a section (the brief "paper-battery-ram" (private)) |
| 13 | Validation against the instrument | validation.tex | 12.2 (the board gate) rewritten and a section on the checks as they stand (the brief "paper-checks" (private)) |
| 14 | Conclusions | conclusions.tex | |
| A | Tools and data | app-tools.tex | |

We decided: chapters 4 and 5 stay separate. Chapter 4 gets a section on the public annotation
and the patched firmware (the brief "paper-firmware-public" (private)).

The section numbers below are those of the first writing; from chapter 12 on the document's numbers are
one higher since the battery-RAM chapter was added.

### Decisions for the document (answering the check of the paper before the split, private)

1. The paper keeps its strict rule: firmware behaviour in words only. The repository's line for the research
   documents and `fw/ann` (routine addresses, structure offsets, constants, LCD texts kept; the plan of the split (private) 5.4)
   does **not** extend to the paper.
2. Placement of the new pieces: the boot without ROMs replaces 11.4; the battery RAM in flash is a chapter of its own
   after chapter 11, with the MIDI loader as a section; the public annotation and the patched firmware are a section
   of chapter 4; the checks as they stand go into chapter 12 (12.2 rewritten plus a section on the checks).
3. The chorus chapter's static-response table drops its model column and the delay register's value (firmware
   type-record values).
4. "Not a single Roland byte in its configuration file" becomes "no firmware, PCM or user data"; the chips' own ROM
   contents (the chorus program, the LA32's tables) are named as held in the design.
5. Xilinx UG470 stays cited for the three swallowed configuration clocks; the document is in
   Xilinx UG470 v1.17, p. 89 ("USRCCLKO").
6. The patched firmware SI1 is described by what it does; no hook addresses, no RAM area (the code's comments carry
   the places).
7. The LA32 chapter says that the RTL's arithmetic is transcribed from Nuked-MT32's `la32.cpp` (GPL-2.0-or-later).
8. The paper reports final results. Reviews, fix sessions and baselines are quality assurance, not content: no account
   of them and nothing on how sessions were organised. What belongs: the check scheme as it stands (three levels; a
   planted fault shown once, not rerun), the board gate as it is now, and as a finding of method that a check can pass
   in a long-used tree only because of a file no prerequisite names, which a fresh tree exposes.
9. Chapters 4 and 5 stay separate.
10. Decisions of the project are written "we decided" (first person plural), never by a person's role.

### New pieces (a private brief each; they replace the earlier "To add")

| piece | where | brief |
|---|---|---|
| The boot: how a clone without ROMs starts | 11.4 (rewritten) | the brief "paper-boot" (private) |
| The battery RAM in flash, with the MIDI loader | chapter `nvram.tex` | the brief "paper-battery-ram" (private) |
| A firmware annotated and patched in public without publishing it | a section of chapter 4 | the brief "paper-firmware-public" (private) |
| The board gate and the checks as they stand | 12.2 + a new section of the validation chapter | the brief "paper-checks" (private) |

All four were written and merged; their entries below (4.3, 11.4, chapter 12, 12.2 / 12.2a, i.e. 13.2
/ 13.3 of the document) describe what was written. The closing pass over chapters 1, 2, 13 and 14, the appendix and
this outline followed them.

### What the check of the paper changed (private: the check's record)
The chapters were corrected in place against the repository as it stood then; the per-chapter entries below are the
source map of the first writing and are kept as such. Where an entry's story no longer holds, the chapter and the
audit win. In short: the CPU's A/D converter is built and its function tests stand at 3 708 / 3 710 with two
listed; the board gate has 19 checks, no planted builds and no stamps; stages 2-4 are retired and deleted; the
per-block synthesis is retired (the chip chapters' resource tables are the last out-of-context figures); the gate
array's INT2 release after a status read is a definition of ours (32 crystal cycles); the chorus port's rule (the later
of two commits before a take wins); the chips' data are VHDL sources checked byte for byte against their generators;
the output high pass is 19.93 Hz in the clone and the emulator; the build's report `build/hdl/stage5/reports/util_hier6.rpt` holds the
current build and `fig_clone_util.py` reads it without the per-block column.

## Cross-cutting rules found by the surveys

- **Firmware content.** the reconstructed source and its symbol and region lists (private) and
  most of `docs/firmware*.md`, `firmware-ram.md`, `firmware-sfr-use.md`, `docs/upd78312/rom-fetch.md` §2.x and
  `open-questions.md` question 1 quote mask-ROM / EPROM addresses, labels, opcode bytes or table values. A chapter
  session reads them but writes behaviour in words: no listings, no labels with addresses, no table bytes, no ROM
  texts (messages, version strings). `\src{}` may name them in the draft; the public build hides `\src{}`.
- **Captures that show Roland code on the bus**: the reset captures (`cpubus_bench_2026-11-26b/warm|cold`, mask-ROM
  reset routine), q41, q59/q59b, the fwbench sets. Show edges only, blank the AD values. Safe: the monitor's own
  loops and test patterns (q18r …), the bench's own programs (q29, q47, q54, ga-sw).
- **Audio.** No factory-patch audio, no PCM sample plots, no renders of copyrighted MIDI files
  (the renders, the capture set 2026-11-12/ab and the end-to-end takes; private). Plot derived numbers
  (envelopes, levels, spectra of single-partial test tones of our own). `.syx` patch files are never published.
- **Chip content that is not Roland firmware but still not ours to print**: the chorus program ROM
  (`model/tools/ramprog/mb87137_rom.txt`, 160 × 40 bits, mask content), the reverb type records and EQ tables
  (firmware data), the LA32 exp/log-sine tables (`model/emu/la32/la32_rom.h`, Nuked's die reading). Describe fields
  and methods; never list words.
- **Die photos** (John McMaster's; private input): no crop until page and licence are settled (references.bib todo).
- **Quotable**: Nuked-MT32's eight resonance constants (already public, GPL, cite them as Nuked's), NEC's documented
  vector addresses, I/O addresses of the board (hardware facts), counts and verification figures, MAME's published
  CRCs if needed.

---

## 2 Method and bench

### 2.1 The bench and its host
- **Story**: a D-550 with its program EPROM (IC22) replaced by an EPROM emulator; an MSO-X 3014A (4 analog channels,
  16 logic pods); a UMC404HD audio interface with its MIDI port; a capture host. At first split between the VM
  (USB redirection: hung the scope's link on analog downloads, lost audio blocks) and a capture host; then all on one
  Raspberry Pi over ssh, the scope behind a relay. Taken down at the end of the bench work: later work rests on
  stored takes.
- **Sources**: docs/tools.md "The bench host", "Hardware vs. emulator capture", "Scope / logic analyser", "Hardware
  session runner"; the project's logbook (private: "Hardware state"); the bench host, scope and capture tools (private);
  the EPROM emulator's loader (third-party, mygeekyhobby.com v2.0rc3: credit it).
- **Fig**: bench block diagram (TikZ); probe-map table (full-word DRAM, high bits, DAC bus pass B; status-log).
- **Risk**: no host names or IP addresses (the briefs name them).

### 2.2 Our own monitor EPROM
- **Story**: fw/remon replaces the firmware with a MIDI monitor: dump the mask ROM, write the LA32 / chorus / reverb
  registers with their handshakes, run loaded code on the real CPU. First hardware run 11-13 (mask ROM = MAME's dump).
  Through it ran the chorus deadline benches, the reverb programs, the LA32 replays, the 3 710 CPU instruction tests,
  the gate-array round; later the same unmodified monitor was stage 1's program on the FPGA.
- **Sources**: fw/remon/README.md; docs/tools.md "Chorus bench through the monitor", "LA32 bench through the
  monitor", "Gate array and LA32 bench round".
- **Fig**: sequence diagram host → SysEx → monitor → chip register → readback; one chorus write-deadline plot (chtime.py).
- **Risk**: the monitor is ours and publishable; the dump is not (say "matches MAME's dump").

### 2.3 Probe wirings and the bus captures (w14 … w17)
- **Story**: w14 (AD0–4, A12, ASTB, /RD, /WR) → w15 (AD0–7) → w16 (+/RESET) → w17 (11-26: + A8, A9, A12, A13, analog
  ALE and A8). Every capture carries a probe-identity check; under w17 the pods run at 1/8 of the analog rate (found
  by test: no scope manual). Slots planned to move the pods as little as possible.
- **Sources**: model/tools/cpubus.py docstring; fw/itest/README.md "Probe set w17 and the pin tool";
  the brief "bench-slot-w17" (private); the briefs of the gate-array and LA32 rounds (private).
- **Fig**: ✓ fig_cpubus.py (one example belongs here or in 6.2); w17 pin table.

### 2.4 Working rules
- **Story**: depth only where the answer changes the chip's logic (state, wire, count, rule); datasheet and manual
  first; chip captures outrank models; a model is a judge and a summary of measurements, not a blueprint; the VHDL is
  designed from documented blocks with a first design on paper first (a hand inventory). The
  assessment before the FPGA work sorted the remaining unknowns into three classes: reproduce exactly, take as a parameter,
  leave out.
- **Sources**: the assessment before the FPGA work (private) §1, §2, §3, §6; the firmware bench list (private) "Rules of the list";
  hdl/*/README.md §1.
- **Fig**: the three classes (table); per-block readiness at 11-29 (table).

### 2.5 Models and checks: from tiers and stamps to the board as judge
- **Story**: the scheme grew gates, planted faults, stamps and tiers (12-05). The tools-honest review (12-05) found
  broken gates the plant machinery had reported fine. The review of 12-07 went through all 1 088 commit messages:
  real faults came from comparing with the real thing, fresh reviews and synthesis timing; multi-hour gates, plant
  reruns, document checks and stamps found nothing. Result: the three-level docs/checks.md.
- **Sources**: the review of the checks (private) §1–5; docs/checks.md; the stage-1 block's design record of the tool review (private).
- **Fig**: fault → found by → cost of the finder (checks-review §1, 11 rows); bar chart of finder classes.

### 2.6 Sessions, briefs and records
- **Story**: one-job sessions from one-page briefs (59 briefs, private): own branch and worktree, the first design on paper first,
  checks, a stop condition; a supervisor merges and runs the board. Records first in the project's logbook (private) at first,
  then the blocks' design records (private), later in the commit messages.
- **Sources**: docs/checks.md "Records"; the briefs "audio-out-treble", "hdl-wrap-ports" (private) (format examples);
  the assessment before the FPGA work (private) §7.
- **Fig**: swim-lane timeline of the brief families (from git log; script needed). (Decide how much of
  the AI-session organisation the public document describes.)

### 2.7 What went wrong: dead ends and corrections
- **Story**: collected across chapters, short, with pointers: the state-level CPU VHDL (11-17, 940 MB netlist, main
  reset, tag archive/cpu-state-vhdl); the transcribed core (11-30); the emulator's "harshness" in the 11-12 MIDI A/B
  = reverb wrap (24-bit saturating word, double-precision EQ); the VM's lost audio blocks (LFO jumps, phase steps); the
  chorus SOUT hypothesis (11-14); the K1 peak picker (12-06); the first stage-5 gate 12 / 18 on a damaged debug
  capture; low-yield bench work (the PSW latch q42 / q55–58, ALE pulses, NMI fractions).
- **Sources**: the project's logbook (private) "State-level CPU VHDL withdrawn", "Wrap clicks in the emulator", "A/B with a real
  MIDI file"; the assessment before the FPGA work (private) §6; 2026-12-06/k1/README.md; the stage-5 design record of the diagnosis (private).
- **Fig**: DRAM word with wrap vs saturation in an attack (A_loud_*, ramprog/loud.py value24()).
- **Risk**: the 11-12 A/B used a commercial song: numbers only, no audio, no spectrogram.

## 3 The instrument

### 3.1 Board, chips and signal chain
- **Story**: chip list and wiring from the service-notes schematic (p.13, 400 dpi) and MAME; open nets traced
  later. Corrections: the LCD is driven by IC28, not IC27 (the service test text says IC27; the code and IC27's
  pinout say otherwise); the chorus returns into the reverb chip's sums, not in series.
- **Sources**: docs/hardware.md "Chips (main board)", "Signal chain", "Pinouts of interest"; docs/system.md §1, §5;
  the project's first notes (private) (the starting assumptions).
- **Fig**: ✓ figures/signal-chain.tex. Table "evidence class per connection" from system.md's [S] / [S: traced] / [D].
- **Risk**: no schematic crops (Roland's service notes).

### 3.2 Clocks and the 32 kHz frame
- **Story**: two unrelated domains (CPU 12 MHz, sound 32.768 MHz). The reverb chip's /LOAD is the frame master (one
  net behind R55 to chorus SIN, LA32 /SYI, IC28 LOAD). Reset drives no effect chip ("reset together" was an
  observation, not a wire). After reset the reverb chip runs a 129-step frame until the configuration word with
  P0.3 (INCK) low.
- **Sources**: docs/system.md §2.1, §2.2 (step table), §2.3.
- **Fig**: frame timeline, 128 steps × 244 ns, DR / DC bus words, IC17 strobes (TikZ, `wave` style; data system.md §2.2).

### 3.3 Memory map, banking, interrupts
- **Story**: bank bits P0[7:5] from the firmware's port pattern, corrected on day one; P0.4 = /EA (found in the firmware
  source's work) explains the L.A. chip test; INTE2 unmasked, no handler, pull-up only (closed by reasoning 11-29).
- **Sources**: docs/hardware.md "CPU memory map (D-550)", "Interrupts"; docs/system.md §3.1–3.4;
  docs/firmware-sfr-use.md §3.
- **Captures**: 2026-11-27/fwbench/adc_1.json, clockreset_1.json.
- **Fig**: memory-map bar (64 KiB, 8-bank window); interrupt table (source, level, period, use).
- **Risk**: no vector contents or handler addresses; say "the mask ROM's reset code enters the EPROM through a jump table".

### 3.4 The main loop and its timing
- **Story**: one free-running loop of eleven calls plus seven handlers; the voice update dominates (6.4–6.9 ms idle).
  Emulator cycle mode within 1 % of the chip (90.5 vs 91.5 ms, RQ1 stretch, 11-27); figures generated from coverage
  runs since 12-07.
- **Sources**: docs/firmware.md "The main loop and the interrupts"; docs/system.md §3.5; the brief "fw-etimes" (private).
- **Captures**: 2026-11-27/fwbench/rq1_1.json, rq1x12_1.json + rq1x12_emu.json (timing anchor).
- **Fig**: time per loop call, min / mean / max (data fw/cov/etimes.txt via model/tools/fwetimes.py; paper script needed).
- **Risk**: routine names and times only, no call addresses.

### 3.5 Output modes
- **Story**: four output modes (not two: fix the skeleton's todo) set by the reverb chip's dry / return / I/O
  coefficients per mode and key mode; Whole / Whole-S override. Explains TP4 = TP5 in mode 1. Found in the firmware source's work,
  checked as a program (check-fw-fxparam).
- **Sources**: docs/firmware.md "Every parameter, from its byte to the words" (the routing tables); docs/hardware.md TP4/TP5.
- **Fig**: four small routing diagrams (upper / lower → dry / chorus / reverb → L / R).
- **Risk**: show routing and approximate gains, not the coefficient tables.

## 4 The firmware as evidence (new)

### 4.1 Getting the code
- **Story**: no D-550 internal-ROM dump existed (MAME: NO_DUMP for the D-550); the EPROM's low 8 KiB shown different;
  MAME's D-50 dump of the -022 mask adopted on fit; SysEx dumper; ASL's 78K/3 forms fixed
  (673 forms, check-asl); then the monitor EPROM (fw/remon, EPROM emulator in the IC22 socket) read the real
  chip: identical to MAME's. MAME disassembler fixes (BN/BP swap).
- **Sources**: docs/firmware.md "Tools", "Structure (D-550 v1.02)"; fw/remon/README.md; the project's logbook (private) "Agreed plan" item 4.
- **Fig**: flowchart dump → disassembler → tracer → source → assemble → byte compare.
- **Risk**: words only; no listings or bytes; CRCs as MAME publishes them at most.

### 4.2 The reconstructed source and its checks
- **Story**: a brief and a first design on paper per step. Round trip 0 bytes differing (s1); code / data
  split by a recursive tracer checked against emulator coverage (s2; the tracer rewritten: "why the tracer went
  wrong"); every address symbolic plus the **shift test** (pad regions, compare LA32 write logs and LCD text; s3,
  frozen); commented by range (s4–14), bank data (15), versions (16), closing (17/17b, 12-06). Sessions 10/11 dropped
  (12-03). The run-time shift pass took 37 min and is no recurring gate.
- **Sources**: the firmware source's working record (private: its introduction, rules, steps, decisions and states); docs/firmware-ram.md (how the RAM map is generated); docs/firmware-sfr-use.md "How this
  was made"; the briefs of the firmware source's steps (private).
- **Fig**: bytes by class over the sessions (fwsrc.py stats, history from git); session timeline; shift-test schematic.
- **Risk**: **high**: method, check names, counts and cadence only.

### 4.3 A firmware annotated and patched in public (`sec:fw-public`)
- **As written**: the rule (an annotation of items: our lines as they are, program lines as references into the
  reader's image with per-operand overrides; the strict level: no mnemonic or number from the image); the default
  rendering chosen by measuring (8 628 of 13 467 lines without override); the source rebuilt from the reader's images
  (hash-checked, every name evaluated against the bytes, text-identical, assembles back); patches anchored by item
  identities; the leak guard (exact copies become references; four copy forms refused; the 3 + 3 rule against 58 false
  hits); the rebase over a changed annotation (renames confirmed, item-level conflicts, two invariants); what the rule
  does not hold by itself (comments). Worked case: SI1 (what it does on the panel and over MIDI, its assurance rules,
  how it is built in words only, its tests: eleven groups, 121 checks, six plants; on the board through the loader,
  the panel check open).
- **Figures**: fig:fw-public-item (`figures/firmware-public-item.tex`), fig:fw-public-flow
  (`figures/firmware-public-flow.tex`), both hand-drawn; no script.
- **Sources**: as in the section's two `\src{}` (fw/ann/README.md, model/tools/fwann.py, fw/patches/README.md,
  docs/system.md 7.4.2, model/sys/si1_test.py).

### 4.3 (now 4.4) What the firmware does, and its bugs
- **Story**: behaviour per subsystem (MIDI parser, voice assignment without stealing, effect machines, panel,
  memory). Bugs B1–B14 copied deliberately by the clone; B1–B3, B5, D1, D3, D4 confirmed on the instrument 11-27
  (stock EPROM, MIDI scripts), D6 corrected there (5.4 ms, not 0.32 ms). The "what the firmware requires of the
  hardware" tables (K, L, R, C, W rows) became the board glue's specification.
- **Sources**: docs/firmware-findings.md; docs/firmware.md "MIDI in", "Voices", "The effect chips", "Tone parameter
  → LA32 word"; the firmware source's working record (private: its bench round for the firmware findings); the firmware bench list (private).
- **Captures**: 2026-11-27/fwbench/ (58 files: penv_1 / penv2_1 B3, tkf_*, dkf_* B1/B2, bend_1,
  sepbend_1, sensing_1, overflow_1, pcflood_*, rq1*), the firmware bench's scripts (private).
- **Fig**: instrument vs emulator pitch at note start for B3 (the firmware bench's note-start finder).
- **Risk**: bugs as behaviour (input → output); check that the firmware bench uses our own patch (p0.syx of the coverage build), not factory sounds.

### 4.4 (now 4.5) Versions: D-550 v1.01 / v1.02, D-50 v2.22
- **Story**: v1.01 vs v1.02: seven change blocks plus two bytes (fwver.py). D-50 v2.22 runs on the same -022 mask,
  every call into the mask resolves; bank 4 placed 100 %, fixed area 46 %. The v1.06 / -017 comparison was done and
  dropped (12-06): v2.22 is the only witness.
- **Sources**: docs/firmware-versions.md; the D-50 comparison document (private); the briefs "fw-d50-222", "fw-drop-v106" (private).
- **Fig**: percent placed per region (bar chart, from our comparison tool's table; the tool is private).
- **Risk**: method and percentages only; no changed bytes, offsets or version strings.

## 5 The emulator as reference model (new)

- **Story**: built in one day (the first day: MAME decoder + NEC semantics, Nuked LA32; play screen, a factory patch
  played); bit-reproducible renders 11-12; cycle mode fitted to bench captures 11-16; IC28 board model 11-29
  (32 / 32 logs); defaults follow the bench 12-03; string-instruction interrupt exit, effect-write timing and the
  emulator / clone difference survey 12-07. Used as an instrument for the firmware analysis (`--watch`, `--calls`,
  `--mark`, `--ga-*`: the firmware against another gate array) and as the stage-5 judge (board gate 18 / 18, 12-06).
- **Sections**: 5.1 built in a day, on others' work (MAME, Nuked); 5.2 reproducibility; 5.3 cycle mode and its fit;
  5.4 the board model; 5.5 the emulator as an instrument; 5.6 where emulator and clone differ (classes a / b / c / =).
- **Sources**: docs/firmware.md "Emulator", "Reproducibility"; docs/tools.md "The firmware against another gate
  array"; docs/emu-clone-differences.md (§0, A–H); the briefs "emu-defaults", "emu-string-exit",
  "emu-fx-serial" (private); docs/system.md §8.2.
- **Captures**: 2026-11-10/hw/verify/, …/check/ (end-to-end checks with test patches).
- **Fig**: emulator block diagram (CPU, bus, board model, LA32 / reverb / chorus models, logs); difference table by class.
- **Risk**: no firmware-rendered factory audio, no renders of factory sounds (private); credit MAME (BSD) and Nuked (GPL-2+).

## 6 The CPU: NEC µPD78312

### 6.1 Function first, then time
- **Story**: a functional model before any timing: mask ROM dumped (SysEx, then the real chip through the monitor =
  MAME's, 11-09/13); emulator and a table-based functional VHDL core in lockstep; 1681 instruction forms timed
  through the monitor against the manual's Table 10.1 (11-14; 43 rows differ); six decoder findings fixed in MAME,
  the emulator and the core; the plain 78312 differs from the 78312A on 09 80–97 (11-16).
- **Sources**: docs/upd78312/cpu.md 1.4; the notes on the manual's timing chapters (private);
  docs/upd78312/timing_part1.csv, timing_part2.csv; fw/itest/README.md.
- **Fig**: measured state counts vs Table 10.1 (the 43 differing rows; data from `check-machine manual`; script needed).
- **Risk**: never the dump or the dumper's output; name the MAME set only.

### 6.2 Bus cycles at the pins
- **Story**: logic-analyser campaigns (model/tools/cpubus.py, probe sets w15 → w16 → w17). First reading "4-state
  fetch, 2-byte queue", corrected: every pin edge on a half-state; cycle kinds external 4+m, internal RAM 2, SFR 3,
  refresh 3 without ALE, the "doubled first state". bus_timing.md retired (two statements wrong). The w17 round
  (11-26, 808 captures with A8/9/12/13) settled that the high address byte never leads the low byte.
- **Sources**: docs/upd78312/cpu.md 3.1.1, 3.1.2, chapter 5 (5.1–5.6); docs/upd78312/two-phase.md 1.1;
  fw/itest/README.md "Bus traces"; hdl/upd78312/seqmodel/README.md "Peripheral bus"; docs/upd78312/open-questions.md 2.
- **Captures**: cpubus_2026-11-14 (first 94 traces), cpubus_campaign_2026-11-14, cpubus_phase_2026-11-15
  (count-unit phase test), cpubus_bench_2026-11-26/q18r…q26 (w17 round).
- **Fig**: ✓ read + write cycle (fig_cpubus.py, q18r); table of cycle kinds and lengths (cpu.md 3.1.1); SFR cycle
  without strobe and a doubled-first-state cycle (fig_cpubus.py with new windows).
- **Risk**: only test-pattern windows (q18r safe); not fwbench, q41, q59.

### 6.3 From a fitted timing model to a machine on paper
- **Story**: the emulator's cycle mode (busq.h) fit 314 / 380, then 708 / 784 whole captures. Then a
  state-level VHDL bus and execution unit was ported from it and **withdrawn the same day**: checked only against the
  emulator's trace, up to 10 micro-steps per state, a 4-instruction commit queue, a 256-byte-wide register-file read,
  6 queue slots, a 940 MB netlist (kept in the repository's history, private). Replaced by a machine on paper tested
  against chip captures: one micro-word per state, a 3-byte queue (pin latch + two latches), the Python m1 / m2 / m3
  models (502 / 514 at first, later 904 / 904). Structure hypotheses H1–H5 refuted 11-19.
- **Sources**: the project's logbook (private: "State-level CPU VHDL withdrawn"); hdl/upd78312/seqmodel/README.md
  steps 6–8; docs/upd78312/cpu.md chapter 4, 1.2 (forced / chosen); docs/upd78312/ucode-rows.md, check-lines.md;
  docstrings of hdl/upd78312/machine/m1.py, m2.py, m3.py, hyp.py.
- **Captures**: cpubus_bench_2026-11-16 (q1–q13), -11-17 (q5b, q6b–d, q13b/c, q16, r1/r2), -11-18/q17,
  cpubus_step2..5_2026-11-15.
- **Fig**: the completed block diagram (cpu.md 1.1 ASCII → TikZ); forced / chosen table (cpu.md 1.2); captures
  agreeing over time 380 → 784 → 904 (numbers from status-log).

### 6.4 The two phases: where a state begins
- **Story**: the data sheet says the internal clock is two-phase; every pin edge sits on S or H. The open question 2
  (state from ALE's fall B, or from the address edge S) decided for S after two capture searches (125 + 6
  cases): decided, not measured. Register loading per phase follows; the VHDL puts every register on one of two edges.
- **Sources**: docs/upd78312/cpu.md 2.1–2.4; docs/upd78312/open-questions.md, open question 2; two-phase.md 1, 2, 9.
- **Captures**: cpubus_bench_2026-11-26b/warm/reset_0.npz (20 ns, 11 907 cycles; also the CK1 switch).
- **Fig**: half-state diagram S / H with ALE, /RD, /WR, address per cycle kind (cpu.md 5.1–5.4; from the reset
  capture via pins.py); table register kind → load edge (cpu.md 2.3).
- **Risk**: the reset capture runs the mask ROM's reset routine: edges only, AD values blanked.

### 6.5 Prefetch queue and the internal-ROM fetch
- **Story**: external code gave clean queue rules (pin latch + two latches, fetch vs data priority; the order
  re-derived from records 12-05). Code in the mask ROM is no bus cycle: the last bench sets (q59 / q59b, 11-29)
  showed the rule list 1–3 states off per instruction and the "handover" hypothesis refuted. We chose
  the simplest circuit (a synchronous ROM on the shared path P, data cycles first); residual 0.3–1.1 % on a
  call through the mask ROM and 3 states on reset accepted, reset timing a non-goal.
- **Sources**: docs/upd78312/cpu.md 3.1.3–3.1.6; rom-fetch.md; docs/upd78312/open-questions.md, open question 1;
  the CPU block's design record of the bus order (private); the machine's tools on q59b (private).
- **Captures**: 2026-11-29/q59slot/ (q59b_chip.md); q41; the r7 / b12 records.
- **Fig**: block diagram path P, RA, SPC, queue (rom-fetch.md 0); one queue episode state by state on the monitor's
  own code; residual table as counts.
- **Risk**: **high**: rom-fetch.md and open question 1 quote mask-ROM labels, addresses and opcodes. Generic instruction
  forms with monitor addresses, state counts only.

### 6.6 Interrupts, NMI, standby and the PSW latch
- **Story**: rebuilt from captures: q27–q31 (11-26/27) entry, scan counter, macro service; q37–q40 standby and
  returns; q29 / q47 NMI. Against the manual: the return's ISPR reset does not clear the scan counter; the counter's
  last count is the highest level in service; NMI / watchdog nesting runs by PRC. "NMI ≈ 10 states + m" was the
  tool's time axis, corrected to 6.45 states (11-28). INTE2's noise remover takes two samples, not three (q54). The
  PSW latch (a PSW read through the 01 prefix) q56 → q57 → q58: the AD rule and the session's own prediction refuted,
  closed [O] with a stop rule (predictions 16 / 30); the core returns the PSW.
- **Sources**: docs/upd78312/cpu.md 3.6 (3.6.1–3.6.4), 3.7–3.10, 6.9; open-questions.md 4, 6, 10;
  the notes on the manual's interrupt and standby chapters (private); the project's logbook (private: "q58 and the stop
  rule for the PSW latch"); hdl/upd78312/README.md 4.2, 4.3, 16; machine/latch.py, inte2.py.
- **Captures**: cpubus_bench_2026-11-26b/nmi, nmi_b (q29); -11-28b/halt*, -11-28c/halt_d (q47 / q47b);
  -11-26c/stop, -11-28/stop (q33 / q36); -11-28d/inte2_* (q54); 2026-11-28/q58slot/, w17slot/ (q57).
- **Fig**: NMI pin edge → first vector ALE, 6.45 states (q29, `cpubus.py nmi`); scan-counter timeline; INTE2
  pulse-width acceptance (model/tools/extint/q54pulses.py → build/extint/q54_pulses.txt); PSW-latch table (latch.py).
- **Risk**: check that the windows hold no firmware ISR fetches; NEC's vector addresses are fine.

### 6.7 Peripherals: serial, A/D, PWM, timers
- **Story**: done on paper from the manual (11-28) with bench rounds P1–P24, B1–B12: refresh takes a discarded
  prefetch's slot; a BRG write reloads the generator; A/D starts on the 6-state edge ≥ 4 states after the write; PWM
  has no byte latch; the interrupt-flag take depends on the scan counter's parity (B12, 2 236 polls). Corrected
  earlier claims (TMC0 "33H", "STF at frame start"). In the clone: serial, ports, timers, count / capture, time base /
  watchdog, extint; A/D, PWM and macro service deferred (we decided).
- **Sources**: docs/upd78312/cpu.md chapter 6; sfr-timing.md; check-lines.md 2; the notes on the manual's timer, count-unit, port, clock,
  reset and refresh chapters (private); hdl/upd78312/README.md 9, 10, 12–16; the CPU block's design records of the serial ports and the timers (private).
- **Captures**: 2026-11-28/periph/.
- **Fig**: TxD start bit vs the BRG write (cpu.md 6.8); A/D step timeline; clock chain and time-base taps (cpu.md 2.4).

### 6.8 The VHDL core, built from the documented blocks
- **Story**: three attempts before the current core: (1) the state-level VHDL (6.3); (2) the core transcribed from
  the Python machine (11-29/30): state-equal on 14 / 14 dumps, 9 288 LUT, WNS −55.6 ns, withdrawn; (3) cores written
  from the documents alone (judge: pins, then the manual), about 1 990 LUT. The two-phase core (merged 12-01), review
  fix sessions; state counts 542 / 542 accepted (12-03). Gates: pin captures, the manual, plants, phase monitor, 81
  replayed records, the chip's 3 710 function tests (3 686 equal, 24 listed). Synthesis 2 015 LUT / 608 FF.
- **Sources**: hdl/upd78312/README.md 1, 2, 3, 5–7; the CPU block's design records (private); docs/upd78312/cpu.md 7;
  two-phase.md 9–12; the brief "hdl-cpu-two-phase" (private); hdl/upd78312/core_rows.txt, phases.txt.
- **Captures**: gate 1 (hdl/upd78312/tools/gate1.py) on cpubus_bench_2026-11-26b and -11-17/reset/r1, r2.
- **Fig**: entity block diagram (README 1.1); gate table (README 2.1); resources across the attempts (940 MB netlist →
  9 288 → 1 990 → 2 015 LUT); two-edge clock-enable diagram (README 1.2).
- **Risk**: never MROM_INIT contents or ROM-derived tables.

**CPU [O] items for the chapter's "open" section**: 16-bit external access with a refresh between the bytes; PSW
forms without 01 (2-state assumed); two fetch / data orders without a record; IE stored after its row; the PSW latch
byte; RETI with a nonmaskable request in service; peripheral read / write instants; TxD 3.5 states; 09 80–97 and
undefined opcodes; NMI chain split; WDM 7 vs 6 states (accepted);
internal-ROM fetch residual; not built: scan counter, macro service, context switching, HALT / STOP, A/D, PWM, P4 / P5,
MM modes; cpu.md chapter 8's 34 "not known and not needed" items.

## 7 The sound generator: LA32

### 7.1 Starting point: Nuked-MT32's die-derived model
- **Story**: day one (11-09) the emulator took Nuked-MT32's la32.cpp (pinned 53e7ed0); the D-550 played. Kept the
  arithmetic; replaced the MT-32 coupling by callbacks, 20-bit PCM addresses, all four outputs mixed. Two early
  "LA32 faults" were not: a level difference was the reverb chip's per-tone EQ (11-09), "phase steps" were audio
  blocks lost by the capture (11-10). The phase / ramp RAM was uninitialised in the original: renders not
  reproducible until zeroed (11-12).
- **Sources**: model/emu/la32/la32.h, la32.cpp (headers); the project's first notes (private); docs/la32_registers.md "Held-tone
  phase steps: capture artifact".
- **Fig**: the LA32 in the D-550 (CPU, PCM ROM, DR bus, reverb chip), from la32_registers.md "Structure (for the VHDL)".
- **Attribution**: model, datapath and the 8-cycle slot reading are nukeykt's (GPL-2.0-or-later); the decap
  McMaster's; ours: the D-550 coupling, 20-bit addresses, RAM initialisation, the four-output mix.

### 7.2 Registers as the D-550 firmware writes them
- **Story**: register map from the firmware's writes in the emulator (11-09), checked against the source analysis
  (sessions 5 / 5b, 11-24: WAVE and CTRL high bytes corrected) and the bench: 1C0 / 1C1 rewritten per patch change;
  PITCH Fxxx is a hold, not a strobe; files 0 / 2 cutoff / level for synth partials; Nuked's reset-pair decode
  confirmed (pairprobe.py, 11-15); the status byte has bit 6 set on the chip, reads with nothing pending are not the
  last report (11-29).
- **Sources**: docs/la32_registers.md "Bus interface", "Interrupt status byte", "Register files", "Partial numbering
  in the D-550 firmware", "What the firmware does", "Output routing".
- **Captures**: 2026-11-29/ga-sw/ (A1–A4); 2026-11-15/la32/pair*.pkl, T1*_*, T2_*.
- **Fig**: register map table (offset formula, 6 files × 32 partials, 1C0–1C3, status byte).
- **Attribution**: Nuked: the 1C0 / 1C1 pairing decode, the PCM-mode bit; ours: the D-550 usage and status bit 6.

### 7.3 PCM ROM format
- **Story**: decoded 11-09: the MT-32's sample word layout, no scrambling (smoothness test); the wave table in the
  firmware; the ROM at LA32 addresses 0x40000–0xBFFFF; power-of-two wave lengths fit Nuked's address generation
  (base & mask) | (phase & ~mask). The Python decoder is float, not bit-exact; the die-exact path is Nuked's calc_pow.
- **Sources**: docs/pcm_rom.md; model/tools/d50pcm.py.
- **Fig**: sample-word bit layout (bytefield); address-generation diagram. No sample plots.
- **Risk**: **high**: no samples, wave names, table bytes, CRCs or ROM hashes; the format only.

### 7.4 Bench verification: bit-exact against the chip's output words
- **Story**: 11-12 single partials through the reverb chip's DRAM tone input, 3780 / 3780 exact (tone input = coef ×
  (256·s + 255)). 11-15 partials written through the monitor, the DR bus captured over 500 frames: 68 / 69 words after
  two model changes (pan side A rounds where Nuked truncates; the ring operand from the previous frame). 11-16 the two
  leftovers closed (a one-off on the bus; a tool fault capping the phase search): slew 9 / 9. 11-29 the output sum
  does not wrap (the VHDL saturates).
- **Sources**: docs/la32_registers.md "Bit-exact check against the hardware", "DR bus words and the bench
  through the monitor", "Smoothing slew", "Open points"; the briefs "la32-verification", "chorus-la32-close" (private).
- **Captures**: 2026-11-12/la32/ (L_hold*, L_m_res, L_m_sq60, L_nolfo*); 2026-11-15/la32/ (sweep/s_*,
  pan1–6, r_ss*, r_sp, r_sq*, ramp*, smooth*, slew2_pw_0–8, pair*, lag*, leak*); 2026-11-29/final/.
- **Fig**: DR-bus words vs model for a saw through the resonant filter (s_res) and a ring case, with residuals
  (model/tools/la32/sweep.py, sweep2.py check, la32sim); slew fit slew2_pw_6 (slew.py check); results table per block.
- **Risk**: not pcm1–4, L_pcm60/90 (ROM samples); no .syx.

### 7.5 Resonance constants and the modulation words (K1 / K2)
- **Story**: 12-02 constants 0 and 5 pinned from stored captures; 1–4, 6, 7 undecidable from the old takes. The
  bench (MIDI / audio, stock firmware, square wave, R = 0…30, three takes, spread 0.003 dB) confirmed all eight of
  Nuked's constants; neighbours fail by 8–250× the spread. 12-06 K1 first read as a model fault: the peak picking
  failed, the model matches 18 / 18. K2: the chip slews SMOOTH entries 1 and 2 (8.12–8.25 ms, instrument and model).
- **Sources**: docs/la32_registers.md "Resonance constants and Doppler Organ against the stored audio takes",
  "Resonance gain on the bench"; the briefs "la32-resonance-takes",
  "la32-resonance-bench", "la32-k1" (private); 2026-12-06/k1/README.md, k2/README.md.
- **Captures**: 2026-12-02/resonance/ (res_hw1–3, res_emu, res_pert_*, fit_move / peak / pm1);
  2026-12-06/k1/, k2/.
- **Fig**: per constant, the model's error vs its neighbours on a log scale against the spread (fit_move.json,
  model/tools/la32/resgain.py fit); K1 resonance centre vs pressure (k1cmp.py); K2 edge envelope (the k2 set's edge script).
- **Risk**: the constants are Nuked's (quote as such); K1 is built on factory patch 1-1: no patch bytes, synth audio only.

### 7.6 A scheduled reference: from one-shot C to a cycle table
- **Story**: before the VHDL (11-29) a cycle table of our own: a slot = 96 clocks at 98.304 MHz; Nuked's `// 0…7`
  comments read as a die reading, not the target. la32sched.h executes the table literally and checks every
  resource; la32sim --both compares it word for word with la32.cpp. Findings: the slot-0 ring operand is one slot
  old; the pan product wraps above ±8191 [O]. The write commit point and /INT are definitions of our own.
- **Sources**: docs/la32_registers.md "Structure (for the VHDL)", "The machine of our own", "Definitions of our own",
  "Findings about la32.cpp while writing this", "The scheduled reference"; the brief "ref-la32" (private).
- **Captures**: all stored captures replayed (model/tools/la32/capfits.json; checkla32.py captures 83 / 84).
- **Fig**: slot schedule chart, clock × resource (la32sim --table or hdl/la32/tools/gen_ctl.py --report).

### 7.7 The LA32 in VHDL
- **Story**: a first design on paper (11-29: a control ROM of 288 words, a register allocation per bus) before any code; the core
  generated from la32sched.h; gate 1 18 / 18 slot for slot (30 230 frames). First synthesis missed timing (−1.06, then
  +0.57 ns), a redesign with operand registers +1.27 ns, merged 11-30. 12-06 a collision rule for CPU writes with the
  clock running [O]; a two-statement port write had turned the register file into flip-flops. Now 1 427 LUT,
  1 092 FF, 3 RAMB18, 1 DSP; gate 1 19 / 19.
- **Sources**: hdl/la32/README.md 1.1–1.3, 2.1–2.3, 3, 4.1–4.9, 6, 7; the LA32 block's design records (private: the first design on
  paper, the first build, the redesign); the brief "hdl-la32" (private).
- **Fig**: datapath block diagram; gate and resource table; slack history.
- **Risk**: the generated ROM package embeds Nuked's die tables: describe, don't print.

### 7.8 The /INT pin rule
- **Story**: on the stage-5 board the firmware stopped 50–56 s into a test song. /INT had followed the flag directly
  and could be high for only 10–21 clocks between a clear and the next report; the µPD78312's INTE0 noise remover
  needs two equal samples (33 clocks), lost the edge, `voice_start` waited for ever. Now /INT = the flag registered at
  slot starts (never high for less than 83 clocks; 86 first stated, corrected). Joined simulation: 6 of 8
  rounds hang with the old rule, 0 of 8 with the new. Emulator aligned 12-07. We decided: the rule stays [O]; the die photos
  could decide it, Nuked models a flag, not a pin.
- **Sources**: docs/la32_registers.md "Definitions of our own"; the stage-5 design record of the hang (private);
  hdl/la32/README.md 1.2; docs/upd78312/cpu.md 6.9.
- **Fig**: timing diagram old vs new rule: clear → test → pin, the 10-clock pulse, the noise remover's samples
  (TikZ, values from the doc; tb_s5int could produce it).
- **Risk**: the song was copyrighted: name the failure, not the song.

**LA32 [O]**: the chip's /INT mechanism (die could decide); same-clock collision rule; status bit 6; whether the chip
limits the running sum or only the output word; pan product wrap; slot-0 ring operand age; the loop19 start address
(docs/pcm_rom.md "to verify"); die photo licence.

## 8 The reverb chip: MB87126

### 8.1 The serial word port and what the firmware loads
- **Story**: what the CPU writes to IC9: first from emulator `--fx-log` sweeps and ROM tables (11-09/10), each claim
  checked against the commented firmware (11-28, sessions 12 / 12b). F800 = step number ("unit select" until 11-28:
  wrong); word 1 a 14-bit address; word 2 a coefficient m·4^(e−1)/2048 with odd parity, e = 0 a fine part; a
  configuration word with P0.3 = INCK low sets up the 128-step frame (found with the monitor EPROM, 11-13).
- **Sources**: docs/mb87126.md "Register writes", "Checked against the firmware's code", "Checked against the
  parameter code", "Reverb programs", "Configuration word (P0.3 low)"; model/tools/reverbprog.py.
- **Fig**: bit-field diagram of the 5-byte word (bytefield); table of step classes (record / dry path / fixed), step
  numbers only.
- **Risk**: **high**: no type records, EQ tables or ramprog *_program.json values; layout and address arithmetic in words.

### 8.2 Impulse responses and behavioural fits (first pass)
- **Story**: single clicks 4 s apart at balance 50, per type, deconvolved against the dry click (11-10): delay =
  write − read address (mod 16384), 8 early taps, six combs with a designed T60, the balance laws, ping-pong and
  stereo delay, gate types. Dead ends: the "0.885 hall level factor" was a wrong chip-clock ratio (fixed 11-11);
  reverbir.py's regularisation inflated responses 1.6×; a "wet low pass" vanished when the model went through the
  same analysis.
- **Sources**: docs/mb87126.md "Hardware impulse responses", "Reverb signal flow (fitted to the impulse
  responses)"; model/tools/reverbir.py, mb87126.py; model/emu/reverb.h.
- **Captures**: 2026-11-10/hw/reverb/ (rev01, rev01_bal*, rev03, rev06, rev08, rev11, rev12, rev15,
  rev16); hw/ref/dry_click*.
- **Fig**: measured vs model IR envelopes (reverbir.py --npy, mb87126.py --cmp); T60 per band; ping-pong echo train.
- **Risk**: medium: envelopes and derived numbers, no WAVs; prefer IRs of bench-built RAM programs (8.3).

### 8.3 Custom RAM programs and the DRAM step bus
- **Story**: the logic analyser on IC1 (11-11): 128 slots per frame, 104 with memory access, a step's access 2 slots
  later; one fixed program for every type, only the addresses change. Custom programs through the bulk-load
  handshake, rounds 1–5 (leave groups out, one coefficient zeroed per run, per-step activity) assigned the roles.
  Dead end: single-coefficient programs were silent ("every path needs two").
- **Sources**: docs/mb87126.md "Step program on the DRAM bus", "Custom programs in RAM"; model/tools/ramprog/mkbank.py,
  rx.py, round5.py, host_hs.py.
- **Captures**: 2026-11-11/scope/reverb_steps.json; 2026-11-11/ramprog/ (round1–5, r*_activity.json);
  model/tools/reverb_step_timing.json.
- **Fig**: 128-slot strip (R / W / refresh per step); per-step activity heat map (r4 / r5_activity.json).
- **Risk**: drop the address columns (firmware data); round banks derive from type 1: method only.

### 8.4 Arithmetic: product rule, word width, saturation, double precision
- **Story**: full-word DRAM captures (11-12/13): product = floor, +1 if negative, bit-exact on 25 704 values
  (truncation alone 98.3 %); 31 write formulas, 109 200 / 109 200. Correction: "sign kept, low 20 bits wrap" (11-12)
  was a probing artefact; 11-13 a 24-bit saturating word. High-EQ (11-13) and low-EQ (11-15) coefficients are double
  precision: the "unused" record words are fine parts. A store saturates the accumulator in place (11-15).
- **Sources**: docs/mb87126.md "DRAM data", "Arithmetic", "Word width and overflow", "Steps 13 / 53";
  ramprog/arith.py, sparse.py, rounding.py, verify.py, heqcheck.py, tonesteps.py, satcheck.py.
- **Captures**: 2026-11-12/dram/; 2026-11-13/hi/, fp/; 2026-11-15/reverb/sat_*.pkl.
- **Fig**: error histogram of floor / toward-zero vs the chosen rule; the W63 saturation trace (A_loud_13); pole
  radius of the high-EQ sections with and without fine parts.
- **Risk**: structure and counts, not coefficient values.

### 8.5 DAC bus, output stage, and the chorus inside the reverb's sums
- **Story**: DAC bus probed 11-12: six slots per frame, 20-bit words (16 + the IC11 nibble). Y3a / Y3b are the
  chorus's inputs; the chorus output returns into the reverb chip's dry sums (c21 / c61 × (256·out + 255)): not in
  series. An earlier test (Chorus 1, depth 0) had hidden this because L and R cancel; Chorus 2 confirmed it. Output
  stage 11-15: two products make the 20 bits (c41 / c01 word, c39 / c79 nibble), wet operands 2612 / 2612.
- **Sources**: docs/mb87126.md "Output stage", "DAC bus", "DAC output";
  docs/mb87137.md "DAC bus check", "Chorus arithmetic from the DAC bus"; ramprog/dacbus.py, rvdac.py, dacround.py.
- **Captures**: 2026-11-12/dac/ (A_ / B_ chord / idle, C_ch*, C_dim100_long*, I_bal*, I_om1–3,
  U_dimU, T_ty*); 2026-11-15/reverb/dac/ (base, iso, cross, wet0/1/x, wet_z5a, sum_fw).
- **Fig**: signal chain before (series) and after (✓ figures/signal-chain.tex is the after); frame diagram of the six
  DAC slots and IC17 strobes; LOWER[k] = UPPER[k−1] scatter (wet1).
- **Risk**: session2 / 3 captures are patch-derived audio: derived numbers only.

### 8.6 Step probing and the machine view (no read port)
- **Story**: IC9 has no data path back to the CPU; the step control inferred: one product per step added at c+1, a
  write stores the product of w−2, at least 5 accumulators (rvprog.py). Monitor probing (11-15) set unused
  coefficients one at a time: the second LA32 latches c11 / c31 / c51 / c71 (sampling an undriven bus), the four LA32
  word slots on the DR bus. R18 vs R0E decided on the last bench day (11-29).
- **Sources**: docs/mb87126.md "Machine: one product per step", "Step probing through the monitor";
  ramprog/rvprog.py, rvprobe.py.
- **Captures**: 2026-11-15/reverb/p00…p79_{a,b,c}.pkl, la32map_*.pkl + la32map.json; 2026-11-29/final/r18_*.raw.
- **Fig**: before / with / after a write change for one probe (p03); LA32 word slots on the frame (la32map.json).

### 8.7 Reference as a step machine and the VHDL core
- **Story**: 11-29, bench closed: the frame-formula core turned into a 128-row control table, emitted as the step ROM
  (mb87126_step_table.h, mb87126_step.h, REVERB_DUMP); undecidable points [O]. VHDL: one DSP48, one adder, 5
  accumulators, 6 operand registers; 438 LUT, 567 FF, 25 RAMB18, +2.9 ns, gates 1–5 pass; first build +0.26 ns, fixed
  by registering the read buses.
- **Sources**: docs/mb87126.md "Reference as a step machine"; the briefs "ref-reverb", "hdl-reverb" (private);
  hdl/mb87126/README.md §1–4, §7; the reverb block's design records (private: the first design on paper, the build).
- **Fig**: datapath block diagram (README §4); verification counts table (109 200, 114 576, 105 896, 2612,
  41 983 672); resources.
- **Risk**: the control table is our inference; gate 2 replays firmware patch-load words: do not print them.

**Reverb [O]**: accumulator width (28 vs 32); saturation of held sums S / T / U; W20 / W68 continuation; the
undriven-slot value; c00 and R76 unused; nibble bus-window timing; the configuration word's other bits; the hall
residual (type 1, 0.17–0.23 at 47–94 ms); RAM types 17–32 never dumped.

## 9 The chorus chip: MB87137

### 9.1 CPU interface, registers and the click method
- **Story**: registers (F000 / F001 / F007, 80–DF, 12-bit) from emulator sweeps (11-09). Single-partial click patches
  retriggered every 70 ms gave static IRs per type (clickir.py) and LFO tracks (clicktaps.py); scoring 1024 routing
  variants gave the routing equations. Checked against the firmware 11-28, two corrections (the output gain registers
  in separate-output mode; the block-2 depth byte of Chorus 2).
- **Sources**: docs/mb87137.md "CPU interface", "Register layout, checked against the parameter code", "Balance",
  "Signal structure", "Lower tone", "Click measurement"; model/tools/chorusregs.py, clickir.py, clicktaps.py,
  mb87137.py; model/emu/chorus.h.
- **Captures**: 2026-11-10/hw/chorus/ (interp_hi/lo, lfo_phase1–3, lower_s*, lower_mod, trem_d*).
- **Fig**: static IR stems per type, model vs measured; tremolo min / max vs 1 − D/2048.
- **Risk**: describe the law, not the per-type register table.

### 9.2 Clock, timing, and a measurement artefact
- **Story**: delays in whole samples at 32 kHz = 32.768 MHz / 1024; LFO base 0.097656 Hz per unit; depth in 1/8
  sample. The "LFO jumps" and a 4 % rate excess (11-10) were 60–66 ms audio blocks lost through USB redirection in
  the VM: recording moved to the host, a click check gates every session.
- **Sources**: docs/mb87137.md "Clock and timing", "Capture artifacts".
- **Captures**: 2026-11-10/hw/check/, hw/verify/; 2026-11-12/hw/check/.
- **Fig**: click-interval histogram VM vs host; an LFO delay track with the splices marked. (Also a method-chapter example.)

### 9.3 Delay memory (SRAM) bus: lines, taps, interpolation
- **Story**: IC7 under the logic analyser (11-11): 40 cycles per frame (32 reads, 8 writes), four 1024-sample lines,
  two taps × two samples, linear same-frame interpolation with complementary weights, phase accumulators stepped
  every 5 frames. Data lines (11-12): big-endian 16-bit words; Dimension line 2 = line 1.
- **Sources**: docs/mb87137.md "Delay memory bus", "Chorus arithmetic from the DAC bus";
  ramprog/srambus.py, combo.py.
- **Captures**: 2026-11-11/scope/ (chorus_sram_slots.json, d1–d3, e1–e4); 2026-11-12/sram/, combo/.
- **Fig**: SRAM cycle schedule on the 128-step grid; mirror-tap delay trajectories (e1–e4); fitted weight α per frame.

### 9.4 Exact arithmetic: 1023/1024, the last bit, the integer model
- **Story**: from the DAC bus (11-12) every product looked like ×1023/1024 with an unexplained last bit; log-domain
  and Booth / shift-add multipliers ruled out (6–75 % agreement). 11-13 the extra bit is a unity stage
  (x + 2·~(x>>11)) with up / down rounding (1830 / 1830); the same day a monitor bench gave one primitive,
  floor(c·y/2048), with tremolo, interpolation, feeds and D0–DF as a routing matrix (6902 / 6902). Output stage,
  saturation, LFO laws, output tremolo C0–C5 followed 11-14 (51 956 / 51 958, 14 168 / 14 168).
- **Sources**: docs/mb87137.md "Chorus arithmetic from the DAC bus", "Exact arithmetic at depth 0", "Bench through the
  monitor", "Output stage and LFOs"; model/emu/mb87137_int.h; ramprog/chorusfb.py, chorusint.py, mulcmp.py,
  chdacint.py, chlfo.py, chovf*.py, chwrap.py, mb87137int.py.
- **Captures**: 2026-11-13/chorus/; 2026-11-14/chorus/ (~1000 files).
- **Fig**: residual vs operand for the ×1023/1024 fit, then exact; the LFO triangle fold; the D0–DF routing matrix (16 × 16).

### 9.5 Write timing and pins
- **Story**: code through the monitor toggled registers at all frame phases; against the CPU's /WR (11-14): a
  deadline per register (63), no mixed products. At the pins: /DOE pulses at program addresses 21 / 61 (L then R), an
  offset-binary output word, SOUT a half-frame square wave. Withdrawn and redone (11-14/15): a pod on DR16 taken for
  SOUT, "R first".
- **Sources**: docs/mb87137.md "Write timing", "Pin-level interface"; ramprog/chtime.py, chwr.py;
  fw/remon/prog/chtoggle.asm, chpulse.asm.
- **Captures**: 2026-11-14/chorus/T_*.json, W_*.json, pins*; 2026-11-15/chorus/ow_*.pkl, sout_a.pkl.
- **Fig**: deadline vs step with the RAM cycles overlaid; /DOE + SOUT timing diagram.

### 9.6 The read port and the program ROM
- **Story**: 11-14 reading F000–F007 after a write to F007 returned the coefficient registers, 128 working cells
  and a 160 × 40-bit program ROM (first read as 39 bits until bit 7 of the last byte proved a cell column bit). The
  fetch field confirmed all 63 independently timed deadlines. chprog.py runs from the word bits alone: 45 274 /
  45 276 frames. Words 80–9F probably a test program.
- **Sources**: docs/mb87137.md "Read port and program ROM", "ROM interpreter in C++", "Open" / "Answered";
  ramprog/chrom.py, chprog.py, chprogcap.py; the brief "chorus-la32-close" (private).
- **Fig**: field map of the 40-bit word (bit positions only); datapath diagram (registers A, B, D, P, MD, Q, WD, G, L, R).
- **Risk**: **high**: never list ROM words (mb87137_rom.txt); fetch-order tables per block are borderline.

### 9.7 The VHDL chorus
- **Story**: the first FPGA block (11-29): the program machine with one DSP48, the ROM in block RAM shared with the
  read port. First build 575 LUT (a duplicated ROM); kept 410 LUT, 393 FF, 6 RAMB18, +2.2 ns. Gate 1 word for word
  against CHORUS_DUMP (2 777 600 words).
- **Sources**: hdl/mb87137/README.md §1–4, §7; the chorus block's design record (private); the brief "hdl-chorus" (private).
- **Fig**: resource table across variants.
- **Risk**: not the generated ROM package.

**Chorus [O]**: bits 17–19, 24, 25 and the duplicate A=P code; words 80–9F; the output-latch load point; LRS as word
select (untested); why cell reads disturb cells; LFO start phases.

## 10 Gate arrays and the board

### 10.1 IC28 as the CPU sees it
- **Story**: first known only from the firmware (a timed "busy" in the emulator, workarounds 60 / 61). A three-layout
  bench with probes on SCK / SXD prepared (11-28), replaced by a software-only round (we decided) because the clone
  has no such wire. Run 11-29 through a loaded routine (gaseq.asm) with predictions committed first: one
  report per F9BF read with a new INT2 edge each; answers 28.6–34.8 µs or 53.4–59.6 µs after F804 (tied to the
  frame); refused words dropped; bit 2 of F9BF is an event, not "LCD idle". The emulator's board model matched all 32
  logs the same day.
- **Sources**: docs/system.md §4.1; the briefs of the gate-array and LA32 rounds and of the board model (private);
  docs/tools.md "Gate array and LA32 bench round"; hdl/d550/README.md §1, §4.1.
- **Captures**: 2026-11-29/ga-sw/ (README; G1 INT2 fall, G6 null word, G3b_r2 read vs F800, G10 two
  reports, L1 / L2 LCD, L3 / L4 display length, C2, G5a–c + G5.wav, A1–A4b LA32 status).
- **Fig**: P2.2 (INT2) sample trains after F804 / F87F for G1, G6, L2 (step plot at 6.2 µs; gabench.py decode / show);
  state diagram of the report latch.

### 10.2 Panel, LCD, LEDs
- **Story**: key matrix 5 × 8, 36 keys, from the schematic as a table checked against the image and runs
  (check-fw-keys, the firmware source's step on the panel). LEDs are three CPU port pins, not IC28 outputs; the latches double as mode flags. LCD:
  an HD44780 behind IC28's buffer, R/W tied low, so IC28 paces the send: 23 µs + 62.3 µs per byte, from F840 to the
  last address written.
- **Sources**: docs/system.md §3.2, §4.1 rows F840 / F87F / F93F; docs/firmware.md "The key matrix", "What the
  firmware requires of the panel port, the LEDs and the LCD send"; the brief "fw-source-13" (private).
- **Captures**: ga-sw/L1–L4.json, L2_r2/, L3_r2/.
- **Fig**: LCD send time vs byte count (measured points + model line); 5 × 8 matrix diagram.
- **Risk**: no LCD init byte sequence or texts.

### 10.3 Tone RAM bank and IC27 (card)
- **Story**: the tone RAM's enable does not pass IC27 as once assumed: IC21b / IC16c / IC19b (corrected 11-28 in
  the firmware source's step on the card). IC27 shows one status byte at C3:BFFF; the empty slot reads F8H (10 / 10). Everything with a card stays
  open: no card on the bench.
- **Sources**: docs/system.md §3.1, §4.2; docs/firmware.md "The memory: tone RAM, card, bank switching", "What the
  firmware requires of the card and of IC27"; the brief "fw-source-14" (private).
- **Fig**: bank-decode logic (P0.7 / P0.5 / P0.6 → IC21b → RAM / card).

### 10.4 The reverb serial control
- **Story**: F800–F804 carry a step plus two words with odd parity, computed by the firmware; a write of F804 starts
  the transfer. P0.3 is the reverb chip's INCK, wired directly (the firmware source's step on the effect parameters). The wire protocol (SCK / SXD bit order)
  was deliberately never captured: the clone replaces the wire (say so). A refused word is never resent (bug B8).
- **Sources**: docs/system.md §4.1 row F800; docs/firmware.md "The effect chips"; docs/mb87126.md (word format).
- **Captures**: ga-sw/G1, G4, G4b, G5*, G6, G7.
- **Fig**: answer-time histogram (two clusters, one frame apart).

### 10.5 Analog output chain
- **Story**: from the schematic first; the 840 / 75 Hz dips were capture artefacts (11-09); the coupling
  high pass measured at 25 Hz (11-12); an indirect estimate said "flat to 11 kHz"; the direct A/B (12-07) showed
  +1.45 dB at 8 kHz and −4.7 dB at 15 kHz, the difference attributed to the undocumented TFB-3.
- **Sources**: docs/hardware.md "Analog output chain"; the record of the A/B of 2026-12-07 (private) result 3; the brief "audio-out-treble" (private).
- **Captures**: model/tools/audio_out/ab_treble_2026-12-07.json, _top.json (extracted: paper/data/treble-*.csv).
- **Fig**: ✓ treble figure (fig_treble.py); extend panel (b) with the instrument's chain and the TFB-3 remainder
  (hardware.md table). Decide whether the figure lives here or in chapter 12 (both reference it).

**Top-level [O]**: card behaviour T2–T6; IC28 wire protocol (dropped on purpose); order of two simultaneous reports;
wrong LCD characters with partly written buffers (L3); TFB-3's own response; the 15.9 kHz fit until a second take;
workarounds 3, 30 / 31, 62, 67; emulator differences C16, C17.

## 11 The FPGA clone

### 11.1 Platform and the system specification
- **Story**: whole system in VHDL decided 11-12; TE0890 S7 Mini (XC7S25, 8 MB HyperRAM) 11-16; the early ESP32 host
  and SD card dropped for a boot from the configuration flash. docs/system.md rewritten as a specification 11-29
  (budgets: 90 RAMB18, LUT / FF, pins, hierarchy, ports). Board test (UART echo, LCD) 12-03.
- **Sources**: docs/system.md §1, §2.2, §6.0.2–6.0.4, §6.1, §7.2, §7.3; hdl/boardtest/README.md; the project's logbook (private) "3. FPGA".
- **Data**: the build's utilisation report, build/hdl/stage5/reports/util_hier6.rpt (not committed; the committed extract is paper/data/clone-util.csv).
- **Fig**: hierarchy block diagram (system.md §7.2; extends signal-chain.tex); sample-frame slot table.

### 11.2 The blocks, each from its first design on paper
- **Story**: in the assessment's order: chorus and reverb (11-29), LA32 and bus / gate array (11-30), audio_out and
  keys (11-30), the CPU as a two-phase machine (12-01 … 12-05). Each against its own reference (CHORUS_DUMP, the
  reverb step machine, la32sched.h, the emulator's board model). Details stay in the chip chapters.
- **Sources**: hdl/mb87137, mb87126, la32, d550, upd78312 READMEs §1; the blocks' design records (private).
- **Fig**: LUT / FF / RAMB18 / DSP per block against the budget (stage5 README §8.2).

### 11.3 Memories: block RAM and HyperRAM
- **Story**: EPROM and mask ROM in block RAM (84 of 90 RAMB18 in stage 5); PCM ROMs, tone RAM and card in HyperRAM
  behind an arbiter (PCM > CPU > writer); the CPU waits through bus_wait. Board memory test 12-03: 191 passes, no PCM
  deadline miss.
- **Sources**: docs/system.md §6.2, §6.3, §7.8; hdl/hyperram/README.md §1, §3, §4; the HyperRAM block's design record of the controller (private).
- **Fig**: memory map block RAM vs HyperRAM; HyperRAM transactions per frame (system.md §6.3).

### 11.4 Boot from the SPI flash: no firmware or PCM in the bitstream (`sec:clone-boot`)
- **As written**: what the bitstream holds and does not (the chips' own ROM contents yes; firmware, PCM, user data
  no); into our code through /EA forced low, the boot ROM (3 522 bytes in 4 KiB, two RAMB18) and its registers at
  FC00-FC1F, "done" and the second reset; the turn from loader (the first form: window, CRC unit, 458.7 ms) to watcher
  once the flash CPU took the load; what the boot ROM decides (CARD + COPY, results 3-7 to the loader, three failures
  that stay in boot mode); the time to the instrument on the board (done 1.743 s, the firmware's first screen 1.98 s
  after the configuration; 3.4 s configuration at the default clock, about 0.4 s at 26 MHz computed, not measured);
  the configuration flash (IS25LP064A, the three swallowed clocks, UG470 p. 89, the address gate); the proof of
  absence (romcheck on build 5dd779d8: 50 cells, 13 non-zero, all ours; 751 probes, 249 runs; the planted build of
  stage 1). The flash CPU's side (the slot store, the loader's protocol) is chapter 12.
- **Figures and tables**: tab:clone-bootmap; fig:clone-boot-decide (`figures/clone-boot-decide.tex`, from the boot
  ROM's source); fig:clone-boot-timeline (`figures/clone-boot-timeline.tex` with the macros of
  `data/clone-boot-timeline.tex`, `tools/fig_clone_boot_timeline.py`, one power-on's
  debug-port capture of build dce8bc9f, outside the public tree); the romcheck counts as macros
  (`data/clone-boot-romcheck.tex`, `tools/fig_clone_boot_romcheck.py`, romcheck's log, outside the public tree).
- **Sources**: docs/system.md §7.1, §7.4, §7.4.1, §7.4.2 "The boot"; hdl/boot/README.md §1-5, §7, §8 (its §4 gives
  the build's 3 522 bytes); the board's procedure for the power-cut campaign (private) 3.3.5, 3.3.9; hdl/stage5/README.md §8.3.

### 11.5 Stages 1–5: growing the system on the board
- **Story**: stage 1 (CPU, bus, GA / LCD, HyperRAM, the monitor) 12-04/05; stage 2 + LA32, stage 3 + reverb and
  chorus, stage 4 + audio_out and I2S, all board gates passed 12-06; stage 5 runs the D-550's firmware (12-06), its
  debug stream judged against the emulator and the chain reference; stages 2–4 then superseded.
- **Sources**: hdl/stage1..5/README.md (heads, §1, §9); the stages' design records (private;
  stage 3: one frame by hand; stage 4: one stereo sample by hand).
- **Data**: stage2test 2 336 / 2 336, stage3test 2 600 / 2 600, stage4test 2 638 / 2 638.
- **Fig**: what each stage adds (stacked diagram); stage-5 utilisation (8 156 LUT, 6 225 FF, 84 RAMB18, 4 DSP).

### 11.6 The output: audio_out replaces the analog chain
- **Story**: the only place where the clone's output is not the original's bits: the analog chain (hold, TFB-3,
  treble boost, coupling) replaced by a 25 Hz high pass, a 3:2 interpolator to 48 kHz, I2S to a PCM5102, an R / L
  half-sample offset; raw 32 kHz as an option. Fitted to "flat ±1 dB to 11 kHz" first (11-30), refitted to the A/B 12-07.
- **Sources**: hdl/audio_out/README.md; the audio block's design records (private: the first design on paper, the build); docs/system.md §7.5;
  docs/hardware.md "Analog output chain".
- **Data**: hdl/audio_out/coef.txt, ref/coef_2026-11-30.txt.
- **Fig**: response of both coefficient sets (hdl/audio_out/tools/gen_coef.py).

## 12 The battery RAM in flash (`nvram.tex`, `ch:nvram`)

- **Sections as written**: 12.1 Why flash is not RAM (the firmware never saves; the flash's program / erase rules;
  three requirements); 12.2 Three forms of a controller (patched firmware that syncs, the writer as a state machine at
  4 350 LUT, the flash CPU on NEORV32 at 1 861 LUT in build c1b89c52; NEORV32 vs PicoRV32, SERV ruled out); 12.3 The
  slot store (80 slots, 65 records, header commit, one change one entry, the clean-erase signature, the taken mark, the
  format); 12.4 The save (write counters, 2 s quiet, snapshot and shadow, the power-fail input and its 30 ms deadline,
  three slots and the failure state); 12.5 The cards and the boot (the flash CPU's side of the boot; firmware starts
  about 1.74 s after the configuration); 12.6 The loader over MIDI (the boot ROM as relay, the protocol, the board:
  four images in 4 min 54 s, the PCM entry gap closed, 160 breaks in co-simulation); 12.7 The judge (nine
  statements, 97 scenarios, 25 778 cut cases and 100 000 random ones, 34 plants; three turns of the design); 12.8 The
  board: power cuts (315 cuts, 314 read back whole, each old or new; the residues against the model's classes; the
  power-fail pulse; the hold-up series not run); 12.9 What is open.
- **Figures and tables**: fig:nvram-block, fig:nvram-slot, fig:nvram-save, fig:nvram-loader (hand-drawn,
  `figures/nvram-*.tex`); tab:nvram-forms; tab:nvram-cuts (`data/nvram-cuts.tex`, `tools/fig_nvram_cuts.py`, the campaign's
  readbacks outside the public tree, bitstream 2d3464fd).
- **Sources**: docs/system.md 7.4.1, 7.4.2; fw/flash/README.md; hdl/flash_cpu/README.md; hdl/boot/README.md 4;
  the board's procedure for the power-cut campaign (private) 3; the stage-5 design record of the campaign (private).
- **Boundaries**: the boot ROM's side of the boot is 11.4; the check scheme and the board gate are 13.2 / 13.3; the
  patched firmware SI1 is 4.3.

## 12 Validation against the instrument (chapter 13 of the document)

### 12.1 Two references: the chain reference and the emulator
- **Story**: the stage-5 judge compares exactly (the design's own logged writes through la32sim --sched + s5chain +
  the audio_out model: four CRC32s equal) and against the emulator (MIDI OUT, tone RAM, register states at quiet
  points exactly; timing within limits). The 12-07 survey listed every emulator / clone difference by class and drove
  an alignment session.
- **Sources**: hdl/stage5/README.md §6.3–6.5 ("What the judge cannot show"); docs/emu-clone-differences.md;
  the brief "emu-clone-align" (private).
- **Fig**: the two-reference judge (TikZ); difference classes (counts).

### 12.2 (now 13.2) The board gate (rewritten; `sec:val-gate`)
- **As written**: one run with the board attached: the bitstream into the RAM (or a reboot from the flash), the start
  record's build identity, a 17 s MIDI session (RQ1, a chord on I-11, I-23, back to I-11, the battery RAM's save), three
  quiet points; the 19 checks (two on the stream, twelve against the emulator, one on the block records, four CRC32
  against the chain reference); the debug link (the byte CRC32 per block, three damaged captures = not judged; the VM's
  USB pass-through as the cause, the adapters on a separate small computer); results on build 5dd779d8: 19 / 19 from
  RAM (238 268 records, 566 blocks, 579 584 frames) and 19 / 19 after a reboot from the flash (664 blocks); the firmware
  in these runs was SI1, which the session cannot tell from the stock image; the planted builds shown once and removed.
- **Figures and tables**: fig:val-gate (`figures/validation-gate.tex`, hand-drawn); tab:val-gate
  (`data/validation-gate.tex`, `tools/fig_validation_gate.py`, the two run logs of build
  5dd779d8, outside the public tree).
- **Sources**: hdl/stage5/tools/s5board.py, s5ref.py, s5dbg.py; hdl/stage5/README.md 6.2-6.5, 7.3, 9.1, 9.2, 10.

### 12.2a (now 13.3) The checks as they stand (`sec:val-checks`)
- **As written**: the goal; the three levels (level 1: the build with timing, pins, romcheck and the flash CPU's LUT
  RAM bounds, the board gate, the A/B beside it; level 2: one line per folder touched, ten minutes, the joined boot the
  one exception at about twelve; 33 of 34 targets passed in 36.2 min on the final tree, the 34th once its synthesis
  reports were made; level 3: diagnostics); the rules (a check names its fault, fails when its bench fails, inputs
  outside the public tree end as not run, a plant shown once); what was retired; a check that passes only in an old
  tree (four found from a fresh copy); what the checks prove and what not.
- **Figures and tables**: tab:val-levels (`figures/validation-levels.tex`, hand-set from docs/checks.md); no script.
- **Sources**: docs/checks.md; private: the baseline run's logs (level 2, check-fcpu-rfcheck), the build log of 5dd779d8 and its
  romcheck log, the fresh tree's repairs in the repository's history.

### 12.3 The hang found by the test song
- **Story**: see 7.8 (the LA32 side); here the system view: the only system-level fault found, found by playing
  music, not by a gate; reproduced in a joined simulation, fixed, the song six times through. Whether the chip steps
  /INT by slot is [O].
- **Sources**: the stage-5 design record of the hang (private) §1–5; hdl/stage5/README.md §7.4, §9.1a; the review of the checks (private) §1 row 1.
- **Data**: the captures song_hang1.dbg, song_hang2.dbg (outside the public tree; decoded with the s5dbg.py of that time).
- **Fig**: the /INT figure of 7.8 (one figure, referenced from both).
- **Risk**: the song file was a commercial song: say "a commercial song file", no audio or MIDI.

### 12.4 The A/B bench: set-up and calibration
- **Story**: 12-07 the clone behind the D-550's MIDI THRU, all four outputs on one UMC404HD, the clone's debug stream
  recorded. Checked first: no L / R swap, polarity +0.97 … +0.997; interface and host clocks differ by ~230 ppm
  (fitted per take). Calibration: one dry SAW partial C2–C6 × 3; gains −2.385 / −3.671 dB, spread 0.02 dB.
- **Sources**: the record of the A/B of 2026-12-07 (private) "Set-up", "Data", "Results" 1–2; the A/B tool (private); the firmware bench tool (private; --ab, --dbg).
- **Captures**: 2026-12-07/ab-cal/ (cal.txt, mk.py, take1.*, cal.json).
- **Fig**: wiring diagram (TikZ); per-note harmonic levels D-550 vs clone (the A/B tool's cal).
- **Risk**: the base patch is the coverage build's p0.syx overridden to one SAW partial: a plain synth tone; say so.

### 12.5 Levels, envelopes, onsets over the factory bank
- **Story**: two takes of 64 patches × (C4, C2, chord), 384 rows: hold level median 0.01 dB (10–90 % ±1 dB), inside
  the takes' own 0.86 dB scatter; no repeating envelope difference; onsets +0.6 ms median (the main loop's phase).
  Line by line limited to ~3 dB by free-running LFOs and chorus; the 758 repeating lines agree to +0.02 dB median.
  Take 1 flawed (a lamp raised the floors, one recorder overrun).
- **Sources**: the record of the A/B of 2026-12-07 (private) "Results" 4–6, "Line by line", "Not judged yet".
- **Data**: the A/B's takes and comparisons (patches1.*, cmp12.json, lines12.json; outside the public tree).
- **Fig**: histogram / CDF of hold-level and onset differences (cmp12.json); line differences repeating vs not
  (lines12.json; script needed).
- **Risk**: **high**: factory-patch recordings: derived numbers only, no audio, no spectra of identifiable patches.

### 12.6 The treble: measured, attributed, refitted
- **Story**: the clone's treble −0.4 dB at 3 kHz, −1.45 dB at 8 kHz, −1.15 dB at 11 kHz, repeatable to 0.1 dB; hold and
  boost computed from the parts, the rest attributed to TFB-3; refit with 287 taps follows the instrument to ±0.04 dB
  up to 11 kHz, the whole set 1.45 dB lower for headroom. A record-time catch: the brief's flash setting was
  self-contradictory. The fit to 15.9 kHz stays [O] until a second take.
- **Sources**: the audio block's design record of the treble refit (private); hdl/audio_out/README.md; the record of the A/B of 2026-12-07 (private) result 3;
  the brief "audio-out-treble" (private).
- **Fig**: ✓ fig:treble; add (c) old vs new achieved response (gen_coef.py). Shared with 10.5.

### 12.7 Earlier comparisons: hardware vs emulator, the MIDI + audio items
- **Story**: before the clone, the capture tool and the firmware bench (play / emu; private) compared instrument and emulator: the 11-12 MIDI
  A/B found the reverb wrap; K1, K2, O59 (12-06) settled the LA32 slew / SMOOTH rules; O59 found the v1.02 firmware
  bug B14 (a wave at half length). The "models are judges" loop.
- **Sources**: the firmware bench list (private) "Results"; 2026-12-06/{k1,k2,o59}/README.md; docs/tools.md "Firmware bench".
- **Fig**: K2 edge slew bench vs model (k2/edges.py, cen.py); O59 note-length table.
- **Risk**: O59 plays a PCM wave: lengths only, no audio.

**Clone / validation [O]**: the refit not yet proven on the instrument (calibration take; bitstream d6831993 not
loaded); the clone's L / R 1.3 dB gap (cable swap not done); not played yet: a dry 64-patch walk, single partials,
PCM waves, velocity, the bender, a long song with the debug stream; take 2's debug stream unchecked; unexplained: a
−10 dB gesture on both units between takes, 360 Hz lines +8–10 dB in the clone, the band at 16 kHz; failure boots
not run as their own target; emulator-only / clone-only gaps (emu-clone-differences §H).

## Project timeline (for chapter 1 and a timeline figure)

| date | what |
|---|---|
| 11-09 (day 0) | repository started; PCM decoder, disassembler / tracer, MAME -022 adopted, emulator built, play screen, Nuked LA32 plays; the capture tool |
| 11-10 / 11 | reverb IRs, chorus clicks; logic analyser on the reverb DRAM and chorus SRAM buses; RAM reverb programs; VM audio losses found |
| 11-12 | DAC bus decoded (chorus returns into the reverb sums); reverb product rule; LA32 bit-exact via DRAM; reproducible renders; MIDI A/B finds the reverb wrap; whole system in VHDL decided |
| 11-13 | monitor EPROM on the D-550, mask ROM = MAME's; reverb 24-bit saturation; chorus integer model |
| 11-14 | 1681 instruction forms timed; first bus traces; chorus program ROM read out |
| 11-15 / 16 | LA32 verified through the monitor; reverb machine view; emulator cycle mode; system.md, TE0890 decided |
| 11-17 | state-level CPU VHDL withdrawn; machine on paper |
| 11-23 / 24 | firmware-source track: round trip, symbols, shift test, frozen |
| 11-26 | bench on a Raspberry Pi; probe set w17, structure round; interrupt captures |
| 11-27 / 28 | firmware bench round (B1–B3 …); NMI, INTE2, PSW latch; peripherals; firmware sessions 12–14 |
| 11-29 | last CPU and gate-array rounds; assessment; chorus and reverb VHDL; scheduled LA32 reference |
| 11-30 | LA32, bus / GA, audio_out, keys VHDL; transcribed CPU core withdrawn; 15 CPU questions decided |
| 12-01 … 05 | two-phase CPU core and fixes; board test, HyperRAM test; boot from flash; stage 1; tools-honest review |
| 12-06 | stages 2–5 on the board; the hang and its fix; board gate 18 / 18; K1 / K2 / O59; firmware track closed; scope bench closed |
| 12-07 | emulator aligned; first A/B vs the D-550; treble refit; new check scheme; bench taken down; paper skeleton |
| 12-07 (evening) | second A/B: each partial alone, the output high pass 19.93 Hz, the treble refit confirmed |
| 12-08 … 12-14 | the battery RAM in flash: the flash CPU (NEORV32), the slot store, its judge; the boot load moved to the flash CPU; the MIDI loader; power cuts on the board (12-13); merged |
| 12-14 | the CPU's A/D converter; the volume; the firmware annotation at level C and the patched firmware SI1 |
| 12-15 / 16 | chip data as VHDL sources; stages 2–4 deleted; the INT2 release and the chorus port rule decided; every check run once on the final tree |

## Next

- The four new pieces and the closing pass are done.
- The figure scripts must keep running from a fresh tree: `make paper-data` twice leaves `paper/data` unchanged.

## Corrections reported by the chapter sessions (the sources win, the chapters follow them)

- 7.4: "68 / 69" is the figure of the first verification; docs/la32_registers.md's per-block table sums to 59 / 60. The chapter gives
  68 / 69 without per-block counts.
- 7.5: neighbours fail by 9–253× the spread (fit_move.json unrounded), not 8–250×.
- 7.8: the "two equal samples" rule was measured on INTE2 (q54) and assumed for INTE0; the manual (cpu.md 6.9) says
  "three system clocks". The fix was committed before the reproduction.
- 8.1: "unit select" started on the first day.
- 8.2: the dry reference of the reverb captures is hw/ref/dry_click_slow, not dry_click.
- 8.5: the wet operands are 158 / 158 frames per window; 2612 / 2612 is dacround.py's output-rounding count.
- 8.7: the first reverb build met timing (+0.257 ns) but missed the +1.5 ns margin; registering the read buses gave
  +2.912 ns and 563 → 438 LUT.
- Hall residual: quote the 0.67–0.85 correlation at 47–94 ms; 0.17–0.23 is another window and definition.
- 9.2: the wrong claim and its two corrections were all made on the second day (11-10).
- 9.3: the weight resolution dates from 11-11.
- 9.4: "6–75 %" is two results: multiplier forms 6–68 %, log / exp models 64–75 %.
- 9.5: the first SOUT claim (11-14) was made with the pod not connected; it was withdrawn before the
  DR16 finding.
- 9.6: the read-port rule dates from 11-15, then the cells.
