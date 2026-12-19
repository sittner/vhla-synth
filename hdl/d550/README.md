<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# The bus block, the gate array block and the card block in VHDL (`d550_bus`, `d550_ga`, `d550_card`)

This file describes the current state.

Specification: `docs/system.md` 7.6 and 7.7 (from 3.1, 3.2, 4.1, 4.2). Reference: the
emulator's board model (`model/emu/d550.cpp`: `read()` / `write()`, `f9bf_read`, `report`, `tick`, `lcd_start` /
`lcd_buf_write` / `lcd_trigger`), which reproduces the 32 bench logs recorded 2026-11-29 (`make check-gabench`).

## 1. What the blocks are

### 1.1 The files

| File | Content |
|---|---|
| `rtl/d550_pkg.vhd` | the target codes (`T_NONE` … `T_BDEV`) and the gate array block's debug record |
| `rtl/d550_bus.vhd` | the decode of 7.6 (banks, /EA net, FFB0–FFBF as "none"; boot mode: section 1.6), the latched cycle (`a_q`, target, `wd_q`), one-clock read / write strobes per target in the clock after `bus_rd` / `bus_wr` fall, the read multiplexer (unused: FFH; an outside device through `xt_sel` / `xt_rdata` where the decode finds none), **the read data's hold register `din_q`** (section 1.2 item 2), the HyperRAM byte client (read requested behind `bus_as`'s first clock, write behind the first `bus_wr` clock, byte held from `valid`), `bus_wait` (`wt_q`: a HyperRAM read's byte missing, section 1.3), the dirty strobes (tone RAM, card: the debug port's, at the write strobe), the store strobes `cnt_tone` / `cnt_card` (the flash CPU's counters, `docs/system.md` 7.4.2: one clock, in the clock of the stored byte's HyperRAM request), the card window's address from the card base (`card_base`, 6.2: 200000H + base × 8000H), the command channel FC10–FC1F (`T_CHAN`: `chan_a`, `chan_wr`, `chan_rd`, `chan_rdata`, both modes); generic `FAULT` (the planted faults: 1 the hold removed, 2 /EA not forced in boot mode, 3 the card window without the card base) |
| `rtl/d550_ga.vhd` | 7.7 (the read of F9BF clears the report the CPU took: section 1.2, "the read-to-clear race"; generic `FAULT` 1 = the race's planted fault: the strobe clears the first pending report): F800–F803 and the parity over five bytes, the held word presented in step 7F (`rv_wr` combinational: `hold_v and frame_sync and not step_ce`), the answer (`ans_arm`, `ans_run`, 9-bit `ans_cnt` to `T_ANS` = 306 behind the frame start), the reports (`ip_r`, `ip_l`, `st`), `int2_n` with `rel_cnt` (`T_REL` = 32, loaded by every read of F9BF: section 1.2, "INT2's release"), the LCD buffer and snapshot (2 × 64 × 8 LUT RAM, copy in 63 clocks), the sender (`lcd_cnt` 10 bits, `lcd_k`, `rd_ix`, `send_end`, `lcd_fix`, `lcd_busy`; pins `lcd_d`, `lcd_rs`, `lcd_e` with E high from 1 to 7 crystal cycles behind the byte), the scan latch (S0–S4 on `key_scan`) and the returns (the result register of `d550_keys` at F93F; `T_SETTLE`, `KEY_DIV`, `KEY_SMP` passed through). All times but the key reader's are generics counted in `xtal_ce` |
| `rtl/d550_keys.vhd` | **the key returns through the 74HC165 (section 1.4)**: the settling wait (`wrun`, `wcnt` 10 bits, `T_SETTLE` = 394 clocks), the sequence (`srun`, `ph` 4 bits to `DIV` = 12, `slot` 4 bits: SH/LD low in slot 0, CLK high in the second half of slots 1–8, QH sampled by the edge that raises CLK), `sh` 8, the result `res` 8 (FFH after reset; loaded only if no write came since the wait started: `sval`), pins `key_ld_n`, `key_clk` from registers. A sub-entity of `d550_ga` because its timing is counted in system clocks, not `xtal_ce`, and it has its own generics and the planted fault's parameter (`SMP_SLOT`); the read multiplexer stays in `d550_ga` |
| `rtl/d550_card.vhd` | no register: `mounted`, `writable` and the card base are the flash CPU's card register and card base (`docs/system.md` 7.4.2, `fw/flash/hw.h` R_CARD_REG, R_CARD_BASE) as levels; the status byte F8H / FEH / FFH; which window accesses go to the HyperRAM ("no card": none, the window reads FFH; read-only: reads only) |
| `rtl/d550_wrap.vhd` | the three joined: the unit of the synthesis figure; the card register and base in, the command channel's strobes and the store strobes out, `d550_bus`'s LA32 offset `la32_a` (`(A & 3F) \| ((A >> 8) & 7) << 6`) and chorus address `cho_a` (A2-A0) out, so that no top level forms an address of its own (generic `BUS_FAULT`) |
| `tb/hc165.vhd` | the carrier's 74HC165 for the testbench (section 1.4): function table, wiring A–H = R0–R7, SER = 1; time counted in system clocks (`T_CO` 6 ns, `T_IN` 2 ns, `T_PD` 88 ns or 111 ns); QH is 'X' from a register change until `T_CO + T_PD + T_IN` behind it; assertions (counted, each a testbench error): SH/LD low, CLK high / low shorter than 47 ns, CLK↑ with SH/LD low or less than 44 ns behind SH/LD↑, A–H changing less than 44 ns before or 5 ns after SH/LD↑ |
| `tb/tb_int2.vhd` | `check-hdl-ga-int2` (section 1.2, "INT2's release"): `d550_ga` alone, a report's arrival swept over every clock from 40 in front of the read strobe to 260 behind it in three scenarios (an LCD report pending and a reverb answer arriving, the reverse, nothing pending); `int2_n` judged at every clock against the rule and its high time in front of each new edge against the CPU's bound (generics `T_REL`, `MIN_X`, `SMP_GAP`, `OFF_LO`, `OFF_HI`) |
| `tb/tb_d550_log.vhd` | the event-log testbench (section 2.2) for gates 1–3 and the key cases; the key matrix's return lines go into `hc165` and its QH into `d550_ga` (`key_q`); generics `FAULT` = 3 (the reader's samples one slot early), `HC_TPD`, `KDIV`; generic `RV` adds the reverb core (`hdl/mb87126`) on the word port (gate 3) and reads its coefficient / address register from the core's debug record (`rdbg`); the accesses with the CPU core's edges (`PH`) and the waits, the HyperRAM responder (`HY_LAT`, `HY_RND`, `HY_MEM`, `SEED`, `WMAX`: section 2.2) |
| `tools/tbrun.py` | the gates: emulator runs with `--bus-log`, the stimulus, the model's expected events (the INT2 rule with `T_REL`, checked to reproduce the model's own INT2 edges with `T_REL` = 0), the comparison; `keys`, `keys-plants`: the key reader's directed cases; `hyper`: the HyperRAM reads' waits (section 1.3) |

Outside the block: `d550emu --bus-log` (logging only) and the parity fix (section 4 item 1); `gabench.py emuall` checks the fix;
`hdl/mb87126/tools/tbrun.py` gate 2's message counts the even words as refused.

Checks: `docs/checks.md`, level-2 line `d550`.

### 1.2 The CPU side: the contract with `vhdl78312/hdl/upd78312`

What the core and `d550_bus` do (`vhdl78312/hdl/upd78312/README.md` 1, 4.4, 4.5). All signals in the one clock domain; the core changes its bus
signals only at its two edges, S (a state's start) and H (its middle), each the clock behind a phase enable; at the
D-550's fXX / 2 a phase is one crystal period (8 or 9 clocks), m = MM's wait states (0 behind the firmware's first
instruction, MM = 07H).

| Port (CPU side) | Dir | Width | Valid / when |
|---|---|---|---|
| `bus_a` | CPU → bus | 16 | the external cycle's address (CA) from the S that ends its first state T1 to the S that ends the cycle (and beyond, to the next cycle's S of T2) |
| `bus_as` | CPU → bus | 1 | the address strobe (the bus is not multiplexed): high from the S that ends T1 to H of T2 (one phase), external cycles only; also behind a doubled first state only this one phase (`vhdl78312/docs/upd78312/cpu.md` 7) |
| `bus_we` | CPU → bus | 1 | from the S that ends T1 (with `bus_a`, `bus_as`) to the cycle's end: the cycle is a write; a HyperRAM read is requested at `bus_as`'s first clock and none before a write |
| `bus_rd`, `bus_wr` | CPU → bus | 1 | from the S that starts T3 to H of the cycle's last state (T4 + m + the waits of `bus_wait`): the states in which the chip drives /RD, /WR low; only external cycles |
| `bus_dout` | CPU → bus | 8 | valid in every `bus_wr` clock (DO is not changed while a write runs) |
| `bus_din` | bus → CPU | 8 | taken by the core at H of the cycle's last state (where `bus_rd` falls); the core's pin latch is open in that state's first half, so the byte must be valid **from the S that starts the last state** to that H (the core's held-input constraint: 8 clocks before H). `d550_bus`'s register `din_q`, loaded from the read multiplexer at every S (`state_ce`) while `bus_rd` is high |
| `state_ce` | CPU → bus | 1 | the core's S enable (`din_q`; '1' by default: a bench without the core's edges loads it every clock) |
| `bus_wait` | bus → CPU | 1 | a register of `d550_bus`; the core looks at it in the clock that ends at the S in front of an external cycle's last state: high there inserts one more wait state (`bus_rd` / `bus_wr` stay high, `bus_a` held, nothing taken), and it is looked at again at the next S; ignored in every other clock and by internal cycles. A single-cycle path into the core (it may change at any clock) |
| `ea_n` | bus → CPU | 1 | live (/EA): 0 in boot mode, else P0.4's latch while PM0.4 = 0, else 1 |
| `p0`, `pm0_4` | CPU → bus | 8, 1 | the P0 latch and P0.4's direction bit (the bank and /EA) |
| `int2_n` | ga → CPU | 1 | INTE1 / P2.2 |

(`p_wide` is not on this bus: it belongs to the core's peripherals' port group, `vhdl78312/hdl/upd78312/README.md` 1.)

What `d550_bus` makes of it (registered): `a_q`, `wd_q` and the decoded target are taken in every clock with `bus_rd`
or `bus_wr` high; **a write strobe in the clock after `bus_wr` falls, a read strobe in the clock after `bus_rd` falls**
(so the byte the CPU took is the one before a read's side effect: F9BF, the chorus's read latch), both with `a_q` /
`wd_q` and one target's select; a HyperRAM read is requested at the edge behind `bus_as`'s first clock (`bus_we` = 0;
the address and the target are there from the S that ends T1), a write at the edge behind the first `bus_wr` clock
with `bus_dout`; the read multiplexer is combinational from the latched target (the targets' `dout` are combinational
from the address and a latch, 7.3.1), the HyperRAM's byte held from its `valid` (`hyd`). **`bus_wait` = `wt_q`**: set at
the edge that raises a HyperRAM read's request (target HyperRAM, `bus_as` = 1 and `as_q` = 0, `bus_we` = 0: a fetch
too), cleared at the edge at which `hy_valid` = 1 loads the byte into `hyd`; no other target and no write raises it.

**The contract both sides keep** (each item is checked: `vhdl78312/hdl/upd78312` gates 1 - 5, this block's gates 1 - 3 and
`hyper`):
1. The core's bus outputs change only at its S and H edges; `bus_we` and `bus_a` from the S that ends T1 to the cycle's
   end; `bus_dout` valid in every `bus_wr` clock; two and a half states with `bus_rd` and `bus_wr` low
   between two cycles' strobes (the last state's second half, the next cycle's T1 and T2).
2. `bus_din` valid from the S that starts the cycle's last state to its H: `d550_bus` holds it (`din_q`, loaded at every
   S while `bus_rd` is high: the last load is that S), whatever the target does in the half state behind it (the gate
   array's report flags and the key register change at any clock); the multiplexer behind it selects by `sel_q`
   (latched with the first `bus_rd` clock), the HyperRAM's byte from `hyd`. `ga_smp` marks a load with the gate array's
   byte (below). The constraint's held input is `din_q` (8 / 7 clocks to the core's set: `hdl/stage1/tools/mcp_stage1.py`).
3. **The HyperRAM read has no fixed deadline**: its byte must be in `hyd` at an edge V with V
   <= D − 1, D the S that starts the last state; `bus_wait` holds the cycle one state (two phases) at a time until it
   is. From the request: **305 / 478 / 641 / 804 ns** for 0 / 1 / 2 / 3 waits at fXX / 2, m = 0 (the fewest clocks;
   `vhdl78312/hdl/upd78312/README.md` 4.5), so the arbiter's worst case of 7.8 (PCM first, as built: the answer 63 clocks =
   641 ns after the request, the byte in `hyd` a clock later; `hdl/hyperram/README.md` 2.2) costs three waits.
4. `bus_rd` / `bus_wr` only for external cycles: data, stack, external fetches, **FFB0–FFBF** (the chip's external
   access area); never for internal RAM, SFR or mask-ROM cycles. `bus_wait` acts on external cycles only.
5. Writes are buffered (`ha`, `hd`), never waited: the controller serves the CPU's requests in their order and accepts a
   read while the CPU's previous write is still open (one write and one read at the most: `vhdl78312/hdl/upd78312/README.md`
   4.5); `hy_valid` answers reads only. (A requirement of the controller, `docs/system.md` 7.8.)
6. `ea_n` as a live input; the P0 latch and PM0.4 as outputs; INTE1 accepts a low or high level of `T_REL` = 32
   crystal cycles (NEC's manual asks for "wider than three system clocks" [M p.178, 4-99]: more than 24 crystal cycles at the
   set-up's fXX / 8, so four clocks, 32; checked against the CPU's edge detector in the run of 2026-12-05: it takes a release of 16 crystal cycles at
   fXX / 8, 4 at fXX / 2, at every phase: `hdl/stage1/README.md` 10, `docs/system.md` 7.7, 9.5).
7. A HyperRAM that never answers holds the CPU in its cycle (the core simply waits, as a chip with a ready pin would);
   the test benches bound it (`WMAX` here).

**The read-to-clear race** (found in `hdl/stage1`, settled): a read
of F9BF returns the byte `din_q` took at the S in front of the last state and clears a report with its read strobe,
about 10 clocks later at the D-550's phases (the H, then the strobe in the clock behind `bus_rd`'s fall). Before the
fix the strobe cleared the first pending report, so a report set inside that window was cleared without the CPU
having seen it (its INT2 fall a few clocks long; the reverb's answer lost behind an LCD report read). The model
(`d550.cpp` `f9bf_read`) returns and clears in one step, and 4.1 says "one read returns one report, the read clears
it": the RTL contradicted both. Now: at each load of the gate array's byte (`ga_smp` from `d550_bus`) `d550_ga` notes
the reports pending (`seen_r`, `seen_l`); the strobe clears the one the byte showed (the reverb's first) and nothing
when it showed 00H; a report set after the load clears its own note, stays pending and INT2 gives it a new edge
(`T_REL`). `hdl/boot/tb/tb_boot_bus.vhd` sweeps an LCD report over 61 clock offsets around a read: every report read
exactly once now; with the old rule (`d550_ga` FAULT 1) offsets 27 - 32 (PH = 4) lose it (the run of 2026-12-06). That
sweep polls F9BF and looks at no INT2 edge; the edges are `check-hdl-ga-int2`'s (below).

**INT2's release** (`docs/system.md` 7.7): **every read strobe of
F9BF (or F97F) holds `int2_n` high for `T_REL` crystal cycles** (`rel_cnt` loaded at the strobe, counted down by
`xtal_ce`), whatever is pending or set meanwhile; a report the read leaves, or one set in or behind the strobe, pulls
`int2_n` low at the release's end, or at its own arrival if that is later. The CPU's INTE1 removes a high level
narrower than three system clocks as noise (NEC manual 4.7 [M p.178, 4-99]: "signal whose width is wider than three
system clocks must be input to the INTE2 to INTE0 pins"; three are 24 crystal cycles at the set-up's fXX / 8, `T_REL` is four, 32), and the firmware
reads F9BF once per edge (`docs/firmware.md` R13): without the release a report set within a few clocks behind the read
that cleared the last one gave `int2_n` a high time of 0 to a few clocks, the edge was lost and INT2 stayed low with
that report pending (the LCD stops).
**What the original gate array does in this case is not known** and cannot be measured now (the bench is closed; 4.1
bounds the high time behind a read only by "shorter than one sample, 6.2 µs"): this rule is the clone's definition,
and the emulator has it too (`d550.cpp` `f9bf_read` / `resolve_pins`: `int2_rel_x` set at every read).
`tb/tb_int2.vhd` sweeps a report's arrival over every clock from 40 in front of the strobe to 340 behind it (the
release is about 262 clocks) in three scenarios and judges at every clock: `int2_n` low exactly when a report is pending
and the `T_REL`-th `xtal_ce` behind the strobe has passed; more than 24 crystal enables with `int2_n` high in front of
every new edge (the manual's bound, not `T_REL`); the read cleared the report its byte showed. The rule before, planted
once (`T_REL` = 24): arrivals 1 … 189 clocks behind the strobe gave 0 … 23 crystal enables high in front of
the new edge (none at 1 clock: the edge lost).

### 1.3 The HyperRAM read's wait

Decided for the clone: PCM stays before the CPU in the arbiter (`docs/system.md` 7.8); the core has a
wait input; `d550_bus` raises it for a HyperRAM read whose byte is not there yet.

- **The condition**: `bus_wait` = `wt_q` (one register): set at the clock edge behind `bus_as`'s first clock when the
  decoded target is the HyperRAM and `bus_we` = 0 (the same edge that raises the read's `hy_req`: S of T2 + 1, 17
  clocks behind the cycle's start at the D-550's fXX / 2), cleared at the edge at which `hy_valid` = 1 loads the byte
  into `hyd` (set wins: the controller never answers in the request's own clock). The core decides at the S in front
  of the last state (31 clocks behind that edge at fXX / 2, m = 0; at least 2 clocks at one clock per crystal period):
  the raise is always in time.
- **What it costs** (`vhdl78312/hdl/upd78312/README.md` 4.5): the byte may come 305 / 478 / 641 / 804 ns behind the request for
  0 / 1 / 2 / 3 wait states; the arbiter's cases as built (request to answer, `hdl/hyperram/README.md` 2.2): alone (19
  clocks) no wait, one transaction in progress (33 – 35 clocks) one, + one two-word PCM read (49) two, + two single
  PCM reads (63 clocks, in 14 of 95 alignments) three (accepted for the clone, `docs/system.md` 7.8).
- **Writes are buffered**, never waited (`ha`, `hd` at the first `bus_wr` clock): two CPU writes are at least 661 ns
  apart and the controller takes a write within 458 ns; a read right behind a write can find the write still open (498 ns) and is served
  behind it in order (`vhdl78312/hdl/upd78312/README.md` 4.5). The controller must therefore take a read while the CPU's write
  is open and serve the CPU's requests in order.
- **Paths**: CA (the core's S register) → `bus_a` → the decode → `wt_q` is the path that loads `hq` / `ha`, one
  clock; `wt_q` → the core's `cs` is single-cycle (the core's synthesis times it from its wrapper register `r_w`).
  The first is not timed in the block's own synthesis (no input delay); it is timed and met in the joined design of
  every stage's build (section 6; `docs/system.md` 7.8, 8.2).
- **Checked** by `tbrun.py hyper` at the D-550's phases (PH = 0) and at PH = 1, with the responder's latency up to
  the controller's worst case (63 clocks: two or three waits by the alignment) and 78 clocks (three waits, the last
  latency that needs no fourth), and a responder that never answers (the bound ends the run); the real controller is
  played against the real `d550_bus` by `hdl/hyperram`'s bench (`hdl/hyperram/README.md` 2.2).

### 1.4 The key returns through the 74HC165

Specification: `docs/system.md` 7.4.3 (*Scan latch*, *Read*), 6.0.4 (c), 7.7 (row F93F); the firmware: `docs/firmware.md`
"The key matrix", rows K1–K6. **No 74HC165 data sheet was at hand** (nothing was fetched). The figures used
are the standard 74HC family figures of the '165 as the vendors' data sheets tabulate them at 25 °C for VCC = 2.0 V and
4.5 V (in brackets: −40 … 85 °C), **interpolated linearly in VCC to 3.3 V**, which over-estimates every delay (an HC delay
falls faster than linearly with VCC): **[O], not checked against a data sheet.**

| Figure (74HC165) | 2.0 V | 4.5 V | 3.3 V (interpolated) | In system clocks (T = 10.17 ns) |
|---|---|---|---|---|
| t_w SH/LD low, t_w CLK high / low (min) | 80 ns | 16 ns | 47 ns | 5 |
| t_su SH/LD high before CLK↑ (min) | 75 ns | 15 ns | 44 ns | 5 |
| t_su A–H before SH/LD↑ (min); t_h A–H after SH/LD↑ (min) | 75 / 5 ns | 15 / 5 ns | 44 / 5 ns | 5 / 1 |
| t_pd CLK↑ → QH, SH/LD↓ → QH, H → QH (max) | 150 (190) ns | 30 (38) ns | **88 (111) ns** | see below |
| f_max | 6 MHz | 31 MHz | 19 MHz | ÷ 12 = 8.192 MHz is below it |
| V_IL max / V_IH min | 0.5 / 1.5 V | 1.35 / 3.15 V | 0.91 / 2.29 V | |

**The carrier's wiring (defined here):** R0 → A (pin 11), R1 → B (12), R2 → C (13), R3 → D (14), R4 → E (3), R5 → F (4),
R6 → G (5), R7 → H (6); SER (10) to 3.3 V, CLK INH (15) to ground, QH (9) → `key_q`, /QH (7) open, SH/LD (1) ← `key_ld_n`,
CLK (2) ← `key_clk`, VCC 3.3 V (the family's standard pinout, [O]). With SH/LD low the register follows A–H and QH = H:
**the first bit, present after the load without a clock, is R7**, then one bit per CLK rising edge (the '165 shifts on
CLK↑ with CLK INH low): R6, R5, …, R0. The FPGA shifts left (`sh <= sh(6:0) & key_q`): after eight samples bit n = Rn,
no reordering, no inversion (a pressed key reads 0 as on the original).

**1. One read in system clocks** (98.304 MHz, T = 10.1725 ns; `DIV` = 12: one slot P = 12 T = 122.07 ns = one period of
8.192 MHz). Clock 0 is the clock of the F93F write strobe of `d550_bus` (the scan latch loads at its end: S0–S4 change
from clock 1). Every pin is a register; "clock n" is the n-th clock behind clock 0.

| Clocks | Time behind the strobe | SH/LD | CLK | What |
|---|---|---|---|---|
| 1 … 393 | 0.01 … 4.00 µs | 1 | 0 | the settling wait: `T_SETTLE` = 394 clocks to the first clock of the load (4.008 µs ≥ 4 µs) |
| 394 … 405 (slot 0) | 4.008 µs | **0** for 12 T = 122 ns (≥ t_w 47 ns) | 0 | the parallel load: QH = R7 from 394 + t_pd |
| 406 (slot 1 starts) | **4.130 µs** | ↑ | 0 | **the lines are latched** (A–H must be steady from 4.086 µs, t_su; S0–S4 have been steady since clock 1) |
| 411 / 412 | 4.181 / 4.191 µs | 1 | ↑ at 412 | the edge that ends clock 411 samples QH = **R7** (18 T = 183 ns behind SH/LD↓ ≥ t_pd) and sets CLK: the '165 sees CLK↑ t_co later, 6 T = 61 ns behind SH/LD↑ (≥ t_su 44 ns) |
| 394 + 12 k + 5 / + 6, k = 2 … 8 | | 1 | ↑ at 400 + 12 k | sample QH = R(8 − k), then CLK↑: each sample 12 T = 122 ns behind the CLK↑ that shifted that bit in; CLK high 6 T = 61 ns, low 6 T (≥ t_w 47 ns) |
| 495 → 496 | **5.046 µs** | 1 | 1 | the sample of R0 (slot 8); the result register is loaded: **a read of F93F gets the byte from clock 496** |
| 502 | 5.107 µs | 1 | 0 | CLK low; the reader is idle (the eighth CLK↑ shifted SER's 1 in: harmless, the next load overwrites it) |

The sampling window: a bit put out by CLK↑ at the edge of clock n is on QH from n T + t_co + t_pd(max) and is taken by
the edge 12 clocks later: available for t_co (FPGA output plus board, ≈ 6 ns), t_pd and the input set-up (≈ 2 ns):
12 T = 122 ns ≥ 6 + 88 + 2 = 96 ns at 25 °C (26 ns margin), **but only 122 ≥ 6 + 111 + 2 = 119 ns at 85 °C (3 ns)**. The hold
side is safe: the edge that samples is the edge that raises CLK, and QH cannot change before t_co + t_pd(min) behind it.
Finding: 8.192 MHz holds with the interpolated room-temperature figure and is marginal with the interpolated 85 °C
figure; `DIV` is a generic (÷ 16 = 6.144 MHz: complete at 5.40 µs, still 1.9 µs before the firmware's read) [O].

*The figures of 7.4.3 by arithmetic:*
- 98.304 MHz ÷ 12 = 8.192 MHz: holds.
- "one load pulse and eight shift clocks (1.1 µs)": 9 slots × 122.07 ns = 1.099 µs: holds (the load pulse one slot long;
  eight clocks alone are 0.977 µs). Seven clocks would do (R7 needs none); the eighth keeps every slot alike.
- **"complete 5.2 µs after the write": does not hold.** 4 µs + 1.1 µs = 5.1 µs; as built the byte is in the register at
  5.046 µs and the pins are still at 5.107 µs. Correction: "complete 5.05 µs after the write (pins still 5.11 µs)".
- "the firmware reads 7.3 µs after it has written the scan line": holds in cycle mode, 88 crystal cycles = 7.33 µs from
  the write instruction's start to the read instruction's start (`d550emu --cycle --bus-log`, boot with `panel.keys` to
  3 s: 605 of 608 reads 88, one 86, two later behind an interrupt); between the strobes it differs by the two
  instructions' bus positions (a few states, ±0.3 µs). The emulator's fast mode, which the testbench plays, has 76
  crystal cycles (6.33 µs; `panel` to 31.9 s: 15 297 of 15 318 reads), 620 clocks behind the strobe in the testbench
  (124 clocks after the byte is complete).
- "2 µs after the register is complete": 7.33 − 5.05 = 2.28 µs (fast mode 1.28 µs): holds.
- 21.0 µs from line to line: cycle mode 250–252 crystal cycles (20.8–21.0 µs), fast mode 242 (20.2 µs): holds.
- "the original's 15 kΩ pull-ups give about 1.5 µs": τ = 15 kΩ × 100 pF (K2's line capacitance) = 1.5 µs. With pull-ups to
  3.3 V a released line passes V_IH = 2.29 V at 1.2 τ = 1.8 µs < 4.13 µs: holds. A pressed key holds its line at the diode's
  forward voltage above the low scan pin (≈ 0.6 V at 0.2 mA, 1SS133, [O]) < V_IL 0.91 V.
- The scan pins: S5–S7 are not on pins (6.0.4 (c)): the latch keeps bits 5–7 for nothing (trimmed by synthesis).

**2. The cases.**
- *A write during a running read:* the settling wait starts again from the new strobe; a load / shift sequence already
  running finishes its pin pattern (no shortened SH/LD or CLK pulse reaches the '165) but its byte is not taken
  (`sval` cleared by the write). The new load comes `T_SETTLE` behind the new write; the sequence takes 108 clocks, the wait
  394, so the two never overlap. A read in between returns the last byte taken.
- *A read of F93F with no write before:* the result register, i.e. the last byte taken (FFH after reset). The firmware
  never does it: every read follows its write (76 / 88 crystal cycles; `panel`: 15 318 writes, 15 318 reads).
- *Reset:* result register FFH, SH/LD high, CLK low, no wait running, scan latch FFH (S0–S4 high: no line selected).
- *Two writes closer than one read (5.1 µs):* the firmware never does it. F93F is written at L:3F4D (`key_scan`, the only
  routine of the main firmware that touches the port; its callers `power_on_keys`, `keys_service`, `exit_key_test`) and in
  the EPROM's own chip test (E_00F9 …, five or six MULU between write and read); each write is followed by
  its read before the next write. Closest writes: 242 crystal cycles (20.2 µs) in fast mode, 250 (20.8 µs) in cycle mode
  (the runs above). If it happened, the first write's read would be discarded and the second's taken (case 1).
- *An interrupt between the write and the read* (two reads in the runs above came 1594 and 18 474 crystal cycles behind
  their write): the byte is the lines at 4.13 µs behind the write, the emulator's `key_read` the lines at the read. They
  differ only if a key changes inside that gap. **The 74HC165 is the clone's part, not the instrument's** (the D-550
  reads the lines at the read, which the emulator models): the gates' expected byte of an F93F read is therefore the
  lines at the latch, 406 clocks behind the write strobe, made by `tools/tbrun.py` (`build_case`) from the log's key
  lines, not the emulator's byte. The runner first checks on every read that its formula with the lines at the read
  gives the emulator's byte (it stops otherwise), and each case prints the F93F reads, how many differ from the
  emulator's byte, reads before the byte is complete and key changes near the latch (`memcard` since the emulator's
  string exit: 1 read, crystal cycle 88 800 012, a key released 12 crystal cycles before the read;
  `docs/emu-clone-differences.md` A7).

**3. The scan lines 5–7.** Settled from the source:
- `key_scan` (L:3F46) walks a 0 through all eight bits of F93F (7FH first: lines 7, 6, 5 are scanned first) and reports
  the key code 8 × line + return (00H–3FH). **`keys_service` (L:43D2) drops every code from 26H on** (`cmp A,#26H` / `bnc`
  at L:43DA, before `key_down` / `key_up`): 26H, 27H (S4 with R6, R7: no switch) and every code of lines 5–7 (28H–3FH).
  `exit_key_test` (L:5567) acts only on 20H and 1CH; `power_on_keys` (L:2163) reads only `key_state`+4. The key name table
  (L:6AF5) and the key routine table (L:6B95) have 38 entries (00H–25H). **No routine of the firmware acts on a key of
  lines 5–7**; a change there only uses up the pass's one change (`key_scan` takes it into `key_state`).
- `docs/firmware.md` ("The key matrix", from the service notes PDF 13 / 14): IC28's pins S5–S7 (56–58) end at the
  RA11 pull-ups; no switch, no diode. So such a key cannot be pressed on the instrument.
- The key scripts: `panel` (48 presses on lines 5–7), `test-edit`, `test-exit`, `test-enter`, `test-write`, `uikeys`, `uitest`
  (24 each) press **all 64 places of the firmware's matrix** (`fw/cov/mkscripts.py`, `ALL`): on purpose, to show that the
  firmware ignores the places without a switch (`make check-fw-keys`: "a place of the scan lines 5–7 reached nothing").
- **Outcome: the second one.** The scripts press places the firmware ignores, and **the emulator maps them wrongly**: its
  `key_read` gives the matrix eight scan lines with a switch possible at every place, the board has five. Fix (a project
  tool): `d550emu --keys` places no key on lines 5–7 (the board has no switch there: such a line of a script is counted and
  reported on stderr, and the return lines read 1 for it, as on the instrument). The scripts stay as they are: their
  presses of lines 5–7 now model a finger on the panel where there is no key. The check and the coverage logs were changed with it.

### 1.5 Registers per block (as built)

- `d550_bus`: `rd_q`, `wr_q`, `as_q`, `wt_q` (`bus_wait`), `a_q` 16, `sel_q` 4, `epa_q` 16, `knd_q` 2, `wd_q` 8, strobes `rds`, `wrs`, dirty `dt`, `dc`,
  HyperRAM `hq`, `hw`, `ha` 23, `hd` 8, `hyd` 8; the hold register `din_q` 8; the store strobes `ct`, `cc` (the boot
  devices' and the channel's strobes are decodes of `rds` / `wrs` with the target).
- `d550_ga`: `rb` 4 × 8, `hold_v`, `hold_s` 7, `hold_w1` 14, `hold_w2` 14, `ans_arm`, `ans_run`, `ans_cnt` 9, `ans_bits` 2, `ip_r`, `ip_l`,
  `st` 2, `seen_r`, `seen_l`, `rel_cnt` 5, `int2_q`, `cp_run`, `cp` 6, `lcd_end` 6, `lcd_endv`, `lcd_busy`, `lcd_fix`, `lcd_cnt` 10, `lcd_k` 6, `rd_ix` 6,
  `send_end` 6, `ldat` 8, `lr`, `le`, `scan` 8 (bits 5–7 unused, trimmed); LUT RAM `buf`, `snap` 64 × 8 each.
- `d550_card`: none (its inputs are the flash CPU's registers).
- `d550_keys`: `wrun`, `srun`, `sval`, `wcnt` 10, `ph` 4, `slot` 4, `sh` 8, `res` 8, `ld_q`, `ck_q`: 38 FF (Vivado: +38).

### 1.6 Boot mode (`boot` = 1; `docs/system.md` 7.4, 7.6; the boot block: `hdl/boot/README.md`)

/EA forced low; 0000–1FFF the boot ROM (`boot_a`, `T_BOOT`); FC00–FC0F the boot devices (`T_BDEV`, `bdev_a`).
Everything else decodes as outside boot mode: 8000–BFFF the banks, FC10–FC1F the command channel (both modes),
FC20–FCFF none. Outside boot mode FC00–FC0F decode as none. Removed (`docs/system.md`
7.4.2): the load window 8000–BFFF with its targets (the HyperRAM, the mask ROM's and the EPROM's second ports), its
read strobe for the CRC and the FC80–FCFF alias went with the load to the flash CPU, which writes the mask ROM and the
EPROM through their second ports and the HyperRAM through its own port.

## 2. The reference and the testbench

### 2.1 The table

Which checks run: `docs/checks.md`
(section 1.1's line).

### 2.2 The reference: an event log from the emulator, and the testbench

`d550emu --bus-log FILE` (added here, logging only; the format is written at `Machine::bus_log` in `d550.cpp`):
`P` (P0 / PM0 after a write), `A` (every external data access: crystal cycle, R / W, address, data, the board model's
target and the memory offset it used), `S` (P2 reads with INT2's bit), `X` (an answer armed), `F` (a word taken: step,
words, the emulator's frame), `R` / `D` (a report set, exact crystal cycle), `I` (INT2's edges: falls at the reports'
exact times, rises at the reads, the re-fall of a read that leaves a report pending at the read's time), `B` (each LCD
byte with RS at its exact time), `K` (the key script). The emulator's fast mode has no fetch cycles: the stimulus is
every external **data** cycle (fetches decode by the same function of the address; not in the logs).

`hdl/d550/tools/tbrun.py` turns a log into the testbench's stimulus (accesses at their crystal cycles with what the
model expects: read data, target, HyperRAM / memory address, write taken or dropped; P0 changes; key events; the
expected INT2 edges with the `T_REL` rule applied: a fall at a read's crystal cycle R or inside its release (a report
left by the read or set behind it) becomes R + `T_REL`, and vanishes if the report is read before it) and compares the testbench's output events (every read byte,
every select, INT2's edges, the words presented with their frame, the LCD bytes with RS and E's rise, the scan
latch) with the model's, to the crystal cycle.

**Time in the testbench.** Clock j has crystal time `xc(j)` = floor(125 j / 1024) (the `xtal_ce` accumulator from 0 at
the reset's end: the `xtal_ce` of crystal cycle c is in the last clock before `xc` becomes c + 1); the 24-clock step
counter is aligned so that frame k starts at clock 3072 k, crystal cycle 375 k (section 4.1 row 21). An access at crystal
cycle W is played from the first clock of W **with the CPU core's edges**, PH clocks per phase (generic `PH`; 0 = one crystal period, the D-550's
fXX / 2), m = 0: `bus_a`, `bus_we` and `bus_as` for one phase (the S that ends T1), one phase without (H of T2), the
strobe from the S of T3; in the last clock of T3's second phase (the clock that ends at the S in front of the last
state) `bus_wait` high inserts a wait state (two phases), and again behind each; the last state's first half ends with
the byte taken (H) and the strobe's fall; its second half (the select strobe in its first clock), then the next
cycle's T1 (two phases with nothing at the bus). **Gates 1 - 3 play PH = 1** (workaround 7): bus_as in clock 0, the
strobe in clocks 2 - 4, the byte taken in clock 4, the select strobe in clock 6, 8 clocks an access; several
accesses of one instruction (one W) follow each other. While the blocks are idle (no answer armed or counting, no
send, no `T_REL` count, no HyperRAM request open: the `dbg` record and the responder say so) the testbench does not
clock through the gaps between accesses: an idle block has no state that clocks change (workaround 1, with one case
run without skipping).

**The HyperRAM responder**: it takes every request (`hy_req`) in order, answers a read with
`hy_valid` in the `HY_LAT`-th clock behind the request's first clock (+ a random 0 ... `HY_RND`, `SEED`), never
before the request in front of it is done; a write is done at its time (no `valid`). With `HY_MEM` it has its own
memory (byte A = (7 A + 3) mod 256 at the start, the writes stored in order), else a read gets the stimulus's byte at
the expected address (gates 1 - 3: `HY_LAT` = 0, workaround 3). Every access
is checked for its waits: a HyperRAM read must wait at exactly the decisions in front of the clock in which its byte
came (`bus_wait` dropped neither late nor early), every other access at none; one output line `H T LAT K` per HyperRAM
read. An access whose `bus_wait` does not fall within `WMAX` wait states fails and ends the run.

### 2.3 The gates' cases

Gate 1 compares, event for event against the model, every access (target, read byte, target address, HyperRAM
request, strobes, dirty), INT2's edges, the words presented with their frame, the LCD bytes with RS and E, the P2 and
F93F reads, over five coverage runs of `fw/cov` (`boot` 8 s, `pchange` 26 s, `memcard` 78 s with the card mounted
and writable, `panel` 60 s, `play` 20 s with MIDI traffic; about 35 million accesses); the reads with two reports
pending and the buffer writes during a send do not occur in them. Gate 2 plays the 32 bench logs' cases (`gabench.py`
lists), among them the two required cases G10 / G10_r2 (two reports pending, the `T_REL` release) and L4 (a buffer
write during a send). Gate 3 puts the real reverb core (`hdl/mb87126`) on the word port and compares its coefficient /
address word at every step with the emulator's. Gate 1 runs each case in a process of its own, streams the bus log
and fails a run whose largest process exceeds 1.5 GB. In every run the `T_REL` rule with `T_REL` = 0 reproduces the
model's own INT2 edges exactly. Faults of the firmware's side (`--ga-fx-resend`, `--chorus-busy`, `--card-drop`,
`--nv-drop`, `--card-status`) are not references of this block (section 4.1 row 14). `T_REL` (24 when this was counted) changes no P2 read
of the bench lists or the gate-1 runs against the model's instant edge.

### 2.4 The simulator

**The back end of these gates is `ghdl-gcc`**: the `check-hdl-ga*` targets run on
the GCC back end (work directory `build/hdl/d550-ghdl-gcc`, compiled with `-O2`); `GHDL=ghdl` on the command line (or
in the environment) runs them on mcode (`build/hdl/d550`). A missing simulator stops the target with a message naming
it (the Makefile's `GA_NEED`), never a silent fall-back. The CPU core's gates keep `ghdl` (mcode) as their default
(`vhdl78312/hdl/upd78312/README.md` workaround 11). `tbrun.py` takes `GHDL` from the environment (run by hand without it:
`ghdl`, mcode). Why: on gate 1's `boot` run the GCC back end at `-O2` took 93 s against mcode's 364 s
(factor 3.9) and 111 s at `-O0`, with the test bench's output byte for byte equal.

The test bench reads the reverb core's `CW`, `s` and `n` from the core's debug record (`mb87126`'s `dbg`, read only by
test benches; `mb87126_wrap` leaves it open), not through external names, which the GCC back end cannot run.

### 2.5 Stamps

Retired (`docs/checks.md`: no stamps). The text is in git.

## 3. Limits and the synthesis numbers

The bounds of `d550_wrap` (the three blocks joined): 650 LUT, 450 FF, 1 RAMB18, 0 DSP48, worst slack ≥ +2 ns at
10.173 ns. The last synthesis of the block alone (Vivado 2026.1, out of context, xc7s25ftgb196-1, synthesis + place +
route; the runs of 2026-12-02, the run of 2026-12-03): **263 LUT** (239 logic, 24
distributed RAM), **265 FF**, 0 RAMB18, 0 DSP48, worst slack **+4.166 ns**. The block is no longer synthesised alone
(`docs/checks.md`, "Retired": `bitfile` is the synthesis that counts).

The out-of-context run had no input delay: the paths from the core's registers through `bus_a` are the top level's
(section 6).

## 4. Reference

### 4.1 The specification against the model (`docs/system.md` 7.6 / 7.7 against `d550.cpp`)

Every place where the two differ, where the model decides from something a circuit does not have, and the registers
and counters that do it in the block.

| # | The model (`d550.cpp`) | 7.6 / 7.7 | The circuit (registers, counters) |
|---|---|---|---|
| 1 | **An even-parity word was applied to every reverb model** (`write()`, the `again` branch: the `else` ran for a refused word too), although the comment and 7.7 say refused and dropped | 7.7: refused, dropped, not presented | **Settled: the bench drops it; the emulator is fixed.** The block: a 5-input parity tree over F800–F803 (held) and the F804 byte; even → no word held |
| 2 | The answer time `FRAME_X − xtal % FRAME_X + FX_ANS_C`: **a modulo on the absolute crystal count**, i.e. a time computed from a future frame start | 7.7: "306 crystal cycles after the first frame start strictly after the F804 write" | the frame start is the reverb core's `frame_sync and step_ce` (the edge into step 00); `ans_arm` (1 FF) set by the F804 strobe, cleared at the frame start, which starts `ans_cnt` (9 bits, counts `xtal_ce` to 306); a new F804 write re-arms and stops a running count (the model overwrites `fx_ans`: the earlier answer never comes; 7.7 does not say so) |
| 3 | `fx_ans` is one countdown that holds both "wait for the frame" and "count 306" | — | the two states of 2: `ans_arm`, `ans_cnt` / `ans_run` |
| 4 | **Every event acts at the end of the CPU instruction** (`tick()` after `cpu.step()`, decremented by the step's whole length); an access sees the state at the instruction's start (`cpu.xtal` is the start) | — | the block acts in the crystal cycle the counter reaches. For the CPU the two are the same: a report reached at T is seen by every instruction that starts at or after T in both. The reference log (section 2.2) gives each event's exact crystal cycle, computed from the model's own countdown (`cpu.xtal + fx_ans` at the end of the step, ≤ 0 remainder) |
| 5 | The answer's status **replaces** `fx_st` even with a report pending (G3d) | 7.7 table: implied | `st` (2 FF) loaded at the answer |
| 6 | The pin is high for `T_REL` behind every read of F9BF (`int2_rel_x`); the bus log's `I` lines are the reports' level without the release | 7.7: `T_REL` = 32 crystal cycles (2.67 µs), [O] | `rel_cnt` (6 bits): `int2_n` high for `T_REL` `xtal_ce` behind every read strobe, then low again if a report is pending (a new falling edge per report; section 1.2, "INT2's release") |
| 7 | EXIF1 only on INT2's fall (`report()`: `if (!was)`) | 7.7 | the CPU's edge detector on `int2_n`; the block only drives the level |
| 8 | **`lcd_snap`: `memcpy` of the 63-byte buffer at the send's start** (a snapshot of a buffer) | 7.7: "the bytes are the buffer as it stands at the send's start" | a second 64 × 8 LUT RAM (`snap`) and a 6-bit copy counter: the 63 bytes are copied in 63 clocks behind the F87F strobe; byte 0 goes out 276 crystal cycles (≈ 2260 clocks) later. A CPU write to the buffer cannot fall into the copy: the next write strobe is at least one external cycle (4 states = 8 crystal cycles ≈ 65 clocks) behind F87F's (the testbench asserts it). [O] whether the original has a snapshot at all: the bench's L4 (a byte rewritten 28 µs into the send went out old) is also what a one-byte prefetch at the send's start does; the model is the specification |
| 9 | The send's length `lcd_busy = 276 + 750 (end + 1) − elapsed`, recomputed at a buffer write; the byte in progress `now = (elapsed − 276) / 750` (**a division**) | 7.7: "the end moves with a buffer write during the send, never before the byte in progress" | `lcd_k` (6 bits, the byte in progress: 0 also in the fixed part), `lcd_cnt` (10 bits: 276 for the fixed part, then 750 per byte), `lcd_fix` (1 FF); at each byte's end: `lcd_k = send_end` → done, else `lcd_k + 1`. A buffer write during the send: `send_end := max(idx, min(lcd_k, send_end))`. Note (the model, not in 7.7): a write **beyond** the end extends the send, and the new end's byte comes from the snapshot (the old byte) |
| 10 | `lcd_trigger`: the bytes reach the display **at the send's end**, all at once | 7.7: byte k on the pins at 276 + 750 k | the pins: byte k (RS = k > 0) at 276 + 750 k crystal cycles behind the F87F write. The reference log computes each byte's time from the model's start time (section 2.2) |
| 11 | `lcd_end = −1` until the first buffer write: F87F starts nothing | 7.7: not said | `lcd_endv` (1 FF) beside `lcd_end` (6 bits) |
| 12 | `lcd_start` is ignored while a send runs | 7.7 | `lcd_busy` (1 FF) |
| 13 | `key_read()` walks the key script with **3-bit** scan numbers (8 scan lines) | 7.4.3: S0–S4 (5 lines) | the scan latch (8 FF, bits 0–4 on the pins); the testbench refuses a key script with a scan line above 4 |
| 14 | Faults of the firmware's side as options: `--ga-fx-resend`, `--chorus-busy`, `--card-drop`, `--nv-drop`, `--card-status` | — | not circuits: runs that use them (`fxrev`, `fxagain`, `fxcho`, `memfail`, `memnone`) are not references of this block |
| 15 | The reverb word is applied at the write (between two emulated frames) | 7.7: presented in step 7F, acting from step 00 | a word written in frame n acts in the VHDL's frame n + 1 and in the emulator's frame n (the emulator computes frame n after the CPU has run to 375 (n + 1)): the fixed offset of 7.3.4, compared as such |
| 16 | The word is formed from `fx_regs` at the F804 write and applied at once | — | `hold_*` (7 + 14 + 14 bits) and `hold_v`: the CPU may rewrite F800–F803 before step 7F |
| 17 | Two words in one frame are both applied | 7.7: "one word per frame at most" (the firmware waits for the answer, 306 cycles behind the next frame start) | one held word; a second F804 in the same frame replaces it. The testbench counts such cases (expected 0) |
| 18 | The card's status byte: `card_status` option, else F8H (no card), FEH (`--card-protect`), FFH | 7.7: F8H, else FCH \| 2 \| writable | `d550_card`: `mounted`, `writable` (2 FF, loaded by the boot devices); FFH / FEH / F8H as the model |
| 19 | Every unknown address in the device space reads FFH; writes dropped | 7.6 (FFH [O]); the original floats and returns the low address byte at F9BE / F9FF (4.1) | the read multiplexer's default |
| 20 | **FFB0–FFBF** (the chip's external access area) go to `ext_read` / `ext_write` (`cpu78k3.cpp` `rd8_raw`): external cycles, FFH | **7.6: "FE00–FFFF: no external cycle"** | an external cycle decoded to "none" (FFH, dropped); folded into 7.6 |
| 21 | The frame start is the LA32's sample boundary at crystal cycle 375 k (the CPU runs to 375 (n + 1) before sample n) | 7.1: frame k at 375 k; `step_ce` "in the last of every 24 clocks"; the reverb core's first `step_ce` starts step 00 | the block counts from `frame_sync and step_ce`. If the 24-clock counter starts at 0 with the crystal accumulator, the first `step_ce` comes in clock 23 and every frame starts 24 clocks (2 crystal cycles) after 375 k: the answer would be 2 cycles late against the model. 7.1 starts the step counter so that `step_ce` is high in the last clock before crystal cycle 375 k (folded into 7.1) |
| 22 | P0.3 = INCK | 7.3.3: no function | not an input of the block |
| 23 | F800 clears `fx_st`, not `ip_r`: a pending reverb report then reads 00H and is cleared by that read | 7.7 table: "the reverb's status (02H or 01H) first" | `st` cleared by the F800 strobe, `ip_r` only by the read (as 4.1 item (2)) |

### 4.2 Registers and budget before coding

The registers as built are section 1.5, the
bounds and figures section 3.

## 5. Differences from the documents

None open. The corrections found before coding for `docs/system.md` (FFB0–FFBF, the `step_ce` alignment, the answer's
re-arm, F87F before the first buffer write, a buffer write beyond the end of a send, the CPU rows) and the key
reader's figure ("complete 5.05 µs after the write") are in `docs/system.md` 7.1, 7.3.2, 7.4.3, 7.6 and 7.7; the
emulator's parity and scan-line faults are fixed.

## 6. Checked outside this block, and what cannot be checked

- **The HyperRAM controller and arbiter** are built and joined with this block in the top levels `hdl/stage1` and
  `hdl/vhla_synth` (on the board); this block's own gates still play them with the testbench's responder
  (section 2.2); their requirements are `docs/system.md` 7.8.
- **The 74HC165's figures** are interpolated, not a data sheet's (workaround 5); the pad and board delays come with the
  top level's constraints (workaround 6). On the board (`hdl/vhla_synth`) a 74HC165 at 3.3 V on the
  proposed pins read the keys by hand at the 8.192 MHz shift clock; no gate judges a key press.
- **Discharged by the top levels** (`docs/system.md` 8.2): the path CA → `bus_a` → the decode → `wt_q` / `hq` / `ha`
  in one clock is timed and met in every stage's build (`hdl/vhla_synth/README.md` 8.2 gives the latest build's slack); the CPU core and
  `d550_bus` run joined at the real phase lengths in `hdl/stage1`'s simulation and on the board, and the firmware's
  own accesses (what gate 1 plays at one clock per phase, workaround 7) run on them in `hdl/vhla_synth`'s firmware bench
  (330 ms) and in every full-design board session.

## 7. Workarounds in force

1. **The testbench skips the gaps between events while the gate array block is idle** (`dbg.idle`: no answer armed or
   counting, no word held, no send, no copy, no `T_REL` count; the bus block has finished its strobes). An idle block
   has no state that clocks change. One case was clocked through without skipping (`SKIP=0
   tbrun.py case boot-noskip 0.15`: the first 0.15 s of `boot`, 6 225 accesses, every event equal to the model). Removes it: a faster simulator.
2. **Several accesses of one instruction share its crystal cycle** (the emulator's fast mode has one time per
   instruction): the testbench plays them one after another, 6 clocks each, so 22 % of the accesses have their strobe
   in a later crystal cycle; the tool mirrors that placement exactly when it computes the expected times. No event
   differs because of it. With the 8-clock access of the core's edges the same holds for the reverb word's
   presentation frame: an F804 strobe behind clock 3069 of its frame presents the word a frame later; `tbrun.py` takes
   the expected frame from the strobe's clock: 2 words in memcard, 0 in the other runs.
3. **In gates 1 - 3 the HyperRAM responder answers in the clock of the request** (`HY_LAT` = 0; the
   latency itself is `check-hdl-ga-hyper`'s: 0 ... 78 clocks, section 1.3; the real controller's is played by
   `hdl/hyperram`'s bench with this `d550_bus`, section 1.3); the bus block holds the byte from `valid` either way.
4. **No fetch cycles in the stimulus** (section 2.2): the emulator's fast mode has none.
5. **The 74HC165's timing figures are the HC family's, interpolated to 3.3 V** (section 1.4), not a data sheet's: none was at
   hand and nothing was fetched. The testbench's model and the margin of the shift clock rest on them.
   Removes it: the '165's data sheet (one with 3.3 V figures, or the 74LV165A's), its figures in
   `tb/hc165.vhd`'s generics.
6. **The testbench's 74HC165 sees whole system clocks** (its pins looked at on the falling edge of `clk`, a change at
   the part `T_CO` = 6 ns behind the FPGA's edge, QH taken `T_IN` = 2 ns before it); `T_CO` and `T_IN` are estimates
   ([O]: the pad and board delays come with the top level's constraints). Removes it: the top level's I/O timing report.
7. **Gates 1 - 3 play the CPU's accesses at one clock per phase** (`PH` = 1: the core's edges in their order, 8 clocks
   an access; the D-550's phase is one crystal period, 8 or 9 clocks, about 65 clocks an access): at the real length
   gate 1's 36 million accesses would take about 5.6 times the clocks (about 3.7 hours on `ghdl-gcc`). `check-hdl-ga-hyper` runs the D-550's phase (`PH` = 0).
   **Deferred** and since covered elsewhere: the firmware's accesses at the real phase lengths
   run on the joined design in `hdl/vhla_synth` (its firmware bench and board gate, section 6).

## 8. History

The working record (the estimate before coding, the first gates and their figures, removed workarounds, the
differences found and folded) is not published; it is not needed to work on the blocks.
