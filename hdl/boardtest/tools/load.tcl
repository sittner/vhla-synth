# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# Load the bitstream into the XC7S25's configuration RAM over JTAG (volatile: gone at power-off).
# xsdb load.tcl <bitstream>
# `connect` without a URL starts xsdb's own hw_server, which ends by itself after the disconnect.
# Only `fpga -file` (RAM). No flash, no eFuse command is used here, and none may be added.
set bit [lindex $argv 0]
connect
after 3000
puts [jtag targets]
set ids [targets -target-properties -filter {name =~ "xc7s25*"}]
if {[llength $ids] != 1} {
  puts "load: expected one xc7s25 on the JTAG chain, found [llength $ids]"
  exit 1
}
targets -set -filter {name =~ "xc7s25*"}
fpga -file $bit
# DONE: the configuration status read back after the load
set st [fpga -state]
puts "load: $st"
puts [fpga -config-status]
disconnect
if {![string match "*FPGA is configured*" $st]} {
  puts "load: not configured"
  exit 1
}
