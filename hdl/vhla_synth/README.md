<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `hdl/vhla_synth`: the full design's top level (the D-550's firmware runs on the design)

This file describes the current state.

**Names.** This was `hdl/stage5`, the last of five build stages, with `stage5_top.bit` and the targets `stage5-...`,
before it became the project's result. Builds up to 55323aad carry that name; the logic did not change with it. The files
and variables that start with `s5` / `S5_` keep their short prefix.

The full design is the whole instrument (the CPU, `d550_bus`, `d550_ga` with the LCD, the HyperRAM controller, the chain LA32 →
reverb → chorus → `audio_out` → I2S on J2) with **the D-550's own firmware as the program**: the flash data carries the
EPROM v1.02 image, the mask ROM, both PCM ROMs and the slot store (the tone RAM and the 64 cards: records,
`hdl/boot/README.md` 3); the **flash CPU** (`hdl/flash_cpu`, `docs/system.md` 7.4.2; in `vhla_synth_core` as `u_fcpu`)
loads them through the `fc_*` signals while the boot ROM shows its progress, then the boot ROM starts
the firmware; the instrument plays from MIDI IN (J2-1). The key matrix (five scan lines, eight return lines),
the three LEDs, the power-fail input and the volume pot's input are on pins (`docs/system.md` 7.4.3, 3.2, 7.4.2, 9.3
row 16; the carrier does not exist: no carrier reads "no key", the power good and full volume). A debug port (test
only, `make bitfile DEBUG=1`; a release has none) streams the design's own writes to the sound chips, the tone RAM, the LCD and P0, the MIDI bytes and the chain's
running CRC32 on one pin (J9-5, ball A5). The judge (section 6) compares a session of MIDI messages with the emulator
where that is exact and the sound with the chain's reference fed with the design's own writes.

Checks: `docs/checks.md`, level-2 line `synth` (the LA32's /INT into the CPU, 7.4: line `int`); level 1 is
`make bitfile` and, on the build with the debug port, the board gate (9).

## 1. What the firmware finds in the design

The firmware's first seconds in the emulator listed against the design before it ran there (what it touches: built / tied off / missing;
nothing was missing, the tone RAM image and the key / LED pins were added), and three emulator runs of one input with
one note-on by hand, which decided what "equal to the emulator" means here (6.4).

### 1.1 What the firmware uses of the design, and what it finds

| Part | The full design | The firmware |
|---|---|---|
| the CPU's A/D converter | built (`vhdl78312/hdl/upd78312/README.md` 17); `vhla_synth_core` ties AN1 = AN2 = 99H, AN0 = AN3 = 00H, every busy '0' (`D550_AN0` - `D550_AN3`, `D550_BUSY`; `docs/system.md` 3.4) | the battery check reads ADCR (283.6 ms, every patch change): 99H ≥ 84H, no message; the emulator runs `s5ref.py` compares against take the same values (`--an 1=0x99 --an 2=0x99`) |
| PWM, macro service, the watchdog | PWM and macro service not built; the watchdog built | never used: the firmware writes no PWM, CPTM, WDM or MS register and no interrupt control value with the MS bit |
| the key matrix F93F | `d550_ga` on pins (5), the return lines pulled up and synchronised | reads FFH without a panel: no key, as the emulator without `--keys` (no gate presses a key) |
| the card C3:BFFF | `d550_card` with card 0 of the slot store mounted at every power-on (`mkflash.py` writes it as the empty writable card: all FFH, flags 01H); C3:BFFF reads FFH | "Illegal Card" if a card function is used (an unformatted card); the emulator `s5ref.py` compares against runs with the same card (`--card`, 32 KiB of FFH, writable) |
| the tone RAM | the HyperRAM at 100000H, loaded by the flash CPU from its record in the slot store; saved back by the flash CPU (`docs/system.md` 7.4.2) | the factory bank, the settings valid: the power-on shows the banner, then patch I-11 |
| INTE2, NMI, P1, P3 | INTE2 and NMI high, P1 / P3.6 read 1, P3.0-3 read 0, /CTS 0 | as the board |

## 2. The hierarchy as built

```
vhla_synth_top       the clocking and the vendor primitives (IBUF, MMCM 1, BUFG, MMCM 2, 3 BUFG,
                     hyperram_io as u_io, STARTUPE2 as u_su); LED D14 the boot's / a heartbeat, C14 the boot's / ok; the
                     key, LED, debug, power-fail and volume pins; generics BUILD_ID, DEBUG_PORT,
                     MROM_INIT / EP_INIT (false)
  vhla_synth_clkgen  (PARTS.md 3: rst, rst_snd, rst_cfg, xtal_ce, step_ce)
  vhla_synth_pads    (RxD's synchroniser)
  vhla_synth_core    (no vendor primitive)
    u_cpu            upd78312_chip; P2.1 the LA32's /INT, P2.2 INT2; P0.0-2 the LEDs
    u_d550           d550_wrap (hdl/d550): its key port to the pins; FD00-FD7F decode nothing (xt_sel = 0)
    u_snd            vhla_synth_snd (PARTS.md 2): the chain free (snd_ce = step_ce, the LA32's ce = 1)
    u_vol            vol_pot (hdl/vol_pot): the volume pot's duty cycle on J2-9 to audio_out's gain (full until its
                     first reading and with the pin open)
    u_au             vhla_synth_audio (PARTS.md 5) on clk: audio_out with the gain and the I2S pad registers
    u_rom, u_ram     mem_eprom, mem_work (rtl/vhla_synth_mem.vhd)
    u_boot           boot (hdl/boot): the boot ROM and the boot devices (rst_cfg)
    g_fcpu.u_fcpu    flash_cpu (hdl/flash_cpu; rst_cfg only): the flash's pins, the mask ROM's second port with its H,
                     mem_eprom's port B, the HyperRAM's third port, the command channel, the card / settings / hold /
                     reboot, the store strobes, the power-fail input pfail_n; generic FCPU (false: left out, the
                     firmware bench); its failure state blinks the MIDI LED (5)
    u_hr             hyperram (hdl/hyperram): PCM <- the LA32, CPU <- d550_bus, the third port <- the flash CPU
    g_dbg.u_dbg      vhla_synth_dbg: the debug port (TEST ONLY: generic DEBUG_PORT, the core's DBG_PORT)
```

Files: `rtl/vhla_synth_top.vhd`, `rtl/vhla_synth_core.vhd`, `rtl/vhla_synth_dbg.vhd`; `vhla_synth.xdc`; `build.tcl`; `tb/tb_s5dbg.vhd`
(the debug port's unit bench), `tb/tb_s5fw.vhd` and `tb/s5simboot.asm` (the firmware bench), `tb/tb_s5int.vhd` and
`tb/s5int.asm` (the /INT bench), `tb/tb_s5join.vhd`, `tb/s5join_fc.c` and `tb/s5join_main.asm` (the joined bench,
7.6); `tools/` (`s5join.py` and `build_join.sh` the joined bench, `s5cut.py`
the power-cut campaign's VM side and judge with `flash_stub.tcl` its self-test's Vivado stand-in and `testdata/`,
`s5cutpi.py` its Raspberry Pi side, `s5dbg.py` the records' decoder and the link's check, `s5unit.py`, `s5int.py`,
`s5fw.py` and `build_fw.sh` the benches' runners and judges, `s5ref.py` the shared judging part, `s5chain.cpp` the
chain's reference with mid-frame chorus writes, `s5board.py` the board gate and the play command (9.3), `s5song.py`
the song, `s5tone.txt` the tone RAM image's MIDI, `buildid.py`, `romcheck5.py`, `analyse.sh`). `make bitfile` writes its reports to
`build/hdl/vhla_synth/reports` (never committed; the paper keeps its extract of build c1b89c52's `util_hier6.rpt`). The parts below
`vhla_synth_core` (`rtl/vhla_synth_clkgen.vhd`, `_snd`, `_audio`, `_mem`, `_pads`, `_pkg`; `base.xdc`, `audio.xdc`;
`tools/gen_eprom.py`, `mcp.py`, `pcmimages.py`, `boardflash.py`) are in `PARTS.md`; `hdl/stage1` uses some of them. From stage 1
come only the failure images (`build/boot/flash_s1_*.bin`).

## 3. Clocks, enables, reset

`PARTS.md` 3 and 6, with `audio_out` on `clk` itself. Frame k starts at clock 3 072 k behind `rst`'s end = crystal cycle 375 k; the CPU leaves its
reset N_RST = 16 crystal cycles behind `rst`'s end (`hdl/boot/README.md` workaround 1). The chain runs free from frame 0
behind the boot's done pulse: the reverb's memory and the chorus's lines hold zero (configuration contents; the cores
were held in reset through the boot), the LA32's and the cores' registers their reset values; the chain's reference
starts from the same state (6.3). `audio_out`'s reset `rst or boot`, its mode from FC09 (the flash's settings byte).
The flash CPU is reset by `rst_cfg` only: done does not restart it.

## 4. Memory

### 4.1 Block RAM

Stage 4's instrument blocks (80 RAMB18: `docs/system.md` 6.0.2's sum) + the boot ROM's second RAMB18 (4 KiB with the
loader: `hdl/boot/README.md` 4) + the flash CPU's program RAM (12 KiB: 3 RAMB36 = 6 RAMB18) + the debug
port's FIFO (4 KiB: 2 RAMB18) = **89 of 90**; build c1b89c52 places 44.5 of 45 tiles.
Stage 4's two test buffers are gone.

### 4.2 The flash images

`build/boot/flash_s5.bin` (`make build/boot/flash_s5.bin`, `hdl/boot/tools/mkflash.py`): the directory (settings 00H:
48 kHz with the half-sample offset, `docs/system.md` 7.5's default), the stock mask ROM, **the EPROM v1.02**
(the D-550's own image, outside the repository; its 0000-1FFF to the HyperRAM at 110000H as 6.2 says), PCM A and B, the slot store's 65 records
(`hdl/boot/README.md` 3: **the tone RAM** from `build/boot/s5_tone.bin`, the 64 cards empty). The tone RAM image is the factory bank PN-D50-00
loaded one way from the panel in the emulator (`make build/boot/s5_tone.bin`: the coverage run `bulkload1`'s keys,
`tools/s5tone.txt`'s MIDI, `--nvram-out`; the rule checks that patch 1-1's name is at its place): 64 patches, the
settings the firmware wrote at power-on (valid). `make flash-images` writes into the Makefile's output folder `S5_OUT`:
`flash_data.bin` / `.mcs`, `flash_data_blank.mcs`, `flash_full.mcs` (`vhla_synth_top.bit` at 0 and the data). No Roland
byte is in the bitstream (8.3); the images and the tone RAM are flash data only.

## 5. Pins

MIDI on J2-1 / J2-2, the audio on J2-3 / -4 / -6 / -7, and these, read
from the module's schematic (`SCH-TE0890-01-25-1C.PDF`, Trenz Electronic's download for the module, outside the repository):
page 2 ("A-Headers": header pin → port), page 3 (banks 34 and 14: port → ball and function, rendered at 400 dpi, the
ball and net label on one row above each pin's line, the functions paired by order), confirmed against Vivado's
package data of the full design's builds (the pin report `make bitfile` writes; `dbg_tx` on A5 and `pfail_n` on K12 in
build 513e6f1b, the run of 2026-12-11):

| Signal | Port | Header pin | Ball | Function (schematic) | Bank |
|---|---|---|---|---|---|
| `key_s(0)` S0 | PORT_C2 | J1-13 | H3 | IO_L13N_T2_MRCC_34 | 34 |
| `key_s(1)` S1 | PORT_C3 | J1-14 | J3 | IO_L17N_T2_34 | 34 |
| `key_s(2)` S2 | PORT_D0 | J1-16 | K3 | IO_L16N_T2_34 | 34 |
| `key_s(3)` S3 | PORT_D1 | J1-17 | L2 | IO_L22N_T3_34 | 34 |
| `key_s(4)` S4 | PORT_D2 | J1-18 | M2 | IO_L19N_T3_VREF_34 | 34 |
| `key_r(0)` R0 (in, PULLUP) | PORT_A2 | J1-3 | D4 | IO_L7N_T1_34 | 34 |
| `key_r(1)` R1 (in, PULLUP) | PORT_A3 | J1-4 | A3 | IO_L2N_T0_34 | 34 |
| `key_r(2)` R2 (in, PULLUP) | PORT_B0 | J1-6 | B2 | IO_L5P_T0_34 | 34 |
| `key_r(3)` R3 (in, PULLUP) | PORT_B1 | J1-7 | C1 | IO_L11N_T1_SRCC_34 | 34 |
| `key_r(4)` R4 (in, PULLUP) | PORT_B2 | J1-8 | D2 | IO_L10N_T1_34 | 34 |
| `key_r(5)` R5 (in, PULLUP) | PORT_B3 | J1-9 | F1 | IO_L9N_T1_DQS_34 | 34 |
| `key_r(6)` R6 (in, PULLUP) | PORT_C0 | J1-11 | F3 | IO_L8P_T1_34 | 34 |
| `key_r(7)` R7 (in, PULLUP) | PORT_C1 | J1-12 | F4 | IO_L12N_T1_MRCC_34 | 34 |
| `lcd_rs` the LCD's RS | PORT_A0 | J1-1 | A2 | (`hdl/boardtest/README.md`) | 34 |
| `lcd_e` the LCD's E, the 74HCT595's RCLK | PORT_A1 | J1-2 | C4 | (`hdl/boardtest/README.md`) | 34 |
| `lcd_sck` the 74HCT595's SRCLK | PORT_E0 | J2-16 | J12 | IO_L17N_T2_D29_14 | 14 |
| `lcd_ser` the 74HCT595's SER | PORT_E1 | J2-17 | M14 | IO_L21N_T3_DQS_D22_14 | 14 |
| `led_chase` (P0.0) | PORT_G2 | J2-8 | F11 | IO_L12N_T1_MRCC_14 | 14 (an ordinary output; the pair's P pin G11 carries nothing of the design) |
| `led_mono` (P0.1) | PORT_F1 | J2-12 | J13 | IO_L18P_T2_D28_14 | 14 |
| `led_midi` (P0.2) | PORT_F2 | J2-13 | L12 | IO_L16P_T2_CSI_B_14 | 14 |
| `dbg_tx` (test only) | FTDI_2 (through 330 Ω, R15) | J9-5 | A5 | IO_L4N_T0_34 | 34 |
| `pfail_n` the power-fail input (in, PULLUP) | PORT_E2 | J2-18 | K12 | IO_L19N_T3_D25_VREF_14 | 14 |
| `vol_pot` the volume pot's duty cycle (in, PULLUP) | PORT_G3 | J2-9 | H12 | IO_L13N_T2_MRCC_14 | 14 |

The key matrix with the LCD's RS and E on J1, the LCD's shift register and the LEDs on J2, the debug
port on J9. Left free on the 2.54 mm outline: J2-11 PORT_F0 (H13, IO_L14P_T2_SRCC_14: the clock-capable P pin kept for
the audio oscillator, `docs/system.md` 6.0.4 (a)), J2-14 PORT_F3 (L14: DOUT_CSO_B, not for an input that something
might drive during configuration), J2-19 PORT_E3 (M12), J1-19 PORT_D3 (M4). **J2-18** carries the
flash CPU's power-fail input (`docs/system.md` 7.4.2 "The power-fail input"): LVCMOS33 with the pin's internal
pull-up, open = supply good; the carrier's supervisor pulls it low; synchronised and filtered (1 ms, starting "low"
after the configuration) inside `flash_cpu`. **J2-9** carries the carrier's volume pot (the MCP6561's duty cycle
on the carrier board): the pin's pull-up, open = full volume; synchronised and measured in `vol_pot` over whole periods
of at least 21 ms.
**The module's header J9** (the module's schematic, page 2 "A-Headers"; page 3 for the balls): drawn there as a
crossed-out placeholder "1 row 6 pin header", but **mounted on the module this design was built on**: J9-1 GND, J9-2 FTDI_0 (A13, IO_L4N_T0_D05_14), J9-3 +5 V (the board's 5 V rail),
J9-4 FTDI_1 (A12, IO_L4P_T0_D04_14), J9-5 FTDI_2 (A5, IO_L4N_T0_34), J9-6 FTDI_3 (B5, IO_L4P_T0_34); each FTDI net
through 330 Ω (R13-R16) to its ball. Bank 34's VCCO is on the 3.3 V net (page 3), so `dbg_tx` on A5 is LVCMOS33, 8 mA,
slow like the other outputs; the 330 Ω with a cable and an adapter input (about 100 pF) make RC = 33 ns against a bit of
1.09 µs (918.7 kbit/s): no concern. The outputs LVCMOS33, 8 mA, slow slew;
the return lines with the FPGA's pull-ups, so that an absent carrier reads FFH (no key); a high LED pin lights (the carrier's
transistor or a resistor and LED to ground: 3 mA at 1 kΩ). The carrier's
schematic (`hw/carrier/pins.md`) has the same pins; `docs/system.md` 6.0.4 (c) lists them.
No gate judges a key press.

**Wiring for the board gate** (besides the DAC board's, `PARTS.md` 7): a second 3.3 V USB-serial adapter, its RXD on J9-5, its GND on J9-1;
it is opened at 921 600 baud (`DBG_PORT`). J9-3 is the board's +5 V pin, so the adapter on J9 can feed the board through
the one header. **The adapters on another machine**: `BOARD_PORT` and `DBG_PORT` take `ssh:HOST:/dev/...` (`tools/s5port.py`:
the port is opened on HOST, python3 with pyserial there, one ssh connection per port); the JTAG cable stays here. The
adapters passed through to a VM damage the debug stream (three captures in a row void, twice); on the
bench Pi the capture is whole. The two adapters are alike and their ttyUSB numbers swap: name them by
`/dev/serial/by-path`; the MIDI one is where the firmware answers a data request. **The power-cut bench** (measured 2026-12-11): a Raspberry Pi 3 Model B+ (Debian 13, lgpio, gpiod
2.2.0, pyserial 3.5) with the switch on GPIO 23, J2-18 on GPIO 24 and the 3.3 V sense on GPIO 25; both serial adapters
on the Pi; a 10 kOhm resistor in the MIDI adapter's TX line into J2-1 (without it the line held the 3.3 V rail at 1.2 V
with the 5 V off); the 3.3 V falls below the Pi's threshold 0.42 ms after the switch's write and rises 0.23 ms after
switch-on. Optional: three LEDs with resistors on J2-8 / -12 / -13 to ground.

### 5.1 The LCD through the 74HCT595 (`rtl/vhla_synth_lcd.vhd`)

The gate array's LCD port (`d550_ga`: RS, D0-D7 and E, one byte per 62.5 µs) stays as it is; the debug port and the
joined benches read it there. `vhla_synth_lcd` between it and the pins (the full design's and stage 1's top level)
sends the byte through one 74HCT595 at the LCD. **The 595's RCLK is the LCD's own E line**, so four signals run to the
LCD: SER, SRCLK, RS, E.

E's rise at the input starts 12 slots of 64 clocks (0.65 µs):

| Slot | Time behind the start | What |
|---|---|---|
| 0 – 7 | 0 – 5.2 µs | D7 … D0 on SER, SRCLK high in each slot's second half: 0.33 µs set-up and hold; the first bit ends at QH = D7 |
| 8 | 5.2 µs | nothing moves |
| 9, 10 | 5.9 – 7.2 µs | E high (1.30 µs): its rise puts the byte on D0-D7, its fall makes the LCD take it |
| 11 | – 7.8 µs | nothing moves (the hold behind E's fall) |

What the parts need (TI's SN74HCT595 data sheet SCLS880A 6.6 / 6.7, 4.5 V, −40 … 125 °C; the HD44780U's write cycle at
4.5 – 5.5 V):

| Figure | Needed | Given |
|---|---|---|
| SER before SRCLK↑ / behind it | 25 / 0 ns | 326 / 326 ns |
| SRCLK high, low | 20 ns | 326 ns |
| SRCLK↑ before RCLK↑ | 20 ns | 977 ns |
| D0-D7 before E's fall (tDSW), with the 595's 50 + 15 ns behind E's rise | 80 ns | 1.24 µs |
| E high (PWEH) | 230 ns | 1.30 µs |
| RS before E's rise (tAS), behind its fall (tAH) | 40 / 10 ns | > 5 µs / > 50 µs |

The LCD sees E 5.9 µs later than on the gate array's port; the report of a send's end does not move, and a byte still has
more than 50 µs in front of the next one (the controller needs 37 – 40 µs). The 595 powers up with an unknown byte: harmless, E is low until the first
one is shifted. The entity has no reset, so a restart of the design leaves no short pulse on E.

`make check-hdl-synth-lcd` (`tb/tb_lcd.vhd`; seconds): all 256 bytes with RS 0 and 1 through a model of the 595 into a
model of the LCD's write cycle, the figures above as assertions, most bytes 10 µs apart instead of 62.5. Its plants
(`check-hdl-synth-lcd-plants`): SER and SRCLK exchanged, E inverted, the bits reversed.

## 6. The debug port and the judge

### 6.1 Why a stream on its own pin

The monitor is gone, so the test registers of stages 1-4 have no reader. A
transmit-only stream on one pin needs no command, nothing in the instrument's path, and its encoder is judged end to end
in simulation; the MIDI adapter stays MIDI.

**Two builds.** `make bitfile` leaves the port out (J9-5 stays at the idle level; C14 shows the HyperRAM's state alone):
this is the bitstream a release carries. `make bitfile DEBUG=1` has it, in its own output folder
(`vhla_synth_debug` beside `vhla_synth`), with its own build identity. `DEBUG=1` also directs `board-load`,
`flash-images` and `flash-bit` to that build; `board-gate`, `board-failboots`, `board-song` and `check-s5board` always
use it. Both have their build identity as the bitstream's user ID (in the file's header and in the FPGA's USERCODE).

### 6.2 The records (`rtl/vhla_synth_dbg.vhd`'s header; `tools/s5dbg.py`)

8N1 at clk / 107 (918.7 kbit/s, 0.3 % below 921 600). A record: a header byte (bit 7 set: the type and 3 bits) and 7-bit
bytes; the time t = frame (24 bits: an EPOCH record carries bits 23-8 in front of any record whose upper bits differ from
the last EPOCH's) and the clock in the frame (12 bits). START (at every end of `rst`: the count, boot, FC09, the build
identity), LA32 (every CPU write to E000-E7FF: offset, byte), RVW (a reverb word presented to the core), CHO (every CPU
write to F000-F007), LCD (a byte on the LCD pins), P0 (bits 0-4 of the latch or the enables changed), NV (a CPU write into
the tone RAM or a writable card), MRX / MTX (a byte on RxD / TxD, at its stop bit's middle), BLK (every 1 024 frames: the
running CRC32 from frame 0 of the LA32's words, the reverb's outputs, the chorus's outputs (the record:
`PARTS.md` 4), and of the I2S slots at the pad registers with their count; and `crc_s`, the CRC32 of the
bytes the port put into its FIFO from the first byte of the START or BLK record before it up to its own first byte),
OVF (records lost), FILL (behind every BLK: the FIFO's fill high-water mark since the configuration, the RTL's own
figure). The time base checks the frame phase (a frame end outside fclk 3 071: perr, in every BLK). A 4 KiB FIFO
(`LOG2N` = 12) takes the bursts; the average is about 60 KB/s of 91.9 KB/s with the firmware at
rest (the LA32's PITCH words: about 9 700 writes a second).

**The FIFO's depth**: the power-on burst is the highest, 2 643 bytes at 0.213 s (reconstructed from a capture
recorded 2026-12-06, before the FILL record); a depth of N drops nothing below a fill of N - 30 (the longest record is 30 bytes).
`s5dbg.py fill FILE` prints the FILL mark, and the board gate (`s5board.py`) requires it at or below 4 066 (no record
can have been dropped for room).

**The link is checked, not trusted** (`s5dbg.py damage`): OVF says what the port dropped; what the adapter and the host
lost, added or changed is a decode error behind the run's START or a BLK whose `crc_s` differs from the bytes received
in its span. The board gate of 2026-12-06 had both kinds in its captures: an inserted
byte inside a record, one byte received as two, a cut that fell on record boundaries (it decodes without an error: only
the byte CRC sees it) and a lost EPOCH (256 frames of records misdated). A damaged capture is not the design's fault,
and nothing behind the damage can be judged: the reference needs every write (a lost PITCH write changes a partial's
phase for ever, unseen until the partial sounds). The judge (6.4, 9.1) fails the stream check, names the damage, judges
the blocks before it and marks the later checks "not judged". **A damaged capture is void, not a verdict**: the board
gate and the failure boots' power-on check repeat the session, at most three times together with the sessions void for
timing (6.4a), and print every attempt (`s5board.py` `judged_session`, `LINK_TRIES`); three damaged captures in a row
fail the run as "the design was not judged".

### 6.3 The chain's reference on the design's own writes (`tools/s5ref.py` 1, `tools/s5chain.cpp`): exact

From frame 0 of the firmware's run: every LA32 write into the scheduled reference (`build/la32sim --sched`) inside its
slot (slot = clock / 96) at the reference's clock equivalent to the core's clock it came in (`hdl/la32/tools/tbrun.py`
`collide_map`: the LA32's collision bench's mapping), each odd write together with the low byte the design's latch held;
the LA32's four words per frame, the reverb words (they act from the frame behind the one they were presented in) and the
chorus writes at their clock into `build/s5chain` (the blocks' models joined frame by frame, `PARTS.md` 4, and a chorus commit taken where the core
takes it: the first clock behind the commit with phase ≥ 6 in a step whose word does not fetch; its effect before the
next word: `hdl/mb87137/rtl/mb87137.vhd` `take`); the I2S slots from `audio_out`'s model on the DAC words in FC09's mode.
Each BLK's four CRC32 must equal the reference's. **It is exact by construction**: it does not depend on when the
firmware wrote, only on the design having done to its writes what the blocks' references do.

### 6.4 The emulator on the design's own input (`tools/s5ref.py` 2): what is exact, what only up to timing

The emulator (`build/d550emu`, cycle mode) runs **the EPROM image the board's flash holds** (`GATE_EPROM`, `s5board.py
--eprom`: the stock v1.02 by default; the patched firmware SI1's `build/si1/gen.asm/eprom.bin`, `fw/patches/README.md`
"Build", for a board that holds it) with the design's MIDI IN bytes at the crystal cycles the debug port saw them
(CPU-relative), the same tone RAM image (the flash data's `build/boot/s5_tone.bin`; with another `GATE_EPROM` the gate
makes it again on that image and runs only when the two are equal: SI1 makes the same 32 KiB), the A/D inputs at the
D-550's values (AN1 = AN2 = 99H, `--an`, as `vhla_synth_core` ties them). What the three runs of section 1 showed:

| Compared | How | Why |
|---|---|---|
| MIDI OUT bytes (the adapter from the first F0H, and TxD in the stream), our own exclusive messages (F0 7D ... F7) apart | exact | content, no timing |
| our messages: the answer to the session's HELLO (6.4a) | exact | content; SI1 answers HELLO in its own code, the stock firmware drops it |
| the tone RAM writes | exact, as a sequence | event-driven (equal even with a 3 x faster CPU) |
| the power-on: the chorus set-up's writes and the LCD's init bytes in the first 0.4 s | exact | before any input; interrupts off over most of it |
| the firmware bench (no input): the values each LA32 register took (without the time-sampled ones), the reverb words, chorus writes, LCD bytes, tone RAM writes, P0's output bits | exact, as prefixes of the emulator's sequences | the power-on has no tick-paced machine; the raw LA32 order is not compared (the main code's and `la32_int`'s writes interleave by the interrupts' timing); P0 bit 4 is an input bit (the chip's read-modify-write reads the pin, /EA high: the design's latch takes 1, the emulator's keeps 0), so only the output bits are compared |
| at each quiet point (1.5 s or more behind an input): the LCD's two lines, the LEDs, the LA32's registers but the time-sampled ones (next row), the reverb's 128 steps, the chorus's registers | exact | the firmware's state after the event-driven work has ended |
| the LA32's PITCH words (file 3, all 32: keys 60-7F) and the twelve SMOOTH targets (file 5, entries 8g + 0-2: A0-A2, A8-AA, B0-B2, B8-BA) | not compared | rewritten in every pass of the voice update (L:287B) from cells the timer 1 handler (L:27AA, every 10.24 ms) moves: PITCH by `voice_pitch_write` (L:04F1, from `voice_loop`'s second walk, B6:8078) for every voice that is not starting, the targets by `smooth_write` (L:0FF8, called at L:296A); the value at an instant depends on where the passes fall against the ticks (`docs/firmware.md` "While a note sounds"); whether one moves depends on the patch (an LFO, a pitch envelope, portamento), so the set is the code's, not a patch's |
| the sequences of LA32 writes, reverb words, chorus writes, LCD bytes, P0 changes; every time | printed, not judged ("info" lines: the first difference, the time differences) | the design's CPU is the chip's within its gates, the emulator's cycle mode within 1-4 %; the main loop's phase at an input is unrelated between the two after seconds, and the tick-paced machines (fades, page redraws, LFOs) sample time |
| the audio against the emulator's | not compared | an LA32 write lands in frames the emulator's does not share (one pass of play); 6.3 is the exact comparison |

The design's CPU starts a constant 23.7 µs behind the emulator's from the reset (the core's reset sequence, the chip's
by gate 1; the emulator starts at once): the firmware bench (the run of 2026-12-06) measured the design 36 µs to 5.1 ms behind
the emulator over 330 ms, at most 2.5 % of the time.

### 6.4a Which firmware runs; the quiet points' distance to the input

**The firmware.** The START record carries the bitstream's identity only; which EPROM image the flash's data area holds
(the stock v1.02, or SI1 written with `d550load.py fixed eprom`) the stream does not say. The session ends with our
HELLO (`docs/system.md` 7.4.2: `F0 7D 4C 01 7E ... F7`, `d550load.request`) at 15.0 s, behind the last quiet point (the
host sends every message at or after its planned time, never before: nothing it does can reach a quiet point's state).
SI1 answers it in its own code at once (`fw/patches/README.md`: HELLO answered by the firmware, not through the flash
CPU's channel): `F0 7D 6C 01 7E 00 00 02 ... F7` with RESULT 00H and "D-550 V1.02+SI1 "; the stock firmware drops a
message whose first header byte is not 41H (`docs/firmware.md`, "The header of an exclusive message") and sends
nothing. The check "the firmware: HELLO answer as the reference's" compares our messages at the adapter and on TxD with
the emulator's on `GATE_EPROM`: with the stock image it reads "stock firmware: no answer expected, none came"; a
difference names both sides ("the board holds another firmware than the reference ran"). Our messages are taken out of
the MIDI OUT check, which keeps judging the rest. A capture without HELLO in its MIDI IN records (the ones recorded
before it was in the session) gets no firmware check and a line "the firmware is not proved". With HELLO the gate has
20 checks.

Why `build/d550emu` and not `build/d550sys` (the emulator joined with the flash CPU's program, which `si1_test.py`
uses for SI1's commands): HELLO needs no flash CPU, and `d550emu` starts at the firmware's reset with the tone RAM
image, the alignment the other checks rest on (CPU-relative, above), where `d550sys` starts at the power-on through the
boot ROM and the load. In `d550emu` the channel FC10-FC1F reads FFH (busy), so SI1's CARD_INFO(0) at every start never
completes there; that changes only SI1's own state (C:D400-D577), nothing a check compares. Both emulators give SI1's
HELLO answer byte for byte the same, and neither answers with the stock image (shown once, by hand, with a flash image
of `mkflash.py`; `check-s5board` runs `d550emu` on both images).

**The quiet points** are timed from the firmware's START; the session's MIDI is planned against the same START, as
the host can know it: a late session moves the input towards the quiet points. The judge prints the session's delay
at the design (the first MRX record against its plan) and each quiet point's distance to the last MIDI IN byte before
it, and does not judge a quiet point nearer than 1.5 s (`QUIET_MIN`): its three checks fail with "void, not judged"
and the capture is void, not a verdict on the design.

**The session's time base** (`s5board.py` `Capture`, `StartWatch`, `session`). Both ports are captured, and the MIDI
port opened for writing, before the load into RAM or the reboot from the flash begins; the load or reboot runs in its
own thread. Every piece the capture reads carries the host's monotonic time at its arrival (`s5port.read_stamped`; over
ssh the bridge's reader thread stamps what ssh hands it). The session's START is the firmware's (boot 0) behind the
boot ROM's (boot 1), both in bytes that arrived after the load or reboot began: the build identity cannot tell an old
run of the same flash or bitstream from the new one, the stream's order and the load's progress can (bytes from before
the begin are not even decoded). A piece that holds START or records behind it was made no earlier than its last
record's board time x, so START's host time is at most arrival − x: the time base is the least of these over the
pieces up to the first message (the link's latency and the FIFO's wait only make a piece later), frozen there for the
whole session. The messages keep their planned times against it; what remains is the link's latency (the debug stream
in, MIDI out), not the load tool's tail or the host's look.

**The bound.** Every message of a late session is equally late; the plan allows a lateness up to the first at which a
byte (at its stop bit) enters the 1.5 s window ahead of a quiet point: the notes off at 10.60 s (six bytes, the last
stop bit at 10.602 s) reach quiet point 3's window (12.0-13.5 s) at 1.398 s (`late_bound`, `LATE_MAX`). A message that
cannot leave within it (START seen too late) stops the session at once: void, with the measured delay, nothing more
sent. A void session or capture (too late, or a quiet point too near the input after all) is repeated like a damaged
one (6.2); when every one of the `LINK_TRIES` sessions was void for timing the run ends "VOID, not a verdict on the
design" with each try's delay. The gate prints one delay line per session: when START arrived after the load's or
reboot's begin and when that call returned, how long the host took to see it, the time base against START's arrival,
and how late the messages left against their plan. The debug capture's arrival stamps are kept beside it
(`OUT/<tag>.arr`: per piece its end offset and its arrival behind the begin).

**Where the delays of build 5dd779d8's two captures came from** (without HELLO; before the time base above). Loaded
into RAM: 0.86 s late, quiet point 2 2.533 s and quiet point 3 2.035 s behind the input (valid). The host looked for
START only when the load's tool had returned, then decoded the whole capture every 0.2 s: 398 kB of the old design's
stream (6.8 s of it, captured while the tool started) were decoded again on every look, 0.23 s at a light host load,
0.7-1.0 s at a load of 7; the replayed capture on the old code gives 0.47-0.49 s at a light load, the rest is the
host's load at the time and the two links, which the capture cannot tell apart (no arrival stamps then). Rebooted from
the flash: 4.19 s late, quiet point 2 0.206 s behind a note-on, with the three notes still held, and quiet point 3
0.809 s behind the program change: both void. The firmware's START comes about 2.19 s behind the reboot's JPROGRAM
(0.46 s to DONE, then the boot ROM's run, 1.725 s in the capture); `flash.tcl reboot` waits 3 s behind
`boot_hw_device`, then refreshes, closes and ends Vivado, and `board.reboot` sleeps 1 s more: 0.81 s + Vivado's tail +
1 s + the look (the capture was small: 0.1-0.4 s); Vivado's tail and the links together about 2.0-2.3 s, not separable
without the board. Their states had agreed with the emulator's all the same.

**Tests without the board** (`make check-s5board`, part 4; alone `s5board.py selftest --timing`, about 40 s): a fake
debug port replays a stored capture (`--ram-cap`, `--flash-cap`: `OUT/gate.dbg`, `OUT/gate-flash.dbg` by default),
each record arriving 5 ms behind the board time it carries, around a fake load or reboot: (a) START arrives during a
reboot that returns 4 s behind it: the first message leaves 3.20 s behind START's arrival (the code before this time
base: 4.1 s late); (b) a stale START pair ahead of the load is ignored; (c) START reaches the session too late for the
bound: VOID at once, nothing sent, the delay measured; (d) the RAM-load capture at real pace: all eleven messages within
the bound, the time base on START's arrival.

### 6.5 What the judge cannot show

The pads and the wiring of the LCD, the LEDs, the keys and the DAC; key presses (the session presses none; the panel
and the test mode are not exercised; keys on the pins of 5 let a person press them); the time-sampled LA32 registers and every time; whatever lies behind a
damage of the debug link (6.2: not judged); a card's contents (the empty card only); the bulk transfers and MIDI
received during a long main-loop hold (not in the session); the L.A. chip test (EPROM 0000-1FFF from the HyperRAM:
needs WRITE held at power-on); which firmware image the flash holds beyond HELLO's answer (the stock image and SI1 are
told apart, two images with the same answer are not); the emulator's own faults where both agree (the emulator is a judge, not the chip). The
battery RAM's survival over a power cycle is judged by the power-cut campaign (`tools/s5cut.py`, section 10), not
by this judge.

## 7. Simulation

### 7.1 The debug port's unit bench (`tb/tb_s5dbg.vhd`, `tools/s5unit.py`)

`vhla_synth_dbg` alone at the design's frame structure; `s5unit.py` writes the stimulus and judges: run 1 (1 100 frames):
3 089 events of every kind at made-up clocks (an LA32 write, a reverb word and an LCD byte's end in one clock at the
frame ends 1, 255, 256, 700: a frame's last clock and an epoch's end), 80 serial bytes; every record decoded by
`s5dbg.py` equal to its event (kind, frame, clock, fields); the block's three chain CRC32 against `s5unit.py`'s model of
the words and its I2S CRC32 and count against its decoder of the made-up stream, its byte CRC32 `crc_s` against the
bytes received (`s5dbg.py damage`: none), the FILL record right behind the block with a mark of at least one longest
record (30 bytes) and within the FIFO; run 2: a 32-byte FIFO under a burst: OVF records, the ovf flag, the records that
came through are right.

### 7.2 The firmware bench (`tb/tb_s5fw.vhd`, `tools/s5fw.py`; level 3)

`tb/tb_s5fw.vhd` (ghdl-gcc; `tools/build_fw.sh`): `vhla_synth_clkgen`, `vhla_synth_pads`, `vhla_synth_core` at the real clock and
crystal enable, on the HyperRAM I/O stand-in and the device model (protocol checks armed); the mask ROM and the EPROM
image in their block RAMs from the start (the core's simulation generics), the tone RAM (all FFH: the emulator's default)
and both PCM ROMs and the EPROM's 0000-1FFF in the HyperRAM model at time 0; no flash and no flash CPU (`FCPU` false:
the block left out, its outputs idle); the boot ROM replaced by `tb/s5simboot.asm` (it waits for the HyperRAM, writes
FC09 = 00H and FC0A = 00H and done: the boot's copy, 4 s, is the board's). The debug stream is decoded by a receiver in
the bench. `tools/s5fw.py` judges 6.4's and 6.3's checks on the run without MIDI over the firmware's first 330 ms (its
power-on to the first key scans at 296 ms: the reverb set-up at 1.5 MHz with the poll of P2.2, the LA32's set-up, the
chorus's 84 registers, the LCD's init, the settings' check with the empty tone RAM, the battery check through ADCR).
With the tone RAM all FFH the settings fail their check, as in the emulator: the LCD ends on "Check Internal Battery".
The bench needs the computing host (about 35-45 minutes for 330 ms of simulated time, ghdl-gcc).

### 7.3 The FAULT generic (`vhla_synth_core`)

0 is the design. The board plants 7-9 (P2.2 read as 1, the chorus return not wired through `vhla_synth_snd`'s FAULT 3,
QH read as 0) are removed, with `vhla_synth_top`'s FAULT and `vhla_synth_core`'s HR_FAULT, which
no target set. 10-15 are the joined bench's plants, set on `vhla_synth_core` by `tb/tb_s5join.vhd` (7.6; `check-hdl-synth-join-plants`, level 3,
their expected diagnostics in `tools/s5join.py`): 10 the flash CPU's hold not wired to the /RESET logic, 11 the
channel's read data FFH, 12 the mask ROM's H not wired to the flash CPU, 13 mem_eprom's port B write not wired, 14 the
flash CPU reset by `rst` instead of `rst_cfg`, 15 the MIDI LED's gate OR instead of XOR. A bitstream never sets one. `s5join.py` also plants a
program: `fw/flash` with the boot's looks at the power-fail input taken away, as the earlier version that held the main
CPU through the whole load (the flash judge's plant `boot-hold-not-followed` on a copy, `s5join.py` `PRE_Q9`). The HyperRAM's FAULT 13 (a two-word read as one transaction), planted once in `j2busy` through the former
HR_FAULT, was not caught (no PCM request behind done), so the joined CPU figures of 7.6 are measurements; the bound's
gate is `hdl/hyperram`'s bench.

### 7.4 The LA32's /INT into the CPU's INTE0, joined (`tb/tb_s5int.vhd`, `tools/s5int.py`; line `int`)

`upd78312_chip` (the mask ROM's reset path, /EA high) and the LA32 core at the real clock ratio, P2.1 = INTE0 = /INT,
running `tb/s5int.asm`: the firmware's interrupt pattern (`voice_silence`'s ramps that arrive at once, here the file-0
ramps of all 32 partials; `la32_int`'s P2.1 test, status read and hold word for the partial that reported; the wait for
every answer with no write, as `voice_start`'s and the EPROM's), 8 rounds; with 31 arrivals pending each hold word's
clear is followed by another ramp's test within a slot, at every distance. `tools/s5int.py` builds, runs and judges:
every round answered (a time-out of 10 x the worst arrival path means hung), /INT never high for less than 2 CPU
states before it falls (what INTE0's noise remover needs, `vhdl78312/docs/upd78312/cpu.md` 6.9), and the coverage (clears within
33 clocks in front of a report's test happened). Its plant (`s5int.py --plant`, `check-hdl-synth-int-plants`): the
old /INT rule put back (`int_n = not INTF`); expected first failing check: "every round answered". This reproduces
the board's hang (seen 2026-12-06: the firmware stopped 52 s and 56 s into a song, 9.1a).

### 7.6 The flash CPU joined (`tb/tb_s5join.vhd`, `tools/s5join.py`)

`tb/tb_s5join.vhd` (ghdl-gcc; `tools/build_join.sh`): `vhla_synth_clkgen`, `vhla_synth_pads`, `vhla_synth_core` with the block
(`FCPU` true), the real boot ROM, the mask ROM and EPROM block RAMs empty, the configuration flash
(`hdl/flash_cpu/tb/fcpu_flash.vhd`) behind the STARTUPE2 stand-in, the HyperRAM I/O stand-in and the device model
(protocol checks armed). It watches the core's `fcmon` port and the LCD's DDRAM and stops on a stall (no flash byte,
mask ROM or EPROM port address change, port write, HyperRAM transaction or LCD byte for 3 ms; the EPROM's read
address counts too: its read back writes nothing). The formatted slot store is `fcpu-judge`'s setup of
`plain-poweron`, made again whenever `fcpu-judge` is newer (`hdl/flash_cpu/tools/fcpu_rtl.py make_image`: 65 records,
15 clean slots under the clean-erase signature). A whole power-on is about 2 hours of GHDL here (about 6 500 clocks a
second), so the runs are partial:

| Run | What | Judged |
|---|---|---|
| `j1` | `fw/flash`'s program, a flash with our directory, test images (mask ROM 8 KiB, EPROM 64 KiB, PCM A 4 KiB) and a formatted slot store; to 4 096 EPROM bytes | the main CPU leaves /RESET after `rst` and goes back within 2 clocks of the hold; **the hold falls once, within 6 ms of `rst_cfg`'s end** (the power-fail filter's 1 ms, then the boot's look at the input, within 5 ms) and the main CPU leaves /RESET behind it; **a PROGRESS text on line 2 before done** (read by the boot ROM over the channel during the load); the mask ROM's port writes = the image (H running while the main CPU is held and after); the HyperRAM's 110000-111FFF = the EPROM image's 0000-1FFF; port B's writes from 2000 on = the image; no violation (HyperRAM, flash), no stall |
| `j2busy` | a test program in the flash CPU (`tb/s5join_fc.c`: the main CPU's `tb/s5join_main.asm` into the mask ROM, "loaded"; behind done the failure state and the third port busy: a two-word write and a two-word read by turns) and the real boot ROM; to done and 1.5 ms more | one done; no mask ROM write and no hold behind it (the flash CPU not restarted); the CPU's HyperRAM reads ≤ 63 clocks / 3 wait states; the MIDI LED = P0.2 (high) XOR the blink (`BLINK_LOG2` 12: an edge every 2 048 clocks exactly) |
| `j2idle` | the same, the flash CPU idle behind done | the CPU's reads ≤ 49 clocks / 2 wait states |
| `jfull` (compute host, by hand; `--no-build` with the benches built on the VM: no riscv gcc there) | `j1` without the stop: the whole power-on | as `j1`, and one done, the whole EPROM 2000-FFFF written, ended by done |

Measured [M]: the hold released 3.04 ms behind `rst_cfg`'s end (`j1`); the CPU's worst HyperRAM read 33
clocks / 2 wait states with the flash CPU busy, 19 clocks / 1 wait state with it idle; the whole power-on
to done 1.327 s, the records id 00-63 about 18.9 ms each (`jfull`, the run of 2026-12-12). No PCM request
comes behind done (the LA32 is not programmed), so the CPU's worst case with the PCM reads (63 clocks, 3 wait states)
stays `hdl/hyperram`'s bench.

## 8. Implementation (`make bitfile`)

### 8.1 Constraints

`hdl/hyperram/board/board.xdc` (by reference), `base.xdc` (the LCD's and the flash's pins), `audio.xdc`, the core's generated
multicycle set (`tools/mcp.py`), and `vhla_synth.xdc`: the pins (5), a false path to the outputs and from the key returns, `pfail_n` and
`vol_pot`, with the reason written there: the scan lines, LEDs and debug port are levels for milliseconds or 1.09 µs
bits; `pfail_n` is synchronised and filtered 1 ms inside `flash_cpu`; `vol_pot` passes `vol_pot`'s two-register
synchroniser against windows of 2 million clocks. The configuration flash's three legs (6 / 10 / 8 ns, the budget is in
`base.xdc`, with the flash CPU's register names; `build.tcl` refuses a build in which the three registers are not
found). The key returns are asynchronous and pass the two flip-flops per line of `vhla_synth_pads`.

### 8.2 Results

`make bitfile`: Vivado 2026.1, `xc7s25ftgb196-1`, two threads; the bitstream and its outputs in
`S5_OUT`, the reports copied to `build/hdl/vhla_synth/reports` (never committed: a document quotes a figure
with its build identity). The build ends with `rfcheck.py` on the flash CPU's subtree (`hdl/flash_cpu/README.md` 3)
and `romcheck5.py` (8.3); either failing fails the build. Without the ROM images `romcheck5.py` cannot run: the build then
ends with a warning and `romcheck.txt` says NOT CHECKED (`ROMCHECK=required` refuses such a build).

**The latest builds** come from one source state, the same logic as 20405faf with the debug port optional (6.1):

| | `make bitfile` | `make bitfile DEBUG=1` |
|---|---|---|
| build | fc4b791e | bd352e6d |
| setup / hold | +0.351 / +0.024 ns | +0.351 / +0.038 ns |
| the flash CPU's setup; the debug port's | +0.639 ns; none | +0.694 ns; +1.305 ns |
| LUT / FF | 9 412 (64 %) / 6 135 (21 %) | 10 426 (71 %) / 7 850 (27 %) |
| block RAM tiles (of 45) / DSP48 | 43.5 / 5 | 44.5 / 5 |
| the board gate, loaded into the RAM | not possible (no debug port) | 20 / 20 |

**Build 20405faf** (the shared parts in this folder, `PARTS.md`; the same logic as 55323aad): timing met, setup
+0.351 ns, hold +0.006 ns, the flash CPU's setup +1.110 ns, the debug port's +1.451 ns; 10 424 LUT (71 %), 7 850 FF,
44.5 of 45 block RAM tiles, 5 DSP48; 593 s. The board gate on it, loaded into the RAM: 20 / 20. Build 4cf171f8, the first
named `vhla_synth_top`, had +0.351 / +0.040 ns and the same 20 / 20.

**Build 55323aad** (the CPU repository's `v0.1.0`; built from a fresh clone, 534 s): timing met, setup
+0.351 ns, hold +0.031 ns, the flash CPU's setup +1.020 ns, the debug port's +0.567 ns; 10 420 LUT (71 %), 7 850 FF,
44.5 of 45 block RAM tiles, 5 DSP48; the CPU 3 733 / 1 242. The board gate on it, loaded into the RAM: 20 / 20.

**Build c1b89c52** (with the A/D converter and the volume): timing met, setup +0.351 ns, hold +0.042 ns; 10 379 LUT (71 %), 7 845 FF, 44.5 of 45 block RAM tiles, 5 of
80 DSP48 (the volume's multiplier); `vol_pot` 168 LUT / 173 FF, `vhla_synth_audio` with the gain 390 LUT / 502 FF / 2
DSP48, the CPU with the A/D converter 3 700 / 1 246 (its hierarchical utilisation report `util_hier6.rpt`).

**Build 513e6f1b** (the flash CPU joined; 665 s on this VM, about 7 min before the flash CPU): timing met,
0 failing endpoints. Worst setup slack **+0.351 ns** (`u_io/g[8].o_t` → `hr_rwds`, the HyperBus outputs, clk270 → CK,
as in every build since), worst hold **+0.025 ns** (the timing summary; the build's summary line, from
`get_timing_paths -hold`, said +0.012 ns); the flash CPU's worst setup **+0.680 ns**; the debug port's registers: setup
+2.068 ns; the core's multicycle set +47.011 ns (1 286 cells); `docs/system.md` 8.2 (a) (CA → `wt_q` / `hq` / `ha`):
setup +1.672 ns, hold +0.210 ns; `wt_q` → `cs` +7.511 ns; HyperBus outputs +0.351 / +0.410 ns; the inputs' sampling
skew 0.024 ns (bound 0.40). Global buffers: 4 of 32. The debug port's first build missed by 4.076 ns
and was pipelined.

| Block (build 513e6f1b) | LUT | FF | RAMB36 / RAMB18 | DSP | Budget (`docs/system.md` 6.0.3 / 6.0.2) |
|---|---|---|---|---|---|
| `upd78312_chip` | 3 653 (56 LUT RAM) | 1 221 | 4 / 3 | 0 | 6.0.3's 3 685 / 1 261 (the chip out of context) |
| `la32_wrap` | 1 530 (20 LUT RAM) | 1 094 | 0 / 3 | 1 | the block's bound 1 500 / 1 100 (+30 LUT in this placement; 1 467 in f80cd046) |
| reverb core `mb87126` + memory | 438 | 567 | 12 / 1 | 1 | |
| chorus core `mb87137` + lines | 414 (40 LUT RAM) | 393 | 2 / 2 | 1 | |
| `vhla_synth_audio` (`audio_out`, the pad registers) | 333 | 434 | 0 / 2 | 1 | as f80cd046 |
| `d550_wrap` | 278 (24 LUT RAM) | 286 | 0 | 0 | f80cd046 305 / 304 (part B's levels and strobes) |
| `hyperram` | 532 | 469 | 0 | 0 | 424 / 375 before: the third port with writes (part B) |
| **`flash_cpu`** (`g_fcpu.u_fcpu`) | **1 872** (152 LUT RAM, 96 of them the page buffer) | **1 316** | 3 / 0 | 0 | the block out of context 1 836 / 1 350 (`hdl/flash_cpu/README.md` 5.3); `rfcheck.py` 1 930 / 1 420 |
| `boot`, `mem_eprom`, `mem_work` (in the core's own row) | - | - | 16 / 1 | 0 | |
| `vhla_synth_dbg` (test only) | 959 | 1 690 | 1 / 0 (the FIFO, 4 KiB) | 0 | 913 / 1 668 / 2 RAMB36 at 8 KiB |
| **total** | **10 116 of 14 600 (69.3 %)** | **7 580 of 29 200 (26.0 %)** | **38 / 12 = 88 RAMB18 of 90 (44 of 45 tiles)** | **4** | 6.0.2's sum 86 + the debug FIFO 2 |

Against f80cd046 (8 149 LUT, 6 226 FF, 84 RAMB18): the flash CPU in (1 872 / 1 316 / 6 RAMB18), the
HyperRAM unit's third port (+108 LUT), the debug FIFO halved (−2 RAMB18), `d550_wrap` −27 LUT. Vivado books the page
buffer's 96 LUT RAM to `u_chan` here (245 LUT, 96 of them LUT RAM, 91 FF; the block's own run booked them to the top's
row) and `u_bus` is 22 LUT. Earlier builds: f80cd046 (the output high pass at 19.93 Hz: the build of the A/B
comparison), 94a0a348 (the board results of 10), the first board gate's 7f186fbe.

### 8.3 No Roland code in the bitstream (`tools/romcheck5.py`, run by `make bitfile`)

`hdl/boot/tools/romcheck.py` with the sound blocks' tables among "ours" (the LA32's cells, the chorus's program
ROM, `audio_out`'s coefficient ROM) and **the flash CPU's program RAM ours by content**
(`u_core/g_fcpu.u_fcpu/u_core/u_mem/g[n].u/ram_reg` must hold exactly bank n of `FCPU_BIN` as
`bin2pkg.py` lays it out, parity zero; any other contents fail, the name alone passes nothing; `romcheck5.py selftest`
plants a changed byte, swapped banks, a parity bit and the program in a cell of another name, each must fail); the
debug port's FIFO has no initial contents; the EPROM v1.02 joins the probed images: none of the 16-byte runs taken at 64 places spread over each image (the
mask ROM, either EPROM image, the monitor, the PCM ROMs) in any cell's contents, none of their 32-byte runs in the bit
file (`romcheck.py`'s docstring has the exact rule).

## 9. The board gate (`make board-gate`, `tools/s5board.py`; level 1, run with the board attached)

### 9.1 The sequence

The gate judges the build with the debug port: `make bitfile DEBUG=1`. That and `make flash-images DEBUG=1` put everything
into its `S5_OUT`, `vhla_synth_debug`. A bitstream without the port is the same source placed and routed on its own: its
timing report and the simulations speak for it, the gate does not. **The gate loads the bitstream into the FPGA's RAM** (`make board-load`; `s5board.py gate
--flash` reboots from the flash instead) and writes nothing into the flash; the flash's data area must hold the full design's
images (`make flash-data`, refused below 200000H, written again only when the images or the layout change;
`make flash-full CONFIRM=erase-the-configuration-design` writes the bitstream too). The gate's session: the
debug port captured from before the run's START, whose build identity must be the build's (else nothing is judged); a
patch request, notes on a synth and a PCM tone, a program change (quiet points at 3.1 s: `I-11 Fantasia ... U:
Fantasynth` / `DUAL ... L: FantasyPCM`; 13.5 s: `I-23 Flute-Piano Duo ...`); then the checks of 6.4 and 6.3: the debug
stream (no record lost, the capture complete, the FILL mark), the power-on (the chorus set-up and the LCD's init in
0.4 s), the LCD, the LEDs and the chips' registers at the quiet points, MIDI OUT (the RQ1's DT1), the tone RAM writes,
the blocks' flags, the four CRC32 against the reference; the sequences up to timing are printed as `info:` lines. A
damaged capture repeats the session (6.2).

What a failing check points to: no START within 12 s: the debug adapter (its port, its baud, its wiring to J9-5) or
the boot (the LCD names a boot failure); the power-on: the reverb set-up hangs (P2.2 / INT2) or the chorus's port; a
difference at a quiet point: the first differing register names the block (the LA32's, the reverb's word port, the
chorus's port) or the firmware took another path (the LCD says which page); MIDI OUT: the serial unit's transmitter or
the RQ1's path; the tone RAM writes: the window's decode or banking; a CRC: LA32 = the LA32 or its PCM path; reverb with
the LA32 equal = the reverb, its word port, the chorus return; chorus alone = the chorus or its port; I2S alone =
`audio_out` or the pad registers; flags: perr = the frame phase, ovf = the debug port lost records (921 600 baud is
required); three damaged captures in a row: the capture path, not the design (12, item 16).

**The failure boots are their own target** (`make board-failboots`, after `make flash-images DEBUG=1`): only
the boot loader, the boot block or the flash layout can change their result. Four failure boots with stage 1's images
(MIDI OUT `F0 7D 42 0n F7`, n = 3, 7, 6, 3; all four end in the loader, which sends the message once
on entry, `hdl/boot/README.md` 5), then the full design's `flash_data` written back and verified, a reboot from the flash and
the power-on part of the checks.

### 9.1a The song with the debug stream: `make board-song`

`tools/s5song.py` (not a gate: a listening test and the hang's watch; level 3 with `--stop-on-hang`) plays a two-part
Standard MIDI File on the monotimbral D-550 over MIDI channel 1 (`--smf FILE`; the default song file is not in the repository: the lead,
channel 5, on patch I-72 Syn Marimba with priority, the pad, channel 1, on I-55 Stereo Polysynth in between, switched by
program changes around every lead phrase; only notes are sent; 235 s) and records the debug stream from before the
first message to the end. **HUNG** = no firmware write record for a second: the firmware rewrites the LA32's PITCH
words in every main-loop pass of 7.8 - 12.8 ms. The capture is judged afterwards with `s5dbg.py` / `s5board.py judge`.
The options (`--dry`, `--only lead | pad`, `--start`, `--length`, `--smf FILE`, the channels, patches and phrase
rules) are the tool's docstring. A build with the old /INT rule hung at 52 s and 56 s (7.4).

### 9.2 What a failed step leaves

A failed load or reboot, no START on the debug port within 12 s, or another build identity stops the gate: nothing is
judged. A failed flash write keeps its whole output in `S5_OUT`'s `flash_fail.out`. The captures of every
session are kept (`S5_OUT`'s `gate.dbg`, `gate.midi`, `gateN.*` for a repeated attempt, `restore.*`) and
`s5board.py judge DBG MIDI` judges one again without the board. After the failure boots the flash holds the full design's
`flash_data` again if the write back ran.

### 9.3 Listening: `make board-play`

With the DAC board wired and the board powered up from the flash (the LCD shows the flash CPU's progress, then the
firmware's banner, then `I-11 Fantasia ...`), `tools/s5board.py play` first runs the emulator on the same messages and
prints the LCD's last screen; then it sends (times in seconds): 0 program change 1 (patch I-11 "Fantasia": an upper
synth tone "Fantasynth", a lower PCM tone "FantasyPCM", key mode Dual), 1 a C major chord (C4 E4 G4) held for 3 s, 6
program change 11 (patch I-23 "Flute-Piano Duo": key mode Split at F4, upper "Flute", lower "ElecPiano"), 7 C3 and G4
for 2 s, then all notes off (`PLAY=song.mid`: a standard MIDI file on channel 1 instead). **What you should see**: the
LCD `I-11 Fantasia              U: Fantasynth` / `  DUAL   SP C4   Bal 78    L: FantasyPCM`, then after the program
change `I-23 Flute-Piano Duo       U: Flute     ` / ` SPLIT   SP F4   Bal 44    L: ElecPiano `; the MIDI LED (J2-13,
if an LED is wired) on with every message and off about 0.1 s behind the last when no voice sounds. **What you should
hear**: the factory sounds of the D-50's first bank: a bright pad with a PCM attack (Fantasia), the chord sustained
for 3 s with its release and reverb tail; then C3 on the lower tone (an electric piano) and G4, above the split point,
on the upper tone (a flute), with the new patch's reverb. Silence or a wrong sound: XSMT (J2-7) or the DAC's wiring
(`PARTS.md` 8 lists the symptoms); no LCD change: MIDI IN (J2-1) not reaching the firmware.

### 9.4 What ran on the board

The board's evidence is in section 10.

## 10. The obligations

| Obligation | State | Evidence |
|---|---|---|
| the firmware as the program, loaded from the flash (7.4.1) | done | 4.2; the joined bench (7.6); the board boots from the flash to the firmware's banner, about 1.74 s with the flash CPU (measured 2026-12-11) |
| the key matrix and the LEDs (7.4.3, 3.2) | built: the matrix and the LEDs on the carrier's pins, the return lines pulled up and synchronised; not yet run with a panel on these pins | 5 |
| the board-level comparison against the emulator (8.2) | done as 6.4 says (the exact parts judged, the rest printed); the audio exact against the reference (6.3) | the board gate on 94a0a348: 18 / 18, four CRC32s equal over 540 blocks = 552 960 frames from frame 0 (160 264 LA32 writes, 788 reverb words, 732 chorus writes fed in), the registers equal at three quiet points, MIDI OUT 74 bytes; the debug link undamaged (347 619 records); on c1b89c52: 19 / 19, 549 blocks through the volume stage at full volume; on 55323aad, 4cf171f8 and 20405faf, with the patched firmware SI1 in the flash: 20 / 20 |
| the firmware's run without a stop | the test song played six times through on 94a0a348 and listened to; before the /INT fix it stopped at 52 s and 56 s | 9.1a, 7.4 |
| `hdl/d550` gate 1 at the real phase lengths (8.2 (b), handed on) | the firmware's own accesses on the joined design: the firmware bench's 330 ms and every board session | 7.2, 9 |
| the battery RAM's saves (7.4.2) | the flash CPU's; the power-cut campaign on the board (315 cuts, every one fully old or fully new) | `tools/s5cut.py` (the judge of every cut) |

Not run yet: the failure boots as their own target (`make board-failboots`; their last pass was inside the
full board run of 2026-12-06 on 94a0a348).

## 11. Differences with `docs/system.md` and other blocks

Found by the build; folded into `docs/system.md` where an item
says "Folded", with the reason where it is not.

1. **`docs/system.md` 8.2** "every log equal as a sequence. Times within a tolerance stated per event kind": the first
   step found the sequences of reverb words, chorus writes, LA32 writes and LCD bytes depend on the CPU's timing (fades,
   page redraws, LFO-sampled registers); exact are MIDI OUT, the tone RAM writes and the
   state at quiet points; the times are printed, not judged (no tolerance-free bound: one main-loop pass, 7.8-12.8 ms, plus
   a few % of the time since the input that caused it, would be the statement; not made a check). **Folded** (8.2).
2. **8.2** "frame k at crystal cycle 375 k on both sides": the design's CPU leaves its reset 16 crystal cycles behind the
   frame's start (N_RST), the emulator's at 0; the judge aligns CPU-relative (6.4). **Folded** (8.2).
3. **8.2**'s runs (boot, panel, pchange, envelopes, play, fxparam, memcard, bulkload, uitest, test-write): the board
   session covers the power-on, a patch request, notes on a synth and a PCM tone, a program change; the panel, the test
   mode, the card, the bulk load and the chip test are not in it (6.5). **Folded** (8.2: the runs not covered listed as
   open).
4. (Ended: 7.2's "two-flip-flop synchronisers on R0-R7" are built, in `vhla_synth_pads`.)
5. **7.2** `dbg_if` "UART on J9", **7.4.3** "the J9 UART": J9 is drawn as a crossed-out placeholder in the module's
   schematic (FTDI_0-3 on A13, A12, A5, B5); it is mounted on the module this design was built on (section 5), and the full design's
   transmit-only debug stream (test only, 6) is on J9-5 since then (J2-19 before); no `dbg_if` is built. **Folded** (6.0.3,
   6.0.4 (c), 7.2, 7.4.3, 8.3).
6. **6.0.4 (a)** "a clock-capable P pin (6.1: G2, G3, B1, C1, C2 on the 2.54 mm outline)" names balls; the pin table's
   "PORT_G2 stays free" and `hdl/vhla_synth/PARTS.md` 7 name the port PORT_G2 (ball F11, IO_L12N_T1_MRCC_14: an N pin, not a
   single-ended clock input), and ball C1 carries the key return R3 (PORT_B1). Vivado's package data
   (the build's pin report `io.rpt`) names ball F11 IO_L12N_T1_MRCC_14 and H12 (PORT_G3) IO_L13N_T2_MRCC_14. **Folded**
   (6.0.4 (a)): the oscillator goes on J2-11 (H13, IO_L14P_T2_SRCC_14), LED CHASE on J2-8 (F11) in `vhla_synth.xdc` (5).
7. **6.0.4 (c)** the keys, LEDs and the debug port: assigned here as a proposal (5). **Folded** (6.0.4 (c)'s pin table).
8. **6.0.2** counts no block RAM for a test block: the debug port's FIFO takes 2 RAMB18. **Folded** (6.0.2's test row).
9. (Ended with the 74HC165: its shift clock.)
10. **`docs/firmware.md`, "Emulator"**: "P2.2 is not a pin of the model: the port bit reads 0 always" and "Not modelled:
    … P2.2 as the level of the gate array's INT2": the emulator models P2.2 as INT2 (`model/emu/d550.cpp` `sfr_read`:
    bit 2 = `int2_low()`). Not folded here: `docs/firmware.md` is outside this block (passed on with
    the emulator alignment, item 14).
11. **"The emulator's README under `model/`"**: there is none; the emulator's documentation is
    `docs/firmware.md` "Emulator" (and `docs/tools.md`).
12. **The flash data's settings**: the full design writes FC09 = 00H (7.5's default); stages 2-4's data had 02H. **Folded**
    (7.4, 7.4.1: the full design's data is the default).
13. **What changed outside `hdl/vhla_synth`** for the /INT fix: the LA32 block (`hdl/la32/rtl/la32.vhd`:
    /INT taken at every slot start), its reference `model/tools/la32/la32sched.h` (the pin in the S lines),
    `tb_la32_dump.vhd` (/INT against the pin, the 33-clock property), `hdl/la32/README.md` 1.2 and
    `docs/la32_registers.md` "/INT step".
14. **The emulator's /INT** (`model/emu/la32/la32.cpp`, `d550.cpp`): when this block was built the emulator's /INT fell
    in the test's clock and its INTE0 took every rise of INTF as an edge (no noise remover). Both are aligned with the
    clone since: the pin takes INTF at the next slot start (`docs/la32_registers.md` "/INT step") and INTE0 has the
    noise remover (`docs/emu-clone-differences.md`). **Folded** (8.2).

## 12. Workarounds in force

1. **The debug port** (`vhla_synth_dbg`, J9-5, a second adapter; 959 LUT, 1 690 FF, 2 RAMB18 at 4 KiB in build 513e6f1b):
   test only, in the builds with `DEBUG=1`; the instrument and the release have none of it. It reads signals the blocks have and drives nothing but its pin and C14's
   ovf.
2. (Ended: the battery RAM's saves are the flash CPU's; on the board in the
   power-cut campaign of 2026-12-13.)
3. (Ended: the A/D converter is built and fed the D-550's values, `vhdl78312/hdl/upd78312/README.md` 17.)
4. (Ended: the key matrix and the LEDs are on the carrier's pins, 5.)
5. **The tone RAM image is the emulator's product** (the factory bank loaded one way in the emulator), not a dump of an
   instrument's RAM; the firmware bench uses all FFH (the emulator's default) instead.
6. **The firmware bench** replaces the boot ROM (`tb/s5simboot.asm`) and starts with the memories loaded (the core's
   simulation generics, the HyperRAM model): simulation only; the board runs the real boot.
7. **The judge prints the times and the per-device sequences, it does not judge them** (6.4); the LA32's 32 PITCH words
   and 12 SMOOTH targets are left out of the state comparisons (time-sampled: the code's rule in 6.4); the emulator is
   aligned CPU-relative (16 crystal cycles).
8. (No longer a workaround: `tools/s5chain.cpp` uses `Mb87137Rom`'s public `words()` / `finish()`.)
9. **The reference's chorus take rule** (6.3) is the RTL's (`take`), restated in `s5chain`; the chorus block's gate 2 is
   what judges that rule against the chip's deadlines (`hdl/mb87137/README.md` 4.4). **The LA32's clock mapping** is the
   collision bench's (`tbrun.collide_map`).
10. **MIDI IN / OUT through a USB-serial adapter** (no opto-coupler, no driver), as stages 1-4.
11. **The failure boots use stage 1's failure images** (the boot is stage 1's).
12. **`build_fw.sh` gives `gen_eprom.py` the EPROM image with its 0000-1FFF as fill** (that part goes to the HyperRAM
    model), because `gen_eprom.py` refuses an image with code there (its own check).
13. (Ended: the firmware bench ran outside make through `tools/fwjob.sh`; the script is deleted, the compute
    host runs the make target.)
14. **The audio is judged at the I2S pad registers** (the debug port's decoder): the pads, the wiring and
    the DAC are judged by ear only.
15. **The audio output's limits** (`PARTS.md` 10): no `mclk` pin, the assumed DAC properties; the
    chorus's cells come from the configuration and reset, as the reference's constructor, not read back; the HyperRAM
    unit's writer port tied off.
16. **The debug link is a USB-serial adapter** (a Prolific PL2303 at 921 600 baud): the two captures of 2026-12-06 on the
    virtual machine's USB passthrough had four and two damages in 14 s (6.2). The judge sees every damage and judges
    nothing behind it; a damaged capture is void and the session is repeated, at most three times (6.2). Where the bytes
    are lost is not measured (`crc_s` is taken at the FIFO's input: it covers the port's transmitter, the wire, the
    adapter and the host alike); the likely place is the adapter in the virtual machine (lost chunks and stray 00H bytes
    are its kind of fault, the port sends exactly a record's bytes); an adapter with a deeper buffer (FTDI) or the
    capture on a host without passthrough (the Raspberry Pi of the power-cut bench, 5) is the remedy to try.
17. **The joined bench's monitor port `fcmon`** (`vhla_synth_core`, record `vhla_synth_fcmon_t`; open in the top) instead of
    VHDL-2008 external names, which ghdl-gcc 5.0.1 aborts on (7.6). Removes it: a GHDL that runs them.
18. **The joined simulation runs the boot in parts** (7.6): the real program to 4 096 EPROM bytes; the boot to done
    with a test program; no PCM request behind done; the whole power-on (`jfull`) only by hand on the compute host.
    Removes it: a faster simulator, or the board.

## 13. Making a release

A release has two halves: GitHub makes what needs no Vivado, a machine with Vivado adds the bitstream.

1. On the commit of `main` to release: `make bitfile ROMCHECK=required`. No board is needed. The board gate (9) is a
   development check: run it on the `DEBUG=1` build when the design has changed, not for the release's sake.
2. Tag that commit `vX.Y.Z` (or `vX.Y.Z-rcN` for a trial) and push the tag. `.github/workflows/release.yml` makes a
   **draft** release with the research document (its title page names the version), the carrier board's schematic, the licences and the complete
   sources with the submodules the build needs.
3. With the tag checked out: `make release`. It looks for Roland data in the bitstream once more, writes the bitstream,
   its record and two of Vivado's reports (without the host's name) into `build/release`, and uploads them and
   `SHA256SUMS` to the draft. `make release-files` does the same without the upload.
4. Read the draft on GitHub and publish it there by hand.

`make release` (`tools/release.py`) stops when the tree or a submodule is changed or not at the tag, when the bitstream's
build identity is not the one of these sources, when the timing is not met, when an image for the Roland check is
missing or the check fails, when the build has the debug port, when the bitstream's user ID is another, when a file names
the machine or its user, and when the release is published already. It uploads only the files it names: the flash
images (`make flash-images`) hold your ROM images and are never among them.
