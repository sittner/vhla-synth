#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# paper/data for chapter 6 (CPU); run from the repository root by make paper-data
set -e
. paper/tools/inputs.sh
make -s build/hdl/decode_ref.txt     # the machine (hdl/upd78312/machine) that pins.py imports needs it
Q=$N_CPU_Q18R
if have "$Q"; then
  python3 paper/tools/fig_cpubus.py "$Q/test_0.npz" -1221.89 paper/data/cpubus-q18r.tex
  # edges per cycle kind: the copy loop (test 0) and five of the bench's instruction tests in internal RAM (set q18r)
  python3 paper/tools/fig_cpu_phases.py paper/data/cpu-phases.tex paper/data/cpu-phases.txt \
      $Q/test_0.npz $Q/test_60.npz $Q/test_140.npz $Q/test_144.npz $Q/test_184.npz $Q/test_292.npz
fi
# NMI: HALT released by the edge (q47, q47b) and a running CPU (q29); the window drawn is q47's first capture
if have "$N_CPU_HALT" "$N_CPU_HALT_D" "$N_CPU_NMI"; then
  python3 paper/tools/fig_cpu_nmi.py paper/data/cpu-nmi.tex paper/data/cpu-nmi.csv \
      "$N_CPU_HALT/halt/nmi_0_0.npz" \
      "$N_CPU_HALT/halt" "$N_CPU_HALT/halt_b" "$N_CPU_HALT/halt_c" "$N_CPU_HALT_D" \
      -- "$N_CPU_NMI/nmi" "$N_CPU_NMI/nmi_b"
fi
# state counts against the manual's Table 10.1 (gate 2's per-form table)
CR=$(python3 model/tools/cpuroot.py cpu)     # the CPU tree (model/tools/cpuroot.py)
python3 paper/tools/fig_cpu_counts.py $CR/hdl/upd78312/gates/counts.txt $CR/hdl/upd78312/gates/counts_accepted.txt \
    paper/data/cpu-counts.tex
