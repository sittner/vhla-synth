# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# NEORV32's register file into LUT RAM (synthesis only; read by syn/synth.tcl). The register
# file's read ports are registered (CPU_RF_ARCH_SEL 1), so Vivado infers block RAM for it by default: one RAMB36 for
# 32 x 32 bits. LUT RAM is what the flash CPU's RAMB18 budget needs (hdl/flash_cpu/README.md 5).
# The property sits here, not in hdl/ext/neorv32 (third-party code is not edited).
set_property RAM_STYLE distributed [get_cells -hierarchical -filter {NAME =~ *cpu_regfile_inst*regfile_reg*}]
