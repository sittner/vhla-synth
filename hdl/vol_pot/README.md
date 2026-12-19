<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `vol_pot`: the carrier's volume pot, a duty cycle on J2-9, to `audio_out`'s gain

This file describes the current state.

Row 16 of `docs/system.md` 9.3. The carrier's pot drives a self-oscillating MCP6561 whose duty cycle is the wiper
voltage over 3.3 V, linear, steady low or high at the stops (the carrier board's design, not in this repository: its
frequencies of 66 Hz – 83 kHz, the shortest pulse of 3 – 15 µs). This block turns that duty cycle into the gain `audio_out` applies
to its output words (`hdl/audio_out/README.md` 4.5).

## 1. What the block is

| File | Content |
|---|---|
| `rtl/vol_pot.vhd` | synchroniser, window, divider, held position, glide, table lookup |
| `rtl/vol_pot_table_pkg.vhd` | the volume curve, 128 words (generated, committed) |
| `tools/gen_table.py` | `write` the package; `check` it against the generator and the curve's rules |
| `tb/tb_vol_pot.vhd` | the bench: duty-cycle segments against pos, held, idx and gain; scaled generics by default, the clone's with `REAL` |

**Ports:** `clk` (98.304 MHz), `pot` (the pin, asynchronous), `gain` (17 bits, Q1.16, 65536 = unity), and for test and
debug `pos` (the last reading, 10 bits), `held` (the held position), `idx` (the table index in use). Generics `WIN`
(2^21), `TMO` (2^22), `GSTEP` (2048), `HYST` (6).

**The chain:**

1. **Synchroniser:** two registers (`ASYNC_REG`).
2. **Window:** a window opens where the last one closed and counts its clocks T and its high clocks H. It closes at
   the first rising edge once `WIN` clocks (21.3 ms) have passed, or after `TMO` clocks (42.7 ms) without one. A
   window closed by an edge that also opened at an edge holds whole periods only, so H / T is the duty cycle exactly
   (no partial pulse at either end). A window that did not open at an edge (the first after configuration, the first
   after a timeout) and closes at one is not used: its reading would hold a partial period. A window closed by the
   timeout is always used: at a stop it reads H = 0 or H = T; it also bounds the reading when the pot oscillates
   slower than 1 / (`TMO` − `WIN`) = 47 Hz, which the circuit does only within about 0.07 % of a stop (the circuit's
   design figures: 66 Hz at 0.1 %). The rule is needed: without it the bench's first segment (50 %) ends with held 511, not
   512 (the first window after configuration read 511 and the hysteresis kept it; planted once).
3. **Divider:** pos = floor(1024 H / T), restoring, one bit per clock (10 clocks per window); H = T gives 1023.
4. **Held position:** takes pos only if it differs by `HYST` (6 / 1024 = 0.6 %) or more, or if pos is 0 or 1023 (so
   the stops are always reached exactly). The table index is held / 8: one step is 8 position units, so a reading
   that jitters by less than 6 never moves the index.
5. **Glide:** the index in use moves one step per `GSTEP` clocks (one 48 kHz word) toward held / 8: at most 0.55 dB
   per word, the whole travel in 127 words (2.6 ms).
6. **Gain:** `VOL_TABLE(index)`, registered.

**No reset.** The block starts at configuration with index 127 (unity) and measures from then on; the boot takes far
longer than a window, so by the time XSMT rises the gain has reached the pot's position. The pin has the internal
pull-up (`hdl/vhla_synth/vhla_synth.xdc`): with no carrier it reads 100 %, the gain stays at unity and the output words are
those of the build before the volume.

**Resources** (the block's own synthesis: Vivado 2026.1, out of context, xc7s25ftgb196-1, 10.173 ns): **168 LUT, 173 FF, no DSP48, no block RAM, WNS +3.509 ns** (estimate before: 150 / 120; bounds
300 / 200 / 0 / 0, slack ≥ +2). The FF count includes the test ports `pos`, `held`, `idx`, which the instrument
leaves open. The table is forced into LUTs (`rom_style` = distributed): left to itself Vivado put it into a RAMB18
(139 LUT, 157 FF, 1 RAMB18), and the instrument has one RAMB18 half left. Worst path: `pos` → the hysteresis compare
→ `held`'s enable. In the whole design the block is counted by `make bitfile`
(`build/hdl/vhla_synth/reports/util_hier6.rpt`, instance `u_vol`).

## 2. The gates

Checks: `docs/checks.md`, level-2 line `vol` (the table against the generator, and the scaled bench). The bench checks
pos = floor(1024 h / (h + l)) exactly, held = pos, idx = held / 8 after the glide, gain = the table's word, idx one
step at a time and never twice within `GSTEP`, and held still under a high time alternating by ± 1 clock.

## 3. The curve

`tools/gen_table.py`: index 0 = 0 (mute); indices 1 … 127 linear in dB from −60 dB to 0 dB (0.476 dB per step);
index 127 = 65536 exactly, so that full volume leaves every word unchanged (the bit-exact gates and the board's audio
CRCs hold at full volume). Strictly rising; the steps are 0.476 ± 0.1 dB (0.386 … 0.546: the words' rounding near
−60 dB); index 1 = −59.94 dB. With the linear pot the travel maps to dB linearly: the middle is −30 dB, the bottom
0.8 % of the travel is mute. With the clone's generics: 16.5 kHz at 50 % reads pos 512, gain 2072;
650 Hz at 1 % reads pos 10, index 1, gain 66; the low stop reads pos 0, gain 0. A dB table was chosen over the original's loaded-linear feel.

## 4. Not built, what cannot be checked

- The real comparator: its noise near the crossings, double edges from a slow slope, the jitter in the middle of the
  travel. The bench models the jitter as ± 1 clock per period; the carrier's part is the test.
- The board's audio CRCs (`make board-gate`) are taken at full volume: on the carrier the pot must be at the
  clockwise stop for them, or the pin left open.
- **On the board with a signal generator** (build c1b89c52, the test song by ear): the volume
  works across the travel at 10 kHz; below about 300 Hz, moving the duty cycle gives audible glitches. **Cause: the
  generator** (seen on a scope at its output): its odd periods weigh about 1/5 of a window of
  4–6 periods, a dozen table steps, which the 2.6 ms glide passes on faithfully; not a fault of the block. The carrier's circuit never runs below 300 Hz outside about 0.1 % of a stop
  (the design figures: 16.5–83 kHz in the middle, 0.65–3.3 kHz at 1 % / 99 %), where the gain is mute or within one
  step of full. The test: the carrier's real pot. The measurement if it is ever needed: the I2S slots from the debug
  stream against the reference give the gain word by word while the duty moves.

## 5. Workarounds in force

1. **The bench's default run is scaled** (`WIN` 4096 instead of 2^21): GHDL takes about 30 µs per clock for this
   bench, so the clone's windows cost about a minute each. The logic is the same (only the counters' limits
   change); `check-hdl-vol-real` runs the clone's generics. Removes it: a faster simulator.
