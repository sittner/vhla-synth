#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# Compile the full design's firmware bench (hdl/vhla_synth/tb/tb_s5fw.vhd; hdl/vhla_synth/README.md 7.2) into build/hdl/vhla_synth/fw
# with the GCC back end (GHDL, default ghdl-gcc, -O2), as hdl/stage2/tools/build_sim.sh does for stage 2: the mask ROM and
# the EPROM image (D550-V1.02.bin: EPROM=...) generated into the core's simulation packages, the boot ROM from
# build/hdl/vhla_synth/s5simboot.bin (make builds it from tb/s5simboot.asm). Simulation only: no bitstream reads these
# packages with an image in them (hdl/vhla_synth/README.md 8.3).
set -e
R=$(cd "$(dirname "$0")/../../.." && pwd)
CR=$(python3 "$R/model/tools/cpuroot.py" cpu)   # the CPU tree (model/tools/cpuroot.py)
W=${S5FW_DIR:-$R/build/hdl/vhla_synth/fw}
EPROM=${EPROM:-$R/roms/firmware/D550-V1.02.bin}
G=${GHDL:-ghdl-gcc}
O=""
[ "$G" = "ghdl-gcc" ] && O="-O2"
mkdir -p $W
python3 $CR/hdl/upd78312/tools/gen_maskrom.py $R/roms/firmware/upd78312-irom.bin $W/upd78312_maskrom_pkg.vhd
# the EPROM block RAM holds 2000-FFFF (docs/system.md 6.0.2); its 0000-1FFF (the L.A. chip test) goes to the HyperRAM
# model at 110000H (tb_s5fw's EPROMF), so gen_eprom.py gets the image with that part as fill
python3 -c "import sys; d = open(sys.argv[1], 'rb').read(); open(sys.argv[2], 'wb').write(bytes(0x2000) + d[0x2000:])" \
  $EPROM $W/eprom_hi.bin
python3 $R/hdl/stage1/tools/gen_eprom.py $W/eprom_hi.bin $W/stage1_eprom_pkg.vhd
python3 $R/hdl/boot/tools/gen_bootrom.py $R/build/hdl/vhla_synth/s5simboot.bin $W/boot_rom_pkg.vhd 4096
U=$CR/hdl/upd78312/rtl
D=$R/hdl/d550/rtl
H=$R/hdl/hyperram
S=$R/hdl/stage1/rtl
B=$R/hdl/boot/rtl
# the flash CPU: NEORV32 into its own library, the program (fw/flash's gcc RV32IC build) as fcpu_prog_pkg
N=$R/hdl/ext/neorv32/rtl/core
python3 $R/hdl/flash_cpu/tools/bin2pkg.py $R/build/flash/gcc-rv32ic/fcpu.bin $W/fcpu_prog_pkg.vhd > /dev/null
mkdir -p $W/neorv32
if [ ! -f $W/neorv32/neorv32-obj08.cf ]; then
  for f in package prim cpu_decompressor cpu_frontend cpu_control cpu_hwtrig cpu_counters cpu_alu_shifter \
           cpu_alu_muldiv cpu_alu_bitmanip cpu_alu_fpu cpu_alu_cond cpu_alu_crypto cpu_alu_cfu cpu_alu cpu_lsu cpu_pmp \
           cpu_trace cpu_regfile cpu; do
    (cd $W/neorv32 && $G -a $O --std=08 --work=neorv32 $N/neorv32_$f.vhd)
  done
fi
FC=$R/hdl/flash_cpu/rtl
FCPU="fcpu_prog_pkg.vhd $FC/fcpu_mem.vhd $FC/fcpu_dbus.vhd $FC/fcpu_neorv32.vhd $FC/fcpu_spi.vhd $FC/fcpu_crc.vhd \
  $FC/fcpu_chan.vhd $FC/fcpu_hr.vhd $FC/fcpu_io.vhd $FC/flash_cpu.vhd"
cd $W
rm -f work-obj08.cf
rc=0
$G -a $O --std=08 -frelaxed --workdir=. -Pneorv32 \
  $CR/hdl/upd78312/rtl/upd78312_tab_pkg.vhd upd78312_maskrom_pkg.vhd \
  $U/upd78312_dp.vhd $U/upd78312_seq.vhd $U/upd78312_biu.vhd $U/upd78312_ic.vhd $U/upd78312_sys.vhd \
  $U/upd78312_core.vhd $U/upd78312_periph_pkg.vhd $U/upd78312_serial.vhd $U/upd78312_ports.vhd $U/upd78312_mcu.vhd \
  $U/upd78312_extint.vhd $U/upd78312_tbase.vhd $U/upd78312_timer.vhd $U/upd78312_count.vhd $U/upd78312_adc.vhd $U/upd78312_chip.vhd \
  $D/d550_pkg.vhd $D/d550_bus.vhd $D/d550_card.vhd $D/d550_keys.vhd $D/d550_ga.vhd $D/d550_wrap.vhd \
  $H/rtl/hyperram_pkg.vhd $H/rtl/hyperram_ctl.vhd $H/rtl/hyperram_rx.vhd $H/rtl/hyperram_pcm.vhd \
  $H/rtl/hyperram_arb.vhd $H/rtl/hyperram.vhd \
  $H/tb/hyperram_dev_pkg.vhd $H/tb/hyperram_dev.vhd $H/tb/hyperram_pins.vhd \
  $R/hdl/la32/rtl/la32_gen_pkg.vhd $R/hdl/la32/rtl/la32_pkg.vhd $R/hdl/la32/rtl/la32.vhd $R/hdl/la32/rtl/la32_wrap.vhd \
  $R/hdl/mb87126/rtl/mb87126_rom_pkg.vhd $R/hdl/mb87126/rtl/mb87126_pkg.vhd $R/hdl/mb87126/rtl/mb87126.vhd \
  $R/hdl/mb87126/rtl/mb87126_mem.vhd \
  $R/hdl/mb87137/rtl/mb87137_rom_pkg.vhd $R/hdl/mb87137/rtl/mb87137_pkg.vhd $R/hdl/mb87137/rtl/mb87137.vhd \
  $R/hdl/mb87137/rtl/mb87137_lines.vhd \
  boot_rom_pkg.vhd $B/boot_spi.vhd $B/boot.vhd $FCPU \
  stage1_eprom_pkg.vhd $S/stage1_pkg.vhd $S/stage1_mem.vhd $S/stage1_pads.vhd \
  $R/build/hdl/audio_out/audio_out_coef_pkg.vhd $R/hdl/audio_out/rtl/audio_out.vhd \
  $R/hdl/vol_pot/rtl/vol_pot_table_pkg.vhd $R/hdl/vol_pot/rtl/vol_pot.vhd \
  $R/hdl/stage3/rtl/stage3_clkgen.vhd $R/hdl/stage3/rtl/stage3_snd.vhd $R/hdl/stage4/rtl/stage4_audio.vhd \
  $R/hdl/vhla_synth/rtl/vhla_synth_dbg.vhd $R/hdl/vhla_synth/rtl/vhla_synth_core.vhd $R/hdl/vhla_synth/tb/tb_s5fw.vhd > ana.out 2>&1 || rc=$?
grep -v "hides\|Wshared\|^ \|^\s*\^\|shared variable\|-frelaxed" ana.out || true          # the warnings hidden, GHDL's own status kept
[ $rc -eq 0 ] || { echo "$(basename "$0"): ghdl -a failed (exit $rc), see ana.out"; exit 1; }
$G -e $O --std=08 -frelaxed --workdir=. -Pneorv32 tb_s5fw
echo "build_fw: $W/tb_s5fw ($G)"
