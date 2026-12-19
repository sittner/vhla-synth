<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `audio_out`: 20 Hz high pass, 3 : 2 interpolator, I2S (48 kHz and raw 32 kHz)

This file describes the current state.

The block after the three sound chips (`docs/system.md` 6.0.4 (b), 7.5). It is the only
place where the clone's output is not the original's bits: the original's analog path (hold, TFB-3, treble boost,
2.2 µF coupling: `docs/hardware.md`, "Analog output chain") is replaced by a digital 20 Hz high pass, a 3 : 2
interpolator whose response follows the instrument's response as the A/B against the real D-550 measured it
(section 4.2), and I2S. Raw mode sends the reverb core's DAC words as they are, at 32 kHz (no
filter: neither the high pass nor the interpolator touches them).

The sources it rests on: `docs/system.md` 6.0.4 (b), 7.1, 7.3.2, 7.4 (FC09), 7.5, 8.1; `docs/hardware.md` "Analog
output chain" and "Measured total"; the A/B measurement (`model/tools/audio_out/ab_treble_2026-12-07.json`,
`ab_treble_2026-12-07_top.json`); the reverb core's DAC words (`hdl/mb87126`); the emulator's output high pass
(`model/emu/d550.cpp`, `y = a (y + x - x1)`).

## 1. What the block is

### 1.1 The files

| File | Content |
|---|---|
| `coef.txt` | the 288 coefficient words h[0 … 287] (Q1.17; h[287] = 0), committed: the source of the ROM and the model |
| `ref/coef_2026-11-30.txt` | the words of the set before the A/B measurement (the one the measurement heard): the base of the target and the plant of the rule (section 4.2); never loaded into the ROM |
| `tools/gen_coef.py` | `design`: weighted least squares + Lawson's reweighting on the 192 kHz grid (numpy, run once); `check`: the achieved response of the integer words against every row of section 4.2 (fails outside), the rule per measured bin and its plant (the reference words must fail it), and the ROM package `build/hdl/audio_out/audio_out_coef_pkg.vhd` (address 48 p + j = h[p + 6 j]) |
| `model/tools/audio_out/ab_treble_2026-12-07.json`, `ab_treble_2026-12-07_top.json` | the measurement: clone less D-550 per 250 Hz bin, the gain below 2 kHz removed; the first to 15 375 Hz (the A/B record's), the second 15 625 and 15 875 Hz (`model/tools/audio_out/ab_top.py` from the same take, harmonics ≥ 15 dB above both floors on all four channels) |
| `model/tools/audio_out/audio_out.py` | the bit-exact model (integer only in the signal path): high pass, interpolator with the offset switch, raw mode; `run IN OUT` on word pairs or a WAV; `checks` = gate 1 |
| `rtl/audio_out.vhd` | the block: input latches, the high pass (3 clocks per word, no product), the sample buffer (128 × 25, block RAM), the coefficient ROM (288 × 18, block RAM), the products (A, B, M, P registers with enables: one DSP48), round and saturate, the I2S counters and the 64-bit frame, MCLK, XSMT, `sync_err` |
| `rtl/audio_out_wrap.vhd` | the unit section 3 counts (the memories are inside the block) |
| `tb/tb_audio_out.vhd` | one process: clock, strobes from a file at the reverb's times (or at random clocks inside the frame), the I2S decoder, the period / slot / XSMT / `sync_err` checks |
| `tools/tbrun.py` | the model's checks (gate 1), the VHDL against the model word for word decoded from the I2S pins (gate 2), the I2S timing (gate 3), the volume runs |

The circuit is written for simulation speed with the same function (GHDL pays per signal event): the products run
with clock enables (A, B, M, P loaded only while the 96 products run), registers are assigned only when they change,
the buffer and coefficient addresses are counters, the ROM is a constant of `signed` words.

### 1.2 Ports and the contract with the reverb core

**Ports:** `clk`, `rst` (synchronous; the mode bits are taken while it is high), `dac_lower`, `dac_lower_stb`,
`dac_upper`, `dac_upper_stb` (20-bit signed, one-clock strobes: the reverb core's ports), `mode_raw` (FC09 bit 0),
`mode_nooffs` (FC09 bit 1), `boot_done`, `gain` (the volume, Q1.16, 17 bits; default 65536 = unity, words
unchanged; section 4.5), `i2s_bck`, `i2s_lrck`, `i2s_dout`, `mclk` (256 fs), `xsmt`, `sync_err`
(sticky; the top level may leave it open or show it on a LED). Generic `BHALF` (16 in the clone; see workaround 1).

- `dac_lower`, `dac_upper`: 20-bit two's complement, each with a one-clock strobe, once per 32 kHz frame. In the
  reverb core LOWER is stored in step 03, UPPER in step 43: 64 steps = 1536 system clocks = half a frame apart.
- One frame = 3072 clocks of 98.304 MHz; one 48 kHz word = 2048 clocks; 6144 clocks = 2 input frames = 3 output
  words (the whole pattern).
- **The contract** (the only thing the block assumes about its neighbour; [O] as a convention of this block): the
  words of frame k (k = 0, 1, ... from the end of `rst`) are strobed inside frame k, i.e. in clocks
  [3072 k, 3072 k + 3060] (12 clocks before the frame's end: the high pass writes a word 4 clocks after its strobe, both channels in
  the same clock 8). In the instrument (`hdl/vhla_synth`) `audio_out` leaves `rst` in the
  first clock of the reverb's step 00 of frame 0 (the reverb's own reset `rst_snd` ends one clock earlier: `system.md`
  7.1 step 2), so its frame k is the reverb's frame k, and the reverb strobes in clocks 74 (LOWER) and 1 610 (UPPER) of
  each frame (measured exactly in the joined design's simulation). A strobe at any other time
  inside its frame gives the same output bits (the testbench shows it: gate 2's noise case); a word outside its frame is a wiring
  error and sets `sync_err` (sticky until `rst`).

## 2. The gates

Checks: `docs/checks.md`, level-2 lines `chorus-audio` (gate 1: the coefficients against section 4.2 and the model's
own checks) and `audio-volume` (the volume, section 4.5). What the checks establish is written into the rules they
support (sections 4.1, 4.2, 4.5).

## 3. Limits and the synthesis numbers

The block's own synthesis (Vivado 2026.1, out of context, xc7s25ftgb196-1, 10.173 ns; `audio_out_wrap` as the unit;
the bounds are `docs/system.md` 6.0.3's budget, FF and DSP48 raised for the volume), the synthesis run of 2026-12-14, with
the volume and the refitted words: **411 LUT (250 – 600), 506 FF (200 – 600), 2 RAMB18 (1 – 2), 2 DSP48 (2), WNS
+3.477 ns (≥ +2)**; the worst path: `hch` → the high-pass sum `s_r` (6.7 ns). Before the volume: 391 /
438 / 2 / 1, +3.786 ns. In the whole design the block is counted by `make bitfile`
(`build/hdl/vhla_synth/reports/util_hier6.rpt`, instance `u_ao`). The latency is 797 µs (the filter 745 µs + 52 µs of the
contract's margin).

The volume (section 4.5) adds one DSP48 (the budget row's 1 becomes 2), the gain and operand registers
and the operand select and rounding: about 20 LUT and 68 FF against the run of 2026-11-30 (the refitted pole's
saving included).

The estimate written before coding (the measured LUT and FF are above it: the issue logic and the period comparisons,
the 64-bit I2S frame register and the high pass's pipeline registers it left out):

| Part | LUT | FF | RAMB18 | DSP48 |
|---|---|---|---|---|
| high pass: 36-bit adder pair, state and x1 select (2 channels, one datapath) | 90 | 2 × 33 + 2 × 20 + 20 (latch) | | |
| sample buffer 128 × 25 | (0) | | 1 | |
| coefficient ROM 288 × 18 | | | 1 | |
| MAC: address counters, rounding constant, P select | 30 | 30 | | 1 (A, B, M, P registers) |
| round, saturate, result registers | 40 | 2 × 24 | | |
| counter `c`, phase / k counters, mode latch, BCK / LRCK / MCLK, sync check | 50 | 40 | | |
| I2S shift register (2 × 24 in, 32-bit slot) and raw holds | 50 | 32 + 2 × 20 | | |
| **sum** | **≈ 260** | **≈ 330** | **2** | **1** |
| budget (`system.md` 6.0.3) | 250 – 600 | 200 – 450 | 1 – 2 | 1 |

Timing: the critical paths are the 36-bit high-pass adder (one level since the pole 1 − 1/256: Y + bias, then the sum) and the 24-bit saturation
after P; both are short against 10.17 ns. If the buffer goes to distributed RAM instead: + about 70 LUT, − 1 RAMB18.

## 4. Reference

### 4.1 The signal chain with word widths (48 kHz mode)

| Point | Width | Content |
|---|---|---|
| input x | 20 bit signed | the DAC word, latched on its strobe |
| high-pass state Y | 33 bit signed: 21 integer + **12 fractional** | per channel, one update per input word |
| high-pass adder | 36 bit | Y + bias (t = that >> 8) and Y − t + (x − x1) · 2^12 |
| buffer word v | 25 bit signed: 21 integer + 4 fractional | (Y + 2^7) >> 8; the DSP's A port |
| coefficient h | 18 bit signed, Q1.17 (all \|h\| < 1) | the DSP's B port |
| product | 43 bit (21 fractional) | A × B |
| accumulator | 48 bit (the DSP's P) | 2^16 + Σ of 48 products |
| output w | 24 bit signed | sat24((2^16 + Σ) >> 17): the 20-bit input scale in the top 20 bits |

**High pass** (first order, as the emulator's, before the interpolator, 32 kHz):
`Y := Y − t + (x − x1) · 2^12` with `t = (Y + (Y ≥ 0 ? 255 : 0)) >> 8` (arithmetic shift), i.e. the pole
a = 1 − 1/256 and the product c Y rounded **away from zero**.
- Corner: f = −ln(1 − 1/256) · 32000 / 2π = **19.93 Hz** (the emulator: the same pole). The instrument's coupling
  measures **19.65 Hz left, 20.05 Hz right** (the A/B of 2026-12-07 evening: 2092 lines below
  150 Hz of three takes, the clone's then 24.87 Hz pole taken as built; the DAC board is DC-coupled,
  as a photograph of the board shows). With 1/256 a
  take's lines agree to −0.07 dB at 20 – 32 Hz and −0.26 dB at 12 – 20 Hz (before: −1.0 and −1.5 dB). c = 2^-8 is one
  shift: no product, so the high pass needs neither the DSP nor its schedule.
- Transfer function (1 − z^-1) / (1 − a z^-1); its gain rises above 1 from about 360 Hz to +0.021 dB at 16 kHz (the
  emulator's has an extra factor a: −0.021 dB at 16 kHz). Included in the response check (section 4.2).
- **No limit cycle, no DC residue:** with x constant, Y > 0 gives 1 ≤ t ≤ Y, so 0 ≤ Y − t < Y (and symmetrically
  for Y < 0): Y falls strictly to exactly 0. Round to nearest would instead stick at any |Y| < 102 (0.5 / c), floor
  at 0 < Y < 205. Time to 0 from the largest state: about 205 · ln(2^32 / 205) + 205 ≈ 3700 words (0.12 s). The
  model's check: a DC input of +300000 / −524288 gives exactly 0 after 4806 / 4976 output words (100 / 104 ms).
- **Noise:** each update errs by less than one state LSB (2^-12 of an input LSB); the recursion's gain to an error
  is Σ a^n = 1 / c = 204.8, so the accumulated error is below 204.8 · 2^-12 = **0.05 input LSB at any time** (a
  bound, not an average). The input's own quantisation is ±0.5 LSB: the high pass adds no noise above the 20-bit
  floor. (With 8 fractional bits the bound would be 0.8 LSB: too coarse.)
- **Range:** the impulse response is h[0] = 1, h[n] = −c a^(n−1): Σ|h| = 2, so |Y| < 2^20 input LSB (x in
  [−2^19, 2^19 − 1]: y < 2^19 − 1 + 2^19 + 0.05). 21 integer bits; the buffer word (Y + 2^7) >> 8 fits 25 bits
  without saturation. The model asserts both. The words the firmware makes use far less of the range: 10 s of music
  (patches 0 and 12 of PN-D50-00, chords and a melody, an emulator run of 2026-11-30) stayed within |LOWER| ≤ 169 851,
  |UPPER| ≤ 180 987, their DC included.

**Interpolator** (polyphase FIR on a 192 kHz grid: 6 up, 4 down; both channels through one multiplier):
- Input word k of LOWER sits at grid position 6k, of UPPER at 6k + 3q (q = 1: the half-sample offset, 3 grid units
  = 15.625 µs, as the original's two sample-and-holds, `system.md` 6.0.4 (b); q = 0 when FC09 bit 1 is set). Output
  word m sits at 4m + 10 (the latency of 10 grid units = 52.1 µs is what the contract needs, section 4.3).
- w[m] = Σ_{j=0}^{L−1} h[p + 6j] · v[k − j] with n = 4m − 10 − 3q, k = floor(n / 6), p = n mod 6; L = 48 taps per
  phase, h a 6L − 1 = 287-tap linear-phase prototype (h[287] = 0). Without the offset UPPER uses the even phases
  (0, 2, 4) like LOWER; with it the odd ones (1, 3, 5): the same coefficients at another phase, as decided.
- Rounding: once, at the end (+ 2^16 before the shift: round half up; a tie needs the low 17 bits = 2^16 exactly);
  saturation to 24 bits once, at the end. No intermediate rounding inside the sum.
- Accumulator range: |v| < 2^24 (units 2^-4), Σ_j |h[p + 6j]| ≤ 1.997 (printed by the generator; 1.3 estimated before the design), so
  |Σ| < 2^24 · 2 · 2^17 = 2^42: 48 bits leave 6 bits unused, the sum never wraps (the check fails above Σ|h| = 3). A full-scale square (high pass output up to
  2 × full scale, the filter's overshoot on top) saturates at the output and never wraps; a full-scale sine does not
  saturate at all because the highest total gain is kept at or below −0.1 dB (section 4.2). The model's checks on
  the committed words: full-scale sines at 1 kHz, at the response's maximum (7 750 Hz), 10 and 15 kHz peak at
  ≤ 8 262 999 < 2^23 with the accumulator ≤ 2^40.1; full-scale squares saturate at both ends with the accumulator
  ≤ 2^40.9 < 2^47; the delay UPPER − LOWER is 0.000 µs without the offset and +15.625 µs with it.
- Output noise: the buffer rounding (2^-5 LSB), the final rounding (2^-5 LSB of the input) are 24 and 30 dB below
  the input's quantisation: nothing above the 20-bit floor.

**Raw mode** (FC09 bit 0): no high pass, no filter. w = x << 4; the I2S frame k + 1 (clocks [3072 (k + 1),
3072 (k + 2))) carries LOWER and UPPER of frame k.

**FC09 bit 1 (no offset)** changes only q for UPPER: the phases it uses and its k. Both bits are taken at `rst`
(sampled while `rst` is high) and held: a mode change takes effect at the next reset only.

### 4.2 The filter's specification

All levels of the total response (high pass × interpolator, at the 48 kHz output, for a channel's own input), in dB
relative to the input.

**The target** (`gen_coef.py`, `target_db`): T(f) = A_ref(f) − D(f) + G, where A_ref is the achieved total response
of `ref/coef_2026-11-30.txt` (the set in the build the A/B heard: build 94a0a348, 48 kHz with the offset, its
flash's settings byte 00H), D the measured difference clone less D-550 (the mean of both sides, linear between the
250 Hz bins of `ab_treble_2026-12-07.json` and `ab_treble_2026-12-07_top.json`, held below 125 Hz and above
15 875 Hz) and **G = −1.45 dB** the scale that keeps the highest total gain at or below −0.1 dB. The clone then equals
the instrument up to one gain. The measurement is the instrument's whole analog chain against the clone's whole chain
through a PCM5102 board, both recorded on one interface (2026-12-07).

**The rule as a test** (`gen_coef.py check`, `rule`): for every measured bin, (achieved − A_ref) + D, less its mean
over the bins below 2 kHz (the data's own normalisation; it must equal G within 0.05 dB), within ±0.1 dB from 250 Hz
to 11 kHz and ±0.3 dB from 11 to 14 kHz (the brief's figures), ±0.5 dB from 14 to 15.4 kHz and ±1.0 dB at 15.625 /
15.875 kHz (this README's, from the bins' scatter: [O]). The reference words must fail it (the plant, run in every
check).

| Band | Requirement | Why |
|---|---|---|
| 20 Hz – 11 kHz | the target within **±0.1 dB** (dense grid) and the rule ±0.1 dB per bin from 250 Hz | the A/B, repeatable to 0.1 dB up to 11 kHz (bins' scatter 0.01 – 0.17 dB); below 250 Hz only the 125 Hz bin (+0.02 dB, scatter 0.065) is measured, the high pass decides there and is unchanged |
| 11 – 14 kHz | the target within ±0.3 dB, the rule ±0.3 dB | bins' scatter 0.07 – 0.42 dB (C2's harmonics near their floor); the notes C3 – C6 agree within 0.1 – 0.2 dB |
| 14 – 15.375 kHz | the target within ±0.5 dB, the rule ±0.5 dB | the bins' scatter 0.13 – 0.51 dB; C3 – C6's harmonics there are 25 – 55 dB above both floors and agree within 0.3 – 0.5 dB [O] |
| 15.375 – 15.875 kHz | the target within ±1.0 dB, the rule ±1.0 dB | `ab_treble_2026-12-07_top.json` (11 harmonics each, scatter 0.19 / 0.51 dB, right less left 0.5 dB) [O] |
| 15.875 – 17.5 kHz | no requirement except below the 15.875 kHz level | nothing measured above 15.9 kHz; the transition |
| headroom | the highest total gain below 16 kHz **≤ −0.1 dB** | no full-scale sine saturates (gate 1). Its price: the whole output is 1.45 dB quieter than the reference set's (1 kHz at −1.60 dB); the clone's absolute level is the DAC board's anyway |
| **17.5 – 32 kHz** (grid) | **≥ 60 dB** attenuation | the images 32 − f of the input band (f = 14.5 … 0 kHz) land at **16 – 24 kHz** of the 48 kHz output (32 − f itself below 24 kHz, 16 + f above it after the decimation), above everything known of the original. 60 dB is far below what the original's own analog path left of its images (a 32 kHz hold and a passive filter "steep above 15.5 kHz") and buys the narrow transition with 48 taps |
| **32 – 96 kHz** (grid) | **≥ 90 dB** | the images 32 + f and 64 − f land at **16 − f** of the output, i.e. inside the audible band, as inharmonic aliases. The proposal from the 20-bit input: a full-scale component's alias at −90 dBFS sits below the 16-bit floor (−98 dBFS for a sine) of the LA32 words the 20-bit DAC words are made from, and at the noise floor of the original's 16-bit PCM54 converter; the 20-bit words' own floor (−122 dB) would need a coefficient wider than the DSP's 18-bit port (a second product per tap): 18-bit coefficients end at about −95 dB. 7.5's estimate assumed 100 dB everywhere from 17.5 kHz: that would cost about 100 taps per phase for nothing that lands in the audible band |
| 96 kHz | the prototype's band edge | |

**The achieved response** of `coef.txt` (`gen_coef.py check`; the total response, high pass included, in dB against
the input):

| f / Hz | 20 | 100 | 1000 | 3000 | 5000 | 8000 | 10000 | 11000 | 12000 | 13000 | 14000 | 15000 | 15375 | 15875 | 16000 | 17000 | 17500 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| measured clone less D-550 | +0.02 | +0.02 | +0.03 | −0.42 | −0.92 | −1.41 | −1.35 | −1.16 | −0.94 | −0.60 | −0.51 | +2.89 | +4.49 | +3.42 | – | – | – |
| reference set | −4.23 | −0.42 | −0.11 | −0.15 | −0.09 | −0.11 | −0.14 | −0.16 | −0.42 | −0.89 | −1.52 | −1.95 | −4.46 | −11.96 | −14.6 | −37.3 | −66.0 |
| target | −5.70 | −1.89 | −1.59 | −1.17 | −0.61 | −0.15 | −0.24 | −0.44 | −0.93 | −1.74 | −2.46 | −6.30 | −10.41 | −16.83 | – | – | – |
| achieved | −5.73 | −1.92 | −1.60 | −1.19 | −0.59 | −0.15 | −0.24 | −0.47 | −0.98 | −1.66 | −2.47 | −6.22 | −10.60 | −17.29 | −18.6 | −32.8 | −68.4 |

The rule per measured bin: 250 Hz – 11 kHz **−0.034 … +0.036 dB** (±0.1), 11 – 14 kHz −0.091 … +0.089 (±0.3), 14 –
15.4 kHz −0.186 … +0.175 (±0.5), 15.625 / 15.875 kHz −0.585 / −0.456 (±1.0), the mean below 2 kHz −1.452 dB; the
reference words fail it (250 Hz – 11 kHz −1.455 … +0.092 dB). Dense grid against the target: 20 Hz – 11 kHz −0.036 …
+0.034 dB (±0.1), 11 – 14 kHz ±0.093 (±0.3), 14 – 15.375 kHz −0.189 … +0.173 (±0.5), 15.375 – 15.875 kHz −0.777 …
−0.189 (±1.0); stop band 17.5 – 32 kHz **67.7 dB** (≥ 60), 32 – 96 kHz **90.85 dB** (≥ 90); highest total gain below
16 kHz **−0.133 dB at 7 750 Hz** (≤ −0.1); per phase Σ|h| ≤ 1.997; 287 taps, 48 per phase, 96 products per output
pair; latency 797 µs. On full-scale sines 100 Hz – 15.5 kHz the model measures aliases at 16 − f ≤ −94.1 dB and
images ≤ −68.3 dB where 32 − f ≥ 17.5 kHz.

- **Decided:** the headroom row stays as built (the whole set 1.45 dB lower; no unity gain
  at 1 kHz with saturating sines); the fit reaches 15.875 kHz on the two top bins with their ±1.0 dB, open [O] until a
  second take on the instrument confirms them.
- **Assumed [O]:** D is the mean of both sides; the PCM5102 board's own response and the interface's two input pairs
  (D-550 on inputs 1 + 2, the clone on 3 + 4) are inside it and taken as the instrument's. Their size, as far as the
  data shows it: right less left −0.15 … +0.01 dB up to 11 kHz, −0.08 … +0.23 dB from 11 to 14 kHz, up to +0.25 dB to
  15.4 kHz, +0.5 dB at 15.625 / 15.875 kHz (half of it is the error of fitting the mean). One take of one instrument;
  the patch takes' median agrees.
- Products per output sample: **L = 48** per channel (96 for both) against 2048 clocks: 5 % of the DSP.
- Coefficient width **18 bit** (Q1.17: the largest coefficient is below 1), 288 words (6 phases × 48) in one RAMB18.
- Design method: weighted least squares on a dense frequency grid (linear phase, cosine basis), then Lawson's
  reweighting toward equal ripple, in `tools/gen_coef.py design` (numpy, run once); the coefficients are committed
  as `coef.txt` (integer words: a numpy version must not change the bits). `tools/gen_coef.py check` (part of the
  gates) reads `coef.txt`, prints the achieved response against every row of the table above and fails outside a
  tolerance, runs the rule and its plant, and writes the VHDL package `build/hdl/audio_out/audio_out_coef_pkg.vhd`.
  The design's weights (tolerances 0.004 / 0.01 / 0.01 / 0.02 in the four pass bands, 66 / 100 dB in the stop bands)
  and G are constants of the generator.

### 4.3 The schedule (48 kHz mode)

- One counter `c` over 2048 clocks (48 kHz) or 3072 (raw); `c` = 0 at the end of `rst`.
- **Input:** on a strobe the word is latched; the high pass updates that channel in the next two clocks (no DSP) and
  writes v into the sample buffer (2 channels × 64 words × 25 bits, one write port) at the channel's write pointer.
  LOWER and UPPER never collide in the reverb's timing; if both strobes come in the same clock they are taken one
  after the other.
- **Output word m** is computed during 48 kHz period m − 1 (clocks [2048 (m − 1), 2048 m)) and shifted out in period
  m. At c = 0: the two results of the previous computation go into the I2S shift register, then L products for
  LOWER, then L for UPPER (address → buffer and coefficient memory read → A/B → M → P: about 6 clocks of pipeline):
  about 104 clocks of 2048.
- Why 10 grid units of latency: at the start of period m − 1 (clock 2048 (m − 1)) the frames up to k with 3072 (k +
  1) ≤ 2048 (m − 1) are complete, i.e. k ≤ 2m/3 − 5/3; the newest word the sum needs is floor((4m − 10)/6) =
  floor(2m/3 − 5/3): exactly the newest complete one. With the offset UPPER's newest word is one older or the same.
- The sample buffer holds the newest 64 words per channel; the sum reaches back L − 1 = 47 words behind the newest
  complete word; at most two newer words can have arrived: 64 is enough. At each computation the block checks that
  the newest written word is the newest needed or one / two after it: otherwise `sync_err`.
- **Raw mode:** the pair of frame k is taken into the shift register at c = 0 of the period that starts at 3072 (k +
  1).
- **Clocks:** 48 kHz: BCK = clk ÷ 32 (16 high / 16 low), LRCK = ÷ 2048 (64 BCK), MCLK = ÷ 8 (12.288 MHz = 256 fs).
  Raw: ÷ 48 (24 / 24), ÷ 3072, MCLK ÷ 12 (8.192 MHz = 256 fs). All from the one counter `c`; registered outputs.
- **I2S format** (`system.md` 7.5): LRCK low = left = LOWER, high = right = UPPER; DOUT changes with the falling
  edge of BCK and is valid at its rising edge; the MSB in the second bit clock after the LRCK edge (one BCK delay);
  the 24-bit word in bits 31 … 8 of the 32-bit slot, bits 7 … 0 zero. LRCK changes with a falling BCK edge, at c = 0
  (left) and c = half the period (right).
- **XSMT:** low until `boot_done`; then high. It is not reset by `rst` (the rst pulse after the boot must not toggle
  the DAC's soft mute); its initial value is 0 (the carrier's pull-down holds it low before configuration). In the
  joined design it rises at the pin two clocks behind the boot's end, before the done's `rst` pulse, during which the
  block holds BCK, LRCK and DOUT low for one frame with the DAC already unmuted (`hdl/vhla_synth/PARTS.md` 6); no click
  was heard with a PCM5102 board, so it stays as built.

### 4.4 Where the reference was not already a machine

The model is ours (the emulator has no 48 kHz path); it was written in the form the circuit has: one state update
per input word, one sum of L products per output word, one rounding and one saturation. The only thing the model
leaves implicit is the time: it indexes words (output m uses input words up to floor((4m − 10)/6)), the VHDL
indexes clocks; the contract (section 1.2) and the 10 grid units of latency (section 4.3) make the two the same, and `sync_err`
detects a stimulus that breaks the contract. The model's "v[k < 0] = 0" is the VHDL's mask of buffer words older
than the first one written since reset (so the block is defined after any reset, not only after configuration).

### 4.5 The volume

The gain (`docs/system.md` 9.3 row 16) from `hdl/vol_pot` (the carrier's pot) scales both
output words, in 48 kHz and in raw mode: w' = (w g + 2^15) >> 16, g in Q1.16 from 0 to 65536 (a larger input is
taken as 65536). Round half up; no saturation is needed (|w g| < 2^39 and g ≤ 2^16 keep w' in 24 bits). **At
g = 65536 every word is unchanged**: everything above holds at full volume, and raw mode at full volume still records
the DAC words << 4.

- **Where:** after `sat24` and the raw words, at the frame's load. The frame register is loaded as before with w; the
  gain and both w are taken in the same clock. The product of LOWER is made in the next clock, written into the
  shift register's word field (bits 62 … 39) in the clock after, then UPPER's (bits 30 … 7). This is before the
  first shift (2 BHALF ≥ 4 clocks after the load): the slot's first bit is the one bit clock of delay (0), so no bit
  of the word has left yet. The words are taken in the same clock as before, so the contract (1.2) is unchanged.
- **One multiplier** (24 × 18, one DSP48), shared by the two channels; the gain is held for the whole frame (both
  channels of one output word use the same gain).
- **The model:** `audio_out.py`'s `volume(w, g)`, applied to the output words (`process(..., gain=)`, a value or one
  per output word).
- **A gain change** takes effect from the first output word loaded after it (48 kHz: word m with 2048 m later than
  the change's clock; raw: 3072 m).

## 5. Differences from the documents

None open: the findings of the build (the stop band, the high pass's form, the offset's direction, the I2S gate,
the ports, the clocks, the numbers, XSMT) are in `docs/system.md` 6.0.3, 6.0.4 (b), 7.1, 7.3.2, 7.5 and 8.1.

## 6. Not built, what cannot be checked

What a data sheet must still confirm (none was at hand; nothing fetched):

- **PCM5102(A):** FMT low = I2S with one BCK of delay; 24-bit data in a 32-bit slot (64 BCK per frame) accepted at
  32 and 48 kHz; with SCK tied low the internal PLL locks to BCK = 64 fs at 2.048 MHz and 3.072 MHz; XSMT low = soft
  mute, its ramp; what the part does when BCK stops (the one-frame `rst` pulse after the boot stops the clocks for
  31 µs: clock-halt detection, re-lock time, whether a click results: none heard 2026-12-06 with a PCM5102
  board); FLT (normal / low latency) and DEMP pins; the
  supply sequencing against XSMT's pull-down.
- **The S/PDIF transmitter** (the user's choice of part): I2S input at 32 and 48 kHz with 24-bit words in 32-bit
  slots passed unchanged (raw mode records through it); whether it needs MCLK (256 fs: 12.288 / 8.192 MHz, the
  `mclk` pin) or derives it; how it sets the channel-status rate code (pins or automatic) and whether a rate change
  needs its reset.

## 7. Workarounds in force

1. **The generic `BHALF`** (system clocks per half bit clock; 16 in the clone) exists only to shorten long
   simulations: at `BHALF` = 2 (4 clocks per bit clock, 128 per 48 kHz word, 384 per frame) the block's logic is the
   same (only the counter limits change; the 96 products and their pipeline fit into 128 clocks), but MCLK is not
   produced (its period would be one clock). Reason: GHDL 5's mcode runtime takes 14–27 µs per clock on this machine,
   so 10 s at the real cadence (983 M clocks) would take 4–7 hours per mode. Every check now runs at `BHALF` = 16.
   Removes it: GHDL with the LLVM or GCC backend.

## 8. History

The working record (the estimate before the model and the VHDL, what changed while coding, the findings for
`docs/system.md`) is not published; it is not needed to work on the block.
