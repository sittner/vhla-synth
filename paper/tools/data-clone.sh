#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# paper/data for chapter 11 (the FPGA clone); run from the repository root by make paper-data
set -e
. paper/tools/inputs.sh
# resources per block in the whole instrument: the report of the last `make stage5-build` in build/ and the build's
# identity; without them the committed extract stays (it names its build in paper/data/clone-util-build.tex)
if have "$N_S5_UTIL" "$N_S5_BUILD_ID"; then
  python3 paper/tools/fig_clone_util.py "$N_S5_UTIL" "$N_S5_BUILD_ID" paper/data/clone-util.csv \
    paper/data/clone-util-build.tex
fi
# audio_out's total response, both coefficient sets (the committed words, gen_coef's functions)
python3 paper/tools/fig_clone_audio.py paper/data
# the boot on the board: one power-on's display writes from the debug port
if have "$N_BOOT_DBG"; then
  python3 paper/tools/fig_clone_boot_timeline.py "$N_BOOT_DBG" paper/data/clone-boot-timeline.tex
fi
# the proof of absence on the latest build: romcheck's counts
if have "$N_ROMCHECK" "$N_S5_BUILD_ID"; then
  python3 paper/tools/fig_clone_boot_romcheck.py "$N_ROMCHECK" "$N_S5_BUILD_ID" paper/data/clone-boot-romcheck.tex
fi
