#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# paper/data for chapter 13 (validation); run from the repository root by make paper-data
set -e
. paper/tools/inputs.sh
python3 paper/tools/fig_treble.py paper/data
if have "$N_GATE_RAM" "$N_GATE_FLASH"; then
  python3 paper/tools/fig_validation_gate.py paper/data/validation-gate.tex "$N_GATE_RAM" "$N_GATE_FLASH"
fi
if have "$N_AB_CAL1/take1.wav" "$N_AB_CAL1/cal.json" "$N_AB_CAL2/cal1.wav" "$N_AB_CAL2/cal.json"; then
  python3 paper/tools/fig_validation_cal.py paper/data "$N_AB_CAL1/take1" "$N_AB_CAL2/cal1"
fi
if have "$N_AB_CMP/cmp12.json" "$N_AB_CMP/lines12.json"; then
  python3 paper/tools/fig_validation_cmp.py paper/data "$N_AB_CMP/cmp12.json" "$N_AB_CMP/lines12.json"
fi
