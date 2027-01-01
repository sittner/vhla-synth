<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# Carrier board: S7 Mini pin plan

This table is read from `d50-clone.kicad_sch`. If the two disagree, the schematic is right.

J1 and J2 are the S7 Mini's two headers. In the schematic their sockets are J3 and J4.

Some signals pass through a series resistor between the module pin and their destination. Their net label sits
on the far side of the resistor. The table names the signal at the module pin and gives the resistor.

| Pin | J1 (schematic J3) | J2 (schematic J4) |
|---|---|---|
| 1 | LCD_RS_LV (to 74HCT126, 100 k pull-down; LCD_RS behind it) | MIDI_IN (H11L1 output, 1 k pull-up to 3.3 V; low = loop current) |
| 2 | LCD_E_LV (to 74HCT126, 10 k pull-down; behind it R50 47 Ω, then LCD_E to the LCD's E and the 74HCT595's RCLK) | MIDI_OUT (to 74HCT126, 100 k pull-up to 3.3 V) |
| 3 | KEY_R0 (R56 100 Ω to the matrix, 15 k pull-up to 3.3 V behind it) | I2S BCK (R11 33 Ω to the PCM5102A) |
| 4 | KEY_R1 (R57 100 Ω) | I2S LRCK (R13 33 Ω) |
| 5 | GND | GND |
| 6 | KEY_R2 (R58 100 Ω) | I2S DOUT (R18 33 Ω) |
| 7 | KEY_R3 (R59 100 Ω) | I2S_XSMT (10 k to XSMT, 10 k pull-down; drive high to unmute) |
| 8 | KEY_R4 (R60 100 Ω) | LED_CHASE (330 Ω, LED to GND) |
| 9 | KEY_R5 (R61 100 Ω) | VOL_POT (input: comparator duty cycle proportional to the pot position) |
| 10 | +3.3 V (module output) | +3.3 V (module output) |
| 11 | KEY_R6 (R62 100 Ω) | I2S_OSC (input: 24.576 MHz oscillator, clock-capable P pin H13) |
| 12 | KEY_R7 (R63 100 Ω) | LED_MONO (330 Ω) |
| 13 | KEY_S0 (R24 100 Ω to the matrix) | LED_MIDI (330 Ω) |
| 14 | KEY_S1 (R26 100 Ω) | free (output only) |
| 15 | GND | GND |
| 16 | KEY_S2 (R30 100 Ω) | LCD_CLK (R31 33 Ω to the 74HCT595's SRCLK, 100 k pull-down) |
| 17 | KEY_S3 (R33 100 Ω) | LCD_DATA (R55 33 Ω to the 74HCT595's SER, 100 k pull-down) |
| 18 | KEY_S4 (R34 100 Ω) | /PG (input: TPS26600 FLT, 10 k pull-up to 3.3 V) |
| 19 | free | free (debug) |
| 20 | +5 V (module input) | +5 V (module input) |

## What the FPGA must know

- **/PG** is low while the supply ramps up (until about 95 ms after the soft start), on undervoltage
  (input below 4.18 V), on overvoltage, overcurrent or reverse current, and while the power switch is off.
  When it goes low, hardware already acts: MIDI OUT and THRU go high-Z (74HCT126 OE), the DAC is muted (XSMT
  through a BAT48), the headphone amp shuts down and the backlight turns off. From /PG low to the module's
  3.3 V failing there are about 20 ms. That is the window for stopping flash writes.
- **I2S_XSMT** is the start-up mute. The 10 k pull-down keeps the DAC muted while the FPGA is unconfigured.
  The FPGA drives it high once audio is valid. /PG overrides it.
- **VOL_POT** comes from an MCP6561 that oscillates by itself, ratiometric to 3.3 V. The duty cycle (high time
  divided by period) is the pot position, linear (0 = fully counter-clockwise). The frequency is not defined:
  up to 17–83 kHz near the middle, and slower toward the stops. At a stop the output is steady. Parameters and
  the measurement are in `pot.md`.
- **Key matrix**: 5 scan lines KEY_S0–S4 (drive one low at a time, the others high) and 8 return lines KEY_R0–R7
  straight into the FPGA. Each return line has a 15 k pull-up to 3.3 V, a BAT48 diode per key and 100 Ω in series at the
  module. A pressed key reads low. The lines are asynchronous: synchronise them.
  - S0, S1, S2: 8 keys each (return lines 0–7).
  - S3, S4: 6 keys each (return lines 0–5).
- **LCD**: the HD44780 runs at 5 V. RS and E go through the 74HCT126, the data through a 74HCT595 (U11). R/W is tied
  low, so the busy flag cannot be read. Use the HD44780 data-sheet delays.
  - Shift D7 first: LCD_DATA is taken on the rising edge of LCD_CLK, the last bit is D0.
  - The 595's RCLK is the LCD's own E line behind the 74HCT126. E's rising edge puts the byte on D0–D7, and the LCD takes
    it on the falling edge. Shift the byte while E is low, then give the E pulse.
  - Before the first E pulse D0–D7 are undefined. That is harmless: the LCD takes nothing without E, and E is held low
    by its pull-down until the FPGA is configured.
- **MIDI_IN** idles high. The THRU output is made in hardware from the same opto output, gated only by /PG.
- **I2S_OSC** is optional (24.576 MHz × 40 / 10 = 98.304 MHz in an MMCM). The oscillator always drives J2-11.
  Solder jumper JP1 sends it to the DAC's SCK as well. By default JP1 is open, SCK is held at GND by R52 and
  the DAC's PLL runs from BCK.
- The backlight is not under FPGA control. It follows /PG.

## Assembly

- **JP1** (I2S_OSC to SCK):
  - Open (default, nothing to do): R52 (10 k) holds the DAC's SCK at GND, and its PLL runs from BCK.
  - Bridged with solder: the 24.576 MHz oscillator drives SCK through R37 (33 Ω) as well as J2-11.
