#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# paper/data for chapter 8 (the reverb chip MB87126); run from the repository root by make paper-data
set -e
. paper/tools/inputs.sh
# shellcheck disable=SC2086
if have "$N_REVERB_DRAM" $N_REVERB_PROGRAMS; then
  python3 paper/tools/fig_reverb_rule.py paper/data/reverb-rule.csv
fi
if have "$N_REVERB_STEPS" "$N_REVERB_LA32MAP"; then
  python3 paper/tools/fig_reverb_steps.py "$N_REVERB_STEPS" "$N_REVERB_LA32MAP" paper/data/reverb-steps.txt
fi
python3 paper/tools/fig_frame.py paper/data/reverb-steps.txt paper/data/reverb-steps.tex
if have "$N_REVERB_DRY" "$N_REVERB_TYPE1" "$N_EPROM"; then
  python3 paper/tools/fig_reverb_ir.py "$N_REVERB_DRY" "$N_REVERB_TYPE1" paper/data/reverb-ir-type1.csv --type 1 \
    --len 1.5 --eprom "$N_EPROM"
fi
