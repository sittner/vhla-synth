# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# The additions of the full design's top level (hdl/vhla_synth/README.md 5, 8.1), read after hdl/hyperram/board/board.xdc,
# hdl/stage1/stage1.xdc and hdl/stage4/stage4.xdc (unchanged, by reference).
#
# The pins: free signal pins of the 2.54 mm outline (docs/system.md 6.0.4 (c)), read from the module's schematic
# (SCH-TE0890-01-25-1C.PDF: page 2 "A-Headers" J1 / J2 pin -> port, page 3 banks 34 / 14 port -> ball, rendered at
# 400 dpi and paired by order, hdl/boardtest/README.md "Pins") and confirmed against Vivado's package data in
# the pin report of the full design's build (now build/hdl/vhla_synth/reports, never committed). The key matrix (docs/system.md 7.4.3: S0-S4 direct, the returns through a 74HC165 on the carrier)
# next to the LCD on J1, its 74HC165's clock and data, the LEDs and the debug port on J2:
#   J1-13 PORT_C2 ball H3  IO_L13N_T2_MRCC_34   S0
#   J1-14 PORT_C3 ball J3  IO_L17N_T2_34        S1
#   J1-16 PORT_D0 ball K3  IO_L16N_T2_34        S2
#   J1-17 PORT_D1 ball L2  IO_L22N_T3_34        S3
#   J1-18 PORT_D2 ball M2  IO_L19N_T3_VREF_34   S4
#   J1-19 PORT_D3 ball M4  IO_L23N_T3_34        the '165's SH/LD
#   J2-16 PORT_E0 ball J12 IO_L17N_T2_D29_14    the '165's CLK
#   J2-17 PORT_E1 ball M14 IO_L21N_T3_DQS_D22_14  the '165's QH (in, pulled up: no carrier reads FFH, no key)
#   J2-8  PORT_G2 ball F11 IO_L12N_T1_MRCC_14   LED CHASE (P0.0): an ordinary output (the N pin of a clock-capable
#                                                pair; its P pin G11 carries nothing of the design)
#   J2-12 PORT_F1 ball J13 IO_L18P_T2_D28_14    LED MONO (P0.1)
#   J2-13 PORT_F2 ball L12 IO_L16P_T2_CSI_B_14  LED MIDI (P0.2)
#   J9-5  FTDI_2  ball A5  IO_L4N_T0_34         dbg_tx: the debug port (test only). The
#                                                module's header J9 (6 pins, 2.54 mm; drawn as a
#                                                crossed-out placeholder in the schematic, mounted on the module used):
#                                                J9-1 GND, J9-2 FTDI_0 (A13), J9-3 +5 V, J9-4 FTDI_1 (A12), J9-5 FTDI_2
#                                                (A5), J9-6 FTDI_3 (B5), each FTDI net through 330 ohm (R13-R16) to its
#                                                ball (the module's schematic, page 2 "A-Headers" for J9
#                                                and R13-R16, page 3 for A5 = IO_L4N_T0_34; bank 34's VCCO on the 3.3 V
#                                                net there: LVCMOS33 fits). The 330 ohm in series: with a cable and an
#                                                adapter input of about 100 pF, RC = 33 ns against a bit of 1.09 us
#                                                (918.7 kbit/s): no concern. J9-3 carries the board's 5 V: the debug
#                                                adapter can feed the board through the same header.
#   J2-18 PORT_E2 ball K12 IO_L19N_T3_D25_VREF_14  pfail_n: the flash CPU's power-fail input (docs/system.md 7.4.2 "The
#                                                power-fail input"): LVCMOS33 with the pin's
#                                                internal pull-up (open = supply good); the carrier's supervisor pulls it
#                                                low through a Schottky diode. Synchronised and filtered (1 ms) inside
#                                                flash_cpu: no I/O timing
#   J2-9  PORT_G3 ball H12 IO_L13N_T2_MRCC_14   vol_pot: the carrier's volume pot, the MCP6561's duty cycle
#                                                (docs/system.md 9.3 row 16): LVCMOS33 with the
#                                                pin's internal pull-up (open = full volume); synchronised and measured
#                                                in vol_pot over whole periods of at least 21 ms: no I/O timing
# Left free: J2-11 PORT_F0 (H13, IO_L14P_T2_SRCC_14: the clock-capable P pin kept for the audio oscillator,
# docs/system.md 6.0.4 (a)), J2-14 PORT_F3 (L14, DOUT_CSO_B: not
# for an input that something drives during configuration), J2-19 PORT_E3 (M12). Bank 34 and bank 14 are 3.3 V.
# The VREF pins (M2, K12) are plain I/O with LVCMOS33 (no internal VREF used); CSI_B (L12) is a configuration pin only
# in the parallel modes (stage1.xdc: SPI x1), so a user output after configuration.
set_property PACKAGE_PIN H3  [get_ports {key_s[0]}]
set_property PACKAGE_PIN J3  [get_ports {key_s[1]}]
set_property PACKAGE_PIN K3  [get_ports {key_s[2]}]
set_property PACKAGE_PIN L2  [get_ports {key_s[3]}]
set_property PACKAGE_PIN M2  [get_ports {key_s[4]}]
set_property PACKAGE_PIN M4  [get_ports key_ld_n]
set_property PACKAGE_PIN J12 [get_ports key_clk]
set_property PACKAGE_PIN M14 [get_ports key_q]
set_property PACKAGE_PIN F11 [get_ports led_chase]
set_property PACKAGE_PIN J13 [get_ports led_mono]
set_property PACKAGE_PIN L12 [get_ports led_midi]
set_property PACKAGE_PIN A5  [get_ports dbg_tx]
set_property PACKAGE_PIN K12 [get_ports pfail_n]
set_property PACKAGE_PIN H12 [get_ports vol_pot]
set_property IOSTANDARD LVCMOS33 [get_ports {key_s[*] key_ld_n key_clk key_q led_chase led_mono led_midi dbg_tx pfail_n vol_pot}]
set_property DRIVE 8 [get_ports {key_s[*] key_ld_n key_clk led_chase led_mono led_midi dbg_tx}]
set_property SLEW SLOW [get_ports {key_s[*] key_ld_n key_clk led_chase led_mono led_midi dbg_tx}]
set_property PULLUP TRUE [get_ports {key_q pfail_n vol_pot}]
# No I/O timing, each for a stated reason:
# - the scan lines, the LEDs, the debug port: levels for milliseconds or bits of 1.09 us (the LCD's reason in
#   stage1.xdc);
# - the 74HC165: SH/LD and CLK come from registers of d550_keys; QH is sampled by the edge that raises CLK, 12 clocks
#   (122 ns) behind the CLK rise that put the bit out, against t_co + the '165's t_pd + the input's set-up (about 6 +
#   88 + 2 ns at 25 C, 6 + 111 + 2 at 85 C: hdl/d550/README.md 1.4). QH is not synchronised: it changes only behind the
#   CLK edges the FPGA makes (a two-flop synchroniser would take 20 ns of that margin), so the sampling register sees a
#   settled level when the carrier's part meets its t_pd.
# - vol_pot: asynchronous, through vol_pot's two-register synchroniser (ASYNC_REG); one clock of uncertainty per edge
#   against windows of 2 million clocks.
set_false_path -to [get_ports {key_s[*] key_ld_n key_clk led_chase led_mono led_midi dbg_tx}]
set_false_path -from [get_ports {key_q pfail_n vol_pot}]
# The configuration flash's timing (moved here from hdl/stage1/stage1.xdc: its master is the flash CPU's; the reasons and the budget are stage1.xdc's text and hdl/boot/README.md 2): the SCK
# register to USRCCLKO 6 ns; S# and DQ0 from their registers to the pads 10 ns; DQ1 from its pad 8 ns. build.tcl
# refuses a build in which these registers are not found (a renamed instance must not drop the constraint).
set_max_delay -datapath_only -from [get_cells -hierarchical -filter {NAME =~ u_core/*u_fcpu/u_io/u_spi/u_spi/sck_q_reg}] -to [get_pins u_su/USRCCLKO] 6.0
set_max_delay -datapath_only -from [get_cells -hierarchical -filter {NAME =~ u_core/*u_fcpu/u_io/u_spi/u_spi/cs_q_reg || NAME =~ u_core/*u_fcpu/u_io/u_spi/u_spi/mosi_q_reg}] \
  -to [get_ports {spi_cs_n spi_mosi}] 10.0
set_max_delay -datapath_only -from [get_ports spi_miso] 8.0
# The configuration clock (for the power-cut campaign's shorter power-on): the
# FPGA reads its bitstream from the flash at CONFIGRATE MHz (master SPI x1: the board allows x1 only, HOLD# and W# at
# 3.3 V; stage1.xdc). At the default (about 3 MHz) the configuration took about 3.4 s of the 5.2 s to the banner. 26 MHz
# nominal: about 0.4 s for the XC7S25's bitstream. The bound: the internal oscillator's tolerance ([O]: +/- 50 % from
# memory of the Spartan-7 data sheet DS189, FMCCKTOL; no copy in the tree) gives at most 39 MHz at 26, under the ISSI
# part's READ (03H) limit of 50 MHz (data sheet Rev. A18) and the Micron part's 54 MHz with room; 33 would give up to
# 49.5 MHz, on the limit, for 0.08 s less
set_property BITSTREAM.CONFIG.CONFIGRATE 26 [current_design]
