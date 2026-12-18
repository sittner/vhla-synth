<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `hyperram`: the HyperRAM controller, arbiter and PCM adapter

The controller for the TE0890's IS66WVH8M8BLL (64 Mbit, 3.0 V, single-ended CK) with the arbiter of `docs/system.md`
7.8 (PCM > CPU > the flash CPU) and the adapter in front of it for the LA32's PCM port; the I/O layer with the vendor
primitives apart; a pin-level model of the device; a stand-alone test design for the board (built to a bitstream,
loaded into RAM and run on the board: pass, section 4). Specification: `docs/system.md` 6.2, 6.3, 7.8. The device: the ISSI data sheet IS66/67WVH8M8ALL/BLL Rev. B2,
09/21/2018, 49 pages (outside the repository); "p. N" below is a page of it.

## 1. The files and the interfaces

| File | Content |
|---|---|
| `rtl/hyperram_pkg.vhd` | the job record (controller ↔ arbiter), the client tags, CR0 = 8FFFH, the 48-bit command-address word |
| `rtl/hyperram_ctl.vhd` | the command sequencer: power-up (RESET# low, tVCS), the CR0 write, ID0 and CR0 read back, then `ready`; one transaction at a time (section 3.2); the read answers from `hyperram_rx` with the client's tag, a watchdog (`err`) |
| `rtl/hyperram_rx.vhd` | the read-word finder: RWDS's edges in the oversampled stream, the byte from the sample behind each edge (section 3.3) |
| `rtl/hyperram_pcm.vhd` | the PCM adapter (section 3.4) |
| `rtl/hyperram_arb.vhd` | the arbiter, the CPU's two-entry queue in order, the byte mapping (sections 3.1, 3.5) |
| `rtl/hyperram.vhd` | the four joined: the unit `d550_core` instantiates (`docs/system.md` 7.2 `hyperram_ctl`); no vendor primitive |
| `rtl/hyperram_io.vhd` | the pins: ODDR, IOBUF, ISERDESE2 (UNISIM); `d550_top` instantiates it (section 3.3) |
| `tb/hyperram_dev.vhd`, `tb/hyperram_dev_pkg.vhd` | the device model and its sparse memory (section 2.1) |
| `tb/hyperram_pins.vhd` | the I/O layer's behaviour in time for GHDL (section 2.1) |
| `tb/tb_hyperram.vhd`, `tb/tb_hyperram_pkg.vhd` | the self-checking bench with the real `d550_bus` (section 2.2) |
| `tb/tb_hyperram_io.vhd` | the I/O layer's bench in xsim (section 2.4) |
| `tb/tb_memtest.vhd` | the board test's sequencer in simulation (section 4.3) |
| `tools/gates.py`, `tools/xsim.sh` | the benches' runner (`quick`, `full`), the xsim script |
| `board/` | the board test: `hyperram_board.vhd`, `memtest.vhd`, `board.xdc`, `build.tcl`, `tools/hrtest.py` (section 4) |

**Ports of `hyperram`** (all in the one clock `clk`, 98.304 MHz; `rst` synchronous):

| Port | Dir | Width | Valid / when |
|---|---|---|---|
| `pcm_req`, `pcm_addr` | in | 1, 19 | the LA32's request (one clock) with the word address (byte address bits 19–1); a slot's two requests two clocks apart |
| `pcm_valid`, `pcm_data` | out | 1, 16 | the answers in request order, one clock each; `pcm_data` bits 7–0 = the even byte (the LA32's "low byte = even address") |
| `hy_req`, `hy_we`, `hy_addr`, `hy_wdata` | in | 1, 1, 23, 8 | `d550_bus`'s request: one clock, operands taken in that clock only; a byte address |
| `hy_valid`, `hy_rdata` | out | 1, 8 | a read's byte, one clock; writes get no answer |
| `nv_req`, `nv_we`, `nv_n2`, `nv_addr`, `nv_wdata`, `nv_be` | in | 1, 1, 1, 22, 32, 4 | the flash CPU's request (`docs/system.md` 7.4.2; `fw/flash/hw.h`'s HyperRAM window), one clock, operands taken in that clock; one open at a time. `nv_addr` a word address; `nv_n2` two words (`nv_addr` even): a write of both words in one transaction, a read as two single reads; `nv_wdata` bits 7–0 the byte at 2 w, 15–8 at 2 w + 1, 23–16 and 31–24 the second word's; `nv_be` a 1 per byte written (bit 0 = bits 7–0). Defaults: a single read |
| `nv_ack` | out | 1 | the request taken (a write: posted from here; the next request may come in this clock) |
| `nv_valid`, `nv_rdata` | out | 1, 16 | a read's word, even byte in bits 7–0; a two-word read answers twice |
| `ready` | out | 1 | the device configured (CR0 written and read back): FC08 bit 0 (`docs/system.md` 7.4); client requests before it are not served |
| `err` | out | 1 | sticky: a read's words did not come in time (answered with zero) or a word came unasked |
| `id0`, `cr0rb` | out | 16, 16 | ID0 and CR0 as read after the CR0 write (0C83H, 8FFFH) |
| `hr_*` | out | | to `hyperram_io`: CS#, RESET#, CK enable, DQ / RWDS out (bytes A, B) and their enables: registers |
| `s_rwds`, `s_dq` | in | 6, 48 | from `hyperram_io`: six samples per clock of RWDS and DQ, sample 0 the earliest |

`hy_valid`, `pcm_valid`, `nv_valid` and their data are a decode of registers (the rx's word register and the tag
latched with the read), not registers themselves: `d550_bus` registers them (`hyd`, `wt_q`).

## 2. The benches

Checks: `docs/checks.md`, level-2 line `hyperram`. The benches are GHDL (section 2.2: the bench at tCKD 1–7 ns per
transaction, at 1 ns and at 7 ns; section 4.3: the board sequencer judged by the host's `hrtest.py`) and Vivado's
simulator for the I/O layer (section 2.4). The Python machine of `vhdl78312/hdl/upd78312` and the emulator take no part in any
of them.

### 2.1 The device model and the behavioural pins

`tb/hyperram_dev.vhd` is written from the data sheet, not from the controller: power-up (tVCS 150 µs from time 0 and
from RESET# high, p. 34 Table 9.5; the stricter reading of Figure 9.6, p. 36), RESET# (tRP, tRH, tRPH: p. 36 Table
9.8; CR0 back to its default 8F1FH), CS# (tCSHI 10 ns, tCSS 3 ns, tCSM 4 µs, CK idle at both edges: p. 39 Table 10.3),
CA on six edges with tIS / tIH 1 ns, tRWR 40 ns at CA[23:16], RWDS high during CA when two latency counts follow
(fixed latency, or variable with a refresh due, p. 20 5.2.1.4), the latency count from CA[23:16] with data on CK
pulse 3 + count (Figures 3.4 / 3.5, pp. 13–14), tACC and tRFH 40 ns per count, register space (ID0 = 0C83H, ID1, CR0,
CR1; writes with zero latency, never masked, RWDS not driven by the host, reserved bits checked: pp. 17–23), linear and
legacy wrapped bursts, the write mask with its preamble (p. 15 notes), read data and RWDS edge aligned tCKD behind CK
(drawn per transaction from TCKD_MIN … TCKD_MAX), DQ invalid from TX_PRE before to 0.8 ns behind each RWDS edge
(tDSS / tDSH ±0.8 ns, p. 39; the benches use TX_PRE = 1.58 ns, which leaves the narrowest valid window of the sheet,
tDV = 2.7 ns), outputs off at once at CS# high (tOZ / tDSZ have no minimum), and an optional stall at a row crossing
(p. 13; ROW_STALL = 2 clocks in the benches). It drives weak levels, so a host driving the same line at the same time
is seen. Every violation is reported and counted; the benches fail on any.

`tb/hyperram_pins.vhd` stands in for `hyperram_io` in GHDL: the same registers and edges in time (section 3.3), the
outputs 4.0 ns clock to pad ± 0.2 ns per pin, the inputs 1.2 ns pad to sampler ± 0.15 ns per pin, six samples per
clock handed over RX_DLY = 3 clocks later. The xsim bench (section 2.4) measures RX_DLY on the real ISERDESE2: 3.

### 2.2 The bench `tb_hyperram`

The unit `hyperram` + `hyperram_pins` + the model; the CPU port through the **real `d550_bus`** played with the CPU
core's bus edges at the D-550's fXX / 2, m = 0 (a phase = one crystal period of the + 125 mod 1024 accumulator,
`hdl/d550/README.md` 1.2, `vhdl78312/hdl/upd78312/README.md` 4.5): T1, T2 with `bus_as`, T3 with the strobe, a wait state while
`bus_wait` is high at the S in front of the last state; the waits counted per read. The PCM port as the LA32 drives
it; the flash CPU's port with every kind (single read, two-word read, one-word write, two-word write, every byte
enable). Every read is compared with a shadow memory; at the end every byte the CPU wrote
is looked up in the model's own array: byte address 2 w is byte A of word w (section 3.1). Scenarios (SCEN bits):

1. init (ID0, CR0 read back, one register write and two register reads at the model) and every transaction alone; the
   CS# low / high times measured at the pins (the transaction table, section 3.2);
2. the worst cases of 7.8, each swept over the clock at which the other clients' requests come (a CPU access's
   companions are placed from the clock of its own request, predicted from the crystal enables ahead): table below;
4. a read right behind the CPU's own write, the write held up by a flash CPU read and a PCM pair;
8. the soak: 2 000 CPU accesses (tone RAM, card, EPROM 0000–1FFF), 2 000 PCM slots every 96 clocks (70 % neighbours,
   rows and wraps included), flash CPU accesses of every kind at random;
16. the CPU port driven directly (`d550_bus` cannot make these with this controller's times, because a write is always
    taken before the read behind it can come: 45 clocks against at least 48): a read queued behind an open write
    must return the byte written; a CPU read and a flash CPU read waiting together: the CPU's answered first; a PCM
    pair and a CPU read waiting together: the PCM's first;
32. the flash CPU's port: (a) every kind and byte enable at one word, read back through the port's single
    and two-word reads and the CPU's byte reads (`d550_bus`, bank 0 at 8E00: the byte mapping is the same for both
    clients); (b) the snapshot and compare of 7.4.2 back to back (512 two-word reads of 80000H's 2 KiB each followed
    by its two-word write to 94000H, then 512 two-word reads of each copy) with a PCM pair every 96 clocks and 300 CPU
    accesses beside it, every answer against its bound.

Bounds checked on every answer (`tb_hyperram.vhd` PCM1_MAX, PCM2_MAX, CPU_MAX, from section 3.6): PCM word 1 ≤ 37
clocks, word 2 ≤ 50, CPU read ≤ 63; and the LA32's deadlines 74 / 73.

**The worst cases, measured (request to answer, clocks of 10.17 ns; tCKD 1–7 ns):**

| Case (`docs/system.md` 7.8) | 7.8 | Measured | CPU waits | 7.8's waits |
|---|---|---|---|---|
| PCM: one transaction in progress + its pair | 426 ns ≤ 732 | word 1 36 clocks = 366 ns (deadline 74), word 2 49 = 498 ns (deadline 73) | | |
| CPU: in progress + two PCM reads + its own | 568 ns | 63 clocks = 641 ns (14 of 95 alignments beyond 62) | **3** | 2 |
| CPU: in progress + one two-word PCM read + its own | | 49 clocks = 498 ns | 2 | |
| CPU: a two-word PCM read in progress + its own | 295 ns | 35 clocks = 356 ns | **1** | 0 |
| CPU: one transaction in progress + its own | 284 ns | 33 clocks = 336 ns | **1** | 0 |
| CPU: alone | 142 ns | 19 clocks = 193 ns | 0 | 0 |
| PCM alone: neighbours / two reads | | 22 / 21 and 22 / 35 clocks | | |
| flash CPU alone: single read / two-word read (its words) | | 20 / 20, 35 clocks | | |
| flash CPU alone: a write taken (`nv_ack`) behind its request | | 1 clock idle; ≤ 14 behind a transaction | | |
| CPU: a flash CPU one-word write in progress + two PCM reads + its own | | 62 clocks | 2 | |
| CPU: a flash CPU two-word write (15 clocks) in progress + two PCM reads + its own | | 63 clocks (14 of 95 beyond 62) | 3 | |
| CPU: a flash CPU two-word read (two single reads) in progress + two PCM reads + its own | | 63 clocks (14 of 95 beyond 62) | 3 | |
| the snapshot and compare (2 KiB, 1 024 two-word reads, 512 two-word writes) with PCM and CPU beside | | 79 377 clocks (0.81 ms); PCM 36 / 49, CPU ≤ 62, flash CPU first word ≤ 78, second ≤ 93, write taken ≤ 43 | ≤ 2 | |

The flash CPU's port is the lowest client: with it idle every figure above is the one without the port (the bench
with and without it: PCM 36 / 49, CPU 63 / 3 waits in 14 of 95). A two-word write is one transaction of 15
clocks (CS# fall to fall), one clock beyond a read: within the 14 + 15 + 15 + 19 = 63 of 3.6 because the bound's
first term is the job in progress taken a clock ahead of the CPU's request, and 15 − 1 = 14. A true two-word read
(16 clocks) would make it 64 (planted fault 13): taken as two single reads instead [O] (7.8's 63 kept).

The budget for the CPU (`vhdl78312/hdl/upd78312/README.md` 4.5, the fewest clocks): no wait if the answer comes ≤ 29 clocks
behind the request, one ≤ 46, two ≤ 62. The difference to 7.8 is section 5, difference 1.

### 2.3 The planted faults

Each is a value of the generic FAULT, run by hand (no make target: `tools/gates.py` has the modes `quick` and `full`
only): the bench elaborated with `-gFAULT=n` (and a scenario with `-gSCEN=`: 13 with SCEN 34, 14 with SCEN 32) must
end RESULT FAIL **by the diagnostic of the last column** (the bench's first `tb:` error, or for 3 and 30 the device
model's protocol violations); a run without a RESULT line or failed by another check is inconclusive.

| Fault | Kind | What is wrong | How the bench sees it |
|---|---|---|---|
| 1 | protocol | the latency one clock short | tACC violations at the model; ID0 / CR0 read back wrong |
| 2 | protocol | the write mask inverted | CPU reads wrong |
| 3 | protocol | CS# high one clock between transactions | tRWR violations at the model (1 513) |
| 6 | protocol | no tail cycle behind a read | byte B lost at tCKD near 7 ns: reads wrong |
| 30 | protocol | the power-up wait a third short | CS# during tVCS at the model |
| 7 | capture | the byte from the first sample behind RWDS's edge | reads unknown / wrong |
| 5 | mapping | a CPU write's byte lane swapped | CPU reads wrong; the model's array holds the byte in the other half |
| 10 | arbitration | CPU before PCM | PCM word 1 50 clocks > 37 (PCM first); scenario 16's order |
| 11 | arbitration | a read served before the open write | scenario 16: the old byte returned |
| 12 | arbitration | flash CPU before CPU | CPU read 64 clocks > 63; scenario 16's order |
| 13 | arbitration | the flash CPU's two-word read as one transaction (16 clocks) | CPU read 64 clocks > 63 (SCEN 34: 30 of 95 alignments beyond 62, still 3 waits) |
| 14 | mapping | a flash CPU write's two words swapped | scenario 32: the word read back wrong (080704 = FF22, expected FF11) |
| 20 | adapter | every pair one two-word read | PCM word 2 wrong |
| 21 | adapter | two-word reads across a row | the model's row stall: PCM word 2 missing |

### 2.4 The I/O layer in xsim

`tools/xsim.sh` compiles the RTL with `xvhdl`, binds ODDR, IOBUF and ISERDESE2 to Vivado's simulation models (the
ISERDESE2 only exists as a Verilog model: mixed language, `glbl.v`) and runs `tb_hyperram_io`: the initialisation
(ID0 0C83H, CR0 8FFFH), 32 CPU byte writes and 64 reads, 32 PCM pairs (neighbours and not), 16 writer reads, all
checked, no protocol violation; it prints the ISERDESE2's delay: RWDS rising at the pin in clock P shows in the
samples in clock P + 3 (RX_DLY = 3, as `hyperram_pins` assumes) and the bit order (Q6 the first bit received).
Tool problem fixed in the script: Vivado's linker does not search Debian's multiarch directory for `crti.o`;
`xsim.sh` sets `LIBRARY_PATH`.

### 2.5 Synthesis per entity

The block is no longer synthesised alone (`docs/checks.md`, "Retired": `stage5-build` is the synthesis that counts).
The last per-entity run (Vivado 2026.1, out of context, `xc7s25ftgb196-1`, 98.304 MHz; for `hyperram_io` also clk270
and the 3 × clock; synthesis, placement and routing; the run of 2026-12-03):

| Entity | LUT | FF | Worst setup slack | Worst hold slack |
|---|---|---|---|---|
| `hyperram` (the unit) | 423 | 415 | 2.369 ns | 0.135 ns |
| `hyperram_ctl` | 168 | 202 | 4.235 ns | 0.118 ns |
| `hyperram_rx` | 90 | 75 | 4.272 ns | 0.249 ns |
| `hyperram_arb` | 99 | 89 | 6.083 ns | 0.209 ns |
| `hyperram_pcm` | 76 | 64 | 3.068 ns | 0.170 ns |
| `hyperram_io` | 2 (+ 9 ISERDESE2, 21 ODDR, 9 IOBUF) | 2 | 4.726 ns | 3.193 ns |

No block RAM, no DSP. The board design (section 4.2): 2 074 LUT, 1 370 FF (most of it the test's line printer),
2 MMCM, 4 BUFG, worst setup slack 0.351 ns, hold 0.140 ns.

## 3. The design

### 3.1 The byte mapping

The data sheet transfers each 16-bit word as byte A (on CK's rise, DQ valid between RWDS's rise and fall) then byte B
(p. 10 note 4, p. 11 Table 3.4); in memory space the order is the host's choice ("read back in the same order", p. 11);
register space is big-endian, A = bits 15–8 (p. 12). **Here: byte address 2 w is byte A of word w, 2 w + 1 is byte
B** (the order in which the bytes travel: a byte stream loaded through the CPU window lies in the device in its own
order). The CPU's byte write sends the byte in both halves and masks the other (RWDS high = masked); its read takes A
or B by address bit 0. The PCM and flash CPU words leave with the even byte (A) in bits 7–0, as the LA32 wants
(`hdl/la32/rtl/la32.vhd` port comment "low byte = even address"); a flash CPU write takes its bytes the same way
(`nv_wdata` bits 7–0 → A, 15–8 → B, bits 23–16 / 31–24 the next word's A / B; `nv_be` bit 0 / 1 masks A / B when 0).
Proven by the bench: every CPU-written byte is found in the model's own array at A for an even address, B for an odd
one, the PCM / flash CPU reads of the same words agree, and the flash CPU's writes read back through the CPU's byte
reads (scenario 32).

### 3.2 The transaction on paper and the table

At 98.304 MHz (T = 10.17 ns), from the data sheet. CK pulse k is clock k of the transaction at the pins (the core's
registers one clock earlier). CA = three clocks, six bytes (p. 9 Figure 3.1). **The latency count starts at
CA[23:16], the second half of CK pulse 2** (Figures 3.4 / 3.5: "4 cycle latency" spans from CK 2's fall to CK 6's
fall; tACC is measured from there, p. 13 note 4); with fixed latency (two counts of L = 4) the first data are on CK
pulse 3 + 2 L = 11: 7 clocks after CA, not 8. tACC = 4 × 10.17 = 40.7 ns ≥ 40 ns (p. 39): L = 4 is allowed at this
clock (CR0[7:4] = 1111, p. 20).

| Clock | single read | two-word read | byte write | CR0 write |
|---|---|---|---|---|
| 0 | CS# low, CK idle (tCSS ≥ 3 ns: CK rises a clock later) | same | same | same |
| 1–3 | CA0–CA2 | same | same | CA (60 00 01 00 00 00) |
| 4 | latency 1 | same | same, RWDS released by the device | data 8FFFH (zero latency, p. 18) |
| 5–10 | latency 2–7 | same | same; the host drives RWDS low from 8 (the preamble) | — |
| 11 | data word (A on the rise, B on the fall) | word 1 | data, RWDS = mask (two-word write: word 1) | — |
| 12 | tail: CS# low, CK idle (byte B comes up to tCKD = 7 ns after CK's fall) | word 2 | — (two-word write: word 2, its mask) | — |
| 13 | — | tail | — | — |
| then | CS# high two clocks (tRWR = 40 ns from CS# high to CA[23:16]: 4.5 T = 45.8 ns; one clock would be 35.6 ns) | | | |
| **CS# fall to fall** | **15 clocks = 153 ns** | **16 = 163 ns** | **14 = 142 ns** (two-word write 15 = 153 ns) | **7 = 71 ns** |
| CS# low (measured at the model's pins) | 13 | 14 | 12 (13) | 5 |

Measured by the bench at the pins: CS# low 12 / 13 / 14 clocks, CS# high at least 2.0 clocks, fall to fall at least
15.0 clocks in a queue; no protocol violation in any run. Against `docs/system.md` 6.3 (14 / 15 clocks): section 5,
difference 2.

**Request to answer** for a read on an idle bus: the request's clock, CS# low the next clock (the arbiter passes a
request through in its own clock), CA, latency, data at the pins 13 clocks after the request, byte B sampled up to
1.2 clocks after CK's fall (out 4 ns, tCKD ≤ 7, in 1.2), the ISERDES 3 clocks, the rx one: **19 clocks** (CPU, flash CPU),
22 for PCM (the adapter's two clocks + its register).

### 3.3 The pins and the read capture

**The board.** On the TE0890 RWDS is ball P4 = IO_L21P_T3_DQS_34, not a clock-capable pin (Vivado's package data;
the schematic, rev 25-1C page 3); DQ0, 1, 3, 5, 6, 7 are in bank 14, DQ2, DQ4, CK, CS#, RESET#, RWDS in bank 34.
RWDS can therefore not clock the capture flip-flops (a BUFIO / BUFR needs a clock-capable input and reaches one bank).

**The data sheet.** The device drives DQ tCKD = 1–7 ns behind each CK edge, invalid 0.5–5.2 ns behind (tCKDI), valid
for tDV ≥ 2.7 ns; RWDS's edges come with the data, DQ valid within ±0.8 ns of RWDS's edge (tDSS, tDSH) (p. 39 Table
10.3; tCKD and tCKDI "track together", p. 44 note 4). At a half period of 5.09 ns a sampling clock with a fixed phase
to CK cannot hold a 2.7 ns window whose position moves by 6 ns with process, voltage and temperature: **a fixed
shifted clock is not enough by the data sheet; the byte must be found from RWDS.**

**Chosen: RWDS-referenced oversampling** (the technique the board's reference design OpenHBMC uses, `docs/system.md`
6.1; no code taken). Each of the nine inputs goes into an ISERDESE2, NETWORKING, DDR, 6 : 1, CLK = 3 × the clock
(294.9 MHz, both edges): six samples per clock, every T / 6 = 1.695 ns, all in the clock domain `clk` (CLKDIV), no
clock crossing. `hyperram_rx` finds RWDS's transitions in the stream and takes the DQ sample one behind the first RWDS
sample after the edge: 1.695–3.39 ns behind the edge (an RWDS rise = byte A, a fall = byte B), armed for the read's
words in its latency, deaf otherwise.

**The budget** (ns, from RWDS's edge at the FPGA's pins):

| Item | Value |
|---|---|
| DQ valid from (tDSS) | +0.80 |
| DQ valid to: the next RWDS edge − tDSH (half period 5.09, CK's duty error ±0.2 assumed) | +4.09 |
| the narrowest reading (tDV = 2.7 ns from +0.8) | +3.50 |
| the chosen sample: one sample behind the first after the edge | +1.695 … +3.39 |
| margin early / late (half-period window) | 0.89 / 0.70 |
| margin early / late (tDV window) | 0.89 / 0.11 |
| the nine inputs' sampling skew in the FPGA (pin to ISERDES, clock arrival per bank) | bounded 0.40 by `board/build.tcl`; 0.024 measured 2026-12-03 (the board build, both corners) |
| board trace skew RWDS ↔ DQ (not known; a small module) | [O] assumed ≤ 0.05 |

The early margin holds with the skew; the late margin holds with the half-period window and is thin with the tDV
reading (0.11 ns before skew): the simulation with TX_PRE = 1.58 ns (tDV exactly 2.7) and the behavioural pins'
skews passes at tCKD 1 ns, 7 ns and 1–7 ns, but on the board the margin is the skew bound. Open point 2.

**Outputs.** CS#, RESET# and CK from ODDRs on `clk` (CK = D1 ck_en, D2 0: a pulse in the first half of the clock);
DQ, RWDS and their tristates from ODDRs on `clk270` (the clock delayed by about 3/4 period): byte A from T/4 before
CK's rise to T/4 after, byte B around the fall: nominally 2.54 ns set-up and hold against tIS = tIH = 1.0 ns (p. 39).
The tristate switches on with the first byte A and off half a clock after the last byte B (else the last byte's hold
against CK's fall was 0.01 ns short in Vivado's slow corner). On the board the MMCM gives `clk270` 285° (3/4 period
+ 0.42 ns): at 270° the analysis left set-up 0.78 ns, hold −0.01 ns beyond tIS / tIH (the two MMCMs' jitter and the
clock-to-pad spread eat about 2.3 ns of the 5.1 ns); 285° centres the window (0.351 / 0.410 ns). The GHDL model of
the pins keeps the nominal 3/4 period. CS# falls a
clock before CK's first rise (tCSS ≥ 3 ns: 10.2 ns), rises a clock after the last fall.

**Constraints** (`board/board.xdc`): CK as a generated clock on its port; DQ / RWDS `set_output_delay` ±1.0 ns on
both edges of it with the centre-aligned DDR false paths (A to the rise, B to the fall); CS# 3.0 ns before the rise,
0 after the fall; RESET# false path; the inputs (oversampled, no fixed relation to any clock) on a virtual clock
asynchronous to the design (unconstrained there); `board/build.tcl` then measures the nine inputs' sampling skew
(pin to ISERDESE2 data against the 3 × clock's arrival, with a temporary input delay, both corners) and stops above
0.40 ns (`set_bus_skew` does not take ports). Implemented: outputs set-up slack 0.351 ns and hold slack 0.410 ns
beyond tIS / tIH; inputs' skew 0.024 ns.

**Clocks.** `clk`, `clk270` and the 3 × clock must come from one MMCM. `docs/system.md` 7.1's MMCM (100 × 14.5 / 2,
VCO 725 MHz, CLKOUT0 / 7.375) cannot give them: only CLKOUT0 divides by a fraction and 725 / 98.304 is not an
integer. The board design cascades a second MMCM (98.305 × 9 = 884.7 MHz VCO; / 9 at 0° and 285°, / 3): section 5,
difference 3.

### 3.4 The PCM adapter

`hyperram_pcm` latches the first request, waits for the second (two clocks later) and queues one two-word read when
the second word address is the first + 1 and the first is not the last word of a 512-word row, else two single reads;
a first request without a second within two clocks is read alone. Its job reaches the arbiter in the clock after the
second request (registered). `hdl/la32` is unchanged.

**The neighbour condition in the LA32's address logic** (`hdl/la32/rtl/la32.vhd` lines 1048–1071, GL_PCMA /
GL_PCMB_I / GL_PCMB_2; ADD_PH2 line 925): word address = bank bit 7 & ((mask and bank bits 6–0) or (not mask and
phase bits 17–11)) & phase bits 10–0, mask from CTRL's loop bits (w271_of).
- *Interpolating* (GL_PCMB_I): the second address uses PH2 = PH + 1 with the same mask and bank: it is the first + 1
  unless the carry out of phase bit 10 meets a masked bit (the loop's wrap within its window; then the second word is
  the window's start) or runs out of bit 17 (the 512 KiB wrap). (When the end flag END2 is set the LA32 ignores the
  word, but it still asks for it.)
- *Two-level* (GL_PCMB_2): the second address uses the same phase with the second wave's mask and bank: its bits
  10–0 equal the first's, so it is **never** the first + 1.
- Synth slots make no request.
So 7.8's condition holds as stated; the adapter needs no prediction, it compares. Its own extra rule, the row
boundary, splits 1 pair in 512 (data sheet p. 13: a linear read may stall at a row crossing; the controller clocks a
fixed number of words).

### 3.5 The arbiter

Decided whenever the controller can take a job (idle, or the second CS#-high clock): PCM if the adapter has a job,
else the CPU queue's head (a request in its own clock when the queue is empty), else the flash CPU's pending request
(one entry; `nv_ack` in the clock it is taken; a two-word read is taken as two jobs, the first word's address and
then the next, and acknowledged with the second). The CPU queue holds two entries in order (a write and the read
behind it); a third is an assertion in simulation, as is a flash CPU request while its entry is open (unless it is
acknowledged in that clock) and a two-word request at an odd word. A job in progress is never interrupted. `ready`
gates client jobs.

### 3.6 The bounds

With a read at 15 clocks CS# fall to fall and 19 / 22 clocks request to answer: PCM word 1 ≤ 15 + 22 = 37, word 2 ≤ 37
+ 15 − 2 = 50 (from its own request); a CPU read ≤ 14 (a job taken at least a clock before) + 15 + 15 + 19 = 63. The
flash CPU's longest transaction, the two-word write, is 15 clocks, so its first term stays 14. The bench fails on any
answer beyond them (this is how faults 10, 12 and 13 are caught).

## 4. The board test (run on the board: pass)

### 4.1 What it does

`board/hyperram_board.vhd`: L5 → IBUF → MMCM 1 (100 × 14.5 / 2 / 7.375 = 98.305 MHz) → BUFG → MMCM 2 (× 9, / 9 at
0° and 285°, / 3) → BUFGs; reset until MMCM 2 has been locked 4 096 clocks; `hyperram` + `hyperram_io` + `memtest`;
UART 31 250 baud 8N1 on PORT_H1 = C10 (TxD), PORT_H0 = E11 (RxD, any byte restarts the test), `hdl/boardtest/rtl/
uart_tx.vhd` / `uart_rx.vhd` by reference (3 146 clocks per bit); LED D14 the heartbeat (0.68 s per half period),
LED C14 on after a pass without error since the (re)start. No other header pin is driven (unused pins without pull).

`board/memtest.vhd`, one report line per phase (hex numbers): INIT (ID0, CR0, err), FILL (all 8 MiB by CPU byte
writes, address-in-data pattern per pass), NV (all 4 M words through the writer port), PCM (the LA32's 1 MiB as
neighbour pairs, then 8 192 strided pairs; deadline misses and the largest times), CPU (every 7th byte), MASK (odd
bytes of 64 KiB rewritten inverted through the mask, even bytes checked), MIX (2^20 clocks of PCM pairs every 96
clocks, CPU write / read-back pairs paced as `d550_bus` would, writer reads, all checked; misses and largest times),
WALK (walking ones and zeros; a marker at every address bit 0–22: aliasing), PASS n OK / FAIL. One pass about 3 s.

### 4.2 The build and the board run

`make hyperram-board-build` writes the bitstream and its reports (`timing.rpt`, `io_timing.rpt`, `skew.rpt`, `pins.rpt`:
every ball and its function as in section 3.3) to the Makefile's output folder `HB_OUT` (outside git); the load is into RAM
only (`hdl/boardtest/tools/load.tcl`). The build stops without a bitstream unless every setup /
hold slack and the inputs' bus skew are met. The build (the run of 2026-12-03): worst setup slack 0.351 ns, hold 0.140 ns (all
paths); HyperBus outputs 0.351 / 0.410 ns beyond tIS / tIH; inputs' sampling skew 0.024 ns (bound 0.40).

`hrtest.py` sends one byte (restart), reads the lines and judges: INIT ID0 = 0C83, CR0 = 8FFF, ERR = 0; every phase
ERR = 0; PCM and MIX MISS = 0; each PASS OK; it prints the largest times. Exit 0 / 1. The board run of 2026-12-03
(loaded into RAM, room temperature): ID0 = 0C83, CR0 = 8FFF; 2 + 39 + 150 passes, every phase ERR = 0, MISS = 0, every
PASS OK. Largest times in clocks: PCM alone word 1 20 (bound 74), word 2 33 (73); mixed PCM 34 / 47, CPU read 61,
writer read 63.

### 4.3 The sequencer in simulation

`tb/tb_memtest.vhd` runs `memtest` (the regions shrunk by generics: FILL 64 KiB …) on `hyperram`, the behavioural
pins and the model, collects the UART bytes into lines and `hrtest.py --file` judges them as on the board, with no protocol violation
at the model allowed.

## 5. Differences with `docs/system.md` and other blocks (not edited there)

**Decided and folded**: differences 1 – 4 are in `docs/system.md` 6.3, 7.1, 7.2, 7.8 (the
CPU's extra waits accepted; the MMCM cascade; the RWDS-referenced capture; 6.3 from the data sheet), difference 5 in
`hdl/la32` (the requests leave in clocks 6 and 8; its README and port comment corrected). The figures of 7.8 quoted
below are the ones before that.

1. **The CPU's waits (7.8).** 7.8 counts 142 ns per transaction; with the data sheet's tRWR and the read tail a read is
   15 clocks (153 ns) CS# to CS#, and the answer reaches `d550_bus` 19 clocks after the request (the I/O registers,
   the ISERDES, the finder). Measured: one transaction in progress costs the CPU **one** wait (7.8: none), a two-word
   PCM read in progress one (7.8: none), the worst (in progress + two PCM reads) **three** in 14 of 95 alignments
   (7.8: two). The PCM deadlines hold with a wide margin (49 ≤ 73). The CPU has no hard deadline (7.6), so this costs
   time, not function. A read on an idle bus has no wait.
2. **The clock counts of 6.3.** 6.3's table (3 + 8 + 1 + 2 = 14 clocks for a single read, 15 for two words): the
   latency after CA is 2 L − 1 = 7 clocks, not 8 (the count starts at CA[23:16], 6.3's note "may save one clock"
   confirmed), but tRWR (40 ns from CS# high to CA[23:16]) needs CS# high two clocks *and* the CS# set-up clock in front
   of CA (3 clocks between transactions, not 2), and a read needs a tail clock for byte B (tCKD up to 7 ns behind CK's
   last fall; the device may stop driving at CS# high). Result: single read 15, two-word read 16, byte write 14
   clocks. The PCM figures of 7.8 (426 ns worst, 6.3: 9.1 µs per frame) become 457 ns and 9.8 µs.
3. **7.1's MMCM.** 100 × 14.5 / 2 / 7.375 gives 98.305 MHz on CLKOUT0 only; the 90° (here 270°) copy and the capture
   clock need a second MMCM (cascade) or another first one (e.g. 100 × 44.25 / 5 / 9 = 98.333 MHz, +0.03 %, all
   integer dividers). 7.2's "`d550_top` … MMCM" holds; 7.1's figures need the cascade added.
4. **The read capture (7.8 "Read capture").** "taken with RWDS or with a shifted sampling clock": on this board RWDS
   is not clock capable and the DQs are split over two banks, and a fixed shifted clock cannot follow tCKD 1–7 ns; the
   capture is RWDS-referenced oversampling (section 3.3).
5. **The LA32's request clocks.** `hdl/la32/README.md` says slot clocks 5 and 7 in one place (4.5, and the RTL's port
   comment) and 6 and 8 in another (its proposals list; `docs/system.md` 7.3.2 / 7.8). The adapter only needs the two
   clocks between them; the bench takes the tighter deadlines (74 / 73 from 6 / 8).
6. **ID0.** The data sheet gives no ID0 value; 0C83H is decoded from Tables 5.2 / 5.1.1 (13 row bits, 9 column bits,
   ISSI) and is what the model returns; the controller only reports it (the board test checks it).

## 6. Workarounds in force

1. The board test's input skew bound (0.40 ns) is the FPGA side only; the module's trace skew RWDS ↔ DQ is assumed
   ≤ 0.05 ns [O] (no layout data). Removed by the board run (hrtest PASS) or the layout.
2. `tools/xsim.sh` sets `LIBRARY_PATH` for Vivado's linker (Debian's multiarch `crti.o`): a fix of the tool's
   environment in the script, kept until Vivado finds it itself.

No other: no check skipped or weakened; no figure taken from `docs/system.md` instead of the data sheet; the timing
values all from the data sheet Rev. B2.

## 7. Open points

1. The board run is done (section 4): 191 passes without an error on one module at room temperature. Not
   covered: temperature, supply and other modules.
2. The late capture margin under the narrowest reading of the sheet (section 3.3): **decided:
   accepted after the board run**; an IDELAYE2 on the DQ inputs (+0.3 ns) or 8 samples per clock (4 × clock), which
   would widen it, are not taken (`docs/system.md` 7.8).
3. The CPU's extra waits (difference 1): **decided: accepted**; the PCM stays first (the
   options were variable latency: most reads 4 clocks shorter, the worst unchanged; or CPU before PCM, 7.8's
   alternative: PCM 710 ns in 7.8's numbers, here 15 + 15 + 30 + 22 = 82 clocks > 74: not possible with these times).
4. 7.1's clock: **decided: the MMCM cascade as built here**; one MMCM at 98.333 MHz is not
   taken (difference 3; `docs/system.md` 7.1).
