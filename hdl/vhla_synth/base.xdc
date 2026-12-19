# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# The LCD's and the configuration flash's pins on the TE0890, for vhla_synth_top and stage1_top. Read after hdl/hyperram/board/board.xdc, which is
# taken over unchanged (the oscillator, the UART = MIDI pins E11 / C10, the LEDs D14 / C14, the HyperRAM's balls, its
# I/O timing and the clock groups; unused pins without pull): both top levels keep that design's port and instance names.
# Here: the LCD pins as the board test's constraints had them (hdl/boardtest/README.md 2;
# seen working on the board 2026-12-03; docs/system.md 6.0.4 (c)).

# LCD (HD44780, 8 bit, write only; R/W at ground on the module), J1 in the LCD connector's order
set_property PACKAGE_PIN A2 [get_ports lcd_rs]
set_property PACKAGE_PIN C4 [get_ports lcd_e]
set_property PACKAGE_PIN D4 [get_ports {lcd_db[0]}]
set_property PACKAGE_PIN A3 [get_ports {lcd_db[1]}]
set_property PACKAGE_PIN B2 [get_ports {lcd_db[2]}]
set_property PACKAGE_PIN C1 [get_ports {lcd_db[3]}]
set_property PACKAGE_PIN D2 [get_ports {lcd_db[4]}]
set_property PACKAGE_PIN F1 [get_ports {lcd_db[5]}]
set_property PACKAGE_PIN F3 [get_ports {lcd_db[6]}]
set_property PACKAGE_PIN F4 [get_ports {lcd_db[7]}]
set_property IOSTANDARD LVCMOS33 [get_ports {lcd_rs lcd_e lcd_db[*]}]
set_property DRIVE 8 [get_ports {lcd_rs lcd_e lcd_db[*]}]
set_property SLEW SLOW [get_ports {lcd_rs lcd_e lcd_db[*]}]
# the LCD's timing is microseconds against 10 ns clocks (the gate array's sender, hdl/d550): no I/O timing
set_false_path -to [get_ports {lcd_rs lcd_e lcd_db[*]}]

# The configuration flash (U6, Micron N25Q064A13ESE40F; hdl/boot/README.md 2): S# on C11 (IO_L6P_T0_FCS_B_14), DQ0 on
# B11 (IO_L1P_T0_D00_MOSI_14), DQ1 on B12 (IO_L1N_T0_D01_DIN_14), HOLD# and W# at 3.3 V on the module; the clock on
# CCLK (A8) through STARTUPE2's USRCCLKO (the top levels' u_su). The pins are ordinary I/O after the configuration (master
# SPI x1, no persist).
set_property CONFIG_MODE SPIx1 [current_design]
set_property BITSTREAM.CONFIG.SPI_BUSWIDTH 1 [current_design]
set_property PACKAGE_PIN C11 [get_ports spi_cs_n]
set_property PACKAGE_PIN B11 [get_ports spi_mosi]
set_property PACKAGE_PIN B12 [get_ports spi_miso]
set_property IOSTANDARD LVCMOS33 [get_ports {spi_cs_n spi_mosi spi_miso}]
set_property DRIVE 8 [get_ports {spi_cs_n spi_mosi}]
set_property SLEW FAST [get_ports {spi_cs_n spi_mosi}]
# The timing of the SPI master boot_spi (hdl/boot/README.md 2), which stage 1 does not drive its pins with (stage1_core
# ties spi_* to constants) and the full design's flash CPU does (fcpu_spi's u_spi): SCK = clk / 4, S#, DQ0 and SCK from
# boot_spi's registers, DQ1 straight into its shift register; the flash's figures from its data sheet p. 70 (tDVCH 2 ns, tCHDX 3 ns, tSLCH / tCHSH 4 ns, tCLQV 7 ns, tCLQX 1 ns). STARTUPE2's path from USRCCLKO to
# the CCLK pad has no timing arc in the tools, so each leg is bounded by a maximum delay from its register and the
# budget is a sum over the legs (README 2): the SCK register to USRCCLKO 6 ns; S# and DQ0 from their registers to the
# pads 10 ns; DQ1 from its pad to the register that takes it 8 ns. With the pad-to-CCLK delay assumed <= 10 ns ([O]):
# DQ1 taken 40.7 ns behind the fall that put the bit out >= 6 + 10 + 7 + 1 (board) + 8 = 32 ns; DQ0 set up 20.3 ns
# before the rise the flash sees, held 20.3 - (6 + 10) - 3 = 1.3 ns at the least.
# The full design constrains the flash CPU's SPI master with these figures (hdl/vhla_synth/vhla_synth.xdc); stage 1 has no SPI master
# (its spi_* ports idle), so no set_max_delay stands here.
