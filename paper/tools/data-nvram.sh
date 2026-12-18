#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# paper/data for the chapter on the battery RAM in flash (nvram.tex); run from the repository root by make paper-data
set -e
. paper/tools/inputs.sh
# the board's power cuts, by residue and outcome (the readbacks of the power-cut campaign)
if have "$N_CUTS"; then
  python3 paper/tools/fig_nvram_cuts.py paper/data/nvram-cuts.tex "$N_CUTS"
fi
