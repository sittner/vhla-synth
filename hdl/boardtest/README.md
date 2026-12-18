<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `hdl/boardtest`: the UART units, the JTAG load script, and the TE0890's pins

The board test was a stand-alone design for the Trenz TE0890 "S7 Mini" module (XC7S25-1FTGB196C, Vivado part
`xc7s25ftgb196-1`): a UART echo and an HD44780 LCD on the breadboard, to check the JTAG cable, the Vivado flow, the pin
assignment and the wiring before the first-stage top level. It ran on the board (echo 256 / 256 and
64 / 64, the LCD and both LEDs as designed). Its design (`boardtest.vhd`, `lcd.vhd`, `build.tcl`, `boardtest.xdc`, the
bench and `echotest.py`) is deleted. What
stays here is used by other designs, and the pin and LCD facts below are the reference later top levels cite.

Checks: no level-2 line; the units are built by their users' targets (`docs/checks.md`).

## 1. The units and who uses them

| Unit | What it is | Used by |
|---|---|---|
| `rtl/uart_rx.vhd` | UART receiver, 8N1 | the HyperRAM board test (`hdl/hyperram/board/build.tcl`, `hyperram_board.vhd`) |
| `rtl/uart_tx.vhd` | UART transmitter, 8N1, idle high | the same |
| `tools/load.tcl` | a bitstream into the FPGA's configuration RAM over JTAG (xsdb) | the Makefile's `hyperram-board-load`, `stage1-load`, `stage5-load` |

### 1.1 `uart_rx`

Generic `BIT_CLKS` (clock cycles per bit; default 3 200 = 100 MHz / 31 250; the HyperRAM board test sets 3 146 =
98.305 MHz / 31 250). Ports `clk`, `rxd`; `data` (8 bits), `valid` (one cycle). `rxd` is synchronised with two
flip-flops (`ASYNC_REG`); a falling edge in idle starts a byte, the start bit is checked half a bit later (a shorter
low pulse is ignored), then every bit is sampled in its middle, LSB first. The byte is delivered at the middle of the
stop bit if that sample is high; otherwise it is dropped and the receiver waits for the line to go high again
(framing error). No reset (initial values).

### 1.2 `uart_tx`

Generic `BIT_CLKS` as `uart_rx`. Ports `clk`, `load`, `data` (8 bits), `busy`, `txd`. `load` is taken when `busy` = 0;
the shift register sends start bit, data LSB first and stop bit, ten bits of `BIT_CLKS` clocks each; `txd` idles high.
No reset (initial values).

### 1.3 `tools/load.tcl`

`xsdb load.tcl <bitstream>`. `connect` without a URL starts xsdb's own `hw_server` (it ends by itself about 10 s after
the disconnect); the script lists the JTAG chain, requires exactly one `xc7s25*` target, runs `fpga -file`, then `fpga
-state` must say "FPGA is configured" (exit 1 otherwise). **Only `fpga -file` (RAM)**: no flash and no eFuse command is
used, and none may be added. The load is volatile: a power cycle brings back the flash's design. The Makefile's load
targets refuse to run while another `hw_server` runs.

## 2. Pins

Read from the TE0890-01 schematic rev 25-1C (`SCH-TE0890-01-25-1C.PDF`, Trenz Electronic's download for the module, outside the repository): page 2
headers J1 / J2, page 3 FPGA banks 14 and 34 (rendered at 400 dpi and read on the drawing, net label → ball), and
compared with Vivado's package data (the board test's build: bank and pin function).

**Reading rule**: on the drawing the ball names and net labels are printed on the same row above each pin's line, the
function names inside the symbol half a row lower: pair them by order, not by eye (C4 is IO_L6N_T0_VREF_34, not the L6P
one row above it).

| signal | port | header pin | ball | function (schematic = Vivado) | verified on the drawing |
|---|---|---|---|---|---|
| clk_100m | CLK_100M (U3) | – | L5 | IO_25_34 (not clock capable: `CLOCK_DEDICATED_ROUTE FALSE`) | yes |
| uart_rxd | PORT_H0 | J2-1 | E11 | IO_0_14 | yes |
| uart_txd | PORT_H1 | J2-2 | C10 | IO_L2N_T0_D03_14 | yes |
| lcd_rs | PORT_A0 | J1-1 | A2 | IO_L3N_T0_DQS_34 | yes |
| lcd_e | PORT_A1 | J1-2 | C4 | IO_L6N_T0_VREF_34 | yes |
| lcd_db[0] | PORT_A2 | J1-3 | D4 | IO_L7N_T1_34 | yes |
| lcd_db[1] | PORT_A3 | J1-4 | A3 | IO_L2N_T0_34 | yes |
| lcd_db[2] | PORT_B0 | J1-6 | B2 | IO_L5P_T0_34 | yes |
| lcd_db[3] | PORT_B1 | J1-7 | C1 | IO_L11N_T1_SRCC_34 | yes |
| lcd_db[4] | PORT_B2 | J1-8 | D2 | IO_L10N_T1_34 | yes |
| lcd_db[5] | PORT_B3 | J1-9 | F1 | IO_L9N_T1_DQS_34 | yes |
| lcd_db[6] | PORT_C0 | J1-11 | F3 | IO_L8P_T1_34 | yes |
| lcd_db[7] | PORT_C1 | J1-12 | F4 | IO_L12N_T1_MRCC_34 | yes |
| led1 | LED1 (D1 red, 2 k to GND) | – | D14 | IO_L11P_T1_SRCC_14 | yes |
| led2 | LED2 (D2 green, 2 k to GND) | – | C14 | IO_L11N_T1_SRCC_14 | yes |

All fifteen balls agree with Vivado's package data (bank, function). J1: pin 5 and 15 GND, pin 10 3.3 V, pin 20 5 V.
J2: pin 5 and 15 GND, 10 3.3 V, 20 5 V. RxD has the FPGA's pull-up on, so an open input idles high. Unused pins: no
pull (`BITSTREAM.CONFIG.UNUSEDPIN Pullnone`, unlike the default pull-down).

## 3. Wiring

| from | to |
|---|---|
| USB-serial adapter TXD (3.3 V) | J2-1 (RxD) through a series resistor (e.g. 1 k) |
| USB-serial adapter RXD | J2-2 (TxD) |
| adapter GND | J2-5 |
| J1-1 RS | LCD pin 4 (RS) |
| J1-2 E | LCD pin 6 (E) |
| J1-3, 4, 6, 7 | LCD pins 7, 8, 9, 10 (DB0 - DB3) |
| J1-8, 9, 11, 12 | LCD pins 11, 12, 13, 14 (DB4 - DB7) |
| GND J1-5 or J1-15 | LCD pin 1 (VSS) and LCD pin 5 (R/W) |
| 5 V J1-20 | LCD pin 2 (VDD) |
| contrast pot (10 k between 5 V and GND) wiper | LCD pin 3 (V0) |
| backlight, if fitted | LCD pins 15 (A) / 16 (K), with the module's resistor |

The LCD pin numbers are the usual 16-pin HD44780 order; check the module's own sheet (some 2 x 40 modules use another
connector order).

**Restriction**: the HD44780 has pull-up MOS transistors to its 5 V VCC on DB0 - DB7, RS and R/W (50 - 250 µA, p. 51).
While the FPGA is not configured its pins float, and these pull-ups pull them above 3.3 V into the bank's clamp diodes
(a few µA to 250 µA per pin). Small, but outside the XC7S25's input maximum (VCCO + 0.55 V); series resistors
(1 k - 2.2 k) in the LCD lines would limit it.

## 4. LCD timing (HD44780U, the limits the later designs keep)

The LCD is 2 x 40, 8-bit, write only (R/W tied to ground: fixed waits, no busy flag). Source: Hitachi's HD44780U data
sheet. The limits are the VCC 2.7 - 4.5 V column, stricter than the 5 V
module needs; `hdl/stage1`'s bench checks the LCD pins against them.

| item | data sheet | the board test used |
|---|---|---|
| power-on wait | > 15 ms after VCC 4.5 V, > 40 ms after 2.7 V (p. 45) | 100 ms after configuration |
| 1st 38h → 2nd | > 4.1 ms (p. 45) | 10 ms |
| 2nd 38h → 3rd | > 100 µs (p. 45) | 1 ms |
| other instructions, data writes | 37 µs at fosc 270 kHz (Table 6, p. 24 - 25); fosc min 190 kHz (p. 52): 53 µs | 120 µs |
| Clear display | no figure in Table 6 (Return home: 1.52 ms) | 5 ms |
| RS, DB set-up before E rises | tAS 60 ns, tDSW 195 ns (p. 49, VCC 2.7 - 4.5 V; p. 52 for 5 V is faster) | ≥ 1 µs |
| E high | PWEH 450 ns, tcycE 1000 ns | ≥ 1 µs, cycle ≥ 3 µs |
| RS, DB hold after E falls | tAH 20 ns, tH 10 ns | ≥ 1 µs |

Initialization: the data sheet's 8-bit "initialization by instruction" (Figure 23 "8-Bit Interface", p. 45). Input
levels: a 5 V module reads VIH1 ≥ 2.2 V (p. 51), so the 3.3 V LVCMOS outputs (8 mA, slow slew) are enough.
