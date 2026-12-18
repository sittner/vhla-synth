<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# MB87137 (chorus) in VHDL

This file describes the current state.

The chorus chip of the D-550 as the machine its program ROM describes: one 40-bit word per step, 128 steps per frame,
one multiplier, one adder, a handful of registers, a coefficient memory, 32 working cells and a delay RAM port.
Reference: the ROM interpreter `model/emu/mb87137_rom.h` and its per-word dump
(`docs/mb87137.md`, "ROM interpreter in C++").

## 1. What the block is

### 1.1 The files

| File | Content |
|---|---|
| `rtl/mb87137.vhd` | the core: one program ROM read synchronously into one 40-bit output register (by the step counter at the step boundary, by the read port in an idle clock; Vivado maps it to two RAMB18), word register, decode, coefficient memory (LUT RAM, single port), cells (LUT RAM, 32 × 16, the reset phases as initial contents), adder, one multiplier (DSP48, A / B / M registers), the registers of section 4.2, the CPU port, the RAM port |
| `rtl/mb87137_pkg.vhd` | the debug record (the dump's 22 fields + the fetched coefficient); nothing in synthesis uses it |
| `rtl/mb87137_lines.vhd` | the delay memory, 4 × 1024 × 16, synchronous (inferred block RAM) |
| `rtl/mb87137_wrap.vhd` | core + delay memory: the unit section 3 counts |
| `rtl/mb87137_rom_pkg.vhd` | the program ROM (256 words, A0-FF all ones): a source of the design, committed (below) |
| `tools/gen_rom.py` | `model/tools/ramprog/mb87137_rom.txt` → the package, with the ROM checks of section 4.2 (fails if a word breaks a rule the commit timing rests on) |
| `tools/tbrun.py` | gate 1 (cases, FIFO from `build/chint_check rom` through a counter into GHDL), gate 2 (events from `chrom.runs`; the read port) |
| `tb/tb_mb87137_dump.vhd`, `tb/tb_mb87137_wr.vhd`, `tb/tb_mb87137_rd.vhd` | the testbenches: dump (gate 1), write deadlines (gate 2), read port (gate 2) |

**The program ROM's data.** `rtl/mb87137_rom_pkg.vhd` holds the 160 words read out of the chip through its CPU port
(`model/tools/ramprog/mb87137_rom.txt`, `docs/mb87137.md` "Read port and program ROM"). It is committed as a source:
every build reads it from `rtl/`, none runs the generator. `tools/gen_rom.py` is the proof of where the words come
from: `make check-mb87137-pkg` (level 2, line `chorus-audio`) generates the package into `build/hdl/mb87137/pkg` and
requires the committed file to be the same, byte for byte (`model/tools/pkgcmp.py`; nothing private is needed). After
a change of the words or of the generator: `make write-chip-pkgs`, then commit the package.

### 1.2 Ports

Ports: `clk`, `rst` (synchronous, registers only), `step_ce` (one per step, high in the step's last clock),
`frame_sync` (**input**, sampled with `step_ce`: the next step is word 00; the chip follows SIN, and system.md 2.2 /
7.3 make the reverb chip the frame master), the CPU port (`cpu_cs`, `cpu_wr`, `cpu_rd` one-clock strobes,
`cpu_addr` 0-7, `cpu_din`, `cpu_dout`; write F007 address, F000 data high, F001 data low = commit; a read of F000-F006
returns the latch and then loads it from its own source; F007 returns 0 & latch(6:0), the latch resets to FFH, so F007
reads 7FH as the firmware sees it), `x_lo` / `x_up` with `x_lo_stb` / `x_up_stb` (latched on the strobe; the reverb
core strobes them at its stores 39 / 79, where the board's INCK came at 3C / 7C: `hdl/mb87126/README.md` 1.3; the
program reads its inputs only in words 63 … 77, so it uses in frame m the Y3b of frame m − 1, on the board and in the
core), `out_l` / `out_r` (**two's complement**; loaded at the end of word 7F and held for a frame; the inverted top bit
at the pins is the pin form set by OFST and belongs to a pin-compatible chip, not to the FPGA's internal bus; the
reverb core reads L and R in the X slots of its steps 1F / 5F, the chip's /DOE reads at 21 / 61), the RAM port (`ram_en`, `ram_we`, `ram_addr`
12 bits = line & address, `ram_wdata`, `ram_rdata`; address and enable in ph 1, data in ph 2). No generics.

## 2. The gates

Checks: `docs/checks.md`, level-2 line `chorus-audio`. Gate 1 compares the core word for word with the ROM
interpreter's dump (22 fields; the testbench compares the low 24 bits of each register with sign extension, so a
too-narrow register fails it); gate 2 commits a CPU write one step before and one step after the deadline of every
register the program fetches (section 4.4), and reads the ROM, the registers and the cells back through the read port
while the program runs, with the port's collisions of section 4.4.

## 3. Limits and the synthesis numbers

The read port shares the one program ROM. The block's own synthesis
(Vivado 2026.1, out of context, xc7s25ftgb196-1, 10.173 ns, synthesis + place + route; `mb87137_wrap` as the unit),
the run of 2026-11-29. In the whole design the core is counted by `make stage5-build`
(`build/hdl/stage5/reports/util_hier6.rpt`, instance `u_ch`).

| Resource | Expected (section 4.6) | first build (two ROMs) | **kept: one ROM, block RAM** | one ROM, LUTs (`rom_style distributed`) | Bound |
|---|---|---|---|---|---|
| LUT | ≈ 420 | 575 | **410** (370 logic + 40 distributed RAM) | 549 | ≈ 500 |
| FF | ≈ 400 | 392 | **393** | 433 | ≈ 500 |
| RAMB18 | 4 | 4 | **6** (4 lines + 2 ROM) | 4 | 4 + 2 (supervisor) |
| DSP48 | 1 | 1 | **1** | 1 | 1 |
| worst slack | | +2.533 ns | **+2.178 ns** | +3.124 ns | ≥ 0 |

Part data from Vivado (the "recheck" of system.md 6.1): 14 600 LUTs, 29 200 FFs, 45 RAMB36 = 90 RAMB18, 80 DSPs.
The numbers in system.md 6.1 hold.

**Which variant and why:** the block-RAM ROM. The rule: block RAM is acceptable if the total stays at
4 + 2 RAMB18 and the LUTs fall to about 400; it does (410, 6). The ROM in LUTs costs about 140 LUTs and 40 FFs
and breaks the LUT bound (549). Against it: the instrument plans 70-74 of 90 RAMB18, so the 2 RAMB18 leave 14-18;
LUTs are the larger reserve (14 600). No attribute forces the choice: Vivado makes it from the code (a ROM read into
an output register); the LUT figure is from the same code with `attribute rom_style of rom_q : signal is
"distributed"`.

## 4. Reference

### 4.1 The word

40 bits per ROM address; the file gives a 32-bit control word `w` and a last byte (`xb` = bit 7, `f` = bits 6-0).
In the VHDL a word is `w(31:0) & xb & f(6:0)` (bits 39-0), which is also the byte order of the read port (F002 =
bits 39-32 ... F006 = bits 7-0).

| Field | Bits of `w` | Meaning (decoded as far as execution tests it) |
|---|---|---|
| `n7` | 31-28 | product / multiplicand code: 1110 lower input, 1100 upper input, 1010 cell, 1011 cell × 7FF, 0010 RAM word (with bit 6), 0111 Q × G, 1000 MD := P and P × fetch, 0110 MD := Q and Q × fetch, 0000 MD × fetch (with bit 26), 0100 LFO product, 0001 advance the LFO block counter |
| `r27` | 27 | RAM read strobe (not needed: the RAM read is n7 = 0010 with bit 6) |
| `k26` | 26 | the fetched register goes to the multiplier; in a RAM read word the low 3 bits of the weight |
| `inv` | 25 | ~B at the next word's tap address (F tap) |
| `r24` | 24 | operand select of the adder? no reading that execution can tell (unused) |
| `n5` | 23-20 | adder code: 1111 / 1000 A := P; 0001 A := A + P; 1100 A := L + P; 1011 A := R + P; 1001 A := P + cell; 1110 B := P; 0110 B := B + P; 0010 D := fetch; 0101 A := D·256 + (B or ~B); 1010 A := cell + fetch (unsigned); 0000 nothing |
| `sL` | 19-16 | = 0001: L := A (bits 17-19 otherwise without a reading) |
| `sR` | 15 | R := A |
| `sG` | 14 | G := ~P (11 bits) |
| `lim` | 13 | Q := A limited to 16 bits (else the low 16 bits) |
| `bcn` | 12 | advance the block counter |
| `t11`, `t10` | 11, 10 | 11: reset the block counter (word 00); 01: latch the tap address; bit 11 in a RAM read word = the tap's first word |
| `ln0` | 9 | line bit 0 (upper tone) |
| `wwin` | 8 | RAM write window; with bit 6 = RAM write |
| `rwin` | 7 | RAM read window (unused: the byte cycles are out of scope) |
| `cyc` | 6 | RAM word cycle |
| `ln1` | 5 | line bit 1 (line 2 of a tone) |
| `c` | 4-0 | cell: bit 4 write, bits 3-1 row code (110 row 6, 111 row 7, 010 row of the block counter, 001 row of the LFO block counter), bit 0 upper column bit |
| `xb` | (byte 5, bit 7) | lower column bit |
| `f` | (byte 5, bits 6-0) | fetch: f / 2 = 11xxxx Dx, 10xxxx register x of the current block, 01xx.. rate register of the LFO block; f = 0 no fetch; bit 0 = tremolo form of an LFO product |

### 4.2 The datapath: registers and buses

| Register | Width | Loaded by | Selected by |
|---|---|---|---|
| `W` (word register) | 40 | ROM(a) at the start of a step | the step counter `a` |
| `a` (step counter / program address) | 7 | every step: a + 1, or 0 when `frame_sync` | counter |
| `n` (frame position) | 10 | + 1 when `a` goes to 0 | counter (RAM addresses are n + offset mod 1024) |
| `bc` (block counter) | 3 | 0 at t11·t10, + 1 at `bcn` | word bits |
| `lb` (LFO block counter, 4 = C0, 0-3 = 80-B0) | 3 | + 1 mod 5 at n7 = 0001 | word bits |
| `FV` (fetched coefficient) | 12 | coefficient memory at the fetch address | `f`, `bc`, `lb` |
| `CV` (cell read) | 16 | cell memory at the cell address | `c`, `xb`, `bc`, `lb` |
| `RD` (RAM word) | 16 | the RAM port's read data (RAM-side register) | n7 = 0010 and bit 6 |
| multiplier operands (DSP A / B registers) | 18 / 13 | mc mux / coef mux | `n7`, `k26`, `f(0)` |
| `M` (DSP product register) | 31 | the multiplier | |
| `P` (product) | 18 | M >> 11 wrapped to 16 bits (pk 1), M >> 11 of d × 4T (pk 2), M >> 15 (pk 3); kept without a product | `n7`, `k26`, `cyc`, `f(0)` |
| `A` (adder register) | 21 | the adder, X + Y | `n5` |
| `B` (delay offset) | 19 | the adder (B := P, B := B + P) | `n5` |
| `D` (delay register) | 12 | FV | `n5` = 0010 |
| `L`, `R` (output sums) | 21 | A | `sL`, `sR` |
| `Q` (A in 16 bits) | 16 | A limited or wrapped, every step | `lim` |
| `WD` (RAM write data) | 16 | Q, every step | - |
| `MD` (multiplicand register) | 18 | P or Q | n7 = 1000 / 0110 |
| `G` (tremolo gain) | 11 | ~P(10:0) | `sG` |
| `TI`, `TF` (tap latch) | 10 + 8 | A(17:8), A(7:0) | t11·t10 = 01 |
| `IV` (bit 25 of the word before) | 1 | `inv` every step | - |
| `OL`, `OR` (output latches) | 16 + 16 | L(15:0), R(15:0) | the step counter at word 7F (the SOUT edge: counter decode) |
| input latches `XL`, `XU` | 16 + 16 | the input word | the input strobes (INCK) |
| cells | 32 × 16 | Q (the cell write) | `c`, `xb`, `bc`, `lb` |
| coefficient memory | 96 × 12 (80-DF) | the CPU write latch, in a step without a fetch | |
| CPU port: `SEL`, `HI`, pending write (7 + 12 + 1), read latch (8), read request (3 + 1) | | the CPU strobes | |

Buses: the adder takes X ∈ {0, A, L, R, CV, B, sign(D)·256, CV} and Y ∈ {P, B, ~B, FV unsigned}; the multiplier takes
coef ∈ {FV signed, G, 7FF, weight} and mc ∈ {XL, XU, CV, RD, Q-next, MD-next, MD, tri(CV)·4, uni(CV)}.

Widths: the reference does not know the chip's widths (only the 16-bit limiter and the 16-bit wrap are visible). The
widths above come from the value ranges: the widest value in A is the tap address sign(D)·256 ± B with |D·256| ≤ 2^19
and |B| ≤ 2^17 (two LFO products of at most 2^16), so |A| < 2^20 + 2^17: 21 bits. The output sums have at most 10 terms
of 16 bits (< 2^19). P's widest form is d × T / 512 = 2^16: 18 bits. B = two of those: 19 bits. The testbench compares
the low 24 bits with sign extension, so a too-narrow register fails gate 1.

Decisions in the interpreter that do not come from a word bit or a counter, and what the circuit is:
1. `fr >= 0 && hm`: the coefficient is the fetched register when the word fetches (`f != 0`). The circuit: bit 26
   (`docs/mb87137.md`: "the fetched register goes to the multiplier"). `gen_rom.py` checks that the two agree in every
   product word of 00-7F.
2. `a == 0x7F` (output latches) and `a == 0x21 / 0x61` (/DOE): decodes of the step counter (SOUT falls at 7F).
3. The tables `BASE`, `LFOBLK`, `ROW`, `blockidx`: the encodings of the two counters. With `bc` = 0-4 = 80-C0 and
   `lb` = 0-4 = 80-C0 (reset value 4, counting mod 5) the register address is `{bc or lb or 5, nibble}` and the cell
   row is the counter itself: no table.
4. The interpreter's order inside a word (the adder before the stores; the cell write before the product's cell
   read; G loaded before the product reads it; OL loaded from L after the stores; the tap latch after the RAM read):
   the VHDL commits all registers at one edge at the end of the step, from the values at the start of the step.
   That is the same wherever the ROM does not load and use a register in one word. `gen_rom.py` checks the four cases
   that would differ (G loaded and used, a cell written and read by the product, RAM read and write, an L / R store
   in word 7F) and the block counter reset word having no block-relative access.
5. `n` (32-bit frame number): only n mod 1024 is used (RAM address); the core has 10 bits.
6. Writes applied between frames (`write()` from the script): the circuit is the write latch that is taken in a step
   whose word does not fetch (section 4.4).
7. The cell address −1 ("no row") and the RAM read without bit 6: never executed (`gen_rom.py` checks the row code
   of every cell access).
8. `MD = P0` loads the 32-bit product: P is 18 bits wide, so MD is 18 bits.

### 4.3 Schedule of one step (24 system clocks at 98.304 MHz; the chip had 4 clocks of 16.384 MHz)

`step_ce` is high in the last clock of a step; `ph` counts the clocks of the step from 0 to 6 and stays at 6 (idle)
until the next `step_ce`. So the core runs at any step length from 7 clocks (24 is the real cadence; the gate-1 runs
use 8 for speed, one case runs at 24).

| ph | Happens |
|---|---|
| (step_ce) | a := a + 1 or 0 (`frame_sync`), n := n + 1 when a goes to 0 |
| 0 | the ROM output register holds the word (read at the step boundary, see the last row); W loads it at the end of the clock |
| 1 | the word is decoded; coefficient memory and cell memory are read at their addresses (FV, CV load); the RAM port gets address, write enable and data (WD); the RAM registers the address |
| 2 | RAM read data valid; the operand muxes load the DSP's A / B registers (coef, mc) |
| 3 | the DSP product register M loads |
| 4 | **commit**: P (if the word has a product), A / B / D (adder), L, R, G, Q, WD, MD, TI / TF, IV, bc, lb, OL / OR (word 7F), the cell write |
| 5 | (debug: the testbench samples the state after the word) |
| 6 … (idle, to the end of the step) | a pending CPU write is written into the coefficient memory if the word does not fetch; otherwise the CPU read port uses the coefficient memory and cells (one clock) or the ROM (two clocks: the ROM reads the selected word into its output register, the latch takes a byte of it) |
| (step_ce) | the ROM reads the next step's word into its output register (W takes it in clock 0) |

A block RAM read costs one clock (ph 1 → 2), the DSP two (A / B registers at ph 2, M at ph 3); the commit is at
ph 4. The program has no extra state for either: 6 of the 24 clocks are used.
The CPU write is taken in any idle clock (the end of the window, the step's last clock, is what a write can be late
for). The ROM, the coefficient memory and the cells are single-port; the CPU uses them in the idle clocks.

### 4.4 CPU writes

The coefficient memory has one port. The program fetches through it in steps whose word has `f != 0`; in any other
step the port is free and the write latch (address, 12 bits) is written in the step's idle clocks (ph 6 to the end).
So a write committed before the last clock of the step in front of a run of fetch steps is seen by the whole run, a
write committed during the run waits for its end: the deadline is the start of the run, one system clock before the
boundary; measured on the chip: about one X1 clock (0.25 step) before it (`docs/mb87137.md`: deadline = run start −0.3 steps on average, "about one X1 clock before a step
boundary"). No table: a hold from the word's fetch field.

**One write latch, one read request; the later wins** (decided for the clone [O]; the chip's behaviour is not
measured: the bench showed only that a single write has no busy time, `docs/mb87137.md`). Two commits (F001) before
one take: the second replaces address and data, the first is not written and F007 bit 7 stays 0. A commit in the clock
of a take is a new pending write (the take writes the one before it). The same on the read side: a read request of
F000-F006 replaces a pending one, and a request in the clock the one before it completes is a new pending request;
a request for F000 / F001 in the serve clock of a ROM byte request (F002-F006, completed one clock later from the
ROM's read register) waits for its own serve, since the cells / registers were not read for it. In the process the
take and the completion come before the CPU's strobes, so the strobe's assignment is the last one. Both parts are
needed: gate 2's collision test, planted once, fails 112 reads with the port as it was before (the take
after the commit, the completion after the request: 16 commit pairs, 96 read pairs), and 40 without the serve-clock
guard (`rd2`).

The dump's reference applies a script's writes between frames. Words 7F and 00 do not fetch, so a write taken in
word 00 acts from word 01 on, which is where the reference's write acts. The testbench lengthens step 00 (holds back
`step_ce`) while it writes the registers of a script line, one write per few clocks; the core takes each in the clock
after its commit. With the normal cadence the core takes one write per free step (the firmware's writes are
13.3 µs = 55 steps apart).

### 4.5 Where the interpreter was not already a machine

Section 4.2 lists them. What the VHDL does instead:
1. `f != 0` as the coefficient select → bit 26 (checked equal).
2. The address compares 7F / 21 / 61 → decodes of the step counter (only 7F is in the core; /DOE is the reverb
   core's read).
3. The tables BASE / LFOBLK / ROW → the counters' encodings.
4. The order of effects inside `word()` (adder, stores, cell write, product, tap latch) → one commit edge. This is
   exact because `gen_rom.py` checks that the ROM never loads and uses a register in the same word.
5. The 32-bit frame number → a 10-bit position.
6. Writes between frames → the write latch, taken in a step without a fetch.
7. `reset()` clearing cells and lines (`memset`) → the memories' initial contents (configuration), not a reset
   action (workaround 2).
8. MD as a 32-bit copy of P → 18 bits.

### 4.6 Budget (written before coding)

| Resource | Expected | Bound (brief) | Where |
|---|---|---|---|
| DSP48 | 1 | 1 | the one multiplier, 13 × 18 |
| RAMB18 | 4 | 4 + 1 | the lines (4 × 1024 × 16) in the wrapper; ROM, coefficients and cells in LUTs (as built: the ROM in 2 RAMB18, section 3) |
| LUT | ≈ 420 | ≈ 500 | ROM ≈ 90 (256 × 40 with constant tops, unused bits trimmed), adder + X / Y muxes ≈ 90, limiter ≈ 20, mc mux ≈ 50, coef mux ≈ 25, P select ≈ 20, RAM address ≈ 15, coefficient memory (LUTRAM) ≈ 30, cells ≈ 20, read port mux ≈ 30, decode + counters ≈ 30 |
| FF | ≈ 400 | ≈ 500 | W 40, A / L / R 63, B 19, D 12, P 18, MD 18, Q / WD 32, G 11, TI / TF 18, OL / OR 32, input latches 32, FV / CV 28, RD 16, counters 25, CPU port ≈ 45 |

## 5. Differences from the documents

None open. The proposals the build made for `docs/system.md` 7.1 - 7.3 (a `step_ce` per core, the hierarchy with
`<chip>_wrap`, `frame_sync`, two's complement words, the CPU port's strobes, one ROM read register) are folded there.

## 6. Not built, what cannot be checked

- **Read-port side effects not built:** the chip's cell reads sometimes disturb cells (`docs/mb87137.md`, parked);
  F007 bit 7 is always 0 (never seen set on the chip), also while a write is pending. The read port serves a request
  in the next idle clock. What the chip does with two commits before one take is not measured (section 4.4).

## 7. Workarounds in force

1. **Gate 1 runs at 8 clocks per step**, not 24 (only `rom0@24` runs at the real cadence). Reason: GHDL 5's mcode
   runtime makes an `rt_sigaction` system call for every process run (strace: 16 per clock for a trivial counter),
   about 2 µs each on this kernel, so a frame at 24 clocks takes about 50 ms. The core does not depend on the step
   length (ph stops at 6). Removes it: GHDL with the LLVM or GCC backend, then run every case at 24.
2. **Cells and lines are not cleared by `rst`.** Their start state (phases 8000 / 6881 / 4000 / 8000, the rest 0;
   lines 0) is the memories' initial content, i.e. after configuration; `rst` resets the datapath registers and the
   CPU port; the coefficient memory (80-DF), the cells and the lines keep their contents. The interpreter's `reset()`
   clears the cells and lines; it keeps the coefficient registers, as the core does. The chip's content is undefined at power-on, the D-550 has no reset wire to
   the effect chips (system.md 2.3), and the phases are free on the hardware. Removes it: a decision whether the
   clone wants a clear sequence (32 + 4096 clocks) after reset.
3. **The deadline sits one system clock before the step boundary**, the chip's about one X1 clock (0.25 step)
   earlier. Gate 2 tests ± 1 step. Removes it: nothing is needed unless a lockstep test against bench writes wants
   the fraction (then take the write only up to ph 18).
4. **The program ROM in block RAM** (2 RAMB18, total 6), the decision for the shared read port; the
   variant in LUTs is measured (549 LUTs). The choice is left to Vivado's inference from the code, not forced by an
   attribute; a different tool version could choose LUTs. Removes it: nothing, unless the RAMB18 budget of the whole
   instrument gets tight (then the ROM in LUTs and the LUT bound raised by about 140).
5. `chint_check.py`'s random generator is copied into `tbrun.int_sets` (the same calls in the same order), because
   `chint_check.py` runs its checks at import. Removes it: a `cases()` function in `chint_check.py` (a model tool,
   not touched here).

## 8. History

The working record (the estimate before coding, the first build's synthesis and its cost, the proposals for
`docs/system.md`, a fixed tool) is not published; it is not needed to work on the block.
