#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""This tree's own entries for the shared check helpers (need.py, livepaths.py, headers.py, pubscan.py): the inputs,
exceptions and tables of the D-550 clone and of the private tree. The helpers are the same files in every repository
(the split map's side both) and hold only what the CPU repository needs; they read this module, when the tree has one,
through model/tools/cpuroot.py's tree_data() and add its entries to their own. Data only: no code runs here.
"""

# ---- need.py ---------------------------------------------------------------------------------------------------------
# where each kind of input comes from (WHERE's form: prefix, what, where); put in front of need.py's own rows, the
# specific before the general
NEED_WHERE = [
    ('roms/firmware/D550-V1.02.bin', 'the D-550 EPROM v1.02', 'your own dump in roms/firmware, not in git'),
    ('roms/firmware/D550-V1.01.bin', 'the D-550 EPROM v1.01', 'your own dump in roms/firmware, not in git'),
    ('roms/firmware/D50-V', 'a D-50 EPROM image', 'your own dump in roms/firmware, not in git'),
    ('roms/firmware/D550-uPD78312G-022-irom.bin', 'the D-550\'s uPD78312 mask ROM image',
     'your own dump in roms/firmware, not in git'),
    ('roms/firmware/d78312g-022_15179266.ic25', 'the D-550\'s uPD78312 mask ROM image (MAME\'s file name)',
     'your own dump in roms/firmware, not in git'),
    ('roms/pcm', 'the PCM ROM images', 'your own dumps in roms/pcm, not in git'),
    ('fw/d550', 'the firmware source', 'fw/d550, private, not in the public tree'),
    ('fw/d50', 'the D-50 firmware notes', 'fw/d50, private, not in the public tree'),
    ('assets/sysex', 'the factory patch bank', 'assets/sysex, not in git'),
    ('assets', 'the stored bench captures', 'assets/, not in git'),
    ('build/fw-cov', 'the firmware coverage runs', 'make fw-cov (needs the firmware images)'),
    ('build/hdl/flash_cpu/reports', 'the flash CPU\'s Vivado reports', 'make fcpu-syn (Vivado; never committed)'),
    ('build/hdl/vhla_synth/reports', 'the bitstream build\'s Vivado reports', 'make bitfile (Vivado; never committed)'),
    ('hdl/vhla_synth/tools/testdata', 'the board\'s flash readbacks of the power-cut runs',
     'hdl/vhla_synth/tools/testdata, private, not in the public tree'),
    ('model/tools/ramprog', 'the reverb programs recovered from the chip\'s DRAM captures',
     'model/tools/ramprog/*_program.json, private, not in the public tree'),
    ('fw/cov/memcard.card', 'the memory card image of the factory data', 'fw/cov/memcard.card, private, not in the public tree'),
    ('hdl/ext/neorv32', 'the NEORV32 submodule', 'git submodule update --init hdl/ext/neorv32'),
    ('ref/Nuked-MT32', 'the Nuked-MT32 submodule', 'git submodule update --init ref/Nuked-MT32'),
    ('roms/firmware/upd78312-irom.bin', 'the D-550\'s uPD78312 mask ROM image', 'your own dump in roms/firmware, not in git'),
    ('roms', 'a ROM image', 'your own dumps in roms/, not in git'),
    ('ext-storage', 'the big-data disk', 'ext-storage, not in git'),
    ('docs/upd78312/manual', 'the transcripts of NEC\'s µPD78312 manual', 'docs/upd78312/manual, private, not in the public tree'),
]
# the classes of this tree's inputs (need.py's CLASS form: prefix, class; in front of need.py's own rows)
NEED_CLASS = [
    ('roms', 'rom'),
]
# the places of the inputs, by key (need.py's INPUTS)
NEED_INPUTS = {
    'irom': 'roms/firmware/upd78312-irom.bin',               # the D-550's uPD78312 mask ROM, dumped (8 KiB)
    'ic25': 'roms/firmware/d78312g-022_15179266.ic25',       # the same 8 KiB under MAME's file name
    'eprom': 'roms/firmware/D550-V1.02.bin',                 # the D-550 EPROM v1.02
    'eprom101': 'roms/firmware/D550-V1.01.bin',              # the D-550 EPROM v1.01
    'pcm_a': 'roms/pcm/D50-PCM-ROM-A-IC30.bin',              # the PCM ROM A (IC30)
    'pcm_b': 'roms/pcm/D50-PCM-ROM-B-IC29.bin',              # the PCM ROM B (IC29)
    'pcm': 'roms/pcm',                                       # the folder of both
    'sysex': 'assets/sysex/PN-D50-00.syx',                   # the factory patch bank
    'memcard': 'fw/cov/memcard.card',                        # a memory card image of the factory data
}

# ---- livepaths.py ----------------------------------------------------------------------------------------------------
# known missing paths: reported (KNOWN), not failed; each entry says what the reference is
LIVE_KNOWN = {
    ('paper/tools/fig_clone_audio.py', 'ref/coef_2026-11-30.txt'): 'a header line it writes, short for '
        'hdl/audio_out/ref/coef_2026-11-30.txt (exists); not a read',
    ('model/tools/fwcmp.py', 'fw/d50/names.txt'): 'NAMES; the files are fw/d50/names-v<ver>.txt since '
        'fw-d50-names writes per version',
    ('fw/itest/results/overnight_2026-11-17/checks.txt', 'hdl/upd78312/tb/tb_decode.vhd'): 'a stored log (on this side '
        'by the split map): a report line of a bench that has been removed since; not a read',
}
# files that name paths outside the public tree by design (the paper's inputs table)
LIVE_NAMES_ELSEWHERE = {'paper/tools/inputs.sh'}
# the private firmware source, which the firmware tools' private-direction commands read
LIVE_PRIVATE_SOURCE = ('fw/d550/', 'fw/d50/')
# a path pattern of the private firmware source, for the need lines (livepaths.py PRIV_RX)
LIVE_PRIVATE_RX = r'fw/d550?(?:/[\w.*{}$()+-]*)*'
# the Makefile's target prefixes beside check- / hdl- / fw- that docs/checks.md names
LIVE_TARGET_PREFIXES = ('board', 'flash', 'flash-fw', 'fcpu', 'boot', 'stage1')
# folders with their own make targets (make -C DIR ...)
LIVE_SUB_MAKES = ('fw/flash',)
_TB_GA = 'hdl/d550/tools/tbrun.py'
_TB_GA_WHY = 'IROM / EPROM are the emulator runs of gate1-3 (emu_cmd, gate3_inputs); keys, keys_plants and hyper are GHDL benches'
# a path a program names that the target's own path through it never reads: (target, path, program) -> why
LIVE_NOT_READ = {
    **{(t, p, _TB_GA): _TB_GA_WHY for t in ('check-hdl-ga-keys', 'check-hdl-ga-hyper', 'check-hdl-ga-keys-plants')
       for p in ('roms/firmware/D550-V1.02.bin', 'roms/firmware/d78312g-022_15179266.ic25')},
    ('check-emu-strexit-plants', 'build/itest', 'model/tools/emustrexit.py'):
        'the fallback of CHIP_ITEST, which the recipe sets (its need line names $(CHIP_ITEST)/bq)',
    ('check-gabench', 'assets/captures/2026-11-29/ga-sw', 'model/tools/gabench.py'):
        'a part of the check (benchcmp): without the captures it prints its own SKIP line (need.line) and the rest runs',
    ('check-emu-extint', 'assets/cpubus_bench_2026-11-28d', 'vhdl78312/model/tools/extint/q54pulses.py'):
        'optional: where the captures are, the committed pulse table is made again and compared; without them it says so',
}
# programs a CPU file runs that are built from this tree's sources: listed (NOTE), not failed
LIVE_PRODUCTS = {'build/d550emu': 'model/emu/d550.cpp'}
# a public file another piece owns whose import of a private program waits for its owner: listed (LATER), not failed
LIVE_IMPORTS_ELSEWHERE = {
    'paper/tools/fig_validation_cal.py': 'imports the private A/B comparison abcmp.py: paper/ is the paper\'s piece '
                                         '(abcmp.py public, or the figure from the committed paper/data alone)',
}

# ---- headers.py ------------------------------------------------------------------------------------------------------
# third-party origins: the copyright line it adds and the licence the file keeps (NOTICE.md)
HEADER_ORIGINS = {
    'nuked': ('Copyright (C) 2024, 2025 nukeykt (Nuked-MT32: the arithmetic is transcribed from its la32.cpp)',
              'GPL-2.0-or-later'),
}
# files transcribed from a third party's code
HEADER_DERIVED = {
    'model/tools/la32/la32sched.h': 'nuked',
    'hdl/la32/rtl/la32.vhd': 'nuked',
}
# generated sources of the design: path -> (generator, origin)
HEADER_GENERATED = {
    'hdl/la32/rtl/la32_gen_pkg.vhd': ('hdl/la32/tools/gen_ctl.py', 'nuked'),
    'hdl/mb87126/rtl/mb87126_rom_pkg.vhd': ('hdl/mb87126/tools/gen_rom.py', None),
    'hdl/mb87137/rtl/mb87137_rom_pkg.vhd': ('hdl/mb87137/tools/gen_rom.py', None),
    'hdl/vol_pot/rtl/vol_pot_table_pkg.vhd': ('hdl/vol_pot/tools/gen_table.py', None),
    'model/emu/mb87126_step_table.h': ('model/tools/ramprog/rvprog.py', None),
}

# ---- pubscan.py ------------------------------------------------------------------------------------------------------
# the review's units (the rules review and finding: "docs/review/la32.md", a unit name followed by F and a finding
# number)
PUBSCAN_REVIEW_UNITS = ('la32', 'chorus', 'reverb', 'nvram', r'd550-\w+', 'fw-ann')
# the hosts' private folders beside the generic ones (the rule host-folder: the bench host's checkout folders, named
# after the instrument, under the home)
PUBSCAN_HOST_FOLDERS = ('d-?50',)
# files whose S-numbers are their own vocabulary (the S-forms of the rule session are no hit there)
PUBSCAN_OWN_S_FILES = {
    'fw/flash/judge/': 'the flash judge\'s rule classes S0-S10 (judge.c\'s head, fw/flash/README.md)',
    'docs/mb87137.md': 'the chorus chip\'s sums S1 / S2 of its two blocks',
}
# the firmware class (--images): the images, the factory data folder and the firmware source
PUBSCAN_IMAGES = ['roms/firmware/D550-V1.02.bin', 'roms/firmware/D550-V1.01.bin', 'roms/firmware/D50-V2.22.bin',
                  'roms/firmware/D550-uPD78312G-022-irom.bin', 'roms/pcm/D50-PCM-ROM-A-IC30.bin',
                  'roms/pcm/D50-PCM-ROM-B-IC29.bin']
PUBSCAN_SYSEX = 'assets/sysex'
PUBSCAN_SOURCE = 'fw/d550'
