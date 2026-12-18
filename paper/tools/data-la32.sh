#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# paper/data for chapter 7 (LA32); run from the repository root by make paper-data (needs a C++ compiler)
set -e
. paper/tools/inputs.sh
make -s build/la32sim
# the captured DR-bus words (model/tools/la32/la32bench.py reads the capture set 2026-11-15/la32)
if have "$N_LA32_WORDS"; then
  python3 paper/tools/fig_la32_words.py paper/data s_res/lower1 r_ss/lower2
fi
if have "$N_LA32_RESFIT"; then
  python3 paper/tools/fig_la32_resfit.py paper/data "$N_LA32_RESFIT"
fi
python3 paper/tools/fig_la32_slot.py paper/data/la32-slot.tex build/la32sim
