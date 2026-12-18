# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# 98.304 MHz system clock (docs/system.md 7.1); the flash CPU runs on it (7.4.2)
create_clock -name clk -period 10.173 [get_ports clk]
