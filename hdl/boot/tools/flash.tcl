# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# The configuration flash's files and programming (hdl/boot/README.md 9). Vivado batch:
#   vivado -mode batch -source flash.tcl -tclargs images OUT_DIR BITFILE DATA.bin BLANK.bin
#       offline (no hardware): write_cfgmem for the module's flash (n25q64-3.3v-spi-x1_x2_x4, SPI x1, 8 MiB):
#       flash_data.mcs        the data area only: DATA.bin from 200000H up (nothing below)
#       flash_data_blank.mcs  BLANK.bin (FFH) from 200000H up: the directory erased, the boot ROM's "no images"
#       flash_full.mcs        BITFILE at 0 and DATA.bin at 200000H: the complete flash image for later
#   vivado -mode batch -source flash.tcl -tclargs program MCS      (THE HARDWARE: ask the board's owner
#       first; make boot-flash-data / boot-flash-full check the file's address range before they call it)
#       erases, programs and verifies only the sectors the file covers: PROGRAM.ADDRESS_RANGE {use_file} ("Use only the
#       address space required by the memory configuration file to erase, blank check, program, and verify":
#       Vivado 2026.1 doc/eng/man/program_hw_cfgmem, lines 32-40)
#   vivado -mode batch -source flash.tcl -tclargs verify MCS       (THE HARDWARE) verify only: no erase, no program
#   vivado -mode batch -source flash.tcl -tclargs data OUT.mcs DATA.bin   offline: one more data-area file
#   vivado -mode batch -source flash.tcl -tclargs bit OUT.mcs BITFILE     offline: the bitstream alone at 0 (the data
#       area untouched when programmed: flashguard.py bit)
#   vivado -mode batch -source flash.tcl -tclargs readback OUT.bin OFFSET COUNT [OUT.bin OFFSET COUNT ...]   (THE
#       HARDWARE, read only; added for the power-cut campaign, hdl/vhla_synth/tools/s5cut.py; one triple of 5 MiB
#       took 98 s): COUNT bytes from flash
#       address OFFSET (hex with 0x) into the raw file OUT.bin (readback_hw_cfgmem -format bin): the programming core
#       is loaded into the FPGA first (the running design is gone: a power cycle or "reboot" brings it back); no
#       erase, no program
#   vivado -mode batch -source flash.tcl -tclargs reboot            (THE HARDWARE) JPROGRAM: the FPGA configures itself
#       from the flash (boot_hw_device), as at power-up but with the flash already powered
set mode [lindex $argv 0]
set part is25lp064a-spi-x1_x2_x4   ;# the board has an ISSI IS25LP064A (JEDEC 9D 60 17, read 2026-12-04), not the schematic's N25Q064A
if {$mode eq "images"} {
  set out [lindex $argv 1]; set bit [lindex $argv 2]; set data [lindex $argv 3]; set blank [lindex $argv 4]
  write_cfgmem -force -format mcs -size 8 -interface SPIx1 -loaddata "up 0x00200000 $data" \
    -file $out/flash_data.mcs
  write_cfgmem -force -format mcs -size 8 -interface SPIx1 -loaddata "up 0x00200000 $blank" \
    -file $out/flash_data_blank.mcs
  write_cfgmem -force -format mcs -size 8 -interface SPIx1 -loadbit "up 0x00000000 $bit" \
    -loaddata "up 0x00200000 $data" -file $out/flash_full.mcs
  exit 0
}
if {$mode eq "bit"} {
  # the bitstream alone at 0 (a new design into the flash without touching the data area)
  write_cfgmem -force -format mcs -size 8 -interface SPIx1 -loadbit "up 0x00000000 [lindex $argv 2]" \
    -file [lindex $argv 1]
  exit 0
}
if {$mode eq "data"} {
  write_cfgmem -force -format mcs -size 8 -interface SPIx1 -loaddata "up 0x00200000 [lindex $argv 2]" \
    -file [lindex $argv 1]
  exit 0
}
# Vivado's cs_server sometimes fails to start ("Error during cs_server initialization: Unknown error occurred during
# ChipScope getChildren command", seen 2026-12-06 in about one start of ten): the connection is tried up to three
# times. Nothing has touched the hardware when it fails; every failed try is printed.
proc connect_retry {} {
  for {set i 1} {$i <= 3} {incr i} {
    if {![catch {connect_hw_server} msg]} { return }
    puts "flash.tcl: connect_hw_server failed (try $i of 3): $msg"
    catch {disconnect_hw_server}
    after 5000
  }
  puts "flash.tcl: no connection to the hardware server after three tries"; exit 1
}
# The JTAG clock: every hardware mode prints the cable's TCK rate (PARAM.FREQUENCY of the hw_target, read on its own:
# this cable's hw_target has no property PARAM.FREQUENCIES, and asking for both in one line lost the rate too), and
# FLASH_JTAG_HZ (environment) sets it before the target is opened. Unset: the cable's default.
proc open_target_at_rate {} {
  set tgt [lindex [get_hw_targets] 0]
  if {[info exists ::env(FLASH_JTAG_HZ)]} {
    set_property PARAM.FREQUENCY $::env(FLASH_JTAG_HZ) $tgt
  }
  open_hw_target $tgt
  if {[catch {get_property PARAM.FREQUENCY $tgt} hz]} {
    puts "flash.tcl: JTAG rate not readable on $tgt: $hz"
  } else {
    puts "flash.tcl: JTAG $hz Hz on $tgt"
  }
}
if {$mode eq "reboot"} {
  open_hw_manager
  connect_retry
  open_target_at_rate
  set dev [lindex [get_hw_devices xc7s25*] 0]
  if {$dev eq ""} { puts "flash.tcl: no xc7s25 on the JTAG chain"; exit 1 }
  boot_hw_device $dev
  after 3000
  refresh_hw_device $dev
  puts "flash.tcl: DONE = [get_property REGISTER.CONFIG_STATUS.BIT14_DONE_PIN $dev]"
  close_hw_target
  disconnect_hw_server
  close_hw_manager
  exit 0
}
if {$mode eq "readback"} {
  # one or more triples OUT OFFSET COUNT behind ONE load of the programming core (s5cut.py --partial: the slots a save
  # can change; the Vivado start and the core's load are paid once)
  set trip [lrange $argv 1 end]
  if {[llength $trip] == 0 || [llength $trip] % 3 != 0} { puts "flash.tcl: readback OUT.bin OFFSET COUNT \[OUT.bin OFFSET COUNT ...\]"; exit 1 }
  open_hw_manager
  connect_retry
  open_target_at_rate
  set dev [lindex [get_hw_devices xc7s25*] 0]
  if {$dev eq ""} { puts "flash.tcl: no xc7s25 on the JTAG chain"; exit 1 }
  current_hw_device $dev
  create_hw_cfgmem -hw_device $dev [lindex [get_cfgmem_parts $part] 0]
  set m [current_hw_cfgmem]
  set_property PROGRAM.BLANK_CHECK 0 $m
  set_property PROGRAM.ERASE 0 $m
  set_property PROGRAM.CFG_PROGRAM 0 $m
  set_property PROGRAM.VERIFY 0 $m
  create_hw_bitstream -hw_device $dev [get_property PROGRAM.HW_CFGMEM_BITFILE $dev]
  set t0 [clock milliseconds]
  program_hw_devices $dev
  puts "flash.tcl: the programming core loaded in [expr {[clock milliseconds] - $t0}] ms"
  foreach {out off cnt} $trip {
    set t0 [clock milliseconds]
    readback_hw_cfgmem -force -hw_cfgmem $m -format bin -offset $off -datacount $cnt -file $out
    puts "flash.tcl: read $cnt bytes from $off into $out in [expr {[clock milliseconds] - $t0}] ms"
  }
  close_hw_target
  disconnect_hw_server
  close_hw_manager
  exit 0
}
# serve (THE HARDWARE, read only; s5cut.py's persistent session, run on the board in twelve power-cut campaigns,
# about 960 requests answered "S5CUT ok"): one Vivado for
# all readbacks of a campaign. Lines in on stdin: "readback OUT OFF CNT [OUT OFF CNT ...]" or "quit"; one line out per
# request, prefixed "S5CUT " (Vivado's own messages go to stdout too): "S5CUT ok open=MS core=MS read=MS" or
# "S5CUT error TEXT". The board is power-cycled between requests, so every request opens the target again (the chain
# vanishes and returns; up to 10 tries a second apart), refreshes the device, creates the cfgmem object and loads the
# programming core again (a power cycle removes it), then reads; the times of the three parts are printed.
proc serve_one {trip} {
  global part
  set t0 [clock milliseconds]
  set dev ""
  for {set i 1} {$i <= 10} {incr i} {
    catch {close_hw_target}
    if {![catch {open_target_at_rate} msg]} {
      set dev [lindex [get_hw_devices xc7s25*] 0]
      if {$dev ne "" && ![catch {current_hw_device $dev; refresh_hw_device -update_hw_probes false $dev} msg]} { break }
    }
    set dev ""
    after 1000
  }
  if {$dev eq ""} { error "no xc7s25 on the chain after 10 tries: $msg" }
  set t1 [clock milliseconds]
  catch {delete_hw_cfgmem [get_hw_cfgmems]}
  create_hw_cfgmem -hw_device $dev [lindex [get_cfgmem_parts $part] 0]
  set m [current_hw_cfgmem]
  set_property PROGRAM.BLANK_CHECK 0 $m
  set_property PROGRAM.ERASE 0 $m
  set_property PROGRAM.CFG_PROGRAM 0 $m
  set_property PROGRAM.VERIFY 0 $m
  create_hw_bitstream -hw_device $dev [get_property PROGRAM.HW_CFGMEM_BITFILE $dev]
  program_hw_devices $dev
  set t2 [clock milliseconds]
  foreach {out off cnt} $trip {
    readback_hw_cfgmem -force -hw_cfgmem $m -format bin -offset $off -datacount $cnt -file $out
  }
  set t3 [clock milliseconds]
  return "open=[expr {$t1 - $t0}] core=[expr {$t2 - $t1}] read=[expr {$t3 - $t2}]"
}
if {$mode eq "serve"} {
  # FLASH_SERVE_DRY=1: the loop alone, no hardware command at all (a check that Vivado's Tcl reads its stdin)
  set dry [expr {[info exists ::env(FLASH_SERVE_DRY)] && $::env(FLASH_SERVE_DRY)}]
  if {!$dry} {
    open_hw_manager
    connect_retry
  }
  puts "S5CUT ready"
  flush stdout
  while {[gets stdin line] >= 0} {
    set w [split [string trim $line]]
    if {[lindex $w 0] eq "quit"} { break }
    if {[lindex $w 0] ne "readback" || [llength $w] < 4 || ([llength $w] - 1) % 3 != 0} {
      puts "S5CUT error bad request: $line"; flush stdout; continue
    }
    if {$dry} {
      puts "S5CUT ok open=0 core=0 read=0"; flush stdout; continue
    }
    if {[catch {serve_one [lrange $w 1 end]} r]} {
      puts "S5CUT error [string map {"\n" " "} $r]"
    } else {
      puts "S5CUT ok $r"
    }
    flush stdout
  }
  if {!$dry} {
    catch {close_hw_target}
    disconnect_hw_server
    close_hw_manager
  }
  exit 0
}
if {$mode ne "program" && $mode ne "verify"} {
  puts "flash.tcl: mode images, program, verify, readback, serve or reboot"
  exit 1
}
set mcs [lindex $argv 1]
open_hw_manager
connect_retry
open_target_at_rate
set dev [lindex [get_hw_devices xc7s25*] 0]
if {$dev eq ""} { puts "flash.tcl: no xc7s25 on the JTAG chain"; exit 1 }
current_hw_device $dev
create_hw_cfgmem -hw_device $dev [lindex [get_cfgmem_parts $part] 0]
set m [current_hw_cfgmem]
set_property PROGRAM.FILE $mcs $m
set_property PROGRAM.ADDRESS_RANGE {use_file} $m
set_property PROGRAM.UNUSED_PIN_TERMINATION {pull-none} $m
if {$mode eq "program"} {
  set_property PROGRAM.BLANK_CHECK 0 $m
  set_property PROGRAM.ERASE 1 $m
  set_property PROGRAM.CFG_PROGRAM 1 $m
  set_property PROGRAM.VERIFY 1 $m
} else {
  set_property PROGRAM.BLANK_CHECK 0 $m
  set_property PROGRAM.ERASE 0 $m
  set_property PROGRAM.CFG_PROGRAM 0 $m
  set_property PROGRAM.VERIFY 1 $m
}
create_hw_bitstream -hw_device $dev [get_property PROGRAM.HW_CFGMEM_BITFILE $dev]
program_hw_devices $dev
program_hw_cfgmem -hw_cfgmem $m
close_hw_target
disconnect_hw_server
close_hw_manager
