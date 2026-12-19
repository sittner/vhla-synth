<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `hdl/vhla_synth`: the parts below the top level

This file describes the current state: the clock enables and resets, the sound chain, the audio output with its pins, and the
PCM images. The design as a whole, its checks and its build are in `README.md`. The parts come from the earlier build
stages 1 to 4 (stages 3 and 4 are gone).

## 1. The parts and who uses them

| Part | What it is | Used by |
|---|---|---|
| `rtl/vhla_synth_clkgen.vhd` | the enables and resets of `docs/system.md` 7.1 with the sound cores' own reset (3) | `vhla_synth_top` (`u_cg`), the benches `tb_s5fw`, `tb_s5join` |
| `rtl/vhla_synth_snd.vhd` | the sound chain: the LA32, the reverb core and memory, the chorus core and lines, wired (2) | `vhla_synth_core` (`u_snd`, with `clr_en = '0'`) |
| `rtl/vhla_synth_audio.vhd` | `audio_out` with its volume input and the pad registers of its four pins (5) | `vhla_synth_core` (`u_au`, on `clk`, `FAULT` 0) |
| `rtl/vhla_synth_mem.vhd` | `mem_eprom`, `mem_work`: the EPROM's and the work RAM's block RAM | `vhla_synth_core`, `hdl/stage1` |
| `rtl/vhla_synth_pads.vhd` | RxD's synchroniser | `vhla_synth_top`, `hdl/stage1` |
| `rtl/vhla_synth_pkg.vhd` | the records of the cores' test ports (open in the bitstream) | the cores and the joined benches, `hdl/stage1` |
| `base.xdc` | the LCD's and the configuration flash's pins | `build.tcl`, `hdl/stage1/build.tcl` |
| `audio.xdc` | the four audio pins and their false path (7) | `build.tcl` |
| `tools/gen_eprom.py`, `tools/mcp.py` | the EPROM RAM's package for simulation, the CPU core's multicycle constraint (`hdl/stage1/README.md` 8.1) | the builds and benches, `hdl/stage1` |
| `tools/pcmimages.py` | the PCM images for the flash (9) | the Makefile's `S5_PCM` |
| `tools/boardflash.py` | the board tools' shared helpers | `s5board.py`, `hdl/stage1/tools/board.py` |

## 2. The sound chain (`vhla_synth_snd`)

The cores and memories are the blocks' own files, unchanged; `vhla_synth_snd` places core and memory itself instead of
the blocks' `mb87126_wrap` / `mb87137_wrap` (the `_wrap` are the blocks' synthesis units), so that a 2:1 select can sit
in front of each memory port (below). The wiring is `docs/system.md` 7.3.3's:

- the reverb's `frame_sync` (high during step 7F) → the chorus's `frame_sync`; the LA32's `frame_start` (`la_fs`) is
  given from outside (the top level: the reverb's `frame_sync and step_ce`, the free-running `step_ce`);
- the LA32's `la_word(0 to 3)` → the reverb's `la32_l2`, `la32_l1`, `la32_u2`, `la32_u1` (held from slot 31 clock 95 for a
  frame);
- the reverb's `dcbus` with `y3a_stb` / `y3b_stb` → the chorus's `x_lo` / `x_up` with their strobes (stores 39 / 79);
- the chorus's `out_l` / `out_r` → the reverb's `chorus_l` / `chorus_r` (held; read at steps 1F / 5F);
- the reverb's `dac_lower` / `dac_upper` with their strobes → out (the full design: `vhla_synth_audio`).

**What reads what in frame m** (from a hand drawing of one frame): the reverb reads the LA32's
words of frame m − 1 and the chorus's outputs of frame m − 1; the chorus reads Y3a of frame m and Y3b of frame m − 1
(its `x_up` reads, words 64-77, come before the reverb's store 79), in the core as on the board.

Ports: `clk`; `rst_la` (the LA32's reset) and `rst_fx` (the reverb's and the chorus's), registers only; `snd_ce` (the
reverb's and the chorus's `step_ce`); `la_ce` (the LA32's `ce`); `la_fs`; `frame_sync` out; `clr_en`, `clr_a` (the
clear, below); the LA32's CPU port (`la_cs`, `la_wr`, `la_addr` 9 bits, `la_din`, `la_dout`, `la_int_n`) and PCM port
(`pcm_req`, `pcm_addr`, `pcm_valid`, `pcm_data`), `la_word`; the reverb's word port from `d550_ga` (`rv_wr`, `rv_step`,
`rv_word1`, `rv_word2`); the chorus's CPU port from `d550_bus` (`ch_cs`, `ch_wr`, `ch_rd`, `ch_addr` 3 bits, `ch_din`,
`ch_dout`); out for watching: `dcbus`, `y3a_stb`, `y3b_stb`, `ch_out_l`, `ch_out_r`, `dac_lower`, `dac_upper` and their
strobes. In the full design: `snd_ce` = `step_ce`, `la_ce` = 1 (the chain free, the instrument's form).

**The clear select (test only)**: each memory port has a 2:1 select through which a test block wrote zeros into every
word (`clr_en`, `clr_a`: the reverb's 16 K words, the chorus's 4 K) while it held the two cores in reset. The memories
are not cleared by `rst` (`hdl/mb87126/README.md` workaround 3, `hdl/mb87137/README.md` workaround 2). The full design ties
`clr_en` to '0': the selects are constant and synthesis removes them; the memories start from their configuration
contents (zero).

The LA32's output is four held words `la_word(0 to 3)` (`docs/system.md` 7.3.2).

## 3. Clocks, enables, reset (`vhla_synth_clkgen`)

`stage1_clkgen`'s counters (`hdl/stage1/rtl/stage1_clkgen.vhd`, without its planted fault) and one change the real
reverb core needs as the frame master. Both enables are registers (the next clock's value computed one clock ahead).

- `rst`: high until the MMCMs' lock has been seen and one frame (3 072 clocks) behind it, and again for one frame from a
  restart (the boot block's done), as `stage1_clkgen`. `rst_cfg`: the first of them only.
- `xtal_ce`: clock n behind `rst` (n = 0 the first clock with `rst` low) belongs to crystal cycle floor(125 n / 1024);
  `xtal_ce` is high in its last clock.
- `step_ce`: high in the last of every 24 clocks (clocks 23, 47, ...) **and in clock −1, `rst`'s last clock**.
- `rst_snd`: `rst`, but low in clock −1: the sound cores' reset.

**Why**: the reverb core resets to step 7F (its reference's constructor, `hdl/mb87126/README.md` 1.3); the `step_ce` of
clock −1, with `rst_snd` already low, moves it to step 00 at clock 0, so its frame k starts at clock 3 072 k = crystal
cycle 375 k (`docs/system.md` 7.1 step 4, 7.3.4). With `stage1_clkgen` the reverb would leave 7F at clock 23 and every
frame would start 24 clocks (2 crystal cycles) late (the gate array's answer two crystal cycles late against the
emulator: `hdl/d550/README.md` 4.1 row 21).

The LA32's slot 0 clock 0 is the first clock of the reverb's step 00 (its `frame_start` is the reverb's `frame_sync and
step_ce`, the last clock of step 7F, `hdl/la32/README.md` 1.3); the chorus's word 00 is the reverb's step 00 (it samples
`frame_sync` with its `step_ce`). The sound cores are held in reset while `boot` = 1 (`docs/system.md` 7.1 step 2) and
released with `rst_snd`.

## 4. The chain's record and its reference

The order in which the chain's words of one frame are recorded and checked, by the debug port (its BLK
record's running CRC32, `hdl/vhla_synth/rtl/vhla_synth_dbg.vhd`): 12 words, the LA32's four (`la_word` 0-3, latched in the
frame's last clock), Y3a and Y3b (the reverb's `dcbus` at `y3a_stb` / `y3b_stb`), the chorus's `out_l`, `out_r`, the
reverb's `dac_lower` bits 15-0 and bits 19-16 sign-extended, `dac_upper` likewise. CRC32 (zlib, each word low byte
first): the LA32's over words 0-3, the reverb's over 4, 5, 8-11, the chorus's over 6, 7.

The reference `tools/s5chain.cpp` joins the reverb's step machine (`model/emu/mb87126_step.h`) and the chorus's ROM
interpreter (`model/emu/mb87137_rom.h`) frame by frame as the cores are (2), and checks the ROM's reads against that at
its start (a word that reads `x_lo` before 39 or `x_up` after 79 stops it). The models are the blocks' judges (their
gates); the tool only joins them and adds the chorus writes inside a frame where the core takes them (`README.md` 6.3).

## 5. The audio output (`vhla_synth_audio`)

- `audio_out` (`hdl/audio_out`) on `clk_ao`, on the reverb's `dac_lower` / `dac_upper` and their strobes, its mode
  inputs `mode_raw`, `mode_nooffs`, `boot_done` (XSMT), `gain` (the volume, Q1.16, from `hdl/vol_pot`; 65536 = unity
  when left open), `sync_err` out. Its `mclk` stays inside (no pin: the PCM5102 makes its clock from BCK).
- **The pad registers** `bck_q`, `lrck_q`, `dout_q`, `xsmt_q`: one register each on `clk` behind `audio_out`'s own output
  registers; each drives its pin and the debug port's I2S decoder. Not packed into the IOB (a register
  with a fabric load cannot be).
- Ports: `clk`, `clk_ao` (both `clk` in the instrument), `rst_ao` (`audio_out`'s reset, synchronous on `clk_ao`; here `rst or boot`), `rst_sys` (the system's `rst`,
  read by FAULT 5 only).
- **Generic `FAULT`** (planted faults; 0 in the instrument): 4 DOUT one bit clock late (a register that takes DOUT at BCK's rise: the shifter
  out of step with the word clock); 5 XSMT from `not rst` (the form `docs/system.md` 7.5 rules out: high in boot mode,
  low again in the done's `rst` pulse); 6 the two channels exchanged at `audio_out`'s inputs, word and strobe. A first
  form of 6 (LOWER fed the reverb's UPPER word at LOWER's strobe) was too weak: the chips put LOWER a frame behind
  UPPER for one sound, so the word it took equalled LOWER for the first 280 frames of the test's note start.
- The debug port's I2S decoder (`rtl/vhla_synth_dbg.vhd`): at each BCK rise DOUT is shifted in; a rise at which LRCK differs
  from its value at the previous rise ends the slot of that previous value (I2S: a slot's last bit comes one bit clock
  after the LRCK edge, `docs/system.md` 7.5).
- `audio_out` takes 2 RAMB18 (the sample buffer 128 × 25 and the coefficient ROM 288 × 18).

## 6. The audio output's reset and XSMT

Frame k starts at clock 3 072 k behind `rst`'s end = crystal cycle 375 k (3). **`audio_out` is
released with `rst`** (its count c = 0 in clock 0, the first clock of the reverb's step 00 of frame 0), not with
`rst_snd` (the reverb's reset, one clock earlier): its frame windows (`hdl/audio_out/README.md` 1.2: frame k = clocks
[3 072 k, 3 072 k + 3 071] of its own count) are then exactly the reverb's frames, the DAC strobes sit in clocks 74
(LOWER) and 1 610 (UPPER) of each (measured in the former chain bench), and every third LRCK fall is
a frame start; the LRCK fall reaches the pad register in frame-phase clock 2 mod 1 024 (`audio_out`'s register and the
pad register). With `rst_snd` the words would be the same bits one clock earlier.

`audio_out` is held while `boot` = 1 (`docs/system.md` 7.1 step 2) and by the done's `rst` pulse. In the one clock
between `boot`'s fall and `rst`'s rise (`hdl/boot` drops `boot` and pulses `done` in one clock, `vhla_synth_clkgen` raises
`rst` in the next) it counts one clock and is reset again: no word leaves in it. Its mode bits are taken while the
reset is high: the done's pulse takes FC09's final value (held through the pulse, `docs/system.md` 7.4).

**XSMT** (`audio_out`'s, `boot_done` registered, no reset) rises at the pin two clocks behind `boot`'s fall, before the
`rst` pulse, during which `audio_out` holds BCK, LRCK and DOUT low for one frame (31.25 µs) with the DAC already
unmuted. Whether that clicks is a DAC property ([O]: section 10 item 2); listened to with the
PCM5102 board wired, it gave no click (8), so XSMT's timing stays as built.

## 7. The audio pins and the DAC board (`audio.xdc`)

**The four signal pins of J2 next to the serial pins** (J2-1 RxD, J2-2 TxD, J2-5 ground),
in J2's order for BCK, LRCK, DOUT, XSMT. Read from the module's schematic `SCH-TE0890-01-25-1C.PDF`
(Trenz Electronic's download for the module, outside the repository) as `hdl/boardtest/README.md` "Pins" says: page 2
("A-Headers", J2 pin → port: rendered at 200 dpi and read on the drawing), page 3 (bank 14, port → ball and pin
function: rendered at 400 dpi, the ball names and net labels on one row above each pin's line and the function names
half a row lower paired by order, not by eye: in bank 14's left column the 22 balls E11, M10, B11, B12, D10, C10, B10,
A10, A12, A13, B13, B14, C11, C12, F12, E12, D12, D13, G14, F14, F13, E13 against the 22 functions IO_0, IO_25, L1P ...
L10N in order; checked against the known pairs C10 = IO_L2N_T0_D03 and C11 = IO_L6P_T0_FCS_B of the serial and flash pins), then
confirmed against Vivado's package data (the build writes its own `pins.rpt`).

| Signal | Port | Header pin | Ball | Function (schematic = Vivado) | Bank |
|---|---|---|---|---|---|
| `i2s_bck` | PORT_H2 | J2-3 | D12 | IO_L8P_T1_D11_14 | 14 (3.3 V) |
| `i2s_lrck` | PORT_H3 | J2-4 | E13 | IO_L10N_T1_D15_14 | 14 |
| `i2s_dout` | PORT_G0 | J2-6 | F14 | IO_L9N_T1_DQS_D13_14 | 14 |
| `dac_xsmt` | PORT_G1 | J2-7 | E12 | IO_L7N_T1_D10_14 | 14 |

None of the four is unsuitable: the D-functions are the BPI configuration data pins, unused in the SPI x1
configuration (`base.xdc`), so they are plain I/O after configuration; none is the clock pin that
decision 6.0.4 (a) keeps free (J2-11, PORT_F0, ball H13). The module ties PUDC_B (ball B10) high through R4 (1 k; R5 to
ground not fitted): the pull-ups are off during configuration, so XSMT floats until the design drives it and the
carrier's pull-down holds the DAC muted (6.0.4 (c); Xilinx UG470 v1.17, PDF p. 22: "When PUDC_B is High, internal pull-up resistors are disabled on
each SelectIO pin").
LVCMOS33, 8 mA, slow slew.

**Wiring to the PCM5102 board** (the board's pin names as the common PCM5102A modules print them, [O]: check the
board's own silk screen):

| TE0890 | PCM5102 board | Note |
|---|---|---|
| J2-3 (`i2s_bck`) | BCK | |
| J2-4 (`i2s_lrck`) | LCK (LRCK) | low = left = LOWER |
| J2-6 (`i2s_dout`) | DIN | |
| J2-7 (`dac_xsmt`) | XSMT | **many boards bridge XSMT to 3.3 V with a solder jumper ("H")**: open that bridge first, or the FPGA's output drives against the supply; a 10 k pull-down from XSMT to ground (the carrier's, 6.0.4 (c)) keeps the DAC muted while the FPGA is not configured |
| J2-5 or J2-15 (ground) | GND, and SCK | SCK at ground: the DAC makes its clock from BCK (decided for the clone) |
| J2-10 (3.3 V) or J2-20 (5 V) | VIN | as the board's regulator wants ([O]) |
| (on the DAC board) | FMT low (I2S), FLT low (normal latency), DEMP low (no de-emphasis) | the board's solder jumpers or pins; [O]: the data sheet was not at hand |

**Timing.** `audio.xdc`: the four audio pins, LVCMOS33, 8 mA, slow slew, and a false path to them. BCK is `clk` / 32 (raw:
/ 48); DOUT and LRCK change in the clock in which BCK falls and the DAC takes them at BCK's rise, half a bit clock
(163 / 244 ns) later; the three come from the pad registers on one clock, so their skew is the routing to three pads
of one bank (a few ns) against that half period (the LCD's reason in `base.xdc`).

## 8. Listening

Heard with the PCM5102 board wired (a demo of an earlier build): no click at the start or
between the passes; both passes alike, the raw 32 kHz pass very slightly rougher (as expected without the
interpolator). XSMT's timing therefore stays as built (6).

What a wrong wiring sounds like: nothing (DOUT or XSMT not connected, XSMT's jumper on the DAC board still at its own
pull-up or pulled low, the DAC without supply); noise, clicks or a wrong pitch (BCK and LRCK exchanged, LRCK on DIN);
one side only (a channel lost after the DAC). Silence also when the boot failed (XSMT stays low): the LCD names the
failure.

## 9. The PCM images (`tools/pcmimages.py`)

The PCM ROMs (inputs outside the repository, `D50-PCM-ROM-A-IC30.bin` and `D50-PCM-ROM-B-IC29.bin`) are each a 512 KiB dump of a
256 KiB chip read twice (`docs/pcm_rom.md`). `pcmimages.py OUTDIR` checks that the two halves are equal (it stops
otherwise) and writes the chips: `s2_pcma.bin`, `s2_pcmb.bin` (256 KiB each; CRC32 1461c0fb and e50599bf) and their
first 8 KiB, `s2_pcma8k.bin`, `s2_pcmb8k.bin` (the benches'). The boot loads PCM A to HyperRAM 040000H and PCM B to 080000H
(`docs/system.md` 6.2: the LA32's byte address unchanged). They are flash data only: no PCM byte is in the bitstream
(`README.md` 8.3).

## 10. Limits and open marks

1. **`mclk` has no pin**: the PCM5102 makes its clock from BCK (SCK at ground, decided for the clone); a transmitter
   that needs a master clock would need one more pin (`docs/system.md` 7.5).
2. **Assumed DAC properties** ([O]: the PCM5102 data sheet was not at hand; nothing was fetched): FMT low = I2S
   with one BCK of delay, the MSB first; 24 bits in a 32-bit slot (64 BCK per frame) accepted at 32 and 48 kHz; with SCK
   at ground the internal PLL locks to BCK = 64 fs (2.048 / 3.072 MHz); XSMT low = soft mute, high = play, a logic
   input at 3.3 V; what the part does when BCK stops (boot mode, the done's one-frame `rst` pulse with XSMT already
   high): clock-halt detection, re-lock time, whether a click results; FLT / DEMP low = normal filter, no de-emphasis;
   the board's own XSMT pull-up / jumper and its pin names.
