#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# Compile the joined first-stage design and its test bench (hdl/stage1/README.md 7) into build/hdl/stage1/sim with the
# GCC back end (GHDL, default ghdl-gcc, -O2): the bench uses no VHDL-2008 external names, so the compiled simulator can
# run it (the CPU core's own benches need mcode for theirs: hdl/upd78312/README.md workaround 11). The generated
# packages (the CPU's tables, the mask ROM, the EPROM image: compiled, not used with MROM_INIT / EP_INIT false; the boot
# ROM with its planted-fault variant BOOTFAULT = 1) come from build/ (make's prerequisites).
set -e
R=$(cd "$(dirname "$0")/../../.." && pwd)
CR=$(python3 "$R/model/tools/cpuroot.py" cpu)   # the CPU tree (model/tools/cpuroot.py)
W=$R/build/hdl/stage1/sim
G=${GHDL:-ghdl-gcc}
O=""
[ "$G" = "ghdl-gcc" ] && O="-O2"
mkdir -p $W
python3 $R/hdl/vhla_synth/tools/gen_eprom.py $R/build/remon/remon.bin $W/eprom_init_pkg.vhd
python3 $R/hdl/boot/tools/gen_bootrom.py $R/build/boot/boot.bin $W/boot_rom_pkg.vhd 4096 $R/build/boot/boot_f1.bin
U=$CR/hdl/upd78312/rtl
D=$R/hdl/d550/rtl
H=$R/hdl/hyperram
S=$R/hdl/stage1
V=$R/hdl/vhla_synth/rtl
B=$R/hdl/boot
cd $W
rm -f work-obj08.cf
rc=0
$G -a $O --std=08 -frelaxed --workdir=. \
  $CR/hdl/upd78312/rtl/upd78312_tab_pkg.vhd \
  $U/upd78312_dp.vhd $U/upd78312_seq.vhd $U/upd78312_biu.vhd $U/upd78312_ic.vhd $U/upd78312_sys.vhd \
  $U/upd78312_core.vhd $U/upd78312_periph_pkg.vhd $U/upd78312_serial.vhd $U/upd78312_ports.vhd $U/upd78312_mcu.vhd \
  $U/upd78312_extint.vhd $U/upd78312_tbase.vhd $U/upd78312_timer.vhd $U/upd78312_count.vhd $U/upd78312_adc.vhd $U/upd78312_chip.vhd \
  $D/d550_pkg.vhd $D/d550_bus.vhd $D/d550_card.vhd $D/d550_keys.vhd $D/d550_ga.vhd $D/d550_wrap.vhd \
  $H/rtl/hyperram_pkg.vhd $H/rtl/hyperram_ctl.vhd $H/rtl/hyperram_rx.vhd $H/rtl/hyperram_pcm.vhd \
  $H/rtl/hyperram_arb.vhd $H/rtl/hyperram.vhd \
  $H/tb/hyperram_dev_pkg.vhd $H/tb/hyperram_dev.vhd $H/tb/hyperram_pins.vhd \
  boot_rom_pkg.vhd $B/rtl/boot.vhd $R/hdl/flash_cpu/rtl/fcpu_chan.vhd $D/../tb/hc165.vhd \
  eprom_init_pkg.vhd $V/vhla_synth_pkg.vhd $V/vhla_synth_mem.vhd $S/rtl/stage1_clkgen.vhd $V/vhla_synth_pads.vhd \
  $S/rtl/stage1_test.vhd $S/rtl/stage1_core.vhd $S/tb/tb_stage1.vhd > ana.out 2>&1 || rc=$?
grep -v "hides\|Wshared\|^ \|^\s*\^" ana.out || true          # the warnings hidden, GHDL's own status kept
[ $rc -eq 0 ] || { echo "$(basename "$0"): ghdl -a failed (exit $rc), see ana.out"; exit 1; }
$G -e $O --std=08 -frelaxed --workdir=. tb_stage1
echo "build_sim: $W/tb_stage1 ($G)"
