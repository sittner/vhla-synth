# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# Gate 4: the LA32 core (la32_wrap: the core with its memories), out of context on the XC7S25, 98.304 MHz.
# vivado -mode batch -source synth.tcl -tclargs <run dir> <rtl dir>   (absolute paths)
# Synthesis, the cost attribution after opt_design (cost.rpt: the LUTs in the fan-in cone of each register group, as the
# chorus's former cost.tcl, deleted with per-block synthesis), placement and routing; the reports are written into the run directory.
set run  [lindex $argv 0]
set rtl  [lindex $argv 1]
file mkdir $run
cd $run
set_part xc7s25ftgb196-1
read_vhdl -vhdl2008 [list $rtl/la32_gen_pkg.vhd $rtl/la32_pkg.vhd $rtl/la32.vhd $rtl/la32_wrap.vhd]
read_xdc [file join [file dirname [info script]] clk.xdc]
synth_design -top la32_wrap -part xc7s25ftgb196-1 -mode out_of_context
opt_design

# ---- cost attribution (cones overlap where logic is shared; 'own' counts a LUT for the first group whose cone holds it)
set f [open cost.rpt w]
set total [llength [get_cells -hier -filter {REF_NAME =~ LUT*}]]
puts $f "total LUT cells (post-opt) $total"
set groups {
  acc       {core/acc_reg*}
  words     {core/words_reg*}
  A         {core/ar_reg*}
  M         {core/mr_reg*}
  E         {core/er_reg*}
  L         {core/lr_reg*}
  dsp       {core/*DSP* core/prod*}
  flags     {core/st0_reg* core/st1_reg* core/t14c_reg* core/l3c_reg* core/l4c_reg* core/zs_reg* core/z1_reg* core/z2_reg* core/smc_reg* core/t31_reg*}
  glue_fl   {core/fl_reg* core/t45_reg* core/t44_reg*}
  pcm       {core/ph_reg* core/pa_reg* core/end1_reg* core/end2_reg* core/pd1_reg* core/pd2_reg* core/pgot* core/pptr* core/late*}
  copies    {core/ctrl_reg* core/wave_reg* core/rw0_reg* core/rw1_reg*}
  exp_pipe  {core/pwlo_reg* core/pwhi_reg*}
  persist   {core/w46_reg* core/sm0_reg* core/sm1_reg* core/sm2_reg* core/intf_reg* core/intv_reg* core/cr0_reg* core/cr1_reg* core/cr3_reg* core/latch_l_reg* core/rcen_reg* core/rcsel_reg* core/sflip_reg*}
  ring      {core/rs_reg* core/bank_reg* core/ringm*}
  control   {core/uw_reg* core/clk_n_reg* core/slot_reg* core/run_reg* core/rf_prev* core/ls_prev* core/st_prev* core/pow_prev*}
  rams      {core/*rfm* core/*stm* core/*TROM* core/rf_q* core/st_q* core/pow_q* core/ls_qq* core/*UROM*}
}
set seen {}
foreach {name pat} $groups {
  set cells [get_cells -quiet -filter {IS_SEQUENTIAL || REF_NAME =~ RAM* || REF_NAME =~ DSP*} $pat]
  if {[llength $cells] == 0} { puts $f "$name: no cells"; continue }
  set pins [get_pins -quiet -of_objects $cells -filter {DIRECTION == IN && !IS_CLOCK}]
  set cone [get_cells -quiet [all_fanin -quiet -flat -only_cells $pins] -filter {REF_NAME =~ LUT*}]
  set own 0
  foreach c $cone { if {[lsearch -exact $seen $c] < 0} { lappend seen $c; incr own } }
  set nff [llength [get_cells -quiet $cells -filter {REF_NAME =~ FD*}]]
  puts $f "$name: [llength $cells] cells ($nff FF), cone [llength $cone] LUTs, own $own"
}
puts $f "LUTs in no cone above: [expr {$total - [llength $seen]}]"
close $f
report_utilization -file utilization_opt.rpt

place_design -directive ExtraTimingOpt
phys_opt_design -directive AggressiveExplore
route_design -directive AggressiveExplore
phys_opt_design -directive AggressiveExplore
report_utilization -file utilization.rpt
report_utilization -hierarchical -file utilization_hier.rpt
report_timing_summary -max_paths 10 -file timing.rpt
# the worst path into each register group (where the slack is spent)
set f [open paths.rpt w]
foreach {name pat} {A core/ar_reg* M core/mr_reg* E core/er_reg* L core/lr_reg* acc core/acc_reg* words core/words_reg* flags {core/st0_reg* core/st1_reg* core/t14c_reg* core/l3c_reg* core/l4c_reg* core/zs_reg* core/z1_reg* core/z2_reg* core/smc_reg* core/t31_reg*} glue {core/fl_reg* core/t45_reg* core/t44_reg* core/ph_reg* core/pa_reg* core/end1_reg* core/end2_reg*} intv {core/intv_reg* core/intf_reg*} rams {core/rfm_reg* core/stm_reg* core/*TROM*} ctrl {core/uw_reg* core/clk_n_reg* core/slot_reg*} pipe {core/pwlo_reg* core/pwhi_reg* core/w46_reg* core/rs_reg* core/sm0_reg* core/sm1_reg* core/sm2_reg*}} {
  set c [get_cells -quiet $pat]
  if {[llength $c] == 0} { puts $f "$name: no cells"; continue }
  set p [get_timing_paths -quiet -to $c -max_paths 1]
  if {[llength $p] == 0} { puts $f "$name: no path"; continue }
  puts $f "$name: slack [get_property SLACK $p] from [get_property STARTPOINT_PIN $p] to [get_property ENDPOINT_PIN $p] levels [get_property LOGIC_LEVELS $p]"
}
set dsp [get_cells -quiet -hier -filter {REF_NAME =~ DSP*}]
set uwc [get_cells -quiet core/uw_reg*]
foreach {name p} [list into_dsp [get_timing_paths -quiet -to $dsp -max_paths 1] \
                       from_dsp [get_timing_paths -quiet -from $dsp -max_paths 1] \
                       from_uw  [get_timing_paths -quiet -from $uwc -max_paths 1]] {
  if {[llength $p] == 0} { puts $f "$name: no path"; continue }
  puts $f "$name: slack [get_property SLACK $p] from [get_property STARTPOINT_PIN $p] to [get_property ENDPOINT_PIN $p] levels [get_property LOGIC_LEVELS $p]"
}
close $f
write_checkpoint -force routed.dcp
