<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# D-550 system level (for the FPGA clone)

What sits between the four chips, and what the FPGA top level has to supply so that the chip cores (µPD78312, LA32,
MB87126, MB87137) run the unmodified firmware. Sections 1–5 collect what is known of the board; they were written from
the other documents of this repository, the emulator's board model (`model/emu/d550.cpp`), the firmware listings, the
service notes' schematic and the bench measurements named in each place. **Sections 6–9 are the specification of the
FPGA top level** that the block READMEs cite; what is still open is listed in 6.0.4 and 9.2.

The unit is a **D-550**. A D-50 adds a keyboard gate array (MB63H149), joystick / aftertouch A/D channels and its own
firmware and mask ROM; it is out of scope here (section 9.4).

Evidence marks:
- **[D]** stated in another document of this repo (measured or analysed there),
- **[S]** read from the schematic (service notes p. 13) or the IC data (p. 5–7), **not probed**; "[S: traced]" = followed on a 400 dpi scan of p. 13 with a line tracer (straight through crossings, branching at junction dots; each path looked at as an overlay on the scan),
- **[F]** read from the firmware listing (`build/fw-d550v102`),
- **[E]** what the emulator does (a model or a guess, not a measurement),
- **[O]** open,
- in sections 6–9 the marks are [M], [D], [O], [P] with the meanings given at the head of section 6.

## 1. Overview

```
                 12 MHz                          32.768 MHz
                   |                                 |
 MIDI in/out --> µPD78312 (IC25) ===AD/A bus===> LA32 (IC31) --RA/RD--> PCM ROM A/B (IC30/29)
 LEDs  <-- P0.0-2   |  ^ INTE0 <--------------------- /INT          CK32M -> MSCK   CK16M -> inverter -> CKIN, X1 (chorus)
 batt. --> AN1/AN2  |  | INTE1 <-- IC28 INT2                 O0-15 on DR8-23, 4 words per frame
                    |  +---------------+                               |
        EPROM IC22, work RAM IC23,     |                               v
        tone RAM IC24 (battery),   gate array IC28 --SCK/SXD/ERCL--> MB87126 reverb (IC9) <==DR/DA==> DRAM IC1-6 (16K x 24)
        card via IC27              (decode, panel, LCD,   <-BUSY/TMB/LOAD--   |  ^
                    |               reverb serial port)                DC0-15 |  | DR8-23 (two words per frame)
                    +--- F000-F007 ---------------------------------> MB87137 chorus (IC8) <==> SRAM IC7
                                                                              |
                                                       DC0-15 --> PCM54 + 4 low bits (20-bit DAC) --> 2 S/H --> filters --> UPPER / LOWER
```

| Original | Clone |
|---|---|
| IC25 µPD78312G-022 | `vhdl78312/hdl/upd78312` (generic core) + mask ROM image loaded at run time |
| IC31 LA32 | `hdl/la32` (built; reference `la32sim`'s cycle table, `LA32_DUMP`) |
| IC9 MB87126 + IC1–6 | `hdl/mb87126` (built; reference `model/emu/mb87126_step.h`) + 16 K × 24 block RAM |
| IC8 MB87137 + IC7 | `hdl/mb87137` (built; reference `model/emu/mb87137_rom.h`) + program ROM + block RAM |
| IC28, IC27, IC16–21 | `d550_bus` (decode, banking: 7.6), `d550_ga` (reverb word port, LCD, keys, F9BF / INT2: 7.7), `d550_card` (7.7); clocks and reset in `clkgen` (7.1) |
| IC22 | image in block RAM, loaded at start by the CPU's boot ROM (7.4; never in the repo) |
| IC29 / IC30 | images in the HyperRAM, loaded the same way |
| IC23 | block RAM |
| IC24, memory card | HyperRAM (the tone RAM and all 64 cards), loaded from the flash at start and saved back in the background by the flash CPU, a small RISC-V of its own (7.4.2) |
| IC10–IC15, filters | I2S at 48 kHz behind a digital high pass and interpolator, to a DAC and an S/PDIF transmitter on the carrier (section 7.5) |
| panel keys, LCD, LEDs, MIDI | real parts on FPGA pins, as on the original (7.4.3); battery inputs: constants |

## 2. Clocks, sample frame, reset

### 2.1 Clock sources of the board
| Source | Goes to | Evidence |
|---|---|---|
| X1 12.0 MHz | CPU X1 / X2 only. fCLK = 1.5 MHz after reset (STBC = 20H), 6 MHz in normal operation (STBC = 00H) | [S][D] `docs/hardware.md` |
| X2 32.768 MHz | LA32 X1 / X2 | [S] |
| LA32 CK32M (pin 40) | **the reverb chip's MSCK (IC9 pin 14): one wire, nothing else on it** | [S: traced]; [D] "the reverb chip runs from MSCK on the LA32 side" |
| LA32 CK16M (pin 77) → IC16a (74HC00, both inputs on pin 77: an inverter), output pin 3 | LA32 CKIN (pin 78), chorus X1 (pin 88, 16.384 MHz measured), **IC28 CLK (pin 78)**, and R54 (100 Ω) to one resistor of R17 (15 k) to +5 V | [S: traced][D] `docs/mb87137.md`. So the gate array's clock is the inverted CK16M, 16.384 MHz: the sound side's clock |

So the board has **two unrelated clock domains**: the CPU (12 MHz) and everything that makes sound (32.768 MHz). The
only crossings are the CPU bus accesses to the LA32 and the chorus, the gate array's serial port to the reverb chip, and
the LA32 interrupt line.

### 2.2 The sample frame
fs = 32.768 MHz / 1024 = 32 kHz. Reverb chip and chorus count the same **128 steps of 244.14 ns** per frame, in phase
(the chorus's program address = step + 8) [D]. The LA32 runs 32 slots × 8 cycles of 8.192 MHz = 256 cycles per frame [D]
(Nuked's die reading; the bench sees only the frame's output words).

The frame reference is the reverb chip's /LOAD output (pin 20, "sync signal output"), tied to its own SYNC input
(pin 21) at the pins [S]. **Behind R55 (180 Ω), with C59 (33 pF) to ground, one net carries it to all three
followers: the chorus's SIN (IC8 pin 22), the LA32's /SYI (IC31 pin 42, "sync signal input") and the gate array's
LOAD (IC28 pin 72)** [S: traced; the gate array's lead is the sixth member of the bundle SCK / SXD / ERCL
/ TMB / BUSY / LOAD and joins the net with a junction dot beside IC9]. The reverb chip is therefore the **frame
master**; chorus, LA32 and the gate array's serial port follow, all from the same delayed edge.

What is on the shared buses in one frame (times after the sync edge, step = time / 244.14 ns):

| Step (dec) | Bus | Word | Strobe | Evidence |
|---|---|---|---|---|
| 15, 47, 79, 111 | DR8–23 | LA32 outputs out2-B, out0-A, out2-A, out0-B = lower p2, lower p1, upper p2, upper p1; 16-bit offset binary | IC17b Y0 → LA32 /OE (four 240 ns pulses, 32 steps apart) | [D] `docs/mb87126.md` "Step probing", `docs/la32_registers.md`; the /OE connection [S] |
| 33, 97 (21H, 61H) | DR8–23 | chorus output L, then R; two's complement with inverted top bit | IC17b Y2 → chorus /DOE | [D] `docs/mb87137.md` "Pin-level interface" |
| 0–5 | DC0–15 | second output product for LOWER (IC11 takes bits 3–0) | IC17a Y0 at 0.69 µs | [D] `docs/mb87126.md` "DAC bus" |
| 5–59 | DC0–15 | LOWER DAC word | IC17a Y1 (S/H) 5.33–12.16 µs | [D] |
| 59–63 | DC0–15 | Y3a = chorus input, lower tone | IC17a Y3 → chorus INCK at 14.61 µs | [D] |
| 63–68 | DC0–15 | second output product for UPPER | IC17a Y0 at 16.32 µs | [D] |
| 68–123 | DC0–15 | UPPER DAC word | IC17a Y2 (S/H) 20.96–27.79 µs | [D] |
| 123–128 | DC0–15 | Y3b = chorus input, upper tone | IC17a Y3 at 30.23 µs | [D] |
| all | DR0–23 / DA0–7 | reverb DRAM: 67 reads, 37 writes, 24 refresh | /RAS, /CAS, /WE | [D] |

All other frame-to-frame delays (which frame's EQ output a dry sum uses, the chorus's input pairing and output latch,
LOWER one frame behind UPPER) are inside the chip models and documented there.

### 2.3 Reset and start-up
- /RESET comes from the L78MR05 regulator's reset output (CN9 pins 5 / 6, R31 15 k to +5 V) and goes to the CPU (pin
  52), IC28 (pin 24), **all three inputs of IC18b (74HC10)** and IC19b pin 5 [S: traced]. **IC18b is the
  reset's inverter: its output (pin 6) is the /OE of all six DRAMs (IC1–IC6 pin 1) and the enable /G of IC17b (pin
  15).** So during reset the DRAMs are off the DR bus and IC17b gives no strobe (the LA32's /OE and the chorus's /DOE
  stay high): the DR bus is released; in operation the DRAMs' /OE is low all the time. IC19b (on the battery's
  +4.3 V) gates the tone RAM's chip enable (IC24 pin 20) with /RESET; its other input is IC16c (an inverter of IC21b's
  Y0) with R32 (10 k) to ground, which holds the RAM deselected while the +5 V is off [S: traced; followed to
  IC21b's inputs: Y0 = P0.7 and P0.5 low with IC28's /ERAM, 3.1]. IC27 has no part in it.
- **No reset wire goes to an effect chip:** the reverb chip's RSET, CLEA, STRT, DIN, SLRQ and TEST are at ground
  with its Vss pins, the chorus's RES at +5 V [S]. "The effect chips are reset together with the CPU" [D]
  is therefore a statement about what was seen (the 129-step frame comes back after a reset of
  the CPU), not about a wire. What brings it back is not known and is not needed: the clone builds the 128-step frame
  only (7.7).
- **The LA32 has no reset pin** (IC data p. 7 [S]). Its state after power-on is whatever the firmware's init makes of it
  (`1C2 = 00, 1C3 = 00, …`, `docs/la32_registers.md`).
- **Reverb configuration word** [D]: after reset the reverb chip runs a **129-step frame** and puts constants on the DAC
  bus until the firmware sends the word F800 = 00, 80 FE FF 7F **with P0.3 low**. The chorus follows the 129-step sync.
  **The clone does not build the 129-step frame**: the configuration word is taken as an
  ordinary word for step 00 and has no effect (7.7), so whether the LA32 follows that frame does not arise.
- CPU start: mask ROM reset vector 0351 → `MOV MM,#07H ; BR !2000H` → EPROM [D].

## 3. CPU side

### 3.1 Memory map
`docs/hardware.md`, "CPU memory map" [D] is complete for what the firmware uses. Decode on the board [S]: IC21b
(74HC139), IC18 (74HC10), IC20 (74HC00) on A14 / A15 for the EPROM and the banked window; IC28 for the rest (outputs
RAM pin 3, /ERAM pin 38, CORUS pin 67, SYNT1 pin 80, RS / EC for the LCD); IC27 for the card. **The tone RAM's chip enable does not pass IC27** (from the schematic): IC21b (74HC139; /G = IC28's /ERAM, A = P0.7, B = P0.5) Y0 → IC16c (an inverter, R32 10 kΩ
to ground) → IC19b (74HC00 on the battery's +4.3 V) with /RESET → IC24 /CE; IC24's A14 = P0.6. IC27's pin "RCS" is
in its pin table and in none of the four schematics. **The EPROM's decode** [S: traced on the 400 dpi scan, overlays checked]:
Y3 (pin 9) → IC18a pin 2; Y2 (pin 10) → IC18a pin 1 and IC20b pin 5; IC18a pin 13 = A15; IC18a → IC18c (pins 9, 10 at
+5 V, an inverter) → IC22 (MBM27C512) /CE pin 20, so /CE = A15 · Y2n · Y3n. IC20a–d (74HC00) → IC20c pin 8 → IC22 pin 27
(A14) = /A15 · A14 + A15 · Y2n; IC22 pin 1 (A15) = CPU A15. Hence CPU 0000–7FFF = EPROM 0000–7FFF, Y2 (banks 4 / 5) =
EPROM 8000–BFFF, Y3 (banks 6 / 7) = C000–FFFF; P0.6 reaches no input of it (the emulator's map, `model/emu/d550.cpp`). IC28 also holds the address latch (ALE, AD0–7 → A0–7 outputs) [S].

Not known [O]: what the unused addresses in E800–FDFF return. The monitor found that the gate-array space floats except
F9BF [D]; the emulator returns FF [E]. The firmware does not depend on it.

### 3.2 Ports and pins of the CPU (new, from the schematic and the listing)
| Pin | Direction (firmware) | Wired to | Use |
|---|---|---|---|
| P0.0, P0.1, P0.2 | out | **P0.0 (pin 1) → Q5 → CN6 "CHASE"; P0.1 (pin 2) → Q6 → "MONO"; P0.2 (pin 3) → Q7 → "MIDI"** (DTC124EK, emitters at ground, the LEDs' common at +5 V: a high pin lights its LED) [S: read on the 400 dpi scan; it agrees with the code's reading in the next column] | the firmware also **reads these latches back** as mode flags [F]. From the code: **P0.0 = the chase function is on** (`tick_chase` L:276F counts the chase clock only then, L:2CAD works only then); **P0.2 = the MIDI LED**: set when a message arrives (L:5387), cleared at least 71 ms later when no voice sounds (`midi_led_off` L:2793, from the main loop, not from a handler); **P0.1 = mono mode with omni off**: set by the Mono message and by Omni Off in mono mode (L:4FBC, L:5003), cleared by Poly and Omni On (L:4F77, L:502B), put right after a change of the settings (L:58AA–58B3); read back as "a bender per voice" by the bender message (L:4D31) and by the note code (`BF P0.1` at 2A11, 2A2A) [F]. Which LED each pin drives: the schematic agrees (column "Wired to") |
| P0.3 | out | **the reverb chip's pin 22, INCK** ("Data latch clock input for initialization", service notes p. 6), with one resistor of RA8 (15 k) to +5 V; not through the gate array [S: p. 13, the line followed on the 300 dpi image by eye; **followed again with the line tracer on the 400 dpi scan, from IC9 pin 22 to CPU pin 4: the same net, no other pin on it**] | low for 3.1 ms at power-on, around the reverb chip's configuration word (`reverb_init` B4:AE01–AE43), high otherwise; `reverb_update` sets it at every call [F][D] |
| P0.4 | in (PM0 = 10H is written once); out and low only at 21A5 (`CLR1 P0.4 ; CLR1 PM0.4`) | **pin 5 is tied to /EA (pin 51); R40 (15 k) pulls the net to +5 V** [S] (RA8 is on pins 8, 7, 6, 4 only) | switches the low 8 KiB to the EPROM's own 0000–1FFF: the L.A. chip test (Write held at power-on) [F][E]; `docs/firmware.md` |
| P0.5–P0.7 | out | bank select: bank = P0.5·4 + P0.7·2 + P0.6 [D] | |
| P1.0–P1.2 | — | CN4 with pull-ups [S] | unused by the firmware [F] |
| P1.3, P1.4 | out | IC21a (74HC139) A (pin 2) / B (pin 3), R39 / R38 15 k to +5 V, /G at ground; **the decoder's four outputs are drawn without pin numbers and without a line: not connected** [S] | set / cleared only by four routines of the EPROM's own low 8 KiB, the L.A. chip test (E:0270, 0325, 0402, 0467; `fw/ann/eprom_low.asm.ann`) [F]; the mask ROM has tables and other code at those addresses |
| P1.5, P1.6 | in (PM1 = 60H) | pins 14, 15: one resistor of RA9 (15 k) to +5 V each and nothing else; NMI (pin 17), RxD and TxD have the other resistors [S] | unused: they read 1 |
| P2.0 NMI | in | pull-up [S] | none |
| P2.1 INTE0 | in | LA32 /INT; also read as a port bit (0BAE, 8333) [D][F] | |
| P2.2 INTE1 | in | IC28 INT2 (pin 36) [S]; read as a port bit while the reverb set-up polls it with interrupts off (`bt P2.2,$` at B4:AE2B: it waits for the pin to be low, without a limit) [F] | the gate array's report: a reverb word answered, an LCD send finished. Falling edge; it must stay low for three CPU clocks (2 µs during the set-up's 1.5 MHz) [M: NEC PDF 178] |
| P2.3 INTE2 | in | CPU pin 20, drawn as /INT2: runs to one resistor of RA15 (15 k × 4 to +5 V) and nowhere else [S: p. 13, the line followed on the 400 dpi image and read a second time at 400 dpi; no junction dot on it] | **unmasked by the firmware** (EXIC2 = 07H at 2269) but the jump-table slot is empty: the line has to stay high (findings O21) [F]. **Closed without a continuity check:** [S] the schematic shows a pull-up only, read twice at 400 dpi; [F] the firmware unmasks INTE2 with no handler, so a pin that went low would crash a working instrument, and the instrument works. **The clone ties INTE2 high.** No bench list asks for the check any more |
| P2.4 TxD, P2.5 RxD | | MIDI out, MIDI in (6N137) [S] | 31250 baud |
| P2.7 /CTS | in | pin 24: **at ground** (a line to the D ground symbol below the pin; the pull-ups beside it are RxD's and TxD's) [S] | the emulator assumes CTS low [E]: right |
| P3.0–P3.3 | control mode | ground [S] | |
| P3.6 | in (PM3 = 40H) | IC16d output with both inputs grounded = constant high [S] | board strap? [O] |
| AN0, AN3 | | AN0 through R42 10 k to CN4 pin 2 (DG, digital ground), AN3 tied to AVSS [S] | unused [F: ADM is written 13H and 15H only] |
| AN1 (pin 34) | in | IC26b follower ← R43 100 k ← BATT (the positive pole of BT1, the tone RAM's battery) [S] | A/D, see 3.4 |
| AN2 (pin 35) | in | IC26a follower ← R44 100 k ← CRBT (card battery) [S] | A/D, see 3.4 |
| AVREF (pin 37), AVSS (38) | | AVREF through R41 10 k to +5 V (CN4 pin 1), C45 1 nF to AVSS; AVSS at ground [S] | the A/D's full scale: 3.4, findings S5 |
| /EA | | the P0.4 net; +5 V through R40 [S] | internal ROM on, except in the chip test |

### 3.3 Interrupts
As in `docs/hardware.md` [D]: EXIF0 = LA32, EXIF1 = gate array, TMF0 (10 ms), TMF1 (10.24 ms), serial SEF / SRF / STF.
INTE2 see above. Levels as the firmware sets them (NEC manual Figure 5-4: only the first
register of a group has level bits): serial 0, the external pins INTE0–INTE2 6, both timers 7; handlers, register
banks, times and stack: `docs/firmware.md`, "The main loop and the interrupts". For the clone: the handlers' worst
latencies there (a MIDI byte must be taken within one frame, 320 µs) are properties of this firmware, not of the
board.

### 3.4 A/D converter (the battery checks)
From the code; `docs/firmware.md`, "The battery check", has every statement with its evidence.

- **Two checks** [F]: `battery_check_int` (L:2E72) `ADM = 13H` = select mode, **AN1**; `battery_check_card`
  (L:2E7E) `ADM = 15H`, **AN2**; both then `battery_low` (L:2E92): `ADIC = 47H`, a dummy read of ADCR, `SET1
  ADM.7`, 138 µs of waiting, read ADCR, **below 84H → message** ("Check Internal Battery" / "Check Card's
  Battery", 1.5 s). Nothing else depends on the result.
- **Inputs** [S]: AN1 = BATT (BT1, CR2032) and AN2 = CRBT (the card's battery) through 100 kΩ and a follower each
  (IC26, on +5 V), no divider; AN0 grounded through R42, AN3 grounded. **AVREF through R41 10 kΩ from +5 V**: the
  full scale is the voltage at that pin, which the sheet does not give: 84H is 2.57 V if the pin is at 5 V
  (findings S5; not to be settled: the bench is closed and the clone feeds constants, last item).
- **When** [F]: at power-on (256 ms) and at every patch change (`patch_load`), and around the memory operations.
- **What the firmware assumes of the converter** [F][M]: FR = 1 at 6 MHz (20 µs per conversion, outside the
  manual's table: findings O22); a finished result in ADCR 138 µs after CS is set; CS stays set for ever and ADF
  is set at every conversion, masked (O23); ADCR and ADIC readable / writable at any time.
- **Emulator** [E]: a converter that runs as ADM says (select and scan mode, FR, restart at every
  write of ADM, ADF at the end of each conversion; `firmware.md`, "Emulator"): `d550emu --an 1=N --an 2=M` sets the
  two batteries' inputs, `--adcr N` all four (without either 00H: both batteries low). The start-up's "Check Internal Battery" is set twice with the empty tone RAM: by
  `settings_load` (the range check of the settings) and by the A/D result; with `--adcr 0x84` or more only by the
  first, with `--adcr 0x83` by both (three boot runs). What a low battery alone does with a valid
  tone RAM: the message at every patch change, nothing else [F].
- **For the clone** [D: 9.1]: per channel an 8-bit value, a start pulse out and a busy input
  (7.3.2); the core must accept FR = 1 at 6 MHz and a converter that is never stopped. The D-550 has no real
  converter: **AN1 = 99H** (3.0 V against AVREF = 5 V; the threshold 84H = 2.60 V), AN0 = AN3 = 00H, every busy '0'.
  **AN2 = 99H always** [D: 9.1], as AN1: with any card and with none. `patch_load` measures AN2
  *before* `card_ready` (L:2548, `fw/ann/main.asm.ann`), so a card patch selected with a ROM card or an empty slot
  measures it too. With an empty slot the real D-550 shows only the card message [B; the firmware's text is "Card Not Ready"], although its
  open input reads 2BH–2DH [B: the bench's record adc_1.json]: the battery message is set and at once replaced by
  `card_ready`'s (both through `message_show`, "now"), so 99H shows the same. **A ROM card reads ≥ 84H** [F + M]:
  `patch_load` is the only caller that reaches a ROM card (the other three run after `card_writable` or after a
  write to the card), and on its good path nothing follows that replaces the message, so a low AN2 would show
  "Check Card's Battery" for 1.5 s at every card patch selected; the supplied card and the sound library are ROM
  cards [M: owner's manual PDF 8], and the error table gives that message for the M-256D's CR2016 only [M: PDF
  118]. So the ROM card's VBB is not at ground: +5 V or a divider ≥ 2.6 V, which the firmware cannot tell apart.

### 3.5 From the firmware source
The firmware (mask ROM -022 and EPROM v1.02) is a commented source that assembles to the images (built from the
annotation `fw/ann` over one's own images by `model/tools/fwann.py generate`), with `docs/firmware.md` as its account for readers and `docs/firmware-findings.md` for what is wrong or
strange in it. What of it touches the clone, as pointers:

- **The clone runs Roland's unmodified code, so it copies every finding with it** (B1–B12 in
  `firmware-findings.md`: the TVF depth key follow's wrap B1, the TVA time key follow 4 B2, the pitch envelope's race
  with timer 1 B3, a partial's Init B4, the mode messages' bender B5, the size word of WSD / RQD B6, Exclusive Off
  B7, the refused reverb word that is never sent again B8, the chorus machine B9, Reverb Write B10, the patch memory
  write B11, the key mode at power-on B12). None is patched in the images; a clone that behaved better would not be
  the instrument. B1–B3 are confirmed on the chip [D].
- **What the firmware requires of the hardware**, each row with the instruction that makes it true: the panel port,
  the LEDs and the LCD send (rows K1–K6, L3–L7: `firmware.md`, "What the firmware requires of the panel port, the
  LEDs and the LCD send"), the reverb port, the chorus chip and IC28 (rows R1–R13, C1–C5, L1–L2: "What the firmware
  requires of IC28, the reverb chip and the chorus chip"; 4.1, 7.7), the card and IC27 (K1–K14: "What the firmware
  requires of the card and of IC27"; 4.2), the tone RAM's writers (W1–W12: "The table of writers"; 7.4.2), the
  mask ROM ↔ EPROM interface (seven tool-checked tables: "Power-on and the mask ROM's fixed interface").
- **Tone parameter → LA32 word:** every word the tone code writes, as formulas checked over five emulator runs
  (`firmware.md`, "Tone parameter → LA32 word", `make check-fw-tone`). The clone's CPU runs the same instructions;
  the formulas are the reference for what its LA32 core receives.
- **Times:** the emulator's cycle mode, its default, is the chip's within 1 % on main code (90.5
  ms on the chip against 91.5 ms, the RQ1 stretch of the bench's records) and 1.3 % fast to 4.4 % slow on the mask ROM's
  `partial_ctrl_set` (q59 / q59b); the fast mode is about 5 % short. Times in the source and in
  `firmware.md` say which mode they are (the legend of the marks at the head of `fw/ann/d550.asm.ann`). The board comparison's
  tolerances (8.2) rest on these bounds.
- **The bench's open items:** one stays open, **K2** (whether SMOOTH entries 1 / 2 slew
  as entry 0 does: needs scope / monitor), a rule of the LA32 (its model and the clone's core), not of the firmware;
  until it is measured, the clone's LA32 takes the model's rule.
 **K1** (SMOOTH entry 1 above 8000H) was taken 2026-12-06 and
  is decided: the model's rule is the chip's through CF60H (`make check-la32-k1`). Every other open point of the source has a class
  (why, image, chip, board, audible) that no slot would change (`make check-fw-open`, not in this repository).

## 4. Gate arrays

### 4.1 IC28 (HG61H25B18F): what the CPU sees
| Address | Function | Known | Open |
|---|---|---|---|
| F800–F804 | reverb serial port: F800 = step number, F801–F804 = two 16-bit words, the write of F804 starts the transfer | word format, parity bit (odd over the five bytes, made by the firmware), the configuration word with P0.3 = INCK low [D] `docs/mb87126.md`; **everything the firmware does with the port and requires of it: `docs/firmware.md`, "The effect chips", rows R1–R13** [F]. **Measured from the CPU's side** [D] (the capture set `2026-11-29/ga-sw`): every word is answered by INT2's fall **28.6–34.8 µs** (a null word) and **53.4–59.6 µs** (a program word) after F804: the time moves by about one frame (31.25 µs) between words, as a transfer that waits for the frame does (circuit B), not a free-running clock (≤ 39 µs fixed); a right word gets status 02H, a wrong-parity word 01H (the null words too); **a refused word is dropped** (the upper output's level unchanged by step 36 = 0 with wrong parity, −3 dB with right parity: two runs, the second below the 3 dB threshold set beforehand); a refusal does not stick (the next right word gets 02H without a write of F800); a lone write of F800 starts nothing (16 of them) | not measured, dropped with the serial wire: the bit order and clock on SCK / SXD, BUSY / ERCL, the frame step at which a word acts; the clone has no such wire. The spread of the answer time over many words (G2, dropped): two words show 26 µs of it |
| F840–F87E, F87F | LCD buffer (HD44780 type, 2 × 40): F840 instruction, F841… data, any write to F87F sends | protocol as the firmware uses it [D]; the main loop's sends work with any send time, the power-on's (counted waits, interrupts off) not: with 400 µs per byte and more its glyphs land on the display as "#" (`firmware.md`, rows L1, L5) [E]. **Measured 2026-11-29** [D]: **a send takes 23 µs + 62.3 µs per byte** (two frames a byte: 3 bytes 204–210 µs, 41 bytes 2573–2579 µs after F87F), then INT2 falls with bit 2; **it sends from F840 up to the last buffer address written** (17 bytes for writes of F840, F841, F842, F850; a write of F841 28 µs into a send cut it to two bytes); the gate array has taken F841's byte by then (the display showed the old byte) | a send whose middle bytes were not written since the last send showed wrong characters in two places (place 3 twice, place 11 once: "ABA34567898BENCZ") [O: the log has no LCD data lines; a full line was exact]. The firmware's sends: no fault seen |
| F93F | panel key matrix: write the scan lines (a walking 0 selects), read the return lines (0 = a key is down) | [D][F]; pins S0–S7 / R0–R7 [S]; **the matrix, the key table and what the firmware requires of the port: `docs/firmware.md`, "The key matrix" and rows K1–K6**: 5 scan lines × 8 return lines, 36 keys, a diode per key, 15 k pull-ups on both sides; read 7.3 µs after the write, once per pass of the main loop. FFH with no key down for every scan line [D] | the rise time of a return line when the scan moves on (the firmware allows 7.3 µs); DSCAN goes to a pull-up only (not measured: dropped) |
| F9BF (alias F97F) | status: bit 0 = the word was refused (parity), bit 1 = word taken, **bit 2 = an LCD send has ended** | **measured 2026-11-29** [D]: **00H at rest** (17 reads; bits 3–7 driven 0; F97F the same byte, while the undecoded F9BE / F9FF return their own low address byte from the bus); **bit 2 is an event flag**, set when a send ends and cleared by the read (04H, then 00H), not the level "LCD idle"; **one read returns one report**: with an answer and a send's end both pending the first read gives 02H, the second 04H. **INT2 falls at a report and stays low until F9BF is read** (3.4 ms and 20 ms tried, no timing); the read releases it, and **a second pending report pulls it low again at once: a new edge (EXIF1) for every report**, the high time shorter than one sample (6.2 µs). **A write of F800 clears the status bits but not INT2**; the next read (00H) releases INT2. Bit 0 is cleared by the read as bit 1 | which report comes first when two are pending at once (the one test had the answer first in time) |

**For the clone's port (the consequence of the table):** (1) per report source
(the reverb answer: bit 1 or bit 0; the LCD's end: bit 2) one pending flag; INT2 low while any flag is pending; **a
read of F9BF returns one pending report (one bit), clears it and releases INT2 for a short time** (the clone: 2 µs,
7.7), so that a second
pending report makes a fresh falling edge; (2) **a write of F800 clears the reverb flags, not INT2**; (3) answer a word
with bit 1 (the clone's words have the right parity), **53–60 µs or 29–35 µs after F804 as the frame falls**: the
simplest model of the measured times is "the transfer starts at the next frame start and the answer comes a fixed
time later" (fixed part not measured to better than a frame; the board model took the frame rule, the next frame
start + 25.5 µs, and the clone's block follows it: 7.7; the firmware cannot tell); with bit 0 only for a word of
wrong parity, which is dropped; (4) the LCD
send as measured: 23 µs + 62.5 µs (two frames) per byte from F840 to the last address written, bit 2 and INT2 at
its end; (5) bits 3–7 read 0; F97F = F9BF; (6) P0.3 is the reverb chip's INCK, not the gate array's (the clone's reverb
core has no INCK: 7.3.3);
(7) the chorus chip's F007 reads 7FH on the instrument (bit 7 never set in 105 reads at every phase): 7FH with bit 7
= 0 is the measured value; the firmware tests only bit 7.

Further pins [S]: O0–O7 (pins 42–49, LCD data), RS (40) / EC (41: the LCD's E), TMB (pin 74, from the reverb chip's
"time base" output, pin 18), LOAD (pin 72, the frame sync behind R55: 2.2), CLK (pin 78: the inverted CK16M,
16.384 MHz: 2.1), SCK (68) / SXD (69) / ERCL (71) / BUSY (70) to the reverb chip's pins 26 / 25 / 23 / 24, **DSCAN
(pin 37): to one resistor of R17 (15 k) to +5 V and nowhere else** [S: traced], ARS (34: R45 15 k to
+5 V), SINT1 / SINT2 / TEST1 / TEST2 (75, 76, 77, 79: at ground with the Vss pins), INT1 (35), SYNT2 (1), IRAM (2),
ERAM (39): not connected. **The LCD's R/W (CN11 pin 5) is at ground** [S]: the gate array cannot read the
controller's busy flag, so it paces the send itself. **TMB, LOAD and CLK show that the serial port runs in the sound
clock domain and is tied to the frame**: the transfer is the system's one synchroniser between the CPU and the reverb
chip. The reverb chip's own lines for these pins (service notes p. 6): SCK "Serial data read-in clock input", SXD
"Serial data input", BUSY "Serial data transfer error output (Parity check)", ERCL "Busy reset input", TMB "Time base
signal output", INCK "Data latch clock input for initialization".

Everything about the gate array comes from the firmware, from the pins and from what the CPU sees of it on the bench
(status, INT2, the times). **The emulator's board model models exactly that** (`model/emu/d550.cpp`; `gabench.py
benchcmp`: 32 / 32 bench logs as the emulator has them), so the clone's IC28 block can be checked against the emulator
like every other block. No capture of SCK / SXD / BUSY / ERCL exists, and none is planned: the bench round left the
serial wire out on purpose (the clone has no such wire).

### 4.2 IC27 (µPD65005G-062): memory card
From the code and the schematic; `docs/firmware.md`, "The memory: tone RAM, card, bank switching, the write paths",
has the requirements table K1–K14 with every statement's evidence.

- **Wiring** [S: service notes PDF 7, 13, 14]: IC27 sits between the CPU's bus and the card. In: AD0–7 with ALE
  (it latches the low address itself), A8–A13, **P0.6 on its "A14" pin**, /RD, /WR, /CS = IC21b Y1 (P0.7 = 1, P0.5 =
  0, IC28's /ERAM low). Out to the 34-pin connector: CA0–14, CD0–7 (both ways), CWR → the card's /WE, CCS → "CE"
  (R1 15 kΩ to ground on the card board: a card is deselected while the pin floats), CRD → /OE, MR → "M/R". In
  from the connector: **one status line, CST → SENS**. The card's battery (VBB) goes to the A/D converter (AN2), not
  to IC27, whose BATT pin is at ground with SEL. No pull resistor on CD0–7 or CST; no reset wire.
- **What the firmware needs** [F]: banks 2 / 3 of the window = the card's 32 KiB in the tone RAM's layout (64
  patches, reverb types 17–32, a header of 32 bytes at 0000 in place of the tone RAM's unused first bytes);
  **one address that is not memory: C3:BFFF returns a status byte, bit 1 = a card is ready, bit 0 = it may be
  written**; nothing else: no interrupt, no port pin, no wait. A store must read back in the next bus cycle. The
  bank bits change 2.9 µs before an access and 1.5 µs behind it in the copies (the model's bus; `firmware.md` K8).
- **For the clone:** IC27 is replaced by: (1) the bank decode (known); (2) a RAM image per card "slot" in the
  HyperRAM; (3) a register at bank 3, BFFFH: bit 1 = an image is mounted, bit 0 = it is writable, the other bits
  1 (what the original returns there with a card is test T2, not possible here: no card; the firmware does not
  look); with no image mounted the original's byte, F8H [B: T1], is the model; (4) for a read-only image
  (a ROM card): bit 0 = 0, stores dropped. No timing of IC27 is needed: the firmware waits for nothing.
- **The empty slot, measured** [B: T1, `firmware.md` "The card on the bench"]: C3:BFFF reads **F8H**
  (ten of ten: bit 1 = 0, "Card Not Ready"; bits 2 and 0 low too, so something drives the byte), the rest of the
  window **FFH** (C3:B100–B10F, C2:8000–800F): a card patch's reverb type loaded from an empty slot is 188 bytes of FFH.
- **Open, only a card on the bench can say** [O] (tests T2–T6; **not possible here: no card was at hand**): the byte's bits 7–2 with a card; how two bits come from one status line and what a ROM card (the PN-D50-00) gives; whether a write to
  BFFFH reaches the card; M/R; the access time.
- **Emulator** [E]: `d550emu --card FILE` and the options beside it model the firmware's side (the byte, the bit,
  a store that does not take), not the chip; the default is the instrument's
  empty slot, F8H at BFFFH and FFH in the window: the run card shows "Card Not Ready", as the
  instrument does.

### 4.3 What the clone needs from them
Chip selects and banking (known), the three CPU-visible ports with the status / interrupt behaviour (protocol and
timing as the board model has them: 7.7). The LCD and the key matrix are real parts on FPGA pins (7.4.3).

## 5. Audio path between the chips
Known completely at the word level [D]:

1. **CPU → LA32:** register writes at E000–E7FF (offset = A0–5 | A8–10 << 6), low byte then high byte, the high byte
   commits; reads return the interrupt status; any write clears the interrupt. The timing of a write and of the
   interrupt inside the frame was never measured and is dropped; **the clone defines both**:

   `docs/la32_registers.md`, "Definitions of our own"; 7.3.5.
2. **LA32 → reverb chip:** four 16-bit sums per frame (table in 2.2). The reverb chip forms the tone inputs
   `P(c, 256·s + 255)` from them; partial 2 of each tone passes through steps 13 / 53 and arrives one frame later.
3. **Reverb chip → chorus:** Y3a / Y3b = EQ outputs >> 7, saturated to 16 bits.
4. **Chorus → reverb chip:** L / R at steps 21H / 61H, entering the dry sums as 256·out + 255.
5. **Reverb chip → DAC:** per output a 16-bit word and a nibble from a second product: 20 bits, offset binary.
   LOWER = L, UPPER = R, LOWER one frame behind.
6. **CPU → chorus:** F007 = register (80–DF), F000 / F001 = 12-bit data; the register deadlines inside the frame are
   measured to 0.3 step [D]. F007 bit 7 never set.
7. **CPU → reverb chip:** through IC28 (4.1).

In the FPGA the tri-state buses DR and DC disappear: each word in the table of 2.2 becomes a registered point-to-point
signal, held by its producer or strobed at a step, as the built blocks have it (7.3). The step numbers stay, because the
models' frame delays depend on them (e.g. the chorus latches its lower input at step 52 and the upper at 116, after
using it; in the cores' own numbering these are the reverb's stores 39 / 79: 7.3.3).

## 6. Memories and the FPGA budget

Sections 6–9 are the specification of the FPGA top level. Marks in 6–9: **[M]** measured (a synthesis report, a
simulation or a capture, cited), **[D]** a decision of this specification (its reason beside it, or the section or
README where it is argued), **[O]** open and decided here by the simplest circuit, **[P]** a point still to be decided
(6.0.4). (In sections 1–5, [D] keeps its meaning there: stated in another document.) Where a block exists, its README
is the specification and this page only cites it.

### 6.0 The resource budget and what was to be decided

#### 6.0.2 Block RAM: the sum against 90 RAMB18
A byte-wide memory uses 16 kbit of a RAMB18 (2 K × 9); a RAMB18 is 18 kbit, 1 K × 18 or 512 × 36 (the XC7S25 has 90:
`hdl/mb87137/README.md`, gate 4, Vivado's part data). "Certain" = a measured synthesis or a size that leaves no choice;
"estimate" = a block not built yet.

| Memory | Size | Where | RAMB18 | Certain / estimate | Source |
|---|---|---|---|---|---|
| CPU mask ROM | 8 KiB | block RAM, written through the core's second port (by the flash CPU at power-on, 7.4.2) | 4 | built: two byte lanes, one RAMB36 each | `docs/hardware.md`, "CPU memory map"; `vhdl78312/hdl/upd78312/README.md` 1.7 |
| EPROM 2000–FFFF | 56 KiB | block RAM (`mem_eprom`), written by the flash CPU through the free second port at power-on (7.4.2) | 28 | built: three power-of-two parts (2000–3FFF, 4000–7FFF, 8000–FFFF) = 14 RAMB36 for the firmware and the monitor alike; one 64 KiB array would take 32; stage 1a's monitor ROM, its constant bits trimmed, took 24 | memory map; `hdl/stage1/README.md` 8.2, 11 item 8 |
| EPROM 0000–1FFF | 8 KiB | **HyperRAM** [O] (6.2) | 0 (4 if in block RAM) | certain size, place [O] | read only in the L.A. chip test, with P0.4 = /EA low (3.2) |
| work RAM IC23 | 8 KiB | block RAM | 4 | certain | memory map (C000–DFFF) |
| reverb: working memory 16 K × 24 + coefficient / address memory 128 × 28 | | block RAM | **25** | [M] | `hdl/mb87126/README.md` gate 4 |
| chorus: lines 4 × 1024 × 16 + program ROM 256 × 40 | | block RAM | **6** | [M] | `hdl/mb87137/README.md` gate 4 |
| LA32: register files 192 × 16, state 96 × 26, exp / log-sine ROMs 1024 × 18 | | block RAM | **3** (the control in LUTs) | [M] | `hdl/la32/README.md` 3 |
| CPU micro-ROM, decode and class ROMs, the operand former's table | | block RAM | **7** (2 RAMB36 + 3 RAMB18) | [M]: the core's 4 RAMB36 + 3 RAMB18 less the mask ROM's two lanes | `vhdl78312/hdl/upd78312/README.md` 3.1; `hdl/stage1/README.md` 8.2 |
| CPU internal RAM | 256 B | distributed RAM (single-port LUT RAM, one access per state) | 0 | built (the core's 56 LUT RAM) | `vhdl78312/hdl/upd78312/README.md` 1.1, 3.1 |
| boot ROM | 4 KiB (3 522 bytes used, with the loader over MIDI) | block RAM, in the bitstream | **2** | [M] the assembled size (with the loader over MIDI, 7.4.1); the RAMB18 count by the decode (4 KiB byte-wide = two RAMB18), not yet by a build | `hdl/boot/README.md` 4, 8; 7.4.1 |
| flash CPU: program and data | 12 KiB (RV32IC; 16 KiB for RV32I) | block RAM, in the bitstream (our code) | **6** (RV32IC), 8 (RV32I) | [M] the linked program (`fw/flash`'s skeleton as measured for the choice of the core, 7.4.2 "The core and its size"; gcc 14 / clang 19 `-Os`): RV32IC 9 811 / 11 332 bytes with data and stack, RV32I 13 021 / 14 552; the RAM is two read ports (true dual port, a RAMB18 at most 18 bits wide), so it comes in 1K x 32 banks of one RAMB36: 10 KiB would take the same 6 RAMB18 as 12 KiB, hence 12 KiB; [M] synthesis: 3 RAMB36 for 12 KiB (both cores) | `hdl/flash_cpu/reports/sizes.txt`, `syn_summary.txt`; 7.4.2 |
| the command channel's page buffer, 256 B | | distributed RAM | 0 | estimate | 7.4.2 |
| audio interpolator coefficients | 288 × 18 bit (192 kHz grid), as built; with the sample buffer 2 RAMB18 | block RAM | 2 | measured (`hdl/audio_out`) | 6.0.4 (b), 7.5 |
| LCD buffer 64 B, LA32 ring store 64 × 14 | | distributed RAM | 0 | certain | 4.1; `docs/la32_registers.md`, "Resources and budget" |
| tone RAM 32 KiB, 64 cards of 32 KiB, their shadows, the safe harbor and the staging area, PCM ROM 512 KiB | | HyperRAM | 0 | decided (6.2) | 6.2 |
| test blocks (not in the instrument, not in the sum) | the full design's debug FIFO, 4 KiB (8 KiB in the builds measured); stages 2 – 4's capture and word buffers | block RAM | the full design: **4** as measured (8 KiB), 2 as joined (4 KiB, not built yet); stages 2 / 3 / 4: 1 / 1 / 2 | [M] for the 4 | `hdl/vhla_synth/README.md` 4.1, 8.2; the stages' 8.2 |

**Sum, as built and measured (2026-12-06):** mask ROM 4 + EPROM 28 + work RAM 4 + reverb 25 + chorus 6 + LA32 3 +
the CPU's tables 7 + internal RAM 0 + boot ROM 1 + audio 2 = **80 of 90**; no row is an estimate any more. That leaves
10 RAMB18 for an integrated logic analyser. The first-stage design uses 44 of them (the EPROM, the work RAM, the CPU
with its mask ROM and tables, the boot ROM: `hdl/stage1/README.md` 8.2). **The whole instrument as built (`hdl/vhla_synth`,
build 94a0a348) uses exactly the 80**, and 84 with its test-only debug port's FIFO (4): 6 left
(`hdl/vhla_synth/README.md` 8.2). **With the flash CPU** [its program and its RAM [M]: 7.4.2, "The core and its size"]: its program and data 6 (12 KiB,
RV32IC, 3 RAMB36 as synthesised; the core's register file in LUT RAM), the boot ROM 1–2 instead of 1: **86–87 of 90** for the
instrument, **90–91** with the debug FIFO as built; the flash CPU's
large data (labels, the slot table) stay in the HyperRAM. **The test build instead takes a smaller debug FIFO** [D]: the full design's
debug FIFO goes from 8 KiB (2 RAMB36) to 4 KiB (1 RAMB36): −2 RAMB18, **88–89 of 90 with the FIFO** (as joined: the boot ROM stays 1, 1 773 of its 2 048 bytes, so
86 + 2 = **88** by the sum), and step 1 below is
not needed for it. **As built** [M: build 513e6f1b, the build's `utilization.rpt` and
`util_hier.rpt`]: **38 RAMB36 + 12 RAMB18 = 88 of 90**, **44 of 45 block RAM tiles: one tile (two RAMB18) is left**.
The RAMB36: the EPROM 14 and the work RAM 2, the reverb's memory 12, the chorus's lines 2, the CPU 4 (the mask ROM's
two lanes and two of its tables), the flash CPU 3, the debug FIFO 1. The twelve RAMB18: the CPU's tables 3, the LA32 3
(register files, state, the ROMs), the chorus's program ROM 2, the reverb's coefficient / address memory 1, the audio
interpolator 2 (buffer, coefficients), the boot ROM 1. That is the sum above, row for row. **The loader over MIDI** (7.4.1) grows the boot ROM
to 4 KiB, two RAMB18: **89 of 90** by the sum, the last tile's second half (the build to show it). The debug FIFO's
needed depth was never measured (the debug stream comes in bursts, 60 KB/s on average against the link's 91.9 KB/s,
`hdl/vhla_synth/README.md` 6.2); that 4 KiB holds is shown by `board-gate`'s own check (no record lost, OVF 0) and a fill
high-water mark.
**First figure** [M: reconstructed from three stored captures of the debug stream with
a program not kept here: the records' times in, 1 072 clocks a byte out]: **the highest fill is 2 643 bytes**,
in the firmware's power-on burst at 0.213 s (the same in the three captures); behind it the board gate's session
(15.9 s, 57.6 KB/s) never passes 2 048. A 4 KiB FIFO drops nothing below a fill of 4 066 (4 096 less the longest
record, 30 bytes), and below that it behaves as the 8 KiB one record for record: **1 423 bytes of room**. **The
test song** (a capture on the flash's build, 238 s, 53.5 KB/s, the firmware writing to the end):
**915 bytes** at most, never above 1 024; its program changes (about 90) are far below the power-on burst. The link
damaged about 8 % of that capture's blocks (bytes lost on the way to the host: the fill is too low inside those),
so the song's figure is that of the other 92 %. **The RTL's own mark** (the FILL record, built with the join of
the flash CPU into the full design: the highest `wp - rp` since the configuration, sent behind every BLK; `s5board.py` requires it at or below
4 066): in the unit bench only (105 bytes in its made-up run); built in 513e6f1b, no board figure yet (the board gate
and the song with the debug stream would give it).


**If a block RAM is needed** (88 of 90 as built with the debug FIFO; 86 without it), move in this order (each with its cost; none touches a sound block's timing):
1. The micro-ROM in its shared-prefix form (932 words: 4 instead of 7 RAMB18): the sequencer runs the prefixes
   through micro-branches, which `m3.Seq` already does; no state is added.
2. The chorus program ROM into LUTs: −2 RAMB18, +139 LUT (549 against 410, `hdl/mb87137/README.md` gate 4 table).
3. The boot ROM and the coefficients into LUT ROM: −1 to −3 RAMB18, about +100 to +300 LUT (estimate).
4. Last: the EPROM's banked part (8000–FFFF, 32 KiB) into the HyperRAM: −16 RAMB18; the CPU then fetches from the
   HyperRAM whenever the firmware runs banked code, up to 47 accesses per frame (6.3), and every such fetch has
   the CPU's deadline of 7.8 (met with the priority PCM first). The work RAM never moves: it holds the stack, and
   every access would be a transaction.

The EPROM's low 8 KiB are already in the HyperRAM ([O]: 6.2): that saves 4 RAMB18 and costs the arbiter nothing
new, because the CPU is a HyperRAM client anyway (tone RAM, card) and the chip test is the only code that runs there.

#### 6.0.3 Logic: LUT / FF / DSP sum
The XC7S25: 14 600 LUTs, 29 200 FFs, 80 DSP48 (`hdl/mb87137/README.md`, gate 4). Rows without VHDL are ranges with
their basis.

| Block | LUT | FF | DSP48 | Status and source |
|---|---|---|---|---|
| chorus `mb87137_wrap` | 410 | 393 | 1 | [M] `hdl/mb87137/README.md`, gate 4 (slack +2.178 ns) |
| reverb `mb87126_wrap` | 438 | 567 | 1 | [M] `hdl/mb87126/README.md` 3 (slack +2.912 ns) |
| LA32 | 1 407 | 1 062 | 1 | [M] `hdl/la32/README.md` 3 (slack +1.27 ns, accepted against +1.5) |
| CPU `upd78312_chip` (core, serial interface, ports, the timer side) | 3 685 | 1 261 | 0 | [M] `vhdl78312/hdl/upd78312/README.md` 3.2 (slack +2.511 ns); in the joined stage 1 3 624 / 1 214. The A/D converter is built: in build c1b89c52 the CPU with it is 3 700 LUT / 1 246 FF; the PWM unit is not built (deferred): the two about 150–250 LUT more by the units' sizes so far (the same README) |
| `d550_wrap` (`d550_bus`, `d550_ga` with `d550_keys`, `d550_card`) | 263 | 265 | 0 | [M] `hdl/d550/README.md` 3 (slack +4.166 ns) |
| HyperRAM unit `hyperram` (controller, read-word finder, arbiter, PCM adapter) | 423 | 415 | 0 | [M] `hdl/hyperram/README.md` 2.5 (slack +2.369 ns); its I/O layer 2 LUT + 9 ISERDESE2, 21 ODDR, 9 IOBUF |
| boot devices (`boot`: SPI master, CRC32, registers) | 125 | 96 | 0 | [M] in stage 1, `hdl/boot/README.md` 8 |
| flash CPU `flash_cpu` (the RISC-V core; its HyperRAM port with writes, the write counters, the command channel with its page buffer, the card base, the power-fail input; the boot devices' load window and the main CPU's SPI path go) | 1 836 | 1 350 | 0 | [M] the block, out of context, placed and routed at 98.304 MHz (WNS +1.939 ns; 152 LUT RAM, of them 96 the page buffer; 3 RAMB36 counted in 6.0.2): the core with its program RAM and bus stub about 1 100 LUT / 713 FF, the hardware around it the rest (`hdl/flash_cpu/README.md` 5.3; the estimate was 1 350–1 550 / 750–1 100). It replaces `nvwriter` (200–450 estimated, 4 350 as built in an earlier design that was not kept) |
| `audio_out` | 411 | 506 | 2 | [M] with the volume (`hdl/audio_out`, slack +3.477 ns; budget 250–600 / 200–600, the FF bound raised from 450 and DSP48 from 1 for the volume); without it 391 / 438 / 1 |
| `vol_pot` (the volume pot: window counters, divider, table in LUTs) | 168 | 173 | 0 | [M] (`hdl/vol_pot/README.md` 1, slack +3.509 ns; the test ports included; no block RAM) |
| clock, reset, pad synchronisers | 50–120 | 40–100 | 0 | estimate; as built the clock is **two MMCMs and 4 BUFG** (the cascade of 7.1; the part has 3 MMCMs: stage 1's utilisation report) |
| debug port `vhla_synth_dbg` (test only; replaces the planned `dbg_if`) | 907 | 1 668 | 0 | [M] `hdl/vhla_synth/README.md` 8.2; not part of the instrument, not in the sum |
| **Sum** | **9 216–9 286** | **6 128–6 188** | **5** | 63 % of the LUTs, 21 % of the FFs, 6 % of the DSPs (the rows above without the debug port; with the volume's rows; without them 9 028–9 098 / 5 887–5 947 / 4) |

**As built in the whole instrument** ([M] `hdl/vhla_synth/README.md` 8.2, build 94a0a348, `reports/util_hier.rpt`): the
CPU 3 637 / 1 220, the LA32 1 464 / 1 092, the reverb 439 / 567, the chorus 414 / 393, `audio_out` with its pad
registers 369 / 434, `d550_wrap` 304 / 304 (the key reader driving pins), the HyperRAM unit 424 / 375, the boot 125 /
96: **7 176 LUT** for the instrument's blocks against the rows' 7 142; with the debug port and the glue **8 156 LUT
(55.9 %), 6 225 FF (21.3 %), 4 DSP**; that build had no flash CPU. **With the flash CPU joined** ([M] build 513e6f1b, its `util_hier.rpt`):
**10 116 LUT (69.3 %), 7 580 FF (26.0 %), 4 DSP**, of them `g_fcpu.u_fcpu` 1 872 / 1 316 (152 LUT RAM; 3 RAMB36), the
CPU 3 653 / 1 221, the LA32 1 530 / 1 094, the reverb 438 / 567, the chorus 414 / 393, `audio_out` 333 / 434,
`d550_wrap` 278 / 286, the HyperRAM unit 532 / 469 (its third port, the flash CPU's, +108 LUT), the debug port 959 /
1 690 (test only). Left on the part: **4 484 LUT** and one block RAM tile, and the CPU's A/D converter (built later, in build c1b89c52) and PWM unit are still to come (150–250 LUT, estimate).

LUTs are the binding resource; the CPU, the widest row, is inside its budget of 4 500 LUT with the A/D converter and
the PWM unit still to come. Timing: every built block closes at 98.304 MHz on its own ([M], rows above), and the
whole joined design meets timing (the full design with the flash CPU, build 513e6f1b: worst setup slack +0.351 ns, the
HyperBus outputs as before; worst hold +0.025 ns, before +0.028 ns; the flash CPU's worst setup +0.680 ns:
`hdl/vhla_synth/README.md` 8.2).

#### 6.0.4 What was to be decided
Each item: the facts, what each choice costs, a recommendation, and the decision (9.1).

**(a) The clock.** [D: the 375 : 1024 lock is decided. The source for the bring-up is the
on-board oscillator; the carrier gets the footprint of a 24.576 MHz audio oscillator on G2 with a jumper to the
DAC's and the S/PDIF transmitter's master clock pins, and which source stays is decided by listening. The source is
a build setting of `clkgen`: switching it while running would need a second MMCM or its reconfiguration port, and
is not built.]
- *On-board oscillator:* the module's 100 MHz SiT8008 sits on L5, which is not a clock-capable pin
  (`SCH-TE0890-01-25-1C.PDF`, bank 34: `IO_25_34`); the MMCM is fed through general routing, as the Trenz reference
  design and our own `te0890.xdc` do (`CLOCK_DEDICATED_ROUTE FALSE`). 100 MHz × 14.5 / 2 / 7.375 = 98.3051 MHz,
  10.7 ppm above 98.304 MHz (the VCO at 725 MHz; built and run on the board in `hdl/hyperram/board`; the
  HyperRAM's clocks come from a second MMCM behind it, 7.1). Pitch: 10.7 ppm is 0.019 cent
  (1 cent = 2^(1/1200) − 1 = 578 ppm). The fractional output divider adds jitter to the clock (Xilinx UG472), which reaches the I2S bit clock and S/PDIF.
- *Audio oscillator:* a 24.576 MHz part on a clock-capable P pin (6.1: G2, G3, B1, C1, C2 on the 2.54 mm outline, F4
  on the 1.27 mm headers only), MMCM integer × 40 / 10 = 98.304 MHz exactly (VCO 983.04 MHz, computed); costs one part
  and one pin, for which G2 is kept free on the 2.54 mm outline (c). **Settled by a second reading of the
  schematic:** PORT_G2 (J2-8) is ball F11, IO_L12N_T1_MRCC_14: the N pin of its pair, so it cannot take a
  single-ended clock, and PORT_G3 (H12, IO_L13N_T2_MRCC_14) cannot either; the list above was a misreading of P for
  N (the schematic's ball and function names are paired by order, not by eye: `hdl/boardtest/README.md`). The one
  header pin confirmed as the P pin of a clock-capable pair by Vivado's package data is **J2-11, PORT_F0, ball H13,
  IO_L14P_T2_SRCC_14** (the build's `pins.rpt`). **Decided:** the oscillator on J2-11,
  LED CHASE on J2-8 (F11, an ordinary output there), as in `hdl/vhla_synth/vhla_synth.xdc` (J2-11 has no port). The other
  header pins' functions are to be read from the package data before the pin plan is fixed.
- *Both:* the system clock is 98.304 MHz (within 11 ppm); both built blocks close timing there with +2.18 / +2.91 ns
  ([M], 6.0.3). The CPU's crystal enable is a phase accumulator, + 125 mod 1024 per system clock: 375 crystal cycles
  per frame (3072 clocks × 125 = 375 × 1024), i.e. exactly 12 MHz × (system clock / 98.304 MHz), jitter one system
  clock (10.2 ns) against an 83.3 ns crystal period. **This locks the two crystals of the original at 375 : 1024.**
  On the instrument they drift, so every phase between CPU and frame occurs and the firmware works with all of them;
  the clone shows one fixed pattern of them. It loses nothing the firmware relies on and gains the lockstep with the
  emulator, which uses exactly this ratio (`model/emu/d550.cpp`, line 1192: "one LA32 sample = 375 crystal cycles").
- **Recommendation:** the on-board 100 MHz through the fractional MMCM, and the 375 : 1024 enable. Keep J2-11 (ball H13,
  the clock-capable P pin on the 2.54 mm outline) unused on the carrier, so that an oscillator can be fitted later
  without a new pin plan.

**(b) The audio output filter and the half-sample offset.** [D: both are kept: the
coefficients follow the measured response up to 15.5 kHz, and UPPER keeps its half-sample offset. The offset can be
switched off by a setting (FC09 bit 1 = 1: no offset; the same coefficients at another phase); the treble curve is
fixed.] [D: the coefficients refitted to the A/B comparison's direct measurement; built in
`hdl/audio_out` (README 4.2): the curve now follows it up to 15.9 kHz, the whole output 1.45 dB lower so that no
full-scale sine saturates.]
- *What is known of the original's analog path* (`docs/hardware.md`, "Analog output chain", read from the service
  notes' schematic p. 13): one PCM54 + 4-bit DAC for both outputs, two sample-and-holds (IC14 µPD4066 with C21 / C22
  4.7 nF, buffer IC13), a passive low pass FL1 / FL2 "TFB-3" whose response the schematic does not give, a
  non-inverting stage with a treble boost (+4.4 dB at 10 kHz, +6.2 dB at 15 kHz), and 2.2 µF coupling (a high pass, measured
  19.65 / 20.05 Hz in the A/B comparison of the clone against the D-550: `docs/hardware.md`, "Analog output chain"). The total response, first measured as hardware ÷ emulator: flat within ±1 dB to
  11 kHz, −0.4 … −1.6 dB at 12–15 kHz, −5.4 dB at 15.5 kHz (`docs/hardware.md`, "Measured total"). **Measured directly**
  (the A/B comparison of the clone against the D-550 through one audio interface, one SAW partial C2 … C6;
  [M] `model/tools/audio_out/ab_treble_2026-12-07.json` and `_top.json`): relative to 1 kHz the instrument's chain is
  +0.42 dB at 3 kHz, +1.45 dB at 8 kHz, +1.15 dB at 11 kHz, −0.14 dB at 13 kHz, −4.70 dB at 15 kHz, −9.07 dB at
  15.4 kHz, −11.9 / −15.2 dB at 15.6 / 15.9 kHz (`docs/hardware.md`, "Measured total"), repeatable to 0.1 dB up to 11 kHz; it replaces the indirect figure (the
  coefficients follow it: 7.5). Above 15.9 kHz nothing is measured, and the bench is closed. The two sample-and-holds take LOWER at 5.33–12.16 µs and
  UPPER at 20.96–27.79 µs after the frame sync (2.2): UPPER is updated 15.63 µs after LOWER, half of the 31.25 µs
  frame. (LOWER being one frame behind UPPER is inside the chips' words and is kept in any case: 5.)
- *What each choice costs:* the 20 Hz high pass and the polyphase FIR exist in every choice (7.5). The treble model
  is a different set of coefficients: no LUT, no DSP. The half-sample offset needs the prototype designed on a 192 kHz
  grid (6 phases instead of 3), which doubles the coefficient memory (about 410 × 18 bit instead of 205 × 18, either
  way within one RAMB18 or about 100–200 LUTs as ROM: estimate) and keeps the same multiplier and the same number of
  products per output (about 68 per channel and output sample at 48 kHz, 6.5 M products per second for both channels
  against 98.3 M of one DSP: estimate for a 100 dB stop band from 17.5 kHz; as built 48 products and 60 / 90 dB: 7.5). Neither can apply in the raw 32 kHz mode.
  What the offset does to the sound: in stereo a 15.6 µs shift between the outputs; in a mono sum of UPPER and LOWER
  carrying the same signal (output mode 1: `docs/hardware.md`, test-point note) a roll-off of |cos(π f · 15.625 µs)|,
  −0.7 dB at 8 kHz and −3.0 dB at 16 kHz (computed).
- **Recommendation** (decided, on the direct measurement up to 15.9 kHz): one coefficient set that follows the measured response up to 15.5 kHz (it costs nothing) and
  keeps the half-sample offset (it costs coefficient memory only), so that the 48 kHz output is as close to the
  instrument's analog outputs as the known facts allow; above 15.5 kHz the anti-image stop band decides ([O]). The
  raw 32 kHz mode stays the bit-exact path.

**(c) The pin plan.** [D] **The 2.54 mm outline only (32 I/Os), so that the module sits on a
breadboard.** The module's I/Os (`SCH-TE0890-01-25-1C.PDF`, page "A-Headers"): PORT_A … PORT_H, 8 bits each = 64 I/Os
on the two 1.27 mm headers J3 / J4; bits 0–3 of each port = 32 I/Os on the 2.54 mm outline J1 / J2; all 3.3 V. The
header J9 (6 pins: GND, +5 V and FTDI_0-3 through 330 Ω; drawn as a crossed-out placeholder in the schematic, mounted on
the module used here: `hdl/vhla_synth/README.md` 5) and the two LEDs D14 / C14 are separate pins.

| Signals | Pins | Direction | Source and note |
|---|---|---|---|
| LCD DB0–DB7, RS, E | 10 | out | decided: 4.1, 7.4.3 |
| key matrix scan S0–S4 | 5 | out | direct; `docs/firmware.md`, "The key matrix" (5 × 8, 36 keys); pins proposed in the full design (table below) |
| key matrix returns R0–R7 | 3 | load and clock out, data in | **through a 74HC165 on the carrier** (7.4.3): 8 lines on 3 pins, read once per scan-line write after a fixed delay; pins proposed in the full design |
| LEDs CHASE, MONO, MIDI | 3 | out | 3.2 (P0.0–P0.2); pins proposed in the full design |
| MIDI IN, MIDI OUT | 2 | in, out | 3.2 (RxD, TxD); opto-coupler (its output pulled up to 3.3 V) and driver outside; THRU is a buffered copy of IN made on the carrier, no pin |
| I2S BCK, LRCK, DOUT | 3 | out | 7.5; J2-3 (ball D12), J2-4 (E13), J2-6 (F14) (`hdl/vhla_synth/PARTS.md`) |
| XSMT (the DAC's soft mute) | 1 | out | J2-7 (ball E12); 7.5: high from the boot's end; a pull-down on the carrier keeps the DAC muted while the FPGA is not configured |
| reset | 1 | in | 7.1; not needed if the module's own button serves ([O]: not checked) |
| master clock for the S/PDIF transmitter | 0–1 | out | 7.5: only if the chosen part needs one |
| **sum** | **28–29** | | **3–4 of the 32 spare; G2 (clock-capable) stays free for decision (a)** |
| S/PDIF | 0 | | **made outside the FPGA** by a transmitter on the I2S lines (7.5) |
| DAC master clock | 0 | | the PCM510x makes its own from BCK with SCK at ground (TI's data sheet) |
| memory card slot | 0 | | card images in the HyperRAM |
| status LEDs (boot, save pending) | 0 | | D14 / C14 |
| debug stream (test only) | (0) | out | J9-5 in the full design (J2-19 in earlier builds): FTDI_2, ball A5, through 330 Ω; not part of the instrument and not one of the 32 outline pins. J9: J9-1 GND, J9-2 FTDI_0 (A13), J9-3 +5 V, J9-4 FTDI_1 (A12), J9-5 FTDI_2 (A5), J9-6 FTDI_3 (B5) (`hdl/vhla_synth/README.md` 5) |
| battery inputs, volume, LCD contrast | 0 | | constants (3.4); analog (9.4) |

**Pins assigned so far** [D; balls verified on the schematic drawing and against Vivado's package
data, `hdl/boardtest/README.md`]. The first-stage top level uses the final pins, so the breadboard wiring stays.

| Signal | Port | Header pin | Ball | Note |
|---|---|---|---|---|
| LCD RS, E | PORT_A0, A1 | J1-1, J1-2 | A2, C4 | LCD connector pins 4, 6 |
| LCD DB0–DB3 | PORT_A2, A3, B0, B1 | J1-3, 4, 6, 7 | D4, A3, B2, C1 | LCD connector pins 7–10 |
| LCD DB4–DB7 | PORT_B2, B3, C0, C1 | J1-8, 9, 11, 12 | D2, F1, F3, F4 | LCD connector pins 11–14 |
| MIDI IN (CPU RxD) | PORT_H0 | J2-1 | E11 | idle high; during development a 3.3 V USB serial adapter at 31 250 baud, its TXD through a series resistor |
| MIDI OUT (CPU TxD) | PORT_H1 | J2-2 | C10 | idle high |
| I2S BCK, LRCK, DOUT, XSMT | PORT_H2, H3, G0, G1 | J2-3, 4, 6, 7 | D12, E13, F14, E12 | [D: four J2 pins next to the serial pins] (`hdl/vhla_synth/PARTS.md` 7); a PCM5102 board, SCK at ground |

**Proposed for the carrier** (`hdl/vhla_synth/README.md` 5; built and run on the board: a 74HC165 at
3.3 V wired on them was checked by hand; the carrier's schematic, `hw/carrier`, takes them as they are, with a 74LV165 in the '165's place):

| Signal | Port | Header pin | Ball | Note |
|---|---|---|---|---|
| key scan S0–S4 | PORT_C2, C3, D0, D1, D2 | J1-13, 14, 16, 17, 18 | H3, J3, K3, L2, M2 | beside the LCD (the panel cable's side) |
| the '165's SH/LD, CLK | PORT_D3, PORT_E0 | J1-19, J2-16 | M4, J12 | |
| the '165's QH | PORT_E1 | J2-17 | M14 | input with the FPGA's pull-up: no '165 reads FFH (no key) |
| LEDs CHASE, MONO, MIDI | PORT_G2, F1, F2 | J2-8, 12, 13 | F11, J13, L12 | high = on; CHASE on J2-8 (6.0.4 (a)) |
| debug stream (test only) | FTDI_2 | J9-5 | A5 | 918.7 kbit/s, transmit only; bank 34, through 330 Ω |

Not assigned: reset (the module's button may serve, [O]) and a master clock for an S/PDIF transmitter (only if the
part needs one). Free on the 2.54 mm outline: PORT_F0 (J2-11, H13: kept for the audio oscillator, decision (a)),
PORT_G3, PORT_F3 (L14, DOUT_CSO_B: no input), PORT_E2, PORT_E3 (J2-19, which an earlier build used for the debug stream).

Considered and not taken: a 3-to-8 decoder on the scan lines (the firmware only writes a walking 0: `key_scan`; it
would save 2 pins) and the 1.27 mm headers. The FPGA's pin assignment is a constraint file of the top-level session.

### 6.1 The board: Trenz TE0890 S7 Mini [D]
From its schematic (`SCH-TE0890-01-25-1C.PDF`, REV01, Trenz Electronic's download for the module, outside this repository)
and the Trenz reference design (`test_board`, Vivado 2023.2):

| Item | Fact | Source |
|---|---|---|
| FPGA | **XC7S25-1FTGB196C**: 14 600 LUTs, 29 200 FFs, 45 RAMB36 = **90 RAMB18**, 80 DSP48 | [M] Vivado 2026.1 part data, `hdl/mb87137/README.md` gate 4 |
| Clock | 100 MHz SiT8008BI on L5 (`IO_25_34`: not clock-capable) | schematic, bank 34 |
| HyperRAM | **IS66WVH8M8BLL-100B1LI**, 64 Mbit, 3.3 V, single-ended clock (N1), /CS P2, /RESET P3, RWDS P4, DQ0–7 on banks 14 / 34; run at the system clock on this board (`hdl/hyperram/README.md` 4) | schematic; the `te0890.xdc` of an earlier project; the data sheet ISSI IS66/67WVH8M8ALL/BLL Rev. B2 (6.3) |
| Flash | **ISSI IS25LP064A** on the board (JEDEC ID 9D 60 17 as Vivado read it; Vivado programs it only under that part's name); the schematic names a Micron N25Q064A13ESE40F, and the design meets both parts' figures. 8 MiB, 3 V, SPI × 1 (HOLD# and W# at 3.3 V: the status register's protection is not armed by the pin): S# C11, DQ0 B11, DQ1 B12, C from CCLK A8 (through STARTUPE2). The boot reads with READ 03H at SCK = clk / 4 = 24.6 MHz (ISSI fC ≤ 50 MHz, Micron fR ≤ 54 MHz); no margin is negative for either part | the board; the schematic, bank 14 and bank 0; both data sheets (ISSI Rev. A18, Micron Rev. K); `hdl/boot/README.md` 2 |
| I/O | all 3.3 V. PORT_A … H, 8 bits each = **64 I/Os** on the 1.27 mm headers J3 / J4; the 2.54 mm outline J1 / J2 carries bits 0–3 of each port = 32 I/Os | schematic, page "A-Headers" |
| Clock inputs | a single-ended clock must use the P pin of an MRCC / SRCC pair (Xilinx UG472): **G2, G3, F4** (bank 14) and **B1, C1, C2** (bank 34); the N pins of the same pairs (G6, G7, F0, C5, C6) cannot. **[O] contested:** stages 4 and 5 read PORT_G2 = ball F11 and PORT_G3 = H12, which Vivado names IO_L12N_T1_MRCC_14 and IO_L13N_T2_MRCC_14 (N pins); see 6.0.4 (a) | schematic: `IO_L12P_T1_MRCC_14` = PORT_G2, `L13P_T2_MRCC_14` = G3, `L14P_T2_SRCC_14` = F4, `L11P_T1_SRCC_34` = B1, `L12P_T1_MRCC_34` = C1, `L13P_T2_MRCC_34` = C2 |
| Other | 2 user LEDs (D14, C14); header J9 (GND, +5 V, FTDI_0-3 through 330 Ω), drawn as a crossed-out placeholder, mounted on the module used here (`hdl/vhla_synth/README.md` 5); JTAG; 8 test points TP0–TP7 | schematic |
| Reference design | MicroBlaze + **OpenHBMC** at 100 MHz (clocks at 0° / 90° / 180°, 200 / 300 MHz for the capture): 100 MHz HyperBus works on this board with the −1 part | the reference design |

### 6.2 Where each memory lives, and the HyperRAM map
Block RAM holds what 6.0.2 counts; the HyperRAM holds the PCM ROM, the tone RAM and the cards ([D]; all 64
cards with the shadows and the flash CPU's buffers [D], 7.4.2) and the EPROM's low 8 KiB ([O], 6.0.2). Map
of the HyperRAM, byte addresses ([O]; the rows from 108000 are the flash CPU's, 7.4.2):

| HyperRAM | Content | Why |
|---|---|---|
| 000000–0FFFFF | **the LA32's own byte address space**: PCM A at 040000–07FFFF (IC30), PCM B at 080000–0BFFFF (IC29); the rest is not written (it holds what the device holds after power-up; nothing reads it: the firmware's waves lie in 040000–0BFFFF; the reference `la32sim` has zero there) | the LA32's `pcm_addr` (byte address bits 19–1, `docs/la32_registers.md` port list) goes to the controller unchanged: no translation; the ROMs sit at 40000–BFFFF in the LA32's space (`docs/pcm_rom.md`) |
| 100000–107FFF | tone RAM IC24, 32 KiB (banks 0 / 1 of the window) | above the LA32's 1 MiB, so no PCM address can reach it |
| 108000–10FFFF | free | |
| 110000–111FFF | EPROM 0000–1FFF (the L.A. chip test) | 6.0.2 |
| 112000–11FFFF | free | |
| 120000–127FFF | the tone RAM's shadow (the image as the flash holds it) | 7.4.2, the compare |
| 128000–12FFFF | the safe harbor (one snapshot at a time) | 7.4.2, R-snapshot |
| 130000–137FFF | free | |
| 138000–1383FF | the 65 labels, 16 bytes each (index 0–63 the cards, 64 the tone RAM) [D] | 7.4.2, "The cards" |
| 138400–1FFFFF | free | |
| 200000–3FFFFF | cards 0–63, 32 KiB each at 200000 + n × 8000 (banks 2 / 3 of the window: `d550_card`'s card base) | 7.4.2, "The cards": a switch moves no data |
| 400000–5FFFFF | the cards' shadows, at 400000 + n × 8000 | 7.4.2 |
| 600000–63FFFF | the staging area, 256 KiB (a fixed image up to a PCM ROM; a record uses its first 32 KiB; the backup's record) [D] | 7.4.2, the command channel |
| 640000–7FFFFF | free | |

What the LA32 would read outside 040000–0BFFFF is whatever the device holds ([O]; the reference has zero): the firmware's start addresses are 40H–B8H in 4 KiB units
(`docs/pcm_rom.md`); what the original's ROM decode returns there is not known and nothing uses it.

### 6.3 HyperRAM transactions and load
Data-sheet values (ISSI IS66/67WVH8M8ALL/BLL Rev. B2, the 3.0 V / 100 MHz columns, p. 39 Table 10.3:
as read for the controller, `hdl/hyperram/README.md` 3.2):
 tACC = 40 ns, tRWR = 40 ns (from CS# high
to the end of CA[23:16]: "the CA1 transfer will complete after tRWR", p. 13), tCSHI = 10 ns, tCSS = 3 ns, tCSM = 4 µs,
clock-to-data tCKD 1–7 ns; initial latency 4 clocks at ≤ 100 MHz (CR0[7:4] = 1111; the power-on default is 6
clocks). **Fixed latency (CR0[3] = 1, the default) always inserts the latency twice**; variable latency inserts the
second one only when a refresh is due (one row every 7.8 µs: 8192 rows in 64 ms), announced on RWDS during the
command. **The latency count starts at CA[23:16]** (the second half of the second CA clock, Figures 3.4 / 3.5): with
two counts of 4 the first data come 2 × 4 − 1 = 7 clocks after CA, not 8.

One transaction at the system clock (98.304 MHz, T = 10.17 ns), CS# fall to fall, as built and measured at the
model's pins (`hdl/hyperram/README.md` 3.2): one clock CS# low with CK idle (tCSS) + 3 clocks command / address +
7 latency + 1 per 16-bit word + for a read one tail clock (byte B comes up to tCKD = 7 ns after CK's last fall) + 2
clocks CS# high (tRWR: CS# high to the end of CA[23:16] is then 4.5 T = 45.8 ns; one clock would give 35.6 ns):

| Transaction | Clocks | Time |
|---|---|---|
| single read (one 16-bit word), fixed latency | 1 + 3 + 7 + 1 + 1 + 2 = **15** | **153 ns** |
| two-word read, fixed latency | 1 + 3 + 7 + 2 + 1 + 2 = 16 | 163 ns |
| byte write (one word, the other byte masked by RWDS), fixed latency | 1 + 3 + 7 + 1 + 2 = 14 | 142 ns |
| CR0 write (register space, zero latency; once at power-up) | 1 + 3 + 1 + 2 = 7 | 71 ns |
| single read, variable latency, no refresh due (computed, not built) | 15 − 4 = 11 | 112 ns |

**Request to answer** on an idle bus (the arbiter passes a request through in its own clock; the I/O registers, the
ISERDES's 3 clocks and the read-word finder's one, at tCKD = 7 ns): **19 clocks = 193 ns** for the CPU and the
writer, **22 clocks = 224 ns** for the PCM (the adapter's two clocks and its register; 7.8) [M: `hdl/hyperram`'s
bench; `hdl/hyperram/README.md` 2.2, 3.2]. [D: 6.3 and everything computed from it follow the data sheet as
`hdl/hyperram` reads it.]

Demand per sample frame (31.25 µs = 3072 clocks), worst case, fixed latency; a CPU or chip byte is one single read
(15 clocks), a 24-bit word one two-word transaction (16 clocks, a write counted as long as the read: the safe side):

| Consumer | Accesses per frame | Clocks | Time | RAMB18 it would cost | Source |
|---|---|---|---|---|---|
| PCM samples | 64 (32 slots × 2 words; every PCM slot reads two even-aligned 16-bit words) as single reads; 32 two-word reads when every pair is neighbours (7.8) | 64 × 15 = 960; 32 × 16 = 512 | 9.77 µs; 5.21 µs | 256 | `docs/la32_registers.md`, "Primitives per slot" (2 PCM word reads per PCM slot) |
| EPROM (if it were there) | ≤ 47 (a fetch byte every 4 states at 6 MHz, continuously) | 47 × 15 = 705 | 7.17 µs | 32 | 7.8 (4 + m states per cycle) |
| tone RAM, card, EPROM 0000–1FFF | a few (3 taken); the chip test fetches up to 47 | 3 × 15 = 45; 705 in the chip test | 0.46 µs; 7.17 µs in the chip test | 16 + 16 + 4 | 7.4.2 (table of writers) |
| reverb memory (if it were there) | 104 × 24 bit | 104 × 16 = 1 664 | 16.93 µs | 24 | 2.2 (67 reads, 37 writes) |
| chorus memory (if it were there) | 20–40 | 300–600 | 3.05–6.10 µs | 4 | `docs/mb87137.md` |

- **Everything in the HyperRAM does not fit:** 960 + 705 + 45 + 1 664 + 300 … 600 = 3 674–3 974 clocks = 37.4–40.4 µs
  against 3 072 clocks = 31.25 µs (sum of the table, the PCM as single reads). The limit is the transaction time, and
  the reverb memory is the largest consumer for the fewest block RAMs.
- **As placed (6.2):** 960 + 45 = 1 005 clocks = 10.2 µs = 33 % of the frame in the worst case, almost all of it the
  LA32; 960 + 705 = 1 665 clocks = 16.9 µs = 54 % while the chip test runs (PCM + 47 fetches). With every PCM pair a
  two-word read the LA32's share is 512 clocks = 17 %. The CPU goes there otherwise only for the rare tone RAM and
  card accesses, and the flash CPU reads and writes at the lowest priority (7.4.2).
- The CPU with the firmware, the gate array, LCD and keys can be brought up before the HyperRAM controller exists
  (9.3): nothing the firmware needs before its first patch load lives there except the tone RAM, which then reads
  FFH like the empty RAM of the coverage run `boot` (`fw/cov/runs.txt`: the defaults loaded, "Check Internal
  Battery", 3.4) [O].

## 7. The FPGA top level

### 7.1 Clocks, enables, reset
**One system clock `clk` = 98.304 MHz** (= 3 × 32.768 MHz; its source is decision (a), 6.0.4). Inside `d550_core` there
is no second clock domain; everything runs on enables. Only the HyperRAM's I/O (`clk270` and `clk3x` below, 7.8) and
the configuration-flash clock (STARTUPE2) are separate, and both sit in `d550_top`.

**The clock generator** [D: the two-MMCM cascade as built and run on the board in
`hdl/hyperram/board` (`hyperram_board.vhd`; `hdl/hyperram/README.md` 3.3, 4.1)]:
- MMCM 1 (6.0.4 (a)): 100 MHz from L5 × 14.5 / 2 (VCO 725 MHz), CLKOUT0 / 7.375 = 98.3051 MHz, through a BUFG into
- MMCM 2 (held in reset until MMCM 1 locks): × 9 (VCO 884.7 MHz); CLKOUT0 / 9 at 0° = **`clk`**; CLKOUT1 / 9 at 285°
  = **`clk270`** (3/4 period + 0.42 ns, the HyperBus output registers' clock: 285° centres the output window in the
  timing analysis, 270° left −0.01 ns of hold); CLKOUT2 / 3 = **`clk3x`** = 294.9 MHz (the read capture's
  ISERDESE2s, 7.8); one BUFG each (four in all).
- `rst` (step 1 below) waits for MMCM 2's lock; the board test holds its reset 4 096 clocks after it.
- Why two: only CLKOUT0 divides by a fraction, and 725 / 98.304 is not an integer, so MMCM 1 alone gives no 285° or
  3 × copy of its 98.305 MHz. MMCM 2 takes `clk`'s frequency as its input, so it stays the same with the audio
  oscillator of 6.0.4 (a) (98.304 MHz in).
- Not taken: one MMCM at 100 × 44.25 / 5 / 9 = 98.333 MHz (+0.03 %, all integer dividers; `hdl/hyperram/README.md`
  5, difference 3).

| Enable | Rate | Made by | Used by | Source |
|---|---|---|---|---|
| `step_ce` | 4.096 MHz, 128 per frame | `clkgen`: high in the last of every 24 clocks; the counter is loaded so that `step_ce` is high in the last clock before crystal cycle 375 k (with both counters started at 0 every frame would start 24 clocks late and every reverb answer 2 crystal cycles late: `hdl/d550/README.md` 4.1 row 21) | reverb, chorus; the LA32 counts its 96 clocks per slot (= 4 steps) from `frame_start` | `hdl/mb87137/README.md` 4.3, `hdl/mb87126/README.md` 4.5; `hdl/la32/README.md` 1 (`frame_start`) |
| `frame_sync` | 32 kHz | the reverb core: high during its step 7F | chorus (`frame_sync` in), LA32 (`frame_start`), `d550_ga` | `hdl/mb87126/README.md` 1.3 |
| `xtal_ce` | 12 MHz (375 per frame) | `clkgen`: phase accumulator, + 125 mod 1024 per clock, high on the carry | CPU core (it divides by 2 or 8 itself, by STBC: vhdl78312/docs/upd78312/cpu.md 2), `d550_ga`'s and `d550_card`'s counters | 6.0.4 (a) |
| audio clocks | 48 kHz word, 3.072 MHz bit (÷ 32), 12.288 MHz master clock (÷ 8, only if the S/PDIF transmitter needs it); raw mode ÷ 3072 / ÷ 48 / ÷ 12 | `audio_out` itself, from one counter (no enables from `clkgen`) | `audio_out` | 7.5 |

Each core counts its own phases from its enable and stops when its work is done, so it is correct at any step length
above its minimum (chorus 7 clocks, reverb 7: their READMEs); the top level always uses 24. One CPU state at 6 MHz
is 2 crystal cycles (vhdl78312/docs/upd78312/cpu.md 2) = 16.4 clocks.

**Reset and boot** ([O] where not cited):
1. Configuration done, both MMCMs locked → `rst` (synchronous, registers only) for one frame (3072 clocks).
2. **Boot mode** (`boot` = 1): the CPU runs the boot ROM with /EA forced low (7.4, 7.6); the HyperRAM controller
   initialises the device by itself (7.8). **`d550_ga` and `d550_card` are not held in reset**: the boot ROM writes
   its progress and its failures to the LCD through `d550_ga` (as built: `hdl/boot/README.md` 1). The three sound
   cores and `audio_out` are held in `rst` (built: `vhla_synth_clkgen`, `vhla_synth_core`). The sound cores have their own reset
   `rst_snd`, released one clock before `rst` together with a `step_ce`, so that the reverb, reset to step 7F, starts
   step 00 in the first clock behind `rst` and frame k starts at crystal cycle 375 k (`hdl/vhla_synth/PARTS.md`: with
   one release for all, every frame started 24 clocks late). `audio_out` is released with `rst`: its 48 kHz windows
   then start with the reverb's frames (`hdl/vhla_synth/PARTS.md`).
3. The boot ROM writes the "done" register: `boot` := 0 and one `rst` pulse for one frame: this is the board's /RESET
   (2.3). It resets everything but the boot block, the flash CPU (whose settings and card registers FC09 / FC0A read,
   7.4), the HyperRAM controller and its I/O layer (as built: `hdl/stage1/README.md` 3, `rst_cfg`). The CPU's /RESET input
   is held low for `N_RST` = 16 crystal cycles behind that frame (a value, not derived: the core takes /RESET as a
   level and resets its clock divider with it, vhdl78312/docs/upd78312/cpu.md 2; `hdl/boot/README.md` workaround 1). The flash
   CPU is not reset by it: it keeps its state and starts its saves (7.4.2).
4. At the end of every `rst`: the 24-clock counter, the crystal accumulator and the reverb's step counter start
   together (the reverb core resets to step 7F, frame all ones, so the first `step_ce` starts step 00 of frame 0:
   `hdl/mb87126/README.md` 1.3). **Frame k starts at crystal cycle 375 k exactly** (7.3.4).
5. Memories are not cleared by `rst` (chorus cells and lines, reverb memories: their READMEs' workarounds 2 / 3); after
   boot they hold zero (configuration contents), which is what the firmware's set-up overwrites anyway.

### 7.2 Hierarchy
```
d550_top            pins (6.0.4 c), clock input + the two MMCMs (7.1), HyperRAM I/O layer `hyperram_io` (hdl/hyperram:
                    ODDR, IOBUF, ISERDESE2), STARTUPE2, LEDs D14 / C14
  clkgen            step_ce, xtal_ce, rst, rst_snd, rst_cfg, boot sequencing (7.1)
  pads              a two-flip-flop synchroniser on MIDI IN; output registers (the key returns come through the
                    74HC165 on one input, QH, which is not synchronised: it changes only behind the FPGA's own clock
                    edge, hdl/vhla_synth/README.md 8.1)
  d550_core         everything else, no vendor primitive: what the system testbench instantiates (8.2)
    upd78312_chip   the CPU as built (vhdl78312/hdl/upd78312): core, serial interface, ports, the timer side, the A/D
                    converter (its values tied: 3.4); the mask ROM in block RAM with its second port (MROM_INIT
                    false: loaded by the boot), micro-ROM, internal RAM; the open group x_* for the PWM unit (not built)
    d550_bus        decode, banking, chip selects, read multiplexer, /EA, HyperRAM client (7.6)
    d550_ga         IC28's ports: reverb word port, LCD sender, key matrix, F9BF / INT2 (7.7)
    d550_card       IC27: the card window's status register and write protection (7.7)
    la32_wrap       hdl/la32 (built)
    mb87126_wrap    hdl/mb87126 (built): core + 16 K x 24 memory
    mb87137_wrap    hdl/mb87137 (built): core + lines
    mem_eprom       EPROM 2000-FFFF, 56 KiB block RAM in three parts; port A the CPU's (read), port B the flash
                    CPU's (EP_INIT false: loaded by the flash CPU; as built)
    mem_work        work RAM, 8 KiB block RAM
    hyperram_ctl    hdl/hyperram's unit `hyperram` (built): command sequencer, read-word finder, arbiter,
                    PCM adapter (7.8); no vendor primitive; its I/O layer is in d550_top
    boot            boot ROM (block RAM), the boot devices FC06-FC0A (LEDs / state, done, HyperRAM ready, the
                    flash CPU's settings and card register), boot mode and the reboot pulse (7.4, hdl/boot/README.md 1)
    flash_cpu       the flash CPU (RISC-V, program in block RAM), the SPI master with the address gate and CRC32,
                    the write counters, the command channel FC10-FC1F, the card register and base, the
                    power-fail input (7.4.1, 7.4.2) [D: 7.4.2]
    audio_out       high pass, interpolator, I2S, XSMT (7.5)
```
(The optional `dbg_if` on J9 of the plan is not built. For tests, the full design has a
transmit-only debug stream on J9-5, `vhla_synth_dbg`, which is not part of the instrument: 6.0.4 (c), 8.2.)
**As built**: `hdl/vhla_synth` (`vhla_synth_top`, `vhla_synth_core`; `vhla_synth_clkgen` as `clkgen`, `vhla_synth_pads` as
`pads`) is this hierarchy (`flash_cpu` joined since build 513e6f1b, 6.0.2), with the debug port beside it, running the D-550's firmware from the
flash on the board (8.2; `hdl/vhla_synth/README.md` 2). It places the reverb and chorus cores and their memories itself
(`vhla_synth_snd`), not through their `_wrap`. `d550_wrap` brings out `d550_bus`'s LA32 offset `la32_a` and chorus address
`cho_a`, and the top level takes them from there; no file outside `hdl/d550` forms an address from the bus [D]. The stages before it are
superseded test stages: `hdl/stage1` (CPU, bus, gate array, HyperRAM, boot, the monitor), stage 2 (+ the LA32),
stage 3 (+ reverb and chorus), stage 4 (+ `audio_out`); stages 2 – 4 are **retired** [D]: not kept on the boot block's ports since the flash CPU took the load, their gates
are deleted; `vhla_synth_clkgen`, `vhla_synth_snd` and `vhla_synth_audio` come from them (8.1;
`hdl/vhla_synth/PARTS.md`).

Every block is `<block>` (the core, its memory ports, a `dbg` record of its reference dump that synthesis removes) and
`<block>_wrap` with its memories, which is the unit a synthesis figure is taken of; the ROM packages are VHDL sources
of the block (`rtl/*_rom_pkg.vhd`, the LA32's `la32_gen_pkg.vhd`), generated from the data read out of the chips together with the checks the core's
timing rests on
 (the chorus's and
the reverb's convention: `hdl/mb87137/README.md` 1; `hdl/mb87126/README.md`, "What was built"). The
chorus program ROM and the reverb's control table are part of their cores, not loaded (both READMEs). 

### 7.3 The interface of every block
#### 7.3.1 Conventions (as built in the chorus and the reverb)
One clock, synchronous `rst` that resets registers only; `step_ce` high in a step's last clock; outputs held in
registers that the consumer reads at its own step (no strobe); inputs from a producer with a one-clock strobe;
internal audio words in two's complement (offset binary and inverted top bits are pin forms of the original and are
not built); a CPU-side port is `cs` / `wr` / `rd` one-clock strobes, an address, `din`, and a `dout` that is a
combinational function of the address and a latch; a write commits on its `wr` strobe (the rising /WR edge of the
original, taken once). Sources: `hdl/mb87137/README.md` 1.2; `hdl/mb87126/README.md`, "Port conventions".


#### 7.3.2 Ports
**Reverb `mb87126`** (as built: `hdl/mb87126/rtl/mb87126.vhd`, branch `hdl-reverb`, README "Ports" and 0.7 / 0.8):

| Port | Dir | Width | Valid / when | Connected to |
|---|---|---|---|---|
| `clk`, `rst`, `step_ce` | in | 1 | | `clkgen` |
| `frame_sync` | out | 1 | high during step 7F | chorus `frame_sync`, LA32 `frame_start`, `d550_ga` |
| `wr`, `wr_step`, `word1`, `word2` | in | 1, 7, 14, 14 | one-clock strobe; both words of a step written together. A word presented in step 7F (any clock after the `step_ce` that starts 7F, not the one that starts 00) acts from step 00 of the next frame, as the reference's between-frame write | `d550_ga` (7.7) |
| `la32_l2`, `la32_l1`, `la32_u2`, `la32_u1` | in | 16 signed each | held by the LA32; read in the X slots of steps 0D / 2D / 4D / 6D | LA32 (7.3.3) |
| `chorus_l`, `chorus_r` | in | 16 signed each | held by the chorus; read in the X slots of steps 1F / 5F (the chip's /DOE at 21H / 61H) | chorus `out_l`, `out_r` |
| `dcbus`, `y3a_stb`, `y3b_stb` | out | 16 signed, 1, 1 | one-clock strobes at the stores 39 / 79: Y3a / Y3b on `dcbus` | chorus `x_lo` / `x_lo_stb`, `x_up` / `x_up_stb` |
| `dac_lower`, `dac_upper`, `_stb` | out | 20 signed each, 1 | one-clock strobe when the word store 03 (LOWER) / 43 (UPPER) completes the value | `audio_out` |
| `ram_en`, `ram_we`, `ram_addr`, `ram_wdata`, `ram_rdata` | | 1, 1, 14, 24, 24 | one access per step at phase 5 | `mb87126_mem` (in the wrap) |

**Chorus `mb87137`** (as built: `hdl/mb87137/README.md`, "Ports"):

| Port | Dir | Width | Valid / when | Connected to |
|---|---|---|---|---|
| `clk`, `rst`, `step_ce` | in | 1 | | `clkgen` |
| `frame_sync` | in | 1 | sampled with `step_ce`: the next step is word 00 | reverb `frame_sync` |
| `cpu_cs`, `cpu_wr`, `cpu_rd`, `cpu_addr`, `cpu_din`, `cpu_dout` | | 1, 1, 1, 3, 8, 8 | F007 select, F000 high, F001 low = commit; a read of F000–F006 returns the latch and then reloads it; F007 reads 7FH | `d550_bus` |
| `x_lo`, `x_lo_stb`, `x_up`, `x_up_stb` | in | 16 signed, 1 | latched on the strobe | reverb `dcbus`, `y3a_stb` / `y3b_stb` |
| `out_l`, `out_r` | out | 16 signed each | loaded at the end of word 7F, held a frame | reverb `chorus_l`, `chorus_r` |
| `ram_*` | | 12-bit address, 16-bit data | one access per step | `mb87137_lines` (in the wrap) |

**LA32** (as built: `hdl/la32/README.md` 1.2):

| Port | Dir | Width | Valid / when | Connected to |
|---|---|---|---|---|
| `clk`, `rst` | in | 1 | | |
| `frame_start` | in | 1 | slot 0 clock 0 follows it by a fixed parameter: **0 here** (7.3.4) | reverb `frame_sync` |
| `cpu_cs`, `cpu_wr`, `cpu_addr`, `cpu_din`, `cpu_dout` (no read strobe; as built, `hdl/la32/README.md`) | | 1, 1, 9, 8, 8 | offset (A & 3F) \| ((A >> 8) & 7) << 6; even = low-byte latch, odd = commit into the register file at once; read = status below 1C0, FFH above | `d550_bus` |
| `int_n` | out | 1 | the interrupt flag (set in the clock of its test, slot clocks 9–12; cleared by any high-byte write below 1C0) taken into a register at every slot start; a clear raises the pin in its own clock, so the pin is never high for less than 83 clocks between a clear and the next report ([O], the clone's definition: the CPU's INTE0 noise remover needs 33; with the pin following the flag directly the firmware lost an edge and hung on the board, 7.3.5) | CPU INTE0 / P2.1 |
| `pcm_req`, `pcm_addr`, `pcm_valid`, `pcm_data` | | 1, 19, 1, 16 | requests at slot clocks 6 and 8; data needed by clocks 80 and 81 | `hyperram_ctl` (7.8) |
| `la_word(0 to 3)` (four held words, as built) | out | 4 × 16 signed | saturated; latched once per frame (slot 31 clock 95); 0 = out2-B, 1 = out0-A, 2 = out2-A, 3 = out0-B | reverb `la32_l2`, `la32_l1`, `la32_u2`, `la32_u1` (7.3.3) |

**CPU `upd78312`** (the bus rows as built: `vhdl78312/hdl/upd78312`, its README 1 and 4.5, `hdl/d550/README.md` 1.2; **the core's
bus is not multiplexed**: address, data in, data out, read and write strobes, an address strobe and a wait input,
`vhdl78312/docs/upd78312/cpu.md` chapter 7; the port pins and the serial rows are `upd78312_chip`'s, `vhdl78312/hdl/upd78312/README.md` 11;
the core's `bus_a`, `bus_dout`, `bus_din` are `unsigned`, `d550_bus`'s `std_logic_vector`: the top level converts). Times
in the core's edges: S a state's start, H its middle (`vhdl78312/docs/upd78312/cpu.md` 2.2); T1 the cycle's first state:

| Port | Dir | Width | Valid / when | Connected to |
|---|---|---|---|---|
| `clk`, `xtal_ce`, `reset_n` | in | 1 | one state = 2 (6 MHz) or 8 (1.5 MHz) crystal enables | `clkgen` (7.1) |
| `bus_a` | out | 16 | the address of the current external cycle, from the S that ends its first state T1 (one state later than the chip's pins: `vhdl78312/docs/upd78312/cpu.md` 7) to its end; not multiplexed (the original's AD bus and IC28's latch are a pin form) | `d550_bus` |
| `bus_as` | out | 1 | the address strobe (not `bus_ale`: the bus is not multiplexed): from the S that ends an external cycle's first state to H of its second | `d550_bus` |
| `bus_we` | out | 1 | valid with `bus_as` and to the cycle's end: the cycle is a write (so that a HyperRAM read is requested at the address strobe and none before a write; `hdl/d550/README.md` 1.2) | `d550_bus` |
| `bus_rd`, `bus_wr` | out | 1 | high in the states in which the chip drives /RD, /WR low (the S that starts T3 to H of the last state); only for external cycles | `d550_bus` |
| `bus_dout`, `bus_din` | out, in | 8, 8 | write data while `bus_wr`; read data taken at H of the cycle's last state, valid from that state's S | `d550_bus` |
| `bus_wait` | in | 1 | `d550_bus`'s register: high in the clock that ends at the S in front of an external cycle's last state, one more wait state (`vhdl78312/hdl/upd78312/README.md` 4.5; clone only, tied low the core is the chip) | `d550_bus` |
| `ea_n` | in | 1 | the /EA pin, live (the chip test switches it at run time: 3.2, P0.4) | `d550_bus` (7.6) |
| port pins P0–P3 | out / in | 8 each + mode | P0 latch and PM0 out (P0.0–2 LEDs, P0.4 /EA net, P0.5–7 bank); P2: NMI = 1, INTE0 = LA32 `int_n`, INTE1 = `d550_ga` `int2_n`, INTE2 = 1 (3.2), /CTS = 0; P1 and P3.6 read 1, P3.0–3 read 0 (3.2) | 7.3.3 |
| `rxd`, `txd` | in, out | 1 | 31 250 baud from the core's own baud-rate generator | MIDI pins (through `pads`) |
| `an0`–`an3`, `ad_start0`–`3`, `ad_busy0`–`3` | in, out, in | 8 each, 1 each, 1 each | **decided (9.1) and built** (`vhdl78312/hdl/upd78312/README.md` 17): per channel an 8-bit value (the code the converter gives), a start pulse out (the conversion of that channel begins) and a busy input; a conversion ends at the chip's time or when the selected channel's busy falls, whichever is later; the value is latched at the end. With busy tied '0' the core is the chip. The D-550: AN1 = 99H (3 V at AVREF = 5 V), AN2 = 99H (3.4), AN0 = AN3 = 00H, every busy '0' | `d550` constants (3.4) |
| mask ROM port (`mrom_we`, `mrom_wa`, `mrom_wd`; `mrom_ra`, `mrom_rq`) and the generic `MROM_INIT` | in, out | 1, 13, 8; 13, 16 | clone only (`vhdl78312/hdl/upd78312/README.md` 1.7): a byte write (byte address, the lane from bit 0) taken at any clock and committed at the next H, at most one per state; at an H without a write the 16-bit word at `mrom_ra` is read into `mrom_rq`. With `MROM_INIT` false the ROM is zero at configuration and the boot loads it; left open the core is the chip | the load window's target 1 in `d550_bus` (7.4, 7.6) |

**`d550_bus`, `d550_ga`, `d550_card`, `hyperram_ctl`, `boot`, `flash_cpu`, `audio_out`**: specified here, in 7.6, 7.7, 7.8, 7.4,
7.4.2 and 7.5.

#### 7.3.3 Wiring between the blocks
| From | To | When |
|---|---|---|
| reverb `frame_sync` | chorus `frame_sync`, LA32 `frame_start`, `d550_ga` | high during step 7F |
| LA32 output words | reverb `la32_l2` / `l1` / `u2` / `u1` | held from slot 31 clock 95 for one frame. As built the LA32 presents its four output latches `la_word(0 to 3)`; they are wired directly (`hdl/vhla_synth/PARTS.md` 2) |
| reverb `dcbus`, `y3a_stb` / `y3b_stb` | chorus `x_lo` / `x_up` with their strobes | stores 39 / 79 (the board's INCK came at 3C / 7C; the chorus reads its inputs only in its words 63–77, so the word is the same: `hdl/mb87126/README.md` workaround 5). Its `x_up` reads (words 64–77) come before the store 79, so the chorus uses in frame m the Y3b of frame m − 1, on the board as in the core (`hdl/vhla_synth/PARTS.md` 2) |
| chorus `out_l`, `out_r` | reverb `chorus_l`, `chorus_r` | held; read at 1F / 5F |
| reverb `dac_*` with strobes | `audio_out` | once per frame each |
| `d550_ga` word port | reverb `wr`, `wr_step`, `word1`, `word2` | presented in step 7F (7.7) |
| LA32 `int_n` | CPU INTE0 (P2.1) | a register on `clk`, no synchroniser; INTE0's noise remover needs it high for 33 clocks between a clear and the next report, which the LA32's slot-step rule guarantees (7.3.2, 7.3.5) |
| `d550_ga` `int2_n` | CPU INTE1 (P2.2) | |
| CPU P0.0–P0.2 | LED pins CHASE, MONO, MIDI (high = on) | 3.2 |
| CPU P0.3 | nothing | INCK has no function in the clone: the reverb core is built with the 128-step frame only and takes the configuration word as an ordinary word for step 00, a refresh step without a product (`docs/mb87126.md`, the step table: "c00 is the configuration word's 3FFF") |
| CPU P0.4 / PM0.4, P0.5–P0.7 | `d550_bus` (/EA, bank) | 7.6 |
| CPU `txd`; MIDI IN pin | MIDI OUT pin; CPU `rxd` | through `pads` |
| `d550_bus`'s `la32_a`, `cho_a` (through `d550_wrap`) | LA32 `cpu_addr` (offset), chorus `cpu_addr` | the latched address's bits, formed in `d550_bus` (7.2) |
| `d550_ga` LCD and key matrix signals | pins | 7.7 |

#### 7.3.4 The frame phase ([O]; the emulator's frame start is the LA32's sample boundary: `model/emu/d550.cpp` line 312)
- The reverb core is the frame master. The chorus's word 00 is the reverb's step 00 (it samples `frame_sync` with the
  `step_ce` that ends step 7F).
- **The LA32's slot 0 clock 0 is the first clock of the reverb's step 00**; slot k takes the reverb's steps 4k … 4k + 3.
  Its four words are latched in slot 31 clock 95, the last clock of step 7F, so the reverb reads in frame n + 1 the
  words the LA32 computed in frame n; all four belong to one LA32 frame (`docs/la32_registers.md`, port list). Why
  this phase: it is the one that makes the clone's frame start, the LA32's sample boundary and the crystal cycle
  375 k (7.1) the same instant, which is what the emulator's board model assumes for the gate array's answer time
  (7.7) and what the lockstep needs (8.2).
- Against the emulator, which computes LA32 sample n and then the reverb's frame from it, the clone's dry path is one
  frame later. That is a fixed offset of the comparison (8.2), not a delay to remove.

#### 7.3.5 CPU time against frame time
The CPU machine runs mask-ROM code a state or two slower or faster than the chip in four instruction types
(`partial_ctrl_set` 1.3 % fast, 4.4 % slow on its PCM tail).
The top level depends on CPU time only where the firmware does, and the firmware's loops tolerate every phase of the
original's two drifting crystals. Where a relation between CPU time and frame time exists:
- **LA32 write commit:** a high-byte write enters the register file at once; a slot reads its words in its clocks 0–4,
  so a write after them counts for that partial from the next frame (`docs/la32_registers.md`, "Definitions of our
  own"). A CPU that is a few states early or late moves a write across a slot's read at most by one frame for one
  partial: inaudible, and a known tolerance of the board comparison (8.2). A CPU write in the clock of the machine's
  own access of that register-file word counts as made after it (and an interrupt clear before a test of the same
  clock): `hdl/la32/README.md` 1.3 [O].
- **LA32 `/INT`:** set by a slot's test, taken by the handler tens of µs later; no relation of times needed, but one of
  widths: the CPU's INTE0 noise remover takes the pin once per state and needs two equal samples (33 clocks at 6 MHz,
  `vhdl78312/docs/upd78312/cpu.md` 6.9), so /INT must not be high for less than that between a clear and the next report. With
  the pin following the flag directly it was high for 10 – 21 clocks when a clear met another partial's report, an
  edge was lost and the firmware's `voice_start` waited for ever (found by a song played on the board); as built /INT is a register stepped at slot starts, high for at least 83
  clocks (7.3.2; `make check-hdl-synth-int` judges it with the CPU and the LA32 joined).
- **Reverb program words:** answered in frame time (7.7: the next frame start + 306 crystal cycles); the firmware sends
  one word, waits for the answer (`bt P2.2,$` in the set-up, the interrupt otherwise), then the next: one word per
  frame at most, whatever the CPU's speed.
- **LCD:** the send is paced in crystal cycles (7.7); the power-on's counted waits (125 µs between one-byte buffers)
  run in EPROM code, which the machine times exactly (the open item above is the mask ROM's code only).
- **MIDI:** the bit clock comes from the CPU's own baud-rate generator (BRG = 30H at 6 MHz: 31 250 baud, `docs/hardware.md`,
  "Interrupts"), exact relative to the crystal enable (375 cycles per frame, 7.1); the firmware must take a received
  byte within 320 µs (3.3): a property of the firmware.
- **Timers (10 ms, 10.24 ms):** fixed against the frame in the clone (375 : 1024), drifting on the original; nothing
  in the firmware compares them with the frame.

### 7.4 Boot: the flash CPU loads the images, the boot ROM decides [D; built: `hdl/boot`, `hdl/flash_cpu`]
**Every flash access is the flash CPU's (7.4.2).** It loads the images into the same sinks (the mask ROM's block RAM
through the core's second port, the EPROM's 2000–FFFF through `mem_eprom`'s second port, the rest into the HyperRAM
through the arbiter's third port, 7.8); the boot ROM keeps the LCD, the keys, the loader's MIDI side and "done", and
talks to the flash CPU through the command channel (FC10–FC1F, 7.4.2). What follows is **as built** (`hdl/boot/README.md`), simulated
in the block with a stand-in for the flash CPU on its ports. **Joined**: `flash_cpu` sits in `vhla_synth_core` as `u_fcpu`
(reset by `rst_cfg` only, so done does not restart it), proven in the joined simulation (`hdl/vhla_synth/README.md` 7.6),
built (6.0.2) and run on the board (7.4.2, "How it is checked"). Stage 1's core keeps its `fc_*` ports and the
stand-in. The boot ROM no longer reads the flash itself (no SPI master, load window or CRC32 registers in `boot`).

All images are copyrighted and volatile in the clone (block RAM, HyperRAM), so they are loaded by our own code before
the firmware starts. **No Roland image is in a shipped bitstream** [D]: the mask ROM and the
EPROM block RAMs are zero at configuration, which `hdl/boot/tools/romcheck.py` proves on every build's netlist
(`hdl/stage1/README.md` 8.3; the build with the mask ROM's image left in is refused; the full design's check probes the EPROM
v1.02 and the PCM ROMs too). **What is chip logic, not an image, and stays in the bitstream** [D]: the CPU's micro-ROM and tables, the LA32's exp / log-sine tables (the chip's arithmetic), the chorus's program
ROM, the reverb's control table, and `audio_out`'s coefficients (our own filter); romcheck counts them as ours.

- **Boot ROM** (`fw/boot/boot.asm`): our own 78K/3 program (ASL, like `fw/remon`), **3 522 bytes** of
  4 KiB (two RAMB18) in the bitstream [M, with the loader over MIDI]. In boot mode the top level forces /EA low (7.6) and `d550_bus` maps the boot
  ROM at 0000–1FFF in place of the EPROM's low 8 KiB: an existing chip feature, the generic core is not changed. The
  work RAM is its RAM.
- **Boot-mode devices** ([O]: visible only while `boot` = 1, in the gate-array space that the firmware never uses;
  outside boot mode FC00–FC0F read FFH like every unused address, 7.6). As built (`hdl/boot/README.md` 3;
  `rtl/boot.vhd`'s header is the register list):

  | Address | Register | Function |
  |---|---|---|
  | FC06 | LEDs, state | bits 0–1 = D14, C14 (1 = on); bits 7–4 = the boot ROM's state (`hdl/boot/README.md` 5) |
  | FC07 | done | a write of A5H ends boot mode (7.1 step 3) |
  | FC08 | HyperRAM status | bit 0 = the controller has initialised the device (7.8) |
  | FC09 | settings (read) | the flash CPU's settings register (`fw/flash/hw.h` R_SETTINGS, from the directory's settings byte, 7.4.1). Bit 0 = raw 32 kHz output, bit 1 = no half-sample offset in the 48 kHz output (7.5); the other bits free for later settings ([D]). The instrument's flash data (`hdl/vhla_synth`) carries 00H, the default |
  | FC0A | card (read) | the flash CPU's card register (R_CARD_REG): bit 1 = mounted, bit 0 = writable (the card status byte's bits, 4.2) |
  | FC00–FC05, FC0B–FC0F | none | read FFH, writes dropped |

  The load window (8000–BFFF in boot mode), FC00–FC05, FC0B–FC0E and the alias FC80–FCFF are gone; in boot mode
  8000–BFFF is decoded by the banks as outside it (7.6). Boot mode starts with the configuration and again with the
  flash CPU's reboot pulse (R_MAIN, 7.4.2), which also clears FC06.
- **Sequence** (as built, `hdl/boot/README.md` 4): reset → boot ROM (`MOV MM,#07H`, 6 MHz, no refresh, interrupts
  off) → wait for FC08 bit 0 (at most about 0.5 s: failure 2) → the LCD's init and "D-550 boot: loading images from
  flash" → poll STATUS (FC11) until bit 0 "loaded"; each new PROGRESS (FC1A) is shown on line 2 (the texts:
  `hdl/boot/README.md` 5); STATUS bit 1 ("loader requested", cleared by its first read) is kept from any read → RESULT
  (FC12) → the keys → the decision, in this order:
  1. exactly CARD (S2 / R1) and COPY (S3 / R3) held → the loader ("(CARD + COPY held at power-on)");
  2. RESULT 3 – 7 → the loader (3: "(no images in flash)"; 4 – 7: "boot error n: <reason>"), with `F0 7D 42 0n F7`
     once on MIDI OUT [D: 3 – 6 are a new unit or a broken store, so the loader and not a failure; 7 likewise, since a
     cut inside STORE_FIXED leaves the old entry over a half-new image; reversible here and in `fw/boot/boot.asm`'s
     `dc1`];
  3. STATUS bit 1 → the loader ("(requested by the firmware)");
  4. RESULT 8 (or any other code) → failure n;
  5. otherwise (RESULT 0) → if STATUS bit 4 (the failure state, 7.4.2) line 2 "flash: saving failed, changes not
     saved" for 2 s; then FC06 = 60H and FC07 = A5H ("done").

  The loader (7.4.1, `hdl/boot/README.md` 4.1): FC06 = 72H, line 1 "D-550 loader: waiting for MIDI data", line 2
  the reason (RESULT 4 the directory's CRC32, 5 an entry out of range, 6 an image missing, any of the four [D: a PCM image too; with the mask ROM
  or the EPROM only, a unit without PCM B booted and played noise], 7 an
  image's CRC32 in the flash stream); then one request, one answer. A failure (1 an interrupt or BRK, 2 the HyperRAM
  never ready; 8 the flash CPU's read back) never leaves boot mode: FC06 = (7 + n) · 10H, D14 blinks n times, the
  LCD's line 2 names it ("boot error n: ..."), and MIDI OUT sends `F0 7D 42 0n F7` once per blink cycle. The images'
  CRCs and the read back are the flash CPU's; the boot ROM touches no flash and no image.
- **Three choices of the boot ROM** [D, as built]:
  - **No time-out on "loaded"**: the flash CPU's format of the slot store can take tens of seconds (7.4.1), and a
    flash CPU that never answers shows its last PROGRESS on the LCD; a time-out would need a figure for the slowest
    format of the slowest flash part.
  - **CARD + COPY wins over everything**, RESULT 8 included: the loader is the way out of a broken image.
  - **The failure state** (STATUS bit 4, a save that did not complete) is shown 2 s, then the boot goes on to
    "done": the instrument still plays, and the player has seen that changes were lost.
- **The boot's time** is the flash CPU's load (7.4.2); the boot ROM adds the wait for FC08 and the LCD's init. In the
  joined simulation with the stand-in (80 KiB through the ports, each PROGRESS held 6 ms) "done" comes at 42.8 ms
  [M: simulation]. For comparison, the boot ROM's own load, before the flash CPU took it over, took 0.42 s for the
  mask ROM and the EPROM, 3.7 s with PCM A and B, 4.1 s with the tone RAM and a card [M: on the board].
- **No change to the firmware and no patching of the images.** The SPI port is the flash CPU's at all times (7.4.2).

#### 7.4.1 Images in the SPI flash [D; who writes it: the flash CPU, 7.4.2]
The module's configuration flash (on this board an ISSI IS25LP064A; the schematic names a Micron N25Q064A13ESE40F;
the design serves both: 6.1, `hdl/boot/README.md` 2; 8 MiB, SPI × 1) holds the bitstream (9 934 432 bits, about 1.24 MB, for an XC7S25: Xilinx UG470 v1.17, Table 1-1, PDF p. 10) and is otherwise free.
It stays reachable after configuration: the clock through STARTUPE2 (CCLK on A8), chip select and data on ordinary
pins (C11, B11, B12; schematic). No file system, no socket, no extra pins; the Trenz reference design keeps its
application at 5E0000H in the same way. **Every access to it after configuration is the flash CPU's**
(7.4.2): it loads the images at power-on, it saves the tone RAM and the cards, and it carries out the loader's
writes; the main CPU reaches the flash only through the command channel (7.4.2).

**The unit is the 64 KiB sector** [D]: both parts erase 4 KiB and 64 KiB (20H, D8H); only the ISSI part
has a 32 KiB erase (52H; the Micron data sheet has subsector 4 KiB and sector 64 KiB only), and a 32 KiB image with
its header does not fit 32 KiB anyway. Every area starts on a sector; a saved image is one sector, one erase.

Layout (8 MiB = 128 sectors):

| Offset | Sectors | Content |
|---|---|---|
| 000000–1FFFFF | 32 | bitstream (2 MiB reserved, room for a fallback image); never programmed or erased; **protected by an address gate in the FPGA's SPI master** [D]: a page program or erase addressed below 200000H is refused in hardware, whatever the program asks. The flash's block-protect bits are not used: on the IS25LP064A, protecting the bottom area needs the top / bottom bit TBS, which is one-time programmable (data sheet p. 18 Table 6.4, 6.2 "Once OTP bits of Function Register are written to "1", it cannot be modified"), and set bits would get in the way of Vivado's programming |
| 200000 | 1 | directory: magic, one entry per fixed image (offset, length, CRC32), so that images can be replaced one at a time; **a settings record** (one byte for FC09, with its own check byte; missing or invalid: 00H, the defaults) ([D]: settings are changed where the images are loaded, first with the directory script, later through the loader, and stored in the flash) |
| 210000 | 1 | mask ROM (8 KiB) |
| 220000 | 1 | EPROM (64 KiB, including 0000–1FFF) |
| 230000 | 1 | free |
| 240000–27FFFF, 280000–2BFFFF | 4 + 4 | PCM A, PCM B (256 KiB each) |
| 2C0000–2FFFFF | 4 | spare |
| 300000–7FFFFF | **80** | **slot store**: slot n (0–79) at 300000 + n × 10000H, one image record each (below) |

**The address gate** [D], on the bytes after S# falls: the first byte
is passed only if it is 03H READ, 05H RDSR, 06H WREN, 04H WRDI, 9FH RDID, 70H / 50H (the Micron part's read / clear
flag status, sent only when RDID has told the Micron part), 02H PP or D8H SE; PP and SE only with an address in
300000–7FFFFF (the slot store) or, **while the main CPU is in boot mode** (the `boot` signal of 7.1, not a register
the flash CPU can set), 200000–2BFFFF (the fixed images and the directory). Anything else: the flash's S# stays high
and a "refused" bit is set. It decides on the byte written to the SPI master's data register, before it is shifted;
for PP / SE the second byte (address bits 23–16) decides, and S# rises before that byte is shifted if it is refused
(the flash takes a PP or SE only when S# rises after a complete address: both data sheets); the program then sends
WRDI. So no fault of our program can touch the bitstream, and the fixed images can change only while the main CPU
runs the loader. The gate sits in front of the flash CPU's SPI master (7.4.2).

**The slot store: one format for the tone RAM and every card** [D]. A record fills one slot:

| Slot offset | Content |
|---|---|
| +0000 (one page, 256 B) | header (the byte layout below, little endian): magic, format version, **id** (16 bits: FFFFH = tone RAM, 0000–003FH = cards 0–63), **sequence number** (32 bits, one counter for all records), flags (bit 0 = writable; a ROM card is a record without it), data length 8000H, data CRC32, a label of 16 characters, the card selection (a tone RAM record), header CRC32 |
| +0100–7FFF | **the record's own delta log** (below): 1 016 entries of 32 bytes, erased when the record is written [D] |
| +8000–FFFF | the image, 32 KiB in the window's layout (tone RAM: banks 0 / 1; card: banks 2 / 3, 4.2) |

**The record header** [D], little endian,
 48 bytes at the slot's +0000, programmed by one page
program; the rest of the page stays erased:

| Offset | Size | Field | Why |
|---|---|---|---|
| 00 | 8 | magic "D550SLOT" | neither all 00H nor all FFH: a blank page and one an erase cut while it pre-programs fail here before the CRC |
| 08 | 1 | format 01H | |
| 09 | 1 | flags: bit 0 writable; bits 7–1 0 | |
| 0A | 2 | id: FFFFH tone RAM, 0000–003FH cards 0–63 | |
| 0C | 4 | sequence number | one counter for all records (R-sequence, 7.4.2) |
| 10 | 4 | data length, 00008000H | |
| 14 | 4 | data CRC32 over +8000–FFFF | the zlib CRC32 of the SPI master's CRC unit, one definition for the flash CPU, the host tools and `mkflash.py` |
| 18 | 16 | label, ASCII, padded with spaces (20H) | shown by the loader's list and a patched firmware's card select |
| 28 | 1 | a tone RAM record: the card selection when it was written (00–3FH, FFH none; any other value reads as FFH [D]); a card: FFH | the selection's place when the tone RAM's log is full or there is none |
| 29 | 3 | 00H | |
| 2C | 4 | header CRC32 over 00–2B | |

A header is **valid** if the magic, the format, the length and the header CRC32 match and the id is one of the 65
(FFFFH or 0000-003FH) [D] (a header with a correct CRC and any other id is garbage); a slot whose 48 header bytes are
all FFH is **blank**; any other is **garbage** (a save or an erase broken off).

- **Commit:** the data pages are programmed into a blank slot, the header page last. A record broken off by a power
  loss has no valid header and does not exist. **Erase after:** the slot of the record it replaces is erased once
  the new header is read back (R-erase-after); leftovers of a cut are erased by the slots' repair at power-on (7.4.2
  "A clean slot").
- **Which record counts:** for each id the record with a valid header and the highest sequence number whose data
  CRC32 passes (checked while it is loaded; on a mismatch the next older record of the id is taken). Every other
  record of that id is **outdated**; its slot, and its log with it, is erased.
- **Where a save goes:** round-robin from the slot after the newest record, the first blank slot. Counted records
  never move (no ring, no copying), so a card that is not edited costs no wear. A power loss during a save leaves
  the old record counted.
- **64 cards** [D]: ids 0–63; the store holds 80 records, so with all 64 cards and the tone RAM
  15 slots stay free.
- **All 65 records always exist** [D]. **The format** [D]: when the flash
  CPU finds no valid header in the whole slot store at power-on (a new unit, an erased or a foreign store), it
  formats it itself before the main CPU's firmware starts: every slot that is not clean is erased and signed (7.4.2
  "A clean slot"; on a blank flash all 80), then a record is
  written for the tone RAM (all FFH: the firmware's defaults, as a new unit; label "TONE RAM", flags 01H [D];
  the default selection, below) and one
  for each of the 64 cards (an **empty card**). The boot ROM shows it on the LCD from the status (7.4.2). Time
  (estimate): 65 records of 130 programs, 2–7 s on the ISSI part, up to about 45 s at the Micron maxima, plus
  one erase and two short programs per slot that was not clean (80 × 0.15 s typical on the ISSI part, 80 × 0.7 s on
  the Micron part, 80 × 3 s at the Micron maximum: 7.4.2 "A clean slot", the repair's times; none on a store that
  `mkflash.py` wrote, whose free slots are signed). A cut during the format leaves some records valid: the next power-on finds a valid
  header, so it does not format again but repairs every missing id (7.4.2, "The boot"), which ends in the same 65
  records. `mkflash.py` writes the same 65 records for the Vivado path. **The empty card**: all FFH, no header; flags 01H (writable),
  label "CARD nn". Mounted it reads like a new unformatted RAM card in the original: the firmware answers a card
  patch with "Illegal Card" (K6, `card_header_test`) until Int~Crd writes the card's header. No Roland byte is in
  it. An id without a valid record at power-on is loaded as its default image and gets a record in the repair
  (7.4.2). There is no "create"; "remove" is "reset to the empty card" (a record of it).
- **The default selection is card 0, writable** [D]: the tone RAM record that the format and
  `mkflash.py` write carries the selection 00H, and the repair of a tone RAM record without a selection
  (none in its header, none in its log) writes 00H. A new unit therefore starts with card 0 mounted as an empty
  RAM card. FFH (no card mounted) stays a valid selection, set only by a command (7.4.2). **Why card 0 and not "no
  card" as the original has out of the box:** with the stock firmware the panel has no
  way to mount a card, so a unit that started without one could get one only by SysEx or the loader.

**The delta log of a record** [D]: small changes without an erase, in the unused part of the
record's own slot (+0100–7FFF). Entries of 32 bytes (the layout below) are programmed one after the other from
+0100; their order is their place. Four types:
- *a delta* (01H): up to K = 5 pairs (offset, value) for this record's image;
- *a card selection* (02H, only in the tone RAM's log): the mounted card's index (or none);
- *a label* (03H, only in a card's log): the card's 16 characters;
- *the flags* (04H, only in a card's log) [D]: the card's flags byte (bit 0 = writable).

An entry belongs to the record in its slot: it needs no id, no base and no sequence number. When a new record of the
image is written (into another slot), the old slot is erased after it, its log with it: no outdated entry is left
anywhere. The load reads the record, then its log in order: every valid delta applied, the last selection, the last
label and the last flags entry each taken (each overrides its field of the header). **A record's header carries the
current state** of what its log held (the label, the flags, for the tone RAM the selection), so nothing of a log is
lost when the next record replaces it.

**One change, one entry** [D]: a save whose image differs from the stored state in 1–5 bytes is
one delta entry; more than 5 bytes is a record. An entry is the unit that a power cut keeps or drops whole (its
CRC), so a save is never spread over several entries and a cut can never leave half of one save. Wear does not need
more: a record costs one erase, and so does a log filled by 1 016 entries.

**The log entry** [D], little endian, 32 bytes on a 32-byte boundary (eight to a page,
1 016 to a log):

| Offset | Size | Field |
|---|---|---|
| 00 | 1 | type: 01H delta, 02H card selection, 03H label, 04H flags; every other value invalid |
| 01 | 1 | delta: the number of pairs n, 1–5; else 00H |
| 02 | 15 | delta: pairs 0–4, three bytes each: offset in the image (16 bits, bit 15 = 0, 0000–7FFFH in the window's layout), value; unused pairs 00H. A selection: byte 02 the card index 00–3FH or FFH = none, 03–10 00H. A label: bytes 02–11 the 16 characters (ASCII, padded with spaces). Flags: byte 02 the flags (bits 7–1 0), 03–10 00H |
| 11 or 12 | 10 / 9 | 00H (from 12 for a label) |
| 1B | 1 | **the taken mark** [D]: 00H, programmed alone before the rest of the entry (7.4.2 "Log entries and a cut"); FFH: the place is blank |
| 1C | 4 | CRC32 (zlib, as the record's) over 00–1B |

An entry is **valid** if its type is 01H–04H and allowed in this log (02H only in the tone RAM's, 03H / 04H only in
a card's), its CRC matches and (a delta) 1 <= n <= 5 and every offset is below 8000H, (a selection) the index is 00–3FH or FFH
[D]; **blank** if its taken mark (byte 1B) reads FFH [D]; any other is
**garbage** (a marked place whose entry is not valid: a cut entry). The image offset of a byte the CPU stores at bank b, address a is b' × 4000H +
(a − 8000H) with b' = 0 / 1 for banks 0 / 1 (tone RAM) and 2 / 3 (card); e.g. T1:BF10 (W1) is offset 7F10H.

An entry broken off fails its CRC and is skipped; the next goes behind it (no byte of an entry is programmed twice:
the taken mark, 7.4.2 "Log entries and a cut" [D]; at the load the append point is the first place whose
mark is blank: the scan stops there [D: marks are programmed in order, so no marked place follows a blank one, and a
fresh log costs no read]). Both parts program fewer bytes than a page without
changing the page's other bytes, and neither data sheet limits how often a page may be partly programmed
(IS25LP064A 8.8 "If the data to be programmed are less than a full page, the data of all other bytes on the same
page will remain unchanged"; N25Q064A "PROGRAM Operations": "they are correctly programmed at the specified
addresses without any effect on the other bytes of the same page"). **A full log:** when an entry takes the last
place, or an entry fails its read back (the slot may hold bits of a cut erase there), the log counts as full, and the
same save writes a full record at once into a new slot, whose log starts empty. There is no turnover.

**Load time** (estimate, the flash CPU moving the bytes; 7.4.2 "The boot"): SCK 24.6 MHz gives 3.07 MB/s raw. The
fixed images (584 KiB) 0.19 s; the 65 records (2 080 KiB) 0.69 s; their logs up to the append point, 0 for a fresh
store and 0.69 s with every log full. With the program's per-byte work (× 1.6–1.9 [M]: 52–64 clocks a byte against
the SPI's 33, 7.4.2 "The core and its size"): the fixed images about 0.35 s, the records 1.2–1.4 s, so **about
1.6–1.8 s typical; the slot store with every log full 2.7–3.2 s**, about 3.1–3.6 s with the fixed images, against 4.1 s for the main CPU's own load before the flash CPU
took it over (7.4: 183 KiB/s with the read back, the fixed images 3.7 s). The reads use READ 03H only, common to both flash types; the write commands
(06 write enable, 02 page program, D8 erase 64 KiB, 05 read status, 04 write disable) exist in both, with the longer
of each pair's times (Micron) as the budget (`hdl/boot/README.md` 2).

First programming [D; built]: **with Vivado**. `make boot-flash-images` builds offline
(`hdl/boot/tools/mkflash.py`, `write_cfgmem`) the data area (the directory with its CRCs and the images at their
offsets), a blank data area (no directory: the state a shipped unit waits in for its MIDI upload) and the complete
image with the bitstream; `make boot-flash-data` writes only the data area's sectors (the erase range bounded by the
file, refused below 200000H), `boot-flash-full` the whole flash only with a confirmation (`hdl/boot/README.md` 9).
`mkflash.py` writes the slot store's 65 records (with the default selection). **The images** [D]: no Roland image
in a shipped bitstream (7.4); in development they are written into the flash with Vivado, otherwise by the MIDI
upload below, and units ship with the image areas blank. This repository holds none of them: they come from
one's own dumps of the instrument's chips.

**The loader over MIDI** ([D]; the receiving side is the boot ROM's, the flash work the flash CPU's). The boot ROM holds a loader on the main CPU's own serial port, the MIDI port (31 250 baud). **The
flash CPU has nothing to do with MIDI** [D]: the boot ROM receives and answers, and hands every
flash job to the flash CPU through the command channel (7.4.2).
- *Entry:* by itself when the flash holds no valid directory (a new unit), and with **CARD + COPY held at power-on**
  (key codes 11H, S2 / R1, and 1BH, S3 / R3: `docs/firmware.md`, "The key matrix") [D]; the
  LCD shows that it waits and what it has received. No conflict with the firmware: its only power-on key check
  (`power_on_keys`, L:2163) acts only with PATCH BANK 2 and PATCH NUMBER 6 held. The boot ROM enters the loader when
  exactly these two keys are down (two keys on two scan lines: no ghost key in the diode matrix); with any other set
  it boots as usual. **From the running system** only with a patched firmware (7.4.2, "The firmware"): it issues the
  command `LOADER`; the flash CPU saves what is pending and resets the main CPU into the boot ROM with the flag
  "loader requested".
- *Messages* [D; the table: `hdl/boot/README.md` 4.1]: system-exclusive messages under 7DH. A
  request `F0 7D 4C seq cmd nbuf want <packed: ARG0–ARG4, 8 × nbuf buffer bytes> s1 s2 F7`; the answer `F0 7D 6C
  seq cmd res st nbuf <packed: 8 × nbuf buffer bytes> s1 s2 F7`. **cmd is the command channel's code** (7.4.2,
  passed through: STAGE_WR, STORE_FIXED, LIST, ...), plus the loader's own 7E HELLO (its version, why it was entered,
  the boot's RESULT, the settings, the card register) and 7F LEAVE (RELOAD; done only when it returns 0). Packed: 7
  bytes in 8, the group's MSBs first. The check: Fletcher's two sums mod 128 over seq ... the last packed byte; it
  only asks for a repeat (res 40H bad check, 41H bad length, 42H receive error; nothing is written). The images'
  integrity rests on STORE_FIXED's CRC32 of the host's file (refused before any erase) and, for a record, on the
  host's read back of the staging area before STORE_RECORD. One request, one answer, the host waits: the boot ROM
  polls the receiver and cannot lose a byte (`hdl/boot/README.md` 4.1). A block of 256 bytes is a 309-byte request,
  99 ms: about 2.4 KB/s, the four fixed images (584 KiB) in about four minutes plus the flash's programming time.
- *What it writes:* the fixed images of the directory (mask ROM, EPROM, PCM A / B) and the settings record, with the
  directory entry and its CRC32 last (a fixed image has one place only, so a load broken off leaves no valid image
  and the boot enters the loader again, never a half image run: RESULT 3 – 7 enter the loader by themselves [D:
  7.4; a cut inside STORE_FIXED leaves the old entry over a half-new image, RESULT 7]; **each image is whole, old or new; a set broken between images is
  not one set** [D; the host script warns and offers to resend the rest]); **a tone RAM or card image as a record of the slot
  store** (id, flags, label; header last); a card's label or flags; "reset to the empty card"; **the card
  selection**. With the stock firmware the loader is **the only way to change the mounted card** [D: the loader is enough]: the host script selects, the loader's exit reset mounts it. The bitstream region is
  never addressed (the gate).
- *What it reads: the backup* [D]: the list of stored records (id, flags, label) and any record
  as the load gives it (the record with its own log applied), sent on MIDI OUT in the same block format. Only READs:
  no power cut can harm the flash. The host script saves every card and the tone RAM as files and can send them back
  as records.
- *Host side:* a script in the repository sends files as these messages, receives the backup, selects the card and
  sets labels and flags.
- *Built:* the loader in `fw/boot/boot.asm`, the host script
  `model/tools/d550load.py`, the tests `make check-hdl-boot-loader` (a co-simulation of the boot ROM with the real
  `fw/flash` program, the class-1 breaks) and `hdl/boot/tools/bootrun.py loader` (the joined RTL bench). Run on the
  board: the four images uploaded (4 min 54 s), the 65 records backed up and identical, records written and selected,
  a power cut inside an upload ends in the loader at the next power-on; the CARD + COPY entry with the two key
  contacts bridged at power-on (the board has no keys until the carrier). Not run on the board: the script's
  `restore`, and `label` / `flags` / `reset` alone. The patched firmware's LOADER and card switch (7.4.2, "The
  firmware") use the same entry and commands.

The Vivado path stays for development. The firmware's own bulk dump over MIDI is untouched: it is how tone data
travels while the instrument runs.

#### 7.4.2 Battery-backed RAM and every flash access: the flash CPU [D; the other forms considered: "Considered and not taken" at the end]
The tone RAM (and a RAM card) keep their contents on the original; here the working copies are in the HyperRAM (6.2)
and the flash's slot store keeps them (7.4.1). **A small RISC-V core of its own, the flash CPU, owns the SPI flash**:
it loads every image at power-on, saves the tone RAM and the cards in the background beside the running firmware,
and does the loader's flash work. The firmware is not changed for any of it: **the stock firmware saves**, as the
original's battery RAM keeps whatever the firmware wrote.

| Part | Does |
|---|---|
| **the flash CPU** (RISC-V, its program and data in block RAM, our code in C) | **everything that touches the flash**: at power-on the fixed images into their block RAMs and the HyperRAM, all 65 records with their logs into the HyperRAM, the repairs (of the slots and of the ids), the format of an invalid slot store; while the instrument runs the saves (snapshot, compare, entry or record); the commands of the main CPU (card select, label, flags, the loader's stores and reads, flush, loader); the power-fail save |
| **the main CPU, boot ROM** (boot mode, our 78K/3 code) | the LCD and the keys at power-on, the wait for the flash CPU's "loaded", the boot's result on the LCD, the loader decision, the loader's MIDI side (receive, answer), every flash job as a command; then "done" |
| **the main CPU, firmware** | Roland's firmware, **unchanged**; it writes the tone RAM and the card through the window as on the original and knows nothing of the flash. A patched firmware is optional (below, "The firmware") |
| **hardware** | the SPI master with the CRC32 and the address gate (7.4.1), the flash CPU's HyperRAM port, its write ports into the mask ROM's and the EPROM's block RAMs, the two write counters, the command channel (mailbox and page buffer), the card register and the card base for `d550_card`, the main CPU's reset, the power-fail input |

**The flash CPU has nothing to do with MIDI** [D]: all its communication with the main CPU goes
through the command channel. It has no other input than the channel, the write counters, its timer and the
power-fail pin.

##### The boot
1. The FPGA is configured; the flash CPU starts from its block RAM, the main CPU starts the boot ROM (boot mode, 7.4;
   the mask ROM is not fetched while /EA is low, so its block RAM is free to be written). The boot ROM sets up the
   LCD and polls the channel's status, showing the flash CPU's progress.
2. The flash CPU waits for the HyperRAM (FC08's bit), reads the directory and loads the fixed images, each checked by
   its CRC32 on the flash stream and read back from its sink: the mask ROM through the core's second port (`mrom_we`
   / `mrom_wa`, `vhdl78312/hdl/upd78312/rtl/upd78312_core.vhd`), the EPROM's 2000–FFFF through `mem_eprom`'s free second port
   (`hdl/vhla_synth/rtl/vhla_synth_mem.vhd`: one port used by the fetch), the EPROM's 0000–1FFF and PCM A / B into the
   HyperRAM (6.2). FC09 from the settings record.
3. **The slot store** (READs only, so a cut leaves the flash as it was):

   | Step | What it does |
   |---|---|
   | part | RDID 9FH |
   | headers | READ 64 bytes at each of the 80 slots (the header and the clean-erase signature): clean / valid / garbage (7.4.1; 7.4.2 "A clean slot"); per id the valid records by number. **No valid header anywhere: the format** (7.4.1: the repair of the slots below takes all 80, the ids' repair writes the 65 records) |
   | records | for each of the 65 ids the newest valid record into its working copy and its **shadow** (6.2), its data CRC32 checked on the way; a mismatch: the next older |
   | logs | each record's log in order: deltas applied to working copy and shadow, the last selection / label / flags entry taken; the append point at the first place whose taken mark reads FFH (a marked place that is not valid is passed over); all places used: the log is full |
   | the slots' repair | every slot that is neither counted nor clean and holds no valid header [D]: its signature's place cancelled, `ERASE`, the signature after the erase's end; only after a cut, on a foreign or a blank store; each waited for, all before "loaded" (nothing runs behind it) |
   | the ids' repair | an id without a valid record (a data CRC failing with no older copy, or no valid header at all): its default (the tone RAM all FFH, a card the empty card) loaded and written as a record; a repaired tone RAM record carries the selection as the load computes it, 00H if none [D] |
   | the old headers | the same for the valid headers that do not count (outdated, or their data fail): after the ids' repair, so that a cut erase that leaves such a record's data passing again (a page erased back to FFH) finds a record of its id with a higher number already there |
   | mount | the selected card's index into `d550_card`'s base, its flags into FC0A (mounted, writable); FFH: no card |

4. The flash CPU sets "loaded" with the result (failures as 7.4's list: no directory, its CRC, an entry out of range,
   an image missing, a CRC in the stream, the read back). The boot ROM shows a failure, or reads the keys: CARD +
   COPY, no directory or the flag "loader requested" → the loader; else "done" (7.1 step 3) and the firmware
   starts. The flash CPU is not reset by "done" and starts its save loop. **The slot store is loaded whatever the
   directory says** [D]: the loader's commands need it; RESULT carries the directory's failure. The
   directory's entries 4–7 (the tone RAM and the card of the build before the slot store) are not read; `mkflash.py`
   writes them absent (FFH).

All 65 images are in the HyperRAM all the time [D]: **a card switch moves no data** and the main
CPU never waits for the flash (no wait state, no busy path in `d550_bus`).

##### The save: snapshot, compare, entry or record
- **Two write counters** (hardware, read by the flash CPU only): one for the tone RAM window (banks 0 / 1), one for
  the card window (banks 2 / 3, only stores the card register lets through: mounted and writable). Each counts
  every CPU store into its window at the bus strobe, before the HyperRAM write (the strobe `d550_bus` has for this,
  7.6); 32 bits, no wrap in practice. Nothing else: no timestamp in hardware, the flash CPU keeps time with its own
  cycle counter and polls the counters at least every 10 ms (the look: both counters and the power-fail input every
  4 KiB of every long loop over the flash or the HyperRAM, the snapshot's copy and the compare included: the RTL
  of the flash CPU had found 14.67 ms in an entry's snapshot and compare without it [M: on the host 2.86 ms with it]). What the
  bound protects is the power-fail look in the same poll (the hold within 10 ms of the edge, the deadline counted
  from it); a counter read late loses no store (32 bits, a change shows as inequality, the quiet time is only
  measured longer). Only these two windows can be written by the CPU: the
  64 cards that are not mounted never change, so they need no counter.
- **Quiet:** a window whose counter has changed since its last save and then not for **2 s** is saved. (*Why 2 s,*
  from the table of writers, `docs/firmware.md`, rows W1–W12: inside one job of the panel two stores are at most
  1.5 ms apart (W6–W8: the handlers of one interrupt), and a failed try is followed by the next within 0.45 s (W7's
  compare), so 2 s of quiet never falls inside a patch write, a card copy or a reverb copy. It can fall inside a bulk
  load (W9, W10): the sender sets the pace. A save made there holds a half-loaded bank, which is what the original's
  RAM holds if the power goes at that moment; the save is repeated when the load goes on.)
- **R-snapshot:** read the counter (c0), copy the working copy into the **safe harbor** (6.2), read the counter again
  (c1) after the last read of the copy has returned. c0 = c1: the harbor is the image at one moment. Else the copy is
  dropped and the window waits for its next quiet time. ("Consistent" means **one point in time and no more**: the
  firmware writes no check byte and no "in progress" mark for a patch, a reverb type or a copied bank (W6–W10:
  "not found"); only the settings and the edit programs get a range check at power-on (W3–W5). So an image taken
  between any two stores is one the firmware accepts exactly as the original accepts its RAM after a power loss.)
- **Compare** the harbor with the shadow (the image as the flash holds it): no difference (the memory test W11 writes
  and restores every byte; the power-on stores the unchanged patch number W1) → nothing written; 1–5 bytes and room
  in the log → **one delta entry**; more, or the log full → **a record** from the harbor (7.4.1, "One change, one
  entry"). After the read back the shadow takes the change (the entry's bytes, or the harbor whole).
- **Not blocking:** the firmware runs on during a save (the counters are what tells a store), so its timing is the
  original's; the MIDI receive ring is never held. A store during the flash work makes the next save.
- **R-queue:** one job at a time (a save of one window, a command) [D]: the two windows' saves are two jobs, a
  command is looked at between them; a flash operation once started runs to its end; a command
  waits for the running job (a whole save, a record included: 30–100 ms typical [D]; at the Micron maxima
  a record alone takes 677 ms, and the longest wait is **3.71 s**, a record's job with the erase of its old slot
  and its signing, waited for ("A clean slot") [M: the program on the host]), then has priority over the saves; the power-fail save has priority over
  everything at the next operation boundary.
- **The loss window:** a change is in the flash about 2 s after the last store plus the save's time (an entry < 1 ms
  typical, 5 ms at most; a record 30–100 ms typical, 677 ms at the Micron maxima [M: the program on the host]; from the snapshot to the read back up to 3.0 s
  when an earlier record's old slot is still being erased [M]): power cut earlier loses it, the
  stored state stays one moment [D: accepted]; the power-fail input shortens it (below).
- **Wear** [D]: 100 000 erase cycles per sector. Records come only from a user's job or a transfer;
  with all 65 records stored, 15 free slots give **1.5 million records**. Patch selections and settings are entries:
  a log takes 1 016, then one record. Both outlast the parts' data retention. The firmware writes nothing
  periodically [E: the 32 coverage runs, `build/fw-cov/*.nvlog`].
- **Tries:** a record gets three slots; a flash operation past the part's maximum time (program 5 ms, erase 3 s)
  counts as a failure; after the third failed slot the flash CPU enters the **failure state**: no more saves until
  the next power-on, shown in the channel's status (a patched firmware can show it; the boot ROM shows it at the
  next boot if it persists). **Its sign with the stock firmware: the MIDI MESSAGE LED flashes fast** [D]: while the failure state is set, the LED's pin (`led_midi`, J2-13) is the CPU's P0.2 XOR a bit of a
  clock divider (98.304 MHz / 2^24 ≈ 5.9 Hz: 85 ms on, 85 ms off; built). XOR, not OR, so that a MIDI stream that holds
  the LED on does not hide it; the firmware never blinks this LED regularly (at least 71 ms per message, off about
  0.1 s behind the last: `docs/firmware.md` D1), so the rhythm cannot be taken for MIDI. The gate sits at the pin,
  behind the port latch: what the firmware reads back from P0 is what it wrote. The flash CPU only sets the bit;
  the blink is hardware. Only the failure state drives it (a boot failure has the LCD; "save pending" is not
  shown). With the failure state set, the session's later changes are not saved: the LED is the notice.
  A flash operation's time-out is its part's maximum, the last status read taken after it, so a part at its maximum
  passes; no margin constant [D].

##### The cards
All 64 cards are in the HyperRAM; `d550_card` reaches the selected one through a **card base** (its index) that the
flash CPU sets, and reads its status from the **card register** (FC0A's bits: mounted, writable) that the flash CPU
sets. The firmware reads the status before every card operation (K2, `docs/firmware.md`), so a switch looks to it
like a card pulled and another inserted.
- **Switch** (`SELECT_CARD n`): card register "no card" (from here every store to the window is dropped and the
  window reads as the empty slot, 7.7) → the old card saved at once if its counter changed since its last save (no
  quiet time: no store can come any more; the snapshot is the moment of the "pull") → a selection entry in the tone
  RAM's log (log full: a tone RAM record from its **shadow**, the selection in its header; the tone RAM's own
  pending change stays pending) → the card base = n → the card register from n's flags. Before the selection's read
  back a cut gives the old card, after it the new one. FFH mounts no card. The card already mounted: nothing is
  written, nothing is pulled, RESULT 00H [D].
- **Label** (`SET_CARD_LABEL n`): a label entry in card n's log (log full: a record of card n from its shadow with
  the new label). Any card, mounted or not; a ROM card too (the label is ours).
- **Flags** (`SET_CARD_FLAGS n`): a flags entry in card n's log (log full: a record). For the mounted card, writable
  → read-only: the card register's writable bit cleared first (stores dropped), its pending change saved, then the
  entry; read-only → writable: the entry first, then the bit set.
- **Reset** (`RESET_CARD n`): a record of the empty card (label "CARD nn", writable); for the mounted card the card
  register "no card" first, then the record, working copy and shadow replaced, then mounted again.
- **With the stock firmware** none of these comes at run time: the loader is the way (7.4.1) [D]. The mounted card at power-on is the last selection; a new unit has card 0, writable (7.4.1).

##### The power-fail input [D; built: `vhla_synth_top` `pfail_n`, `vhla_synth.xdc`]
The carrier's voltage supervisor (5 V below 4.38 V: low; a push-pull output at 5 V; it also switches MIDI and the
LCD's backlight) drives **J2-18** (PORT_E2, ball K12: bank 14, `IO_L19N_T3_D25_VREF_14` [Vivado's package data], LVCMOS33 like the panel LEDs' pins in the same bank; the VREF function is not used in this bank)
**through a Schottky diode** (cathode at the voltage supervisor, anode at the pin; BAT54 class) **with the pin's internal
pull-up on** [D]: the voltage supervisor high, the diode blocks and the pull-up gives 3.3 V (no 5 V
reaches the FPGA, configured or not); low, the pin is the diode's forward voltage above the voltage supervisor's low level
(about 0.35–0.55 V at the pull-up's current; a 1N4148's 0.45–0.55 V would leave no margin to the 0.8 V of
LVCMOS33) [O: the pull-up's current from the Spartan-7 data sheet, with the carrier's design]. **An open pin reads
"supply good"**: the module without a carrier runs the same bitstream; a broken connection means no power-fail
save, which the board test shows (below, "How it is checked"). The input is synchronised and **filtered: 1 ms**
[D] (a glitch resets the main CPU, and 1 ms is little of the time below).

**Best-effort** [D]: the power-fail save shortens the loss window when the hold-up allows; no
hold-up is guaranteed and none is required of the carrier. A power-off within the quiet time whose save does not
fit loses the change (the accepted loss window; the stored state is one moment in every case).

**Low at power-on** [D]: the voltage supervisor holds its output low for its own delay after the rail
comes up, so the flash CPU can start with the input low. The boot's READs run regardless (the images and the slot
store are loaded); **no flash write of the boot (the format, the repairs) starts while the input is
low**; the main CPU stays in reset until it is high. **An edge before "loaded"** (during the format, the repair, the
slots' repair) is not acted on beyond holding the main CPU [D]: a cut there is a row of the table above, the next
power-on repairs (and the flash's own write inhibit below VWI covers the falling rail).

**The boot follows the input** (built after the joined design showed the LCD blank for the whole load): the filter's value is "low" for its first millisecond after reset, so every power-on starts with the main CPU
held; the boot looks at the input at every progress step and every 4 KiB of a long read (the images, their read
back, the slot store's headers, data and logs, a record's CRC), so the hold follows the filtered input in both
directions within **5 ms** at any point of the load, the boot ROM running (and showing its progress) whenever the
input is high [M: the longest stretch between two looks 3.98 ms on the host's clocks, 2.1 ms in a load without
writes]. The input going low during a load that writes nothing holds the main CPU again (the edge before "loaded"
above): nothing is dirty yet, the reads go on, and the hold ends when it is high.

On its falling edge after "loaded":
1. **The main CPU is held in reset**, as the original gates the tone RAM's chip enable with /RESET (IC19b, 2.3): no
   store can come any more, so no harbor copy is needed.
2. For the tone RAM and the mounted card, each window whose counter changed since its last save: compare the
   working copy with the shadow; a difference of 1–5 bytes with room in the log is written as its entry; **a record
   only if a record's time is left before the deadline** [D]: a second constant `T_PF_RECORD` (700 ms: the
   Micron part's 677 ms for a record without a restart, the program's figure on the host, rounded up). A record needs 58 ms at best
   and exists only by its header, so starting it without the time programs pages while the rail falls for no
   possible gain and leaves a slot for the next boot's repair. With the 30 ms deadline that is never: an entry or
   nothing (the change stays pending and is lost with the power; an entry that fills the log waits for the next save
   with its record).
3. **A deadline** from the edge, one constant of the program [30 ms until the carrier is measured: O, its value
   from the measured hold-up]: no flash operation is started after it, so nothing begins while the rails fall.
4. The supply comes back without a power-off (the input high again, after the voltage supervisor's own delay): the main CPU
   is reset into the boot ROM, in every mode, the loader included; the images are in the HyperRAM and "loaded"
   stands. **Before every restart of the main CPU (this one and LOADER's) the flash CPU writes the boot's own code
   back to RESULT** (the boot's, or the last RELOAD's: what the HyperRAM holds; `fw/flash` `main_restart`), never the
   last command's: the boot ROM decides by it as at a power-on, "done" for 0, the loader for 3 – 7 (a dip in a loader
   session on a unit without images ends in the loader again, and the upload is sent again), the loader on its keys
   [D].
- **Time:** the compare reads 2 × 16 K words of the HyperRAM per window (about 7 ms each on an idle bus, the PCM still
  first), an entry two programs (the taken mark, then the body) < 1 ms typical (10 ms at the Micron maxima):
  **about 15–25 ms** for both windows. **The deadline is on an operation's start, not on the save's end**: the program
  sees the edge after the input's 1 ms filter and its next look (at most about 3 ms), an operation starts up to 30 ms
  after that hold, and after the hold only an entry's programs can start (no record: `T_PF_RECORD`; no erase: the
  record's erase-after and the repairs are refused by `pf_block`). So the save's last write ends at most about
  **1 + 3 + 30 + one entry program: about 35 ms on the ISSI part (its 32-byte program well under 1 ms), 39 ms at the
  Micron maxima (5 ms)** after the edge [M: the host's random run:
 30.30 ms, an entry's body started 28.2 ms
  after the hold, the hold 1.9 ms after the edge; `--random-one 20261238974 --cut 0`]. An operation the program
  started inside the filter's millisecond before it saw the edge (a record's last page, its header, the erase behind
  it) runs on: 150.8 ms once in the same run (an erase, `--random-one 20261244457 --cut 0`); that is a cut like any
  other if the rails fall first, no hold-up is sized for it. A dirty-page bitmap in hardware
  (128 bits per window) would bring the compare under 1 ms; not built unless the measured hold-up is just short of
  the compare.
- **The hold-up** is the carrier's and is measured, not designed for (best-effort, above): t ≈ C × ΔV / I.
  **The current is 220 mA at 5 V** [M: the S7 Mini with the PCM5102A, the 74HCT165 and the
  display, backlight off; the firmware running, idle: no voice sounding; the estimate before was 0.4 A] [O: the
  current while many voices sound]. With ΔV = 0.7 V between 4.38 V and the module's lowest
  input voltage [O: that voltage, to be measured with the supply] 1 mF holds 3.2 ms: one window's compare and an
  entry (about 8 ms) want 2.5 mF, both windows (15–25 ms) 5–8 mF; **every write the 30 ms placeholder deadline lets
  start, to its end** (above: about 35 ms on the ISSI part, 39 ms at the Micron maxima) **11–12 mF** (the 30 ms alone,
  9.4 mF, covered the starts only).

##### The command channel
**A mailbox between the two CPUs** in the gate-array space the firmware never uses (FC10–FC1F; the stock firmware
never touches FC00–FC2F: confirmed on the coverage logs of `fw/cov`), visible to the main CPU in boot mode and after
it. The main CPU's side (the flash CPU's own register map is `fw/flash/hw.h`, built in `hdl/flash_cpu`) [the
addresses: O, as built]:

| Address (main CPU) | Register | Function |
|---|---|---|
| FC10 | CMD | write: a command code. **The write sets BUSY in hardware**, so a read of STATUS right behind it never shows a stale "idle"; a write while BUSY is not taken and sets OVERRUN |
| FC11 | STATUS | read: bit 7 busy, bit 6 error (the last command's), bit 5 overrun (cleared by the next command taken), bit 4 failure state (7.4.2 "Tries"), bit 3 power-fail seen, bit 1 loader requested (cleared by its first read), bit 0 loaded |
| FC12 | RESULT | the last command's result (00H done; else a code: refused in this mode, no such id, flash failure, CRC); written by the flash CPU before it clears BUSY. Behind "loaded" at the boot ROM's start (a power-on or a restart): the boot's code |
| FC13–FC17 | ARG0–ARG4 | the arguments (id, index, page, length, flags) |
| FC18 | BUFPTR | the page buffer's pointer (0–255) |
| FC19 | BUFDATA | the page buffer's byte at BUFPTR; a read or a write moves BUFPTR on by one |
| FC1A | PROGRESS | the running job's progress, for the LCD; the boot's codes [O, as built]: 01 started, 10–13 fixed image n, 20 the format's erase, 40–7F card nn's record loaded, C0 the tone RAM's, 80–BF card nn's record written (the repair, the format), C1 the tone RAM's, FF loaded; a command: its own count |

**The page buffer**: 256 bytes, the flash page and the loader's block, both CPUs' (distributed RAM: four byte lanes of
64 x 8, one write port and two asynchronous reads each). **Both sides in one clock** [D]: the
last writer wins; in the same clock the main CPU's write goes first, the flash CPU's a clock later; a read sees the
other side's write from the next clock. Every datum
that crosses goes through it, in boot mode and after; there is no other shared memory. **The protocol:** the main CPU
waits for BUSY = 0, fills the arguments and the buffer, writes CMD, polls STATUS until BUSY = 0, reads RESULT (and
the buffer). No interrupt: the main CPU polls (INTE2 and the firmware's interrupts stay untouched). The flash CPU
reads the registers and the buffer on its side; the boot-mode-only commands are refused outside boot mode (RESULT),
and the address gate refuses the fixed images' range in hardware anyway.

**The commands** [the codes D, `fw/flash/cmd.c`'s head: 01–08 the loader's,
10–15 any mode, 20 `LOADER`; RESULT 00H done, 01 refused in this mode, 02 bad argument, 03 flash failure, 04 CRC,
05 unknown command, 06 the failure state]:

| Command | Mode | Does |
|---|---|---|
| `STAGE_WR p` / `STAGE_RD p` | boot | the page buffer → page p (0–1023, in ARG0–ARG1) of the staging area (6.2), or back |
| `STORE_FIXED n, length, crc` | boot | (length and CRC32 in the page buffer's first 8 bytes) the staging area → fixed image n: its sectors erased, its pages programmed and read back, the directory entry last |
| `SET_SETTINGS b` | boot | the directory's settings record = b (FC09 at the next boot) |
| `STORE_RECORD id, flags` | boot | the staging area → a record of id (the label from the buffer), header last; working copy and shadow replaced (a mounted card: "no card" first) |
| `READ_RECORD id` | boot | the record as the load gives it (its log applied), which is its shadow: a copy of the shadow → the staging area (the backup), no flash read |
| `LIST p` | boot | page p of the record list (id, flags, label) → the buffer |
| `RELOAD` | boot | the fixed images again (after the loader stored one) |
| `SELECT_CARD n` | any | the switch (above) |
| `SET_CARD_LABEL n` / `SET_CARD_FLAGS n, f` / `RESET_CARD n` | any | as above |
| `CARD_INFO n` | any | card n's label and flags, and the mounted index → the buffer |
| `FLUSH` | any | every changed window saved now, without the quiet time |
| `LOADER` | run | `FLUSH`, then the main CPU reset into the boot ROM with "loader requested" |

**The firmware.** The stock firmware issues no command (with it the channel is the boot ROM's alone). **A patched
firmware is optional** [D]: the panel's card select and name editor and our own SysEx (7DH,
which the stock firmware drops: a first header byte other than 41H clears `rx_status`, `docs/firmware.md`, "The header
of an exclusive message") as commands on this channel. It has no part in the saves: no hooks in the writers, no
blocking.

**The patched firmware's design** [D]:
- *The panel*: on the play page CARD acts on its release (alone: as today, the card as the
  patch memory; on every other page unchanged). While CARD is held, ◁ / ▷ step the card index by 1, ◁◁ / ▷▷ by 10; the
  LCD shows the index and the label (16 characters), e.g. "Card 07 PN-D50-00"; **the switch (`SELECT_CARD n`) on
  CARD's release** if the index changed. EDIT while CARD is held: the switch to the shown card first, then its label
  in the firmware's own name editor; ENTER = `SET_CARD_LABEL`, EXIT cancels; a read-only card may be renamed.
  SHIFT + ENTER while CARD is held toggles read-only (`SET_CARD_FLAGS`; the LCD marks it "[R]"). COPY while CARD is
  held: "Enter loader ?", ENTER = `LOADER`. `RESET_CARD` is never on the panel (SysEx and the loader only).
- *A switch while a card patch sounds* (BF10 bit 6): the sound stays (the edit buffer as it is, as with a card pulled
  on the original); nothing is reloaded or refused.
- *Our SysEx at run time*: the loader's format (`F0 7D 4C seq cmd ...`, the answer `F0 7D 6C ...`), so
  `d550load.py` serves both modes; the commands `SELECT_CARD`, `CARD_INFO`, `SET_CARD_LABEL`, `SET_CARD_FLAGS`,
  `RESET_CARD`, `FLUSH`, `LOADER` and `HELLO` (which firmware and patch). An optional unit id byte = the firmware's
  MIDI unit number. `READ_RECORD` / `LIST` stay boot-only (the backup through the loader).
- *Assurance*: a card is never lost or damaged (the flash CPU's guarantee); MIDI and the sound are never stalled by
  more than one pass of the main loop: the firmware never waits in a loop for BUSY, it writes the command and looks
  at STATUS once per pass (the LCD marks a running switch); how long a switch takes: do not care.
- *Where*: a patch against `fw/ann` (`fwann.py make-patch`); the logic and the LCD texts in bank 6's free fill, hooks
  of a few bytes in the fixed area, a few bytes of state in the RAM gap from C:D400 (unused by the stock firmware).
- *The version*: the version display (EDIT held at power-on, `show_version`, 16 characters) reads
  "D-550 V1.02+SI1" (SI the patch's tag, 1 its level); the normal start-up banner is unchanged; `HELLO`
  answers the same string.
- *Built* [`fw/patches/README.md` has the patch and the places]: nine hooks of
  one instruction each in the fixed area (the key down / up dispatch L:43E2 / L:43E7, the main loop's last call
  L:245B, the SysEx header table L:5094, body byte L:5084 and end L:4C18, `name_limits` L:36E8 and the name cell
  L:3B5E for the label editor, power_on's jump into the main loop L:2110) and the version text L:7FB0; their code in
  the fixed area's free fill (L:66DF), the logic and texts in bank 6's (B6:833A), the state at C:D400-D577.
  Tested on `build/d550sys` (the emulator joined with the flash CPU's program; `make check-fw-si1`): a switch that
  waits 230 ms for the save of a dirty card has its longest main loop pass at 14.7 ms (the page drawn at its end),
  one STATUS read per pass; the stock firmware's CARD (a patch load) 64.8 ms. The stock firmware's runs give the
  same MIDI out and, register by register, the same LA32 values (the registers whose values follow the pass timing
  in the stock firmware itself excepted and named).
- *Decided after the build* [D]: our SysEx is taken whatever the
  Exclusive setting is (the unit stays reachable, e.g. for LOADER); the one CARD_INFO(0) at every start stays; an
  answer waits a pass until the MIDI out ring has room for the whole message; the label editor open while a program
  or parameter change comes over MIDI behaves as the stock name editor does in the same case [D]: a program change is ignored (as off the
  play page), a DT1 goes into the patch and the label page is not drawn again (nothing on it comes from the patch),
  a SysEx SELECT_CARD keeps the editor on its card (ENTER saves to it by index); [D]
  our SET_CARD_LABEL to the editor's card is taken into the editor as a DT1 into the edited name is (read back with
  CARD_INFO, line 2 drawn again, the cursor kept; ENTER saves it with the later typing, EXIT keeps it), to another
  card it leaves the editor alone; checked by `si1_test.py` (k).

##### The flash operations and what a power cut leaves [D]
Flash commands and times: `hdl/boot/README.md` 2. **The principles:** a plain power-on writes
nothing (but the format of an invalid store, and the repairs after a cut: a power-on that finds every
slot a valid counted record or clean writes nothing); a flash operation once started
runs to its end; erase **after** a successful write, not before; the garbage a cut leaves is collected at power-on;
**keep the balance** between the straight design and the cases it does not cover: a rare case is not a reason in
itself, and **leaving the straight way for one is a decision of its own, with its reason** (the list at the end).

**The operations:** `READ(addr, n)` = wait WIP = 0 (time-out 3 s behind an erase), then 03H [D] (a part ignores 03H while busy
and the read gives FFH: an erase may still run on behind a record); `PROGRAM(addr, n <= 256)` = wait WIP = 0, WREN, PP, wait WIP = 0 (time-out 5
ms), read the n bytes back and compare; `ERASE(sector)` = wait WIP = 0, WREN, SE D8H, wait WIP = 0 only at the next
operation (time-out 3 s). S# high >= 81 ns between commands. On a failed compare: WRDI, and on the Micron part 50H
(the part told by RDID 9FH at the load).

**Rules**
- *R-commit:* a record exists only through its header page, programmed after every data page and read back; an entry
  only through its CRC, and only for the record in its slot. Never a header before its data.
- *R-counted:* per id the counted record is the newest valid header whose data CRC passes (on a mismatch the next
  older); it is never erased while it is counted.
- *R-erase-after:* a slot (with its log) is erased after the record that replaces it is committed, then signed;
  leftovers of a cut in the slots' repair at power-on. A record goes only into a clean slot ("A clean slot" below:
  its signature read again when the save takes it, cancelled first); a page or a header that fails its read back
  fails the slot: it is left for the next boot's repair, and the record goes on in the next clean slot (Tries). No
  erase comes in front of a record's pages, except when no clean slot is left: then one is erased and signed on the
  spot, the save waits 0.15–3 s for it; under the power-fail save this path is refused (`next_clean`'s second pass;
  "Rare cases decided" below [D]). There is no restart in a slot [D].
- *R-sequence:* the next number = the highest valid header's + 1, taken at the load; a failed record's number is used
  up. Entries have none: their order is their place.
- *R-snapshot* and *R-queue*: above ("The save").

**A save and a power cut** (the next power-on counts):

| Point | In the flash | The next power-on |
|---|---|---|
| before the snapshot, during it, during the compare | unchanged | old (the change since the last save is lost: the loss window) |
| an entry before or during its program | the entry blank or partly programmed | old (its CRC fails) |
| an entry read back | the entry | new |
| a record: its cancel, its data pages | the signature cancelled or partly, data partly programmed, header blank; a cut page's cells may read either way on later reads (the power-cut campaign on the board, cal-record: slot 65 page 9100, cut0036 against cut0037, 16 bytes differ, bits back to 1 without an erase: 910E F5 then F7, 911B 7F then FF, 9133 FF then FE) | old: no header, no record; the slot is not clean, **the boot erases and signs it** ("A clean slot", below) |
| a record: header | header partly programmed | old: its CRC fails (a cut header that reads valid later is complete: its data came first and pass their CRC) |
| a record read back | the new record and the old | new (higher number) |
| the old slot's erase, its signing | the old slot undefined | new; a surviving old header has a lower number or fails its CRC; the slot is not clean: the boot erases and signs it ("A clean slot", below) |
| a card switch before the selection entry's read back | the old selection | the old card, as last saved |
| after it | the new selection | the new card |
| the format, part done | some records valid | no format again; the repair writes the missing ids |

**A clean slot: the clean-erase signature** [D]. *Why:* a cut program or a cut erase can leave cells that
read right today and wrong later (the power-cut campaign on the board, the row above: bits back to 1 without an erase), so no reading of
a slot's contents can clear it to take a record; the slot itself says it was erased completely and has taken
nothing since. *The rule as a test* (the judge's `S6 REUSE` / `S6 CANCEL`, on every record): a record's first page
goes only into a sector whose last erase completed and that has taken no program since but its signature, and the
signature reads cancelled (the flash model keeps per sector "an erase started and not completed" and per byte "a
program started on it since the last completed erase", whatever reads back).

*The flow:*
1. **After an erase that completed** (its WIP 0 within its time-out), the program writes the **signature** into the
   slot and reads it back: 16 bytes at +0030–003F, inside the header page and outside the 48-byte header and its CRC.
   **A slot is clean exactly when it holds the signature and nothing was programmed into it since.**
2. **A save takes only a clean slot** (round-robin from the newest record) and **reads the signature again when it
   takes it** (64 bytes: the header blank, the signature); a slot that read clean at the boot and not now is left for
   the next boot's repair and the next clean slot is taken.
3. **The record:** the signature cancelled first (programmed to 16 × 00H, read back), then the 128 data pages, then
   the header (R-commit).
4. **After the header's read back the old slot is erased, then signed** (its signature was cancelled by its own
   record). The save's job waits for that erase (the next flash operation waited for it before anyway).
5. **The boot erases and signs every slot that is neither a valid counted record nor clean**: cut records (opened),
   cut erases whatever they read, garbage, outdated records, blank slots without the signature (all 80 on a blank
   flash: the format is this repair plus the 65 records). The valid headers that do not count come last, after the
   ids' repair (the boot's table above: a cut erase may make such a record's data pass again). Before each of these erases the signature's place is
   cancelled (16 × 00H) [O: below]. All of it before "loaded", each erase waited for: no repair runs behind
   "loaded" and there is no background repair.

*Not done:* no whole-slot read before a record, no erase in front of a record's pages but the one when no clean slot
is left (R-erase-after), no restart in a slot (a page or a header failing its read back fails the slot: Tries), no
erase running on behind "loaded".

*The signature:* A7 3C 59 E2 1B C6 74 8D 36 D9 62 B5 0E F1 4A 9B. **16 bytes**: 128 bits, 66 of them 1; every bit
place of the byte is 1 in 8 or 9 of the 16 bytes; no byte is 00H or FFH; no byte occurs twice. What a cut erase
leaves (`fw/flash/host/residues.c`'s classes, the board's readbacks in the power-cut campaign:
 pages erased, pages of 00H from the pre-programming, a few
bits, bits all over) is erased cells reading FFH and programmed ones reading 00H, by region or by bit line; a pattern
with both values in every byte and in every bit place is what none of these gives. *Why 16 and not 8:* 8 bytes
already put chance at 2^-64; 16 cost the same (one program of up to 256 bytes either way, 16 bytes of a 64 KiB
slot) and keep the margin against a residue with structure (a slow bit line, a byte lane), where fewer bytes mean
fewer independent places. *Why the cancel goes to all zeros:* the erase that follows a record starts from 00H in the
signature's place (the old slot's own cancel), so no erase cut ever starts from a standing signature; a cut cancel
leaves bits between the signature and 00H, which is either not the signature (repaired) or still the signature,
with only its own 16 cells touched (below). The judge cannot construct a short signature that survives a cut erase:
the model's erase residues start from the cancelled 00H, and only "fewbits" (erased, a few bits cleared) could
match a signature of FFH bytes with single bits cleared, at about 10^-5 per cut; the length rule rests on the
argument above, not on a plant.

*The cancel before every erase of the boot's repair* [D]: a slot
the boot repairs may hold a signature that reads not valid now and valid later (a cut signing: weak cells read
either way). Erased without a cancel, a cut erase there ("unchanged", or the header page left) keeps those weak
cells, and a later boot can read the signature over a sector whose erase never completed. Cancelled first (00H, read
back), every erase starts from 00H in the signature's place. Cost: one short program per repaired slot (none in a
record: the old slot's signature is cancelled already). The judge's `S6 ERASE-CANCEL`: an erase starts only over a
cancelled signature.

*Programming a page twice* (the header page takes the signature, later its cancel and the header; a log page takes
eight entries one after the other). The data sheets:
- IS25LP064A 8.8 (Page Program): "If the data to be programmed are less than a full page, the data of all other
  bytes on the same page will remain unchanged. Note: A program operation can alter "1"s into "0"s, but an erase
  operation is required to change "0"s back to "1"s. A byte cannot be reprogrammed without first erasing the whole
  sector or block." 8.10 (Erase): "Before a byte is reprogrammed, the sector or block that contains the byte must be
  erased (erasing sets bits to "1")."
- N25Q064A "PROGRAM Operations": "If the number of bytes sent to the device is less than the maximum page size, they
  are correctly programmed at the specified addresses without any effect on the other bytes of the same page." It
  has no sentence on a byte programmed twice.

Programming *other* bytes of a page later is what both sheets state (the header beside the signature, each entry
beside the ones before); neither limits how often a page is partly programmed. **Log entries rely on this
permission only**: an entry's bytes are programmed once. **The cancel programs the same 16 bytes a second time**,
only taking 1s to 0s. ISSI's "a byte cannot be reprogrammed without first erasing" stands beside its note that a
program alters 1s into 0s and only an erase takes 0s back to 1s, so it reads as "a new value needs an erase"; 00H
over a programmed byte is no new 1 anywhere. Neither sheet says it in so many words. **The cancel stays as built,
all 16 bytes to 00H** [D: one byte would do for "opened"; the full zeroing is kept for the cut-erase argument above
at no cost; the separate cancel field: "Considered and not taken"]. [O: the board's confirmation, in the power-cut
campaign: the cancelled bytes read 00H on every raw readback.] The judge's
`S6 TWICE`: since its sector's last completed erase a byte is programmed again only to 00H, and into a sector whose
erase is open only 00H goes, over the whole sector (the log's entries too).

**A power cut in the flow** (what the next boot reads and does):

| Cut in | The next boot reads | It does |
|---|---|---|
| a record's cancel | the 16 bytes between the signature and 00H: not the signature (most cuts), or still the signature (cut before a bit moved, or weak bits reading 1) | not the signature: not clean, repaired. Still the signature: clean; only its own cells were touched, the next record cancels them again (00H over them) and its pages go into cells untouched since the completed erase |
| a data page | the header blank, the signature 00H (opened), data bits that may be weak | opened: repaired; the old record counts |
| the header | the header partly programmed: garbage (one that reads valid is complete: its data came first and pass their CRC) | garbage: repaired, the old record counts; valid: the new counts, the old one is an outdated valid record: repaired |
| the old slot's erase, pre-programming | pages of 00H among the old record's pages; header and signature 00H or as they were (cancelled) | garbage or opened: repaired; the new record counts |
| the old slot's erase proper | cells between 00H and FFH, some or all reading FFH | never the signature (the erase started from 00H): blank, garbage or bits under a blank header, all repaired, also when every byte reads FFH (a blank slot without the signature is not trusted) |
| the signing after a completed erase | the signature partly programmed, valid or not | not valid: repaired. Valid: clean; the erase had completed, so only the 16 signature cells can be weak. **Valid at the boot and not at the save**: the save's own read finds it and the record takes the next clean slot; the doubtful slot waits for the next boot, which repairs it if it then reads not valid (valid again: clean, harmless as above) |
| the boot's repair: its cancel | as a record's cancel, over whatever the slot held | not clean: repaired again |
| the boot's repair: its erase, its signing | as the old slot's erase and its signing | repaired again, or clean |
| the format, part done | some records valid, the other slots clean or not | no format again; the slots' repair, then the ids' repair writes the missing ids |

**The repair's time** [D]: **the 3.5 s bound holds for a power-on that finds nothing to
repair** ("S5": a power-on that finds every slot a valid counted record or clean writes nothing). A power-on that
repairs takes as long as its erases, all before "loaded". Per repaired slot: the cancel (16 bytes), the erase, the
signing (16 bytes): ISSI 0.15 s typical / 1.0 s maximum, Micron 0.70 s / 3.01 s (erase 0.15 / 1, 0.7 / 3 s; a
16-byte program ISSI 8–40 µs a byte, Micron 0.03 / 5 ms):

| Slots repaired | ISSI typical | ISSI maximum | Micron typical | Micron maximum |
|---|---|---|---|---|
| 1 (a cut record, a cut erase) | 0.15 s | 1.0 s | 0.70 s | 3.0 s |
| 2 | 0.30 s | 2.0 s | 1.40 s | 6.0 s |
| 80 (a blank flash) | 12 s | 80 s | 56 s | 241 s |

A blank flash then writes its 65 records (8 450 programs: 2–4 s on the ISSI part, about 5 s typical and 42 s at
the Micron maxima): **a first boot from a blank data area about 16 s (ISSI) or 61 s (Micron) typical, up to 5 min
at the Micron maxima** [M: the host's format 16.2 s, ISSI typical]. A store that `mkflash.py` wrote has its free
slots signed and repairs nothing.

**What the user sees** (the boot ROM's texts as built, no new code): line 1 "D-550 boot: loading images from flash";
line 2 the fixed images, then "flash CPU: loading the records, id nn" (fast: on a blank flash nothing is found);
during the slots' repair the count below (with the boot ROM as built every code 20H–3FH shows **"flash
CPU: formatting the slot store"**, unchanged for the whole 12 s or 60 s) or **"flash CPU: working"** (14H, one or
two slots after a cut); then "flash CPU: writing a record, id nn" counting 00–63 and "writing the tone RAM record"
(the format), then "loaded".

**The count during the slots' repair** [D; built in `fw/flash` and in the boot ROM's texts, `fw/boot`]. The interface (PROGRESS, FC1A; no new register, no new command):
- **21H–3BH: more than two slots to erase and sign** (the format of a blank or a foreign store, any repair of three
  or more): before each slot the flash CPU writes **20H + ⌈left / 3⌉**, left = the slots still to do, the one
  starting included (80 → 3BH, 4–6 → 22H, 1–3 → 21H). The boot ROM shows **"flash CPU: preparing slots, nn left"**
  with **nn = 3 × (code − 20H)**, an upper bound in steps of 3 (80 slots read "81", the last three "3"). The code
  changes every three slots: every 0.45 s (ISSI) or 2.1 s (Micron) typical, 9 s at the Micron maxima. 80 slots
  do not fit the 32 codes one to one; steps of 3 keep the range inside the boot ROM's "format" range 20H–3FH, so
  the boot ROM as built still shows its format text for all of them.
- **14H: one or two slots** (a cut: 0.15–0.7 s each typical, 3 s at the Micron maximum): "flash CPU: working", no
  count. 20H and 3CH–3FH are not sent.
- The two passes (the slots without a valid header first; after the ids' records, the valid headers that do not
  count) are counted each on its own.

**Log entries and a cut: the taken mark** [D; built]. *Why:* a scan that stops
at the first entry whose 32 bytes read FFH fails: a cut entry program whose cells all read FFH (weak) makes that place the
append point, and the next entry is programmed over those cells with other values than 00H (`S6 TWICE` in the log
area: a program without the mark fails `fcpu-judge --scenario log-full-select --cut 1 --res 0`). *The entry now:* byte 1B
(the padding before the CRC, 00H in every type) is the **taken mark**: programmed alone to 00H and read back first,
then the rest of the entry in a second program with byte 1B sent as FFH (left as it is): no byte of an entry is
programmed twice. *The rules, each with its test:*
- **The log ends at the first place whose mark reads FFH**, for the program's load and for the reference reader
  (`fcpu-ref`, `ref_entry_class`: blank = mark FFH). Marks are programmed in order, so no marked place follows a
  blank one. Test: every scenario's `S3 LOADED` (the program's load against the reference reader).
- **A marked place whose entry is not valid is passed over for good**, by the reader (skipped, the scan goes on) and
  by the writer (the append point is behind it; a body failing its read back after its mark leaves the place
  taken). Test: `S6 TWICE` over the whole sector; plant `writer-reuses-marked` (the load ends the log at a marked
  invalid place: the next entry over the cut body's cells) is caught on `log-full-select --cut 2 --res 1`.
- **A marked place whose entry is valid counts**: its body completed far enough to pass its CRC, which the cut of an
  entry's body can only give when the body is complete (R-commit's rule for entries, as before).
- **A cut in the mark's program**: the mark reads 00H, or set in part (not FFH): the place is taken and skipped,
  its body cells untouched, at the cost of one place; or it reads FFH (weak cells): the place is blank, and the next
  entry programs 00H over the mark's weak cells again (the one value a byte may take twice, as the signature's
  cancel) and its body into cells untouched since the slot's erase. Both safe. Test: `S6 TWICE`; plant
  `entry-without-mark` (the entry in one program) is caught on `log-full-select --cut 1 --res 0`.
- **The capacity**: 1 016 places; each cut entry can cost one (a mark without its body); a full log makes the record
  as before.
- **The power-fail save**: an entry is two programs now. The deadline rule is on the *start* of an operation (`S8
  PF-DEADLINE`: nothing started after 30 ms from the hold); an operation started before it may end after it. ISSI
  typical: the power-fail save's last write ends 21.9 ms after the edge (21.5 with one program). At the Micron
  maxima (5 ms a program) the first window's compare takes about 11 ms, its mark ends at 16 ms and its body at
  21.0 ms; **two windows with changes no longer fit 30 ms**: the second window's compare ends about 32 ms after the
  edge, so its mark is not started and its change is lost (with one program per entry it started at about 26 ms
  and ended at 31.06 ms: the rule held then, on the start). `pf-gone-entry --part micron-max` shows it (S1 LOST:
  card 0's store); on the ISSI part (typical) it passes. **Accepted** [D: a rare case in
  which one of two last changes cannot be persisted is fine, the stored state ends consistent; no overlap of the
  second compare]: "Rare cases decided" below; the judge's `MARK_PF_SAVED` states it. A body refused by the deadline after
  its mark leaves the place taken (one place).
- Cost: no log capacity (the byte was padding and stays inside the CRC as 00H); one program more per entry (ISSI
  about 0.01 ms, Micron 0.03 ms typical / 5 ms maximum). `mkflash.py`'s image is unchanged (its logs are empty).

**Wear and time per record** against an earlier form of the program that read its whole slot before a record (on the
board: a suspect erase about 100 ms, a data page 0.78 ms, the old slot's erase about 100 ms): there a record read its
whole slot (about 36 ms at the block's speed), the first record of a power-on erased the suspect slot first (about 100
ms), then 128 pages (about 100 ms) and the header; the old slot's erase ran on behind the job. Now: the cancel (one short program), 128 pages, the header;
then the old slot's erase and its signing, waited for in the job. **The record commits about 136 ms sooner (the first
of a power-on) or 36 ms sooner (the others); the job ends about 100 ms after the commit**, where the next flash
operation waited for that erase before. **Erases per record: exactly one** (before: one, and one more for the first
record of every power-on); the 1.5 million records of "Wear" stand. Programs per record: 131 (129 before).
**The power-fail save's blocking window**: an edge during the old slot's erase waits for it, as before (the save's
first operation waits for WIP); the signing is not started after the edge, so the slot stays unsigned and the next
boot repairs it (one slot: 0.15–3 s). The edge during a suspect erase (seen once: 150 ms, an erase started in the
filter's last millisecond) is gone: a record's only erase comes behind its commit. A record at power-fail
(`T_PF_RECORD`) has no erase and no read in it now: 677 ms at the Micron maxima plus one short program, under 700 ms.

**Residual risk** [O]: neither data sheet says what a cut program or erase leaves beyond "data corruption may result"
(`hdl/boot/README.md` 2). Every outcome above is old or new under the assumption that the damage stays in the page or
sector addressed.

**Rare cases decided** (each a decision of its own, against the straight design; a new one is added here only as such):

| Case | Decision |
|---|---|
| a configuration of the FPGA in the middle of an erase | counts as a power cut |
| a header or entry cut so late that it reads valid at one boot and invalid at a later one | accepted: the older state comes back |
| a record that read back correctly and later fails its data CRC | accepted: its id is repaired to its default |
| a cut during the directory's erase or program (the loader) | accepted: every fixed image is sent again |
| a set of fixed images broken off between two images (the loader) | accepted: each image whole, old or new; no set commit; the host script warns and offers to resend the rest |
| a card switch to a card whose record fails its data CRC with no older copy | does not arise at a switch any more (all cards loaded at power-on); at power-on: R-counted, then the repair |
| a slot that reads blank in its header but holds bits of a cut record, and the tries | **the clean-erase signature** ("A clean slot" above): a record goes only into a clean slot, the boot erases and signs every other one; a page or header failing its read back fails the slot (no restart); three failed slots: the failure state |
| a failure in the boot's writes: the slots' repair (an erase past 3 s, a cancel or signing failing its read back) or the ids' repair (a record failing three slots) | the boot goes on with the images loaded, before "loaded" [D]. The slots' repair ignores its failures: every erase is waited for by its signing, so an erase past 3 s fails its signing and the slot stays unsigned, garbage for the next boot's repair; no failure state. **Only the ids' repair can enter the failure state** (`write_record`'s three slots, as every record) |
| a power-off within the quiet time and the save | accepted: the change is lost, the stored state is one moment; the power-fail input shortens the window |
| at the Micron maxima, a power-fail edge with changes in both windows | accepted: the second window's (the card's) last change is not saved: the first window's entry ends 21.0 ms after the edge (its compare about 11 ms, the mark and the body 5 ms each), the second window's compare ends after the 30 ms deadline, so its entry is not started; every stored record and entry consistent, the card one moment older. ISSI typical: both saved, the last write ends 21.88 ms after the edge. The judge: `pf-gone-entry --part micron-max` passes by `MARK_PF_SAVED` (the card's mark waived only at the Micron maxima and only when no operation of the save went into a slot but the tone RAM's; every other statement in force); plant `pf-card-lost` (the card's window skipped) caught by `S1 LOST` on the ISSI part |
| no clean slot left when a record is due (every clean slot used up: signings that failed or were cut, slots that read clean at the boot and not at the save) | **may rarely**: the save erases and signs a slot that is not counted on the spot (`fw/flash/store.c` `next_clean`, second pass) and puts the record into it; the record waits 0.15–3 s for the erase (the budget). The order of the valid headers holds: the record still goes only into a slot signed before it. Under the power-fail save the erase is refused (`pf_block`): the record is not made, the change stays pending. Kept and written down |
| a power-fail edge during the boot's writes (the format, the repairs) | the main CPU held; **the boot waits while the input is low**: no write (and no WREN) starts, its READs go on; the write under way completes or is cut, a cut is a row of this table and the next power-on repairs; the input high again: the boot goes on ("Low at power-on"; `pf_block` in the boot, `S8 PF-BOOT`) |

##### The core and its size [D: NEORV32, RV32IC, gcc, 12 KiB]
**Measured** [M] (`hdl/flash_cpu/README.md` 5):
- **The program** (`fw/flash`, the start of the real program: the format's routines, the load, the save loop, every
  command, the power-fail save; gcc 14.2 and clang 19.1 `-Os`, no libc; `hdl/flash_cpu/reports/sizes.txt`):
  RV32IC **7 970 bytes of code** (gcc) / 9 632 (clang), 1.2 KiB of data (the slot table, the per-id state, a page),
  a stack of 448 / 352 bytes: **9.6 / 11.1 KiB in all, 6 RAMB18** (the RAM comes in 4 KiB banks, see below); RV32I
  11 180 / 12 852 bytes of code, 8 RAMB18; RV32E / RV32EC within 1 % of RV32I / RV32IC (a smaller stack, a slightly larger code). The labels live in
  the HyperRAM (138000, proposed). Proposed: **12 KiB of program RAM (6 RAMB18), RV32IC**, room for the complete program.
- **The speed** (the program's own loops in a cycle bench with the real SPI master `boot_spi` and the HyperRAM's
  timing of 6.3 / 7.8; `hdl/flash_cpu/reports/cycles.txt`): one byte from the SPI data register into the HyperRAM
  **52–56 clocks** (the SPI's own 33 and the core's turn-around), a record's byte into working copy and shadow 54–64,
  one 16-bit word of the compare **36.5–42** on an idle bus and 48 with the PCM's worst case beside it (the PCM then
  sets the pace), a valid log entry's work beside its 32 bytes 570–960 clocks, for NEORV32 and PicoRV32 alike. So
  **the 65 records load in 1.2–1.4 s**, and with every log full **the slot store in 2.7–3.2 s** (bound 3.5 s); **a
  32 KiB compare takes 6–8 ms** (bound 25 ms). Neither the 32-bit SPI read register nor a DMA is needed; the first
  step if the store's worst case must get shorter is a read of the SPI data register that waits while the byte runs
  (no poll: about 20 clocks a byte less).
- **The complete program** [M: the program on the host] (`fw/flash`, judged on the host: `fw/flash/README.md`): gcc RV32IC **8 092 bytes of code**, 1.2 KiB of data, a stack
  of 480 bytes: **9 965 bytes in all** (limit 11 264, 6 RAMB18; `hdl/flash_cpu/reports/sizes.txt`). **The boot's
  worst case** (every one of the 65 logs full, `fcpu-judge --scenario boot-full-logs`): 4 688 860 bytes read, of them
  66 040 valid entries; with the clocks measured above (gcc RV32IC, the PCM beside it: a 54.8, a2 56.0, c 768.8) **the slot
  store 2.91 s** (bound 3.5 s) and the fixed images 0.24 s, **3.16 s** to "loaded". **The save times** (the host's
  clocks per access; every scenario uncut on the ISSI part at its typical times / the Micron part at its maxima):
  an entry from its first program to its read back 0.22 / 5.0 ms; a record 58 / 677 ms (no restart; before it the
  look at the slot's log area, about 17 ms); a save from its
  snapshot to the read back up to 147 ms / 3.0 s (an entry behind the erase of a record's old slot, which runs on);
  the longest wait of a command for the running job 76 ms / **1.39 s** (a record behind such an erase: more than
  "R-queue" above); the longest gap between two counter reads **9.36 ms** (bound 10 ms,
  "Quiet" above); the power-fail save from the edge to its last write's end: an entry 3.7–7.5 / 8.5–17 ms; a record
  (before `T_PF_RECORD`) was cut at the deadline (30 ms; the last page ended 30.1 / 34.4 ms after the edge), so with
  these parts **the power-fail save keeps entries, not records** (now by its rule, "The power-fail input" 2), and
  an edge while an erase runs costs the save its deadline (best effort).
- **After the RTL's findings** [M: the program on the host]: the host model's
  HyperRAM read was 2.3 times too fast (21 clocks; now 60, the block's compare with the boot block's port), and the program
  got the look in its long loops and the erase before reuse. The host's figures, ISSI typical, every scenario uncut,
  old -> new: the longest gap between two counter reads 9.36 -> **2.86 ms** (the old program at the new cost:
  16.4 ms; bound 10 ms); the input's longest unlooked stretch after "loaded" (new) **2.84 ms** (bound 9 ms), in the
  boot 3.98 -> **2.84 ms** (bound 5 ms); the power-fail save from the edge to its last write's end 9.72 ->
  **21.46 ms** (the compare at its real speed; deadline 30 ms, holds); a record without a restart 96.5 -> 99.7 ms
  (plus 32 KiB read before it); a save from its snapshot to the read back: entry 147 -> 144 ms, record 211 ->
  **807 ms** (micron-patch-write: the suspect slot's erase first); the longest command wait 76 -> **220 ms** (behind
  a first record's erase); the boot's bytes read at most 4.70 -> 6.84 MB (a format: 65 records, each reading its
  whole slot first). **The RTL and the board outrank these**: the slot store with every log full 2.70 s (RTL; plus
  the power-on's read of one slot, about 36 ms: bound 3.5 s holds), 1.72 s on the board with one log entry; a FLUSH's
  record 136 ms (RTL); a data page 0.78 ms on the board against the model's 0.45 ms, the flash's page program time
  (the model: ISSI's typical 0.2 ms), not the HyperRAM (64 reads, about 0.04 ms). `T_PF_RECORD` (700 ms, the Micron
  record at its maxima 677 ms): about 695 ms with the slot read at the block's speed, a record into a suspect slot
  one erase more; with the 30 ms deadline no record is ever started at power-fail [O: the constant with the measured
  hold-up]. The compare of 7.3 (10.0 ms, the block) stands: the host now models it.
- **The clean-erase signature** [M: the program on the host]: the figures above
  that name the suspect slot or the slot read are those of the earlier program that read its slot before a record. Every scenario uncut on the host (86, 0 failed), ISSI typical / Micron maxima: a record (its first page to its
  header's read back) 99.7 / 680.2 ms, a save from its snapshot to the record's read back 112.6 / 707.1 ms, an entry
  0.22 / 5.0 ms; **the longest command wait 226 ms / 3.71 s** (a command behind a record whose job now waits for its
  old slot's erase and signing; before, 220 ms / 1.39 s: the erase ran on and only the next flash operation waited);
  the counter gap 2.84 ms, the input unlooked 2.84 ms running and 2.87 ms in the boot; the power-fail save to its
  last write's end 21.46 / 31.06 ms (an entry started inside the deadline); the boot's bytes read at most 4.69 MB
  (6.84 before: no slot read in front of the format's records). The format of a blank flash on the host: 80 slots
  cancelled, erased and signed, 65 records, 8 610 programs and 80 erases, 16.2 s (ISSI typical). gcc RV32IC 8 784
  bytes of code, **10 705 in all** (limit 11 264), stack 512 bytes (static). The quick set 2 526 cases and the long
  build's 401, 0 failed (17 min, the VM).
- **SERV** is out (computed: about 450 clocks a byte, QERV about 110, against 81).
- **The core**: NEORV32 (VHDL, the GHDL flow as it is) and PicoRV32 (Verilog: its benches converted our VHDL side with
  `ghdl --synth --out=verilog` for iverilog) both meet every speed bound. **Out of context on the XC7S25 at
  98.304 MHz** (RV32IC, placed and routed; `hdl/flash_cpu/README.md` 5.3): the core alone NEORV32 1 038 LUT / 658 FF,
  WNS +1.69 ns, PicoRV32 1 074 / 475, +0.46 ns; **with the 12 KiB program RAM and the bus stub NEORV32 1 107 LUT /
  713 FF / 3 RAMB36, +2.06 ns; PicoRV32 1 160 / 546 / 3 RAMB36, +0.46 ns**; no DSP. Both register files in LUT RAM
  (NEORV32's by a `RAM_STYLE` constraint of ours: by default Vivado gives it a RAMB36). **The program RAM** is
  built in banks of 1K x 32, one RAMB36 each: two ports that both read need the true dual-port mode, where a RAMB18
  is at most 18 bits wide, so a 10 KiB RAM costs the same 6 RAMB18 as 12 KiB; **12 KiB it is**. The whole block
  `flash_cpu` (below) is measured since: 1 836 LUT / 1 350 FF.
- **Decided** [D, on the measurement above]: **NEORV32, RV32IC, gcc, 12 KiB**: the same RAM as PicoRV32, 53 LUT
  fewer, a timing margin of 2 ns against 0.46 ns, VHDL like the rest of the design (no Verilog conversion in every
  bench), a maintained project with recent tags against PicoRV32's archived tag of 2019 (which lacks two fixes
  after it); PicoRV32's 167 FF fewer do not count where LUTs bind. **PicoRV32's sources removed** [D] (its submodule,
  wrapper, bare top and bench); its measured figures stay in `hdl/flash_cpu/reports/`.
- **The block `flash_cpu`** [M] (`hdl/flash_cpu/README.md` 6, 7): the
  core with the hardware of the register map (the gate, the CRC unit, the channel, the HyperRAM client, the counters,
  the filter), its ports those of the boot block's `fc_*` group. **On the block, with the real CRC unit** (the cycle bench
  in the block; the HyperRAM stand-in with the boot block's measured times, a two-word read as two single reads): a byte
  into the HyperRAM 54.8 clocks, into two sinks 60.0, a 16-bit word of the compare 60.0 (the measurement above: 48; the two single
  reads), **the load's log loop 2 251 clocks an entry** (32 bytes, the CRC, the work; the PCM beside it). So **the
  slot store with every log full 2.81 s** (the host's count: records and entries), **3.08 s** counting every one of its
  4 688 860 bytes (bound 3.5 s), with the fixed images 3.05–3.32 s to "loaded"; **a 32 KiB compare 10.0 ms** (bound
  25 ms). **The stack, by watching every store on the running block: 308 bytes** at most in the runs made (the
  format's first record), within the static 480 and the 768 reserved. The program run on the block: two partial
  power-ons (the fixed images, the headers and the first records; the format's first record) judged by `fcpu-ref`,
  PASS, in the check. **The whole power-ons** [M] ran on a compute host, 2–13 hours of GHDL each, on the
  program before the look every 4 KiB was added:
  - **"Loaded"** after **1.29 s** on the formatted store, **2.70 s** with every log full (bound 3.5 s; the host model
    gave 3.16 s), and **7.71 s** on a blank store (the format);
  - **an entry's FLUSH 14.9 ms**, **a record's FLUSH 136 ms** (flash model: page program 200 µs, sector erase 2 ms);
  - **the stack at most 420 bytes** (a record) of the 768 reserved;
  - the hold released within 2 ms after "loaded" in every run;
  - boot, the format, record, and four cuts PASS against `fcpu-ref`: one before a record's header, three inside the
    old slot's erase, one of which left garbage for the power-on's clean-up. The commands pass every check but one.
  - **The longest gap between two reads of one write counter: 8.47 ms in a record, but 14.67 ms in an entry**
    (bound 10 ms, "Quiet" in 7.4.1). The window that is not saved went unread through the 32 KiB harbour copy and the
    32 KiB compare. The host model had hidden it: its HyperRAM reads were too cheap, and it dropped gaps with time
    jumps. **Fixed in the program** (the look every 4 KiB; host 2.86 ms). The RTL rerun on the new program is
    proposed.
  **Out of context** (placed and routed at 98.304 MHz): **1 836 LUT (152 LUT RAM) / 1 350 FF / 3
  RAMB36, WNS +1.939 ns** (the first run, 3 749 / 3 410, had the page buffer in flip-flops: fixed, and
  `tools/rfcheck.py --block` now fails a run whose buffer is not LUT RAM or whose block grows past 1 930 / 1 420).

##### How it is checked
- **The judge of the format and the rules:** a model of 7.4.1 / 7.4.2 and its judge ("every image is one moment of its
  history"; R-commit: no valid header over data that fail their CRC), every scenario cut at every flash step. An
  earlier C model of the flash (both parts' times and the cut residues: a cut program leaves only programmed bits, a
  cut erase 0–5 patterns) was the starting point (`fw/flash/README.md`, "The judge"); the model stays the judge and is
  not the program: **the flash CPU's program is written from this text**, not copied from the
  model.
  **No second model of the process** [D]: the flash CPU's program is C and runs on the host itself, so nothing
  stands in for it. The judge is the flash
  model, a reference reader of the format that shares no source with the program, and the outside view (the
  stores' history, the channel, the flash's bytes), each statement shown to fail on a planted fault
  (`fw/flash/README.md`, "The judge"). **What the simulation is for** [D]: the rules and the
  races, not volume. Every step of every save, command and switch is cut; the long scenarios (the format, a full
  log) are thinned where the steps are the same state for the judge; random runs carry up to three cuts in a row
  (a cut during the recovery from a cut). No exhaustive run: more runs of the model's residues do not test them
  (neither data sheet says what a cut leaves); the real part does (next).
- **The power-cut campaign on the board** [D]: the instrument running, edits sent
  over MIDI (patch selections for entries, patch writes for records), **the module's supply cut at a random time**
  by the host, and **the flash read back over JTAG** (independent of our design) and judged by the reference
  reader. Two readbacks: *the raw residue*, powered on with the power-fail input held low (no boot write: "The
  power-fail input"), classified against the model's residue classes (a class the model lacks is added and the
  simulation run again); *the recovered state* after a normal power-on (old or new, 65 records, the rest blank).
  The cut must take the flash's supply away: a reset or a configuration of the FPGA is no cut for the flash, which
  ends a program or erase it has accepted by itself. Hundreds of cuts, not thousands (a power cycle and a readback
  each); a program of 0.2 ms is hit by chance, an erase easily. **The cuts are aimed** [a cut uniform over 2.5 s behind the edit falls inside an entry's write in 0.009 % of the cuts, as nothing is written before T_QUIET]: a timing model of one save from the edit's last NV store in the debug stream (2 s quiet, the snapshot and the compare about 10 ms each, then the entry's program or the record's log read, pages, header and the old slot's erase with the host program's times and the ISSI data sheet's), a calibration series that steps the cut to find the save's real start, then cuts aimed at each write step, every cut placed afterwards on the board's clock and by its residue (`hdl/vhla_synth/tools/s5cut.py`). **The bench: a Raspberry Pi 3 Model B+** [D]
  switches the board's 5 V through a high-side switch (a P-channel MOSFET with an NPN driver on one GPIO; ground is
  never switched), drives J2-18 through about 1 kΩ (open drain: low, or an input with no bias), sends the edits and
  records the debug stream (the MIDI adapter and the debug stream's adapter on its USB: inside the VM the stream lost
  blocks). The VM keeps the JTAG cable and the readback, and **leads**: one persistent ssh connection to the Pi,
  every measured interval (an edit to the cut, J2-18 low to the cut) one command the Pi runs alone, so the link's
  latency enters none; the Pi switches the board off when the link breaks (`hdl/vhla_synth/tools/s5cutpi.py` on the Pi, `tools/s5cut.py` on the VM, `make check-s5cut` both against fakes). The debug
  adapter's 5 V wire comes off J9-3 (the switch feeds that pin). **The first steps, by hand, before any
  automation:** the Pi's GPIO library and the pins' boot state checked on the Pi (the switch's pin an input with its
  pull-down while the Pi boots: the board off); the switch on a dummy load (no overshoot, off through a reboot of the
  Pi); **no back-feed with the 5 V off** through the JTAG cable and the two adapters (the rail's residual voltage, DONE,
  the LEDs; series resistors where one feeds); the rail's fall with the switch off; the switch-on with the board and
  a whole debug stream on the Pi. **A second series: the hold-up** — the Pi as a scripted supervisor: an edit pending
  (under T_QUIET), J2-18 low and the power off T ms later (0, 2, 5, 10, 20, 30, 50 ms); per T which window the save
  kept (an entry, both windows): the table for the carrier's capacitor (the hold-up above). Timing: the GPIO-to-GPIO
  gap is taken by a spin on the Pi and logged around every write (expected under 0.1 ms at real-time priority [O:
  measured in the first steps]; late steps counted and repeated); an edit's wire time is known to 1–2 ms (the USB
  adapter), checked against the board's own MRX record in the stream. **A Manson HCS-3202** (a
  programmable bench supply with a USB serial port; its commands unverified [O: `SOUT` 0 = on, 1 = off, from memory])
  stays for a later, smaller series: a slowly sagging supply stepped through the voltage supervisor's 4.38 V and the
  module's lowest input voltage. A USB hub's port power is not used (few hubs really switch it).
- **The program on the host:** the same C sources built for the host against the flash model, cut at every step, with
  a stand-in for the counters and the channel: cheap, before any RTL. Two sets [D] (`docs/checks.md`):
  **the quick set** (`make check-flash-fw-cuts-quick`, every scenario thinned, about 2 100 cases in 12 min on the VM:
  level 2, at every merge) and **the merge set** (`make check-flash-fw-cuts`, every step of every save, command and
  switch cut, about 21 600 cases in 1.5 h with 8 processes on the compute host) with the random runs
  (`make check-flash-fw-random`, 50 000 seeds of up to three cuts) on the compute host on demand (level 3).
- **The RTL:** the core with the program in a GHDL bench against the flash model with the write commands
  (`hdl/flash_cpu/tb/fcpu_flash.vhd`, both parts' maxima as generics), the HyperRAM model, the channel driven by a
  boot ROM build; then joined in the full design; on the board: a patch selection kept across a power cycle, a record cut by
  a power cut, a card switch through the loader, the power-fail input.
- **The stock firmware's behaviour does not change** (the A/B and `board-gate` judge it): the flash CPU uses the
  HyperRAM at the lowest priority (7.8). **What the main CPU can see of it** [D: accepted]: a
  transaction in progress cannot be interrupted, so while the flash CPU works (a snapshot and a compare, about
  15 ms, 2 s behind an edit; the boot's load falls in boot mode) a HyperRAM access of the main CPU can take up to
  63 clocks, **three wait states in some alignments, against 49 / two with the flash CPU idle** (7.8's table,
  measured 2026-12-03 with the third client): one state of 167 ns more on that bus cycle. With the flash CPU idle,
  which is all the time the instrument only plays, the figures are today's. Not taken: a flash CPU that starts a
  transaction only when no main CPU access can arrive (logic in the bus path for 167 ns).

##### Considered and not taken
- **The patched firmware syncs after every write** (a design that was partly built: the flash path in hardware, the
  boot ROM's load in 78K/3): every writer W1–W12 hooked in Roland's code, a blocking sync, the MIDI receive ring
  overflowing during a record, the stock firmware never saving. The flash CPU instead: no patch for the saves, the
  stock firmware saves, nothing blocks.
- **A writer in the FPGA** (`nvwriter`): the same save rules as a
  state machine; it worked and passed its power-cut bench, but took 4 350 LUT against 200–450. The flash CPU does its
  work as a program.
- **One RISC-V CPU for the whole instrument**, the firmware rewritten in C with the flash handled natively: the
  clean way to have no second CPU, and not this project's scope, which is the stock firmware running unchanged. The
  flash CPU's size (1 836 LUT, 13 % of the part, about a fifth of the design: 6.0.3) is the price of that and is
  accepted [D].
- **A shared delta log** at 2C0000 with a turnover: replaced by a log in every record's slot.
- **Deltas of several entries per save**: a cut between them leaves half a change; the one-entry rule
  instead.
- **The flash CPU on MIDI** (a tap on MIDI IN for our SysEx): one channel to the main CPU instead.
- **A separate 16-byte cancel field** beside the clean-erase signature: FFH in a clean slot,
  00H once opened, so that no byte is programmed twice but after a cut cancel. Not taken [D]:
  the signature's own 16 bytes are cancelled to 00H (only 1s to 0s), which keeps the cut-erase argument at no cost.
- **Skipping a log place at every power-on** instead of the taken mark: the load would have to read
  every log to its end (2.7–3.2 s at every power-on).
- **Loading a card at its switch**: every card
 at power-on instead, so no switch moves data.
- **An INTE2 handler beside Roland's code**, **a DMA** (can come later without a change of the format).

#### 7.4.3 User interface: as the original [D]
**Buttons, an LCD and hardware MIDI, nothing else.** The FPGA drives real parts where IC28 did (the pin count and the
connector question: 6.0.4 (c)):

| Part | Pins | Note |
|---|---|---|
| LCD, HD44780 type, 2 × 40 | 10: RS, E, D0–D7; R/W tied to ground at the module | [D]: the original interface, no 4-bit stage. A 5 V module takes the FPGA's 3.3 V levels: VIH1 min 2.2 V at VCC 4.5–5.5 V (Hitachi's HD44780U data sheet, DC characteristics), and with R/W at ground it never drives a pin. The firmware's init is the 8-bit sequence 38 38 38 38 08 01 06 (`docs/hardware.md`, memory map) |
| key matrix | 8: S0–S4 out; load, clock out and data in of a 74HC165 that takes R0–R7 [D] | the low five bits of the byte written to F93F on S0–S4 (the firmware also walks its 0 through bits 5–7, which the board does not have), R0–R7 read back at F93F through the shift register. 36 keys, each with a diode (anode on the return line), pull-ups on the return lines; **the table: `docs/firmware.md`, "The key matrix"** |
| LEDs MIDI / MONO / CHASE | 3 | P0.0–P0.2 |
| MIDI IN / OUT | 2 | RxD behind an opto-coupler, TxD to a driver; THRU a buffered copy of IN on the carrier (6.0.4 (c)) |
| audio | 3 + 1 (+ 1) | I2S, XSMT; a master clock only if the S/PDIF transmitter on the carrier needs one (7.5) |
| reset | 1 | 6.0.4 (c) |

**The panel block** (inside `d550_ga`, 7.7; what the firmware requires of it: `docs/firmware.md`, "What the firmware
requires of the panel port, the LEDs and the LCD send", rows K1–K6, D1, L3–L7):
- *Scan latch:* a write of F93F latches eight bits; the outputs S0–S4 follow bits 0–4, a 0 drives the line low. It
  keeps its value between writes (the firmware leaves FEH there between two scans).
- *Read:* **the return lines come through a 74HC165 on the carrier** ([D]; pull-ups to 3.3 V on its
  inputs, with no key a line reads 1). **One read per write of F93F, at a fixed delay** ([D]): the write
  starts a counter; after the settling time `T_SETTLE` = 4 µs (generic, in system clocks) the block gives one load
  pulse and eight shift clocks at 8.192 MHz (÷ 12; 1.1 µs) and puts the byte into a register. As built (`hdl/d550`, `d550_keys`):
  `T_SETTLE` = 394 clocks (4.008 µs), the lines are latched at 4.13 µs, the byte is complete 5.05 µs after the
  write and the pins are idle at 5.11 µs. Carrier wiring: R0 → A … R7 → H, SER at 3.3 V, CLK INH at ground; R7 is
  on QH after the load, the part shifts on the rising clock, and the FPGA samples on the edge that raises the
  clock. **Margin of the 8.192 MHz shift clock with an HC part at 3.3 V: 26 ns at 25 °C, 3 ns at 85 °C** (figures
  interpolated from the HC family, [O]: no data sheet of the part at 3.3 V read): use ÷ 16 (the divider is a generic of
  `d550_ga`, but `d550_wrap` does not pass it on: a change of `hdl/d550` with the carrier) or a 74LV165A on the
  carrier. As built the shift clock is 8.192 MHz; a 74HC165 at 3.3 V on the proposed pins (6.0.4 (c)) reads
  the keys pressed by hand at room temperature (no gate presses a key). A read of F93F returns that register, no inversion. Between reads the load and clock
  pins are still: no free-running clock on the carrier beside the audio parts, and the sample instant is the same
  in every scan and in simulation. The firmware reads 7.3 µs after it has written the scan line (`key_scan`: one
  MULU between the write and the read; the chip test waits longer), 2.3 µs after the register is complete; the
  lines must have settled within `T_SETTLE` (the original's 15 kΩ pull-ups give about 1.5 µs; smaller pull-ups on
  the carrier give more margin). A write during a running read starts the wait again (the running sequence finishes its pins, its byte is discarded, and a read in between returns the last byte taken); a read of F93F without a write
  before it returns the last byte (the firmware never does that: `docs/firmware.md`, "The key matrix"; after reset
  the register is FFH). With switches and diodes as on the original panel nothing else is needed. ([O]: the
  original reads the pins directly; the firmware cannot tell.)
- *No debounce in the firmware:* it takes one change per pass of its main loop (7.8–12.8 ms at rest) and acts on the
  first sample. **The clone has no filter** ([O]: nothing in 4.1 or in the firmware points to one on the original,
  and the instrument works with its switches; a filter must not delay a key by more than a few ms nor hide a second
  key, so if a panel with long-bouncing switches ever needs one, it is a per-line filter of a few ms in `pads`).
- *LEDs:* P0.0 CHASE, P0.1 MONO, P0.2 MIDI MESSAGE, high = on; plain levels (the firmware reads P0.0 and P0.1 back
  as flags: they are the CPU's port latches, not the panel block's). The MIDI MESSAGE LED's pin alone is XORed with
  a 5.9 Hz blink while the flash CPU's failure state is set (7.4.2, "Tries"); else it is P0.2. Built in
  `vhla_synth_core` (bit 23 of a free-running counter; the joined bench checks the XOR with P0.2 high).
- *LCD:* after power-on the firmware sends only "Set DDRAM address" and characters, in buffers of 2, 3, 4, 5, 7
  and 41 bytes; at power-on eight one-byte buffers 125 µs apart (the sixth is Clear display, with 12.5 ms
  behind it) and one of 17 bytes. The block sends the buffer from F840 to the last address written, first byte as
  instruction, the rest as data, and reports the end (F9BF bit 2 and INT2); with a one-byte buffer it is done
  within 125 µs (23 + 62.5 µs, 7.7). Characters used: 20H–7EH, FFH (a full block: the test mode's "all dots"), 00H
  and 01H (two glyphs the firmware loads): the module needs the HD44780's standard ROM (A00).
- *The instrument's test mode* exercises exactly this block: the panel test names every key (so a wrong matrix
  place shows at once), turns the three LEDs over, and blanks / fills the LCD.

The planned J9 UART (`dbg_if`) is not built. During tests, the full design's
transmit-only debug stream on J9-5 (6.0.4 (c)) carries the design's own writes to the sound chips, the tone RAM, the LCD and P0,
the MIDI bytes and the chain's CRC32s (`hdl/vhla_synth/README.md` 6); it reads, never drives, and it is never needed to
start or to operate the unit.

| Function | Stand-alone | During tests (the full design's debug stream) |
|---|---|---|
| images | loaded by the flash CPU from the SPI flash; replaced through the loader over MIDI or with Vivado (7.4.1) | the same |
| tone RAM, card | the flash CPU saves them into the flash (7.4.2) | also every write logged |
| LCD 2 × 40 | HD44780 module on pins | also every byte logged |
| LEDs P0.0–P0.2, keys (F93F) | pins | P0's changes logged |
| battery values AN1 / AN2 | 99H each, constants on the converter's inputs (3.4, 7.3.2) | the same |
| MIDI | RxD / TxD pins, opto-coupler outside | also both directions logged |
| debug | LEDs D14 / C14 | the records of `hdl/vhla_synth/README.md` 6.2 |

### 7.5 Audio output [D; the filter is decision (b)]
The sound chips stay at 32 kHz and bit-exact up to the DAC words; everything here comes after them. `audio_out` takes
`dac_lower` / `dac_upper` (20 bits signed) on their strobes (7.3.2) and drives the I2S pins and XSMT. **S/PDIF is made outside the FPGA** ([D]: a
transmitter part on the carrier takes the I2S lines; no S/PDIF encoder in `audio_out`).

**Pitch and MIDI need nothing more than 7.1:** with the on-board oscillator the system clock is 10.7 ppm from nominal
(0.019 cent: 6.0.4 (a)); the CPU's 12 MHz and with it the 31 250 baud are exact relative to it. The oscillator's own
tolerance is the larger term.

**Output: I2S, 48 kHz by default, to a DAC (PCM5102) and to an S/PDIF transmitter on the carrier.** The carrier as drawn
(`hw/carrier`) has the DAC only; the I2S lines for a transmitter are there, the part is not.

| Mode | Rate | From the system clock (98.304 MHz) | Content |
|---|---|---|---|
| **default** | **48 kHz** | I2S bit clock 3.072 MHz = ÷ 32, master clock 12.288 MHz = ÷ 8 (if the transmitter needs one) | high pass + 3 : 2 interpolator |
| **raw** | 32 kHz | I2S bit clock 2.048 MHz = ÷ 48, master clock 8.192 MHz = ÷ 12 (256 fs, if needed) | the DAC words as they are, no filter |

- **96 kHz is not built** ([D]: no content above 16 kHz to keep). **The mode is a setting** read from
  the flash at boot (7.4, register FC09; [D]), not a pin.
- **Both rates divide exactly from the system clock** (48 kHz = ÷ 2048), so the converter is synchronous: a fixed
  rational ratio, no drift, no asynchronous resampler. 44.1 kHz is left out (ratio 441 : 320, no exact clock).
- **Raw mode** is the verification path and the purist's output: 32 kHz is a standard consumer S/PDIF rate and the
  20-bit words fit the 24-bit frame, so an audio interface records exactly the reverb core's `dac_lower` /
  `dac_upper`, which are also fields of the reference's per-step dump (`REVERB_DUMP`, `model/emu/mb87126_step.h`).
  Some interfaces and DAWs handle 32 kHz badly: hence 48 kHz as the default.
- **20 Hz high pass, digital, first order** (as the emulator's, `--no-output-hp` to leave it out; the original's
  coupling, measured 19.65 / 20.05 Hz in the A/B comparison: `docs/hardware.md`, "Analog output chain"): the DAC and
  the S/PDIF transmitter are DC-coupled. As built (`hdl/audio_out`): the pole 1 − 1/256 (19.93 Hz), one shift and no multiplier, state 21 + 12 bits, the
  product rounded away from zero (no limit cycle: a constant input gives exactly 0 after about 100 ms). Before the
  interpolator.
- **Interpolator:** polyphase FIR, 3 up / 2 down, both channels through one multiplier, the
  coefficients in a small ROM (6.0.2). Its prototype low pass, and whether UPPER keeps the original's half-sample
  offset, are decided (6.0.4 (b), [D]: the measured response; the offset kept, switched off by FC09
  bit 1). **The target** ([D]: refitted to the A/B comparison; `hdl/audio_out/README.md` 4.2): the response of the set before it less the A/B's measured difference clone less D-550 (6.0.4 (b); the mean of
  both sides), so that the clone equals the instrument up to one gain, up to 15.9 kHz; the whole set scaled by
  −1.45 dB so that the highest total gain stays at −0.1 dB or below (no full-scale sine saturates; the output is
  1.45 dB quieter than before, its absolute level is the DAC board's). Above 15.9 kHz the response is set by the
  anti-image stop band from about 17.5 kHz ([O]: nothing of the original is measured there). **As built**
  ([D]: the structure; the words refitted to the target): 287 taps, 48 per phase,
  288 × 18 coefficients, 48 products per channel and output word; every measured 250 Hz bin within ±0.04 dB of the
  target to 11 kHz, ±0.09 dB to 14 kHz, ±0.19 dB to 15.4 kHz, −0.6 dB at 15.6 / 15.9 kHz; **stop band 67.7 dB at
  17.5–32 kHz (these images land at 16–24 kHz of the output) and 90.85 dB from 32 kHz (these alias into the audible
  band)**, required 60 / 90 dB, not 100 dB throughout: that would need about 100 taps per phase, and 18-bit
  coefficients end near −95 dB. Latency 797 µs. The offset cannot be kept in raw mode. Its direction: for the same word stream on both inputs UPPER
  comes out 15.625 µs later than LOWER, as on the original's sample-and-holds; for one sound on both outputs the
  chips already put LOWER a frame behind UPPER (5), so the net effect is UPPER 15.6 µs ahead.
- **Formats:** I2S standard format (the PCM5102's FMT pin low: MSB first, one bit clock after the LRCK edge), the word
  in the top bits of a 32-bit slot. L = LOWER, R = UPPER. **XSMT** is low from configuration until the boot
  has ended (7.4), then high; it is not reset by `rst`, so the `rst` pulse after the boot does not toggle the
  DAC's soft mute. As built it rises at the pin two clocks behind the boot's end, before the done's `rst` pulse,
  during which `audio_out` holds BCK, LRCK and DOUT low for one frame with the DAC already unmuted [D: heard with a PCM5102 board: no click; it stays as built] (`hdl/vhla_synth/PARTS.md` 6, 8). The mode bits (raw,
  no offset) are taken while `rst` is high: FC09 must be written before "done" and hold through the `rst` pulse that
  follows (7.1). `audio_out` leaves `rst` in the first clock of the reverb's step 00 of frame 0; the reverb leaves its
  own `rst_snd` one clock earlier (7.1 step 2), so the reverb's frame k is `audio_out`'s frame k, and the DAC strobes
  come in clocks 74 (LOWER) and 1 610 (UPPER) of each frame (`sync_err` flags a DAC word outside its frame). The S/PDIF transmitter is the carrier's choice of part: it must take this I2S format at
  32 and 48 kHz (raw mode records through it) and pass 24-bit words unchanged; if it needs a master clock, the
  block gives 256 fs on one more pin (6.0.4 (c)). (The format is to be checked against the PCM5102's and the transmitter's data sheets.)
- **Reference:** the emulator has no 48 kHz path (no `--out-rate` option: `model/emu/d550.cpp`, option list). The
  audio session writes a bit-exact model of the high pass and the interpolator in integer arithmetic first and holds
  the VHDL to it (8.1).
- **The volume** (9.3 row 16, built): the carrier's pot as a duty cycle on J2-9, measured by `vol_pot`
  (`hdl/vol_pot`: windows of whole periods, hysteresis, a dB table, a glide of one step per word); `audio_out` scales
  both output words by its gain, in both modes, unity = the words unchanged (`hdl/audio_out/README.md` 4.5). The
  headphone amplifier is analog and outside the FPGA (9.4).

### 7.6 The bus block `d550_bus` (from 3.1, 3.2 and 4.2)
What IC21b, IC18, IC20, the decode half of IC28 and the address-latch half of IC28 did, without the multiplexed bus.

**Decode** (the memory map: `docs/hardware.md`, "CPU memory map"; banks: bank = P0.5 · 4 + P0.7 · 2 + P0.6, 3.2; the
emulator's board model has the same table, `model/emu/d550.cpp` `read()` / `write()`):

| Address | Condition | Target | Read | Write |
|---|---|---|---|---|
| 0000–1FFF | /EA high | the CPU's own mask ROM: no external cycle | — | — |
| 0000–1FFF | /EA low, `boot` = 1 | boot ROM | block RAM | dropped |
| 0000–1FFF | /EA low, `boot` = 0 | EPROM 0000–1FFF (the L.A. chip test, 3.2) | HyperRAM 110000 + A | dropped |
| 2000–7FFF | | EPROM | `mem_eprom` | dropped |
| 8000–BFFF | bank 0 / 1 (also in boot mode) | tone RAM | HyperRAM 100000 + P0.6 · 4000 + (A & 3FFF) | the same; one strobe `cnt_tone` to the flash CPU's tone RAM write counter (7.4.2) |
| 8000–BFFF | bank 2 / 3 | card (`d550_card`, 7.7) | HyperRAM 200000 + card base · 8000 + P0.6 · 4000 + (A & 3FFF) (6.2) if a card is mounted, else FFH without a HyperRAM access; bank 3 BFFF: the status byte | to the HyperRAM and a strobe `cnt_card` to the card write counter only if the card is mounted and writable, else dropped; bank 3 BFFF: dropped |
| 8000–BFFF | bank 4 / 5 | EPROM 8000–BFFF | `mem_eprom` | dropped |
| 8000–BFFF | bank 6 / 7 | EPROM C000–FFFF | `mem_eprom` | dropped |
| C000–DFFF | | work RAM | `mem_work` | `mem_work` |
| E000–E7FF | | LA32, offset (A & 3F) \| ((A >> 8) & 7) << 6 | `cpu_rdata` | `cpu_we` |
| F000–F007 | | chorus, A0–2 | `cpu_dout` | `cpu_wr` |
| F800–F804, F840–F87F, F93F, F97F, F9BF | | `d550_ga` (7.7) | its `dout` | its `wr` |
| FC00–FC0F | `boot` = 1 | boot devices (7.4; FC06–FC0A, the rest FFH) | the register | the register |
| FC10–FC1F | both modes | the flash CPU's command channel (7.4.2) | `chan_rdata` | `chan_wr` with the byte |
| any other address in E800–FDFF | | none | **FFH** [O] | dropped |
| FE00–FFFF | | the CPU's internal RAM and SFRs: no external cycle, except FFB0–FFBF (the chip's external access area): external cycles, read FFH, writes dropped | — | — |

Unused addresses read FFH, as the emulator returns (3.1); on the original the gate-array space floats and F9BE / F9FF
return their own low address byte (4.1). The firmware reads none of them (3.1).

**/EA:** `ea_n` = 0 while `boot` = 1; otherwise the P0.4 net as the board makes it (3.2): the port's output latch when
PM0.4 = 0 (P0.4 an output), else 1 (R40 to +5 V). The chip test drives it low at run time (`CLR1 P0.4 ; CLR1 PM0.4` at
21A5), so `ea_n` is a live input of the core, not a reset strap.

**Strobes and timing.** The core holds `bus_a` from the S that ends the cycle's first state to its end and raises
`bus_rd` / `bus_wr` in the states in which the chip drives /RD, /WR (7.3.2). From them `d550_bus` makes, for the
selected target:
- a **write strobe** of one clock when `bus_wr` falls (the rising /WR edge of the original, the commit of the chorus,
  the LA32 and the gate array: 7.3.1), with `bus_dout`;
- a **read strobe** of one clock when `bus_rd` falls, i.e. after the core has taken the data: the targets with a side
  effect of a read (the chorus's read latch, F9BF's report) act on it, so the byte the CPU sees is the one before the
  side effect, as on the pins;
- for the HyperRAM targets a **request at the address strobe's first clock** (the S that ends T1: the address and
  `bus_we` are known then) for a read; a write's request at the first clock of `bus_wr`, with the data.
Read data must be valid from the S that starts the cycle's last state to its H: block RAM after one clock, registers
at once. **A HyperRAM read whose byte is not there at the S in front of the cycle's last state holds the cycle by
`bus_wait`** (decided): `d550_bus` sets it with the read's request and clears it when the byte is in its
register; the core inserts one wait state at a time (`hdl/d550/README.md` 1.2, 1.3; 7.8 for the count). No other
target and no write raises it: a write is buffered and the cycle ends after 4 + m states. m = MM's wait states
(vhdl78312/docs/upd78312/cpu.md, MM = FF40H, bits 5–4; reset value 30H = 3 waits) as before; the firmware sets MM = 07H
(m = 0) in its first instruction (2.3), the boot ROM does the same as its first instruction.

**Outputs besides the selects:** the bank number to `d550_card`, the HyperRAM client port (7.8), `boot` from `clkgen`,
and the flash CPU's side (as built, `hdl/d550/README.md` 1.5, 1.6):
- **The command channel**: `chan_a` (the address's low four bits), `chan_wr` (the write strobe of 7.6's rule, with
  `wdata`), `chan_rd` (the read strobe, after the CPU has taken the byte: a read-to-clear, such as STATUS bit 1, acts
  behind the read), `chan_rdata` (the flash CPU's byte, at once). Decoded **FC10–FC1F** in both modes [O]: 7.4.2
  names FC10–FC1A; FC1B–FC1F go to the flash CPU too, which answers them (part A decides what; the stand-in reads FFH), so a later register needs no
  change here.
- **The store strobes** `cnt_tone`, `cnt_card`: one clock, in the clock of the stored byte's HyperRAM write request
  [O]: a store that is dropped ("no card", a read-only card, bank 3 BFFF) makes no request and is not counted; a
  store that is made always is. The flash CPU's counters (7.4.2) therefore count exactly the bytes that changed the
  HyperRAM's copy.
- The card window's base, mounted and writable come from the flash CPU's registers through `d550_card` (7.7); the
  load window and the SPI alias FC80–FCFF are gone (7.4).

### 7.7 The gate array block `d550_ga` and the card block `d550_card` (from 4.1 and 4.2)
**The specification is the emulator's board model**, which reproduces the 32 bench logs of the gate array's bench round
(`make check-gabench`, `gabench.py benchcmp` 32 / 32, 4.1): `model/emu/d550.cpp` lines 296–330 (INT2, F9BF, the
reverb answer) and 542–580 (the LCD send). Times are counted in **crystal cycles** (`xtal_ce`), as the model counts
them, so that the block and the model agree to the cycle in a lockstep at 375 : 1024 ([O]: the original runs this logic
on the 16.384 MHz sound clock, 2.1; its fixed parts are measured to about a frame only, 4.1).

| Address | Write | Read | Source |
|---|---|---|---|
| F800 | the step number; **clears the reverb status bits, not INT2** | — | 4.1 item (2); `d550.cpp` line 670 |
| F801–F804 | the four data bytes; **the write of F804 starts a word**: odd parity over the five bytes → taken (status bit 1), even → refused and dropped (bit 0) | — | 4.1 item (3); `d550.cpp` lines 671–689 |
| F840–F87E | LCD buffer byte; the address becomes the send's end ("the last buffer address written") | — | 4.1; `d550.cpp` `lcd_buf_write` |
| F87F | starts a send (ignored while one runs; starts nothing before the first buffer write) | — | `d550.cpp` `lcd_start` |
| F93F | the scan latch (S0–S4 = bits 0–4) | R0–R7 as read from the carrier's shift register after the last write of F93F | 7.4.3 |
| F9BF, F97F | — | **one pending report**: the reverb's status (02H or 01H) first, else the LCD's 04H, else 00H; the read clears it | 4.1 item (1); `d550.cpp` `f9bf_read` |

- **The reverb word:** at the F804 write with odd parity the block holds the word and presents it to the reverb core
  in its next step 7F (`wr` for one clock while `frame_sync` = 1 and `step_ce` = 0; `wr_step` = F800 & 7F, `word1` =
  bits 13–0 of F802:F801, `word2` = bits 13–0 of F804:F803; bit 14 of word 2 is the firmware's mark and bit 15 the
  parity: `docs/mb87126.md`, "Register writes"). It acts from step 00 of the next frame (7.3.2). A refused word is not
  presented. The configuration word (F800 = 00, 80 FE FF 7F, sent with P0.3 low) has odd parity and is presented like
  any word: step 00 is a refresh step without a product, so it has no effect ([D]: 128 steps only; 7.3.3).
- **The answer:** 306 crystal cycles (25.5 µs) after the first frame start (a multiple of 375 crystal cycles, 7.1)
  strictly after the F804 write, the status (bit 1, or bit 0) is set and the reverb report becomes pending
  (`d550.cpp` line 689: `FRAME_X − xtal % FRAME_X + FX_ANS_C`). That puts INT2's fall 25.5–56.75 µs after F804; the bench
  saw 28.6–34.8 and 53.4–59.6 µs (4.1). A second F804 write before the answer re-arms it: the first answer does not
  come. The answer's status replaces the status bits even with a reverb report pending.
- **The LCD send:** the bytes are the buffer as it stands at the send's start (`lcd_snap`), from F840 to the end; the
  end moves with a buffer write during the send, never before the byte in progress (`lcd_buf_write`); a write beyond the end during a send extends it, and the
  new last byte comes from the snapshot (the buffer as it was at the start). Byte k
  (k = 0 the instruction, RS = 0; the rest data, RS = 1) goes to the pins at 276 + 750 k crystal cycles after the F87F
  write (23 µs + 62.5 µs per byte, `LCD_FIXED` and `lcd_byte` in `d550.cpp`; measured 23 µs + 62.3 µs, 4.1); the
  report (bit 2) is set at 276 + 750 (end + 1) crystal cycles. Per byte on the pins: RS and D0–D7 set, E high for
  0.5 µs, low, data held ([O]: HD44780U AC characteristics at VCC 4.5–5.5 V: PWEH ≥ 230 ns, tAS ≥ 40 ns, tDSW ≥ 80 ns,
  tcycE ≥ 500 ns; at 2.7–4.5 V 450 / 60 / 195 / 1000 ns: Hitachi's HD44780U data sheet); 62.5 µs
  per byte is more than the controller's 37 µs per instruction or character at 270 kHz (same data sheet, Table 6).
  The firmware waits 12.5 ms after Clear display (7.4.3), more than the slowest time in Table 6 (1.52 ms, Return
  home).
- **INT2 (`int2_n`, to INTE1):** low while a report is pending, except behind a read: **every read of F9BF (F97F)
  releases INT2 for `T_REL` = 32 crystal cycles (2.67 µs)**, also when a report is set in or right behind the read, and a
  report left by the read or set meanwhile pulls it low at the release's end: a new falling edge per report, as the
  bench saw (high time < 6.2 µs, 4.1). 32 crystal cycles are four CPU clocks at the set-up's 1.5 MHz: the NEC manual asks of the INTE pins a width
  "wider than three system clocks" (3.2, row P2.2: [M: NEC PDF 178]), and four is a clock above it [D; three, 24 crystal cycles, would only equal the bound] ([O]; `T_REL` is a generic for the CPU's edge
  detector). The emulator has the same release (with the CPU's noise remover on INTE1). **The release follows every read** [D]:
  if only a read that left a report pending started it, a report set within a few clocks behind the read that
  cleared the last one would get a high time of 0 to a few clocks, below the noise remover's width, and its edge
  would be lost (the firmware reads F9BF once per edge: the LCD stops). **What the original does in
  this case is not known** (the bench is closed); this is the clone's definition, in the block and the emulator alike
  (`hdl/d550/README.md` 1.2, "INT2's release"; `make check-hdl-ga-int2`).
- **Bits 3–7 of F9BF read 0; F97F = F9BF** (4.1 item (5)). The chorus's F007 = 7FH is the chorus core's own (7.3.2).
- **Not built:** the serial wire SCK / SXD / BUSY / ERCL / TMB (dropped, 4.1), DSCAN, the
  pins of 4.1 that are not connected.

**`d550_card`** (4.2; as built, without registers of its own): combinational from the flash CPU's levels,
mounted, writable and the card base (the index 0–63 of the mounted card, 6.2), which the flash CPU sets at power-on
and at every switch (7.4.2, "The cards"; R_CARD_REG, R_CARD_BASE). Bank 3
BFFF reads F8H with no image mounted (the instrument's empty slot, measured 2026-11-28: 4.2), otherwise FCH | bit 1 |
bit 0 with bit 1 = 1 (ready) and bit 0 = writable; the window reads FFH with no image; stores are dropped when no
image is mounted or it is read-only, and always at bank 3 BFFF. No timing: the firmware waits for nothing (4.2).

### 7.8 The HyperRAM controller and arbiter
Built: `hdl/hyperram` (its README is the specification of the block; this section keeps the requirements
and the figures the other blocks rest on). **Clients and deadlines** (transaction times from 6.3, in clocks of
10.17 ns: a single read 15, a two-word read 16, a byte or word write 14, a two-word write 15 (the flash CPU's, as built),
CS# fall to fall; request to answer on an idle bus 19 for the CPU and 20 for the flash CPU, 22 for the
PCM; a transaction in progress cannot be interrupted):

| Client | Requests | Deadline | Source |
|---|---|---|---|
| LA32 PCM port (hard) | two words per PCM slot, requested at slot clocks 6 and 8 (as built, `hdl/la32`) | data by clocks 80 and 81: 74 clocks = 753 ns after the first request, 73 = 743 ns after the second | `docs/la32_registers.md`, "The cycle table" (PCM bound); `hdl/la32/README.md` 4.1, 4.5 |
| CPU through `d550_bus` | at most one per external cycle (4 states = 667 ns at 6 MHz with m = 0); tone RAM, card, EPROM 0000–1FFF, the load window in boot mode | **none fixed** (decided): `d550_bus` holds the CPU in its cycle with `bus_wait` until the byte is in its register (7.6). At fXX / 2, m = 0 the answer may come up to **29 / 46 / 62 / 78 clocks** behind the request for 0 / 1 / 2 / 3 wait states (`d550_bus` takes the byte one clock later: 305 / 478 / 641 / 804 ns from the request to that edge; each wait one state, 166.7 ns, at the fewest clocks of the crystal enable: `vhdl78312/hdl/upd78312/README.md` 4.5, `hdl/hyperram/README.md` 2.2); a write is buffered and costs the CPU no wait | 7.6 |
| the flash CPU | single and two-word reads and writes: the boot's loads, a snapshot (16 K word reads and writes), a compare (2 × 16 K word reads), the loader's staging; idle otherwise. As built (`hdl/hyperram/README.md` "Ports", 3.2, 3.5): `nv_req`, `nv_we`, `nv_n2` (two words), `nv_addr` (a word address), `nv_wdata` (32 bits: word 1 in 15–0, word 2 in 31–16, the even byte in the low half), `nv_be` (4 bits, 1 = written), `nv_ack`, `nv_valid`, `nv_rdata`; a two-word write is one transaction of 15 clocks; **a two-word read is served as two single reads** (below) | none | 7.4.2 |

**Fixed priority PCM > CPU > flash CPU**, one transaction at a time ([O]; PCM before the CPU confirmed twice).
Worst cases, request to answer in clocks: the bound computed in `hdl/hyperram/README.md` 3.6 and
the value measured by its bench (tCKD 1–7 ns, each case swept over the clock at which the other clients' requests
come: `hdl/hyperram/README.md` 2.2) [M]:
- PCM: one transaction in progress + its pair as two single reads: word 1 ≤ 15 + 22 = **37 clocks** (376 ns), word 2
  ≤ 37 + 15 − 2 = **50** from its own request (509 ns); measured 36 / 49 (366 / 498 ns); the deadlines 74 / 73: 37 /
  23 clocks to spare.
- CPU: one transaction in progress + a PCM pair as two single reads + its own: ≤ 14 + 15 + 15 + 19 = **63 clocks**
  (641 ns); measured 63 in 14 of 95 alignments, ≤ 62 in the rest: **three wait states** in those 14, two otherwise
  (three allow 78: 15 clocks to spare). With the pair as one two-word read: 49 clocks (498 ns), two waits. One
  transaction in progress (a single or a two-word read) + its own: 33–35 clocks (336–356 ns), **one wait**. Alone: 19
  clocks (193 ns), none. In the instrument's normal mode (m = 0) a HyperRAM read is therefore 4 to 7 states (667 ns
  to 1.17 µs); at m ≥ 1 fewer (m = 1: at most two, m = 2: at most one, m = 3: none) and in the 1.5 MHz phase of the
  start-up none (≥ 1 312 ns before the first wait: `vhdl78312/hdl/upd78312/README.md` 4.5).
- **What is in progress in the 63-clock case**, and the flash CPU's port [M: `hdl/hyperram` bench, tCKD
  1–7 ns, each row swept over 95 alignments of the PCM pair and the CPU's read against the transaction in progress;
  `check-hdl-hyperram`]:

  | Transaction in progress (then a PCM pair as two single reads, then the CPU's read) | CPU worst | waits |
  |---|---|---|
  | the flash CPU's single read (15) | 63 clocks = 641 ns (14 of 95 alignments; ≤ 62 in the rest) | 3 |
  | the flash CPU's two-word read, served as two single reads (one of them, 15) | 63 (14 of 95) | 3 |
  | the flash CPU's one-word write (14) | 62 | 2 |
  | the flash CPU's two-word write (15) | 63 (14 of 95) | 3 |
  | a flash CPU's two-word read as one transaction (16; planted, `hdl/hyperram` FAULT 13) | 64 | 3 (one clock beyond the bound) |

  The PCM's words stay at 36 / 49 clocks in every row (their deadlines 74 / 73); the flash CPU's writes are taken at
  most 43 clocks after their request, its reads answered within 65 clocks in the soak (93 for a second word under the
  snapshot's load): it has no deadline. **With the flash CPU's port idle the CPU's worst is 49 clocks, two waits**:
  the only transactions besides the CPU's own are then the PCM's, one pair per slot of 96 clocks, so a PCM pair in
  front of the CPU's read can be preceded only by nothing or by the CPU's own write, and the write is either over
  (taken at once, 14 clocks, at least 49 clocks before the read's request) or was held up by that same pair; the case
  that reaches 49 is the pair as two single reads (15 + 15) in front of the CPU's read (19), measured 49 in
  `hdl/stage1`'s joined simulation and 47 on the board (below); the CPU's read behind its own write measured 29 clocks,
  no wait (scenario 4). **The 63-clock, three-wait case needs a flash CPU transaction in progress.**
- **The two-word read of the flash CPU as two single reads** [O: whether a true two-word read is wanted is open]: one transaction of 16 clocks would save about 14 clocks per 32-bit load of the flash CPU but puts the CPU's
  worst at 64 clocks, one beyond the bound of 63 above (14 + 15 + 15 + 19) and still three waits (three allow 78); the
  bound rests on 15 for every transaction in progress. The two-word write (15) fits the bound and is one transaction.
- **These waits are accepted** [D]: one transaction in progress costs the CPU one wait (counted
  none at first, from 142 ns per transaction) and the worst case three (counted two). The CPU has no hard
  deadline (7.6), so this costs time, not function; the CPU's HyperRAM reads are tone RAM, card and the chip test's
  fetches. The PCM stays first.
- **What the first-stage design measured** (`hdl/stage1/README.md` 7.2, 9, 11 item 9; the writer port idle, the PCM
  traffic generator in the LA32's place): in the joined simulation with worst-case traffic the CPU's HyperRAM reads
  took 0, 1 or 2 waits, never 3, its answer at most 49 clocks, the PCM's words at most 29 / 42 clocks after their
  requests; on the board (the traffic worst case) 5 493 / 1 102 / 5 / 0 reads with 0 / 1 / 2 / 3 waits,
  the answer at most 47 clocks, the PCM's words at most 34 / 47, no deadline missed, no data error. The three-wait case
  needs the writer's read or another transaction in progress beside the PCM's: it was not seen, and the bound of three
  waits stands.
- **A "637 ns" deadline would be wrong**: it assumes the data are needed at the cycle's end.
  The chip takes them at H of the last state ([DS p.7-20]: tDAID = (3.5 + n) T − 170), the core needs them from that
  state's S, and the request cannot come before the address; without the wait input the core as built left the
  HyperRAM 31 clocks = **315 ns** at fXX / 2, m = 0, and no controller could meet that (the worst case is 641 ns as built).
- The other order (CPU first) was the alternative; not taken, and **not possible with the real transaction times**
  [D]: the PCM would need 82
  clocks against its 74 (`hdl/hyperram/README.md` 7, point 3: 15 + 15 + 30 + 22).
- A read right behind the CPU's own write: the write's request comes at the first `bus_wr` clock, the read's at least
  6 phases (498 ns) later; the controller has taken the write by then (within 45 clocks = 458 ns of its request:
  `hdl/hyperram/README.md` 2.2, scenario 16), so the write is the transaction in progress and the read's worst case is
  again the one above, 63 clocks, three waits. The controller still accepts a read while the CPU's write is open and
  serves the two in order (the requirement below). Two writes are at least one cycle (661 ns) apart
  and the first is taken within 458 ns: the CPU never has two writes at the controller.

**Requirements for the controller** (from 6.3 and the old 6.4; as built in `hdl/hyperram`):
- The HyperBus runs at the system clock (98.304 MHz): CK, CS# and RESET# from ODDRs on `clk` (CK a pulse in the
  first half of the clock), DQ and RWDS out and their tristates from ODDRs on `clk270` (285°, 7.1): byte A around CK's
  rise, B around its fall, 2.54 ns set-up and hold nominal against tIS = tIH = 1.0 ns (the board's implementation:
  0.351 / 0.410 ns beyond them, `hdl/hyperram/README.md` 3.3). At half rate every clock of a transaction would take
  two system clocks (about 30 per single read, computed) and the PCM's worst case (in progress + its two words) would
  pass its 74 / 73 clocks.
- Fixed latency (CR0[3] = 1), initial latency 4 clocks (CR0[7:4] = 1111; CR0 = 8FFFH), written by the controller
  itself after the device's power-up time (tVCS = 150 µs, data sheet p. 34) and read back before it reports ready
  (FC08 bit 0, 7.4). Variable latency would make most reads 4 clocks shorter (11 instead of 15), but a read with a
  refresh due still takes 15, so the worst cases and the deadlines do not change (`hdl/hyperram/README.md` 7, point 3).
- **The LA32's two PCM words of a slot are read as one two-word transaction (16 clocks, 6.3) when the second address
  is the first + 1, and as two single reads otherwise** (the loop's wrap, the two-level mode). A
  small adapter in front of the controller does it: it waits the two clocks for the LA32's second request (slot clocks
  6 and 8) and compares the addresses; `hdl/la32` is not changed. **No two-word read across a 512-word row**: a pair
  whose first word is the last of a row is read as two single reads (data sheet p. 13: a linear read may stall at a
  row crossing, and the controller clocks a fixed number of words; it splits 1 pair in 512: `hdl/hyperram/README.md`
  3.4). The worst cases and the deadlines above are those of two single reads and do not change; the gain is fewer CPU
  waits (a CPU read behind a two-word read in progress: one wait; with the pair in front of it: two instead of three)
  and about half the PCM load (6.3: 512 instead of 960 clocks per frame). The neighbour condition is **confirmed in the
  LA32's address logic** (`hdl/hyperram/README.md` 3.4; `hdl/la32/rtl/la32.vhd` GL_PCMA, GL_PCMB_I,
  GL_PCMB_2): interpolating, the second address is the first + 1 unless the phase's carry meets a masked bit (the
  loop's wrap) or leaves bit 17 (the 512 KiB wrap); two-level, it is never the first + 1; synth slots request
  nothing. Otherwise single 16-bit word accesses (byte writes with the RWDS mask); no other bursts, no FIFOs, no AXI.
  **No read cache** (it does not shorten the worst case).
- **Byte mapping:** byte address 2 w is byte A of word w (the first on the bus, on CK's rise), 2 w + 1 byte B; a CPU
  byte write sends the byte in both halves and masks the other; the PCM and writer words carry the even byte (A) in
  bits 7–0, as the LA32 wants (`hdl/hyperram/README.md` 3.1).
- **Read capture** [D]: **RWDS-referenced six-times oversampling** as built in `hdl/hyperram`
  (`hdl/hyperram/README.md` 3.3). Each of the nine inputs (DQ0–7, RWDS) goes into an ISERDESE2 (NETWORKING, DDR, 6 : 1) clocked by
  `clk3x` on both edges: six samples per clock, every 1.695 ns, handed over in `clk`'s domain (no clock crossing). The
  read-word finder takes the DQ sample one behind the first RWDS sample after each RWDS edge (1.695–3.39 ns behind the
  edge; a rise = byte A, a fall = byte B), armed for a read's words only. Neither RWDS as a clock nor a shifted
  sampling clock can work here: on the TE0890 RWDS (ball P4) is not clock capable and the DQs are split over banks 14
  and 34, and a clock at a fixed phase to CK cannot hold the 2.7 ns valid window (tDV) whose position moves with tCKD
  = 1–7 ns. Margins from RWDS's edge: early 0.89 ns; late 0.70 ns against the half-period window and **0.11 ns under
  the narrowest reading of the data sheet (tDV = 2.7 ns)**, before the FPGA's sampling skew (bounded 0.40 ns by the
  build, measured 0.024 ns) and the module's trace skew RWDS ↔ DQ (assumed ≤ 0.05 ns [O], no layout data). The thin
  late margin is **accepted after the board run** (191 passes, no error, no PCM deadline miss; one module, room
  temperature: `hdl/hyperram/README.md` 4.2). Not taken, the known options if a board ever shows read errors: an input
  delay element (IDELAYE2, about +0.3 ns) on the DQ inputs; eight samples per clock (a 4 × clock). The I/O primitives
  (`hyperram_io`) are in `d550_top` (7.2), the command sequencer, the finder and the arbiter in `d550_core`.
- The CPU waits through `bus_wait` (7.6; `vhdl78312/hdl/upd78312/README.md` 4.5); its clock enable is never held: the time base,
  the clock chain and the peripherals run on. (This replaces the earlier "CPU clock-enable hold, the last resort".) A
  slower controller costs the CPU more waits, not a missed cycle (as built one more than first counted);
  the PCM's 74 / 73 clocks stay hard.
- **The CPU's requests in order** (`vhdl78312/hdl/upd78312/README.md` 4.5): the controller serves the
  CPU's requests in the order `d550_bus` makes them and accepts a CPU read while the CPU's own write is still open.
  `d550_bus`'s client port: `hy_req` is high for one clock per request, with `hy_we`, `hy_addr` (23 bits, a byte
  address) and `hy_wdata` valid in that clock; they change with the next request, so the controller takes them at the
  request. A read is requested at the edge behind the address strobe's first clock, a write at the edge behind the
  write cycle's first `bus_wr` clock (`hdl/d550/README.md` 1.2); the write costs the CPU no wait. The CPU has at most one write and one read at the controller: two CPU writes are at
  least 661 ns apart and the controller takes a write within 458 ns; a read holds its cycle (`bus_wait`) until its
  byte is there, so nothing follows it before it is answered. The open write is served before the read behind it, so
  the read returns the byte just written; the write counts as the read's transaction in progress (63 clocks, three
  waits, above). The controller answers reads only (`hy_valid` high for one clock with `hy_rdata`); a write gets no
  answer. (As built: a two-entry queue in order, `hdl/hyperram/README.md` 3.5.)
- **The wait's path is proven in the joined top level**: the path from the core's address
  register (CA, an S register) through `bus_a`, `d550_bus`'s decode and its wait register `wt_q` (and the HyperRAM
  request `hq` / `ha` on the same path) is one clock long and is not timed by an assumed input delay in `hdl/d550`'s
  own synthesis; the top-level session (8.2) times it in the joined design and shows it met. **Met in the first-stage
  design**: one clock, setup slack +2.812 ns, hold +0.316 ns (`hdl/stage1/README.md` 8.2).
- Client ports: request (address, write, byte enables, data) / valid with data; the PCM port is the LA32's
  (`pcm_req`, `pcm_addr` as the byte address bits 19–1, `pcm_valid`, `pcm_data`: 7.3.2) with the map of 6.2.

## 8. Verification
The chip bench (the scope, the logic pods, the EPROM emulator) is closed. Every level is held against a reference
that exists in the repository; the instrument's own behaviour enters only through the captures already taken, which
the references reproduce. **Which gate runs when:** `docs/checks.md` (tier 1: a session's quick checks and
the one gate that targets its change; tier 2: the long gates, synthesis and the board gate once per batch of merges,
on the computing host; every gate with its trigger and what only it covers). The block READMEs hold the results.

### 8.1 Block level: each block against its reference
| Block | Reference | Gates (make targets; `docs/checks.md` for tiers and triggers) | State |
|---|---|---|---|
| chorus | ROM interpreter `model/emu/mb87137_rom.h`, `CHORUS_DUMP` (word for word) | `make check-hdl-chorus` (5 gates) | [M] passed: 18 / 18 cases, 2 777 600 words (`hdl/mb87137/README.md`) |
| reverb | step machine `model/emu/mb87126_step.h`, `REVERB_DUMP` (step for step, 20 fields) | `make check-hdl-reverb` (5 gates) | [M] passed: gate 1 11 / 11 cases, gate 2 pass (`hdl/mb87126/README.md` 2) |
| LA32 | `la32sim` cycle table, `LA32_DUMP` (slot for slot) | `make check-hdl-la32` (gates 1 – 5) | [M] gate 1 18 / 18 cases slot for slot, gate 2 a firmware log of 71 044 frames (on the first build), planted faults (`hdl/la32/README.md` 2) |
| CPU `upd78312_chip` | the chip's captures at the pins, the chip's 3 710 stored function tests, programs made from the manual (the Python machine is a verification aid only and no per-state dump of it is a gate) | `check-hdl-cpu-quick`, `-gates` (gates 1 – 5, the units, the replay of 81 stored records cycle by cycle), `-gates-xp4`, `-itest`, `-remon`, `-plants`, `-periph-plants`, `-syn ENTITY=…`, `-mcp` (`vhdl78312/hdl/upd78312/README.md` 2) | [M] gate 1 28 / 28, gate 2 2 593 / 2 593 and 542 / 542 state counts, gate 3 455 / 455, gate 4 122 / 122, gate 5 2 907 / 2 907, the replays 81 / 81, the function tests 3 686 equal and 24 on the written exception list, the monitor 86 / 86 bytes, plants 15 / 15 and 31 / 31; the A/D unit bench 94 / 94 with 7 plants, the replay 97 records with A28's 16 (`adsync`), `check-hdl-cpu-quick` PASS; not built: PWM, macro service (deferred) |
| `d550_bus`, `d550_ga`, `d550_card` | **the emulator's board model** (`model/emu/d550.cpp`, 7.6 / 7.7), which reproduces the bench logs (`make check-gabench`: `gabench.py benchcmp` 32 / 32) | `make check-hdl-ga` (gate 1: five coverage runs event for event; gate 2: the 32 bench logs' cases; gate 3: with the real reverb core; keys, hyper, planted faults, synthesis) | [M] passed (`hdl/d550/README.md` 2) |
| `hyperram_ctl` (`hdl/hyperram`) | a HyperRAM model written from the ISSI data sheet (`tb/hyperram_dev.vhd`: latency, RWDS, CR0, tRWR, the row stall) | `make check-hdl-hyperram` (the bench with the real `d550_bus`: the worst cases of 7.8 swept, PCM at slot clocks 6 / 8, a soak; each answer bounded: PCM word 1 / 2 ≤ 37 / 50 clocks against 74 / 73, the CPU ≤ 63 clocks, its waits counted: three at the worst, 7.8; the two-word read exactly when the second address is the first + 1 and not across a row; data equal), `-plants` (12), `-xsim` (the I/O primitives), `-syn`; stamps | [M] passed (`hdl/hyperram/README.md` 2); the board memory test on the TE0890: 191 passes, no error (README 4) |
| `boot` | the flash images and their CRCs; a flash model written from both data sheets | `check-hdl-boot-units` (the SPI master, the mask ROM's second port, boot mode's decode), `check-hdl-stage1-boot` (the six failure boots in the joined design), its joined plants; the good boot in `check-hdl-stage1` | [M] 10 / 10 unit cases with their plants, 6 / 6 failure boots, 6 / 6 joined plants; on the board (`hdl/boot/README.md` 6, 9) |
| first-stage top level (`hdl/stage1`) | the host test `stage1test.py` (the same program in simulation and on the board), the bench's monitors (crystal enable, LCD pins, the HyperRAM device's protocol, wait states, INT2), the image files | `check-hdl-stage1` (the short joined simulation), `-plants`, `stage1-build` (timing, no Roland byte in the bitstream), **`make stage1-board`** (the board gate) | [M] the simulation 53 / 53; the board gate passed (`hdl/stage1/README.md` 7, 9) |
| stages 2 – 4 (+ the LA32, + reverb and chorus, + `audio_out`) | the monitor's host tests with the blocks' references fed with the same writes (the stepped chain, the replays of firmware logs) | `check-hdl-stage2` / `-stage3-chain` / `-stage4-chain`, their plants, the builds and board gates (deleted) | [M] the board gates passed (2 336, 2 600, 2 638 checks); **superseded test stages, retired** [D]: their top levels and chain benches are not kept on the ports `d550_wrap`, `mem_eprom` and `boot` have since the flash CPU took the load; their targets are deleted; the full design uses and tests `vhla_synth_clkgen`, `vhla_synth_snd`, `vhla_synth_audio` and the PCM images |
| **the instrument (`hdl/vhla_synth`)** | the emulator on the design's own MIDI input where that is exact; the chain's references fed with the design's own writes (8.2) | `check-hdl-synth-unit` (the debug port), `-int` (the CPU and the LA32 joined under the firmware's interrupt pattern), `-fw` (the firmware's first 330 ms on the RTL), `bitfile`, **`make board-gate`**, `board-failboots`, `stage5-board-plant-run` | [M] on build 94a0a348: the board gate 18 / 18, the plants 3 / 3, the firmware bench 15 / 15 (`hdl/vhla_synth/README.md` 7, 9.4) |
| the flash CPU (`flash_cpu`) | a flash model with the write commands and the cut residues; the model of 7.4.1 / 7.4.2 and its judge (7.4.2, "How it is checked") | its program on the host cut at every flash step, then the RTL bench: every image one moment of its history; a store during a snapshot gives no save; the card switch and the power-fail save | 7.4.2, "The core and its size"; `fw/flash/README.md`, `hdl/flash_cpu/README.md` |
| `audio_out` | its own bit-exact model of the high pass and the interpolator (the emulator has none: 7.5) | `make check-hdl-audio`: words equal with the I2S stream decoded in the testbench, in three modes; raw mode = the DAC words; I2S clock periods exact | [M] passed |

**The board gates.** `make board-gate` (8.2) is the routine judge of the whole design (it supersedes the board
gates of stages 2 – 4). `make stage1-board` (`hdl/stage1/tools/board.py gate`) remains the
board run of the monitor's design: a reboot from the flash, the host test with a soak of 50 runs, **the chip's 3 710
function tests through the monitor** against the chip's results (3 686 equal, 24 on `vhdl78312/fw/itest/exceptions.txt`, 0
failing), four failure boots; its stamp names the bitstream and is current only while `stage1-build`'s
is. The board plants of each (`make stage1-board-plant-run`, faults 1, 2, 5, 10; the full design's 7 – 9) prove that it
catches what only the board shows.

### 8.2 Board level: the instrument against the emulator and the references (`make board-gate`)
**As built** (`hdl/vhla_synth`, `tools/s5board.py`; its README 6 and 9). The lockstep in simulation planned here
(`d550_core` with models in place of the vendor parts, beside `d550emu` at 375 : 1024) is not built: the firmware runs
on the board instead, and simulation keeps what only it can show (the firmware's first 330 ms on the RTL,
`check-hdl-synth-fw`; the CPU and the LA32 joined, `check-hdl-synth-int`). The board gate:
- **The run:** the bitstream of `gates/build.pass` loaded into the FPGA's RAM (the flash is not written; its data area
  holds the instrument's images and the factory tone RAM, settings 00H); the boot loads them; a session of 14 s over
  the MIDI adapter: a patch request (an RQ1), notes on the power-on patch (a synth and a PCM tone), a program change,
  notes. A test-only debug stream on J9-5 (6.0.4 (c)) carries the design's own writes to every sound chip, the tone
  RAM, the LCD and P0, the MIDI bytes and, every 1 024 frames, the running CRC32s of the LA32's, reverb's and chorus's
  output words and of the I2S slots at the pad registers.
- **Exact against the emulator** (`d550emu`, cycle mode, fed with the design's MIDI IN bytes at the crystal cycles the
  stream saw them, the same tone RAM image, ADCR FFH): MIDI OUT; the tone RAM writes as a sequence; the power-on's
  chorus set-up writes and LCD init; at three quiet points (1.5 s or more behind an input) the LCD's two lines, the
  LEDs, the LA32's registers but the time-sampled ones (the 32 PITCH words and 12 SMOOTH targets, which the firmware
  rewrites from cells timer 1 moves), the reverb's 128 steps, the chorus's 84 registers.
- **Printed, not judged:** the sequences of LA32 writes, reverb words, chorus writes, LCD bytes and P0 changes and
  every time. They depend on the CPU's timing (the main loop's phase at an input, fades, page redraws, LFO-sampled
  registers), and the design's CPU is the chip's within its gates while the emulator's cycle mode is within 1 – 4 %:
  no tolerance-free bound exists (one main-loop pass, 7.8 – 12.8 ms, plus a few % of the time since the input). In the
  gate's run on build 94a0a348 the times differed by at most 2.5 % (P0 6.7 %).
- **The audio, exact against the reference fed with the design's own writes:** every LA32 write into the scheduled
  reference at its slot and clock, the reverb words and chorus writes at their clocks into the chain's reference, the
  I2S slots from `audio_out`'s model in FC09's mode; each block's four CRC32s must be equal. It does not depend on when
  the firmware wrote, only on the design doing to its writes what the blocks' references do. The audio is not compared
  with the emulator's (a write lands in frames the emulator's does not share).
- **Alignment:** the design's CPU leaves its reset `N_RST` = 16 crystal cycles behind frame 0's start (7.1 step 3),
  the emulator's at once: the judge aligns the emulator CPU-relative, not frame k = crystal cycle 375 k on both sides.
  The emulator's LA32 /INT still falls in the test's clock and its INTE0 has no noise remover, so its LA32 interrupts
  come up to one slot earlier than the clone's [D: to be aligned in the emulator].
- **The debug link is checked, not trusted:** each block record carries a CRC32 of the stream's own bytes; a capture
  with a decode error or a differing byte CRC is void and the session is repeated, at most three times, every attempt
  printed (the link is a USB-serial adapter through the virtual machine, which loses bytes now and then:
  `hdl/vhla_synth/README.md` 6.2, workaround 16).
- **Result** (build 94a0a348): PASS 18 / 18; 540 blocks = 552 960 frames with 160 264 LA32 writes, 788
  reverb words and 732 chorus writes fed into the references; the board plants 3 / 3 (P2.2 reads 1, the chorus return
  cut, the key return read as 0). **The failure boots** (four bad flash images, the write back, the power-on again)
  are their own target, `make board-failboots`, run only when the boot loader, the boot block or the flash
  layout changes [D].
- **Of the runs this section planned, open:** the panel (no gate presses a key: the 74HC165 is wired by hand,
  7.4.3), the test mode (`uitest`), the card (`memcard`: no card image in the flash), the bulk load (`bulkload`), the L.A.
  chip test (`test-write`: WRITE held at power-on), the battery message (`battery`: ADCR reads FFH), long play
  (`play`, `envelopes`: a test song of 235 s survives, judged by ear and by the firmware still writing, not by a
  comparison), many program changes (`pchange`), the effect parameters (`fxparam`). Covered: the power-on (`boot`, with
  the tone RAM's factory image rather than an empty one), a patch request, notes on a synth and a PCM tone, a program
  change.
- **Done by the top levels**: (a) the path from the CPU core's address register through
  `d550_bus`'s decode into its wait register `wt_q` (and the HyperRAM request on the same path) timed and met in the
  joined design (7.8; the full design: +2.786 ns); (b) the CPU core and `d550_bus` simulated joined at the D-550's real phase
  lengths (`hdl/stage1`, for everything the monitor makes); `hdl/d550`'s gate 1 at the real phase lengths (the
  firmware's own accesses): the firmware bench's 330 ms and every board session of the full design run them on the joined
  design.

### 8.3 The clone on its board
The whole clone runs on the TE0890 and is judged by the board gate of 8.2 at the I2S pad registers, against the
references; the pads, the wiring and the DAC by ear (the test song through a PCM5102 board) and by the A/B
comparison with a real D-550 through one audio interface (6.0.4 (b), `docs/hardware.md`, "Analog output chain").
Not done: a recording of the pins' output (raw 32 kHz through an S/PDIF transmitter and an audio interface) compared
with the references.

## 9. Decisions, open points, order

### 9.1 Decisions taken
Each decision with the section that argues it; the list is the specification's, not a record of when.

- **Platform and memories:** the TE0890 S7 Mini (6.1); PCM ROM, tone RAM and memory cards in the HyperRAM, the
  EPROM in block RAM (6.2); no ESP32 and no SD card in the unit: the images live in the module's SPI flash (7.4.1).
- **Images and boot:** no Roland code in a shipped bitstream; the flash CPU loads the images from the flash, the boot
  ROM decides (7.4); they are written with Vivado in development and by the loader over MIDI otherwise, and units ship
  with those areas blank (7.4.1). The LA32's exp / log-sine tables, the chorus's program ROM, the CPU's micro-ROM and `audio_out`'s coefficients are chip logic and stay in the bitstream (7.4).
- **Battery-backed RAM: a flash CPU** (a small RISC-V of its own, NEORV32 RV32IC with 12 KiB of program RAM, built
  with gcc) owns the SPI flash and does every flash access: the boot load of every image, the format of an invalid
  slot store at power-on, the repairs, the background saves of the tone RAM and the mounted card (two write
  counters, 2 s quiet, a snapshot into a safe harbor with no store during the copy, a compare against a shadow,
  **one change = one delta entry of 1–5 bytes, else a record**), the card commands and the loader's flash work
  (7.4.1, 7.4.2). **The firmware is not patched for any of it**: the stock firmware saves; a patched firmware is only
  an optional user interface (the panel's card select and name editor, our SysEx 7DH). **The flash CPU has nothing to
  do with MIDI**: everything between the CPUs goes through a command channel. **All 64 cards are in the HyperRAM**: a
  switch moves no data. **The default selection is card 0, writable**; with the stock firmware the loader is the only
  way to change the card. A power-off within the quiet time loses the last change (accepted); the carrier's voltage
  supervisor on **J2-18** puts the main CPU into reset and starts a best-effort power-fail save (7.4.2). The main
  CPU's third wait state in some alignments while the flash CPU uses the HyperRAM is accepted (7.4.2, 7.8). The
  flash's power-cut behaviour is judged on the host at every cut and on the board by a power-cut campaign with a JTAG
  readback (7.4.2, "How it is checked"). The failure state's sign is the MIDI MESSAGE LED flashing at 5.9 Hz (7.4.2,
  "Tries"). The debug FIFO of the test build is 4 KiB (6.0.2).
- **Clocks and the HyperRAM:** the on-board 100 MHz through the fractional MMCM and the 375 : 1024 crystal enable
  (6.0.4 (a)); the clock generator is the two-MMCM cascade as built in `hdl/hyperram/board` (7.1); the PCM stays first
  at the HyperRAM, the CPU's extra waits are accepted (one transaction in progress costs one wait, the worst case
  three); the read capture is the RWDS-referenced six-times oversampling; 6.3's figures follow the data sheet as
  `hdl/hyperram` reads it (6.3, 7.8).
- **Audio:** I2S to a DAC and to an S/PDIF transmitter outside the FPGA, 48 kHz by default through a 3 : 2
  interpolator whose response follows the measured instrument, UPPER's half-sample offset kept, the 20 Hz high pass
  digital, a raw 32 kHz mode (6.0.4 (b), 7.5); the volume from the carrier's pot as a duty cycle on J2-9 (7.5).
- **Panel and pins:** the user interface is the original's: buttons, LCD (the original 8-bit interface, R/W at ground,
  a 5 V module allowed) and hardware MIDI on FPGA pins; the 2.54 mm outline; the key returns through a 74HC165 (6.0.4
  (c), 7.4.3). INTE2 is tied high (3.2).
- **Chips and board:** the serial wire between IC28 and the reverb chip is neither measured nor built (4.1); the
  reverb chip is built with the 128-step frame only, the configuration word has no effect (7.7); the LA32's same-clock
  collision rule and its /INT stepped at slot starts stay as built [O] (7.3.2, 7.3.5).
- **The CPU's A/D converter** is built ahead of the PWM unit and macro service, so the battery inputs are values by
  design. Its outside: per channel an 8-bit value, a conversion-start pulse out and a busy input (7.3.2). **Busy can
  stretch a conversion**: it ends at the chip's time (ten steps of 12 / 18 states, cpu.md 6.7) or when the selected
  channel's busy falls, whichever is later; the value is latched at the end; busy counts only if it rises before the
  chip's time is over; a write of ADM during a stretched conversion stops it as on the chip. Busy tied '0' = the chip.
  Whoever attaches a real, slower converter owns the consequence: either a part as fast as the 78312's or firmware
  that accepts the other timing (the D-550's `battery_low` reads ADCR 138 µs behind the start without ADF). The
  D-550 has no real converter: constants (3.4). **AN1 = AN2 = 99H** in every case (a card or none; a ROM card must
  read ≥ 84H by the firmware: 3.4), AN0 = AN3 = 00H.
- **Verification:** the joined simulation keeps what only a simulation sees, the test volume goes to the board (8.1);
  `make board-gate` is the routine judge of the whole design, stages 2 – 4 are retired, the failure boots are their
  own target (8.1, 8.2; `docs/checks.md`); the emulator's defaults are the cycle mode, the LA32's output words
  saturated to 16 bits and partial 2 one frame late (`docs/firmware.md`, "Emulator"); the emulator's LA32 /INT and
  INTE0 are to be aligned with the clone (8.2).

### 9.2 Decisions open
The three of 6.0.4 are decided. The carrier's schematic (`hw/carrier`) takes the key matrix's and LEDs' pins
as proposed (6.0.4 (c)) and a 74LV165 for the key returns; open until the board is measured: the key reader's shift
clock (÷ 12 as built, or ÷ 16: 7.4.3). The audio oscillator's pin is
decided (J2-11, ball H13: 6.0.4 (a)).

### 9.3 The blocks in order: what is built, what is open
The numbers are the order in which the parts were taken; other pages cite a row by its number.

| # | Part | Specification | State |
|---|---|---|---|
| 1 | reverb VHDL | 7.3, 7.7 | built (`hdl/mb87126`) |
| 2 | LA32 VHDL | 7.3 | built (`hdl/la32`) |
| 3 | the CPU's datapath as registers, a per-state dump, the peripherals' single source | `vhdl78312/docs/upd78312/cpu.md` | done; the dump is not a gate of the VHDL |
| 4 | the emulator's defaults in one bundle (cycle mode, LA32 words saturated, partial 2 one frame late) | 9.1 | built (`model/emu`) |
| 5 | `d550_bus` + `d550_ga` + `d550_card` in VHDL | 7.6, 7.7, 4.1, 4.2; the board model | built (`hdl/d550`) |
| 6 | CPU in VHDL | `vhdl78312/docs/upd78312/cpu.md`, `two-phase.md`; 7.3.2, 7.6 | the core, serial interface, ports, the timer side and the A/D converter built (`vhdl78312/hdl/upd78312`); the PWM unit and macro service deferred (row 13) |
| 7 | HyperRAM controller + arbiter | 6.2, 6.3, 7.8; the ISSI data sheet | built and run on the board (`hdl/hyperram`) |
| 8 | boot ROM, boot devices, flash directory tool | 7.4, 7.4.1; a flash model | built (`hdl/boot`, `fw/boot`) |
| 10 | `audio_out` and its bit-exact model | 7.5; 6.0.4 (b) | built (`hdl/audio_out`) |
| 11a | the first-stage top level: CPU, `d550_bus`, `d550_ga`, HyperRAM, boot, clocks | 7.1–7.3, 6.0.4 (a), (c) | built, its board gate passed (`hdl/stage1`) |
| 11b | the full top level: the LA32, chorus and reverb, `audio_out`, the firmware as the program with keys and LEDs and the board-level comparison | every block above | built (`hdl/vhla_synth`; stages 2 – 4 retired), its board gate passed (8.2) |
| 9a | the flash CPU measured: a bare-core synthesis of the candidates and a linked size of the program's skeleton | 7.4.2, "The core and its size" | done: NEORV32 RV32IC 12 KiB |
| 9b | the flash CPU's program on the host: the format, the load, the saves, the card commands, the loader's commands; judged against the model of 7.4.1 / 7.4.2 at every cut | 7.4.1, 7.4.2 | built (`fw/flash`): the judge with its scenarios and plants, the quick and merge cut sets and the random runs (`docs/checks.md`), 0 failed on the final program (7.4.2, "The core and its size") |
| 9c | the flash CPU in hardware (`flash_cpu`: the SPI master with the gate, the HyperRAM port, the counters, the channel, the card base, the power-fail input), the boot ROM's side, joined in the full design; **the power-cut campaign on the board** | 7.4, 7.4.2, 7.6–7.8 | built (`hdl/flash_cpu`, `hdl/vhla_synth`), the whole power-on simulated joined, run on the board: 315 power cuts in six series (calibrations in steps, 140 aimed at a record's steps, 100 at an entry's), every one fully old or fully new, every cancelled signature read as 00H. Known limits: the header's program and the signing (0.2 ms each) were not hit by an aimed cut; CARD + COPY waits for the carrier's keys |
| 12 | the MIDI loader (7.4.1): the boot ROM's MIDI side and the host script; units ship with blank image areas | 7.4.1 | built (`fw/boot`, `model/tools/d550load.py`) and run on the board: a first installation over MIDI (the four images in 4 min 54 s, byte-identical, the instrument playing), the backup of 65 records, cards and the tone RAM written. Open: CARD + COPY on the carrier's keys |
| 15 | optional: a patched firmware with the panel's card select, the name editor and our SysEx, as commands on the channel | 7.4.2 "The firmware" | built as a patch against `fw/ann` (`fw/patches`, level SI1), run on the board |
| 14 | the carrier (keys, LEDs, MIDI opto-coupler and driver, the DAC, the oscillator footprint) | 6.0.4, 7.4.3, 7.5 | in progress (`hw/README.md`): the schematic is drawn, on the pins of 6.0.4 (c), with a 74LV165 for the key returns and without an S/PDIF transmitter; the board is being placed |
| 13 | the CPU's A/D converter (13a); the PWM unit and macro service (13b) | `vhdl78312/hdl/upd78312/README.md` 6 (the interface hooks are there) | 13a built (`vhdl78312/hdl/upd78312/README.md` 17; in the instrument's build, its board gate 19 / 19); 13b deferred |
| 16 | the volume in the FPGA: the carrier's volume pot gives a duty cycle on J2-9 (ball H12, a self-oscillating MCP6561; duty = wiper / 3.3 V, linear; 66 Hz – 83 kHz by position and the part's hysteresis; steady low / high at the stops), `audio_out` scales the samples in front of the I2S output | the carrier's circuit; 7.5; 6.0.4 (c) | built: `hdl/vol_pot` (windows of at least 2^21 clocks closed at a rising edge, a timeout of 2^22 for the stops, pos = floor(1024 H / T), hysteresis 6 / 1024, a 128-word dB table from 0 to −60 dB and mute, a glide of one step per 48 kHz word, no reset: full volume from configuration), `audio_out`'s `gain` input (`hdl/audio_out/README.md` 4.5), the pin with its pull-up in `hdl/vhla_synth/vhla_synth.xdc` (no carrier = full volume = the words unchanged); checked by `check-hdl-vol`, `check-hdl-audio-volume` and on the board with a generator on J2-9. Open: the carrier's real pot |

### 9.4 Not covered
- D-50: keyboard scan (MB63H149), joystick / aftertouch / pedal A/D, its firmware (v2.22, on the D-550's -022 mask).
- Analog: headphone amplifier, output filters as circuits (their response enters only as decision (b)); the volume
  pot is no longer analog (9.3 row 16: a duty cycle into the FPGA, `hdl/vol_pot`).
- Pin forms of the original inside the FPGA: the multiplexed CPU bus, the DR / DC buses, the serial wire to the
  reverb, offset binary and inverted top bits (7.3.1), the DAC's nibble timing.

### 9.5 Workarounds (numbered; what removes each)
1. **Vendor documents not read here:** Xilinx UG472 (6.1, 6.0.4 (a): the clock-capable pins), the Spartan-7 data
   sheet (7.4: STARTUPE2's pad-to-CCLK delay, assumed at most 10 ns, `hdl/boot/README.md` workaround 2) and TI's
   PCM510x data sheet (7.5, 6.0.4 (c)); their numbers here are from an early reading or from general knowledge.
   Xilinx UG470 v1.17 is read: the bitstream's length (7.4.1, Table 1-1, PDF p. 10) and STARTUPE2's three swallowed
   USRCCLKO cycles (PDF p. 89, `hdl/boot/README.md` 2) follow it. The TE0890
   schematic is Trenz Electronic's download for the module (6.1). Removes it: the documents read and the rows
   rechecked, by the work that uses them. (Done for the ISSI HyperRAM data sheet and for both flash data sheets, ISSI
   IS25LP064A and Micron N25Q064A: 6.1, 6.3, 7.4.1, 7.8 follow them.)
2. **The gate array's times are the emulator's constants in crystal cycles** (306, 276, 750: 7.7), not the original's
   logic on its sound clock; the original's fixed parts are measured to about a frame. Removes it: nothing can (no
   bench); the firmware cannot tell (4.1).
3. **Discharged: `T_REL` = 24 crystal cycles** for INT2's release between two reports (the emulator: an
   instant edge) is checked against the CPU's INTE edge detector as built: it takes a release of 16 crystal periods
   at fXX / 8 and 4 at fXX / 2 (two states) at every phase; 24 was kept then, **32 now** (7.7), a margin of 16 crystal periods (1.33 µs)
   (`hdl/stage1/README.md` 10, `tb/tb_trel.vhd` in `check-hdl-stage1`).
4. **Discharged:** the LA32's output form is the four held words `la_word(0 to 3)`, wired directly to the
   reverb's four inputs (7.3.2, 7.3.3; `hdl/vhla_synth/PARTS.md` 2).
5. **The board comparison prints CPU times and the per-device sequences instead of judging them** (8.2), because the
   emulator's CPU is not the chip's to the state and the firmware's tick-paced machines sample time. Removes it: a
   board reference whose CPU is timed as the core is (the machine `m2`, or an emulator aligned to the core).
6. **The firmware runs in simulation only for its first 330 ms** (`check-hdl-synth-fw`, `ghdl-gcc`, about 35
   minutes); everything longer runs on the board (8.2), where only the exact parts of 8.2 and the references judge
   it. Removes it: a faster simulator.
7. **A card is chosen in the flash, not on the panel**: the slot store's selection (7.4.1; `mkflash.py` writes card 0)
   picks the mounted card, the flash CPU sets the card base from it (7.4.2); no card switch on the panel. Removes it: a
   user-interface decision (none planned).
8. **The flash CPU's program runs on its RTL in its check only in parts** (`hdl/flash_cpu/README.md` 7.2). GHDL
   simulates about 17 000 clocks a second, so a whole power-on takes about 2–2.5 hours; the check runs two partial
   power-ons and the cycle bench.
   - The whole power-ons ran once by hand on a compute host [M]: boot with every log full, entry, record, four cuts,
     the commands, the format, on an earlier program.
   - They found one program fault, the counter gap of an entry (14.7 ms against 10 ms), fixed in the program (which also erases a half-written slot now). The RTL
     reruns on the new program (entry, cmds, a record) are proposed.
   - Removes it: the board, where the final program ran the power-cut campaign (9.3, part 9c).
9. **Discharged:** the program bench's HyperRAM stand-in (`hdl/flash_cpu/tb/fcpu_hrmodel.vhd`) is no longer
   the only judge of the third port: the joined bench (`hdl/vhla_synth/README.md` 7.6) runs the program on the arbiter and
   the device model (the EPROM's 0000-1FFF read back from the model equal to the image). The stand-in stays as the
   block bench's fast model.
10. **The joined simulation runs the boot only in parts** (`check-hdl-synth-join`): the real program to
   4 096 EPROM bytes (18 ms of 1.2 s), and the boot to done with a test program in the flash CPU (the main CPU's
   reads beside a synthetic load, without PCM requests: the LA32 makes none before the firmware programs it, so the
   worst case with the PCM reads stays the boot block's `tb_hyperram`). GHDL runs the joined design at about 6 500 clocks a
   second. The whole power-on joined ran once by hand on a compute host and passed (130.5 M clocks = 1.327 s
   simulated), and the board ran it (9.3, part 9c).
