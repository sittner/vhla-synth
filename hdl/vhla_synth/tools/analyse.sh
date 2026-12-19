#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# Analyse and elaborate vhla_synth_core with GHDL (mcode, seconds): the full design without its vendor primitives
# (vhla_synth_top's MMCMs, BUFGs, STARTUPE2 and hyperram_io are Vivado's), so that a VHDL error shows before a Vivado run.
# Part of make check-hdl-synth-quick.
set -e
R=$(cd "$(dirname "$0")/../../.." && pwd)
CR=$(python3 "$R/model/tools/cpuroot.py" cpu)   # the CPU tree (model/tools/cpuroot.py)
W=$R/build/hdl/vhla_synth/ana
mkdir -p $W
python3 $R/hdl/stage1/tools/gen_eprom.py $R/build/remon/remon.bin $W/stage1_eprom_pkg.vhd
python3 $R/hdl/boot/tools/gen_bootrom.py $R/build/boot/boot.bin $W/boot_rom_pkg.vhd 4096
U=$CR/hdl/upd78312/rtl
D=$R/hdl/d550/rtl
H=$R/hdl/hyperram/rtl
S=$R/hdl/stage1/rtl
T=$R/hdl/stage3/rtl
F=$R/hdl/vhla_synth/rtl
G=$R/hdl/stage4/rtl
# the flash CPU: NEORV32 into its own library, the program (fw/flash's gcc RV32IC build) as fcpu_prog_pkg
N=$R/hdl/ext/neorv32/rtl/core
python3 $R/hdl/flash_cpu/tools/bin2pkg.py $R/build/flash/gcc-rv32ic/fcpu.bin $W/fcpu_prog_pkg.vhd > /dev/null
mkdir -p $W/neorv32
if [ ! -f $W/neorv32/neorv32-obj08.cf ]; then
  for f in package prim cpu_decompressor cpu_frontend cpu_control cpu_hwtrig cpu_counters cpu_alu_shifter \
           cpu_alu_muldiv cpu_alu_bitmanip cpu_alu_fpu cpu_alu_cond cpu_alu_crypto cpu_alu_cfu cpu_alu cpu_lsu cpu_pmp \
           cpu_trace cpu_regfile cpu; do
    (cd $W/neorv32 && ghdl -a --std=08 --work=neorv32 $N/neorv32_$f.vhd)
  done
fi
FC=$R/hdl/flash_cpu/rtl
FCPU="fcpu_prog_pkg.vhd $FC/fcpu_mem.vhd $FC/fcpu_dbus.vhd $FC/fcpu_neorv32.vhd $FC/fcpu_spi.vhd $FC/fcpu_crc.vhd \
  $FC/fcpu_chan.vhd $FC/fcpu_hr.vhd $FC/fcpu_io.vhd $FC/flash_cpu.vhd"
cd $W
rm -f work-obj08.cf
rc=0
ghdl -a --std=08 -frelaxed --workdir=. -Pneorv32 \
  $CR/hdl/upd78312/rtl/upd78312_tab_pkg.vhd \
  $U/upd78312_dp.vhd $U/upd78312_seq.vhd $U/upd78312_biu.vhd $U/upd78312_ic.vhd $U/upd78312_sys.vhd \
  $U/upd78312_core.vhd $U/upd78312_periph_pkg.vhd $U/upd78312_serial.vhd $U/upd78312_ports.vhd $U/upd78312_mcu.vhd \
  $U/upd78312_extint.vhd $U/upd78312_tbase.vhd $U/upd78312_timer.vhd $U/upd78312_count.vhd $U/upd78312_adc.vhd $U/upd78312_chip.vhd \
  $D/d550_pkg.vhd $D/d550_bus.vhd $D/d550_card.vhd $D/d550_keys.vhd $D/d550_ga.vhd $D/d550_wrap.vhd \
  $H/hyperram_pkg.vhd $H/hyperram_ctl.vhd $H/hyperram_rx.vhd $H/hyperram_pcm.vhd $H/hyperram_arb.vhd $H/hyperram.vhd \
  $R/hdl/la32/rtl/la32_gen_pkg.vhd $R/hdl/la32/rtl/la32_pkg.vhd $R/hdl/la32/rtl/la32.vhd $R/hdl/la32/rtl/la32_wrap.vhd \
  $R/hdl/mb87126/rtl/mb87126_rom_pkg.vhd $R/hdl/mb87126/rtl/mb87126_pkg.vhd $R/hdl/mb87126/rtl/mb87126.vhd \
  $R/hdl/mb87126/rtl/mb87126_mem.vhd \
  $R/hdl/mb87137/rtl/mb87137_rom_pkg.vhd $R/hdl/mb87137/rtl/mb87137_pkg.vhd $R/hdl/mb87137/rtl/mb87137.vhd \
  $R/hdl/mb87137/rtl/mb87137_lines.vhd \
  boot_rom_pkg.vhd $R/hdl/boot/rtl/boot_spi.vhd $R/hdl/boot/rtl/boot.vhd $FCPU \
  stage1_eprom_pkg.vhd $S/stage1_pkg.vhd $S/stage1_mem.vhd $S/stage1_pads.vhd \
  $R/build/hdl/audio_out/audio_out_coef_pkg.vhd $R/hdl/audio_out/rtl/audio_out.vhd \
  $R/hdl/vol_pot/rtl/vol_pot_table_pkg.vhd $R/hdl/vol_pot/rtl/vol_pot.vhd \
  $T/stage3_clkgen.vhd $T/stage3_snd.vhd $G/stage4_audio.vhd $F/vhla_synth_dbg.vhd $F/vhla_synth_core.vhd > ana.out 2>&1 || rc=$?
grep -v "hides\|Wshared\|^ \|^\s*\^\|shared variable\|-frelaxed" ana.out || true          # the warnings hidden, GHDL's own status kept
[ $rc -eq 0 ] || { echo "analyse.sh: ghdl -a failed (exit $rc), see $W/ana.out"; exit 1; }
ghdl -e --std=08 -frelaxed --workdir=. -Pneorv32 vhla_synth_core
echo "analyse: vhla_synth_core elaborated (ghdl mcode)"
