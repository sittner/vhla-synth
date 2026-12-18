# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# HyperRAM board test (hdl/hyperram/README.md 4): non-project build to a bitstream.
# vivado -mode batch -nojournal -nolog -source build.tcl -tclargs <out dir>   (absolute path)
# Writes into <out dir>: hyperram_board.bit and the reports utilization.rpt, timing.rpt, io_timing.rpt, skew.rpt,
# drc.rpt, io.rpt, pins.rpt. No bitstream unless every setup / hold slack and the inputs' bus skew are met.
set out  [lindex $argv 0]
set here [file dirname [file normalize [info script]]]
set rtl  [file normalize $here/../rtl]
set bt   [file normalize $here/../../boardtest/rtl]
set part xc7s25ftgb196-1
set_param general.maxThreads 2
file mkdir $out
cd $out

read_vhdl -vhdl2008 [list $rtl/hyperram_pkg.vhd $rtl/hyperram_ctl.vhd $rtl/hyperram_rx.vhd $rtl/hyperram_pcm.vhd \
                          $rtl/hyperram_arb.vhd $rtl/hyperram.vhd $rtl/hyperram_io.vhd \
                          $bt/uart_tx.vhd $bt/uart_rx.vhd $here/memtest.vhd $here/hyperram_board.vhd]
read_xdc $here/board.xdc
synth_design -top hyperram_board -part $part
set_property CLOCK_DEDICATED_ROUTE FALSE [get_nets -of [get_pins -of [get_cells -hier -filter {REF_NAME == IBUF && NAME =~ *ib*}] -filter {DIRECTION == OUT}]]
opt_design
place_design
route_design

report_utilization -file utilization.rpt
report_timing_summary -max_paths 5 -file timing.rpt
report_drc -file drc.rpt
report_io -file io.rpt
# the HyperBus outputs, setup and hold, every port
report_timing -to [get_ports {hr_dq[*] hr_rwds hr_cs_n}] -delay_type min_max -max_paths 40 -nworst 1 -file io_timing.rpt

set f [open pins.rpt w]
puts $f [format "%-12s %-5s %-5s %s" port ball bank function]
foreach p [lsort [get_ports]] {
  set ball [get_property PACKAGE_PIN $p]
  set pp   [get_package_pins $ball]
  puts $f [format "%-12s %-5s %-5s %s" $p $ball [get_property BANK $pp] [get_property PIN_FUNC $pp]]
}
close $f

set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set whs [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold]]
set ows [get_property SLACK [get_timing_paths -to [get_ports {hr_dq[*] hr_rwds hr_cs_n}] -max_paths 1 -nworst 1 -setup]]
set ohs [get_property SLACK [get_timing_paths -to [get_ports {hr_dq[*] hr_rwds hr_cs_n}] -max_paths 1 -nworst 1 -hold]]
# the inputs' sampling skew: with a temporary input delay against the 3 x clock (after the checks above), each input's
# setup and hold slack differs from the others' only by its data and clock arrival at its ISERDESE2
set c3 [get_clocks -of_objects [get_pins -hier -filter {NAME =~ *i_s/CLK}]]
set_input_delay -clock [lindex $c3 0] -add_delay 0.0 [get_ports {hr_dq[*] hr_rwds}]
set f [open skew.rpt w]
set ss {}; set hs {}
foreach p [lsort [get_ports {hr_dq[*] hr_rwds}]] {
  set s1 [get_property SLACK [get_timing_paths -from $p -setup -max_paths 1 -nworst 1]]
  set h1 [get_property SLACK [get_timing_paths -from $p -hold -max_paths 1 -nworst 1]]
  lappend ss $s1; lappend hs $h1
  puts $f [format "%-10s setup slack %7.3f  hold slack %7.3f" $p $s1 $h1]
}
set sks [expr {[tcl::mathfunc::max {*}$ss] - [tcl::mathfunc::min {*}$ss]}]
set skh [expr {[tcl::mathfunc::max {*}$hs] - [tcl::mathfunc::min {*}$hs]}]
set bsk [expr {0.400 - max($sks, $skh)}]
puts $f [format "spread: late corner %.3f ns, early corner %.3f ns; bound 0.400 ns, slack %.3f ns" $sks $skh $bsk]
close $f
puts "board: worst setup slack $wns ns, worst hold slack $whs ns; HyperBus outputs setup $ows ns, hold $ohs ns; inputs' sampling skew late $sks ns, early $skh ns (bound 0.400)"
if {$wns < 0 || $whs < 0 || $bsk < 0} {
  puts "board: timing not met"
  exit 1
}
write_bitstream -force hyperram_board.bit
