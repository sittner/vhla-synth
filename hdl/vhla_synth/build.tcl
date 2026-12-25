# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# The full design's top level (hdl/vhla_synth/README.md 8): non-project build to a bitstream, two threads, no checkpoint.
# Constraints: hdl/hyperram/board/board.xdc (by reference), base.xdc (the LCD's and the flash's pins), audio.xdc (the
# audio pins), vhla_synth.xdc (the key matrix, the LEDs, the debug port) and the core's generated multicycle
# constraint (u_core/u_cpu).
# vivado -mode batch -nojournal -nolog -source build.tcl -tclargs <out dir> <gen dir> [<generics>]   (absolute paths)
#   <gen dir>: eprom_init_pkg.vhd, boot_rom_pkg.vhd, audio_out_coef_pkg.vhd,
#   mcp_gen.xdc, fcpu_prog_pkg.vhd (the flash CPU's program, hdl/flash_cpu/tools/bin2pkg.py); the
#   four chip-data packages (upd78312_tab_pkg, la32_gen_pkg, mb87126_rom_pkg, mb87137_rom_pkg) from the blocks' rtl/;
#   <generics>: e.g. "BUILD_ID=32'h1234abcd", for the build with the debug port also DEBUG_PORT=true. The build
#   identity is also the bitstream's user ID (its header and USERCODE: the release has no debug port to say it)
# Writes into <out dir>: vhla_synth_top.bit and the reports below.
set out  [lindex $argv 0]
set gen  [lindex $argv 1]
set gens [lindex $argv 2]
set here [file dirname [file normalize [info script]]]
set hdl  [file normalize $here/..]
set part xc7s25ftgb196-1
set_param general.maxThreads 2
file mkdir $out
cd $out

# the CPU tree (model/tools/cpuroot.py: $CPU_ROOT as the Makefile exports it, else where it lies)
set cpu [exec python3 [file normalize $hdl/..]/model/tools/cpuroot.py cpu]
set u $cpu/hdl/upd78312/rtl
set d $hdl/d550/rtl
set h $hdl/hyperram/rtl
set s $here/rtl
set f $hdl/flash_cpu/rtl
# the flash CPU: NEORV32 (hdl/ext/neorv32, not edited) into its own library, as hdl/flash_cpu/syn/synth.tcl
foreach n {package prim cpu_decompressor cpu_frontend cpu_control cpu_hwtrig cpu_counters cpu_alu_shifter
           cpu_alu_muldiv cpu_alu_bitmanip cpu_alu_fpu cpu_alu_cond cpu_alu_crypto cpu_alu_cfu cpu_alu cpu_lsu cpu_pmp
           cpu_trace cpu_regfile cpu} {
  read_vhdl -vhdl2008 -library neorv32 $hdl/ext/neorv32/rtl/core/neorv32_$n.vhd
}
read_vhdl -vhdl2008 [list $gen/fcpu_prog_pkg.vhd $f/fcpu_mem.vhd $f/fcpu_dbus.vhd $f/fcpu_neorv32.vhd $f/fcpu_spi.vhd \
  $f/fcpu_crc.vhd $f/fcpu_chan.vhd $f/fcpu_hr.vhd $f/fcpu_io.vhd $f/flash_cpu.vhd]
read_vhdl -vhdl2008 [list $u/upd78312_tab_pkg.vhd \
  $u/upd78312_dp.vhd $u/upd78312_seq.vhd $u/upd78312_biu.vhd $u/upd78312_ic.vhd $u/upd78312_sys.vhd \
  $u/upd78312_core.vhd $u/upd78312_periph_pkg.vhd $u/upd78312_serial.vhd $u/upd78312_ports.vhd $u/upd78312_mcu.vhd \
  $u/upd78312_extint.vhd $u/upd78312_tbase.vhd $u/upd78312_timer.vhd $u/upd78312_count.vhd $u/upd78312_adc.vhd $u/upd78312_chip.vhd \
  $d/d550_pkg.vhd $d/d550_bus.vhd $d/d550_card.vhd $d/d550_ga.vhd $d/d550_wrap.vhd \
  $h/hyperram_pkg.vhd $h/hyperram_ctl.vhd $h/hyperram_rx.vhd $h/hyperram_pcm.vhd $h/hyperram_arb.vhd $h/hyperram.vhd \
  $h/hyperram_io.vhd \
  $gen/boot_rom_pkg.vhd $hdl/boot/rtl/boot_spi.vhd $hdl/boot/rtl/boot.vhd \
  $hdl/la32/rtl/la32_gen_pkg.vhd $hdl/la32/rtl/la32_pkg.vhd $hdl/la32/rtl/la32.vhd $hdl/la32/rtl/la32_wrap.vhd \
  $hdl/mb87126/rtl/mb87126_rom_pkg.vhd $hdl/mb87126/rtl/mb87126_pkg.vhd $hdl/mb87126/rtl/mb87126.vhd $hdl/mb87126/rtl/mb87126_mem.vhd \
  $hdl/mb87137/rtl/mb87137_rom_pkg.vhd $hdl/mb87137/rtl/mb87137_pkg.vhd $hdl/mb87137/rtl/mb87137.vhd $hdl/mb87137/rtl/mb87137_lines.vhd \
  $gen/audio_out_coef_pkg.vhd $hdl/audio_out/rtl/audio_out.vhd \
  $hdl/vol_pot/rtl/vol_pot_table_pkg.vhd $hdl/vol_pot/rtl/vol_pot.vhd \
  $gen/eprom_init_pkg.vhd $s/vhla_synth_pkg.vhd $s/vhla_synth_mem.vhd $s/vhla_synth_pads.vhd $s/vhla_synth_lcd.vhd \
  $s/vhla_synth_clkgen.vhd $s/vhla_synth_snd.vhd $s/vhla_synth_audio.vhd $s/vhla_synth_dbg.vhd $s/vhla_synth_core.vhd \
  $s/vhla_synth_top.vhd]
read_xdc $hdl/hyperram/board/board.xdc
read_xdc $hdl/vhla_synth/base.xdc
read_xdc $hdl/vhla_synth/audio.xdc
read_xdc $here/vhla_synth.xdc
# NEORV32's register file into LUT RAM (the flash CPU's own constraint; checked by rfcheck.py after the build)
read_xdc -unmanaged $hdl/flash_cpu/syn/neorv32_rf.xdc
# the blocks kept as hierarchy (the per-block figures; the names the generated multicycle constraint names)
# (each generic its own -generic)
set gl {}
foreach g $gens { lappend gl -generic $g }
synth_design -top vhla_synth_top -part $part -flatten_hierarchy none {*}$gl
# the debug port (test only, u_core/g_dbg.u_dbg) is there exactly when it was asked for
set debug [expr {[lsearch $gens DEBUG_PORT=true] >= 0}]
set dbgc [get_cells -hier -filter {NAME =~ u_core/*u_dbg/* && IS_SEQUENTIAL}]
if {([llength $dbgc] > 0) != $debug} { puts "vhla_synth: debug port asked for: $debug, its registers: [llength $dbgc]"; exit 1 }
if {![regexp {BUILD_ID=32'h([0-9a-f]{8})} $gens -> bid]} { puts "vhla_synth: no BUILD_ID"; exit 1 }
set_property CLOCK_DEDICATED_ROUTE FALSE [get_nets -of [get_pins -of [get_cells -hier -filter {REF_NAME == IBUF && NAME =~ *ib*}] -filter {DIRECTION == OUT}]]
# the CPU core's one constraint (two-phase.md 1.2), generated from phases.txt for this design's instance path
source $gen/mcp_gen.xdc
# the configuration flash's legs (vhla_synth.xdc) must have found the flash CPU's SPI registers
set spic [get_cells -hierarchical -filter {NAME =~ u_core/*u_fcpu/u_io/u_spi/u_spi/sck_q_reg || NAME =~ u_core/*u_fcpu/u_io/u_spi/u_spi/cs_q_reg || NAME =~ u_core/*u_fcpu/u_io/u_spi/u_spi/mosi_q_reg}]
if {[llength $spic] != 3} { puts "vhla_synth: the flash CPU's SPI registers not found ([llength $spic] of 3): the flash's timing would be unconstrained"; exit 1 }
set nen [llength [mcp_en]]
puts "vhla_synth: multicycle set: $nen cells"
opt_design
place_design
route_design

report_utilization -file utilization.rpt
report_utilization -hierarchical -hierarchical_depth 4 -file util_hier.rpt
report_utilization -hierarchical -hierarchical_depth 6 -file util_hier6.rpt
report_timing_summary -max_paths 5 -file timing.rpt
check_timing -verbose -file check_timing.rpt
report_drc -file drc.rpt
report_io -file io.rpt
report_timing -to [get_ports {hr_dq[*] hr_rwds hr_cs_n}] -delay_type min_max -max_paths 40 -nworst 1 -file io_timing.rpt
# the flash (base.xdc): S#, DQ0 out, DQ1 in, the SCK register to STARTUPE2's USRCCLKO
set spi [concat [get_timing_paths -to [get_ports {spi_cs_n spi_mosi}] -delay_type min_max -max_paths 4] \
                [get_timing_paths -from [get_ports spi_miso] -delay_type min_max -max_paths 2] \
                [get_timing_paths -to [get_pins u_su/USRCCLKO] -delay_type min_max -max_paths 2]]
report_timing -of_objects $spi -file spi_timing.rpt
set f [open snd_brams.rpt w]
foreach c [lsort [get_cells -hier -filter {PRIMITIVE_TYPE =~ BMEM.*.* && (NAME =~ *u_snd* || NAME =~ *u_dbg* || NAME =~ *u_au*)}]] {
  puts $f "$c [get_property REF_NAME $c] WRITE_MODE_A=[get_property WRITE_MODE_A $c] WRITE_MODE_B=[get_property WRITE_MODE_B $c]"
}
close $f
set f [open brams.txt w]
foreach c [lsort [get_cells -hier -filter {PRIMITIVE_TYPE =~ BMEM.*.*}]] {
  set l "$c [get_property REF_NAME $c]"
  foreach p [list_property $c] {
    if {[regexp {^INITP?_[0-9A-F][0-9A-F]$} $p]} { append l " $p=[get_property $p $c]" }
  }
  puts $f $l
}
close $f
set en [mcp_en]
report_timing -from $en -to $en -max_paths 3 -file timing_en.rpt
# docs/system.md 8.2 (a): the core's address register CA through bus_a and d550_bus's decode into its wait register
# wt_q and the HyperRAM request (hq, ha): one clock
set ca  [get_cells -regexp {u_core/u_cpu/mcu/core/biu/ca_reg(\[[0-9]+\])?}]
set wtq [get_cells -regexp {u_core/u_d550/bus0/(wt_q|hq|hw|ha|hd)_reg(\[[0-9]+\])?}]
report_timing -from $ca -to $wtq -max_paths 10 -nworst 1 -file obligation_a.rpt
# (a path a planted fault removed, e.g. bus_wait tied low: "none" instead of an error)
proc slack_of {paths} { if {[llength $paths] == 0} { return none }; return [get_property SLACK [lindex $paths 0]] }
set oa [slack_of [get_timing_paths -from $ca -to $wtq -max_paths 1 -nworst 1 -setup]]
set oah [slack_of [get_timing_paths -from $ca -to $wtq -max_paths 1 -nworst 1 -hold]]
set wq  [get_cells -regexp {u_core/u_d550/bus0/wt_q_reg}]
set cs  [get_cells -regexp {u_core/u_cpu/mcu/core/biu/cs_reg(\[[0-9]+\])?}]
report_timing -from $wq -to $cs -max_paths 3 -nworst 1 -file wait_path.rpt
set wp  [slack_of [get_timing_paths -from $wq -to $cs -max_paths 1 -nworst 1 -setup]]

# the debug port: its registers' worst setup slack
if {$debug} {
  set dbgc [get_cells -hier -filter {NAME =~ u_core/*u_dbg/* && IS_SEQUENTIAL}]
  set dbs [slack_of [get_timing_paths -to $dbgc -max_paths 1 -nworst 1 -setup]]
}
# the flash CPU: its registers' worst setup slack, and the worst path's ends (which block it is in)
set fcc [get_cells -hier -filter {NAME =~ u_core/*u_fcpu/* && IS_SEQUENTIAL}]
if {[llength $fcc] == 0} { puts "vhla_synth: no register of the flash CPU found (u_core/*u_fcpu)"; exit 1 }
set fcs [slack_of [get_timing_paths -to $fcc -max_paths 1 -nworst 1 -setup]]
report_timing -to $fcc -max_paths 5 -nworst 1 -file fcpu_timing.rpt
set wp1 [get_timing_paths -max_paths 1 -nworst 1 -setup]
puts "vhla_synth: the worst setup path from [get_property STARTPOINT_PIN $wp1] to [get_property ENDPOINT_PIN $wp1]"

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
set ens [get_property SLACK [get_timing_paths -from $en -to $en -max_paths 1 -nworst 1 -setup]]
set ows [get_property SLACK [get_timing_paths -to [get_ports {hr_dq[*] hr_rwds hr_cs_n}] -max_paths 1 -nworst 1 -setup]]
set ohs [get_property SLACK [get_timing_paths -to [get_ports {hr_dq[*] hr_rwds hr_cs_n}] -max_paths 1 -nworst 1 -hold]]
# the inputs' sampling skew (hdl/hyperram/board/build.tcl, unchanged): with a temporary input delay against the 3 x
# clock (after the checks above), each input's setup and hold slack differs from the others' only by its data and
# clock arrival at its ISERDESE2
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
puts [expr {$debug ? "vhla_synth: the debug port's registers setup $dbs ns" : "vhla_synth: no debug port"}]
puts "vhla_synth: the flash CPU's registers setup $fcs ns"
puts "vhla_synth: worst setup slack $wns ns, worst hold slack $whs ns; the core's multicycle set $ens ns; 8.2 (a) CA -> wt_q / hq / ha setup $oa ns, hold $oah ns; wt_q -> cs $wp ns; HyperBus outputs setup $ows ns, hold $ohs ns; inputs' sampling skew late $sks ns, early $skh ns (bound 0.400)"
if {$wns < 0 || $whs < 0 || $bsk < 0} {
  puts "vhla_synth: timing not met"
  exit 1
}
set_property BITSTREAM.CONFIG.USERID [string toupper $bid] [current_design]
write_bitstream -force vhla_synth_top.bit
