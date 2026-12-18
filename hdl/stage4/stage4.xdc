# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# The fourth-stage top level's additions (hdl/stage4/README.md 5, 8.1), read after hdl/hyperram/board/board.xdc and
# hdl/stage1/stage1.xdc (unchanged, by reference).
#
# The audio pins: the four signal pins of J2 after the serial pins (J2-1 RxD E11, J2-2 TxD C10, J2-5 ground), read from
# the module's schematic (SCH-TE0890-01-25-1C.PDF: page 2 "A-Headers" J2 pin -> port, page 3 bank 14 port -> ball,
# paired by order, hdl/boardtest/README.md "Pins") and confirmed against Vivado's package data in reports/pins.rpt:
#   J2-3 PORT_H2 ball D12 IO_L8P_T1_D11_14     BCK
#   J2-4 PORT_H3 ball E13 IO_L10N_T1_D15_14    LRCK
#   J2-6 PORT_G0 ball F14 IO_L9N_T1_DQS_D13_14 DOUT (the DAC's DIN)
#   J2-7 PORT_G1 ball E12 IO_L7N_T1_D10_14     XSMT
# (J2-8 PORT_G2 stays free: docs/system.md 6.0.4 (a), the audio oscillator's clock-capable pin.) The D-functions are
# the BPI flash data pins, unused in the SPI x1 configuration (stage1.xdc: CONFIG_MODE SPIx1); bank 14 is 3.3 V.
set_property PACKAGE_PIN D12 [get_ports i2s_bck]
set_property PACKAGE_PIN E13 [get_ports i2s_lrck]
set_property PACKAGE_PIN F14 [get_ports i2s_dout]
set_property PACKAGE_PIN E12 [get_ports dac_xsmt]
set_property IOSTANDARD LVCMOS33 [get_ports {i2s_bck i2s_lrck i2s_dout dac_xsmt}]
set_property DRIVE 8 [get_ports {i2s_bck i2s_lrck i2s_dout dac_xsmt}]
set_property SLEW SLOW [get_ports {i2s_bck i2s_lrck i2s_dout dac_xsmt}]
# No I/O timing: BCK is clk / 32 (48 kHz) or clk / 48 (raw), DOUT and LRCK change in the clock in which BCK falls and
# the DAC takes them at BCK's rise, half a bit clock (16 or 24 clocks = 163 / 244 ns) later; the three pins come from
# registers on one clock (stage4_audio's pad registers), so their skew is the routing to three pads of one bank (a
# few ns) against that half period. The same reason as the LCD's in stage1.xdc.
set_false_path -to [get_ports {i2s_bck i2s_lrck i2s_dout dac_xsmt}]
