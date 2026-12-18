<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# D-550 hardware (from service notes + firmware analysis)

Sources: Roland's D-550 service notes (a scanned PDF): parts list p.3, IC data p.5–7, block diagram p.8,
DAC p.9, test modes p.10–11, schematic p.13. The schematic scan is 400 dpi; crop it with
`pdfimages -f 13 -l 13 -png …` to read details.

## Chips (main board)
| IC | Part | Function |
|---|---|---|
| IC25 | µPD78312G-022 | CPU, 12 MHz, internal 8 KiB mask ROM (/EA pulled high by R40; the same net is P0.4, which the firmware drives low for the L.A. chip test: then 0000–1FFF is the EPROM) |
| IC31 | MB87136 (LA32) | sound generator, own 32.768 MHz crystal |
| IC29/30 | TC532000P-7470/-7469 | PCM ROM B/A (2 × 256 KiB) |
| IC8 | MB87137-001 | chorus, with IC7 HM6264 SRAM as delay line |
| IC9 | MB87126-006 | reverb, with IC1–6 µPD41416C-12 DRAM (service notes p. 13) |
| IC28 | HG61H25B18F | gate array: address decode, panel scan (S/R), LEDs, ERAM bank, **reverb serial control** (SCK/SXD/BUSY/ERCL/LOAD), INT1/INT2 |
| IC27 | µPD65005G-062 | gate array: memory card (its 64 pins have no LCD signal [S: service notes PDF 7]; the test procedure's "CHECK: LCD UNIT IC27" [PDF 10] notwithstanding, the LCD is driven by IC28: the firmware writes it through IC28's buffer at F840–F87F, see the memory map below) |
| IC22 | MBM27C512 | program EPROM 64 KiB |
| IC23 | HM6264 | working RAM 8 KiB (CPU 0xC000–0xDFFF) |
| IC24 | HM62256 | tone RAM 32 KiB, battery-backed (banked at 0x8000) |
| IC10/11 | PCM54 + 74HC174/RA7 | 16+4 = 20-bit DAC |
| IC13/14 | M5238 / µPD4066 | sample-and-hold demux, upper/lower outputs |

## Signal chain
LA32 O0–15 → reverb (DR bus) and chorus input. The reverb's DC0–15 output feeds the chorus and the DAC.
The DAC is 20 bits: 16 bits into the PCM54, 4 low bits latched in IC11 and summed through RA7. IC17 (74HC139) is driven by the reverb's RD0–4 timing outputs.
The analog switch IC14 splits the time-multiplexed DAC output into the UPPER and LOWER outputs.

### Analog output chain (schematic p.13; same for both channels)
| Stage | Parts | Effect |
|---|---|---|
| D/A, I/V | IC10 PCM54 + IC11/RA7 low 4 bits; IC12b, 2.7 kΩ ∥ 5 pF | flat (pole about 12 MHz) |
| deglitch | R13 100 Ω + C60 6.8 nF | pole about 230 kHz |
| demux + hold | IC4/IC14 µPD4066, C21/C22 4.7 nF, buffer IC13 M5238 | zero-order hold at 32 kHz: sin(x)/x, −1.4 dB at 10 kHz, −3.9 dB at 16 kHz |
| anti-image filter | FL1/FL2 **TFB-3** (Roland 244-293, packaged passive LPF), source R24/R30 3.3 kΩ, load R25/R26 3.3 kΩ ∥ C32/C33 3.3 nF | response not on the schematic; implied about −2 dB at 10 kHz, −4 dB at 15 kHz, steep above 15.5 kHz |
| gain + treble boost | IC15 µPC4570, non-inverting: 33 kΩ ∥ 220 pF feedback, 10 kΩ ∥ (1 kΩ + 2.7 nF) to ground | 12.7 dB; boost starts about 6 kHz (+4.4 dB at 10 kHz, +6.2 dB at 15 kHz), capped by 220 pF |
| coupling | C24/C25 2.2 µF NP → volume board, IC3 output amps | first-order high pass, **19.65 Hz left / 20.05 Hz right measured** (an A/B recording of the D-550 and the DC-coupled clone on one audio interface; an earlier estimate, a time-domain fit of a note onset through the UMC404HD input, had put it between 20 and 30 Hz and was used as 25 Hz). It removes the DC of narrow pulse waves within ~15 ms; the emulator models it (`--no-output-hp` to leave it out) |

The test points TP4/TP5 are named LOWER/UPPER SIGNAL, but with output mode 1 both carry the same mix (the dry output is mono).
**Measured total** (hardware ÷ emulator, flat-EQ C1 sawtooth, docs/mb87126.md): flat within ±1 dB up to 11 kHz,
−0.4…−1.6 dB at 12–15 kHz, −5.4 dB at 15.5 kHz. The treble boost compensates for the hold and filter roll-off. The
emulator does not apply this response. It cancels out in EQ measurements made as ratios against a flat capture.
**Measured directly, 2026-12-07** (the A/B: the D-550's outputs and the FPGA clone's through a PCM5102 board on one
interface, one SAW partial C2 … C6; [M] `model/tools/audio_out/ab_treble_2026-12-07.json`
to 15.4 kHz, `ab_treble_2026-12-07_top.json` 15.6 / 15.9 kHz from the same take; the clone's own response is known
exactly, so the instrument's follows), relative to 1 kHz:

| kHz | 3 | 6 | 8 | 10 | 11 | 13 | 14.5 | 15 | 15.4 | 15.6 | 15.9 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| the instrument's chain / dB | +0.42 | +1.21 | +1.45 | +1.35 | +1.15 | −0.14 | −1.67 | −4.70 | −9.07 | −11.93 | −15.24 |
| hold × treble boost (computed from the parts above) / dB | +0.57 | +1.80 | +2.48 | +2.91 | +3.02 | +3.02 | +2.82 | +2.72 | +2.62 | +2.56 | +2.49 |
| left for TFB-3 with its 3.3 kΩ terminations and 3.3 nF / dB | −0.15 | −0.59 | −1.04 | −1.56 | −1.87 | −3.16 | −4.49 | −7.42 | −11.69 | −14.50 | −17.73 |

Repeatable to 0.1 dB up to 11 kHz; the harmonics of C3 … C6 near 15 kHz are 25 – 55 dB above both floors and agree
within 0.3 – 0.5 dB. It differs from the indirect figure above: a treble rise of 1.45 dB at 8 kHz instead of "flat",
and a roll-off that starts lower (−4.7 dB at 15 kHz instead of −1.6). The product of the documented stages explains
the shape: hold and boost give a rise that the remainder, a smooth low pass falling ever faster to about −12 dB at
15.4 kHz, cuts back, which is what a passive LC low pass with its edge near 15 kHz does; TFB-3's own response is not
documented, so the remainder is not checked against anything. The clone's 48 kHz filter follows this measurement
(`hdl/audio_out/README.md` 4.2).


## Pinouts of interest
- **MB87136 (LA32):** CS, WR, RD, A0–8, D0–7, INT (pin 44); PCM ROM: RA0–19, **RD0–7 (8-bit)**; O0–15; X1/X2 32.768 MHz, CK32M/CK16M/CKIN, SYI.
  - **Wiring (schematic):** LA32 A0–5 = CPU A0–5, **LA32 A6–8 = CPU A8–10**. CPU A6/A7 are not connected.
- **MB87137 (chorus):** RES, E, CS, /CS, RW, RD, A0–2, D0–7, IO-15 (16-bit in), O0–15 (out), SIN/SOUT/LRS, SRAM RA0–13 / PD0–7 (the IC data, service notes p. 6: "RA13 not used"; the board wires RA0–12 to the 8 KiB HM6264, see below), OFST (offset binary), ECTL.
  - **CPU side (schematic):** D0–7 = pins 11–14, 16–19; A0–2 = 8, 9, 10; /RD = 6; /RW = 5 (the CPU's write strobe, the same net as IC23 pin 27 and IC24 pin 27, the RAMs' /WE); /CS = 7, driven by the gate array IC28 pin 67 ("CORUS"); CS (pin 4), E, ECTL, OFST at +5 V. Both ends of the chip select are flat packs, so the write strobe at IC23 pin 27 is the place to probe chorus writes.
  - **Audio side (schematic p. 13, read 2026-11-14; not probed unless noted):** I15–I0 = pins 25–27, 29–39, 41, 42, wired straight to the reverb chip's DC15–DC0 (the DAC bus); INCK = pin 21 = IC17a Y3 (the strobe of the two input words, probed); O0–O15 = pins 43–52, 54–59, on DR8–DR23 of the reverb chip's DRAM data bus; /DOE = pin 20 = IC17b Y2 through R1 330 Ω / C10 10 pF (IC17b: A = RD0, B = RD1, G not traced), so the reverb chip reads the chorus output like a DRAM word; SIN = pin 22 = the reverb chip's SYNC (pin 21, tied to its /LOAD pin 20) through R55 180 Ω, C59 33 pF, the same net also runs into the CPU-side bundle; SOUT (23) and LRS (24) tied to each other only (measured: a half-frame square wave, low at the L read, high at the R read); output words on O0–O15 = two's complement with inverted top bit (OFST high), measured on DQ1–DQ4 (pins 2, 3, 15, 17) of IC4 (DR8–11) … IC1 (DR20–23); X1 = pin 88 (16.384 MHz, probed); RES (1), E (2), CS (4), ECTL (95), OFST (97) at +5 V; ROMT, RAMT, CTRT, THRU, ADDA, PSFT (91–94, 96, 98) at ground; RA0–12, RD0–7, /WE 61, /OE 71, /CE 75 to IC7.
- **MB87126 (reverb):** DC0–15 out, RD0–4 timing out, serial control in (SXD, SCK, BUSY, ERCL, LOAD, SYNC, INCK), DRAM DA0–7/DR0–23, MSCK.

## A/D inputs and the battery checks (schematic p. 13; the firmware's checks: `firmware.md`, "The battery check")
| CPU pin | Net | Use |
|---|---|---|
| 34 AN1 | IC26b (µPC4062, voltage follower, pins 5 / 6 / 7) ← R43 100 kΩ ← BATT = the positive pole of BT1 (CR2032). The battery feeds the tone RAM's VDD ("+4.3 V") through R37 1.5 kΩ and one half of D5 (DAN202K); the other half comes from +5 V | internal battery check: `ADM = 13H` (L:2E72) |
| 35 AN2 | IC26a (pins 3 / 2 / 1) ← R44 100 kΩ ← CRBT (the memory card's battery, from the card connector) | card battery check: `ADM = 15H` (L:2E7E) |
| 33 AN0 | R42 10 kΩ to CN4 pin 2 (DG) | not converted |
| 36 AN3 | tied to AVSS (pin 38), ground | not converted |
| 37 AVREF | R41 10 kΩ to CN4 pin 1 (+5 V from the power board), C45 1 nF to AVSS | the converter's full scale. NEC wants 4.0 V … VDD here and gives the pin 1.5 mA typ. (manual PDF 476), which 10 kΩ could not supply; **measured 2026-11-27: 5.047 V at the pin**, so this chip draws far less (`docs/firmware-findings.md` S5) |

No divider: the pins see the battery voltages. The firmware calls a result below 84H "low" (132 / 256 of the
voltage at pin 37: 2.60 V with the 5.047 V measured there) and shows "Check Internal Battery" / "Check Card's Battery"; details and
evidence in `docs/firmware.md`, "The battery check". IC26 is supplied from +5 V and ground (the sheet prints
µPD4062 at the amplifiers and µPC4062 in its list).

## CPU memory map (D-550)
| Range | Device | Evidence |
|---|---|---|
| 0x0000–0x1FFF | internal mask ROM µPD78312G-022 (MAME dump; the EPROM's low 8 KiB is an unused variant) | reset vector 0x0351: `MOV MM,#07H ; BR !2000H` |
| 0x2000–0x7FFF | EPROM 0x2000–0x7FFF | MAME |
| 0x8000–0xBFFF | banked, selected by **P0[7:5]** | firmware: `AND P0,#1FH / OR P0,#xxH` before banked calls |
| | **bank = P0.5·4 + P0.7·2 + P0.6**, banks as in MAME's `eram_map`: 0/1 tone RAM low/high, 2/3 memory card, 4/5 EPROM 0x8000, 6/7 EPROM 0xC000 | code runs at P0=20H/A0H; system settings at BF00 with P0=40H (38D5); card at 80H/C0H (38DB; the card's status byte at C3:BFFF, bit 1 ready, bit 0 writable; the header at C2:8000: `firmware.md` "The memory"); the bits = IC21b's inputs P0.7 / P0.5 and the RAMs' A14 = P0.6 [S: service notes PDF 13] |
| 0xC000–0xDFFF | working RAM (stack top 0xDFFF) | |
| **0xE000–0xE7FF** | **LA32**: offset = (A & 0x3F) \| ((A >> 8) & 7) << 6 | schematic + firmware |
| 0xE700–0xE703 | LA32 control registers 0x1C0–0x1C3 | init code in both banks |
| **0xF000–0xF007** | **chorus MB87137** (A0–2): F007 read = status (bit 7 busy), F007 write = register select, F000/F001 = data | B4:B033–B069 |
| **0xF800–0xF804** | **reverb MB87126 serial control** via gate array IC28 (SXD/SCK/LOAD): F800 = the program step 00–7F (the "1, 2, 4, 8…" once written here were the index register's shifts, not the port), F801–F804 = 4 data bytes; writing F804 starts the transfer; the answer comes on INTE1 = P2.2 (IC28's INT2), which the set-up also reads as a port bit; P0.3 = the reverb chip's INCK (`docs/firmware.md`, "The effect chips") | B4:AE09–AF14 |
| **0xF9BF** | gate-array status, read by the **INTE1** handler (26D5) into RAM FE36: bit 0 = reverb resend, bit 1 = reverb busy/ack, **bit 2 = LCD idle** | 26D5, 259C, 2EA2, B4:AE38, B4:AF03 |
| **0xF840–0xF87E** | **LCD buffer** (HD44780-type, 2 × 40): F840 = instruction, F841… = data; init 38 38 38 38 08 01 06, CGRAM 40 + 16 glyph bytes, 0C: the controller's "Initializing by Instruction" (Hitachi's HD44780U data sheet, Figure 23 p. 45; instruction codes Table 6 p. 24; the data sheet is the later HD44780U's) | 2415, 235D, 2635, 2EA2 |
| **0xF87F** | LCD buffer send (any write); completion → F9BF.2 + INTE1 | 2419, 2647 |
| **0xF93F** | **panel key matrix**: write row (walking 0: 7F, BF, DF…), read columns | 3F46 |
| 0xFE00–0xFFFF | CPU internal RAM / SFRs | |

## Interrupts (vector table in the mask ROM → EPROM jump table → handler)
| Source | Pin / unit | Handler | Use |
|---|---|---|---|
| EXIF0 | INTE0 | 0BAA | LA32 interrupt |
| EXIF1 | INTE1 | 26D5 | gate array: effect port done / LCD idle (reads F9BF). Level 6 like the LA32 (EXIC1 has no level bits) |
| TMF0 | timer 0 | 26E1 | main tick, 10 ms (MD0=1D3H at 6 MHz, fCLK/128) |
| TMF1 | timer 1 | 27AA | 10.24 ms (MD1=2800H, fCLK/6 at 6 MHz), set up in the C000 bank |
| SEF / SRF / STF | serial | 4B8E / 4B92 / 2757 | MIDI in error / in / out (level 0, the highest) |
| EXIF2 | INTE2 (CPU pin 20) | none (slot erased) | unmasked by the init; the pin goes to a 15 k pull-up of RA15 only (traced on schematic p. 13): the request never comes |

Levels, the handlers' register banks, their times and what interrupts what: `docs/firmware.md`, "The main loop and the interrupts".
The init runs at 1.5 MHz for its first 185 ms (the reverb chip's set-up included): `docs/firmware.md`, "Power-on: the EPROM's half".
CPU clock: 12 MHz crystal. Early init (2230) runs at STBC=20H → fCLK = 1.5 MHz (BRG=0CH: 31250 baud). The init routine in the C000 bank (81AC) switches to **STBC=00H → fCLK = 6 MHz** and reprograms BRG=30H (31250 baud), MD0=1D3H (timer 0 still 10 ms), TM1/MD1=2800H at fCLK/6 (10.24 ms) and CR11=4E20H (10 ms). Normal operation runs at 6 MHz; the emulator measures TMF0 at 100 Hz and TMF1 at 96 Hz.

## LA32 register interface (Nuked-MT32 `la32.cpp`)
- Offsets 0x000–0x17F: 6 register files × 32 partials × 16 bit. Written as low byte (even address) then high byte (odd address, which commits the word). The firmware does each pair with `DI`/`EI` around it.
- Offsets 0x1C0–0x1C3: control (reg_1c1 bit 6 = high-precision PCM mode in Nuked; 1C0 / 1C1 select the partial pairs and are
  rewritten by the firmware at every patch change, `docs/la32_registers.md`, "Bus interface").
- A read returns the interrupt status: bit 7 = flag, bits 0–5 = partial. The firmware's interrupt handler at 0x0BAA reads 0xE000.

## Service test modes (useful for verification)
- **PATCH BANK 2 + PATCH NUMBER 6 + WRITE at power-on:** "L.A. Chip Test Mode". Then COMPARE gives the D/A adjustment mode, which plays a low-level test sound (a deterministic LA32 stimulus). It is a program of its own in the EPROM's 0000–1FFF, entered with /EA low (21A5); runs in the emulator (`fw/cov/test-write.keys`).
- **PATCH BANK 2 + PATCH NUMBER 6 + EXIT:** test menu (Memory / Panel / Card). The firmware can report "Reverb Error" (IC9), "Syn Chip Err" and "Chorus Error" (IC8) (L:21C4, flags C3C3–C3C5 set by L:21FC); the chorus one is only a handshake timeout while writing the start values (`docs/mb87137.md`). (The service notes' English text says EDIT, the Japanese EXIT; the code takes Exit.)
- **PATCH BANK 2 + PATCH NUMBER 6 + EDIT:** shows the ROM version ("D-550 Ver 1.02") for 2 s. (The service notes say PATCH BANK 6 + PATCH NUMBER 6 + EXIT; v1.02's code reads bank 2, number 6 and Edit: `docs/firmware.md`, "The service modes at power-on".)
- **PATCH BANK 2 + PATCH NUMBER 6 + ENTER:** the system settings (tune / function, MIDI function) back to the defaults, "Complete .".
- **Troubleshooting:** IC9 pin 20 carries 32 kHz (sample sync); IC28 pin 69 must output serial data at power-up (reverb control).
