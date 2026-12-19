<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `hdl/flash_cpu`: the flash CPU

The flash CPU of `docs/system.md` 7.4.2 is a small RISC-V core with its program in block RAM that owns the SPI flash.
Its core is **NEORV32, RV32IC, gcc, 12 KiB of program RAM** (chosen on the measured figures of section 5).
This directory holds the block **`flash_cpu`** (the core, its RAM and the hardware around it: section 6), its benches
(section 7), the core's cycle benches and the out-of-context synthesis scripts. The program is `fw/flash` (its README).
The block is in the instrument: `vhla_synth_core`'s `g_fcpu.u_fcpu` (`hdl/vhla_synth/README.md` 2, 7.6).

Checks: `docs/checks.md`, level-2 line `fcpu` (the program's side: line `flash`).

## 1. The core

| Core | Where | Version | License | Language | Built |
|---|---|---|---|---|---|
| NEORV32 | `hdl/ext/neorv32` (submodule) | tag v1.13.9 (f462f142) | BSD-3-Clause | VHDL-2008 | yes: `neorv32_cpu` alone (no processor top) |

No file inside the submodule is edited. The choice of the core measured PicoRV32 v1.0 (ISC, Verilog) beside it as the
comparison (its figures: `docs/system.md` 7.4.2 "The core and its size", `reports/cycles.txt`). PicoRV32 is not used:
its submodule, its wrapper, bare top and bench were removed when NEORV32 was chosen [D] (with the
`ghdl --synth --out=verilog` / iverilog path its bench ran through). SERV (1.4.0) was not fetched: computed too slow.

## 2. The options

| Option | NEORV32 |
|---|---|
| ISA | RV32I; C and E by generic (`C`, `E` of our wrapper) |
| counters | Zicntr, Zihpm off |
| multiply / divide, atomics, bit manipulation, FPU, crypto | off |
| interrupts | no input driven (the core's machine-mode trap logic stays: Zicsr is not optional in NEORV32) |
| debug, trace, PMP, triggers | off |
| shifter | serial (`CPU_FAST_SHIFT_EN = false`, the default) |
| register file | style 1 (`CPU_RF_ARCH_SEL = 1`: asynchronous read, registered out), in LUT RAM by `syn/neorv32_rf.xdc` (`RAM_STYLE distributed` on the register file's cells; without it Vivado puts it into one RAMB36) |
| traps | misaligned and illegal instructions raise exceptions (no handler: the program raises none) |

## 3. Synthesis (`make fcpu-syn`, `tools/syn.sh`)

`tools/syn.sh` runs Vivado 2026.1 out of context on `xc7s25ftgb196-1` at 98.304 MHz (`syn/clk.xdc`, 10.173 ns), two
threads, synthesis, placement, routing (`syn/synth.tcl`, as `hdl/hyperram/syn` and `vhdl78312/hdl/upd78312/syn`), one run at a
time, each stopped after 900 s. Nine runs: per ISA (rv32i, rv32ic, rv32e, rv32ec)
- `bare`: the core alone (`syn/fcpu_neorv32_bare.vhd`: the core's ports straight out, no logic of ours);
- `wrap`: `rtl/fcpu_neorv32.vhd`: the core, the program RAM (`rtl/fcpu_mem.vhd`, 32 bit, byte enables, Vivado's
  byte-write dual-port template) holding the gcc build of the program for that ISA, and the data bus stub
  (`rtl/fcpu_dbus.vhd`: RAM below 1000 0000H, else one registered I/O request out of the wrapper). The RAM is
  built in banks of 1K x 32 (`fcpu_mem_bank`, one RAMB36 each, selected by address bits 12 and up): two ports
  that both read need the true dual-port mode, where a RAMB18 is at most 18 bits and a RAMB36 at most 36 bits
  wide, so 4 KiB per RAMB36 is the densest form; left to itself Vivado split a 2 560-word RAM by width into 4K x 8
  pieces (4 RAMB36). The RAM's size: the gcc build's need rounded up to whole banks: 16 KiB (4 096 words) for
  rv32i / rv32e, 12 KiB (3 072 words) for rv32ic / rv32ec (`fw/flash` links each build for the same size);
- `neorv32-block-rv32ic`: the block `flash_cpu` (section 6) with `hdl/boot/rtl/boot_spi.vhd`, RV32IC only
  (`make fcpu-syn FCPU_SYN=neorv32-block-rv32ic`, about 3 minutes).

The reports go to `build/hdl/flash_cpu/reports/<run>/` (`utilization.rpt`, `util_hier.rpt`, `timing.rpt`,
`summary.txt`) and one line a run (LUT, LUT RAM, FF, RAMB36, RAMB18, DSP, worst setup / hold slack, seconds) to
`build/hdl/flash_cpu/reports/syn_summary.txt`; none is committed (a document quotes a figure with its run's date).

**`tools/rfcheck.py`** ends every run on its `util_hier.rpt`: the instance `cpu_regfile_inst` must hold LUT RAM and no
RAMB36 / RAMB18 (the check behind `syn/neorv32_rf.xdc`, whose cell-name match would otherwise fail silently); its
result is appended to the run's summary line and a failure stops `syn.sh`. On the block's run (`--block`) it also
requires the page buffer in LUT RAM and bounds the block, by sums that hold whichever row Vivado books a cell to (the
block's own run booked the buffer's LUT RAM to the top's own row, the full design's build 513e6f1b to `u_chan`): the LUT RAM
outside `u_core` at least 64 (the buffer takes 96), `u_chan` + `(flash_cpu)` at most 165 **logic** LUT (Total LUTs
minus LUTRAMs, so the buffer's LUT RAM counts only in the line before, wherever it is booked; 513e6f1b's 149 logic LUT
+ 10 %) / 100 FF, the block at most 1 930 LUT / 1 420 FF (the block's run of 2026-12-11 + 5 %). With `--root INST` it
judges the subtree of INST in a larger design's report, also behind a generate label (the full design: `--root u_fcpu` finds
`g_fcpu.u_fcpu`); `make bitfile` runs it so on its `util_hier6.rpt`. `make check-fcpu-rfcheck` reads the reports
where `fcpu-syn` and `bitfile` write them (`build/hdl/flash_cpu/reports`, `build/hdl/vhla_synth/reports`) and says
SKIP (exit 77) without them: the wrap run's and the block run's reports, the block's report nested as in the full design (also
behind a generate label) and the full design's `util_hier6.rpt` pass; the block's first run's report (the page buffer in
flip-flops; its rows the check reads are committed as the plant's input, `syn/plants/block-chan-ff.rows.txt`) fails,
alone and nested.

`syn/synth.tcl` reads `syn/neorv32_rf.xdc` for every run. `make check-fcpu-syn-guard` checks syn.sh's "another
Vivado runs" guard as make calls it (its first form matched make's own command line and always refused).

## 4. The cycle benches (`make fcpu-cycles`)

`tools/cycles.py` runs the bench program (`fw/flash/bench/bench.c`: the program's own `fl_stream_hr`,
`fl_stream_hr2`, `save_diff`, `log_entry`, `read_log` between marks written to `R_MARK`) in NEORV32's wrapper with
`tb/fcpu_simdev.vhd` behind the I/O port (section 5's figures; the same program on the block itself: section 7.3):
- the SPI master is the real `hdl/boot/rtl/boot_spi.vhd` (33 clocks a byte, auto mode as the program uses it);
- the HyperRAM window has the controller's timing of `docs/system.md` 6.3 / 7.8: a read is answered 19 (single) or
  20 (two-word) clocks after the controller is free; a write goes into a one-entry buffer (the bus waits only while
  it is full) and occupies the controller 16 / 17 clocks; with `PCM = true` the LA32's worst case (two single reads,
  30 clocks, every 96 clocks) comes first;
- every other register answers in the next clock.

It runs in GHDL (`tb/tb_fcpu_neorv32.vhd`): 16 runs, every gcc and clang build with the HyperRAM idle and with the
PCM, into `reports/cycles.txt`; the table ends with the PicoRV32 lines of the core comparison as a fixed section,
marked "measured before the core was removed; not rerun" (measured 2026-12-10): `cycles.py` prints them from a constant.
`fcpu_simdev` is still written synthesisable (no files, no reports: the marks leave through ports); that was needed
only for PicoRV32's Verilog conversion.

The figures, per byte or word, and what they give against the bounds: section 5.

## 5. The measured figures behind the choice

The sizes and the cycle counts, and what they give against the bounds, are `docs/system.md` 7.4.2 "The core and its
size" [M, the core comparison]; the current tables are `reports/sizes.txt` (`make flash-fw-sizes`) and
`reports/cycles.txt` (`make fcpu-cycles`). The rules they decided: **RV32IC with gcc, 12 KiB of program RAM = 6 RAMB18**
(the link reserves 768 bytes of stack, `fw/flash/link.ld`, and fails if the image does not fit 12 KiB for RV32IC /
RV32EC or 16 KiB for RV32I / RV32E); the register file in LUT RAM (`syn/neorv32_rf.xdc`: without it Vivado gives it
one RAMB36). The byte loop is the SPI's 33 clocks plus the core's turn-around (poll, read: about 20); a read of the SPI
data register that waits while the byte runs would take most of the turn-around away, if the store's worst case must
get shorter.

### 5.3 Synthesis [M]

RV32IC, out of context on the XC7S25 at 98.304 MHz, placed and routed (the core's comparison with PicoRV32:
`docs/system.md` 7.4.2): NEORV32 alone 1 038 LUT (56 LUT RAM) / 658 FF, WNS +1.687 ns; with the 12 KiB program RAM and
the bus stub ("wrap") 1 107 LUT / 713 FF / 3 RAMB36, WNS +2.055 ns. The wrap adds about 70 LUT (the RAM's bank select
and read multiplexer, the stub). NEORV32's register file is 32 LUT RAM (64 FF of read registers); its other 24 LUT RAM
are the front end's instruction prefetch buffer; its control (with the CSRs and the trap logic) is 649 LUT / 409 FF.
Three faults found by the first runs and fixed: the RAM index `mod WORDS` (a divider before every RAM address: WNS
−2.85 / −2.49 ns), the width-split RAM (4 RAMB36), the register file in a RAMB36. RV32I / RV32E / RV32EC were not
synthesised (the go covered RV32IC only).

**The block `flash_cpu`** (section 6): **1 836 LUT, of them 152 LUT RAM / 1 350 FF / 3 RAMB36 / 0 DSP,
WNS +1.939 ns.** The LUT RAM: the register file 32, the prefetch buffers 24, the page buffer 96 (RAMD64E: 32 bit
columns x 3, one LUT on the write address and one per read address). Rows as Vivado books them: `u_core` 1 446 / 713
(of it `u_bus` 341 / 71, more than the stub needs, about 40 LUT: `fcpu_io`'s read multiplexer keyed by `io_addr` is
most likely booked there), `u_io` 287 / 637 (`u_chan` 73 / 91, `u_crc` 69 / 58, `u_hr` 49 / 174, `u_spi` 51 / 48, its
own 46 / 266), the top's own row 105 LUT (the page buffer's 96 LUT RAM). In the full design (build 513e6f1b): 1 872 LUT / 1 316
FF, worst setup +0.680 ns (`hdl/vhla_synth/README.md` 8.2).

## 6. The block `flash_cpu` (`rtl/flash_cpu.vhd`)

The core with its RAM (`fcpu_neorv32`) and the hardware around it (`fcpu_io`), reset only by the configuration
(`rst`; "done" does not reset it). Designed from `docs/system.md` 7.4.1 / 7.4.2 and the register map of
`fw/flash/hw.h`; each port and register follows a sentence there that asks for it.

| Entity | File | What |
|---|---|---|
| `flash_cpu` | `rtl/flash_cpu.vhd` | the block: `fcpu_neorv32` (C = 1, E = 0, 3 072 words) + `fcpu_io` |
| `fcpu_neorv32`, `fcpu_mem`, `fcpu_dbus` | `rtl/` | the core, the 12 KiB banked program RAM (the gcc RV32IC build of `fw/flash` as its initial contents, `tools/bin2pkg.py`), the data bus stub (RAM below 1000 0000H, else one I/O request) |
| `fcpu_io` | `rtl/fcpu_io.vhd` | the decode of the I/O request: the HyperRAM window 8000 0000 (8 MiB), the mask ROM 9000 0000 (8 KiB), the EPROM 9100 0000 (64 KiB), the registers FFFF F800; the timer, the two store counters (the card's only while the card register is mounted and writable), the card base / register, the settings, the main CPU's hold and reboot pulse, `R_MARK`; the power-fail input (two synchronising flip-flops, then 1 ms = 98 304 clocks unchanged; "low" after `rst`) |
| `fcpu_spi` | `rtl/fcpu_spi.vhd` | the SPI master's registers around `hdl/boot/rtl/boot_spi.vhd` (shared, unchanged: 33 clocks a byte) and **the address gate** (7.4.1): a first byte other than 03 05 06 04 9F 70 50 02 D8, or a PP / SE whose second byte is outside 30–7F (20–2B also while `boot`), raises S# before the byte goes out and sets "refused"; a write while busy sets "overrun" |
| `fcpu_crc` | `rtl/fcpu_crc.vhd` | zlib's CRC32 (reflected EDB88320H), one byte a clock: every SPI data read, `R_CRC_IN8`, `R_CRC_IN32` (4 clocks, busy) |
| `fcpu_chan` | `rtl/fcpu_chan.vhd` | the command channel FC10–FC1F from both sides: CMD sets BUSY, a CMD while BUSY sets OVERRUN, "loader requested" cleared by the first read strobe that returned it (after it stood 63 clocks), the 256-byte page buffer with BUFPTR / BUFDATA (4 lanes of 64 x 8, each one write port and two asynchronous reads: inferred LUT RAM; both sides in one clock: the main CPU's write first, the flash CPU's a clock later), FC1B–FC1F read FFH |
| `fcpu_hr` | `rtl/fcpu_hr.vhd` | the HyperRAM client: a byte / half-word load one single read, a word load one two-word read (`n2`); a store posted into a one-entry buffer, a word store one two-word write (generic `N2_WR = false`: two single writes); one request open at a time |

### 6.1 The ports

The flash CPU's side of the system; the names and meanings are those of the cores' `fc_*` group
(`hdl/stage1/rtl/stage1_core.vhd`, `hdl/vhla_synth/rtl/vhla_synth_core.vhd`, `hdl/hyperram/README.md`, `hdl/d550/README.md`,
`hdl/boot/README.md`); the full design joins them by name.

| Port | Dir | Meaning |
|---|---|---|
| `clk`, `rst` | in | 98.304 MHz; the configuration's reset |
| `boot` | in | the main CPU in boot mode (the gate; `R_MAIN` bit 2) |
| `spi_sck`, `spi_cs_n`, `spi_mosi`, `spi_miso` | out / in | the configuration flash (SCK through STARTUPE2 in the top) |
| `fc_nv_req`, `fc_nv_we`, `fc_nv_n2`, `fc_nv_addr(21:0)`, `fc_nv_wdata(31:0)`, `fc_nv_be(3:0)` / `fc_nv_ack`, `fc_nv_valid`, `fc_nv_rdata(15:0)` | out / in | the arbiter's third port: a request one clock, held until `fc_nv_ack` (taken: a write is then done); word address; `n2` two words; `wdata` 15–0 the first word, 31–16 the second, byte A of a word in bits 7–0; `be` 1 = byte written; a read's word(s) on `fc_nv_valid` (a two-word read: two valids) |
| `fc_hr_ready` | in | `R_HR_STAT` bit 0 |
| `fc_mrom_we`, `fc_mrom_wa(12:0)`, `fc_mrom_wd(7:0)`, `fc_mrom_ra(12:0)` / `fc_mrom_rq(15:0)`, `fc_mrom_h` | out / in | the mask ROM's second port in `upd78312_core`: one write per H (a store waits for the H of the store before it; about 8 KiB in 5.4 ms at one H every 65 clocks); a load waits until no write is pending, sets `ra`, waits for an H, takes the word (bits 7–0 the even byte) |
| `fc_ep_a(15:0)`, `fc_ep_we`, `fc_ep_d(7:0)` / `fc_ep_q(7:0)` | out / in | `mem_eprom`'s port B (registered read; stores below 2000H are not sent) |
| `fc_chan_a(3:0)`, `fc_chan_wr`, `fc_chan_rd`, `fc_wdata(7:0)` / `fc_chan_rdata(7:0)` | in / out | the channel's main CPU side: `d550_bus`'s strobes one clock behind the bus cycle, the read data a function of `fc_chan_a` |
| `fc_card_base(5:0)`, `fc_card_mnt`, `fc_card_wrt`, `fc_settings(7:0)` | out | `R_CARD_BASE`, `R_CARD_REG`, `R_SETTINGS` (levels) |
| `fc_hold`, `fc_reboot` | out | `R_MAIN`: the main CPU held in reset; the pulse into the boot ROM (it clears the hold) |
| `fc_cnt_tone`, `fc_cnt_card` | in | the store strobes (one clock, in the clock of the byte's HyperRAM request) |
| `pfail_n` | in | J2-18, 1 = supply good |
| `failure` | out | STATUS bit 4 (in the full design: the MIDI LED's blink) |
| `mark`, `mark_val(31:0)`, `ram_we(3:0)`, `ram_a(15:0)` | out | the benches' ports (`R_MARK`; the core's stores into its RAM for the stack watch); open in the instrument |

### 6.2 The speed path

A register access costs the core's turn-around plus two clocks (`fcpu_dbus` registers the request, `fcpu_io`
answers in the next clock), as in the cycle benches' `fcpu_simdev`. A byte the gate decides on (a command's first byte, a PP /
SE's second) starts two clocks after its write (S# first): `boot_spi` takes S# only between bytes. A `R_CRC_IN32`
write is taken at once and worked off in four clocks; the next access to the CRC unit or the SPI data register waits.

## 7. The block's benches

### 7.1 The units (`tools/units.py`; plants `make fcpu-plants`)

`tools/units.py` (GHDL mcode, `build/hdl/flash_cpu/units/`):
- `ghdl --synth fcpu_chan`: the page buffer must come out as four inferred RAMs of 64 x 8 (the pre-check for
  Vivado's LUT RAM).
- `tb/tb_fcpu_gate.vhd`: `fcpu_spi` at its pins with a monitor: every first byte 00–FF; PP / SE with every second
  byte, with and without `boot`; S# high before the first SCK of a refused byte; "refused" set and cleared by the
  next selection; busy from a decided byte's write on; a stream in auto mode untouched.
- `tb/tb_fcpu_io.vhd`: `fcpu_io` with the real 1 ms filter: the channel from both sides (BUSY, OVERRUN, RESULT, the
  arguments, the page buffer with BUFPTR from both sides and a collision, "loader requested" with a read strobe
  before and after 63 clocks; a collision on the same byte; a read in the clock after the other side's write, both
  ways), the counters (the card's gated), the timer, card / settings / hold / reboot, the mark,
  the filter (low after `rst`; a pulse of 1 ms − 2 clocks does not pass, one of 1 ms + 3 clocks does, both edges;
  sampled during the short pulse).
- Plants (`--plants`), each must fail its bench: the gate without the address check, the refused byte sent under S#
  low, `boot` ignored; the loader bit cleared by any read, a CMD taken while BUSY, the buffer's write a clock late;
  the card counter not gated, no filter.

### 7.2 The program on the RTL (`tools/fcpu_rtl.py`; `make check-hdl-fcpu-rtl`, level 3)

`tb/tb_flash_cpu.vhd`: `flash_cpu` with the gcc RV32IC build of `fw/flash` in its RAM; `tb/fcpu_flash.vhd`, the
flash with the write commands, a power input and a cut at a step with a residue class (taken from an earlier
flash model, `n25q_model`), loaded from and dumped to a raw 8 MiB image; `tb/fcpu_hrmodel.vhd`, a
stand-in for the arbiter's third port with the HyperRAM unit's measured times on an idle bus (a read's word 20 clocks
behind the request, a two-word read as two single reads, a write one transaction of 15 clocks; with `PCM` the LA32's
two reads every 96 clocks first), 8 MiB, dumped; the mask ROM's and the EPROM's block RAMs as their ports act; a
stand-in main CPU (STATUS polled until "loaded", the hold checked 2 ms after it, the commands with arguments and page
buffer, stores with their strobes, the reboot). The flash image: our own directory and test images (mask ROM 8 KiB,
EPROM 64 KiB, PCM A and PCM B 4 KiB each of seeded bytes: no Roland content) and a slot store left by a host judge
scenario's setup (`fcpu-judge`). Judged by `fw/flash`'s reference reader `fcpu-ref` (shares no source with the program)
on the flash dump, the HyperRAM dump against `fcpu-ref --image`, the block RAMs against the images; the stack's deepest
store (every store of the core into its RAM is watched, the lowest in the stack's room is reported: the painting's
answer, exactly). GHDL's GCC back end (`ghdl-gcc -O2`; mcode is about 1.6 times slower here).

**What one power-on costs** [M]: 15 000–21 000 clocks a second of wall time on this VM, so a whole
power-on (the 65 records: 127.3 M clocks = 1.29 s on a formatted store, measured 2026-12-11) is about **2–2.5 hours**
of GHDL. So the check runs two **partial power-ons** (the stand-in main CPU stops at a PROGRESS code) and the cycle
bench (7.3):

| Run | What it shows | Judged |
|---|---|---|
| `fixed` (`--store cards`: the store with cards 0–3 written) | the boot to PROGRESS 42H: the directory, the four fixed images into their sinks (mask ROM by H, EPROM, HyperRAM) with both CRC checks, the 80 headers, card 0's and card 1's record and log | the sinks = the images, card 0's working copy and shadow = `fcpu-ref --image 0`, the flash unchanged, no violation |
| `format1` (blank store) | the boot on a blank store to PROGRESS 81H: the load finds nothing, the format writes card 0's record (129 programs) and reads it back | `fcpu-ref`: one valid counted record, id 0, "CARD 00", writable, empty image; every other slot blank, clean (prepared with the erase signature) or opened (the next record begun); the HyperRAM's copies all FFH |

**The whole power-ons** (`SCEN` boot, entry, record, cut, cmds; `fcpu_rtl.py`) run only by hand on the compute host,
one `systemd-run --user` unit each, 2–13 hours each. Each is judged as above, plus each scenario's statement, every
command's RESULT, and the longest gap between two reads of one write counter while the instrument runs (after
"loaded", out of boot mode, not held; the judge fails it above 10 ms). Their last runs
were on the program before its fix of the counter gap they found
(14.7 ms against 10 ms during an entry's save: host figure 2.86 ms since) and added a look at the counters every 4 KiB
and the erase of a half-written slot; none has run on the program since. Measured there [M]: the slot store with every
log full loaded in 2.70 s (bound 3.5 s), the stack at most 420 bytes, the main CPU's hold released within 2 ms after
"loaded".

### 7.3 The cycle bench on the block [M]

`fcpu_rtl.py bench`: `fw/flash/bench/bench.c` in the block (its own library), the flash holding 64 valid delta
entries with their CRCs at 300100H. Clocks of 10.17 ns, PCM off / on:

| (a) byte → HyperRAM | (a') byte → two sinks | (b) compare / 16-bit word | (c) entry's work | (d) `read_log` per entry (32 bytes, the CRC unit, the work) |
|---|---|---|---|---|
| 54.8 / 54.8 | 58.3 / 60.0 | 53.5 / 60.0 | 708 / 720 | 2 214 / 2 251 |

(b) is slower than the cycle benches' 36.5 / 48 because the HyperRAM unit serves a two-word read as two single reads (35 clocks
for the second word). **The slot store with every log full** (the program's worst case: 65 records, 66 040 valid entries,
4 688 860 bytes): records at (a') and entries at (d) **2.81 s** with the PCM; counting every byte read at (a') beside
the entries' **3.08 s** (bound 3.5 s); with the fixed images (0.24 s, `docs/system.md` 7.4.2) 3.05–3.32 s to "loaded". **A 32 KiB
compare 10.0 ms** (bound 25 ms).

## 8. Limits and open workarounds

1. **The program bench runs partial power-ons only** (GHDL's speed, 7.2); the whole power-ons are by hand on the
   compute host (2–13 hours each) and have not run on the program since that fix. The full design's joined bench runs
   the real program on the real arbiter (`hdl/vhla_synth/README.md` 7.6), also in parts.
2. **The block's own bench uses stand-ins**: `tb/fcpu_hrmodel.vhd` for the arbiter's third port and a stand-in main
   CPU instead of the boot ROM on the core (both real only in the full design's joined bench).
3. **The bench flash's program and erase times are short** (`tb_flash_cpu`'s `T_PP` 200 µs, `T_SE` 2 ms instead of
   150 ms) to keep the runs short; the rules that depend on the parts' maxima are the host judge's (`fw/flash`: ISSI
   typical, Micron maxima).
4. **The stack's figure on the block is from partial runs** (every store watched; the commands and the saves only in
   the whole power-ons); the static figure (`tools/fwsize.py`, `reports/sizes.txt`) is the bound.
5. **`read_log` is not static** in `fw/flash/store.c`, so that the cycle bench calls the load's own loop (58 bytes of
   code). Removed if the bench can reach it otherwise.
6. **`boot_spi` stays in `hdl/boot`** (`rtl/boot_spi.vhd`, used unchanged by `fcpu_spi`): the flash CPU's SPI master
   lives in another block's folder.
7. **Vivado figures for RV32IC only** (only those runs were made): RV32I / RV32E / RV32EC have sizes and
   cycles, no synthesis.
8. **`fcpu_mem` uses a non-protected shared variable** (Vivado's byte-write template, UG901): GHDL needs `-frelaxed`
   and warns.
