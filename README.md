<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# A Roland D-550 in an FPGA

This is a tribute to Roland and the D-50. Back in the early '90s, I had the chance to use one—at the time, it felt like
pure magic to me. Nearly 35 years later, I rediscovered these inspiring sounds, and I knew I had to get my hands on a
used D-550.

To better understand the device and explore the potential of AI-assisted, hardware-oriented development, I launched a
small research project to analyze the instrument. The endeavor ended up growing well beyond its initial scope—the CPU,
in particular, proved to be quite a challenge. But it's done: a working FPGA-based hardware clone is complete. And, to
be honest, it's still magic. So, many thanks to Roland and their engineers for creating such a truly magnificent
product.

This project was made possible in no small part by the excellent work of existing projects like Nuked-MT32 and MAME.
Many thanks to them, too.

The hardware is based on Trenz Electronic's
[S7 Mini FPGA board](https://www.trenz-electronic.de/en/S7-Mini-Fully-Open-Source-Module-with-AMD-Spartan-7S25-1C-64-Mbit-HyperRAM/TE0890-02-P1C-5-A);
a nice carrier board is currently a work in progress (`hw/`,
[schematic (PDF)](https://github.com/sittner/vhla-synth/releases/latest/download/d50-carrier-schematic.pdf)). The CPU core, a µPD78312 in VHDL, is a project of its own:
[vhdl78312](https://github.com/sittner/vhdl78312). The research and design process is documented in the
[research document (PDF)](https://github.com/sittner/vhla-synth/releases/latest/download/d50-research.pdf).

## What is here

The D-550's digital part rebuilt in VHDL from the chips' behaviour, measured on a real instrument: the LA32 sound
generator, the reverb and chorus chips, the gate array and the bus, the boot path, the flash CPU that keeps the
battery RAM, the audio output; and the research behind it.

**State:** the D-550's own firmware runs on the design on a Trenz TE0890 module (Spartan-7 `xc7s25`), with MIDI, the LCD
and sound through an I2S DAC board; the board gate compares such a session with the emulator and the chips' models
(`hdl/vhla_synth/README.md` 9, 10). The carrier board (`hw/`: keys, LEDs, LCD, MIDI and audio connectors) is a work in
progress; until it exists, the parts above hang on a breadboard. No ready bitstream is in git: take a release's or
build it with Vivado, and load your own ROM images beside it.

- `hdl/`: the chips and the glue (`la32`, `mb87126`, `mb87137`, `d550`, `hyperram`, `audio_out`, `vol_pot`), the
  boot path (`boot`), the flash CPU (`flash_cpu`), the full design (`vhla_synth`, the top level that becomes the
  bitstream) and the test design that runs the monitor (`stage1`).
- `hw/`: the carrier board (a KiCad project, not finished) and the front panel's drawing: `hw/README.md`.
- `model/emu/`: the emulator's board and chips (the CPU is the µPD78312 repository's); `model/sys/`: the emulator
  joined with the flash CPU's host build; `model/tools/`: the chips' models and the measurement tools.
- `fw/boot/` (the boot ROM: the only program of ours in the bitstream), `fw/flash/` (the flash CPU's program),
  `fw/ann/` and `fw/patches/` (the firmware as an annotation over your own images, and patches against it),
  `fw/cov/` (the emulator's coverage run scripts).
- `docs/`: the research documents; `paper/`: the research document; `docs/checks.md`: the checks.
- `vhdl78312/`: the [CPU repository](https://github.com/sittner/vhdl78312), a submodule: the µPD78312 core, its emulator CPU, the Python machine, the CPU's
  tests and the chip's measurements; ASL (our fork, with the 78K/3 fixes) is its submodule `vhdl78312/asm/asl-current`.
  Nothing of it is copied here: the Makefile and the programs reach it through that folder (`CPU` in the Makefile,
  `model/tools/cpuroot.py` for the programs), and a document that names a CPU file writes the folder in front.
  NEORV32 and Nuked-MT32 come from upstream (submodules).

## The CPU repository and the D-550

The CPU repository is a generic µPD78312 core: beside its README's note on where it started, it names no instrument.
The board it calls "the test board" (`vhdl78312/docs/upd78312/test-board.md`) is the D-550's main board, and its
chip is the D-550's µPD78312G-022. What the CPU's documents once argued from the D-550's firmware and board, the
monitor's procedure on the instrument, and how this repository uses the core's additions (the internal ROM's second
port, the wait input) are in `docs/cpu-d550.md`. The system emulator the CPU repository's tools ask for (`SYS_EMU`)
is this repository's `build/d550emu`; the Makefile sets it. The CPU's gates need no mask ROM image: they load the CPU
repository's own test ROM. The checks here that run the D-550's firmware or call the chip's ROM need your dump of the
mask ROM: one 8 KiB image that the tools read under two names, the inputs `irom` and `ic25` (`docs/checks.md`, "Inputs
outside the public tree"; a link of one name to the other is enough).

## What is not in it, and why

Roland's ROM images (the firmware EPROM, the CPU's mask ROM, the PCM ROMs), the firmware as source and the factory
data are Roland's: they are not here, and no bitstream contains them. The tools read them from your own instrument's
dumps and stop with a message where an image is needed. The manufacturers' documents are not here either; our
documents cite them by title and page. The raw bench captures are not in git, except the CPU's that its checks read:
`vhdl78312/fw/captures` holds them as one archive, and `make` unpacks a set that is missing.

## What to bring

GNU make, Python 3 (3.11 or later; NumPy for the models), a C++17 compiler (g++), GHDL with its mcode and GCC back
ends (`ghdl`, `ghdl-gcc`), a RISC-V GCC for the flash CPU's program (`riscv64-unknown-elf-gcc`; its size check
`flash-fw-sizes` also builds it with clang and lld), `tclsh` for `check-s5cut`, LuaLaTeX with latexmk and biber for
the paper, AMD Vivado for the bitstream. Your own dumps go where `model/tools/need.py`'s table
`INPUTS` puts them (the table in `docs/checks.md`, "Inputs outside the public tree": the EPROM and the mask ROM,
the PCM ROMs, the factory patch bank) and the stored bench captures. A third input, for the CPU's quick
tier `check-hdl-cpu-quick` and the emulator's cycle checks: the chip's function-test data in `build/itest` (the
packed instruction tests `batches.json` and the chip's results `res_dev.json`, made by running the CPU repository's
instruction tests on a real µPD78312 through its monitor: `vhdl78312/fw/itest/README.md`, and the CPU repository's
README, "What to bring"). Without them the checks that need them end with `SKIP <target>: needs ...`, which names
the place. Your inputs and `build/` stay in this folder, also for the CPU repository's programs run from here.

## Build the bitstream

With the assembler built (the first four lines below) and Vivado installed, `make` builds the bitstream:
`build/out/vhla_synth/vhla_synth_top.bit`, about ten minutes. `VIVADO=/path/to/bin/vivado` names another place than
`~/xilinx/2026.1`. No ROM image goes into the bitstream, so none is needed to build it; with your images in place the
build also proves that no byte run of them is in it (`make bitfile ROMCHECK=required` insists on that proof). To play,
the module's flash needs your images: `make flash-images`, then `make flash-data` (`hdl/vhla_synth/README.md` 8, 9).

`make bitfile DEBUG=1` builds the development version with the debug port, which the board gate listens to, into
`build/out/vhla_synth_debug`.

A release on GitHub has a ready bitstream (without the debug port), the research document and the carrier board's schematic as PDFs and the complete sources in one archive (GitHub's own
"Source code" archives lack the submodules). How a release is made: `hdl/vhla_synth/README.md` 13.

## First commands

    git submodule update --init           # the CPU repository, NEORV32, Nuked-MT32
    git -C vhdl78312 submodule update --init   # ASL, our fork, in the CPU repository
    cp vhdl78312/asm/asl-current/Makefile.def.tmpl vhdl78312/asm/asl-current/Makefile.def   # ASL's build settings
    make -C vhdl78312/asm/asl-current asl p2bin   # the patched assembler, once (about a minute)
    make check-hdl-ga-keys                # a chip block's bench (the gate array's key returns)
    make check-fw-ann-images              # with your images: the annotated source and the patches regenerate
    make check-level2                     # every level-2 line; a line whose input is missing says NOT RUN

## Trademarks

Roland, D-50 and D-550 are names or trademarks of Roland Corporation, used here only to say which instrument this
project is about. This project is independent: it is not affiliated with, sponsored by or endorsed by Roland.

## Licence

Copyright (C) 2026 Sascha Ittner. The code and the data of this repository are under the GNU General Public License,
version 3 or any later version (`LICENSE`); the documents (`docs/`, the README files, the research document in `paper/`)
are under Creative Commons Attribution-ShareAlike 4.0 (`LICENSES/CC-BY-SA-4.0.txt`); the carrier board's design files
(`hw/`) are under the CERN Open Hardware Licence Version 2 - Strongly Reciprocal (`LICENSES/CERN-OHL-S-2.0.txt`). The LA32 files that come
from Nuked-MT32 or are transcribed from it are under GPL-2.0-or-later; the flash CPU is NEORV32's, under BSD-3-Clause, whose notice goes
with every bitstream; `NOTICE.md` lists each third-party part, its licence and what we changed, and `REUSE.toml` the
files that carry no header of their own. Not in this repository: Roland's ROM images (firmware, mask ROM, PCM), the
firmware as source and factory data, because they are Roland's: the tools read them from the user's own instrument
and stop with a message where an image is needed; and the manufacturers' documents, which our documents cite by
title and page.
