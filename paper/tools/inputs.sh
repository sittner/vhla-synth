#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# The figure scripts' inputs outside the public tree, one variable each (what they are and how a reader makes their
# own: paper/tools/README.md "Inputs outside the public tree"). Sourced by the data-*.sh scripts. `have INPUT...`
# is true when every input is there; otherwise it prints model/tools/need.py's SKIP line and the script leaves that
# figure's committed extract in paper/data as it is. An input can be set from the environment.

# the stored bench captures of the real instrument (capture sets, docs/marks.md "Capture sets")
: "${N_CHORUS_SLOTS:=assets/captures/2026-11-11/scope/chorus_sram_slots.json}"
: "${N_CHORUS_COMBO:=assets/captures/2026-11-12/combo}"
: "${N_REVERB_DRAM:=assets/captures/2026-11-12/dram}"
: "${N_REVERB_STEPS:=assets/captures/2026-11-11/scope/reverb_steps.json}"
: "${N_REVERB_LA32MAP:=assets/captures/2026-11-15/reverb/la32map.json}"
: "${N_REVERB_DRY:=assets/captures/2026-11-10/hw/ref/dry_click_slow.wav}"
: "${N_REVERB_TYPE1:=assets/captures/2026-11-10/hw/reverb/rev01.wav}"
: "${N_LA32_WORDS:=assets/captures/2026-11-15/la32}"
: "${N_LA32_RESFIT:=assets/captures/2026-12-02/resonance/fit_move.json}"
: "${N_GA_SW:=assets/captures/2026-11-29/ga-sw}"
: "${N_FW_PENV:=assets/captures/2026-11-27/fwbench}"
# the CPU's bus captures (bench sets q18r; q47, q47b; q29)
: "${N_CPU_Q18R:=assets/cpubus_bench_2026-11-26/q18r}"
: "${N_CPU_HALT:=assets/cpubus_bench_2026-11-28b}"
: "${N_CPU_HALT_D:=assets/cpubus_bench_2026-11-28c/halt_d}"
: "${N_CPU_NMI:=assets/cpubus_bench_2026-11-26b}"
# the A/B takes against the real instrument (the first calibration take with its record, the second session's)
: "${N_AB_CAL1:=assets/captures/2026-12-07/ab-cal}"
: "${N_AB_CAL2:=ext-storage/ab2}"
: "${N_AB_CMP:=ext-storage/ab-2026-12-07}"
# the FPGA board's runs: the board gate's two logs, one power-on's debug stream, the build's ROM check, the power cuts
: "${N_GATE_RAM:=ext-storage/gate-2026-12-17/ram-si1-2.log}"
: "${N_GATE_FLASH:=ext-storage/gate-2026-12-17/flash-si1.log}"
: "${N_BOOT_DBG:=ext-storage/stage5/boot-2026-12-11-fcpu-first.dbg}"
: "${N_ROMCHECK:=ext-storage/stage5/romcheck.txt}"
: "${N_S5_BUILD_ID:=ext-storage/stage5/build_id.txt}"
: "${N_CUTS:=ext-storage/fcpu-cut-2026-12}"
# made by make targets of this tree from private inputs (Vivado; the firmware images; the firmware source)
: "${N_S5_UTIL:=build/hdl/vhla_synth/reports/util_hier6.rpt}"
: "${N_EPROM:=roms/firmware/D550-V1.02.bin}"
: "${N_FW_IMAGES:=roms/firmware}"
: "${N_FW_COV:=build/fw-cov}"
: "${N_FW_SRC:=fw/d550}"
: "${N_FW_BENCH:=fw/bench}"
: "${N_FW_D50:=docs/firmware-d50.md}"
# the reverb programs read out of the EPROM as model/tools/ramprog/verify.py reads them (factory data)
N_REVERB_PROGRAMS="model/tools/ramprog/t5_program.json model/tools/ramprog/t5eqb_program.json
  model/tools/ramprog/t5eqc_program.json model/tools/ramprog/t5type15_program.json
  model/tools/ramprog/t5type11_program.json"

have() {
    python3 model/tools/need.py paper-data "$@"
}
