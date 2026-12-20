<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# Volume pot: duty-cycle output on J2-9

The volume pot gives the FPGA a duty cycle on J2-9 (net VOL_POT). The duty cycle is proportional to the pot
position. The curve from position to volume is done in the FPGA. Parts are as in `d50-clone.kicad_sch`.

## Circuit

```
+3.3 V ─ RV1 10 k lin ─ GND
          wiper ─ R8 10 k ─┬─ U2 + (IN+)          C13 100 nF to GND: wiper filter, 160 Hz
                           C13
U2 MCP6561 out ─┬─ J2-9 (VOL_POT)
                └─ R10 100 k ─┬─ U2 − (IN−)
                              C17 100 nF to GND
```

The MCP6561 is a push-pull comparator, powered from +3.3 V. It oscillates by itself: C17 charges and
discharges through R10 and follows the wiper voltage. The output toggles each time C17 crosses the wiper
voltage by the comparator's hysteresis.

## Parameters

- **Duty cycle** D = high time / period = V(wiper) / 3.3 V. It is linear, 0 at the counter-clockwise stop.
  - D is ratiometric to 3.3 V, and R10, C17 and the hysteresis drop out of it.
  - Only the comparator's offset shifts it (±10 mV max, data sheet), which is ±0.3 % of full scale.
- **Hysteresis**: VHYST = 1.0–5.0 mV (MCP6561 data sheet, no typical value). The propagation delay
  (56 ns typical) adds less than 0.1 mV.
- **Time constant**: τ = R10 × C17 = 10 ms.
- **Frequency**: f = 3.3 V × D × (1 − D) / (VHYST × τ). It depends on the part's hysteresis:

| Pot position D | f at VHYST = 5 mV | f at VHYST = 1 mV |
|---|---|---|
| 50 % | 16.5 kHz | 83 kHz |
| 10 % / 90 % | 5.9 kHz | 30 kHz |
| 1 % / 99 % | 650 Hz | 3.3 kHz |
| 0.1 % / 99.9 % | 66 Hz | 330 Hz |
| at the stop (exactly 0 V / 3.3 V) | no oscillation: steady low / high | |

- **Shortest pulse**: the short phase near a stop lasts VHYST × τ / 3.3 V = 3–15 µs. That is wide enough to
  sample directly at the system clock.

## What the FPGA does with it

As built in `hdl/vol_pot` (README there; `docs/system.md` 9.3 row 16):

- Count the high time H and the clocks T at the system clock (98.304 MHz) over windows of **whole periods**: a
  window closes at the first rising edge after 2^21 clocks (21.3 ms), so H / T is the duty cycle with no partial
  pulse at either end. The jitter from the comparator's noise averages out over the window.
- **Timeout**: no rising edge for 2^22 clocks (42.7 ms) closes the window anyway: at a stop H = 0 or H = T gives
  0 % or 100 %. Within about 0.07 % of a stop (below 47 Hz) the reading is the timeout's.
- The position is floor(1024 H / T); it is taken only if it moved by 6 / 1024 or more (or reached a stop), so the
  volume does not flicker between two of the table's 128 steps.
- The pot is linear, so the whole curve is a table in the FPGA: a dB table, 0 dB to −60 dB over the travel, mute at
  the counter-clockwise end. The gain glides one table step per 48 kHz word (no zipper noise).
- The pin has the FPGA's pull-up: with no carrier (or no oscillator) the FPGA reads 100 %, full volume.
