#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# paper/data for chapter 4 (firmware); run from the repository root by make paper-data
set -e
. paper/tools/inputs.sh
if have "$N_FW_IMAGES" "$N_FW_COV" "$N_FW_SRC"; then
  python3 paper/tools/fig_firmware_classes.py paper/data
fi
if have "$N_FW_D50"; then
  python3 paper/tools/fig_firmware_placed.py paper/data --doc "$N_FW_D50"
fi
if have "$N_FW_PENV" "$N_FW_BENCH" "$N_FW_IMAGES" "$N_FW_COV/p0.syx"; then
  python3 paper/tools/fig_firmware_penv.py paper/data --captures "$N_FW_PENV"
fi
