#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# paper/data for chapter 3 (the instrument); run from the repository root by make paper-data
set -e
python3 paper/tools/fig_frame.py paper/figures/frame-d550.txt paper/data/frame-d550.tex
python3 paper/tools/fig_system_loop.py paper/data
