<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# LA32 (MB87136A) in VHDL

This file describes the current state.

The LA32 of the D-550 as the machine of its cycle table: 32 slots of 96 system clocks per 32 kHz frame, one 14 × 8
multiplier, one 27-bit adder, the register file, the ramp / phase state, the exp and log-sine ROMs, a ring store,
8 accumulators and the saturating output latch. Reference: the scheduled reference
`model/tools/la32/la32sched.h` (`la32sim --sched`, `LA32_DUMP`), described in `docs/la32_registers.md` from
"Structure (for the VHDL)" on.

## 1. What the block is

### 1.1 The files

| File | Content |
|---|---|
| `rtl/la32.vhd` | the core: the micro-word register `uw` (the control ROM read one clock ahead) with the adder's and the multiplier's operand decode registered beside it (`ad`, `md`); register file (192 × 16, CPU port A, machine port B), state RAM (96 × 26), the exp / log-sine ROM (1024 × 16, one port), the ring store (2 × 32 × 14, distributed RAM), all inferred; one 27-bit adder with one multiplexer tree per operand and one result bus (raw / floor0 / clamp_a), one 14 × 8 multiplier with its product register, the exp stage, the glue (DEC, RST, the PCM addresses, the interrupt tests, GL_FL, the ramp tests), the 8 accumulators, the saturating output latch, the CPU and PCM ports |
| `rtl/la32_pkg.vhd` | the output word type and the debug record (every field of the dump's S / R / F lines); nothing in synthesis reads it |
| `rtl/la32_wrap.vhd` | the core without the debug record: the unit synthesis counts (the core holds all its memories; the PCM memory is outside) |
| `rtl/la32_gen_pkg.vhd` | the generated package (control ROM, allocation, debug indices, exp / log-sine ROM, NEXTC): a source of the design, committed (section 2.2) |
| `tools/gen_ctl.py` | `la32sched.h` (TABLE, LA32S_OPS, LA32S_REGS) and `la32_rom.h` → `rtl/la32_gen_pkg.vhd`: the control ROM (3 × 96 words of 36 bits), the register allocation, the debug indices, the exp / log-sine ROM, NEXTC (SKIP); with checks 1-8 (below), any failure stops the build. `--report` prints the schedule as built and the allocation |
| `tools/tbrun.py` | the testbench's runner: gate 1 (the cut check scripts through `la32sim --sched` → FIFO → the testbench, two at a time), the collision bench (`collide`, section 2.3), the no-image cases (`blank`), the even ring slots (`ringeven`, 4.2), a single script (`script`) |
| `tools/syncheck.py`, `syn/synth.tcl`, `syn/clk.xdc` | Vivado out of context against the bounds of section 3; `cost.rpt` (the LUTs in the fan-in cone of each register group, after opt_design), `paths.rpt` (the worst path into each register group), `utilization.rpt`, `timing.rpt`, written to `build/hdl/la32/syn/` (never committed) |
| `tb/tb_la32_dump.vhd` | the testbench: replays the dump's writes between slots (the machine stands, `ce` low) and inside a slot at a given clock with the machine running (`M` lines, section 2.3), the core's reset between slots (`Z`), runs a slot, compares every S / R / F field; PCM memory from two images (`PCMA`, `PCMB`) answering at the latest allowed clock, at once (`PCM_EARLY`), a fixed number of clocks behind each request (`PCM_LAT`, word 2 `PCM_LAT2`) or never (`PCM_NONE`: the missed deadlines are counted, not failed); `RESYNC`: a frame start in the last clock of every frame (the top level's form) |
| `model/tools/la32/la32sim.cpp`, `la32sched.h` (tools, extended) | `LA32_DUMP` of the scheduled reference also carries every byte write where it is applied (`W OFF VAL` between the slot lines), so the testbench replays exactly the reference's run; `X` marks a state set by `ram` (not replayable). `slotm S C CC OFF VAL` (scheduled reference only) applies a byte at the start of the reference's clock C inside slot S and writes `M OFF VAL CC` into the dump for the bench's clock CC (section 2.3); `rst` the core's reset (the persistent registers, the latch, the accumulators, the words, the bank; `Z` in the dump) |

Checks: `docs/checks.md`, level-2 line `la32`.

### 1.2 Port conventions for the top level

- `clk` 98.304 MHz, `rst` synchronous (registers only), `ce` = '1' (the testbench drops it between two slots to make
  the reference's writes; the core then stands still: registers, memories and counters hold).
- `frame_start` = `reverb.frame_sync and step_ce` (the last clock of the reverb's step 7F): the next clock is slot 0
  clock 0 = the first clock of reverb step 00; slot s = steps 4s … 4s + 3. After reset the core waits for it; later
  pulses resynchronise (they coincide with the natural wrap).
- CPU: `cpu_cs`, `cpu_wr` (one clock), `cpu_addr` = the LA32 offset `(A & 3F) | ((A >> 8) & 7) << 6` (9 bits),
  `cpu_din`; `cpu_dout` combinational in the address (INTV below 1C0, FFH above); no read strobe (a read has no side
  effect in the reference). The high byte puts the word into the register file in its own clock, or in the next one
  when the machine touches the same address in that clock (1.3). No busy, no wait: a write is taken whenever it comes.
- `int_n` (to µPD78312 INTE0 and P2.1): a register, INTF taken at every slot start and set high by every clear (a high-byte write below 1C0) in its own clock: /INT falls at clock 0 of the slot behind the report's test and is never high for less than 83 clocks (the last test, INT_E2, is in clock 12) between a clear and the next report, which the CPU's noise remover on INTE0 needs to see an edge (two equal samples a state apart: at least 33 clocks; the testbench checks this bound in every replay; `docs/la32_registers.md` "/INT step" [O]; without it the full design's board hung: `hdl/vhla_synth/README.md` 7.4). The status read (INTV) and INTF are not delayed.
- PCM: `pcm_req` (one clock, slot clocks 6 and 8) with `pcm_addr` (19 bits, word address = byte address bits 19–1);
  `pcm_valid` / `pcm_data` (16 bits, low byte = even address) answer in request order, **word 1 by clock 80, word 2
  by clock 81** of the same slot (74 clocks = 753 ns after the first request, 73 = 743 ns after the second). A later answer is an error (`dbg.pcm_late`).
  **When the answer comes does not change the result**: an answer is only stored; the word is decoded in its
  deadline clock 80 / 81 with 1C1 bit 6 and the END flag as they stand there (where the reference decodes it, ADD_T23 /
  ADD_T25), so a 1C1 write between an answer and its deadline counts, at any latency (section 2.3; a core that decoded
  at the answer matched the reference only with the memory answering at 80 / 81). An answer in the
  deadline clock itself is taken from the port. The register that holds the answer's bits until the deadline holds the
  decoded word after it (no extra flip-flop).
- **No PCM image, or no answer**: the core never waits for the memory. A missed deadline keeps the word the register
  holds (the last decoded word; zero from configuration) and sets `dbg.pcm_late` (simulation only). With a blank image
  the block plays what the reference plays on it: all 00 gives silence (output words 0), all FF bounded noise (words
  up to |3426| in the `pcm` script); a memory that never answers from reset gives the 00 image's output, silence
  (`tbrun.py blank`, section 2.3). Nothing hangs; a Roland image is never needed for the block to run.
- `la_word(0 to 3)`: the four words, 16-bit two's complement, saturated; `la_word(k)` = `la_slot` k = out2-B (lower
  partial 2), out0-A (lower 1), out2-A (upper 2), out0-B (upper 1) = the reverb core's `la32_l2`, `la32_l1`,
  `la32_u2`, `la32_u1`. Latched at the end of slot 31 (the end of step 7F) and held for the whole next reverb frame,
  so its reads at 0D / 2D / 4D / 6D see four words of one LA32 frame.
- `dbg`: the debug record (simulation only; leave open).

### 1.3 Clock enable, frame start, writes, reset

- `ce`: the machine advances one clock when `ce` = 1 (all registers, memories, counters); the top level ties it to 1.
  The testbench drops it between two slots while it makes the reference's writes (one per clock): the reference
  writes between slots, and a write committed while the machine stands acts from the next slot's clock 0. The core
  is correct only at 96 clocks per slot (the table's clocks are fixed); it is tested at that cadence (only the pauses
  between slots are added).
- `frame_start`: one clock, sampled with `ce`; the next clock is slot 0, clock 0. After reset the core waits for it.
  The top level gives `reverb.frame_sync and step_ce` (the last clock of the reverb's step 7F), so **slot 0 begins
  with reverb step 00**: 3072 clocks = 32 slots × 96 = 128 steps × 24, the frames coincide, slot s = steps 4s … 4s + 3.
  Why: the words latch at the end of slot 31 = the end of step 7F, are held for the whole of the reverb's next frame,
  and its reads at 0D / 2D / 4D / 6D see four words of the same LA32 frame (the reverb README's convention); the
  simplest phase, and the emulator's frame-start convention. Which LA32 frame the reverb frame takes stays the top
  level's question (`docs/mb87126.md`, [O]).
- CPU port (the chorus's form): `cpu_cs`, `cpu_wr` one-clock strobes, `cpu_addr` (9-bit LA32 offset), `cpu_din`,
  `cpu_dout` (combinational in the address: INTV below 1C0, FFH above). Even offset: low-byte latch; odd offset below
  180H: the word into the register file (port A) in that clock; any odd write below 1C0 clears INTF in that clock;
  1C0 / 1C1 / 1C3: control (1C3 & F3), taken at the end of the clock (an access of that clock sees the old value).
- **A CPU write with the machine running** (the instrument: the CPU writes in any clock; section 2.3 tests every case):
  between slots and in a clock in which the machine touches another address, the word is committed in its clock.
  **The register file's two ports never meet at one address**: a CPU word in a clock in which port B reads the same
  address (clocks 0-4 the slot's own words, 59 a smoothing target, 65-67 the working copies) or writes it (64, the
  working copy) is committed one clock later (`rfa_dly`: one comparator, 25 FF): the machine's read returns the old
  word, and the machine's write is overwritten by the CPU's. One rule: **a CPU access counts as made after the
  machine's register-file access of its clock**, before its accesses of later clocks. Port B never touches one address
  in two clocks running, so the deferred word meets nothing, provided **the CPU port takes no two words in
  consecutive clocks** (the µPD78312's bus cannot produce them: its writes are about 50 clocks apart). A word that
  comes in the clock in which a deferred word commits is deferred too and may then meet port B at its own address; this
  is not built for, and an assertion in simulation stops the run with the rule's text. The block RAM's own collision
  behaviour is never used: Vivado infers the register file's two ports as NO_CHANGE and READ_FIRST (a synthesis of
  `la32_wrap`), a write in NO_CHANGE leaves a read of the same address on the other port invalid, and
  two writes of one address in one clock leave the word undefined (Xilinx UG473, "Conflict avoidance", as remembered:
  the guide was not at hand); GHDL hides both (its process order gives read-old, CPU wins). **Port A is written by
  one statement** (`pa_we`, `pa_addr`, `pa_data`: the deferred word or the CPU's): a form with two write statements in
  the port's process was not mapped onto the block RAM (the register file became 3 072 flip-flops, 7 366 LUT / 4 189 FF
  for the core, in stage 2's first build). The interrupt flag: a test and a clear by a write in the
  same clock act as if the write came first (the test sees INTF cleared: a pending report is replaced by the test's new
  one); the reference's "between slots" is the same order (the test before the clear made a report wait a frame and
  failed the collision bench).
- What the documents fix (`docs/la32_registers.md`, "Definitions of our own"): the chip's commit point was never
  measured, and the firmware cannot tell where in a slot a word lands (its words are microseconds apart, each in DI /
  EI); the definition is "the high byte puts the word into the register file at once; a word written after the slot's
  read counts for that partial from the next frame". The rule above is that definition with the same-clock case
  decided by the simplest circuit (a comparator and a register) [O: no stored record has a CPU write in the clock of
  the chip's own read of that word, nor a CPU write of a working copy (the firmware writes the targets only); a capture
  of the DR bus with such a write would decide it; the bench is closed].
- Reset (synchronous): the reference's constructor: control, W46, SM0–2, INTF, INTV, the latch, the accumulators,
  the words, the bank: 0. The register file, the state RAM and the ring store are not cleared (initial contents 0 at
  configuration), as chorus and reverb.

## 2. The checks

### 2.1 Where the checks are

Checks: `docs/checks.md`, level-2 line `la32`. The gate-1 replay against the scheduled reference is level 3 there; the
firmware-log replay (gate 2) and the planted-fault runs are retired.

### 2.2 The checks the generator makes (each fails the build)

The package `rtl/la32_gen_pkg.vhd` is committed as a source: every build reads it from `rtl/`, none runs the
generator. It comes from `model/tools/la32/la32sched.h` and `model/emu/la32/la32_rom.h` (the exp / log-sine and
resonance ROMs as Nuked-MT32 read them from the die). `make check-la32-pkg` (level 2, line `la32`) runs
`tools/gen_ctl.py` into `build/hdl/la32/pkg`, so the checks below run, and requires the committed file to be the same,
byte for byte (`model/tools/pkgcmp.py`; nothing private is needed). After a change of a source or of the generator:
`make write-chip-pkgs`, then commit the package.

1. The retimed table: every resource at most once per clock in all 30 slot types (the exp and the log-sine ROM count as one port).
2. No type-dependent operation before clock 4; the words of clocks 0–3 are the same in every class.
3. One code per field, class and clock; the core's rule (ROM word + the qualifier implied by the code: ring, smoothing update / load, slot 31) executes exactly the reference's operations in each of the 30 slot types.
4. **Data flow:** every value an operation reads comes from the same producing operation as in the reference's table (memories and the product register with their latency, from the output register while no later read replaced it or from a copy; the list of output-register reads is the core's, `LATCH_READS`); the last writer of every register in a slot is the reference's.
5. The allocation: names sharing a physical register never live at the same time in any slot type.
6. The PCM port: each request one clock after its address glue; the data's first readers after the deadline (80 / 81).
7. ROM values fit their fields.
8. SKIP (test only): skipping the clocks whose word is empty keeps every "clock k + 1" relation (the output registers step in an executed clock, the copies are loaded in an executed clock).

Check 9 (the operand registers, section 4.6): a late side holds only late-capable names or names that do not change in
the slot, and the late carry is valid in its clock.

### 2.3 The collision bench: CPU writes with the clock running

In the instrument the CPU writes while the slots run. The collision bench (`tbrun.py collide`, in the level-2 line)
makes writes **inside** slots at chosen clocks, the core at its real cadence (96 clocks, no SKIP), and compares every
S / F field after every slot with the scheduled reference, once per PCM answer time: each word 1 clock behind its
request (the minimum), 22 / 22 (the HyperRAM port's "PCM alone"), 37 / 50 (its worst case: `hdl/hyperram/README.md`
3.6) and in the deadline clocks 80 / 81.

**How the reference is told the instant.** The reference executes its table clock by clock; `slotm S C CC OFF VAL`
applies a byte at the start of its clock C in slot S. The core's schedule is the reference's retimed (4.1), so the
core's clock CC and the reference's C differ: `tbrun.py collide_map` lists, for the written address and slot, every
access that can see the write (the observers: the register-file reads of the slot's own words at 0-4 in both; RD_TG
59 / 60; WR_SM 64 / 63; RD_SM0-2 65-67 / 64-66; the four interrupt tests 9-12 / 7-10 for any odd write below 1C0; for
1C0 / 1C1 DEC 0 / 0; for 1C1 the PCM words' decode at the deadlines 80 / 81 against ADD_T23 81 / ADD_T25 82; for 1C3 the
ramp test RT_R1 9 against ADD_R1 7; core / reference) with the core's rule (1.3: a read or a register sees a write of
an earlier clock; a machine write of the register file in the write's clock is overwritten; a clear counts before a
test of its clock) and takes the first C at which every observer sees the write on the same side in the reference.
Since the retiming keeps the observers' order, such a C exists for every clock (the tool refuses a write if not).

**The cases** (after a set-up of synth and PCM partials whose ramps arrive and report again, so that an interrupt is
pending in most frames): a word of files 0-4 in its own slot at its read clock and one clock either side; a smoothing
target at RD_TG and either side; a working copy at WR_SM, the machine's write of the same entry, and either side; a
working copy at RD_SM0-2 and either side; odd writes at the interrupt tests' clocks 9-12 and either side; 1C0 / 1C1 /
1C3 at their observers' clocks; 1C0 / 1C1 at a random clock from the first PCM request to past the deadlines (6-83); a
word at a random clock; words between slots. At most one mid-slot word per slot (the low-byte latch is shared; a word's
low byte two to six clocks before its high byte, or in clock 90 of the slot before).

**No PCM image** (`tbrun.py blank`, run after the collision bench): the script `pcm` against the reference on an
all-00 and an all-FF image, and with a memory that never answers (`PCM_NONE`, the reference on the 00 image as judge,
every deadline missed); the output words are printed (1.2: 0, up to |3426|, 0).

**What it does not cover**: the instants of a real CPU (its writes are microseconds apart, never two in a slot's
neighbouring clocks; the bench writes up to 30 a frame); the joined system (`hdl/vhla_synth`; the /INT into the CPU's INTE0:
`make check-hdl-synth-int`).

## 3. Limits and the synthesis numbers

The block alone, out of context (Vivado 2026.1, xc7s25ftgb196-1, 10.173 ns; synthesis, opt, place `ExtraTimingOpt`,
phys_opt / route `AggressiveExplore`; `make check-hdl-la32-syn`, kept for the 1 100 FF bound, writes its reports to
`build/hdl/la32/syn/`). The table is the run of 2026-12-06 (the collision rule); a rerun with the /INT register (the same
night, the computing host) passed with worst slack +1.8 ns (its reports were not kept). In the joined full design `la32_wrap`
is 1 530 LUT, 1 094 FF (build 513e6f1b, `hdl/vhla_synth/README.md` 8.2). Bounds: 1 500 LUT, 1 100 FF, 3 (+1) RAMB18, 1 DSP48, worst slack
≥ +1.2 ns (`tools/syncheck.py`: +1.5 ns was asked; +1.274 ns was accepted, timing is met).

| Resource | Vivado | Bound |
|---|---|---|
| LUT | **1 427** (1 407 before the collision rule) | 1 500 |
| FF | **1 092** (1 062 before: the deferred word's 25 FF and its flag) | 1 100 |
| RAMB18 | **3** | 3 (+1) |
| DSP48 | **1** | 1 |
| worst slack | **+1.578 ns** (+1.274 ns on the operand-register build, best run of the redesign +1.299 ns; run-to-run placement variance about ±0.3 ns) | ≥ +1.2 ns |

**The remaining path** (the timing report of the operand-register build): the DSP48's product register (clock-to-out about 1.4 ns, then 1.7 ns of
routing from the DSP column to the adder) → the late B AND-OR (two LUT levels) → the carry chain (14 bits) → the
floor0 / clamp_a decision on the carry out (one LUT, fanout 30) → the destination register's reset / data input;
7 logic levels, +1.27 ns. Close to it: the multiplier's input path (the operand multiplexer into the DSP's A port,
+1.45 ns) and the adder paths from the late selects (+1.3). Every other group has ≥ +1.5 ns (exp stage +3.6,
control +5.1, memory ports +3.5, the operand registers' own trees +2.5).

What would close it, not done (the stop rule): the product register in fabric flip-flops next to the adder
(the DSP's output register stays, a fabric copy one clock later would cost latency on the PCM path) or a placement
constraint keeping the adder beside the DSP column; for the DSP input, the multiplier's operand selects one-hot as for
the adder.

## 4. Reference

### 4.1 The schedule as built (against the reference's table)

`python3 hdl/la32/tools/gen_ctl.py --report` prints it per class; check 4 proves it data-flow equivalent to the
reference's table in all 30 slot types. Ring-only operations (MUL_OT5, MUL_OT6, ADD_OOR) appear under synth and
*2*; the smoothing operations run only in slots 8g + 1…3 (59–63) and 8g + 7 (64–66), OUTL only in slot 31.

| Clock | All types | Synth | PCM (*i* interpolating, *2* two-level) |
|---|---|---|---|
| 0 | DEC, RD_PITCH |  |  |
| 1 | POW_PH, RD_CTRL, RST, STR_PH |  |  |
| 2 | RD_WAVE |  |  |
| 3 | EXS_PH, RD_RW0 |  |  |
| 4 | ADD_PHASE, POW_R0, RD_RW1, STR_V0 |  |  |
| 5 | POW_R1, STR_V1, STW_PH | ADD_T9 | GL_PCMA |
| 6 | EXS_R0 | ADD_T5 | PCMQ1 / PCMQ2, *i*: ADD_PH2 |
| 7 | ADD_R0, EXS_R1 |  | *i*: GL_PCMB_I, *2*: GL_PCMB_2 |
| 8 | ADD_R1, RT_R0 |  | PCMQ1 / PCMQ2 |
| 9 | INT_R0, RT_R1, STW_R0 |  |  |
| 10 | INT_R1, STW_R1 | ADD_T12 | ADD_T27 |
| 11 |  | ADD_T30, POW_P1 | ADD_T22, INT_E1 |
| 12 |  | ADD_T14, LS_2 | INT_E2 |
| 13 |  | ADD_T32, EXS_P1, POW_P2 |  |
| 14 |  | LS_1, MUL_M2 |  |
| 15 |  | ADD_T50, EXS_P2, MUL_M3 |  |
| 16 |  | ADD_L2 |  |
| 17 |  | ADD_L3, MUL_M4 |  |
| 18 |  | ADD_T34, LS_3, MUL_M5 |  |
| 19 |  | ADD_L4 |  |
| 20 |  | ADD_T52, GL_FL, LS_4 |  |
| 21 |  | MUL_T42 |  |
| 22 |  | ADD_T53 |  |
| 23 |  | ADD_T56 |  |
| 24 |  | ADD_T46, POW_W1S |  |
| 26 |  | ADD_T49, EXS_W1S |  |
| 27 |  | POW_W2S |  |
| 29 |  | EXS_W2S |  |
| 30 |  | ADD_PREW |  |
| 59 | RD_TG |  |  |
| 61 | ADD_SM3 |  |  |
| 63 | ADD_SM5 |  |  |
| 64 | WR_SM |  |  |
| 65 | RD_SM0 |  |  |
| 66 | RD_SM1 |  |  |
| 67 | RD_SM2 |  |  |
| 80 |  |  | PCMD1 |
| 81 |  |  | ADD_T23, PCMD2 |
| 82 |  |  | POW_W1P, *i*: ADD_T25_I, *2*: ADD_T25_2 |
| 83 |  |  | POW_W2P |
| 84 |  |  | EXS_W1P |
| 85 |  |  | EXS_W2P, *i*: MUL_O1 |
| 86 |  |  | *i*: MUL_O2, *2*: ADD_PREW |
| 87 | RG_R |  | *i*: ADD_PREI |
| 88 | RG_W | MUL_OT5 | *2*: MUL_OT5 |
| 89 |  | MUL_OT6 | *2*: MUL_OT6 |
| 90 |  | ADD_OOR | *2*: ADD_OOR |
| 91 | MUL_PAN / MUL_PAN_R |  |  |
| 92 | ADD_OT2 / ADD_OT2_R |  |  |
| 93 | ACC_A |  |  |
| 94 | ACC_B |  |  |
| 95 | OUTL |  |  |

What moved against `la32sched.h`'s TABLE, and why (all for timing; the reference's words are unchanged, check 4):
1. **The state RAM and the ROM are read through the block RAM's output register** (data two clocks after the
   address): STR_PH 0 → 1, STR_V0 1 → 4, STR_V1 2 → 5 (each read in time for its add's operand register); EXS =
   POW + 2 everywhere (EXS_PH 3, EXS_R0 6, EXS_R1 7, EXS_P1 13, EXS_P2 15, EXS_W1S 26, EXS_W2S 29, EXS_W1P 84,
   EXS_W2P 85).
2. **The exp and the log-sine ROM are one single-port block RAM** (1024 × 16, one RAMB18): POW and LS never meet in
   a clock (the reference's only meeting was clock 9: POW_P1 + LS_2).
3. **The ramp add is split**: ADD_Rn puts the raw 27-bit sum into the ramp's own register (+ a carry flip-flop);
   the ramp test (RT_Rn: the target compare, stop, status, snap, hold, the 1C3 level) is glue in the next clock
   (field `rt`): RT_R0 8, RT_R1 9; STW_R0 9, STW_R1 10, INT_R0 9, INT_R1 10, INT_E1 11, INT_E2 12 (the order of the
   four interrupt tests, and so `la32.cpp`'s priority, is kept).
4. **The adder's operand registers** (loaded in the clock before): an adder operation that reads an adder (or
   ramp-test) result is at least two clocks behind it, so the synth chain runs 5–30 (T12 10, T14 12, T30 11, T32 13,
   T50 15, L2 16, L3 17, T34 18, L4 19, T52 20, T53 22, T56 23, T46 24, T49 26, PREW 30), T27 10 / T22 11, SM5 63
   (WR_SM 64, RD_SM 65–67), and the back part OT2 92, ACC_A 93, ACC_B 94. Values made in the clock before by the exp
   stage, the product register, the PCM port or the address glue are read late (micro-word bits FA / FB).
5. **The PCM address glue** follows the phase: GL_PCMA 5, PCMQ1 6, ADD_PH2 6 (PH late), GL_PCMB 7, PCMQ2 8.
   **The requests leave in clocks 6 and 8 (the reference's table: 5 and 7), the deadlines stay clocks 80 / 81: 74
   clocks = 753 ns from the first request, 73 = 743 ns from the second** (the controller as built answers within 37 /
   50 clocks: `hdl/hyperram/README.md` 3.6).
6. **The ring read and write are split**: RG_R 87, RG_W 88 (with MUL_OT5 88, MUL_OT6 89): the back part still ends in 95.
7. **TG is read one clock before the update** (RD_TG 60 → 59) so SM3's operand register takes it from the latch.
8. **The control ROM is read two clocks ahead** (a second word register): words 0–4 are the same in every class.

### 4.2 Registers

| Group | Bits (synthesis) | What |
|---|---|---|
| control ROM | 3 × 96 × 36 (in LUTs, Vivado's choice) | read one clock ahead into `uw` (36 FF; Vivado replicates the fields with a large fanout); `ad` (adder: A select 5, B select 5, carry select 3, output function 2) and `md` (multiplier: 3 + 3 + 1) decoded from the same ROM word in the clock before |
| counters | clock 7, slot 5, run 1 | `frame_start` sets slot 0 clock 0 |
| persistent | 91 | CR0, CR1, CR3 & F3 (1C2 is not stored: nothing reads it), the low-byte latch, W46, SM0–2, INTF, INTV, RCEN / RCSEL / SFLIP |
| copies of memory reads | CTRL, WAVE, RW0, RW1 (64) with the ramp rate flags, LS1 / LS3 (one register), the product copies M2, M3, M4 (trimmed to what is read) | loaded LAT clocks after the read (check 4) |
| group A (the adder's bus) | 6 registers, 123 bits for 28 names | A0 PHASE T34 T56 T46 T49 PRE OOR OT2; A1 NV0 PH2 T12 L3 T52 T53 T24 T26 SMT4 SMT5; A2 NV1 T22 T30 L4; A3 T9 T27 L2; A4 T5 T50; A5 T32 |
| group E (the exp stage) | 2 × 20 | E0 PPH PR0 PR1 P1 W1; E1 T21 W2 |
| flags | 22 | T31, T14C, L3C, L4C, ZS, Z1, Z2, SMC, ST0, ST1, the two ramp carries |
| glue | 30 + 20 | FL, T45, T44; PH, END1, END2 |
| pipeline stages | 4 + 4 + 3 | the interpolation step and the shift beside the ROM's output register; the low bits beside its latch |
| product register | 22 (in the DSP48) | the multiplier's output register, read like a memory's output (`prod_q`) |
| PCM | 19 + 30 + 4 | the address (= WA1 / WA2), the two words (each the answer's bits until its deadline, then decoded) and their sign bits, the answer pointer and arrival flags |
| ring | 14 + 1 | RS, the bank |
| accumulators | 8 × 21 + 21 | the 8 sums; `acc_q` = the accumulator the next ACC operation adds to, read with the decode (no accumulator is written in the clock before an ACC operation) |
| output words | 4 × 16 | saturated at the end of slot 31 |
| operand registers (after the redesign) | 27 + 27 + 1, the late selects ~16, the second word register 38, the current-op decode ~15 | XA, XB, XC; one-hot late selects and masks; the ROM read two clocks ahead (the O1 / OT5 / TG copies, `acc_q` and PD1 / PD2 fell away: the PCM words are kept decoded, 2 × 14 + 2 sign bits) |
| **total** | **1 062 FF** (Vivado, the operand-register build; 984 before the operand registers) | bound 1 100 |

Three formats differ from the reference's registers and are restored by their readers and by the debug record (so
the R lines still show the reference's values): T5 is stored as its clamp (T5 = 10b & clamp >> 2), T21 as the exp
output (T21 = y >> 4), SMT4 as the raw sum (SMT4 = ~SMC · FF00H | sum >> 6).

Memories not cleared by `rst`: the register file, the state RAM, the ring store (initial contents 0 at configuration), as chorus and reverb.

**The ring bit on an even slot**: the slot adds nothing to the accumulators (ADD_ACC_A / ADD_ACC_B write only when not
CTRL b5 = 1 on an even slot; the raw bit, so an interpolating PCM slot with it is silent too); the rest of the slot runs,
and its output before the ring stage feeds the odd slot after it. From Nuked-MT32 5dc6688, **not measured by us** (the
D-550 firmware never sets the bit on an even slot; `docs/la32_registers.md` CTRL b5). One gate on two registers that
exist (CTRL, the slot counter): no flip-flop. Checked by `tbrun.py ringeven` (in `check-hdl-la32-quick`).

### 4.3 The control: one micro-word per (class, clock)

As designed on paper before the VHDL; what changed while building is section 4.7 (the micro-word has 36 bits, the ROM is read two
clocks ahead).

The table's operations become micro-words in a ROM read one clock ahead into a word register `uw`. **Address =
class (2 bits) & clock (7 bits)**; class 0 = synth, 1 = PCM interpolating, 2 = PCM two-level (CTRL b7, b6). 3 × 96 =
**288 words of 34 bits** (9.8 kbit). Fields, one operation per resource and clock:

| Field | Bits | Codes (0 = nothing) |
|---|---|---|
| `rf` | 4 | register file port B: RD_PITCH, RD_CTRL, RD_WAVE, RD_RW0, RD_RW1, RD_TG, WR_SM, RD_SM0, RD_SM1, RD_SM2 |
| `str`, `stw` | 2 + 2 | state RAM read / write: phase, ramp 0, ramp 1 |
| `pow`, `exs` | 4 + 4 | exp ROM address / exp stage: PH, R0, R1, P1, P2, W1S, W2S, W1P, W2P |
| `ls` | 3 | log-sine ROM: LS_1 … LS_4 |
| `mul` | 4 | M2, M3, M4, M5, T42, O1, O2, OT5, OT6, PAN |
| `add` | 6 | the 33 adder operations (PHASE, R0, R1, T9, T5, PH2, T12, T27, T14, T22, T30, T50, L2, T32, L3, L4, T34, T52, T53, T56, T46, T49, PREW, T23, T25_I, T25_2, PREI, OOR, ACC_A, OT2, ACC_B, SM3, SM5) |
| `gl` | 4 | glue: DEC, RST, PCMA, PCMB_I, PCMB_2, INT_R0, INT_R1, INT_E1, INT_E2, FL, RG, PCMD1, PCMD2, OUTL |
| `pq` | 1 | PCM request strobe |

How the class is formed: the ROM word of clock k + 1 is read in clock k, so the class must be known one clock before
the first type-dependent word. CTRL is read in clock 1 (register file data in clock 2), copied into the CTRL register
at the end of clock 2; the class (its bits 7, 6) indexes the read of clock 4's word in clock 3. The table's first
type-dependent operation is in clock 4 (ADD_T9 / GL_PCMA); the generator checks that the words of clocks 0–3 are the
same in every class.

The rest of the slot type (ring, smoothing role, slot 31) is not in the address: it is implied by the operation code
and decided from a register bit or a counter, because the operations it governs are few and fixed:
- ring (`ring_on` = CTRL b5 and not PCM interpolating, a register bit): MUL_OT5 / MUL_OT6 / ADD_OOR run only with it;
  MUL_PAN / MUL_PAN_R and ADD_OT2 / ADD_OT2_R are one code each whose operand (PRE or OOR) the bit selects;
- smoothing update (slot counter bits 2–0 in 1…3): RD_TG, ADD_SM3, ADD_SM5, WR_SM; smoothing load (bits 2–0 = 7):
  RD_SM0–2; slot 31 (counter = 31): OUTL.
The generator expands the table for all 30 slot types exactly as `la32sched.h`'s `expand()` and checks that the core's
rule (ROM word + implied qualifier) executes the same operations in the same clocks for each of them.

**Every decision from a micro-word, a register bit or a counter.** Where `la32sched.h` decides from something else:
1. `run_slot`'s type from `r[CTRL]` and the 30 expanded lists → the CTRL register's bits 7–5, the ROM, the implied
   qualifiers above.
2. Role and slot 31 from `i` → decodes of the slot counter.
3. DEC: the coupling select and the sign flip from `i` (`i & 24`, `i & 8`, `(i + 2) & 31` …), 1C0, 1C1 → glue on the
   slot counter and the control registers (Nuked's decoder, the same expressions).
4. The status bytes `0xC0 | i`, `0x40 | ((i + 1) & 31)` → the slot counter (and its increment, 5 bits).
5. RD_TG / WR_SM / RD_SM addresses from `i` → address glue on the slot counter bits.
6. RG_R `ring[bank ^ 1][(i - 1) & 31]`, RG_W `ring[bank][i]` → the slot counter, its decrement, the bank flip-flop.
7. ADD_T30's `i & 1`, ADD_SM3 / SM5's `k = (i & 7) - 1` → slot counter bits.
8. `write()` between slots → the CPU port writes port A at once; the testbench writes between slots with `ce` low.
9. PCMD's `pcm[]` → the PCM port: data registers loaded on `pcm_valid`, the table's PCMD clocks are the deadline.
10. The ADD cases' arithmetic "written out in its case" → operand multiplexers and output functions keyed by `add`.
11. EXS's inversion conditions, RST's bit select, ACC's channel and pan-7 test → register bits (SFLIP, FL, ZS, Z1,
    Z2, PD bit 7; RCEN, RCSEL, W46; CTRL b4–3, b2–0).
12. The 32-slot frame loop → slot and clock counters, restarted by `frame_start`.
13. `acc_frame`, `sample`, `slot_out`, `cover`, `dump`, `chk`, the faults → the debug record and the testbench.

### 4.4 Registers: one bus per resource, temporaries shared by a generated allocation

As designed on paper before the VHDL (section 4.7 for the changes).

Named registers as in the reference would be about 1 300 flip-flops (the reference's ~95 temporaries, 1 260 bits,
plus state). Most temporaries live a few clocks and the synth and PCM paths never run in one slot, so:
- **Every result goes onto its resource's bus** (adder, multiplier, exp stage, glue) and into a physical register of
  that bus's group. Names of one group whose lifetimes never overlap in any of the 30 slot types share a physical
  register. The allocation is computed by the generator (interval colouring over the expanded table) and emitted as a
  VHDL package of indices; the core reads each name through an alias of its physical register (aligned at bit 0, so a
  register's input is its bus and a load enable: sharing adds no multiplexer). The generator checks the lifetimes.
- **Block RAM outputs are registers**: a memory read in clock k holds its data in the memory's output latch until the
  next read of that memory. PITCH, TG, PH26, V0, V1, LS2, LS4 and the exp ROM word are read from the latch. Names
  needed after the next read get a copy register loaded at the end of k + 1 (CTRL, WAVE, RW0, RW1, LS1, LS3,
  SM0–2): a reader in clock k + 1 takes the latch, a later one the copy. The generator checks every such read against
  the list the core uses.
- Retimed against the table (the state RAM is the machine's alone, so nobody can see it): STR_PH 0 → 2, STR_V0
  1 → 5, STR_V1 2 → 6, so that ADD_PHASE / ADD_R0 / ADD_R1 take the read from the latch (saves 78 flip-flops). The
  register file reads stay at clocks 0–4 (the commit-point definition); SM0–2 are loaded one clock after their read
  (65–67), which nothing can see.
- The persistent registers as in the reference (CR0, CR1, CR3 & F3, W46, SM0–2, INTF, INTV), the low-byte latch, the
  8 accumulators (21 bits) and the four words (16 bits) as flip-flops. 1C2 is written by the firmware and read by
  nothing: not stored.

### 4.5 Memories

As designed on paper before the VHDL (section 4.7: the exp and log-sine ROM is one single-port block RAM, read through its output
register; the PCM requests leave in clocks 6 and 8).

| Memory | Size | Ports | Where |
|---|---|---|---|
| register file | 192 × 16 | A: CPU write (high byte commits), B: machine read / write (file 5 working copies) | 1 RAMB18, true dual port; port B keeps its output on a write; the ports never meet at one address (a CPU word is deferred a clock: 1.3) |
| state RAM | 96 × 26 | one read, one write per clock | 1 RAMB18, simple dual port |
| exp + log-sine ROM | 1024 × 16 (0–511 powrom · 16 + powdrom, 512–1023 log-sine) | POW, LS: one synchronous read each | 1 RAMB18, dual port ROM |
| control ROM | 288 × 34 | one synchronous read into `uw` | Vivado's choice (block RAM: +1 RAMB18, else LUTs) |
| ring store | 2 × 32 × 14 | read (bank of the previous frame, slot i − 1), write (this bank, slot i) in clock 87 | distributed RAM |

The PCM port: `pcm_req` (one clock, the `pq` field) with `pcm_addr` (19 bits, the word address) at clocks 6 and 8
(PCMQ1 / PCMQ2, one clock behind their address glue GL_PCMA 5 / GL_PCMB 7: section 4.1 item 5);
`pcm_valid` / `pcm_data` answer in request order and are stored when they come, decoded in the deadline clock (1.2); **the latest allowed
answer is clock 80 for word 1 and clock 81 for word 2** (ADD_T23 in 81 and ADD_T25 in 82 read them): 73 clocks = 743
ns after the second request. A late answer sets the debug flag `pcm_late` (the testbench fails on it).

### 4.6 Operand registers in front of the adder

**Form.** The adder's operands are loaded into operand registers XA, XB, XC (carry) in the clock before the
operation, by the multiplexer trees that today sit in front of the carry chain; in the operation's clock only a short
multiplexer (operand register or a *late* source) sits before the carry. The selects for the operand trees must be
known one clock earlier, so the control ROM is read two clocks ahead (a second word register); the first
type-dependent word is clock 5, read in clock 3 when CTRL is known (check 2 now asks for clocks 0–4 equal in all
classes).

**Which reads are late (forwarded) and how that is decided.** A read is late when its value is made in the clock
just before the operation. Two kinds:
- *Adder → adder* (and ramp test → adder): **retimed, no forwarding.** T12, T27, T22 one clock after the ramp test;
  T14, T52, T53, T49, SM5 one clock later; the back part becomes OT2 92, ACC_A 93, ACC_B 94 (OT2's result two clocks
  before ACC_B). It fits in every slot type, the two-level PCM slot with ring included (computed: OUTL stays at 95).
- *Exp stage, product register, PCM port, PCM address glue → adder*: **late source.** PPH, PR0, PR1, T21, W2 (exp
  stage), M3, M5, O2, OT6, OT1 (product register), PD1, PD2 (taken from the port into decoded registers on arrival),
  PH (the address glue). Retiming these would cost a clock each on the PCM path and the back part of a ring slot would
  not fit in 96 clocks.

The choice per operand is **a bit per side in the micro-word (FA, FB), generated by `gen_ctl.py` from the table's
data flow**: FA / FB = 1 where, in some slot type of the class, the side's value is written in the clock before the
operation. The core takes the late source when the bit is set and the operand register otherwise; there is no
comparison of names or clocks in the VHDL. Check 4 then reads every operand at the clock the core reads it (the clock
before for an operand register, the operation's clock for a late read) and requires the reference's producer; a new
check 9 requires that a late side holds only late-capable names (the list above) or names that do not change in the
slot (CTRL, CR1, CR3, W46, RW0, RW1, END1, END2), and that the late carry (ACC_A, OT2: OT1 bit 6) is valid in its clock.

Expected cost: XA 27, XB 27, XC 1, the second word register 38, the current-op decode ~15, the decoded PCM words
replace PD1 / PD2; the O1, OT5 and TG copies and `acc_q` fall away: about +75 FF (→ about 1 060). LUTs about
neutral (the trees move, a short late multiplexer is added).

### 4.7 What changed against the design on paper while building

- 4.3 (the paper design's 0.2): the micro-word has 36 bits (field `rt`, the ramp test, 2 bits); the class rule is unchanged (the first
  type-dependent operation is now in clock 5, the check still asks for none before 4).
- 4.4 (0.3): "sharing adds no multiplexer" held only once every adder result went through **one result bus** (the first
  build gave each member its own output function and so a multiplexer per register); the multiplier group became the
  DSP's product register plus copies (M2 / O1 / OT5, M3, M4); copies also for TG; the log-sine copies need 2
  registers. Retimed far more than planned (see "The schedule as built").
- the adder's operands (the estimate before coding): still no operand registers in front of the adder; instead the selects are decoded one clock ahead, the operand
  multiplexers are source arrays, the output functions are three, and the accumulator operand is read one clock
  ahead. The expected critical path (the exp stage) was not the critical one; the adder was (the out-of-context synthesis).
- 4.5 (0.5): the exp and log-sine ROM is one single-port block RAM; the state RAM and the ROM are read through their output
  registers.
- 1.3 (0.6): the PCM requests leave in clocks 6 and 8 (73 clocks = 743 ns from the second request to its deadline
  in clock 81, 74 = 753 ns from the first to clock 80; the reference's 5 and 7 gave one clock more each).
- 4.9 (0.7): LUT 1 383 (expected 1 250), FF 984 (850), slack +0.57 ns (≥ +1.5 expected).
  Since then the operand registers (section 4.6): LUT 1 407, FF 1 062, slack +1.274 ns (section 3).

### 4.8 Where the reference was not already a machine

Section 4.3 lists the decisions `la32sched.h` makes from other things than micro-words, registers and counters, and the
circuit for each. In addition, while building:
1. "A memory read: data in the register at the end of the clock" → the block RAM's output latch is that register;
   names read after the next read of the same memory get a copy register; the state RAM and the ROM are read through
   the block RAM's output register (latency 2). Check 4 proves every read's source against the reference.
2. "MUL: one product per clock, unregistered" → the DSP48's product register, read like a memory output, with copies
   for M2, M3, M4, O1, OT5 (read after the next product).
3. The ramp add's output function (compare, stop, status, snap) in the adder's clock → split into the add and the
   ramp test one clock later (no artificial delay: the test's results are first needed two clocks after the add).
4. The adder's arithmetic "written out in its case" → three registered selects (A, B, carry) over source arrays and
   one result bus with three output functions; T12 / T31 have their own glue.
5. The reference's temporaries T5, T21, SMT4 → stored in the form their producer makes them (unshifted); the readers
   shift (wiring), the debug record shows the reference's form.
6. `write()` between slots → the CPU port writes in any clock with the machine running; the reference takes a write
   at the start of any clock (`slotm`), and the collision bench (2.3) maps the core's clock onto it.

### 4.9 Budget (before coding)

| Resource | Expected | Bound | Where |
|---|---|---|---|
| DSP48 | 1 | 1 | the 14 × 8 multiplier, combinational |
| RAMB18 | 3 (+1) | 3 (+1 for the control ROM) | register file, state RAM, the two ROMs; the control ROM if Vivado puts it there |
| LUT | ≈ 1 250 | 1 500 | adder operand muxes ≈ 260, adder + output functions ≈ 150, exp stage ≈ 100, multiplier operand muxes ≈ 70, exp ROM address mux ≈ 50, log-sine address ≈ 25, glue (GL_FL ≈ 80, PCM addresses ≈ 60, DEC ≈ 20, interrupts ≈ 20), accumulator select + 4 saturators ≈ 130, ring store ≈ 28, control ROM and decode ≈ 120, CPU port and register loads ≈ 100 |
| FF | ≈ 850 | 1 000 | accumulators 168, words 64, persistent 94, copies (CTRL, WAVE, RW0, RW1, LS1, LS3) 90, adder group ≈ 150, multiplier group ≈ 90, exp group ≈ 40, glue (FL, T45, T44, PH, flags) ≈ 60, PCM 52, `uw` 34, counters ≈ 15 |
| worst slack | ≥ +1.5 ns | +1.5 ns | the exp stage (ROM output, interpolation, shift by 0–15, inversion) is the expected critical path |

If a bound is exceeded: stop, attribute the cost (the synthesis writes `cost.rpt`: the LUTs per register group), report.

## 5. Differences from the documents

None open. The first build's proposals (the PCM window, `frame_start` from the reverb's step 7F) are in
`docs/system.md` 7.1, 7.3, 7.8; the window is 74 / 73 clocks from the two
requests (section 4.5; the first build's "732 ns" counted the second request to clock 80, word 1's deadline).

## 6. Not built, what cannot be checked, what a later session owes

- The PCM memory is outside the core (the testbench answers from the two ROM images).
- No firmware log is replayed against the core any more (gate 2 is retired, `docs/checks.md`). Its last pass was on
  the collision rule (the computing host), before the testbench's generics `RESYNC` and `PCM_LAT`; it had
  replayed two windows of a firmware log (0.0-0.2 s, the init writes, and 10.0-12.1 s, the first note and two seconds
  after it), not the whole 12 s.
- The +1.5 ns slack asked first is reached only by the run of 2026-12-06 (+1.578 ns; +1.274 ns on an earlier run, the
  run-to-run variance about ±0.3 ns); the bound is +1.2 ns (section 3).

## 7. Workarounds in force

Numbers 2 and 6 went with gate 2; the others keep their numbers (they are cited).

1. **Gate 1 and the no-image cases run with the test generic SKIP** (the core skips the clocks whose word is empty in
   every class: 52 of 96 run), except `ring@96` (300 frames at the real cadence, R lines); the collision bench and the
   even ring slots run at 96. Reason: GHDL's mcode runtime (about 70 ms per frame with SKIP, 100 ms without, on the
   shared machine). Check 8 proves the skipped clocks change no relation. Removes it: GHDL with the LLVM or GCC
   backend, then every case at 96.
2. (Gone with gate 2: the firmware log's two windows, section 6.)
3. **GHDL needs `-frelaxed`**: the register file is written as Vivado's true-dual-port template, a shared variable of
   a non-protected type (VHDL-2008 wants a protected type, which Vivado cannot infer as block RAM). Removes it: a
   simulator or synthesis tool that accepts both forms (none here).
4. **The same-clock order of a CPU write against the machine's access** (1.3: the CPU's after the machine's in the
   register file; the clear before the test) is decided by the simplest circuit, not by a record of the chip [O].
5. **The collision bench's instants are the bench's**, not a CPU's (section 2.3): up to 30 writes a frame, a word's
   two bytes 2-6 clocks apart. Real CPU instants come in the joined system (`hdl/vhla_synth`; the /INT into the CPU's
   INTE0: `make check-hdl-synth-int`).
6. (Gone with gate 2: its firmware log's location.)

## 8. History

The working record (the estimate before coding, the first build's gates, synthesis and report, the operand
registers' plan and runs) is not published; it is not needed to work on the block.
