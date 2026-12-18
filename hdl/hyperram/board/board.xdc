# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# HyperRAM board test on the TE0890 (XC7S25-1FTGB196C): hdl/hyperram/README.md 4. Balls from the TE0890-01 schematic
# rev 25-1C page 3 (rendered and read 2026-12-03: CS0 P2, H_CLK N1, RWDS P4, H_RES P3, DQ0 P11, DQ1 P12, DQ2 N4,
# DQ3 P10, DQ4 P5, DQ5 N10, DQ6 N11, DQ7 P13), a te0890.xdc outside the repository and Vivado's package data (pins.rpt); the
# UART and LEDs as hdl/boardtest verified them. Banks 14 and 34 at 3.3 V.
set_property CFGBVS VCCO [current_design]
set_property CONFIG_VOLTAGE 3.3 [current_design]
set_property BITSTREAM.CONFIG.UNUSEDPIN Pullnone [current_design]

# 100 MHz oscillator on L5 (IO_25_34: not clock capable; CLOCK_DEDICATED_ROUTE FALSE in build.tcl)
set_property PACKAGE_PIN L5 [get_ports clk_100m]
set_property IOSTANDARD LVCMOS33 [get_ports clk_100m]
create_clock -period 10.000 -name clk_100m [get_ports clk_100m]

# UART 31 250 8N1 (PORT_H0 = E11 RxD, PORT_H1 = C10 TxD), LEDs D14 (red), C14 (green)
set_property PACKAGE_PIN E11 [get_ports uart_rxd]
set_property PACKAGE_PIN C10 [get_ports uart_txd]
set_property PACKAGE_PIN D14 [get_ports led1]
set_property PACKAGE_PIN C14 [get_ports led2]
set_property IOSTANDARD LVCMOS33 [get_ports {uart_rxd uart_txd led1 led2}]
set_property PULLUP true [get_ports uart_rxd]
set_property SLEW SLOW [get_ports {uart_txd led1 led2}]
set_false_path -to [get_ports {uart_txd led1 led2}]
set_false_path -from [get_ports uart_rxd]

# HyperRAM IS66WVH8M8BLL
set_property PACKAGE_PIN N1  [get_ports hr_ck]
set_property PACKAGE_PIN P2  [get_ports hr_cs_n]
set_property PACKAGE_PIN P3  [get_ports hr_rst_n]
set_property PACKAGE_PIN P4  [get_ports hr_rwds]
set_property PACKAGE_PIN P11 [get_ports {hr_dq[0]}]
set_property PACKAGE_PIN P12 [get_ports {hr_dq[1]}]
set_property PACKAGE_PIN N4  [get_ports {hr_dq[2]}]
set_property PACKAGE_PIN P10 [get_ports {hr_dq[3]}]
set_property PACKAGE_PIN P5  [get_ports {hr_dq[4]}]
set_property PACKAGE_PIN N10 [get_ports {hr_dq[5]}]
set_property PACKAGE_PIN N11 [get_ports {hr_dq[6]}]
set_property PACKAGE_PIN P13 [get_ports {hr_dq[7]}]
set_property IOSTANDARD LVCMOS33 [get_ports {hr_ck hr_cs_n hr_rst_n hr_rwds hr_dq[*]}]
set_property SLEW FAST [get_ports {hr_ck hr_cs_n hr_rwds hr_dq[*]}]
set_property DRIVE 8 [get_ports {hr_ck hr_cs_n hr_rst_n hr_rwds hr_dq[*]}]
# DQ and RWDS low while nobody drives (the read-word finder sees no RWDS edge outside a read's data)
set_property PULLDOWN true [get_ports {hr_rwds hr_dq[*]}]
set_property PULLUP true [get_ports hr_cs_n]

# ---- the HyperBus outputs (README 3.3) ----
# CK leaves an ODDR on clk: the forwarded clock
create_generated_clock -name hr_ck -source [get_pins u_io/o_ck/C] -multiply_by 1 [get_ports hr_ck]
# DQ, RWDS: an ODDR on clk270, each byte centred on its CK edge; the device needs tIS = tIH = 1.0 ns on both edges
# (data sheet p. 39 Table 10.3). Byte A (clk270 rising) belongs to CK's rise, byte B (falling) to CK's fall.
set_output_delay -clock hr_ck -max 1.0 [get_ports {hr_dq[*] hr_rwds}]
set_output_delay -clock hr_ck -min -1.0 [get_ports {hr_dq[*] hr_rwds}]
set_output_delay -clock hr_ck -clock_fall -max 1.0 -add_delay [get_ports {hr_dq[*] hr_rwds}]
set_output_delay -clock hr_ck -clock_fall -min -1.0 -add_delay [get_ports {hr_dq[*] hr_rwds}]
set_false_path -setup -rise_from [get_clocks -of_objects [get_pins {u_io/g[0].o_d/C}]] -fall_to [get_clocks hr_ck]
set_false_path -setup -fall_from [get_clocks -of_objects [get_pins {u_io/g[0].o_d/C}]] -rise_to [get_clocks hr_ck]
set_false_path -hold -rise_from [get_clocks -of_objects [get_pins {u_io/g[0].o_d/C}]] -rise_to [get_clocks hr_ck]
set_false_path -hold -fall_from [get_clocks -of_objects [get_pins {u_io/g[0].o_d/C}]] -fall_to [get_clocks hr_ck]
# CS#: low at least one clock before CK's first rise (tCSS >= 3 ns), high not before CK's last fall (tCSH >= 0)
set_output_delay -clock hr_ck -max 3.0 [get_ports hr_cs_n]
set_output_delay -clock hr_ck -clock_fall -min 0.0 -add_delay [get_ports hr_cs_n]
# (CS#'s ODDR has D1 = D2: nothing is launched by its falling edge)
set_false_path -fall_from [get_clocks -of_objects [get_pins u_io/o_cs/C]] -to [get_ports hr_cs_n]
# RESET#: microseconds (tRP, tRH)
set_false_path -to [get_ports hr_rst_n]

# ---- the HyperBus inputs: oversampled (six samples per clock), the byte chosen from RWDS's edge (README 3.3) ----
# No clock relation to time (the device's tCKD is 1 - 7 ns): the inputs are on a virtual clock asynchronous to the
# design. What the choice needs is that the nine inputs are sampled at the same instants: build.tcl measures their
# pin-to-sample skew (pin to ISERDESE2 against the 3 x clock's arrival there, both corners) into skew.rpt and stops
# above 0.40 ns (set_bus_skew does not take ports).
create_clock -name hr_rd -period 10.173
set_input_delay -clock hr_rd 0.0 [get_ports {hr_dq[*] hr_rwds}]
set_clock_groups -asynchronous -group [get_clocks hr_rd] -group [get_clocks -include_generated_clocks clk_100m]
