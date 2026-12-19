<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `hdl/stage2`: what is left of the second-stage top level (the LA32 joined)

This file describes the current state.

Stage 2 was stage 1 with the LA32 (`hdl/la32`) joined, the PCM ROMs loaded from the flash and a test block that let the
host judge the LA32's output words against the scheduled reference. **Retired**: the full design
(`hdl/vhla_synth`) is the design. Stage 2's top level, core, build, joined simulation, board gate and their tools are
deleted; what stays here is what the full design shares by reference.

Checks: no level-2 line; level 3: `docs/checks.md` (`check-hdl-stage2-unit`). The PCM images are tested by the full design's
gates (level-2 line `synth`).

## 1. The units and who uses them

| Unit | What it is | Used by |
|---|---|---|
| `tools/s2images.py` | the PCM images for the flash (4.2) | the Makefile's `S2_PCM`: the full design's flash data (`build/boot/flash_s5.bin`), `check-hdl-synth-fw`, `check-hdl-stage2-unit` |
| `rtl/stage2_test.vhd` | the stage-2 test block: the LA32's `ce` and reset, the output capture, the PCM watch (6) | `tb/tb_s2test.vhd` only (no top level places it any more) |
| `tb/tb_s2test.vhd`, `tools/s2unit.py` | the unit bench of `stage2_test` and its judge (7.4) | `check-hdl-stage2-unit` |
| `tools/s2pre.asm` | the LA32 preamble, a routine for the monitor `fw/remon` (6.2) | `build/hdl/stage2/s2pre.bin`, read by `stage2test.py` and `s2precheck.py` |
| `tools/stage2test.py` | the stage-2 host test; of it only `--preamble-check` and `pre_script` are live (7.4) | `check-hdl-stage2-unit`, `s2precheck.py` |
| `tools/s2precheck.py` | the preamble routine against the reference's script in the emulator (7.4) | `check-hdl-stage2-unit` |
| `tools/board.py` | the board plants' verdict function and its self-test on made-up runs (7.3) | `check-hdl-stage2-unit` (`selftest`) |

The LA32 takes a CPU write in any clock, with no wait and no busy bit (`hdl/la32/README.md` 1.3): the preamble and the
stepped mode below rely on it.

## 4. Memory

### 4.2 The PCM images (`tools/s2images.py`)

The PCM ROMs (inputs outside the repository, `D50-PCM-ROM-A-IC30.bin` and `D50-PCM-ROM-B-IC29.bin`) are each a 512 KiB dump of a
256 KiB chip read twice (`docs/pcm_rom.md`). `s2images.py OUTDIR` checks that the two halves are equal (it stops
otherwise) and writes the chips: `s2_pcma.bin`, `s2_pcmb.bin` (256 KiB each; CRC32 1461c0fb and e50599bf) and their
first 8 KiB, `s2_pcma8k.bin`, `s2_pcmb8k.bin`. The boot loads PCM A to HyperRAM 040000H and PCM B to 080000H
(`docs/system.md` 6.2: the LA32's byte address unchanged).

**No Roland bytes in the bitstream**: the PCM ROMs, like the mask ROM and the EPROM image, are flash data only; stage
5's romcheck probes them (`hdl/vhla_synth/README.md` 8.3).

## 6. The test block (`rtl/stage2_test.vhd`)

A test block outside `d550_bus` on the outside-device select `xt_sel` (FD00-FD3F); not part of the D-550. Its
behaviour is the rule below; the VHDL's header has the same register list.

### 6.1 The registers (FD00-FD3F)

| Address | R / W | Content |
|---|---|---|
| FD00, FD01 | R | 53H, 32H ("S2"); a read of FD00 takes the snapshot FD06-FD1F show |
| FD02 | R / W | control: bit 0 stepped mode (0: free run, the reset state), bit 1 capture on, bit 2 the LA32 held in reset |
| FD03 | W | bit 0: clear the PCM counters and flags, the CPU's HyperRAM counters, the /INT count; bit 1: clear the capture (CRC32 := FFFFFFFFH, frames 0, the buffer's pointer 0) |
| FD04 | R | live: bit 0 HyperRAM ready, 1 boot done, 2 the controller's err, 3 a run pending or under way or its last CRC32 not complete (stepped mode), 4 PCM deadline miss, 5 PCM order error, 6 the LA32's ce now, 7 /INT low |
| FD05 | R / W | the test's card register (as stage 1) |
| FD06, FD07 | R | the largest PCM latency of word 1, word 2 (clocks, the LA32's request to the answer) |
| FD08-FD0A | R | pairs answered (24 bits) |
| FD0B | R | 00H (no data check: the PCM data are judged by the words) |
| FD0C, FD0D | R | PCM deadline misses (word 1 > 74, word 2 > 73 clocks), order errors (saturating) |
| FD0E-FD1F | R | as stage 1 (CR0, the CPU's HyperRAM reads by wait states, writes, the largest answer time, ID0) |
| FD20-FD27 | R | the boot (as stage 1) |
| FD28-FD2B | R | the CRC32 (zlib, the final value, low byte first); a read of FD28 takes the snapshot FD28-FD30 show |
| FD2C-FD2E | R | frames captured (24 bits) |
| FD2F, FD30 | R / W | read: frames left; write: the frames to run in stepped mode (FD2F first, FD30 loads; taken at the next frame start) |
| FD31, FD32 | W | the buffer's read index (10 bits: frame x 4 + word) |
| FD33, FD34 | R | the word at the index (low, high; a read of FD34 moves the index on) |
| FD35-FD38 | R | the build identity (`BUILD_ID`, low byte first) |
| FD39 | R | the LA32's /INT falls (saturating; cleared by FD03 bit 0) |

**FD04 bit 3 covers the CRC32's computation** (64 clocks behind the last frame): a snapshot taken as soon as the bit
clears reads the complete CRC32. The unit bench found the first form, which cleared the bit before the CRC32 was done.

### 6.2 Stepping by whole frames, the capture, the preamble

**Why**: the firmware's ten words of one note lie within 0.2 ms; through the monitor the same words travel as one
`poke` message (about 60 bytes on MIDI: 19 ms) and are written a few microseconds apart, so they land in frames the
monitor's reception decides, and the ramps (files 0 / 2) start moving in the frame their word lands. A capture
"started by a write" with the LA32 running cannot be exact.

**The rule**: the LA32's `ce` (its own port for this: `hdl/la32/README.md` 1.3) comes from the test block. In
**stepped mode** it changes only in the clock behind a frame start, so the LA32 stands between slot 31 and slot 0 and
resumes at a frame start: a CPU write made while it stands acts from the next frame's clock 0, as the reference's
writes between frames (`la32sim`'s `b` / `w` lines before `run N`). The host writes a chunk of writes, asks for N
frames (FD2F / FD30), waits for FD04 bit 3 to clear, and so on; the words of every frame the LA32 runs go into a CRC32
(zlib's, the four words in order 0-3, each low byte first) and the first 256 frames into the buffer. **The result
depends only on the chunks and their frame counts**, not on when within a stand a write arrived. What it cannot show
is a write landing mid-frame (the LA32 block's collision bench covers mid-slot writes, `hdl/la32/README.md` 2.3).

**The preamble** (`tools/s2pre.asm`, loaded with `write` and run with `call`) brings the LA32 into the state a fresh
reference has after the same writes: stepped mode with the LA32 held in reset (its registers then equal a fresh
reference's), one frame to arm it (it starts at a frame start it sees with `ce` high and then stands at slot 0 clock
0), every register-file word written (files 0 and 2: 00FFH, towards 0 down at the fastest rate: from any level the
ramp passes below zero within 141 frames and its arrival sets the level to 0 and clears the low 16 bits; WAVE 0, PITCH
8000H, CTRL 0; file 5: the targets 8000H / 8000H / F5FFH, the unused entries 0, the working copies 4000H / 4000H /
7AFFH), 160 frames, files 0-4 again (the ramps at speed 0, PITCH FFFFH: held, the phase 0 and the levels cleared), 2
frames (the ring store is then silent). After it the state RAM, the ring store, the register file and the registers
are the reference's after the same writes from its constructor; the reference's script starts with the same writes
(`stage2test.py pre_script`). INTV may differ (the order of the 32 arrivals depends on the levels before): it reaches
no word, and every later write clears INTF in both.

Restriction: **the preamble writes the LA32's working copies** (file 5 entries 8g + 5 .. 7) directly, which the
firmware never does (it writes the targets only); needed so that the reference and the design start equal.

## 7. Checks

### 7.3 The board plants' verdict (`tools/board.py`)

The verdict function of the deleted design's three board plants (1: the arbiter serves the CPU before the LA32's PCM;
2: the capture one frame late; 3: the LA32's /INT not wired) with their expected diagnostics; `board.py selftest`
judges made-up runs. Plant 2's form is the unit bench's `STALE` run (7.4).

### 7.4 The unit check (`check-hdl-stage2-unit`, level 3, seconds)

- `tb/tb_s2test.vhd` with `tools/s2unit.py`: `stage2_test` alone with a stand-in of the LA32's words (latched in a
  frame start's clock with `ce` high: a known function of the frames it ran) and the CPU's bus cycles: free run after
  reset, stepped mode with the LA32 in reset, no frame before a count, a count of 5 runs exactly 5 frames and a second
  of 3 exactly 3 (FD04 bit 3 while pending, running or the last CRC32 not complete), the frame count, the CRC32
  against zlib, the buffer's 8 frames, the build identity, the /INT falls, free run again; then with `STALE` (the
  words taken one clock early): the buffer and the CRC32 one frame late.
- `stage2test.py --preamble-check`: from three unlike histories (`checkla32.py`'s fuzz scripts) then the core's reset
  and the preamble, a note start's 32 frames equal a fresh reference's; and the same once through the LA32 core
  (`hdl/la32`'s bench), slot for slot. It shows that the preamble determines every state the words depend on.
- `tools/s2precheck.py`: the routine `s2pre.bin` in the emulator (`build/d550emu` with the monitor, its waits made
  empty), its LA32 write log against the reference's script: equal, in order. It found that a first form wrote every
  file into file 0 (`inc r7` taken for H: on the 78K/3 R7 is a register of RP3, HL is RP7).
- `board.py selftest` (7.3).

## 11. Differences with `docs/system.md`

The design's other items were folded into `docs/system.md` and the blocks' READMEs. Two still hold for the full design:

1. **The LA32's output port** is four held words `la_word(0 to 3)`, wired directly to the reverb (`docs/system.md`
   7.3.2, 7.3.3), not the `la_word` / `la_slot` / `la_strobe` form first described.
7. **`docs/system.md` 6.2 "the rest zero"** for the HyperRAM's 000000-0FFFFF outside the PCM ROMs: nothing writes zero
   there (the boot loads only the images); the RAM holds what it holds after power-up. Nothing reads it (the
   firmware's waves lie in 040000-0BFFFF), so the statement is untested rather than wrong; the reference (`la32sim`)
   has zero there.
