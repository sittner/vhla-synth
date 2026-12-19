<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# The figure scripts

`fig_*.py` turn a stored capture, a log or a report into a small extract in `paper/data` (its first line names the
script and the input); `data-<chapter>.sh` runs a chapter's scripts, and `make paper-data` runs them all from the
repository's root. `make paper` reads only the committed extracts in `paper/data`: the document builds without any of
the inputs below.

## Inputs outside the public tree

Every input a script reads that the public tree does not hold is one variable in `inputs.sh` (its default is where
it lies in our tree; set the variable in the environment to point elsewhere). Before a figure's script runs, its
`data-<chapter>.sh` asks `have` for its inputs; when one is missing it prints one line, `SKIP paper-data: needs …`
(`model/tools/need.py`), and leaves that figure's committed extract as it is. So `make paper-data` in a tree without
them changes nothing.

| variable | what it is | how you make your own |
|---|---|---|
| `N_CHORUS_SLOTS` | the chorus chip's delay-RAM cycles, logic analyser on IC7, one frame's slot table per frame (capture set `2026-11-11/scope`, `chorus_sram_slots.json`) | a logic analyser on the instrument's IC7 (docs/mb87137.md "Delay memory bus") |
| `N_CHORUS_COMBO` | the combined SRAM and input probing of the chorus (capture set `2026-11-12/combo`) | the same, with the chorus input's bits (docs/mb87137.md "Chorus arithmetic from the DAC bus") |
| `N_REVERB_DRAM` | the reverb chip's full-word DRAM captures (capture set `2026-11-12/dram`) | a logic analyser on the reverb's DRAM bus (docs/mb87126.md "DRAM data") |
| `N_REVERB_PROGRAMS` | the five reverb programs read out of the EPROM (`model/tools/ramprog/*_program.json`) | `model/tools/reverbprog.py` on your own EPROM dump |
| `N_REVERB_STEPS`, `N_REVERB_LA32MAP` | the reverb's step program on the DRAM bus and the slots of the LA32's words (capture sets `2026-11-11/scope`, `2026-11-15/reverb`) | docs/mb87126.md "Step program on the DRAM bus" |
| `N_REVERB_DRY`, `N_REVERB_TYPE1` | a dry click and the same click through reverb type 1, audio (capture set `2026-11-10/hw`) | a recording of the instrument's outputs (docs/mb87126.md "Hardware impulse responses") |
| `N_LA32_WORDS` | the LA32's DR-bus words of the synth partials set up through the monitor (capture set `2026-11-15/la32`) | `model/tools/la32/la32bench.py` on an instrument with the monitor |
| `N_LA32_RESFIT` | the fit of the resonance gain constants against the bench's takes (capture set `2026-12-02/resonance`, `fit_move.json`) | `model/tools/la32/resgain.py fit` on your own takes |
| `N_GA_SW` | the software-only gate-array round: one log per test (capture set `2026-11-29/ga-sw`) | `model/tools/gabench.py run TEST --noscope` on an instrument with the monitor |
| `N_FW_PENV` | the firmware bench's pitch-envelope recordings of the instrument (capture set `2026-11-27/fwbench`) | a recording of the instrument playing the bench's MIDI scripts |
| `N_CPU_Q18R`, `N_CPU_HALT`, `N_CPU_HALT_D`, `N_CPU_NMI` | the µPD78312's pins on the logic analyser and the scope: bench sets q18r; q47, q47b; q29 (`cpubus_bench_2026-11-26/q18r`, `cpubus_bench_2026-11-28b/halt*`, `cpubus_bench_2026-11-28c/halt_d`, `cpubus_bench_2026-11-26b/nmi*`) | the CPU's bench programs (`vhdl78312/fw/itest`) run on a chip with the probes of `vhdl78312/fw/itest/README.md` |
| `N_AB_CAL1`, `N_AB_CAL2` | the A/B calibration takes of the clone against the instrument, before and after the output filter's refit, each with its record's `cal.json` | a recording of both instruments side by side (docs/hardware.md "Analog output chain") |
| `N_AB_CMP` | the A/B of 2026-12-07 over the factory bank, compared (`cmp12.json`, `lines12.json`) | the same over your own takes |
| `N_GATE_RAM`, `N_GATE_FLASH` | the board gate's printed checks of build 5dd779d8, loaded into RAM and booted from the flash | `make board-gate` and `s5board.py judge` (hdl/vhla_synth/README.md 6) on your board |
| `N_BOOT_DBG` | one power-on's debug stream on the board, from before the configuration's end (build dce8bc9f) | the debug port's capture (hdl/vhla_synth/README.md 6) |
| `N_ROMCHECK`, `N_S5_BUILD_ID` | the build's proof of absence (`romcheck.txt`) and its build identity, written beside the bitstream | `make bitfile` (needs Vivado and your own images) |
| `N_S5_UTIL` | the build's hierarchical utilisation report (`build/hdl/vhla_synth/reports/util_hier6.rpt`) | `make bitfile`; the committed extract is build c1b89c52's |
| `N_CUTS` | the readbacks of the power-cut campaign on the board (they hold the flash's content) | hdl/vhla_synth/tools/s5cut.py on your board (docs/system.md 7.4.2 "The power-cut campaign on the board") |
| `N_EPROM`, `N_FW_IMAGES` | the D-550's EPROM v1.02 and the CPU's mask ROM | your own dumps |
| `N_FW_COV` | the emulator's coverage runs and their patch file | `make fw-cov` (needs the images) |
| `N_FW_SRC`, `N_FW_BENCH`, `N_FW_D50` | the reconstructed firmware source, the firmware bench's cases and scripts, the D-50 comparison document | private: they hold Roland's code; not in the public tree |

Two scripts call private code of ours, the bench tools for the real instrument: `fig_firmware_penv.py` (the firmware
bench's emulator runs and its note finder) and `fig_validation_cal.py` (the A/B comparison tool's calibration).
They run only in the private tree.
