# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# The flash CPU (NEORV32) out of context on the XC7S25 at 98.304 MHz (tools/syn.sh; hdl/flash_cpu/README.md 3).
# vivado -mode batch -source synth.tcl -tclargs <run dir> <top> <generics> <neorv32 files> -- <work files>
#   generics: a Tcl list "C=1 E=0 WORDS=2560" (passed to synth_design -generic); neorv32 files go into library
#   neorv32; work files are VHDL, in compile order.
# Synthesis, placement and routing as the project's other blocks (hdl/upd78312/syn/synth.tcl, hdl/hyperram/syn); the
# reports and one line "SYN <top> <generics> LUT <n> LUTRAM <n> FF <n> RAMB36 <n> RAMB18 <n> DSP <n> WNS <ns> WHS <ns>".
set run [lindex $argv 0]
set top [lindex $argv 1]
set gen [lindex $argv 2]
set rest [lrange $argv 3 end]
set sep [lsearch $rest --]
set neo [lrange $rest 0 [expr {$sep - 1}]]
set src [lrange $rest [expr {$sep + 1}] end]
file mkdir $run
cd $run
set_param general.maxThreads 2
create_project -in_memory -part xc7s25ftgb196-1
foreach f $neo { read_vhdl -vhdl2008 -library neorv32 $f }
foreach f $src { read_vhdl -vhdl2008 $f }
read_xdc [file join [file dirname [info script]] clk.xdc]
read_xdc -unmanaged [file join [file dirname [info script]] neorv32_rf.xdc]
set g {}
foreach kv $gen { lappend g -generic $kv }
synth_design -top $top -part xc7s25ftgb196-1 -mode out_of_context {*}$g
opt_design
place_design
route_design
report_utilization -file utilization.rpt
report_utilization -hierarchical -file util_hier.rpt
report_timing_summary -max_paths 5 -file timing.rpt
set u [report_utilization -return_string]
regexp {Slice LUTs\*?\s*\|\s*(\d+)} $u -> lut
regexp {LUT as Memory\s*\|\s*(\d+)} $u -> lutram
regexp {Slice Registers\s*\|\s*(\d+)} $u -> ff
regexp {RAMB36/FIFO\*?\s*\|\s*(\d+)} $u -> b36
regexp {RAMB18\s*\|\s*(\d+)} $u -> b18
regexp {DSPs\s*\|\s*(\d+)} $u -> dsp
set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set whs [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold]]
if {$wns eq ""} { set wns "none" }
if {$whs eq ""} { set whs "none" }
set fh [open summary.txt w]
puts $fh "SYN $top [join $gen ,] LUT $lut LUTRAM $lutram FF $ff RAMB36 $b36 RAMB18 $b18 DSP $dsp WNS $wns WHS $whs"
close $fh
puts "SYN $top [join $gen ,] LUT $lut LUTRAM $lutram FF $ff RAMB36 $b36 RAMB18 $b18 DSP $dsp WNS $wns WHS $whs"
