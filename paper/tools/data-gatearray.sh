#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# paper/data for chapter 10 (gate arrays and the board); run from the repository root by make paper-data
set -e
. paper/tools/inputs.sh
if have "$N_GA_SW"; then
  python3 paper/tools/fig_gatearray_int2.py "$N_GA_SW" paper/data
fi
