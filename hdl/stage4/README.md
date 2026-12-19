<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `hdl/stage4`: what is left of the fourth-stage top level (the audio output joined, I2S on J2)

This file describes the current state.

Stage 4 was stage 3 with the block `audio_out` (`hdl/audio_out`) on the reverb's DAC words, its I2S lines and XSMT on
four pins of J2 to a PCM5102 DAC board, and a test block that decoded the I2S lines behind the pad registers.
**Retired**: the full design (`hdl/vhla_synth`) replaced it. Stage 4's top level, core, test block, chain
bench, build, board gate, demo and their tools are deleted; what stays here is what the full design shares by reference.

Checks: `docs/checks.md`, level-2 line `synth` (the full design's gates build and test the units below).

## 1. The units and who uses them

| Unit | What it is | Used by |
|---|---|---|
| `rtl/stage4_audio.vhd` | `audio_out` with its volume input and the pad registers of its four pins (2) | `vhla_synth_core` (`u_au`, on `clk`, `FAULT` 0) |
| `stage4.xdc` | the four audio pins and their false path (5, 8.1) | `hdl/vhla_synth/build.tcl`, read after `hdl/stage1/stage1.xdc` |

The Makefile keeps `S4_AU`, `S4_GEN` and `S4_PRE` for the full design. The full design's I2S decoder (`hdl/vhla_synth/rtl/vhla_synth_dbg.vhd`)
follows stage 4's test block's rule: at each BCK rise DOUT is shifted in; a rise at which LRCK differs from its value
at the previous rise ends the slot of that previous value (I2S: a slot's last bit comes one bit clock after the LRCK
edge, `docs/system.md` 7.5).

## 2. `stage4_audio`

- `audio_out` (`hdl/audio_out`) on `clk_ao`, on the reverb's `dac_lower` / `dac_upper` and their strobes, its mode
  inputs `mode_raw`, `mode_nooffs`, `boot_done` (XSMT), `gain` (the volume, Q1.16, from `hdl/vol_pot`; 65536 = unity
  when left open), `sync_err` out. Its `mclk` stays inside (no pin: the PCM5102 makes its clock from BCK).
- **The pad registers** `bck_q`, `lrck_q`, `dout_q`, `xsmt_q`: one register each on `clk` behind `audio_out`'s own output
  registers; each drives its pin (and in stage 4 also the test block's decoder). Not packed into the IOB (a register
  with a fabric load cannot be).
- Ports: `clk`, `clk_ao` (the full design: both `clk`, the instrument's form; stage 4 gave `clk_ao` through a BUFGCE, section
  6), `rst_ao` (`audio_out`'s reset, synchronous on `clk_ao`; the full design: `rst or boot`), `rst_sys` (the system's `rst`,
  read by FAULT 5 only).
- **Generic `FAULT`** (0 in the full design): 4 DOUT one bit clock late (a register that takes DOUT at BCK's rise: the shifter
  out of step with the word clock); 5 XSMT from `not rst` (the form `docs/system.md` 7.5 rules out: high in boot mode,
  low again in the done's `rst` pulse); 6 the two channels exchanged at `audio_out`'s inputs, word and strobe. A first
  form of 6 (LOWER fed the reverb's UPPER word at LOWER's strobe) was too weak: the chips put LOWER a frame behind
  UPPER for one sound, so the word it took equalled LOWER for the first 280 frames of the test's note start.

## 3. Clocks, reset, XSMT

Frame k starts at clock 3 072 k behind `rst`'s end = crystal cycle 375 k (`hdl/stage3/README.md` 3). **`audio_out` is
released with `rst`** (its count c = 0 in clock 0, the first clock of the reverb's step 00 of frame 0), not with
`rst_snd` (the reverb's reset, one clock earlier): its frame windows (`hdl/audio_out/README.md` 1.2: frame k = clocks
[3 072 k, 3 072 k + 3 071] of its own count) are then exactly the reverb's frames, the DAC strobes sit in clocks 74
(LOWER) and 1 610 (UPPER) of each (measured exactly in stage 4's chain bench), and every third LRCK fall is
a frame start; the LRCK fall reaches the pad register in frame-phase clock 2 mod 1 024 (`audio_out`'s register and the
pad register). With `rst_snd` the words would be the same bits one clock earlier.

`audio_out` is held while `boot` = 1 (`docs/system.md` 7.1 step 2) and by the done's `rst` pulse. In the one clock
between `boot`'s fall and `rst`'s rise (`hdl/boot` drops `boot` and pulses `done` in one clock, `stage3_clkgen` raises
`rst` in the next) it counts one clock and is reset again: no word leaves in it. Its mode bits are taken while the
reset is high: the done's pulse takes FC09's final value (held through the pulse, `docs/system.md` 7.4).

**XSMT** (`audio_out`'s, `boot_done` registered, no reset) rises at the pin two clocks behind `boot`'s fall, before the
`rst` pulse, during which `audio_out` holds BCK, LRCK and DOUT low for one frame (31.25 µs) with the DAC already
unmuted. Whether that clicks is a DAC property ([O]: section 12 item 2); listened to with the
PCM5102 board wired, it gave no click (9.3), so XSMT's timing stays as built.

## 4. Memory

`audio_out`'s 2 RAMB18 (the sample buffer 128 × 25 and the coefficient ROM 288 × 18), part of `docs/system.md` 6.0.2's
80 for the instrument.

## 5. Pins (`stage4.xdc`)

**The four signal pins of J2 next to the serial pins** (J2-1 RxD, J2-2 TxD, J2-5 ground),
in J2's order for BCK, LRCK, DOUT, XSMT. Read from the module's schematic `SCH-TE0890-01-25-1C.PDF`
(Trenz Electronic's download for the module, outside the repository) as `hdl/boardtest/README.md` "Pins" says: page 2
("A-Headers", J2 pin → port: rendered at 200 dpi and read on the drawing), page 3 (bank 14, port → ball and pin
function: rendered at 400 dpi, the ball names and net labels on one row above each pin's line and the function names
half a row lower paired by order, not by eye: in bank 14's left column the 22 balls E11, M10, B11, B12, D10, C10, B10,
A10, A12, A13, B13, B14, C11, C12, F12, E12, D12, D13, G14, F14, F13, E13 against the 22 functions IO_0, IO_25, L1P ...
L10N in order; checked against the known pairs C10 = IO_L2N_T0_D03 and C11 = IO_L6P_T0_FCS_B of stage 1), then
confirmed against Vivado's package data (stage 4's build a084a2f4, the run of 2026-12-06; the full design's build writes its own
`pins.rpt`).

| Signal | Port | Header pin | Ball | Function (schematic = Vivado) | Bank |
|---|---|---|---|---|---|
| `i2s_bck` | PORT_H2 | J2-3 | D12 | IO_L8P_T1_D11_14 | 14 (3.3 V) |
| `i2s_lrck` | PORT_H3 | J2-4 | E13 | IO_L10N_T1_D15_14 | 14 |
| `i2s_dout` | PORT_G0 | J2-6 | F14 | IO_L9N_T1_DQS_D13_14 | 14 |
| `dac_xsmt` | PORT_G1 | J2-7 | E12 | IO_L7N_T1_D10_14 | 14 |

None of the four is unsuitable: the D-functions are the BPI configuration data pins, unused in the SPI x1
configuration (`hdl/stage1/stage1.xdc`), so they are plain I/O after configuration; none is the clock pin that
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

## 6. The stepped test mode (deleted)

Stage 4 ran `audio_out` on a BUFGCE of `clk` that its test block stopped while the chain stood between stepped frames,
so that `audio_out`'s own count saw only the clocks of the frames that ran. That clock, the test block and the hold
are gone with the design; in the full design `clk_ao` is `clk`.

## 7. Planted faults

The `FAULT` values of `stage4_audio` are in section 2. Stage 4's chain bench and board plants that used them are
deleted; the full design sets 0.

## 8. Constraints

### 8.1 The audio pins' timing

`stage4.xdc`: the four audio pins (5), LVCMOS33, 8 mA, slow slew, and a false path to them. BCK is `clk` / 32 (raw:
/ 48); DOUT and LRCK change in the clock in which BCK falls and the DAC takes them at BCK's rise, half a bit clock
(163 / 244 ns) later; the three come from the pad registers on one clock, so their skew is the routing to three pads
of one bank (a few ns) against that half period (the LCD's reason in `stage1.xdc`).

## 9. On the board

### 9.3 Listening

Heard with the PCM5102 board wired (stage 4's demo, deleted): no click at the start or
between the passes; both passes alike, the raw 32 kHz pass very slightly rougher (as expected without the
interpolator). XSMT's timing therefore stays as built (3).

What a wrong wiring sounds like: nothing (DOUT or XSMT not connected, XSMT's jumper on the DAC board still at its own
pull-up or pulled low, the DAC without supply); noise, clicks or a wrong pitch (BCK and LRCK exchanged, LRCK on DIN);
one side only (a channel lost after the DAC). Silence also when the boot failed (XSMT stays low): the LCD names the
failure.

## 12. Limits and open marks

1. **`mclk` has no pin**: the PCM5102 makes its clock from BCK (SCK at ground, decided for the clone); a transmitter
   that needs a master clock would need one more pin (`docs/system.md` 7.5).
2. **Assumed DAC properties** ([O]: the PCM5102 data sheet was not at hand; nothing was fetched): FMT low = I2S
   with one BCK of delay, the MSB first; 24 bits in a 32-bit slot (64 BCK per frame) accepted at 32 and 48 kHz; with SCK
   at ground the internal PLL locks to BCK = 64 fs (2.048 / 3.072 MHz); XSMT low = soft mute, high = play, a logic
   input at 3.3 V; what the part does when BCK stops (boot mode, the done's one-frame `rst` pulse with XSMT already
   high): clock-halt detection, re-lock time, whether a click results; FLT / DEMP low = normal filter, no de-emphasis;
   the board's own XSMT pull-up / jumper and its pin names.
