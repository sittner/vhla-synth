#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# paper/data for chapter 9 (the chorus chip MB87137); run from the repository root by make paper-data
set -e
. paper/tools/inputs.sh
# (a) the delay-RAM cycles of one frame (logic analyser on IC7, capture set 2026-11-11/scope). The pins lane is not in
# that capture: /DOE at steps 25.2 / 89.2 and INCK at 52 / 116 are the scope measurements of the capture set
# 2026-11-14/chorus (docs/mb87137.md, "Pin-level interface"), on the same step count (step 0 = the first RAM read,
# 1.87 us after the sync edge).
if have "$N_CHORUS_SLOTS"; then
  python3 paper/tools/fig_chorus_sram.py "$N_CHORUS_SLOTS" paper/data/chorus-sram.txt \
    --mark 'pins:25.2=/DOE L,52=INCK,89.2=/DOE R,116=INCK'
fi
python3 paper/tools/fig_frame.py paper/data/chorus-sram.txt paper/data/chorus-sram.tex
# (b) the feedback product against the x 1023/1024 reading and the exact form (the combined probing, capture set
# 2026-11-12/combo, read by model/tools/ramprog/chorusfb.py)
if have "$N_CHORUS_COMBO"; then
  python3 paper/tools/fig_chorus_arith.py paper/data/chorus-arith.csv
fi
