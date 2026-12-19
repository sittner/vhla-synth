# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# flash_stub.tcl: Vivado's hardware commands as stubs for tclsh, so that check-s5cut runs hdl/boot/tools/flash.tcl's
# real "serve" loop without Vivado or a cable (s5cut.py selftest). The readback copies from an image: the file named in
# $env(S5CUT_FAKE_SRC_FILE) holds that image's path (the test changes it per request). $env(S5CUT_FAKE_ABSENT) = n:
# the first n looks at the chain find no device (the board's power cycle); $env(S5CUT_FAKE_DIE) = n: the process ends
# at the n-th range read, once per test (a session that dies; the mark file beside the source file). Usage: tclsh flash_stub.tcl FLASH_TCL MODE ARGS...
set ::looks 0
set ::reads 0
rename after _after
proc after {ms args} { _after 1 }
proc open_hw_manager {args} {}
proc close_hw_manager {args} {}
proc connect_hw_server {args} {}
proc disconnect_hw_server {args} {}
proc get_hw_targets {args} { return stub/target }
proc set_property {args} {}
proc get_property {name obj} {
  switch -- $name {
    PARAM.FREQUENCY { return 6000000 }
    PARAM.FREQUENCIES { return {6000000 3000000} }
    default { return stub.bit }
  }
}
proc open_hw_target {args} {}
proc close_hw_target {args} {}
proc get_hw_devices {args} {
  incr ::looks
  if {[info exists ::env(S5CUT_FAKE_ABSENT)] && $::looks <= $::env(S5CUT_FAKE_ABSENT)} { return "" }
  return xc7s25_0
}
proc current_hw_device {args} {}
proc refresh_hw_device {args} {}
proc get_hw_cfgmems {args} { return stub/cfgmem }
proc delete_hw_cfgmem {args} {}
proc get_cfgmem_parts {args} { return is25lp064a }
proc create_hw_cfgmem {args} {}
proc current_hw_cfgmem {args} { return stub/cfgmem }
proc create_hw_bitstream {args} {}
proc program_hw_devices {args} {}
proc readback_hw_cfgmem {args} {
  incr ::reads
  set mark $::env(S5CUT_FAKE_SRC_FILE).died
  if {[info exists ::env(S5CUT_FAKE_DIE)] && $::reads == $::env(S5CUT_FAKE_DIE) && ![file exists $mark]} {
    close [open $mark w]
    exit 3
  }
  array set o {}
  for {set i 0} {$i < [llength $args]} {incr i} {
    set a [lindex $args $i]
    if {$a in {-hw_cfgmem -format -offset -datacount -file}} { set o($a) [lindex $args [incr i]] }
  }
  set f [open $::env(S5CUT_FAKE_SRC_FILE)]; set src [string trim [read $f]]; close $f
  set f [open $src rb]; seek $f [expr {$o(-offset)}]; set d [read $f $o(-datacount)]; close $f
  set f [open $o(-file) wb]; puts -nonewline $f $d; close $f
}
set flash_tcl [lindex $argv 0]
set argv [lrange $argv 1 end]
source $flash_tcl
