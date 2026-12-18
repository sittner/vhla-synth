#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# make fcpu-syn [FCPU_SYN="neorv32-<kind>-<isa> ..."] (hdl/flash_cpu/README.md 3): the flash CPU out of context on
# the XC7S25 at 98.304 MHz, Vivado 2026.1, two threads, one run at a time, each killed after LIM seconds.
#   core  neorv32 (the comparison's PicoRV32 runs: that core was removed)
#   kind  bare (the core alone: syn/fcpu_<core>_bare.vhd) | wrap (rtl/fcpu_<core>.vhd: the core, the program RAM
#         with the program of build/flash/gcc-<isa>/fcpu.bin, the data bus stub) | block (rtl/flash_cpu.vhd: the
#         whole block, wrap plus fcpu_io with the gate, the CRC unit, the channel and the HyperRAM client, and
#         hdl/boot's boot_spi; isa rv32ic only, the decided one)
#   isa   rv32i | rv32ic | rv32e | rv32ec
# The program RAM's size per ISA: the gcc build's RAM need (fw/flash `make sizes`) rounded up to whole banks of 4 KiB
# (rtl/fcpu_mem.vhd: 1K x 32, one RAMB36 = 2 RAMB18 each): WORDS below. The reports go to build/hdl/flash_cpu/reports/<run>/
# (never committed; make check-fcpu-rfcheck reads them there), the summary lines to build/hdl/flash_cpu/reports/syn_summary.txt.
set -e
R=$(cd "$(dirname "$0")/../../.." && pwd)
VIVADO=${VIVADO:-$HOME/xilinx/2026.1/Vivado/bin/vivado}
LIM=${LIM:-900}
F=$R/hdl/flash_cpu
W=$R/build/hdl/flash_cpu/syn
P=$R/build/hdl/flash_cpu/reports
N=$R/hdl/ext/neorv32/rtl/core
NEO=""
for f in package prim cpu_decompressor cpu_frontend cpu_control cpu_hwtrig cpu_counters cpu_alu_shifter \
         cpu_alu_muldiv cpu_alu_bitmanip cpu_alu_fpu cpu_alu_cond cpu_alu_crypto cpu_alu_cfu cpu_alu cpu_lsu cpu_pmp \
         cpu_trace cpu_regfile cpu; do NEO="$NEO $N/neorv32_$f.vhd"; done
ALL="neorv32-bare-rv32i neorv32-bare-rv32ic neorv32-bare-rv32e neorv32-bare-rv32ec
     neorv32-wrap-rv32i neorv32-wrap-rv32ic neorv32-wrap-rv32e neorv32-wrap-rv32ec neorv32-block-rv32ic"
RUNS=${FCPU_SYN:-$ALL}
if pgrep -x vivado >/dev/null; then echo "syn.sh: another vivado runs: wait"; exit 1; fi  # the process name, not the command lines (make's sh -c carries VIVADO=.../bin/vivado)
[ "$RUNS" = guard ] && { echo "syn.sh: guard passes (no vivado runs)"; exit 0; }  # make check-fcpu-syn-guard
mkdir -p $W $P
make -s -C $R/fw/flash bench
for r in $RUNS; do
  core=${r%%-*}; rest=${r#*-}; kind=${rest%%-*}; isa=${rest#*-}
  [ $core = neorv32 ] || { echo "syn.sh: $r? (core neorv32 only)"; exit 1; }
  case $isa in rv32i|rv32e) WORDS=4096;; rv32ic|rv32ec) WORDS=3072;; *) echo "syn.sh: $r?"; exit 1;; esac
  C=0; E=0
  case $isa in *c) C=1;; esac
  case $isa in rv32e*) E=1;; esac
  d=$W/$r
  rm -rf $d; mkdir -p $d
  if [ $kind = bare ]; then
    top=fcpu_${core}_bare; gen="C=$C E=$E"; SRC=$F/syn/fcpu_${core}_bare.vhd
  elif [ $kind = block ]; then
    [ $isa = rv32ic ] || { echo "syn.sh: $r? (block: rv32ic only)"; exit 1; }
    top=flash_cpu; gen="WORDS=$WORDS"
    python3 $F/tools/bin2pkg.py $R/build/flash/gcc-$isa/fcpu.bin $d/prog_pkg.vhd
    SRC="$d/prog_pkg.vhd $R/hdl/boot/rtl/boot_spi.vhd"
    for f in fcpu_mem fcpu_dbus fcpu_neorv32 fcpu_spi fcpu_crc fcpu_chan fcpu_hr fcpu_io flash_cpu; do
      SRC="$SRC $F/rtl/$f.vhd"; done
  else
    top=fcpu_$core; gen="C=$C E=$E WORDS=$WORDS"
    python3 $F/tools/bin2pkg.py $R/build/flash/gcc-$isa/fcpu.bin $d/prog_pkg.vhd
    SRC="$d/prog_pkg.vhd $F/rtl/fcpu_mem.vhd $F/rtl/fcpu_dbus.vhd $F/rtl/fcpu_$core.vhd"
  fi
  t0=$(date +%s)
  rc=0
  (cd $d && timeout -k 30 $LIM $VIVADO -mode batch -nojournal -nolog -source $F/syn/synth.tcl \
     -tclargs $d $top "$gen" $NEO -- $SRC > vivado.out 2>&1) || rc=$?
  secs=$(( $(date +%s) - t0 ))
  if [ $rc -ne 0 ]; then
    tail -20 $d/vivado.out
    echo "$r FAIL rc=$rc ${secs}s" | tee -a $P/syn_summary.txt
    continue
  fi
  mkdir -p $P/$r
  cp $d/utilization.rpt $d/util_hier.rpt $d/timing.rpt $d/summary.txt $P/$r/
  ck=""; [ $kind = block ] && ck=--block
  rf=$(python3 $F/tools/rfcheck.py $d/util_hier.rpt $ck) || rc=$?   # the register file in LUT RAM (syn/neorv32_rf.xdc); the block: the page buffer in LUT RAM, the bounds
  echo "$r $(cat $d/summary.txt) ${secs}s $rf" | tee -a $P/syn_summary.txt
  [ $rc -eq 0 ] || { echo "syn.sh: $r: $rf"; exit 1; }
done
