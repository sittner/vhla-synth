<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# MB87126 (reverb) in VHDL

This file describes the current state.

The reverb chip of the D-550 as the step machine of its control table: 128 steps per frame, one control row per step,
one multiplier, one adder, 5 accumulators, 6 operand registers, a coefficient / address memory written by the CPU side,
and a synchronous port to the 16 K × 24 working memory. Reference: the C++ step
machine `model/emu/mb87126_step.h` (table `model/emu/mb87126_step_table.h`, emitted by
`model/tools/ramprog/rvprog.py`) and its per-step dump (`REVERB_DUMP`, 21 fields; `docs/mb87126.md`, "Reference as a
step machine").

## 1. What the core is

### 1.1 What was built: the files

| File | Content |
|---|---|
| `rtl/mb87126.vhd` | the core: control row register `C` (the ROM read at the step boundary; Vivado keeps the ROM in LUTs), coefficient / address memory (one RAMB18, simple dual port, read first), one accumulator read bus with one saturator, one operand read bus, one adder (also the store's write-back), one multiplier (DSP48E1 with A, B and P registers), the registers of section 4.2, the word port, the memory port, `frame_sync` |
| `rtl/mb87126_pkg.vhd` | the accumulator / operand array types and the debug record (the dump's fields); nothing in synthesis uses the record |
| `rtl/mb87126_mem.vhd` | the working memory, 16 K × 24, synchronous, read data held while not enabled (inferred block RAM: 12 RAMB36 = 24 RAMB18) |
| `rtl/mb87126_wrap.vhd` | core + memory: the unit section 3 counts |
| `rtl/mb87126_rom_pkg.vhd` | the control ROM (128 × 33): a source of the design, committed (below) |
| `tools/gen_rom.py` | rvprog.py's control table → the package, with the checks of sections 4.3 / 4.5 and the check that the C++ reference's `mb87126_step_table.h` is the same table |
| `tools/tbrun.py` | gate 1 (cases, FIFO from `build/rvstep_check dump` through a counter into GHDL), gate 2 (the firmware's patch load from an emulator run) |
| `tb/tb_mb87126_dump.vhd` | the testbench: stimulus per frame (outside words, writes), the dump compared after every step |

**The control ROM's data.** `rtl/mb87126_rom_pkg.vhd` is generated from `model/tools/ramprog/rvprog.py`'s control
table (the one source `model/emu/mb87126_step_table.h` is emitted from) and committed as a source: every build reads
it from `rtl/`, none runs the generator. `make check-mb87126-pkg` (level 2, line `reverb`) generates it into
`build/hdl/mb87126/pkg` and requires the committed file to be the same, byte for byte (`model/tools/pkgcmp.py`;
nothing private is needed). After a change of the table or of the generator: `make write-chip-pkgs`, then commit the
package.

Outside the block (tools, no model changed): `d550emu`'s `REVERB_SCRIPT=FILE` (every word the
step machine takes and every frame's outside words, in the script format of `rvstep_check dump`; logging only), and
`rvstep_check lock SETS FRAMES SEED PREFIX`, which writes the inputs of its random sets as such scripts (the same
draws; without PREFIX unchanged).

### 1.2 Ports

Ports: `clk`, `rst` (synchronous, registers only), `step_ce` (high in the step's last clock; at least 7 clocks per
step), `frame_sync` (**output**, high during step 7F), the word port (`wr`, `wr_step`, `word1`, `word2`), the outside
words `la32_l2`, `la32_l1`, `la32_u2`, `la32_u1`, `chorus_l`, `chorus_r` (two's complement, held by their producers,
read in the X slots of steps 0D / 2D / 4D / 6D / 1F / 5F), `dcbus` with `y3a_stb` / `y3b_stb`, `dac_lower` /
`dac_upper` (20 bits) with `dac_lower_stb` / `dac_upper_stb`, the memory port (`ram_en`, `ram_we`, `ram_addr` 14,
`ram_wdata` / `ram_rdata` 24), `dbg`. No generics.

### 1.3 Interfaces

- `frame_sync` (output): high during step 7F. The chorus samples it with `step_ce` and starts its word 00 with this
  chip's step 00: the two chips count the same 128 steps in phase (`docs/mb87137.md`, "Pin-level interface": the
  chorus's /DOE at its program addresses 21 / 61 is the slot of this chip's steps 1F / 5F, read at 21 / 61).
- The LA32's four words (16-bit two's complement, held by the LA32 core): read in the X slots of steps 0D (lower
  partial 2), 2D (lower 1), 4D (upper 2), 6D (upper 1); the memory path makes them 256 · s + 255 (DR23 … DR8 = the
  word, DR7 … DR0 ones). On the DRAM bus bit 23 is inverted for every word, stored or outside; inside the FPGA the
  memory keeps two's complement, so there is no inversion anywhere. Not saturated here (the LA32's job).
- The chorus: `out_l` / `out_r` of the chorus core (its output latches, loaded at its word 7F) read in the X slots of
  steps 1F / 5F (the chip's /DOE reads at 21 / 61). The send words: the DAC bus `dcbus` with `y3a_stb` / `y3b_stb`,
  one clock each, when the stores 39 / 79 have put Y3a / Y3b on it; the chorus latches `x_lo` / `x_up` from `dcbus` on
  them. On the board INCK takes them at 3C / 7C (bus slot 39 + 2); the chorus program reads its inputs only in words
  63 … 77, so latching at 39 / 79 gives the same words.
- The DAC: `dac_lower`, `dac_upper` (20 bits, word << 4 | nibble), each with a one-clock strobe when the word store
  (03 / 43) completes it.
- The memory: `ram_en`, `ram_we`, `ram_addr` (14), `ram_wdata` (24), `ram_rdata` (24): one access per step at ph 5,
  read data registered in the memory and held while `ram_en` is low (`mb87126_mem`, 16 K × 24, inferred block RAM).
- Reset (`rst`, synchronous): registers as the reference's constructor (all zero; s = 7F and n = all ones so the
  first `step_ce` starts step 00 of frame 0). Coefficient / address memory and working memory: zero as initial
  contents (configuration), not cleared by `rst` (as the chorus).
- The debug record `dbg` (the dump's fields, and `cw` = the register `CW`): read only by test benches (`hdl/d550`'s
  gate 3 reads `cw`, `s`, `n`); `mb87126_wrap` leaves it open, synthesis removes it.

### 1.4 The CPU side and writes while running

A word port: `wr` (one-clock strobe), `wr_step`, `word1` (address), `word2` (coefficient). Both words of a step are one
28-bit word of the coefficient / address memory and are written in the strobe's clock, so a step's product and
address never see half a write. The core reads step s's word in the clock of the `step_ce` that starts step s; a
write in that same clock is not seen (read first), a write in any earlier clock is. The reference applies writes
between frames: a word written during step 7F (any clock after the `step_ce` that starts 7F, up to and not
including the one that starts 00) acts from step 00 of the next frame, which is where the reference's write acts;
written for step 7F itself during step 7F, it acts in the next frame's 7F, as in the reference. The gate array block
presents words in that window (the firmware sends at most one word per frame); anywhere else a word acts from the
next read of its step.

### 1.5 Port conventions for the LA32 block and the top level (proposals)

- The LA32 reference (main, `docs/la32_registers.md`) presents four 16-bit words, two's complement, saturated, latched
  once per frame, `la_slot` 0-3 = out2-B (lower partial 2) / out0-A (lower 1) / out2-A (upper 2) / out0-B (upper 1).
  These are this core's `la32_l2` / `la32_l1` / `la32_u2` / `la32_u1`, read at steps 0D / 2D / 4D / 6D: the same four
  words in the same order (slot k ↔ step 0D + 20h · k).
- One `step_ce` for both effect chips and the LA32's word hand-over; the reverb core is the frame master
  (`frame_sync` high during its step 7F → the chorus's `frame_sync` input).
- The LA32 block holds its four output words (16-bit two's complement, saturated there) in registers that the reverb
  reads at its steps 0D / 2D / 4D / 6D; it updates them outside those steps (or all four once per frame, e.g. at the
  reverb's step 7F) so that the four words of one frame belong together. Which LA32 frame they are is the top level's
  phase decision (`docs/mb87126.md`, [O]).
- Chorus wiring: `chorus.x_lo <= dcbus`, `x_lo_stb <= y3a_stb`, `x_up <= dcbus`, `x_up_stb <= y3b_stb`;
  `reverb.chorus_l <= chorus.out_l`, `chorus_r <= chorus.out_r`.
- The gate array block drives the word port: one `wr` per accepted word, presented during the reverb's step 7F for
  frame-exact equality with the reference (section 1.4); parity and the answer stay in the gate array block.
- The audio path takes `dac_lower` / `dac_upper` on their strobes (once per frame each).

## 2. The gates

Checks: `docs/checks.md`, level-2 line `reverb`. The testbench compares the core step for step with the C++ step
machine's dump (gate 1: random programs and emulator runs) and, at 24 clocks per step, while the firmware loads a patch
(gate 2: writes while running, section 1.4).

## 3. Limits and the synthesis numbers

The block's own synthesis (Vivado 2026.1, out of context, xc7s25ftgb196-1, 10.173 ns, synthesis + place + route;
`mb87126_wrap`, the core with its working memory, as the unit), the run of 2026-11-29; a rerun
with `dbg.cw` (the run of 2026-12-03) gave the same numbers. In the whole design the core is counted by `make stage5-build`
(`build/hdl/stage5/reports/util_hier6.rpt`, instance `u_rv`).

| Resource | Expected before coding | **As built** (read buses registered) | Bound |
|---|---|---|---|
| LUT | ≈ 480 | **438** (all logic, 0 distributed RAM) | ≈ 700 |
| FF | ≈ 500 | **567** | ≈ 600 |
| RAMB18 | 25 | **25** (12 RAMB36 memory + 1 RAMB18 coefficient / address) | 25 |
| DSP48 | 1 | **1** (A, B, P registers; no M) | 1 |
| worst slack | | **+2.912 ns** (`ab_r` → saturator → adder input → 32-bit adder → accumulator, 7.0 ns) | ≥ +1.5 ns (supervisor) |

The control ROM stays in LUTs without an attribute; the coefficient / address memory has `ram_style = block`. Where
the estimate's LUTs and FFs go:

| Resource | Expected | Bound (brief) | Where |
|---|---|---|---|
| DSP48 | 1 | 1 | the multiplier (A 25, B 18; A / B / M / P registers inside) |
| RAMB18 | 24 + 1 | 24 + 1 | the working memory 16 K × 24 (24 RAMB18, in the wrapper); the coefficient / address memory 128 × 28 (1 RAMB18, simple dual port); the control ROM in LUTs |
| LUT | ≈ 480 | ≈ 700 | control ROM ≈ 60 (128 × 33, several fields constant or sparse); accumulator read bus 5:1 × 32 ≈ 60; saturator ≈ 30; operand read bus 6:1 × 24 ≈ 45; DSP A select ≈ 24; B shift ≈ 18; product select ≈ 25; adder X select ≈ 35; adder 32; operand write bus 3:1 × 24 ≈ 24; outside-word select 8:1 × 16 ≈ 30; DAC-bus select ≈ 16; cell adder 14; decodes, enables, counters ≈ 60 |
| FF | ≈ 500 | ≈ 600 | accumulators 160, operand registers 144, C 33, stv 24, dc 16, nibbles 8, DAC values 40, cell 14, xw 16, counters / phase 25, pe0 / strobes / frame_sync ≈ 8 (the DSP's and the memories' registers are inside them) |

## 4. Reference

### 4.1 What the reference does in one step, and the order

`Mb87126Step::step(s, bus)` at step s (row r = ROWS[s]):
1. loads due now: the bus word of step s − 2 into operand register `rp[0].reg`, then the stored value of step s − 1
   into `wf.reg` (the second wins if both name one register; the table never does: 17 steps have both, 0 the same
   register);
2. the store: v = acc[r.st]; if r.sat: v = sat24(v) and acc[r.st] = v (in place); a write step with `ld` queues v for
   s + 1;
3. the product of this step: P = prod(c_s, operand), operand = opr[r.src] or sat24(acc[r.src]) (the accumulator as it
   stands at the start of the step);
4. the add of the product of step s − 1 (its dst / mode travelled with it in the struct `P`): acc[dst] += P, = P,
   = opr[mi] + P, = sat24(acc[mi]) + P; the accumulator as the store left it (so W68 continues W64's saturated sum);
5. a read or outside word (R / X with `ld`) is queued for s + 2.
`frame()` around it: the cell (addr[s] + n) mod 16384, the memory read before / write after `step()`, the outside
words in the X slots by step number, the DAC-bus register and the board's latches by step number.

### 4.2 Registers (widths and what loads them)

| Register | Width | Loaded by | Why this width |
|---|---|---|---|
| `acc0` … `acc4` | 32 signed | the adder, at the add of a step (row: `aen`, `adst`), and the store's write-back of the saturated value (row: `st`, `sat`) | the longest sum (W5A, 11 products of at most 2^27 plus a plain term of 2^23) < 2^31: 32 bits cannot overflow; the data do not tell 28 from 32 [O, as `docs/mb87126.md`] |
| `opr0` … `opr5` | 24 signed | the bus word of the step before (row: `ldr`, `lx`), the stored value of this step (row: `ldw`) | memory word |
| product | 42 in the DSP's P register; 29 used | the multiplier, once per step | 24 × 18 bits; P = q >> 13 (≤ 2^27 in size: 29 bits signed) or q >> 21 (e = 0) |
| `pe0` | 1 | with the product: the step's e = 0 | selects >> 21 for the add of the next step |
| `stv` (store value) | 24 | sat24(acc[st]) at the store | memory write data, the `ldw` load, the DAC-bus word |
| `cell` | 14 | addr(s) + n | memory address |
| `xw` (outside word) | 16 | the selected outside word in an X step (row: `xsel`) | the 16-bit word on DR23 … DR8; DR7 … DR0 read as ones |
| `dc` (DAC bus) | 16 | the six DAC-bus stores (row: `dcd`): bits 23 … 8 of the saturated value, or (nibble stores, `sat` = 0) the sign and bits 22 … 8 unsaturated | the DC bus |
| `nib_u`, `nib_l` | 4 each | the nibble stores (IC11 on the board) | |
| `dac_u`, `dac_l` | 20 each | the word stores: dc << 4 \| nibble | the PCM54 + IC11 value |
| `C` (control row) | 33 | the control ROM at the step boundary | section 4.3 |
| `CW` (coefficient & address) | 28 | the coefficient / address memory at the step boundary | 14 + 14 |
| `s` (step counter) | 7 | + 1 per step | |
| `n` (frame counter) | 14 | + 1 when s wraps | only (addr + n) mod 16384 is used |
| `ph` (phase in the step) | 3 | counts the clocks of a step, stops at 6 | section 4.5 |
| `frame_sync` | 1 | high during step 7F (the counter's terminal count) | the chorus starts its word 00 with step 00 |

As built, two more: `ab_r` (32, the accumulator read bus) and `ob_r` (24, the operand read bus), each loaded one clock
before its use (section 4.5).

### 4.3 The control row (the control ROM: 128 rows × 33 bits)

The C++ row (`mb87126::Row`) describes step s's product and leaves the add of that product, and the loads of its
read, to the next steps through pipeline structs (`P`, `rp[]`, `wf`). The VHDL's row describes **what happens in its
own step**: `gen_rom.py` moves the add fields of row s − 1 into row s and the load of the read of step s − 1 into
row s (a re-timing of the same table, no new information). Fields:

| Field | Bits | Meaning |
|---|---|---|
| `mem` | 2 | the step's memory slot: 0 refresh, 1 read, 2 write, 3 outside word (X) |
| `xsel` | 3 | X step: 0 LA32 lower partial 2, 1 lower partial 1, 2 upper partial 2, 3 upper partial 1, 4 chorus L, 5 chorus R, 7 undriven |
| `ldr` | 3 | operand register loaded (at the end of this step) with the bus word of step s − 1; 7 none |
| `lx` | 1 | that bus word is the outside word (step s − 1 was X), else the memory read |
| `ldw` | 3 | operand register loaded (at the end of this step) with this step's stored value; 7 none |
| `srck`, `src` | 2 + 3 | the product's operand: 0 none, 1 operand register `src`, 2 accumulator `src` (through the saturator) |
| `aen` | 1 | the add of the product of step s − 1 happens in this step |
| `adst` | 3 | its accumulator |
| `axk`, `axi` | 2 + 3 | the adder's other input: 0 zero (`= P`), 1 accumulator `axi` = `adst` (`+= P`), 2 operand register `axi` (`= opr + P`), 3 accumulator `axi` through the saturator (`= acc + P`) |
| `st` | 3 | the accumulator stored in this step; 7 none |
| `sat` | 1 | the store saturates (and writes back); 0 only for the two nibble stores |
| `dcd` | 3 | where a DAC-bus store goes: 0 memory / none, 1 Y3a, 2 nibble UPPER, 3 word UPPER, 4 Y3b, 5 nibble LOWER, 6 word LOWER |

33 bits × 128 rows. Coefficient / address memory: 128 × 28 bits (word 2 = coefficient, 14 bits: e = bits 13-12,
mantissa = bits 11-0; word 1 = address, 14 bits).

**Every decision comes from the row or a counter.** Where the C++ decides from something else, and what the circuit is:
1. `drive_step[]` / `drive_word[]` (the outside word chosen by step number) → `xsel` in the row.
2. `s == 0x3B / 0x7B / 0x43 / 0x03 / 0x39 / 0x79` (which latch a DAC-bus store loads) → `dcd` in the row.
3. The pipeline structs `rp[2]`, `wf` (a read loaded two steps later, a store one step later, carrying their register
   number) → `ldr` / `lx` / `ldw` in the row of the step whose end loads them; the memory's output register and `xw`
   hold the word over the one step in between (section 4.5).
4. The struct `P` carrying dst / mode of a product into the next step → `aen` / `adst` / `axk` / `axi` in the row of
   the add's step; only the value (the DSP's P register) and its e = 0 flag (`pe0`) are registers.
5. `e ? … : …` in `prod()` → the coefficient's own bits: the shift of the mantissa by 2e before the multiplier and the
   select of q >> 21 behind it (section 4.4).
6. `q < 0 ? 1 : 0` → the product's sign bit as the adder's carry-in.
7. `if (r.sat) acc[r.st] = v` → the store's write-back of the saturated value, through the adder (section 4.5).
8. `dc = r.sat ? v >> 8 : …` → a 2:1 select by the row's `sat`.
9. `(addr[s] + n) & MASK`, `n` 32 bits → a 14-bit adder and a 14-bit frame counter.
10. `write()` between frames → the memory's write port, one strobe writes word 1 and word 2 of a step together (section 1.4).
11. 64-bit accumulators and product → 32 and 29 bits (section 4.2).
12. `st_val[]`, `st_on[]`, `st_raw`, `ovf_step[]`, `eq_u` / `eq_l` / `wet0` / `wet1` / `dry_l` / `dry_r`, `peek()`,
    `y3a` / `y3b` as members: the emulator's outputs and statistics, not the chip. (The emulator feeds its chorus from
    `eq_u` / `eq_l`, `docs/mb87126.md`'s first workaround; the core gives the chip's Y3 words on the DAC bus.)
13. `Pv` (the product formed in the step, for the dump) → debug only (`dbg.p`, removed by synthesis).
14. The order inside `step()` (section 4.1) → the phases of section 4.5. Equal because every load of step s happens after every read
    of a register by step s and before any by step s + 1, and the store's write-back precedes the add.

### 4.4 The multiplier

q = operand × mantissa × 4^e, P = (q >> 13) + (q < 0) for e = 1 … 3, P = (q >> 21) + (q < 0) for e = 0 (the
coefficient m × 4^(e−1) / 2048 for e ≥ 1, m / 2^21 for e = 0; floor, then +1 if negative).
- **Operand (DSP A, 25 bits):** an operand register (24 bits) or an accumulator through the 24-bit saturator. The
  reference multiplies `sat24(acc)`, so 24 bits are all that enter; sign-extended to 25.
- **Coefficient (DSP B, 18 bits):** the 12-bit signed mantissa shifted left by 2e (e = 1 … 3) or not (e = 0): at
  most 12 + 6 = 18 bits signed. This is exactly the B port; the shift is a 4:1 select of 18 bits.
- **Product:** 24 × 18 → 42 bits in the DSP (25 × 18 → 43, the A sign-extension bit is redundant). P = bits 41 … 13
  (e ≥ 1) or bits 41 … 21 sign-extended (e = 0): a 2:1 select behind the DSP, by `pe0`.
- **"+1 if negative":** bit 41 of q (q < 0) is the carry-in of the accumulator adder. So the adder computes
  X + P + sign(q) in one pass; the product register never holds the +1 (the dump's P field is formed for the debug
  view only).
- One DSP48E1: A, B and P registers, each with its own clock enable (inferred); the M register is not used (the add
  of step s takes the product of step s − 1 from P at the edge at which P loads the product of step s). No second
  multiplier.

### 4.5 The schedule of one step (as built)

`step_ce` is high in the last clock of a step (24 system clocks at 98.304 MHz in the D-550); `ph` counts the clocks
of the step from 0 and stops at 6 (idle); the core is correct at any step length from 7 clocks. The two read buses
are registered (`ab_r`, `ob_r`): each read is made one clock before its use, the saturator sits behind `ab_r`.

| clock | what happens (at its edge) |
|---|---|
| step_ce | s := s + 1 (n + 1 when s wraps); C := ROM(s); CW := coefficient / address memory(s) |
| ph 0 | read: `ab_r` := acc[st] |
| ph 1 | **store**: `stv` := sat(`ab_r`); acc[st] := sat(`ab_r`) (write-back through the adder) if `sat`; `dc`, nibbles, DAC values, strobes; `cell` := addr + n; read: `ab_r` := acc[src], `ob_r` := opr[src] (the write-back of this edge does not matter: the product takes sat(acc)) |
| ph 2 | **operands**: DSP A := sat(`ab_r`) or `ob_r`, B := mantissa << 2e; strobes end; read: `ab_r` := acc[axi], `ob_r` := opr[axi] (after the write-back) |
| ph 3 | **add**: acc[adst] := X + P(s − 1) + sign (X = 0, `ab_r`, `ob_r`, sat(`ab_r`)); P := A × B (the product of step s); `pe0` |
| ph 4 | opr[ldr] := the memory's output register (the read of step s − 1) or `xw`; memory enable registered |
| ph 5 | opr[ldw] := `stv`; memory access (address `cell`, write `stv` or read); X step: `xw` := the outside word |
| ph 6 … | idle; **at least 7 clocks per step** |

The reference's pipeline still comes out of the order without extra states: a product of step s is added in step
s + 1; a store's value is loaded at the end of its step, a read at the end of the step after it; every read of a
register by step s precedes every load of step s.

### 4.6 Where the reference was not already a machine

Section 4.3 lists them; what the VHDL does instead:
1. The outside word chosen by step number (`drive_step[]`) → `xsel` in the control row.
2. The DAC-bus latch chosen by step number (`s == 0x3B` …) → `dcd` in the control row.
3. The pipeline structs `rp[2]`, `wf`, `P` carrying register numbers and modes into later steps → the generator
   re-times the table: the row of a step holds what happens in that step (the load of the read of step s − 1, the add
   of the product of step s − 1). Only data cross a step boundary: the memory's output register, `xw`, `stv`, the
   DSP's P register and `pe0`.
4. `prod()`'s `e ? … : …` and `q < 0` → the mantissa shifted by 2e before the DSP, a 2:1 select behind it, the sign
   as the adder's carry-in.
5. The in-place saturation of a store → the adder writes the saturated value back in ph 1, before the add in ph 3 (section 4.5).
6. The order of the effects inside `step()` → five phases; exact because every load of step s comes after every read
   of a register by step s and before any by step s + 1 (`gen_rom.py` checks the table properties this rests on).
7. 64-bit arithmetic and the 32-bit frame number → 32-bit accumulators, a 29-bit product, a 14-bit frame counter.
8. `write()` between frames → the word port into the coefficient / address memory, read first (section 1.4).
9. `memset` / zero-initialised members at construction → the registers' reset, the memories' initial contents.
10. The emulator-facing members (`eq_u`, `st_val[]`, …) → none; Y3a / Y3b leave on the DAC bus.

## 5. Differences from the documents

None open. (`docs/mb87126.md` "Per-step dump" said 21 fields where the dump has 20: corrected when the core was built.)

## 6. Not built, what cannot be checked, what a later session owes

- Which LA32 frame the four words of a reverb frame belong to is the top level's phase decision (`docs/mb87126.md`,
  [O]); the LA32 block updates its words outside the reverb's steps 0D / 2D / 4D / 6D (section 1.5).
- INCK's timing (3C / 7C) for the Y3 words is not this core's: a counter decode at the top level if it is wanted
  (workaround 5).
- Gate 1 runs at 7 clocks per step but for `lock0@24` (workaround 1); the emulator cases start from reset with the
  program collapsed (workaround 2).

## 7. Workarounds in force

1. **Gate 1 runs at 7 clocks per step** (the core's minimum), not 24; `lock0@24` and gate 2 run at the real cadence.
   Reason: GHDL 5's mcode runtime makes several `rt_sigaction` calls per delta cycle (strace; a clock alone costs
   7.5 µs per cycle on this machine), so the clocks are the simulation's time. The core does not depend on the step
   length (`ph` stops when the step's work is done). Removes it: GHDL with the LLVM or GCC backend.
2. **The emulator cases start from reset with the program collapsed** (`tbrun.trim`): the writes before the first
   compared frame are made before frame 0 (one per step, their last value), the memory is empty, and the reference
   runs from the same script. Each case compares 34 304 frames (the type change and the first second of the chord). Both sides see identical inputs; what differs from the emulator's own run is only the
   memory's history before that frame (the emulator's memory holds the quiet circulation of 255 · c21 etc.) and the
   frame counter's offset. Reason: 3 s of boot (96 000 frames) would cost about 1.5 hours per case. Removes it: a
   faster simulator.
3. **Memories not cleared by `rst`** (as the chorus): the coefficient / address memory and the working memory start
   from their initial contents (zero, the reference's constructor). The D-550 has no reset wire to the effect chips;
   the firmware writes all 128 steps before sound.
4. **The `rvstep_check lock` programs leave most reads on unwritten cells** (random addresses spread over 16 K; in
   1000 frames a read rarely finds a written cell), so a product of a read is mostly 0 there. `dense0` (lock0 with
   the addresses moved into 00-FF) and the emulator cases cover reads of written words.
5. **The Y3 strobes come with the stores 39 / 79**, not at INCK's 3C / 7C: the chorus program reads its inputs only in
   its words 63-77, so the latched word is the same (section 1.3). If a top level wants INCK's timing, it is a counter decode
   there, not in this core.
6. **The testbench does not use `hread` / `readline` for the dump**: GHDL 5.0.1 (mcode) leaks memory in `hread`
   (about 14 MB per second of simulation, measured with the dump compare on and off) and slightly in `readline`;
   the first long emulator case grew to gigabytes and was killed. The dump is read as a file of characters and
   the hex fields are parsed in the testbench (`dump_line`, `hx`): 0.01 MB/s. Removes it: a GHDL without the leak.
7. **A sounding patch is loaded first.** `tbrun.py` runs the emulator with `--adcr 0xff` (battery good, so the
   firmware takes MIDI from the start); its internal patches are then blank and silent (LA32 words 0 … 7 in the
   first version of the cases). The emulator cases and gate 2 therefore load PN-D50-00 patch 0 (gate 2 also patch 12)
   by system exclusive first. (`rvcheck.py emu` runs without `--adcr` and has tone input: up to 5087 in its hall run.)

## 8. History

The working record (the estimate before any VHDL, the changes while coding, the first build's numbers, the
gates' run, the removed and ended workarounds) is not published; it is not needed to work on the core.
