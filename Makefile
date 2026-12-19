# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# The clone repository's Makefile: the CPU repository's part (its mk/cpu.mk, in the submodule folder CPU: the shared
# variables, the need lines, the level-2 aggregate, the CPU's own targets) and the clone's (mk/clone.mk). Every path
# into the CPU repository goes through CPU (model/tools/cpuroot.py for the programs). `make check-level2` runs the
# level-2 lines of docs/checks.md; a line whose input is missing says NOT RUN with what to bring.
CPU = vhdl78312
ifeq ($(wildcard $(CPU)/mk/cpu.mk),)
$(error the submodules are missing: run git submodule update --init && git -C $(CPU) submodule update --init)
endif
# plain `make` builds the bitstream (mk/clone.mk)
.DEFAULT_GOAL := bitfile
include $(CPU)/mk/cpu.mk
include mk/clone.mk
