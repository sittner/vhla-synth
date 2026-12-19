<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `hdl/stage1`: the first-stage top level

This file describes the current state.

**The boot ROM loads nothing.** The flash CPU (`docs/system.md` 7.4.2) loads the images through the core's `fc_*` ports (the mask ROM's
second port, `mem_eprom`'s port B, the HyperRAM's third port, the command channel FC10–FC1F, the card base and
register, the settings, the reboot pulse; `rtl/stage1_core.vhd`'s header); the boot ROM polls the channel, shows the
progress and decides (`hdl/boot/README.md` 4). The flash CPU is joined in the full design only (`hdl/vhla_synth`); `stage1_top`
ties the ports to their defaults: built as it stands, the design would wait at "loading" for ever. The bench `tb/tb_stage1.vhd` drives the
ports with a stand-in (its header); the joined boot gate runs on it (`hdl/boot/README.md` 6). The sections below
that describe the boot ROM's own load, the load window, the flash image of the directory alone and the figures of
the runs of 2026-12-04 / 05 are that build's. On the stand-in the boot is done at 84.8 ms (with its PROGRESS holds) and the hello
comes 248.8 ms behind it.

The order: HyperRAM and UART / ports first, then a first-stage top level with only these blocks
and a small monitor ROM, so that the CPU core, the bus block, the gate array's LCD path, the HyperRAM controller and the
clocking are checked together on the board before the sound chips join. Stage 1 runs the **unmodified monitor
`fw/remon`** (the image `build/remon/remon.bin`, version 03) on the TE0890 with the final pins of `docs/system.md`
6.0.4 (c). Stage 1a had the images in its block RAMs (bitstream `stage1_top_1a.bit`, kept outside git). **Stage 1b**
is built on the boot path (`hdl/boot`): the CPU starts from our boot ROM, which loads the mask ROM, the EPROM image and
the PCM test region from the configuration flash; **no Roland code in the bitstream** (section 8.3; bitstream kept as
`stage1_top_1b.bit`). **The CPU is `upd78312_chip`** (the timer side: the external interrupts with
INT2 into INTE1's edge detector, the time base and watchdog, the timer, the count / capture unit) with the core's POPU
fix (`stage1_top.bit`). Stage 1a, 1b and the `upd78312_chip` build each ran on the board (section 9; the last, the run of 2026-12-05).

What stage 1 is not: no LA32, chorus, reverb, `audio_out`, `nvwriter`, MIDI loader, key matrix pins, `dbg_if`; no
firmware (only the monitor); no interrupt is taken (the monitor polls).

## 1. The inventory

Every address range and every signal the monitor (`vhdl78312/fw/remon/remon.asm`, read whole) and the host test (section 9)
touch, which block serves it in stage 1, and what is tied off to which value and why.

### 1.1 Addresses

| Range | Who touches it | Stage 1 | Value and why |
|---|---|---|---|
| boot mode (until done) | the boot ROM | `hdl/boot` with `d550_bus`'s boot decode | /EA forced low; 0000-1FFF the boot ROM, 8000-BFFF the load window, FC00-FC0F the boot devices (`hdl/boot/README.md` 3) |
| reset vector, 0000-1FFF with /EA high | the CPU at /RESET behind done; the monitor's `read 0000` (the mask-ROM dump) | the core's internal ROM (`upd78312_core`, block RAM, zero in the bitstream, loaded by the boot from the flash image's mask ROM) | /EA is the P0.4 net (3.2): after /RESET PM0 = FFH, P0.4 an input, the net pulled up (R40): /EA high, so the vector and the reset code (`MOV MM,#07H ; BR !2000H`, 2.3) come from the mask ROM. `d550_bus` makes `ea_n` from the P0 latch and PM0.4 exactly so (7.6) |
| 0000-1FFF with /EA low | the host test's routine (the L.A. chip test's way: P0.4 an output at 0) | `d550_bus` → HyperRAM 110000H + A (7.6) | the EPROM image's low 8 KiB, loaded by the boot: stage 1b's EPROM image is `remon.bin` with the test pattern in its unused 0000-1FFF (section 4.2), and the host test reads it back |
| 2000-7FFF | the monitor's code (2000-2463), its catch-all at 7FFD | `mem_eprom` (block RAM, zero in the bitstream) | `remon.bin` byte for byte, loaded by the boot |
| 8000-BFFF bank 4 / 5 (P0 = 28H: the monitor's choice) | the monitor's CALLT / vector tables at 8000-807F, `read 8000` | `mem_eprom` (EPROM 8000-BFFF) | as the image |
| 8000-BFFF bank 6 / 7 | nobody (the catch-all at FFFD) | `mem_eprom` (EPROM C000-FFFF) | as the image |
| 8000-BFFF bank 0 / 1 (tone RAM) | the host test's routine (the monitor refuses these writes) | `d550_bus` → HyperRAM 100000H + bank · 4000H | starts with whatever the chip holds; the host writes before it reads |
| 8000-BFFF bank 2 / 3 (card), bank 3 BFFF (status) | the routine | `d550_bus` + `d550_card` → HyperRAM 108000H; the status byte | the boot devices' FC0A loads the register from the flash directory (no card entry in stage 1b's image: unmounted, F8H); the stage-1 test register FD05 loads it too, so the host test mounts, writes, reads and protects the window |
| C000-DFFF | the monitor's buffer D000-D0FF, its stack below DFFF, the RAM jump tables CF00-CFBF; loaded code C000-C0FF, the routine's data C400-C6FF | `mem_work` (block RAM) | 00H after configuration (the SRAM's content is undefined on the original) |
| E000-E7FF (LA32) | nobody (the monitor only on a host's `poke` / `read`) | `d550_bus` → `la32_rdata` = FFH, writes go nowhere | no block yet; FFH is what an unanswered read gives everywhere else in 7.6. The LA32's /INT (INTE0) is tied high (no interrupt) |
| F000-F007 (chorus) | `poke` F0xx waits while F007 bit 7 is set (`chwait`) | `d550_bus` → `cho_rdata` = 7FH | F007's byte as measured on the instrument (4.1 item (7)): bit 7 = 0, so the handshake does not wait; F000-F006 would return the chorus's read latch, which does not exist here: 7FH too [O] |
| F800-F804 (reverb word port) | `poke`: F804 starts a word; the monitor waits for P2.2 low, then F9BF bit 1 / 0, then writes F800 | `d550_ga` (the parity, the held word, the answer 306 crystal cycles behind the next frame start, F9BF, INT2) | the port is present and its word port (`rv_wr` ...) goes nowhere: **a `poke` sees what it sees on the instrument** (P2.2 low, F9BF 02H for odd parity, 01H for even), because the answer and the status are the gate array's own (7.7), not the reverb chip's. The frame start comes from a stand-in of the reverb core's step counter (section 2) |
| F840-F87F (LCD) | the monitor's `lcdinit` at start (eight one-byte buffers, two of 24 bytes); the host test's text | `d550_ga`'s LCD sender on the real pins (J1) | as 7.7 |
| F93F (key matrix) | nobody | `d550_ga` (scan latch, `d550_keys`) with QH tied high | no key pins are assigned (6.0.4 (c)); the reader runs on a write and reads FFH (no key down), its pins `key_ld_n`, `key_clk`, `key_scan` are not taken out |
| F97F, F9BF (status) | `poke`'s handshake; the host test's reads | `d550_ga` | one report per read, INT2 released by the read (4.1, 7.7) |
| FC00-FC0F, FC80-FCFF (boot devices) | the boot ROM | `hdl/boot` (boot mode only); FFH after done | `hdl/boot/README.md` 3 |
| FD00-FD3F | the host test | **stage-1 test registers** (`stage1_test`, section 6) | in E800-FDFF, which `d550_bus` leaves undecoded; the block claims it through `d550_bus`'s outside-device select (`xt_sel`), so its byte goes through `d550_bus`'s hold register |
| FE00-FFFF | the monitor's internal RAM (FE20-FE29) and SFRs | the core (internal: no external cycle); FFB0-FFBF external, "none" in `d550_bus` | |

### 1.2 Signals

| Signal | Stage 1 | Value and why |
|---|---|---|
| P0.0-P0.2 (LED CHASE, MONO, MIDI) | not on pins | no LED pins are assigned (6.0.4 (c)); the monitor writes them 0. The board's two LEDs show stage 1's own state (section 5) |
| P0.3 (INCK) | nowhere | 7.3.3: no function in the clone; the monitor keeps it high |
| P0.4 / /EA | `d550_bus`'s `ea_n` into the core's `ea_n` and back into P0.4's pin | the net with its pull-up (3.2, 7.6) |
| P0.5-P0.7 | `d550_bus`'s bank | 3.2 |
| P1 | pins read 1 where not driven | CN4's pull-ups (3.2) |
| P2.0 NMI | 1 | pull-up (3.2) |
| P2.1 INTE0 | 1 | the LA32's /INT; no LA32: its idle level (no edge) |
| P2.2 INTE1 | `d550_ga`'s `int2_n` | 3.2: IC28's INT2; through the external interrupts' sampler and edge detector into EXIF1 (INTM = 00H: the falling edge), and as P2.2's level |
| P2.3 INTE2 | 1 | tied high (3.2) |
| P2.4 TxD, P2.5 RxD | J2-2 (C10), J2-1 (E11) through `vhla_synth_pads` | MIDI OUT / IN; RxD through two flip-flops |
| P2.6 /SCK | its own driver, else 1 | pull-up |
| P2.7 /CTS | 0 | at ground (3.2) |
| P3.0-P3.3 | 0 | at ground (3.2): the count unit's CI0, CTRL0, CI1, CTRL1 idle |
| P3.4-P3.7 | the latch where driven, else 1 | P3.6 is IC16d's constant high (3.2); P3.6 / P3.7 are CLR0 / CLR1 (idle high); TO0 / TO1 leave only through P3.6 / P3.7's control mode, which the monitor does not select: no pin |
| AN0-AN3 | AN1 = AN2 = 99H, AN0 = AN3 = 00H, every busy '0' (`S1_AN0` - `S1_AN3`, `S1_BUSY`; the D-550's values, `docs/system.md` 3.4) | the A/D converter (`vhdl78312/hdl/upd78312/README.md` 17). The monitor does not use it |
| the open group `x_*` of `upd78312_chip` (the PWM unit) | `x_rd` = FFFFH, `x_flag` = 0, `x_pwm` = 00 | `vhdl78312/hdl/upd78312/README.md` 11 |
| synchronisers | RxD only (`vhla_synth_pads`) | every other pin level is a constant or a register on `clk` (`int2_n` is `d550_ga`'s): nothing else crosses a clock domain in stage 1 |
| `boot` | `hdl/boot`'s register | 1 from the configuration to done |
| the configuration flash | S# C11, DQ0 B11, DQ1 B12, C through STARTUPE2 | `hdl/boot/README.md` 2 |
| `bus_wait` | `d550_bus`'s `wt_q` | 7.6 |

### 1.3 Gaps the inventory found

1. **The monitor cannot reach the HyperRAM windows by itself**: it refuses writes to 8000-BFFF and keeps P0 = 28H (the
   EPROM bank). The host test loads a routine (`tools/s1hyper.asm`) with `write` and runs it with `call`.
2. **The EPROM's low 8 KiB cannot be written by the CPU** outside boot mode (7.6: writes dropped): the boot loads them
   from the flash image's EPROM (stage 1b's has the test pattern there, section 4.2).
3. **A PCM traffic generator cannot check data in a region nobody wrote**: the PCM port reads only. The boot loads the
   PCM test region as the flash image's PCM A (8 KiB of the test pattern, section 4.2).
4. **The card register** is loaded by the boot devices (FC0A) from the directory; the test register FD05 loads it as
   well for the host test's card cases.
5. **The INTE edge detectors are built** (`upd78312_chip`): INT2's fall sets EXIF1 (the host test
   reads EXIC1, section 9); the monitor itself still polls P2.2 (`poke`) and takes no interrupt. `T_REL` is checked
   against the edge detector (section 10).
6. **The chorus's F007 must not read FFH**, or every `poke` of a chorus address waits 256 loops and counts a
   timeout: 7FH (the measured byte) is the tie-off.

## 2. The hierarchy as built

```
stage1_top           pins; IBUF, MMCM 1, BUFG, MMCM 2, 3 BUFG (the cascade of hdl/hyperram/board); hyperram_io (u_io);
                     LED D14 heartbeat, LED C14 ok
  stage1_clkgen      rst, xtal_ce, step_ce (docs/system.md 7.2's clkgen; no vendor primitive)
  vhla_synth_pads        RxD's two flip-flops (7.2's pads)
  u_su               STARTUPE2: the boot block's SCK to CCLK (hdl/boot/README.md 2)
  stage1_core        7.2's d550_core as far as stage 1 goes (no vendor primitive; the joined bench's unit)
    u_cpu            upd78312_chip (vhdl78312/hdl/upd78312: the core, serial, ports, the timer side), MROM_INIT false: the mask
                     ROM loaded through its second port
    u_d550           d550_wrap: d550_bus (bus0: the decode, boot mode, the read data's hold), d550_ga (ga0) with
                     d550_keys, d550_card (card0) (hdl/d550)
    u_rom, u_ram     mem_eprom (EPROM 2000-FFFF, EP_INIT false: loaded by the boot), mem_work (work RAM)
    u_boot           boot (hdl/boot): the boot ROM, the boot devices, the SPI master
    u_hr             hyperram (hdl/hyperram): PCM port <- u_test, CPU port <- d550_bus, writer port tied off
    u_test           stage1_test: the PCM traffic generator, the test registers FD00-FD3F
    (process)        the frame stand-in: the reverb core's 7-bit step counter on step_ce, frame_sync in step 7F
```

Files: `rtl/stage1_top.vhd`, `rtl/stage1_core.vhd`, `rtl/stage1_clkgen.vhd`, `rtl/stage1_test.vhd`; `build.tcl`;
`tb/tb_stage1.vhd`, `tb/tb_trel.vhd`; `tools/` (`build_sim.sh`, `s1images.py`, `stage1test.py`, `s1hyper.asm`,
`trelcheck.py`, `board.py`). By reference from the full design (`hdl/vhla_synth`): `rtl/vhla_synth_pads.vhd`,
`rtl/vhla_synth_mem.vhd`, `rtl/vhla_synth_pkg.vhd` (the bench's view `dbg`), `base.xdc`, `tools/gen_eprom.py`,
`tools/mcp.py`, `tools/boardflash.py`. The implementation's reports stay in the Makefile's output folder `S1_OUT` (none
committed).

The full top level adds the sound blocks beside `u_d550` (their ports on `d550_wrap`'s `la32_*`, `cho_*`, `rv_*` are
there and open now), replaces the frame stand-in by the reverb core's `frame_sync`, `u_test` by the LA32 on the PCM
port, and the tie-offs of section 1 by the blocks.

## 3. Clocks, enables and reset

- **Clocks** (7.1, taken over unchanged from `hdl/hyperram/board/hyperram_board.vhd`): L5 (100 MHz, `IO_25_34`, not
  clock capable: `CLOCK_DEDICATED_ROUTE FALSE` on the IBUF's net) → MMCM 1 × 14.5 / 2 / 7.375 = 98.3051 MHz → BUFG →
  MMCM 2 (reset until MMCM 1 locks) × 9: / 9 at 0° = `clk`, / 9 at 285° = `clk270`, / 3 = `clk3x`, one BUFG each.
- **`rst`** (`stage1_clkgen`): MMCM 2's LOCKED through three flip-flops (asynchronous to `clk`), then one frame (3 072
  clocks), as 7.1 step 1; again for one frame from the boot block's done (7.1 step 3, the board's /RESET: input
  `restart`). **`rst_cfg`**: the first of them only; it resets the boot block (its FC09 / FC0A held through done), the
  HyperRAM controller and its I/O layer, the test block. `rst` resets everything else (`d550_wrap`, the CPU, the frame
  stand-in, the counters); memories have no reset.
- **`xtal_ce`**: + 125 mod 1024 per clock, high in the clock in which it carries; clock n behind `rst` belongs to crystal
  cycle floor(125 n / 1024). **Gaps: 303 of 8 clocks and 72 of 9 in every frame of 3 072 clocks** (375 enables), the
  first at clock 8, the last of frame k at clock 3 072 k + 3 071 (the last clock before crystal cycle 375 (k + 1)). The
  shortest gap, 8 clocks, is exactly the 8 the core's multicycle constraint assumes between two phase edges (its
  phases are whole crystal periods at fXX / 2 and fXX / 8: `vhdl78312/hdl/upd78312/README.md` 1.2, 4.4); the joined bench checks
  every gap and the count per frame (section 7).
- **`step_ce`**: high in clock n with n mod 24 = 23, so frame k starts at clock 3 072 k = crystal cycle 375 k (7.1 step 4).
- **The frame stand-in** (`stage1_core`): a 7-bit step counter on `step_ce` from 0 at `rst`, `frame_sync` in step 7F;
  the slot clock for the PCM generator is (step mod 4) · 24 + the clock in the step (the LA32's slot k = steps 4k ...
  4k + 3, 7.3.4).
- **The CPU's /RESET**: low through `rst` and N_RST = 16 crystal cycles behind it (7.1 step 3's generic, [O]); the CPU
  runs the boot ROM from the configuration's reset, which waits for the HyperRAM's ready itself (FC08, 7.4), and the
  mask ROM's reset vector from done's reset.

## 4. Memory

### 4.1 Block RAM

| Memory | Size | RAMB18 | 6.0.2's row |
|---|---|---|---|
| EPROM 2000-FFFF (`mem_eprom`) | 56 KiB | (section 8.2: a RAM, written in boot mode, all of it) | 28 |
| work RAM (`mem_work`) | 8 KiB | 4 (2 RAMB36) | 4 |
| the CPU's mask ROM (a RAM with its second port), micro-ROM, decode and class ROMs (`upd78312_core`) | | (section 8.2) | 4 + 4-7 |
| the boot ROM (`hdl/boot`) | 2 KiB | 1 RAMB18 | 1-2 |

### 4.2 The flash image of stage 1b (`build/boot/flash_s1.bin`, `hdl/boot/tools/mkflash.py`)

The directory with three images and the settings 02H (no half-sample offset: a value other than the default, so that
the host test sees FC09 come through): the mask ROM (the D-550's image, outside the repository); the EPROM =
`build/boot/s1_eprom.bin` (`tools/s1images.py`: the unmodified `remon.bin`, whose 0000-1FFF holds only the assembler's
fill 00H (checked), with the test pattern **fpat** of the HyperRAM addresses 110000-111FFF in that range); PCM A =
`build/boot/s1_pcma.bin` (8 KiB of fpat for 040000-041FFF: the LA32's PCM A, 4 096 words, 8 rows of 512 words, the PCM
generator's test region). fpat at byte address b, word w = b / 2: the even byte (A) = w(7:0) xor A5H, the odd byte (B) =
w(15:8) + w(7:0) + 3CH (mod 256). The boot loads 80 KiB and reads them back. The tone RAM and card regions are not
loaded: the host test writes before it reads.

## 5. Pins

| Signal | Port | Ball | Note |
|---|---|---|---|
| 100 MHz oscillator | `clk_100m` | L5 | |
| MIDI IN (RxD) | `uart_rxd` | E11 (J2-1) | pull-up on, two flip-flops (`vhla_synth_pads`) |
| MIDI OUT (TxD) | `uart_txd` | C10 (J2-2) | the serial unit's pin register (idle high) |
| LCD RS, E | `lcd_rs`, `lcd_e` | A2, C4 (J1-1, J1-2) | `d550_ga`'s registers |
| LCD DB0-DB7 | `lcd_db[0..7]` | D4, A3, B2, C1, D2, F1, F3, F4 | |
| LED D14 (red) | `led1` | D14 | boot mode: the boot ROM's (FC06 bit 0: `hdl/boot/README.md` 5); then the heartbeat: 0.68 s on, 0.68 s off (the clock runs) |
| LED C14 (green) | `led2` | C14 | boot mode: the boot ROM's (FC06 bit 1); then on = the HyperRAM ready, the boot done, no error of the controller or the PCM generator since the last clear (FD03) |
| the flash's S#, DQ0, DQ1 | `spi_cs_n`, `spi_mosi`, `spi_miso` | C11, B11, B12 | `hdl/boot/README.md` 2; CCLK (A8) through STARTUPE2 |
| HyperRAM | `hr_*` | N1, P2, P3, P4, P11, P12, N4, P10, P5, N10, N11, P13 | as `hdl/hyperram/board/board.xdc` |

The pins and their properties are `hdl/hyperram/board/board.xdc` (read unchanged: the port names are kept) and
`base.xdc` (the LCD pins). Unused pins: no pull (`BITSTREAM.CONFIG.UNUSEDPIN Pullnone`).
The board LEDs show stage 1's state instead of P0.0-P0.2: those LEDs have no pins yet, and the monitor never lights
them.

## 6. The test block and its registers (`rtl/stage1_test.vhd`)

Stage 1 only, outside `d550_bus` (the full top level has none of it). The PCM traffic generator drives the unit's PCM
port as the LA32 does (7.3.2, 7.8): in every slot of 96 clocks two word requests, at slot clocks 6 and 8; **mode 1 (on)**:
the second word the first + 1 (the adapter makes one two-word read) in 7 slots of 8, a word 155H further in the eighth
(two single reads), and every 64th pair starting at a row's last word (split by the adapter); **mode 2 (worst case)**:
every pair two single reads; mode 0: none. The first word walks the 4 096-word test region by 37 words a slot. Each
answer is checked: the data against fpat, the order, the deadlines (word 1 within 74 clocks of its request, word 2 within
73), and the largest latencies are kept.

| Address | R / W | Content |
|---|---|---|
| FD00, FD01 | R | 53H, 31H ("S1"); a read of FD00 takes the snapshot that FD02-FD1F show (a multi-byte counter read whole) |
| FD02 | R / W | traffic mode (taken at a slot's start; no request before the boot is done) |
| FD03 | W | 01H clears the counters and the sticky flags |
| FD04 | R | bit 0 HyperRAM ready, 1 boot done, 2 the controller's `err`, 3 PCM data error, 4 PCM deadline miss, 5 PCM order error (an answer nobody asked for, none within 200 clocks, a third open request), 6 traffic on |
| FD05 | R / W | the test's card register: bit 0 mounted, bit 1 writable (a write loads `d550_card`) |
| FD06, FD07 | R | the largest PCM latency of word 1, word 2 (clocks, request to answer) |
| FD08-FD0A | R | pairs answered (24 bits, low byte first) |
| FD0B, FD0C, FD0D | R | PCM data errors, deadline misses, order errors (saturating) |
| FD0E, FD0F | R | CR0 as the controller read it back |
| FD10-FD19 | R | the CPU's HyperRAM reads by wait states 0, 1, 2, 3, 4 or more (16 bits each): a wait counted as an S edge with `bus_wait` and `bus_rd` high (the core's decision edge at m = 0) |
| FD1A, FD1B | R | the CPU's HyperRAM writes |
| FD1C | R | the CPU's largest answer time (request to `hy_valid`, clocks) |
| FD1E, FD1F | R | ID0 as the controller read it |
| FD20-FD22 | R | the boot's time: frames (3 072 clocks) from the configuration's reset to done (24 bits) |
| FD23, FD24, FD25 | R | the boot block's card register (FC0A), settings (FC09) and boot ROM state (FC06 bits 7-4) as they stand now (live, not a copy taken at done: a register cleared or changed after done shows) |
| FD26, FD27 | R | 42H ('B'), 01H |

## 7. The joined simulation

Checks: no level-2 line; level 3: `docs/checks.md`.

### 7.1 The bench (`tb/tb_stage1.vhd`)

`stage1_clkgen` + `vhla_synth_pads` + `stage1_core` (everything of `stage1_top` but the vendor primitives) on
`hdl/hyperram/tb/hyperram_pins` (the I/O layer's behavioural stand-in) and `hdl/hyperram/tb/hyperram_dev` (the device
model from the data sheet: tCKD 1-7 ns per transaction, the narrowest valid window TX_PRE = 1.58 ns, a row stall of 2
clocks, every protocol check armed), at the real clock (10.172 527 ns) and the real crystal enable; the configuration
flash's model (`hdl/boot/tb/n25q_model`, its protocol checks armed) with the flash image `build/boot/flash_s1.bin`
behind the STARTUPE2 stand-in (`hdl/boot/tb/startupe2_cclk`): the boot loads the unmodified monitor (`hdl/boot`). **Back end: `ghdl-gcc` (-O2)**: the bench reads the core through a debug record (`vhla_synth_pkg`), not
through VHDL-2008 external names, so the compiled simulator runs it (the core's own benches need mcode for their
external names: `vhdl78312/hdl/upd78312/README.md` workaround 11). The phase monitor of the core's gates is not in this bench
(it needs external names); the core's gates run it.

**The host is the board's judge**: `tools/stage1test.py --sim` starts the bench and speaks to it on stdin / stdout
(the bench's header has the line protocol): the bytes go out on RxD at 31 250 baud in simulated time, the bytes from
TxD come back with their time; the simulation stands still while the host waits for a line. The same program with
`--port` tests the board (section 9). The bench's own monitors come back as `SUM` lines, which the host judges too:

- the crystal enable: every gap 8 or 9 clocks, 375 enables in every 3 072-clock frame;
- the LCD pins against the HD44780U at VCC 2.7-4.5 V as `hdl/boardtest/README.md` took them (PWEH 450 ns, tcycE
  1 000 ns, tAS 60 ns, tDSW 195 ns, tAH 20 ns, tH 10 ns), an instruction or a data write at least 53 µs behind the one
  before (37 µs at 270 kHz, 53 µs at the slowest 190 kHz), Clear display / Return home 2.16 ms; a model of the DDRAM
  (the two lines are compared with what the host wrote);
- every HyperRAM read of the CPU: its wait states counted from the cycle's length in states (independent of the test
  block's counter: both histograms must agree), the byte answered before the core took it, the least distance from the
  answer to the take;
- INT2's falls at the gate array and at the CPU's P2.2; the device model's violations; PCM requests and answers.
- the boot (`SUM BOOT`, `hdl/boot/README.md` 6): done's time, the state, every byte the boot wrote (the mask ROM's
  second port, `mem_eprom`, the HyperRAM through the window) against the image files, a fetch outside the boot ROM in
  boot mode, the flash model's violations, the shortest SCK period; the host's `B` command runs to the boot's end and
  ends a run at once when a boot check fails.

### 7.2 What simulation keeps, what the board takes

Decided: **simulation keeps what only simulation sees; the test volume goes to the
board**, where the same host test runs in seconds. The joined simulation (`stage1test.py --sim`, ghdl-gcc) costs about
**2.9 s of wall time per simulated millisecond** (34 000 clocks a second; measured 2026-12-05); every monitor byte at
31 250 baud costs 0.32 ms of simulated time. **The boot and the monitor's own start (0 - 458.7 ms and 248.8 ms,
measured 2026-12-05 on that build: 58 % of a run) cannot be cut** without changing the boot ROM, the flash image (the boot ROM accepts
only the whole 8 KiB mask ROM and 64 KiB EPROM) or the monitor; no bench skips any time (every simulated clock carries
design state: the CPU's loops, the refresh, the time base). A run is about an hour.

**Simulation** runs one access of each kind with every bench monitor armed: T_REL against the edge detector
(`tb/tb_trel.vhd`, section 10); the good boot to done with `SUM BOOT`; the hello 240 - 270 ms behind done; ping, the
boot and test registers, INT2 / F9BF / EXIC1 after the start; one HyperRAM run (`s1hyper`, 4 bytes, one loop: tone RAM
low / high, card low / high, the EPROM's low 8 KiB with /EA low, the card status byte; traffic worst case, card
writable); one `poke` (odd parity); 16 bytes each of the EPROM (2000H, 7FF0H, the bank-4 window) and of the work RAM;
one LCD send (its report on P2.2 and F9BF, INTE1's edge into EXIF1 and none on the release); the mask ROM's first and
last 16 bytes. **Only simulation** sees: the crystal enable's gaps, the LCD pins' timing (PWEH, tcycE, tAS, tDSW, tAH,
tH, the execution times) and the DDRAM, the HyperRAM device model's protocol, the wait states counted from the cycle's
length against the test block's, a byte taken before its answer, INT2 at the gate array against P2.2, the PCM deadline
in clocks as the bench counts it.

**The board** takes the volume: the HyperRAM windows with the card unmounted, writable with the traffic on and off,
read only (200 bytes, 8 loops, every mode, a soak of random modes); the arbiter's order (a CPU read behind two PCM
reads, answer > 35 clocks: needs the volume); the even-parity `poke` (the resend); 1 KiB of the EPROM and the work
RAM's three areas; both LCD lines (read by eye); the whole 8 KiB mask ROM with its CRC32; four of the six
failure boots; the instruction tests against the chip.

**The phase monitor is not in this bench** (`vhdl78312/hdl/upd78312`'s monitor uses VHDL-2008 external names, which the ghdl-gcc
back end cannot run: `vhdl78312/hdl/upd78312/README.md` workaround 11): the core's register phases are checked in the CPU's gates and on the
joined chip running the unmodified monitor (`check-hdl-cpu-remon`), not in the joined design.

### 7.3 Planted faults (the generic `FAULT`)

`stage1_core`'s and `stage1_clkgen`'s generic `FAULT` plants one fault (their headers list the values;
`stage1test.py --sim --fault N` runs one in simulation). No target runs them (recurring plant runs are retired:
`docs/checks.md`).

| Fault | Kind | Expected to fail |
|---|---|---|
| 1 | bus contract: `bus_wait` tied low at the CPU | on the board the worst-case traffic run counts data mismatches; in simulation the boot's read back of the HyperRAM fails instead (failure 8): the device model answers at its slowest clock-to-data, the real chip faster, so the boot's reads need no wait on the board [O: not followed further] |
| 2 | arbitration: the CPU before the PCM | board: no CPU read waited behind two transactions (needs the volume) |
| 3 | clocking: the crystal enable one clock early once a frame | the crystal-enable monitor: a gap of 7 |
| 4 | pin timing: the LCD's E cut to 20 clocks | the LCD monitor: E below PWEH 450 ns (the boot ROM's LCD init) |
| 5 | board strap: /EA tied low | board: no hello behind done (the reset vector from the EPROM's low 8 KiB test pattern) |
| 6 | board strap: /EA tied high | the fetch watch: the empty internal ROM runs in boot mode |
| 7 | interrupt wiring: INT2 not wired (P2.2 high) | INT2 falls at the gate array, none at P2.2 |
| 8, 9, 11, 13, 16 | the boot path's | `hdl/boot/README.md` 7 |

A fault counts as caught only by its own diagnostic; a simulation that ends or another monitor alone is inconclusive.
Plant 5 needs a boot without a failure report and the good design answering a ping before and after it, so that "no
reply" alone is never the evidence.

## 8. Implementation (`make stage1-build`)

### 8.1 Constraints

- `hdl/hyperram/board/board.xdc`, read unchanged (the oscillator, the UART pins = MIDI, the LEDs, the HyperRAM's balls,
  its output timing ±1.0 ns around CK's edges, CS#, the inputs on a virtual clock asynchronous to the design, the
  clock groups; `Pullnone` on unused pins); `base.xdc`: the LCD pins (false path:
  microseconds against 10 ns). `build.tcl` takes over the board design's `CLOCK_DEDICATED_ROUTE FALSE` on the
  oscillator's net, its HyperBus output report and its input-skew measurement with the 0.40 ns bound unchanged.
- **The core's one constraint**: `hdl/vhla_synth/tools/mcp.py` imports `vhdl78312/hdl/upd78312/tools/mcpgen.py` unchanged and writes its
  `--top mcu` set (the core, the serial interface, the ports: 148 registers of `phases.txt` at H or S, 854 cells) for
  this design's instance path `u_core/u_cpu`; 8 / 7 clocks between them. The shortest enable gap is 8 clocks (section 3).
- **The held input `din_q`** is `d550_bus`'s (`hdl/d550/README.md` 1.2 item 2; stage 1a had it in `stage1_core`): it
  loads at every S while `bus_rd` is high, and the constraint gives it the chip synthesis' r_d rule (8 / 7 to the set,
  `hdl/vhla_synth/tools/mcp.py`). Without it a first build of stage 1a failed by 6.2 ns on 367 endpoints (the EPROM's block RAM
  through `bus_din` into the instruction latch's enable).
- **The flash's pins and STARTUPE2's clock**: `base.xdc`, `hdl/boot/README.md` 2 (each leg bounded by a maximum
  delay; the pad-to-CCLK delay has no timing arc).
- The three clocks of MMCM 2 are timed against each other (one MMCM), the oscillator's and the HyperRAM inputs' clock
  groups are board.xdc's.

### 8.2 Results (Vivado 2026.1, `xc7s25ftgb196-1`, two threads, about 6 minutes)

`make stage1-build` keeps its reports in `S1_OUT` only. The figures below are the run of 2026-12-05
(the build of stage 1 on `upd78312_chip`). **Timing met: 0 failing endpoints.** Worst setup slack
**+0.351 ns** (the HyperBus outputs, clk270 → CK, as in the board test), worst hold **+0.073 ns**; inside `clk`: setup
**+2.481 ns**, hold +0.073 ns; clk → clk270 +2.943 / +2.069 ns; the core's multicycle set +48.391 ns (1 279 cells: the
chip's set, the timer side's units included). HyperBus outputs beyond tIS / tIH: +0.351 / +0.410 ns; the inputs'
sampling skew 0.024 ns (bound 0.40). **The flash's legs** (the maximum delays of
`base.xdc`, `hdl/boot/README.md` 2): the SCK register to USRCCLKO 1.810 ns of 6 (+4.190); DQ0 to its pad 6.196 of 10
(+3.804); S# 5.817 of 10 (+4.183); DQ1 from its pad 3.956 of 8 (+4.073). Bitstream `stage1_top.bit` in `S1_OUT`
(1.24 MB, outside git); stage 1a's and stage 1b's beside it as `stage1_top_1a.bit`, `stage1_top_1b.bit`.

**docs/system.md 8.2 (a)**: the path from the core's address register CA through `bus_a` and `d550_bus`'s decode into
`wt_q`, `hq`, `hw`, `ha`, `hd`: one clock, **setup slack +2.812 ns**, hold +0.316 ns. The
wait's second path `wt_q` → the core's `cs`: +7.036 ns.

**`boot_q` into the core's /EA**: a first build failed by 1.99 ns on the path from the boot block's `boot_q` through
`d550_bus`'s /EA into the core (18 levels to the sequencer's ROMs): a single-cycle register into the core's
multicycle set. It is the chip synthesis' EA strap (`r_e`, held): it changes once, at done, with the core in /RESET
behind it; `hdl/vhla_synth/tools/mcp.py` gives it that rule (8 / 7).

**check_timing**: no_clock 0, constant_clock 0, pulse_width_clock 0,
**unconstrained_internal_endpoints 0**, multiple_clock 0, generated_clocks 0, loops 0, latch_loops 0. Not zero, each by
design: no_input_delay 1 (`uart_rxd`: a false path, asynchronous, two flip-flops); no_output_delay 15 (14 ports with a
false path: `hr_rst_n`, the LCD's ten, `led1`, `led2`, `uart_txd`; and `hr_ck`, the forwarded clock itself; `spi_cs_n`
and `spi_mosi` are bounded by their maximum delays); partial_input_delay 1 (`spi_miso`: a maximum delay from the pad,
no minimum: its hold is the bit's 40 ns at the flash, `hdl/boot/README.md` 2); partial_output_delay 1 (`hr_cs_n`:
board.xdc constrains its fall against CK's rise and its rise against CK's fall only, as the device needs).

**Utilisation** (the hierarchy kept):

| Block | LUT | FF | RAMB36 / RAMB18 | 6.0.3's / 6.0.2's budget |
|---|---|---|---|---|
| `upd78312_chip` (mcu 2 424 with the core 2 034; timer 354, count 786, extint and tbase the rest) | 3 624 (56 LUT RAM) | 1 214 | 4 / 3 (the mask ROM's two lanes 2 RAMB36) | 2 500-4 500 LUT, 1 000-1 800 FF; mask ROM 4 + micro-ROM 4-7 RAMB18: 11 |
| `d550_wrap` (bus, gate array with the key reader) | 269 (24 LUT RAM) | 212 | 0 | bus 80-200 / 30-80; ga + card 200-450 / 150-300 |
| `boot` (`hdl/boot`: devices, SPI master, CRC32, boot ROM) | 125 | 96 | 0 / 1 | boot ROM 1-2 RAMB18 |
| `hyperram` | 411 | 389 | 0 | 300-700 / 200-450 |
| `mem_eprom`, `mem_work` (in `stage1_core`'s own row) | — | — | 14 + 2 | EPROM 28 RAMB18, work RAM 4 |
| `stage1_test` (stage 1 only) | 351 | 547 | 0 | — |
| **total** | **4 861 of 14 600 (33.3 %)** | **2 545 of 29 200 (8.7 %)** | **20 / 4 = 44 RAMB18 of 90** | |

The EPROM is a RAM now (loaded by the boot) and takes the full 14 RAMB36 (28 RAMB18) of 6.0.2's row; stage 1a's ROM
took 12 (the monitor's constant bits trimmed). The block RAMs against 6.0.2's sum: certain 4 + 28 + 4 = 36, the
micro-ROM 3 RAMB18 + 2 RAMB36 (7 RAMB18), the boot ROM 1: 44.

### 8.3 No Roland code in the bitstream (`hdl/boot/tools/romcheck.py`, run by `make stage1-build`)

The build fails on a finding (its output: `S1_OUT`'s `romcheck.txt`). In the run of 2026-12-05, of the 24
block RAM cells, **6 have a non-zero INIT and all are ours**: the boot ROM
(`u_boot/rom_q_reg`) and the CPU core's own tables (`seq/aq`, `clw`, `dq`, `frm_r`, `uwv`: the micro-ROM, the decode
and class ROMs, the former's table, generated from the core's documents); the mask ROM's lanes (`core/mrom_e`,
`mrom_o`), the EPROM's 14 cells and the work RAM's 2 are all zero. 311 probes of 16 bytes of the mask ROM, the stage-1b
EPROM image and `remon.bin` (byte runs and their even and odd bytes) occur in no cell's INIT data, and 103 runs of 32
bytes of them occur in the bit file neither as bytes nor bit-reversed. **The netlist check is the proof**: the same
build with `MROM_INIT` = 1 (the mask ROM's image in the bitstream) made romcheck FAIL with 4 findings (the mask ROM's lanes `mrom_e`,
`mrom_o` hold a non-zero INIT that is not ours, the mask ROM's even / odd bytes), while the bit file search alone found
nothing in either build (the block RAM frames interleave the bits).

## 9. The host test, and the board

`tools/stage1test.py` is the one judge for the joined simulation (`--sim`, section 7) and the board (`--port`); its
docstring is the specification. The design is loaded into RAM by `make stage1-load` (`hdl/boardtest/tools/load.tcl`,
xsdb) or booted from the configuration flash (`make boot-flash-images`, then `boot-flash-full`: ask the board's owner
first). `make stage1-board` (`tools/board.py gate`; run with the board attached) reboots
from the flash and runs the host test with a soak, the instruction tests through the monitor against the chip
(`vhdl78312/fw/itest/triage.py gate`, `exceptions.txt`) and the four failure boots (`board.py failboots`), then writes
`flash_data` back and verifies it.

The board run takes the long forms: the whole mask ROM (8 KiB) with its CRC32 against `9564903f` (fw/remon's
README; `remon.MAME_022_CRC`), 1 KiB of the EPROM, 255 work RAM bytes, 200 bytes per HyperRAM window and 8 loops per
run, `--soak N` more runs with random modes.

**What you should see after the load**:
- LED D14 (red) blinks: 0.68 s on, 0.68 s off.
- LED C14 (green) on within milliseconds (the HyperRAM's 150 µs, CR0, the 3.3 ms preload) and stays on while the
  PCM traffic runs without an error; off if the controller or the PCM check reports one (until FD03 clears the flags).
- The LCD, 0.2 s after the load (the monitor's own wait and init): line 1 `78312 remote monitor v3` (images built before the banner changed: `D-550 remote monitor v3`), line 2
  `MIDI F0 7D 4D ...`.
- After `stage1test.py --port`: line 1 `D-550 FPGA stage 1: remon on CPU+GA+HRAM`, line 2
  `stage1test so far: NN checks, 0 failed` (the checks before the LCD's own; the host prints the final verdict).

## 10. The obligations of `docs/system.md` 8.2 (and the blocks' "owed by the top-level session")

| Obligation | Where it is owed | State | Evidence or reason |
|---|---|---|---|
| (a) CA → `bus_a` → `d550_bus`'s decode → `wt_q` (and `hq` / `ha`) timed and met in the joined design | 8.2 (a), 7.8; `vhdl78312/hdl/upd78312/README.md` 6; `hdl/d550/README.md` 6 | **done** | setup +2.812 ns, hold +0.316 ns (section 8.2) |
| (b) the core and `d550_bus` simulated joined at the D-550's real phase lengths | 8.2 (b); both READMEs | **done for what the monitor makes**: fetches and data reads from the EPROM block RAM (2000-7FFF and the bank window), the work RAM, writes, the gate array's ports (LCD buffer, F87F, F9BF, F800-F804), the card's status byte, HyperRAM reads with 0-2 waits and buffered writes in three windows, /EA switched at run time, the bank bits — at 8.192 clocks per crystal period with the real crystal enable | the joined bench, 7.2. **Handed on**: `hdl/d550`'s gate 1 at the real lengths (its five firmware coverage runs against the emulator's board log: the key matrix, the chorus and LA32 addresses, 36 million accesses) belongs to 8.2's lockstep of the full top level: it needs the firmware, which stage 1 does not run |
| the pins' synchronisers (RxD and the board's other inputs: two flip-flops) | `vhdl78312/hdl/upd78312/README.md` 6, 11 | **done** for RxD (`vhla_synth_pads`); the timer side's pins (INTE0 - 2, CI / CTRL / CLR) are constants or `d550_ga`'s register on `clk` in stage 1: none owed; the key returns and the LA32's /INT have no pins yet: handed on | |
| `T_REL` against the CPU's INTE edge detector | 9.5 workaround 3; `hdl/d550/README.md` 1.2 item 6 | **done** | `tb/tb_trel.vhd` (judged by `tools/trelcheck.py`): INTE1 held low, released for W crystal periods at every phase of the state, then low again; the edge detector (`upd78312_extint`: two samples at H, the level filter at S) makes a new EXIF1 for every offset from **W = 16 at fXX / 8 and W = 4 at fXX / 2** (two states); `T_REL` = 24 leaves **8 crystal periods (0.67 µs) of margin**, kept (not lowered to 16). In the joined design every INT2 fall of the monitor's run reaches P2.2 and sets EXIF1 (section 7.2) |
| the 74HC165's pad and board delays from the top level's I/O report | `hdl/d550/README.md` workaround 6 | **handed on** | no key pins in stage 1 |
| the CPU's /RESET for `N_RST` crystal cycles at boot's end | 7.1 step 3 | **done** (stage 1b) | N_RST = 16 crystal cycles behind the done pulse's frame (section 3) |

## 11. Differences with `docs/system.md` and other blocks (not edited there)

1. **Settled**: the read data's hold register is `d550_bus`'s, and
   the read-to-clear race it showed (a report set between the CPU's take and the read strobe cleared unseen) is fixed
   in `d550_ga` (`hdl/d550/README.md` 1.2).
2. **7.2 and 7.3.2 name `upd78312_wrap` with "mask ROM write port: boot mode only"** (`docs/system.md` lines 739, 827):
   as built the chip is `upd78312_chip` (`upd78312_mcu` before); the port exists (`vhdl78312/hdl/upd78312/README.md` 1.7), with a read side
   7.3.2 does not name.
3. (Resolved: `upd78312_chip` has `an0` - `an3`, `ad_start`, `ad_busy` as 7.3.2's row has them,
   `vhdl78312/hdl/upd78312/README.md` 17.)
4. **The card register's boot device is FC0A** (bit 1 mounted, bit 0 writable; `hdl/boot/README.md` 3), not in 7.4's
   table (lines 892-901).
5. **7.3.2's bus types**: the core's `bus_a`, `bus_dout`, `bus_din` are `unsigned`, `d550_bus`'s `bus_dout`,
   `bus_din` `std_logic_vector` (conversions in `stage1_core`).
6. **`vhdl78312/fw/remon/README.md`**: "Free memory: work RAM C000-CFFF" (line 57) is not true since version 3: the RAM jump
   tables are at CF00-CFBF (`remon.asm` RAMVEC, RAMCT); and the LCD shows "D-550 remote monitor v2" (line 93) where
   the image says v3.
7. **`vhdl78312/hdl/upd78312/tools/mcpgen.py`** has its instance prefixes fixed to `dut/`; stage 1 uses it by import with its own
   prefix (`hdl/vhla_synth/tools/mcp.py`), no change to the tool. A `--prefix` option would serve the full top level.
8. **6.0.2's EPROM row (28 RAMB18)** holds for the firmware's image; the monitor's takes 24 (constant bits trimmed),
   and a 56 KiB array indexed as one 16-bit address takes 32 (section 8.2).
9. **7.8's three-wait case does not occur with the writer idle**: the joined design measured 0, 1, 2 (simulation and
   board, the runs of 2026-12-04 / 05; the board's counts are in `docs/system.md` 7.8).
   7.8 and `vhdl78312/hdl/upd78312/README.md` 4.5 stay right as bounds (3 waits at the most); the case needs the writer's read or
   another transaction in progress besides the PCM's.
10. **6.0.3 counts one MMCM** for "clock, reset, pad synchronisers" (line 499): the decided cascade has two
    (7.1), and 4 BUFG.

## 12. Workarounds in force

1. **The flash image's EPROM and PCM A are test images** (section 4.2): the monitor with the test pattern in its unused
   0000-1FFF, 8 KiB of the pattern as PCM A. Removes it: the firmware and the PCM ROMs in the flash image (the full top
   level).
2. **The test register FD05 loads the card register** besides the boot devices' FC0A (the host test's card cases).
3. **Tie-offs of blocks not built** (section 1): the LA32 reads FFH and its /INT is high; the chorus reads 7FH; the
   reverb word port goes nowhere; the frame comes from a stand-in of the reverb core's step counter. Removes them: the
   sound blocks in the full top level.
4. **The HyperRAM windows are tested by a loaded routine** (`tools/s1hyper.asm`), because the monitor refuses the
   bank window. Not a workaround of a tool: the monitor is unmodified on purpose.
5. **The joined simulation runs the minimal set** (section 7.2): one access of each
   kind; the volume is the board's. Not a weakened check: each kind of check runs in simulation or on the board (7.2).
6. **The bench's LCD limits are the 2.7-4.5 V column** (as `hdl/boardtest`), stricter than the 5 V module needs.
7. **The phase monitor is not in the joined bench** (section 7.2: external names on ghdl-gcc); the core's gates and
   `check-hdl-cpu-remon` run it.

No other: no check weakened (the arbiter-order check and the even-parity `poke` run on the board only, 7.2), no constant tuned to pass (the PCM bounds 37 / 50 and the CPU's 63 are `hdl/hyperram/README.md` 3.6's; the
boot's bound in the host test is 500 ms for the 458.7 ms measured since stage 1b: the 400 ms of stage 1a had never run
on 1b), no tool problem stepped around (`mcpgen.py`'s cell pattern fixed for record fields, `vhdl78312/hdl/upd78312`'s),
`hdl/hyperram` RTL unchanged.

## 13. What the full top level adds

The LA32 on the PCM port (in place of `stage1_test`'s generator) and its CPU port and /INT (built: `hdl/vhla_synth`); the chorus and the reverb
cores on `d550_wrap`'s ports, the reverb's `frame_sync` in place of the stand-in; the firmware and the PCM ROMs in the
flash image; `nvwriter` on the writer port; `audio_out`; the key pins and the
74HC165's timing; the LED pins for P0.0-P0.2; the board-level lockstep against the emulator (8.2), which also takes `hdl/d550`'s gate 1 at the real phase
lengths.

## 14. History

The working record is not published; it is not needed to work on the block.
