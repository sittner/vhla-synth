#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# The I/O layer's bench in Vivado's simulator (hdl/hyperram/README.md 2.4): hyperram + hyperram_io (UNISIM ODDR,
# IOBUF, ISERDESE2: the Verilog models, mixed language) + the device model.
#   xsim.sh <work dir> <Vivado bin dir> [generic=value ...]
# Prints the bench's lines; exits 1 unless it says RESULT PASS.
set -e
# xelab links the simulation with Vivado's own gcc / ld, which do not search Debian's multiarch directory for crti.o
# and friends ("cannot find crti.o"): name it (README 2.4, the tool problem)
export LIBRARY_PATH="/usr/lib/x86_64-linux-gnu${LIBRARY_PATH:+:$LIBRARY_PATH}"
W=$1; BIN=$2; shift 2
HERE=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$W"
cd "$W"
G=""
for g in "$@"; do G="$G -generic_top $g"; done
"$BIN/xvhdl" --2008 -work work \
  "$HERE/rtl/hyperram_pkg.vhd" "$HERE/rtl/hyperram_ctl.vhd" "$HERE/rtl/hyperram_rx.vhd" "$HERE/rtl/hyperram_pcm.vhd" \
  "$HERE/rtl/hyperram_arb.vhd" "$HERE/rtl/hyperram.vhd" "$HERE/rtl/hyperram_io.vhd" \
  "$HERE/tb/hyperram_dev_pkg.vhd" "$HERE/tb/hyperram_dev.vhd" "$HERE/tb/tb_hyperram_io.vhd" > xvhdl.log 2>&1 \
  || { tail -20 xvhdl.log; exit 1; }
"$BIN/xvlog" "$BIN/../data/verilog/src/glbl.v" > xvlog.log 2>&1 || { tail -20 xvlog.log; exit 1; }
"$BIN/xelab" -debug off -L unisim -L unisims_ver -L secureip $G work.tb_hyperram_io work.glbl -s tb_io > xelab.log 2>&1 \
  || { tail -30 xelab.log; exit 1; }
"$BIN/xsim" tb_io -R > xsim.log 2>&1 || true
grep -E '^(io:|ERROR|RESULT)' xsim.log || tail -20 xsim.log
grep -q '^RESULT PASS' xsim.log
