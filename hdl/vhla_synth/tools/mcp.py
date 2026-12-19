#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The CPU core's multicycle constraint for the top levels vhla_synth_top and stage1_top (hdl/stage1/README.md 8.1): the generator
hdl/upd78312/tools/mcpgen.py (by import, unchanged) with the chip's set (`--top chip`: the core, the serial
interface, the ports, the timer side's units) under this design's instance path u_core/u_cpu instead of the chip synthesis' dut.

  mcp.py OUT.xdc

The held input: the chip synthesis' wrapper registers r_d (bus_din) and r_e (the /EA strap) stand for the board's
signals. Here bus_din is d550_bus's hold register din_q, loaded only at S edges while bus_rd is high (the last load is
the S that starts the cycle's last state; the core takes the byte at that state's H, one phase = at least 8 clocks
later): the same rule, 8 / 7 from din_q to the set. The boot block's register boot_q, which forces /EA low in boot
mode, is the EA strap's r_e: it changes once, at done, with the core held in /RESET behind it. ea_n (the P0.4 net) is combinational from the ports' P0 latch and PM0 (S
registers of the set) through d550_bus: timed by the set's own rule."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import cpuroot  # noqa: E402  the CPU tree's place
sys.path.insert(0, cpuroot.cpu('hdl', 'upd78312', 'tools'))
import mcpgen  # noqa: E402

PFX = 'u_core/u_cpu/'
inst = {i: p.replace('dut/', PFX, 1) for i, p in mcpgen.TOPS['chip'][0].items()}
HELD = """# the held input (hdl/stage1/README.md 8.1): d550_bus's read data register din_q, loaded only at S while
# bus_rd is high; the core takes it at H of the last state, one phase later (two-phase.md 10.3's r_d).
# And the boot block's boot register (hdl/boot): through d550_bus's /EA into the core it is the EA strap of the chip
# synthesis (r_e, static on a board): it changes once per configuration, at the done write, behind which the core is
# held in /RESET for a frame and N_RST crystal cycles.
set hin [get_cells {u_core/u_d550/bus0/din_q_reg* u_core/u_boot/boot_q_reg}]
set_multicycle_path 8 -setup -from $hin -to $en
set_multicycle_path 7 -hold -from $hin -to $en
"""
mcpgen.TOPS['vhla_synth'] = (inst, HELD)
mcpgen.xdc(sys.argv[1], 'vhla_synth')
