# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# The clone repository's part of the Makefile: the D-550's chips, the glue, the boot path, the stages, the
# flash CPU, the emulator's board, the firmware annotation's public tools, the paper. Included after
# mk/cpu.mk, whose variables and helper rules it uses.

N_IROM  = roms/firmware/upd78312-irom.bin
N_IC25  = roms/firmware/d78312g-022_15179266.ic25
N_EPROM = roms/firmware/D550-V1.02.bin
N_EMU   = $(N_IC25) $(N_EPROM)
N_PCM   = roms/pcm/D50-PCM-ROM-A-IC30.bin roms/pcm/D50-PCM-ROM-B-IC29.bin
N_SYX   = assets/sysex/PN-D50-00.syx
N_NEO   = hdl/ext/neorv32/rtl/core/neorv32_package.vhd
# the system emulator the CPU repository's tools run the monitor in (model/tools/cpuroot.py sys_emu: fw/remon,
# fw/itest, fw/periph, the emulator CPU's serial and A/D checks): the D-550's emulator
export SYS_EMU ?= $(CURDIR)/build/d550emu
L2_LINES   += live public-machine fw-ann-images la32 int d550 hyperram boot reverb chorus-audio audio-volume vol synth flash fcpu
L2_live     = check-live-paths check-need-lines check-public-imports
L2_public-machine = check-public-machine
L2_fw-ann-images = check-fw-ann-images
L2_la32     = check-la32-pkg check-hdl-la32-quick check-la32
L2_int      = check-hdl-synth-int check-emu-int
L2_d550     = check-hdl-ga-keys check-hdl-ga-hyper check-hdl-ga-int2
L2_hyperram = check-hdl-hyperram-quick
L2_boot     = check-hdl-boot-units check-hdl-boot-flash check-hdl-synth-join
L2_reverb   = check-mb87126-pkg check-hdl-reverb-quick
L2_chorus-audio = check-mb87137-pkg check-hdl-chorus-gate2 check-hdl-audio-gate1
L2_audio-volume = check-hdl-audio-volume
L2_vol      = check-hdl-vol
L2_synth   = check-hdl-synth-quick check-hdl-synth-lcd check-hdl-synth-unit check-hdl-synth-join check-s5cut check-romcheck5
L2_flash    = check-flash-fw-host flash-fw-sizes
L2_fcpu     = check-hdl-fcpu check-fcpu-rfcheck

# ---- this tree's own checks of its files, names and need lines ------------------------------------------------------
# the live set's check (docs/checks.md level 2; model/tools/livepaths.py): every path a live target (make -n -B over
# every target) or a script it reaches names exists, and docs/checks.md names no target that does not; nothing
# private, seconds. `livepaths.py dead DIR` lists what nothing live reads
check-live-paths:
	python3 model/tools/livepaths.py check
.PHONY: check-live-paths
# the need lines of the public targets (docs/checks.md "Inputs outside the public tree"; livepaths.py needs): for every
# target docs/checks.md names, each path outside the public tree that its tree's recipes, its prerequisites, the
# programs its recipes run or the C / C++ sources of the programs it builds name is in a need line of that tree, and
# need/<target> is the first prerequisite of every target that has one; nothing private, seconds. The planted fault:
# make check-need-lines NEED_PLANT=NEED_check-la32= (a need line taken away) must fail
check-need-lines:
	python3 model/tools/livepaths.py needs $(NEED_PLANT)
.PHONY: check-need-lines
# the imports (livepaths.py imports; docs/checks.md level 2): every module a program here imports is in this tree, the
# standard library or a known third-party one. Seconds, nothing private. The self-test plants missing modules
check-public-imports:
	python3 model/tools/livepaths.py imports --selftest
	python3 model/tools/livepaths.py imports
.PHONY: check-public-imports
# the public set's text, the class machine (model/tools/pubscan.py): no host, address, user, home or session path in a
# public file; a hit not in docs/public-text-rest.txt fails; seconds, nothing private. The other classes (private
# places, project shorthand, factory data by name) are run by hand: pubscan.py check
check-public-machine:
	python3 model/tools/pubscan.py selftest
	python3 model/tools/pubscan.py check --class machine
.PHONY: check-public-machine

build/irom_dump/dump78312.bin: fw/irom_dump/dump78312.asm $(CPU)/model/tools/aslcheck.py build/dasm78k3
	@mkdir -p build/irom_dump
	$(ASL) -q -L -i $(ASLINC) -olist build/irom_dump/dump78312.lst -o build/irom_dump/dump78312.p $<
	$(P2BIN) -q build/irom_dump/dump78312.p $@ -r '$$0-$$ffff' -l 0
	python3 $(CPU)/model/tools/aslcheck.py $@ build/irom_dump/dump78312.lst

FW_EPROM ?= $(N_EPROM)
# the mask ROM image (N_IC25: the same 8 KiB as N_IROM under MAME's file name)
FW_IROM  ?= $(N_IC25)
# the firmware annotation over your own images (fw/ann/README.md, model/tools/fwann.py): its public tools. The
# annotation itself is written from the private source (never in a public tree); a reader
# regenerates the source from it and the images.
#   fw-gen               your own images + fw/ann -> the annotated source in build/fw-gen (FW_GEN), assembled and
#                        compared with the stored hashes
#   check-fw-ann-images  fw-gen; every patch in fw/patches regenerates its stored source and image hashes; the leak check
#                        (no instruction, no image number in fw/ann and fw/patches); the render check (every instruction's
#                        default rendering assembles back to its bytes). If it breaks, a reader's own images no longer
#                        give the annotated source or the patched firmware SI1
#   fw-patch NAME=n EDITED=dir [BASE=fw/patches/m.patch]   make-patch: an edited source tree -> fw/patches/n.patch
#   fw-rebase            every patch in fw/patches carried onto the current fw/ann (chains in order)
FWANN     = python3 model/tools/fwann.py
FWANN_IMG = --eprom $(FW_EPROM) --irom $(FW_IROM)
FW_GEN   ?= build/fw-gen
NEED_fw-gen = $(FW_EPROM) $(FW_IROM)
fw-gen: need/fw-gen build/dasm78k3
	rm -rf $(FW_GEN)
	$(FWANN) generate --ann fw/ann $(FWANN_IMG) -o $(FW_GEN) --assemble
NEED_check-fw-ann-images = $(FW_EPROM) $(FW_IROM)
check-fw-ann-images: need/check-fw-ann-images fw-gen
	$(FWANN) check-patches --ann fw/ann $(FWANN_IMG) fw/patches
	$(FWANN) leakcheck --ann fw/ann fw/patches
	$(FWANN) render-check $(FWANN_IMG)
NEED_fw-patch = $(FW_EPROM) $(FW_IROM)
fw-patch: need/fw-patch build/dasm78k3
	@test -n "$(NAME)" -a -n "$(EDITED)" || { echo "usage: make fw-patch NAME=name EDITED=dir [BASE=fw/patches/other.patch] [ACCEPT=\"FILE:LABEL ...\"]"; exit 1; }
	$(FWANN) make-patch --ann fw/ann $(FWANN_IMG) --edited $(EDITED) --name $(NAME) $(if $(BASE),--base $(BASE)) \
		$(foreach k,$(ACCEPT),--accept-copy $(k)) -o fw/patches/$(NAME).patch
NEED_fw-rebase = $(FW_EPROM) $(FW_IROM)
fw-rebase: need/fw-rebase build/dasm78k3
	$(FWANN) rebase $(FWANN_IMG) $(wildcard fw/patches/*.patch)
.PHONY: fw-gen check-fw-ann-images fw-patch fw-rebase
#   fw-tonecheck    (model/tools/tonecheck.py) the five runs fw/cov/extra/tone_*.txt in build/d550emu (--fast, the
#                   LA32 log with PCs, watches, the timer 1 marks) into build/tonecheck/: about a minute each.
#   check-fw-tone   every LA32 word of the tone code and every cell it reads against the restatement in tonecheck.py
#                   (docs/firmware.md, "Tone parameter -> LA32 word"): one minute; then its planted faults, one per group
#                   (about 20 minutes). Makes the runs first if build/tonecheck has none.
fw-tonecheck: build/d550emu
	python3 model/tools/tonecheck.py run
check-fw-tone: build/d550emu
	@test -f build/tonecheck/tone_mod.la32 || python3 model/tools/tonecheck.py run
	python3 model/tools/tonecheck.py check
	python3 model/tools/tonecheck.py selftest
.PHONY: fw-tonecheck check-fw-tone
#   fw-la32who      which instruction writes each LA32 word of an emulator run: FW_SCRIPT (a MIDI script, default the
#                   one note of fw/cov/extra/note.txt), FW_FROM / FW_TO (seconds), FW_WHO_OPT (e.g. --pitch --partial 0).
#                   model/tools/la32who.py joins --la32-log with --trace by sequence and checks the join. Needs make fw-cov once.
FW_SCRIPT ?= fw/cov/extra/note.txt
FW_FROM ?= 9.99
FW_TO ?= 15.5
fw-la32who: build/d550emu
	python3 model/tools/la32who.py $(FW_SCRIPT) --from $(FW_FROM) --to $(FW_TO) $(FW_WHO_OPT)
# the effect parameters (docs/firmware.md, "The effect parameters"): the run fxparam of fw/cov with the
# temporary area, the settings and the two work areas watched; at each time of fw/cov/fxparam.chk every word the
# parameter code stores must be the one model/tools/fxparam.py makes of the parameters. Then the check's own test:
# it must fail on each of seven formulas made wrong on purpose. About 20 s.
N_FXRAM = fw/cov/extra/fxram.nvram fw/cov/extra/fxram.card
NEED_check-fw-fxparam = $(N_EMU) $(N_PCM) $(N_FXRAM)
check-fw-fxparam: need/check-fw-fxparam build/d550emu
	@mkdir -p build/fxparam
	build/d550emu --irom $(FW_IROM) --eprom $(FW_EPROM) --seconds 57 --adcr 0x90 --midi-in fw/cov/fxparam.txt \
		--keys fw/cov/fxparam.keys --watch C480-C5C1:w --watch CD74-CDB3:w --watch FE02:w --watch DC00-DEAF:w \
		--watch-log build/fxparam/watch.txt > build/fxparam/emu.log 2>&1
	python3 model/tools/fxparam.py words $(FW_EPROM) build/fxparam/watch.txt fw/cov/fxparam.chk
	python3 model/tools/fxparam.py selftest $(FW_EPROM) build/fxparam/watch.txt fw/cov/fxparam.chk
	# reverb types 17-32 from a tone RAM and a card image (N_FXRAM: fw/cov/extra/fxram.*)
	python3 model/tools/fwcov.py image $(word 1,$(N_FXRAM)) build/fxparam/fxram.nv
	python3 model/tools/fwcov.py image $(word 2,$(N_FXRAM)) build/fxparam/fxram.crd
	build/d550emu --irom $(FW_IROM) --eprom $(FW_EPROM) --seconds 27 --adcr 0x90 --midi-in fw/cov/extra/fxram.txt \
		--nvram-in build/fxparam/fxram.nv --card build/fxparam/fxram.crd --watch C480-C5C1:w --watch CD74-CDB3:w \
		--watch FE02:w --watch FE10:w --watch DC00-DEAF:w --watch-log build/fxparam/fxram.txt > build/fxparam/fxram.log 2>&1
	python3 model/tools/fxparam.py words $(FW_EPROM) build/fxparam/fxram.txt fw/cov/extra/fxram.chk \
		--nvram build/fxparam/fxram.nv --card build/fxparam/fxram.crd
	python3 model/tools/fxparam.py selftest $(FW_EPROM) build/fxparam/fxram.txt fw/cov/extra/fxram.chk \
		--nvram build/fxparam/fxram.nv --card build/fxparam/fxram.crd
.PHONY: check-fw-fxparam
# the key matrix (docs/firmware.md, "The key matrix"): the table's rows against the image (the firmware's
# own key names L:6AF5 and its key table L:6B95) and against two runs: uitest (the test mode's panel test shows a name
# for every place of the matrix) and uikeys (every place pressed on the play page, a mark on every handler). Then
# the check's own test: it must fail on a copy of the document with two names exchanged and on one with a handler
# changed. model/tools/keycheck.py; two emulator runs, about ten minutes of CPU.
check-fw-keys: build/d550emu
	@mkdir -p build/keys
	build/d550emu --irom $(FW_IROM) --eprom $(FW_EPROM) --seconds 48 --keys fw/cov/uitest.keys \
		--lcd-log build/keys/uitest.lcd > build/keys/uitest.log 2>&1
	build/d550emu --irom $(FW_IROM) --eprom $(FW_EPROM) --seconds 187 --adcr 0x90 --keys fw/cov/uikeys.keys \
		$$(python3 model/tools/keycheck.py --marks docs/firmware.md) --mark-log build/keys/uikeys.marks > build/keys/uikeys.log 2>&1
	python3 model/tools/keycheck.py docs/firmware.md $(FW_EPROM) build/keys
	python3 model/tools/keycheck.py --selftest docs/firmware.md $(FW_EPROM) build/keys
.PHONY: check-fw-keys

# the code / data split against the emulator (docs/firmware.md "Tools"):
#   fw-cov        run the coverage runs of fw/cov/runs.txt in build/d550emu (cycle mode: about 30 minutes
#                 on four cores, 90 CPU minutes) -> build/fw-cov/*.cov
#   check-fw-cov  every address executed in a run must be an instruction start of the source, every transfer the emulator
#                 saw (bank of a call into the window, target of a register branch) must be in the trace
#   fw-entries    rewrite fw/cov/d550-v102.entries (what the trace takes from the runs) after the runs or the tracer changed
#   fw-stats      bytes per class and region with the evidence of each class and the open list
#   fw-callgraph  subroutines, callers, callees, I/O and RAM touched -> build/fw-src/callgraph.txt; prints the block table
fw-cov: build/d550emu
	python3 model/tools/fwcov.py run
check-fw-cov: build/dasm78k3 model/tools/fwcov.py model/tools/fwtrace.py fw/cov/d550-v102.entries
	python3 model/tools/fwcov.py check
fw-entries: build/dasm78k3
	python3 model/tools/fwcov.py entries
fw-stats: build/dasm78k3
	python3 model/tools/fwsrc.py stats $(FW_EPROM) --irom $(FW_IROM)
fw-callgraph: build/dasm78k3
	python3 model/tools/fwsrc.py callgraph $(FW_EPROM) --irom $(FW_IROM) -o build/fw-src
.PHONY: fw-cov check-fw-cov fw-entries fw-stats fw-callgraph

# the monitor's programs that drive the D-550's chips (fw/remon/prog here; the monitor itself is the CPU side's): in a
# tree whose CPU side is a submodule, mk/cpu.mk's pattern rule looks for them in the CPU tree, so this tree names its
# own (a static pattern rule: it comes before the CPU part's pattern rule)
ifneq ($(CPU),.)
REMON_CLONE = $(patsubst fw/remon/prog/%.asm,build/remon/%.bin,$(wildcard fw/remon/prog/*.asm))
$(REMON_CLONE): build/remon/%.bin: fw/remon/prog/%.asm $(CPU)/model/tools/aslcheck.py build/dasm78k3
	@mkdir -p build/remon
	$(ASL) -q -L -i $(ASLINC) -olist build/remon/$*.lst -o build/remon/$*.p $<
	$(P2BIN) -q build/remon/$*.p build/remon/$*_full.bin -r '$$0-$$ffff' -l 0
	python3 $(CPU)/model/tools/aslcheck.py build/remon/$*_full.bin build/remon/$*.lst
	$(P2BIN) -q build/remon/$*.p $@ -r '$$c000-$$c0bf' -l 0
endif

NEED_check-remon = $(N_EMU) $(N_PCM)
check-remon: need/check-remon build/remon/remon.bin build/d550emu
	python3 $(CPU)/fw/remon/test_emu.py
	python3 model/tools/remonchips.py test-emu
.PHONY: check-remon

# the bench round for the gate array and the LA32's CPU side (model/tools/gabench.py): the tool's self-test (script
# builder and refusals, the routine's listing, decoders and identity checks on synthetic records), then every test
# list through the emulator in cycle mode. Needs the factory bank (N_SYX) for the patch whose words the lists send back
build/chbench/chord_fx.txt: build/d550emu
	@mkdir -p build/chbench
	python3 model/tools/d50syx.py temp $(N_SYX) 0 -o build/chbench/p11.syx > /dev/null
	printf "10.0 @build/chbench/p11.syx 50\n13.0 90 3C 7F\n13.01 90 40 7F\n13.02 90 43 7F\n" > build/chbench/chord.txt
	build/d550emu --irom $(N_IC25) --eprom $(N_EPROM) --seconds 16 --midi-in build/chbench/chord.txt --la32-log build/chbench/chord.la32 --fx-log $@ > /dev/null 2>&1
NEED_check-gabench = $(N_SYX) $(N_EMU) $(N_IROM) $(N_PCM)
check-gabench: need/check-gabench build/remon/gaseq.bin build/remon/remon.bin build/d550emu build/chbench/chord_fx.txt
	python3 model/tools/gabench.py check
	python3 model/tools/gabench.py emuall
	python3 model/tools/gabench.py benchcmp
	python3 model/tools/emukeys.py
.PHONY: check-gabench

# integer chorus (model/emu/mb87137_int.h) against the Python reference that is checked against the hardware captures
build/chint_check: model/tools/ramprog/chint_check.cpp model/emu/mb87137_int.h model/emu/mb87137_rom.h
	@mkdir -p build
	$(CXX) $(CXXFLAGS) -o $@ $<
# + the ROM interpreter (model/emu/mb87137_rom.h, the emulator's chorus): = chprog.py word for word, = mb87137_int.h per
# sample; the emulator's default chorus is the ROM image and is heard (chrom_wav.py)
NEED_check-chorus = $(N_EMU) assets/captures/2026-11-12/dac/dimU.syx
check-chorus: need/check-chorus build/chint_check build/d550emu
	python3 model/tools/ramprog/chint_check.py
	python3 model/tools/ramprog/chprog.py 10 600
	python3 model/tools/ramprog/chrom_check.py 10 600
	python3 model/tools/ramprog/chrom_wav.py
.PHONY: check-chorus
# the chorus models on the stored DAC-bus captures of the factory Dimension patch (a need line, not in git): the exact output recovery
# (reverb chip's DAC rule) and mb87137int / chprog.py / mb87137_rom.h against all 6 windows
NEED_check-chorus-captures = assets/captures/2026-11-12/dac model/tools/ramprog/dac_dimU_program.json
check-chorus-captures: need/check-chorus-captures build/chint_check build/d550emu
	python3 model/tools/ramprog/chorusexact.py
	python3 model/tools/ramprog/chdim.py
.PHONY: check-chorus-captures
# the chorus chip's take of a program write (the emulator's take rule, Mb87137Rom::take_word: the first clock after the
# commit with phase >= 6 in a word without a fetch, the word behind it; else the next frame) against the 63 registers' write
# timing records (docs/mb87137.md, "Write timing against the CPU's write strobe"; model/tools/ramprog/chtake.py: every
# commit outside 1.5 steps of a fetch run's start must act in the frame the record measured). About a minute.
# check-emu-chorus-take-plants (once, when the check changes: docs/checks.md rule 3): the plant (the write acts in the
# word behind its clock, CHORUS_PLANT_TAKE_AT_ONCE) must fail by its own diagnostic ("differ outside it")
build/chint_check-plant-take: model/tools/ramprog/chint_check.cpp model/emu/mb87137_int.h model/emu/mb87137_rom.h
	@mkdir -p build
	$(CXX) $(CXXFLAGS) -DCHORUS_PLANT_TAKE_AT_ONCE -o $@ $<
NEED_check-emu-chorus-take = assets/captures/2026-11-14/chorus
check-emu-chorus-take: need/check-emu-chorus-take build/chint_check
	python3 model/tools/ramprog/chtake.py build/chint_check
NEED_check-emu-chorus-take-plants = assets/captures/2026-11-14/chorus
check-emu-chorus-take-plants: need/check-emu-chorus-take-plants build/chint_check-plant-take
	@python3 model/tools/ramprog/chtake.py build/chint_check-plant-take > build/chtake-plant.txt; rc=$$?; cat build/chtake-plant.txt; \
	  if [ $$rc -eq 1 ] && grep -q 'differ outside it' build/chtake-plant.txt; \
	  then echo "plant take-at-once: caught by its diagnostic (commits act in another frame than measured)"; \
	  else echo "plant take-at-once: NOT CAUGHT by its diagnostic (exit $$rc)"; exit 1; fi
.PHONY: check-emu-chorus-take check-emu-chorus-take-plants

# the reverb chip as a step machine (docs/mb87126.md, "Reference as a step machine"): model/emu/mb87126_step.h runs the control
# table of model/tools/ramprog/rvprog.py (emitted as model/emu/mb87126_step_table.h). check-reverb needs no bench data: the
# emitted table is rvprog.py's; rvprog.py's machine = the formulas on random values; the C++ step machine = rvprog.py's Chip
# per-step dump line for line; = the frame core in chip timing on random programs (rvstep_check lock) and in four emulator
# runs (hall, delay, gate, room; EQ boost and cut). About a minute. check-reverb-plants (once, when a check changes:
# docs/checks.md rule 3): the two planted faults (rvcheck.py faults) must make the checks fail.
build/rvstep_check: model/tools/ramprog/rvstep_check.cpp model/emu/mb87126_step.h model/emu/mb87126_step_table.h model/emu/mb87126_core.h
	@mkdir -p build
	$(CXX) $(CXXFLAGS) -o $@ $<
build/core_ir: model/tools/ramprog/core_ir.cpp model/emu/mb87126_core.h
	@mkdir -p build
	$(CXX) $(CXXFLAGS) -o $@ $<
NEED_check-reverb = $(N_EMU)
check-reverb: need/check-reverb build/rvstep_check build/d550emu
	python3 model/tools/ramprog/rvcheck.py table
	python3 model/tools/ramprog/rvprog.py check
	python3 model/tools/ramprog/rvcheck.py dumps
	build/rvstep_check lock 40 3000
	python3 model/tools/ramprog/rvcheck.py emu
check-reverb-plants: build/rvstep_check
	python3 model/tools/ramprog/rvcheck.py faults
.PHONY: check-reverb check-reverb-plants
# the reverb checks on the stored captures (a need line, not in git), each against its documented count: verify.py, core_check,
# rvprog.py's table on the DRAM and DAC captures (gate 1), dacround.py, the rvdac.py wet relations, tonesteps.py and the step
# machine on its frames, R31, heqcheck.py (low and high EQ fine parts; program words from the emulator), the faults again
# the program of the la32map / DAC-bus probes (the four-partial setup of docs/tools.md)
build/chbench_map/chord_fx.txt: build/d550emu
	@mkdir -p build/chbench_map
	python3 model/tools/d50syx.py temp $(N_SYX) 0 --copy-upper --set 417=50 --set 35=100 --set 99=100 --set 227=100 --set 291=100 --set 407=36 -o build/chbench_map/p11.syx > /dev/null
	printf "10.0 @build/chbench_map/p11.syx 50\n13.0 90 3C 7F\n13.01 90 40 7F\n13.02 90 43 7F\n" > build/chbench_map/chord.txt
	build/d550emu --irom $(N_IC25) --eprom $(N_EPROM) --seconds 16 --midi-in build/chbench_map/chord.txt --la32-log build/chbench_map/chord.la32 --fx-log $@ > /dev/null 2>&1
# (each set by name: their parent folder is there as soon as the CPU repository's captures.py has unpacked its own set)
N_RVCAP = $(addprefix assets/captures/,2026-11-12/dram 2026-11-12/dac 2026-11-13/fp 2026-11-15/reverb)
NEED_check-reverb-captures = $(N_SYX) $(N_EMU) $(N_RVCAP) $(addprefix model/tools/ramprog/,$(addsuffix _program.json,t5 t5eqb t5eqc t5type11 t5type15))
check-reverb-captures: need/check-reverb-captures build/d550emu build/chbench_map/chord_fx.txt
	python3 model/tools/ramprog/rvcheck.py captures
	python3 model/tools/ramprog/rvcheck.py faults-captures
.PHONY: check-reverb-captures

# ---- MB87137 (chorus) in VHDL (hdl/mb87137/README.md): its gates ----------------------------------------------------
CHO_W   = build/hdl/mb87137
CHO_PKG = hdl/mb87137/rtl/mb87137_rom_pkg.vhd
CHO_RTL = $(CHO_PKG) hdl/mb87137/rtl/mb87137_pkg.vhd hdl/mb87137/rtl/mb87137.vhd hdl/mb87137/rtl/mb87137_lines.vhd \
          hdl/mb87137/rtl/mb87137_wrap.vhd
CHO_TB  = hdl/mb87137/tb/tb_mb87137_dump.vhd hdl/mb87137/tb/tb_mb87137_wr.vhd hdl/mb87137/tb/tb_mb87137_rd.vhd
VIVADO ?= $(HOME)/xilinx/2026.1/Vivado/bin/vivado
XSDB ?= $(HOME)/xilinx/2026.1/Vivado/bin/xsdb
$(CHO_W)/tb.stamp: $(CHO_RTL) $(CHO_TB)
	@mkdir -p $(CHO_W)
	ghdl -a --std=08 --workdir=$(CHO_W) $(CHO_RTL) $(CHO_TB)
	cd $(CHO_W) && ghdl -e --std=08 --workdir=. tb_mb87137_dump && ghdl -e --std=08 --workdir=. tb_mb87137_wr && ghdl -e --std=08 --workdir=. tb_mb87137_rd
	touch $@
hdl-chorus-tb: $(CHO_W)/tb.stamp
# the committed program ROM package is what its generator gives from the words read out of the chip (+ the checks
# the VHDL's timing rests on); seconds. If it breaks, the chorus runs another program than the chip's
check-mb87137-pkg:
	@mkdir -p $(CHO_W)/pkg
	python3 hdl/mb87137/tools/gen_rom.py model/tools/ramprog/mb87137_rom.txt $(CHO_W)/pkg/mb87137_rom_pkg.vhd
	python3 model/tools/pkgcmp.py $(CHO_PKG) $(CHO_W)/pkg/mb87137_rom_pkg.vhd
.PHONY: check-mb87137-pkg
# gate 1: word for word against CHORUS_DUMP (18 cases + one at the real cadence, about 12 minutes)
check-hdl-chorus-gate1: $(CHO_W)/tb.stamp build/chint_check
	python3 hdl/mb87137/tools/tbrun.py gate1
# gate 2: CPU writes one step before / after the deadline of every register the program fetches; the read port
check-hdl-chorus-gate2: $(CHO_W)/tb.stamp
	python3 hdl/mb87137/tools/tbrun.py gate2
	python3 hdl/mb87137/tools/tbrun.py readport
check-hdl-chorus: check-hdl-chorus-gate1 check-hdl-chorus-gate2 check-chorus
.PHONY: hdl-chorus-tb check-hdl-chorus check-hdl-chorus-gate1 check-hdl-chorus-gate2

# ---- MB87126 (reverb) in VHDL (hdl/mb87126/README.md): its gates ----------------------------------------------------
RV_W   = build/hdl/mb87126
RV_PKG = hdl/mb87126/rtl/mb87126_rom_pkg.vhd
RV_RTL = $(RV_PKG) hdl/mb87126/rtl/mb87126_pkg.vhd hdl/mb87126/rtl/mb87126.vhd hdl/mb87126/rtl/mb87126_mem.vhd \
         hdl/mb87126/rtl/mb87126_wrap.vhd
RV_TB  = hdl/mb87126/tb/tb_mb87126_dump.vhd
$(RV_W)/tb.stamp: $(RV_RTL) $(RV_TB)
	@mkdir -p $(RV_W)
	ghdl -a --std=08 --workdir=$(RV_W) $(RV_RTL) $(RV_TB)
	cd $(RV_W) && ghdl -e --std=08 --workdir=. tb_mb87126_dump
	touch $@
hdl-reverb-tb: $(RV_W)/tb.stamp
# the committed control ROM package is what its generator gives from rvprog.py's control table (+ the checks the
# schedule rests on, and that the C++ reference runs the same table); seconds. If it breaks, the reverb core runs
# other rows than the reference
check-mb87126-pkg:
	@mkdir -p $(RV_W)/pkg
	python3 hdl/mb87126/tools/gen_rom.py $(RV_W)/pkg/mb87126_rom_pkg.vhd
	python3 model/tools/pkgcmp.py $(RV_PKG) $(RV_W)/pkg/mb87126_rom_pkg.vhd
.PHONY: check-mb87126-pkg
# gate 1: step for step against REVERB_DUMP (6 random programs x 1000 frames, one at 24 clocks per step, three emulator
# runs of 34 304 frames each: about 2 hours on the shared machine)
NEED_check-hdl-reverb-gate1 = $(N_EMU) $(N_SYX)
check-hdl-reverb-gate1: need/check-hdl-reverb-gate1 $(RV_W)/tb.stamp build/rvstep_check build/d550emu
	python3 hdl/mb87126/tools/tbrun.py gate1
# the merge line (docs/checks.md level 2): gate 1's two random programs lock0 and dense0 (1000 frames each, nothing
# private: rvstep_check draws them) with the testbench's strobe monitor (y3a / y3b / the DAC strobes one clock wide,
# each in its step, the DAC word = the bus word); about 2 minutes
check-hdl-reverb-quick: $(RV_W)/tb.stamp build/rvstep_check
	python3 hdl/mb87126/tools/tbrun.py gate1 lock0 dense0
# gate 2: the firmware's patch load (340 words) while a chord sounds, at 24 clocks per step (about 25 minutes)
NEED_check-hdl-reverb-gate2 = $(N_EMU) $(N_SYX)
check-hdl-reverb-gate2: need/check-hdl-reverb-gate2 $(RV_W)/tb.stamp build/rvstep_check build/d550emu
	python3 hdl/mb87126/tools/tbrun.py gate2
# gate 5: the models and the chorus block still pass
check-hdl-reverb-gate5: check-reverb check-chorus check-hdl-chorus-gate2
check-hdl-reverb: check-hdl-reverb-gate1 check-hdl-reverb-gate2 check-hdl-reverb-gate5
.PHONY: hdl-reverb-tb check-hdl-reverb check-hdl-reverb-quick check-hdl-reverb-gate1 check-hdl-reverb-gate2 check-hdl-reverb-gate5

# ---- LA32 (MB87136A) in VHDL (hdl/la32/README.md): its gates ----------------------------------------------------------
LA_W   = build/hdl/la32
LA_PKG = hdl/la32/rtl/la32_gen_pkg.vhd
LA_RTL = $(LA_PKG) hdl/la32/rtl/la32_pkg.vhd hdl/la32/rtl/la32.vhd hdl/la32/rtl/la32_wrap.vhd
LA_TB  = hdl/la32/tb/tb_la32_dump.vhd
$(LA_W)/tb.stamp: $(LA_RTL) $(LA_TB)
	@mkdir -p $(LA_W)
	ghdl -a --std=08 -frelaxed --workdir=$(LA_W) $(LA_RTL) $(LA_TB)
	cd $(LA_W) && ghdl -e --std=08 -frelaxed --workdir=. tb_la32_dump
	touch $@
hdl-la32-tb: $(LA_W)/tb.stamp
# the committed package (control ROM, allocation, exp / log-sine ROM) is what its generator gives from the cycle table
# and la32_rom.h, with its checks of every property the core relies on; seconds. If it breaks, the core runs another
# schedule than the reference's table
check-la32-pkg:
	@mkdir -p $(LA_W)/pkg
	python3 hdl/la32/tools/gen_ctl.py $(LA_W)/pkg/la32_gen_pkg.vhd
	python3 model/tools/pkgcmp.py $(LA_PKG) $(LA_W)/pkg/la32_gen_pkg.vhd
.PHONY: check-la32-pkg
LA_PCM     = $(N_PCM)
# the quick form (seconds): the runner's verdict rules on made-up runs, and the collision
# bench (hdl/la32/README.md 2.3: CPU writes with the clock running at swept clocks, every collision with the machine's register-file
# accesses and interrupt tests, against the reference told each write's instant; about 30 s), and the ring bit on an even
# slot and on the odd slot beside it (README 4.2; about 50 s)
NEED_check-hdl-la32-quick = $(N_PCM)
check-hdl-la32-quick: need/check-hdl-la32-quick $(LA_W)/tb.stamp build/la32sim
	python3 hdl/la32/tools/tbrun.py selftest
	python3 hdl/la32/tools/tbrun.py collide
	python3 hdl/la32/tools/tbrun.py ringeven
# gate 1: slot for slot against LA32_DUMP on the 16 scripts of checkla32.py (cut; two simulations at a time, ~38 min)
NEED_check-hdl-la32-gate1 = $(N_PCM)
check-hdl-la32-gate1: need/check-hdl-la32-gate1 $(LA_W)/tb.stamp build/la32sim
	python3 hdl/la32/tools/tbrun.py gate1 > $(LA_W)/gate1.out 2>&1; rc=$$?; cat $(LA_W)/gate1.out; test $$rc -eq 0
# gate 4: Vivado out of context (synthesis, place, route) on xc7s25ftgb196-1 at 98.304 MHz; the reports are kept in
# build/hdl/la32/syn/ (never committed), the run directory is removed (the disk is small); about 12 minutes. Per-block
# synthesis is retired (docs/checks.md); this one stays for the 1100 FF bound
check-hdl-la32-syn: $(LA_RTL) hdl/la32/syn/synth.tcl hdl/la32/syn/clk.xdc
	@if pgrep -x vivado > /dev/null; then echo "another vivado runs: wait"; false; fi
	@df -h / | tail -1
	rm -rf $(LA_W)/vivado
	$(VIVADO) -mode batch -nojournal -nolog -source $(CURDIR)/hdl/la32/syn/synth.tcl \
	  -tclargs $(CURDIR)/$(LA_W)/vivado $(CURDIR)/hdl/la32/rtl > $(LA_W)/vivado.out 2>&1 \
	  || (tail -30 $(LA_W)/vivado.out; false)
	rm -rf $(LA_W)/syn; mkdir -p $(LA_W)/syn
	cp $(LA_W)/vivado/utilization.rpt $(LA_W)/vivado/timing.rpt $(LA_W)/vivado/cost.rpt $(LA_W)/vivado/paths.rpt $(LA_W)/syn/
	rm -rf $(LA_W)/vivado .Xil
	python3 hdl/la32/tools/syncheck.py $(LA_W)/syn/utilization.rpt $(LA_W)/syn/timing.rpt > $(LA_W)/syn.out; rc=$$?; cat $(LA_W)/syn.out; test $$rc -eq 0
check-hdl-la32: check-hdl-la32-quick check-hdl-la32-gate1 check-la32
.PHONY: hdl-la32-tb check-hdl-la32 check-hdl-la32-gate1 check-hdl-la32-syn check-hdl-la32-quick

# ---- d550_bus, d550_ga, d550_card in VHDL (hdl/d550/README.md): its gates -------------------------------------------
# GHDL = the simulator. Each family has its own default: these check-hdl-ga* targets run on
# ghdl-gcc (the GCC back end, hdl/d550/README.md 2.4: the same results, check-hdl-ga about six times faster), the CPU
# core's gates on ghdl (mcode: tb_core uses external names, hdl/upd78312/README.md workaround 11). GHDL=... on the command line
# (or in the environment) wins for either; GA_GHDL is what this family runs. A missing simulator stops the target with
# a message (GA_NEED; it expands to nothing when the simulator is there). Each back end has its own work directory
# (tools/tbrun.py takes GHDL from the environment)
GA_GHDL = $(if $(filter command line environment environment override,$(origin GHDL)),$(GHDL),ghdl-gcc)
GHDL  ?= ghdl
GA_NEED = $(if $(shell command -v $(GA_GHDL) 2>/dev/null),,$(error $(GA_GHDL) not found: the check-hdl-ga targets run on ghdl-gcc by default (hdl/d550/README.md 2.4); install it, or run them on the mcode back end with GHDL=ghdl))
GA_W   = build/hdl/d550$(if $(filter-out ghdl,$(GA_GHDL)),-$(GA_GHDL))
# the GCC back end compiles with -O2 (hdl/d550/README.md 2.4: gate 1's boot 93 s against 111 s at -O0, the output equal)
GA_GOPT = $(if $(filter ghdl-gcc,$(GA_GHDL)),-O2)
GA_RTL = hdl/d550/rtl/d550_pkg.vhd hdl/d550/rtl/d550_card.vhd hdl/d550/rtl/d550_bus.vhd hdl/d550/rtl/d550_ga.vhd \
         hdl/d550/rtl/d550_wrap.vhd
GA_TB  = hdl/d550/tb/tb_d550_log.vhd
$(GA_W)/tb.stamp: $(GA_RTL) $(GA_TB) $(RV_RTL)
	@mkdir -p $(GA_W)
	$(GA_NEED)$(GA_GHDL) -a $(GA_GOPT) --std=08 --workdir=$(GA_W) $(RV_RTL) $(GA_RTL) $(GA_TB)
	cd $(GA_W) && $(GA_GHDL) -e $(GA_GOPT) --std=08 --workdir=. tb_d550_log
	touch $@
hdl-ga-tb: $(GA_W)/tb.stamp
# gate 1: event for event against the emulator's board model (d550emu --bus-log) on the coverage runs boot, pchange,
# memcard, panel (60 s) and play (20 s): about 80 minutes
NEED_check-hdl-ga-gate1 = $(N_EMU) $(N_PCM) build/fw-cov
check-hdl-ga-gate1: need/check-hdl-ga-gate1 $(GA_W)/tb.stamp build/d550emu
	$(GA_NEED)GHDL=$(GA_GHDL) python3 hdl/d550/tools/tbrun.py gate1
# gate 2: the 32 bench logs' lists (gabench.py) through the emulator and the VHDL
NEED_check-hdl-ga-gate2 = $(N_SYX) $(N_EMU) $(N_IROM) $(N_PCM)
check-hdl-ga-gate2: need/check-hdl-ga-gate2 $(GA_W)/tb.stamp build/d550emu build/remon/gaseq.bin build/remon/remon.bin build/chbench/chord_fx.txt
	$(GA_NEED)GHDL=$(GA_GHDL) python3 hdl/d550/tools/tbrun.py gate2
# gate 3: d550_ga wired to the reverb core: the words of a pchange stretch in its coefficient / address memory, step for
# step, in the frame the emulator's reverb takes them
NEED_check-hdl-ga-gate3 = $(N_EMU) $(N_PCM)
check-hdl-ga-gate3: need/check-hdl-ga-gate3 $(GA_W)/tb.stamp build/d550emu
	$(GA_NEED)GHDL=$(GA_GHDL) python3 hdl/d550/tools/tbrun.py gate3
# the key matrix (hdl/d550/README.md 1.4): the directed cases with their expected bytes. Seconds.
# check-hdl-ga-keys-plants (once, when the bench or the checker changes: docs/checks.md rule 3): the planted fault (the
# return lines one place off) fails
check-hdl-ga-keys: $(GA_W)/tb.stamp
	$(GA_NEED)GHDL=$(GA_GHDL) python3 hdl/d550/tools/tbrun.py keys
check-hdl-ga-keys-plants: $(GA_W)/tb.stamp
	$(GA_NEED)GHDL=$(GA_GHDL) python3 hdl/d550/tools/tbrun.py keys-plants
# the HyperRAM reads' waits (hdl/upd78312/README.md 4.5, hdl/d550/README.md 1.3): directed and random tone-RAM traffic at the
# D-550's phases with the responder's latency at the arbiter's cases, the controller's worst case (63 clocks, three
# waits), 78 clocks and random 0 ... 78 clocks; about 25 s
check-hdl-ga-hyper: $(GA_W)/tb.stamp
	$(GA_NEED)GHDL=$(GA_GHDL) python3 hdl/d550/tools/tbrun.py hyper
# INT2's release behind a read of F9BF (hdl/d550/README.md 1.2 "INT2's release"): a report's arrival swept over every
# clock from 40 in front of the read strobe to 340 behind it, three scenarios; int2_n judged at every clock against the
# rule (high for T_REL behind every read) and its high time in front of each new edge against the CPU's bound (three
# system clocks at fXX / 8: NEC manual p. 4-99). About 30 s
check-hdl-ga-int2: $(GA_W)/tb.stamp hdl/d550/tb/tb_int2.vhd
	$(GA_NEED)$(GA_GHDL) -a $(GA_GOPT) --std=08 --workdir=$(GA_W) hdl/d550/tb/tb_int2.vhd
	cd $(GA_W) && $(GA_GHDL) -e $(GA_GOPT) --std=08 --workdir=. tb_int2 && $(GA_GHDL) -r --std=08 --workdir=. tb_int2
# gate 6: the board model, the reverb models and the chorus block still pass
check-hdl-ga-gate6: check-gabench check-reverb check-hdl-chorus-gate2
check-hdl-ga: check-hdl-ga-gate1 check-hdl-ga-gate2 check-hdl-ga-gate3 check-hdl-ga-keys check-hdl-ga-hyper check-hdl-ga-int2 check-hdl-ga-gate6
.PHONY: hdl-ga-tb check-hdl-ga check-hdl-ga-keys check-hdl-ga-keys-plants check-hdl-ga-hyper check-hdl-ga-int2 check-hdl-ga-gate1 check-hdl-ga-gate2 check-hdl-ga-gate3 check-hdl-ga-gate6

# ---- the HyperRAM controller, arbiter and PCM adapter (hdl/hyperram/README.md 2): GHDL benches, xsim of the I/O layer,
# the board test's bitstream.
HR_W   = build/hdl/hyperram
HR_RTL = hdl/hyperram/rtl/hyperram_pkg.vhd hdl/hyperram/rtl/hyperram_ctl.vhd hdl/hyperram/rtl/hyperram_rx.vhd \
         hdl/hyperram/rtl/hyperram_pcm.vhd hdl/hyperram/rtl/hyperram_arb.vhd hdl/hyperram/rtl/hyperram.vhd
HR_TB  = hdl/d550/rtl/d550_pkg.vhd hdl/d550/rtl/d550_bus.vhd hdl/hyperram/tb/hyperram_dev_pkg.vhd \
         hdl/hyperram/tb/hyperram_dev.vhd hdl/hyperram/tb/hyperram_pins.vhd hdl/hyperram/tb/tb_hyperram_pkg.vhd \
         hdl/hyperram/tb/tb_hyperram.vhd hdl/hyperram/board/memtest.vhd hdl/hyperram/tb/tb_memtest.vhd
$(HR_W)/tb.stamp: $(HR_RTL) $(HR_TB)
	rm -rf build/hdl/hyperram; mkdir -p build/hdl/hyperram
	$(GHDL) -a --std=08 --workdir=$(HR_W) $(HR_RTL) $(HR_TB)
	cd $(HR_W) && $(GHDL) -e --std=08 --workdir=. tb_hyperram && $(GHDL) -e --std=08 --workdir=. tb_memtest
	touch $@
hdl-hyperram-tb: $(HR_W)/tb.stamp
# the bench once (every scenario, a 300-access soak): about 20 s
check-hdl-hyperram-quick: $(HR_W)/tb.stamp
	GHDL=$(GHDL) python3 hdl/hyperram/tools/gates.py $(HR_W) quick
# the bench at three tCKD settings, the board sequencer with the host judge: minutes
check-hdl-hyperram: $(HR_W)/tb.stamp
	GHDL=$(GHDL) python3 hdl/hyperram/tools/gates.py $(HR_W) full > $(HR_W)/full.out 2>&1; rc=$$?; cat $(HR_W)/full.out; test $$rc = 0
# the I/O layer with the UNISIM primitives in Vivado's simulator (mixed language): about 1 min
check-hdl-hyperram-xsim: $(HR_RTL) hdl/hyperram/rtl/hyperram_io.vhd hdl/hyperram/tb/tb_hyperram_io.vhd
	@if pgrep -x vivado > /dev/null; then echo "another vivado runs: wait"; false; fi
	@mkdir -p $(HR_W)
	@$(OUT_READY)
	hdl/hyperram/tools/xsim.sh $(OUT_ROOT)/hyperram/xsim $(dir $(VIVADO)) > $(HR_W)/xsim.out 2>&1; rc=$$?; cat $(HR_W)/xsim.out; test $$rc = 0
	rm -rf $(OUT_ROOT)/hyperram/xsim
.PHONY: hdl-hyperram-tb check-hdl-hyperram-quick check-hdl-hyperram check-hdl-hyperram-xsim

# the HyperRAM board test (hdl/hyperram/README.md 4): bitstream into $(OUT_ROOT)/hyperram/board.
# The load is RAM only (volatile), with hdl/boardtest's xsdb script
HB_OUT := $(OUT_ROOT)/hyperram/board
hyperram-board-build: $(HR_RTL) hdl/hyperram/rtl/hyperram_io.vhd hdl/hyperram/board/hyperram_board.vhd \
                      hdl/hyperram/board/memtest.vhd hdl/hyperram/board/board.xdc hdl/hyperram/board/build.tcl
	@$(OUT_READY)
	@if pgrep -x vivado > /dev/null; then echo "another vivado runs: wait"; false; fi
	rm -rf $(HB_OUT); mkdir -p $(HB_OUT)
	cd $(HB_OUT) && $(VIVADO) -mode batch -nojournal -nolog -source $(CURDIR)/hdl/hyperram/board/build.tcl \
	  -tclargs $(HB_OUT) > $(HB_OUT)/vivado.out 2>&1 || (tail -30 $(HB_OUT)/vivado.out; false)
	rm -rf $(HB_OUT)/.Xil
	@grep "board: worst" $(HB_OUT)/vivado.out; ls -l $(HB_OUT)/hyperram_board.bit
hyperram-board-load:
	@test -f $(HB_OUT)/hyperram_board.bit || { echo "hyperram-board-load: no bitstream, run make hyperram-board-build"; exit 1; }
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(XSDB) hdl/boardtest/tools/load.tcl $(HB_OUT)/hyperram_board.bit
# then: python3 hdl/hyperram/board/tools/hrtest.py --port /dev/ttyUSB0 --passes 2
.PHONY: hyperram-board-build hyperram-board-load

# ---- audio_out: high pass, 3 : 2 interpolator, I2S (hdl/audio_out/README.md; checks: docs/checks.md) ---
AU_W   = build/hdl/audio_out
AU_RTL = hdl/audio_out/rtl/audio_out.vhd hdl/audio_out/rtl/audio_out_wrap.vhd
AU_TB  = hdl/audio_out/tb/tb_audio_out.vhd
# the coefficient ROM as a VHDL package from the committed words, with the response check against the specification
$(AU_W)/audio_out_coef_pkg.vhd: hdl/audio_out/tools/gen_coef.py hdl/audio_out/coef.txt
	@mkdir -p $(AU_W)
	python3 hdl/audio_out/tools/gen_coef.py check hdl/audio_out/coef.txt $@
$(AU_W)/tb.stamp: $(AU_W)/audio_out_coef_pkg.vhd $(AU_RTL) $(AU_TB)
	cd $(AU_W) && ghdl -a --std=08 --workdir=. audio_out_coef_pkg.vhd $(addprefix $(CURDIR)/,$(AU_RTL) $(AU_TB))
	cd $(AU_W) && ghdl -e --std=08 --workdir=. tb_audio_out
	touch $@
hdl-audio-tb: $(AU_W)/tb.stamp
# gate 1: the coefficients against the specification, the model's own checks (impulse, sines, DC, full scale, delay)
check-hdl-audio-gate1: $(AU_W)/audio_out_coef_pkg.vhd
	python3 hdl/audio_out/tools/gen_coef.py check hdl/audio_out/coef.txt
	python3 hdl/audio_out/tools/tbrun.py model
# gate 2: VHDL = model word for word, decoded from the I2S pins: the short cases, three modes each
check-hdl-audio-gate2-short: $(AU_W)/tb.stamp
	python3 hdl/audio_out/tools/tbrun.py short
check-hdl-audio-gate2: check-hdl-audio-gate2-short
# gate 3: I2S timing (periods in both modes, a mode change at reset only, XSMT until boot_done)
check-hdl-audio-gate3: $(AU_W)/tb.stamp
	python3 hdl/audio_out/tools/tbrun.py timing
# the volume input (README 4.5): fixed gains and a change inside a run, the three modes (about 6 minutes)
check-hdl-audio-volume: $(AU_W)/tb.stamp
	python3 hdl/audio_out/tools/tbrun.py volume
check-hdl-audio: check-hdl-audio-gate1 check-hdl-audio-gate2 check-hdl-audio-gate3 check-hdl-audio-volume
.PHONY: hdl-audio-tb check-hdl-audio check-hdl-audio-gate1 check-hdl-audio-gate2 check-hdl-audio-gate2-short check-hdl-audio-gate3 check-hdl-audio-volume

# ---- vol_pot: the carrier's volume pot on J2-9 (hdl/vol_pot/README.md) ----------------------------------------------
VP_W   = build/hdl/vol_pot
VP_RTL = hdl/vol_pot/rtl/vol_pot_table_pkg.vhd hdl/vol_pot/rtl/vol_pot.vhd
$(VP_W)/tb.stamp: $(VP_RTL) hdl/vol_pot/tb/tb_vol_pot.vhd
	mkdir -p $(VP_W)
	cd $(VP_W) && ghdl -a --std=08 --workdir=. $(addprefix $(CURDIR)/,$(VP_RTL) hdl/vol_pot/tb/tb_vol_pot.vhd)
	cd $(VP_W) && ghdl -e --std=08 --workdir=. tb_vol_pot
	touch $@
# the table against its generator and rules, the scaled bench (WIN 4096; seconds)
check-hdl-vol: $(VP_W)/tb.stamp
	python3 hdl/vol_pot/tools/gen_table.py check hdl/vol_pot/rtl/vol_pot_table_pkg.vhd
	cd $(VP_W) && timeout 600 ghdl -r --std=08 --workdir=. tb_vol_pot --ieee-asserts=disable-at-0 > run.out 2>&1; rc=$$?; \
	  grep -E 'segment|TB ' run.out; test $$rc -eq 0 && grep -q 'TB PASS' run.out || { echo "check-hdl-vol: FAIL (bench exit $$rc)"; exit 1; }
# the clone's generics (WIN 2^21) on three segments at the pot's frequencies (about 20 minutes)
check-hdl-vol-real: $(VP_W)/tb.stamp
	cd $(VP_W) && timeout 3600 ghdl -r --std=08 --workdir=. tb_vol_pot -gREAL=1 --ieee-asserts=disable-at-0 > run_real.out 2>&1; rc=$$?; \
	  grep -E 'segment|TB ' run_real.out; test $$rc -eq 0 && grep -q 'TB PASS' run_real.out || { echo "check-hdl-vol-real: FAIL (bench exit $$rc)"; exit 1; }
.PHONY: check-hdl-vol check-hdl-vol-real
# D-550 CPU-side emulator (uPD78312 core decoded via MAME's disassembler)
EMU_SRC = model/emu/d550.cpp $(CPU)/model/emu/cpu78k3.cpp $(CPU)/model/emu/cpu78k3_cycle.cpp $(CPU)/model/emu/decode.cpp model/emu/la32/la32.cpp \
          $(CPU)/model/tools/dasm78k3/mame/upd78kd.cpp $(CPU)/model/tools/dasm78k3/mame/upd78k3d.cpp
build/d550emu: $(EMU_SRC) model/emu/*.h $(CPU)/model/emu/*.h model/emu/la32/*.h build/emu/sfr_names.inc build/emu/timing_table.inc
	$(CXX) $(CXXFLAGS) -I$(CPU)/model/emu -I$(CPU)/model/tools/dasm78k3/mame -Ibuild/emu -include emu.h -o $@ $(EMU_SRC)
# the whole instrument as the clone runs it, for the patched firmware's tests (model/sys/d550sys.cpp: the emulator as it is,
# joined with fw/flash's host build as ldsim does it; fw/patches/README.md). build/d550emu does not contain it.
SYS_O = build/boot/ldsim_hwsim.o build/boot/ldsim_res.o build/boot/ldsim_fws.o
build/d550sys: model/sys/d550sys.cpp $(EMU_SRC) model/emu/*.h $(CPU)/model/emu/*.h model/emu/la32/*.h build/emu/sfr_names.inc \
               build/emu/timing_table.inc $(SYS_O) $(wildcard fw/flash/*.c fw/flash/*.h fw/flash/host/*)
	$(MAKE) -C fw/flash ../../build/flash/host/fw.o
	$(CXX) $(CXXFLAGS) -Ifw/flash/host -Ifw/flash -I$(CPU)/model/emu -I$(CPU)/model/tools/dasm78k3/mame -Ibuild/emu -include emu.h -o $@ \
	  model/sys/d550sys.cpp $(filter-out model/emu/d550.cpp,$(EMU_SRC)) $(SYS_O) build/flash/host/fw.o
# the patched firmware SI1 (fw/patches/si1.patch; fw/patches/README.md):
#   check-fw-si1         model/sys/si1_test.py (a)-(k) on build/d550sys (about 20 min on two emulators) and the
#                        host's side (d550load.py selftest)
#   check-fw-si1-plants  the six planted faults caught: a switch on the step key's press ((a)), a BUSY loop ((h)),
#                        a wrong answer check (the host takes no answer), the label page redrawn by a DT1 ((k)), H7 / H8
#                        on our label buffer after our editor has closed ((k)), our SET_CARD_LABEL taken into the editor
#                        for any card ((k))
# (run (j) plays build/fw-cov/p0.syx: make fw-cov first)
NEED_check-fw-si1 = $(N_PCM) $(N_SYX) $(N_EPROM) $(N_IROM) fw/cov/memcard.card build/fw-cov/p0.syx
check-fw-si1: need/check-fw-si1 build/d550sys build/boot/boot.bin
	python3 model/tools/d550load.py selftest > build/d550load-selftest.out; rc=$$?; tail -1 build/d550load-selftest.out; test $$rc -eq 0
	python3 model/sys/si1_test.py
NEED_check-fw-si1-plants = $(N_PCM) $(N_SYX) $(N_EPROM) $(N_IROM) fw/cov/memcard.card
check-fw-si1-plants: need/check-fw-si1-plants build/d550sys build/boot/boot.bin
	python3 model/sys/si1_test.py --only h --plants
.PHONY: check-fw-si1 check-fw-si1-plants
# the planted fault of check-emu-int (a test build only, never a product option): la32.cpp with the /INT rule before
# the hang's fix (the pin falls at the test)
build/d550emu-plant-int: $(EMU_SRC) model/emu/*.h $(CPU)/model/emu/*.h model/emu/la32/*.h build/emu/sfr_names.inc build/emu/timing_table.inc
	$(CXX) $(CXXFLAGS) -DLA32_PLANT_INT_AT_TEST -I$(CPU)/model/emu -I$(CPU)/model/tools/dasm78k3/mame -Ibuild/emu -include emu.h -o $@ $(EMU_SRC)
# the emulator meets the board's hang (model/tools/emuint.py; hdl/vhla_synth/README.md):
#   check-emu-int         hdl/vhla_synth/tb/s5int.asm in the emulator (every round answered). About 5 s
#   check-emu-int-plants  (once, when the check changes: docs/checks.md rule 3) its plant (the old /INT rule: the first
#                         failing check must be "every round answered")
NEED_check-emu-int = $(N_IROM) $(N_PCM)
check-emu-int: need/check-emu-int build/d550emu build/hdl/vhla_synth/s5int.bin
	python3 model/tools/emuint.py s5int
NEED_check-emu-int-plants = $(N_IROM) $(N_PCM)
check-emu-int-plants: need/check-emu-int-plants build/d550emu-plant-int build/hdl/vhla_synth/s5int.bin
	python3 model/tools/emuint.py plants --only s5int
.PHONY: check-emu-int check-emu-int-plants
# the string instructions' way out for a request (cpu.md 3.2.2; model/tools/emustrexit.py): the six bench captures in
# which the chip leaves MOVBK, MOVM or CMPME for the timer's request and starts it again behind the RETI (q27 21, 22,
# q59 40 - 43; the main checkout's build/itest/bq), cycle by cycle in cycle mode. check-emu-strexit-plants (once, when
# the check changes: docs/checks.md rule 3): the plant (the strings run to their end, EMU_PLANT_STRING_TO_COMPLETION:
# every capture must differ at the string). About 3 minutes, 2 processes
build/d550emu-plant-str: $(EMU_SRC) model/emu/*.h $(CPU)/model/emu/*.h model/emu/la32/*.h build/emu/sfr_names.inc build/emu/timing_table.inc
	$(CXX) $(CXXFLAGS) -DEMU_PLANT_STRING_TO_COMPLETION -I$(CPU)/model/emu -I$(CPU)/model/tools/dasm78k3/mame -Ibuild/emu -include emu.h -o $@ $(EMU_SRC)
NEED_check-emu-strexit = $(CHIP_ITEST)/bq
check-emu-strexit: need/check-emu-strexit build/d550emu build/remon/remon.bin
	CHIP_ITEST=$(CHIP_ITEST) python3 model/tools/emustrexit.py check
NEED_check-emu-strexit-plants = $(CHIP_ITEST)/bq $(N_PCM)
check-emu-strexit-plants: need/check-emu-strexit-plants build/d550emu-plant-str build/remon/remon.bin
	CHIP_ITEST=$(CHIP_ITEST) python3 model/tools/emustrexit.py plant build/d550emu-plant-str
.PHONY: check-emu-strexit check-emu-strexit-plants
# the serial transmitter (model/emu/sertx.h; docs/upd78312/cpu.md 6.8):
#   check-emu-serial      the 17 frame formats of SCM against a receiver written from the manual's frame (sertx_test), then
#                         fw/periph/txstf.asm in d550emu (cycle mode, six clock phases) against the 48 chip records r6/b7a,
#                         b7b, b9 (model/tools/emuserial.py: SFR cycles, the first start bit, STF by the take rule). About a
#                         minute
#   check-emu-serial-plants  (once, when the check changes: docs/checks.md rule 3) the plant (TxB moved at once, STF at
#                         the write, SER_PLANT_AT_ONCE) must fail
build/d550emu-plant-ser: $(EMU_SRC) model/emu/*.h $(CPU)/model/emu/*.h model/emu/la32/*.h build/emu/sfr_names.inc build/emu/timing_table.inc
	$(CXX) $(CXXFLAGS) -DSER_PLANT_AT_ONCE -I$(CPU)/model/emu -I$(CPU)/model/tools/dasm78k3/mame -Ibuild/emu -include emu.h -o $@ $(EMU_SRC)
N_SERCAP = assets/captures/2026-11-28/periph
NEED_check-emu-serial = $(N_PCM) $(N_SERCAP)
check-emu-serial: need/check-emu-serial build/sertx_test build/d550emu build/remon/remon.bin
	build/sertx_test
	python3 $(CPU)/model/tools/emuserial.py build/d550emu
NEED_check-emu-serial-plants = $(N_PCM) $(N_SERCAP)
check-emu-serial-plants: need/check-emu-serial-plants build/d550emu-plant-ser build/remon/remon.bin
	@if python3 $(CPU)/model/tools/emuserial.py build/d550emu-plant-ser > build/emuserial-plant.txt; \
	  then cat build/emuserial-plant.txt; echo "plant at-once: NOT CAUGHT"; exit 1; \
	  else cat build/emuserial-plant.txt; echo "plant at-once: caught by the chip records"; fi
.PHONY: check-emu-serial check-emu-serial-plants

# LA32 model on its own, driven by a command script (bench comparison of the DR bus words, model/tools/la32/)
build/la32sim: model/tools/la32/la32sim.cpp model/tools/la32/la32sched.h model/emu/la32/la32.cpp model/emu/la32/la32.h model/emu/la32/la32_rom.h
	@mkdir -p build
	$(CXX) $(CXXFLAGS) -Imodel/emu/la32 -o $@ model/tools/la32/la32sim.cpp model/emu/la32/la32.cpp
# the planted fault of check-la32's pin comparison (a test build only): la32.cpp with the old /INT rule (falls at the test)
build/la32sim-plant-int: model/tools/la32/la32sim.cpp model/tools/la32/la32sched.h model/emu/la32/la32.cpp model/emu/la32/la32.h model/emu/la32/la32_rom.h
	@mkdir -p build
	$(CXX) $(CXXFLAGS) -DLA32_PLANT_INT_AT_TEST -Imodel/emu/la32 -o $@ model/tools/la32/la32sim.cpp model/emu/la32/la32.cpp

# the LA32's scheduled reference (model/tools/la32/la32sched.h, docs/la32_registers.md "The scheduled reference"):
#   check-la32           no bench data (the PCM ROMs, N_PCM): the cycle table's checker (each resource at most once per
#                        clock, every temporary written before it is read), the check scripts through la32sim --both (the
#                        scheduled machine = la32.cpp word for word, counts printed), the access / width check, the output
#                        word's saturation. About 10 s
#   check-la32-plants    (once, when the check changes: docs/checks.md rule 3) the three planted faults, each caught by
#                        its own comparison
#   check-la32-captures  needs the stored DR-bus captures (its need line), replayed from their fitted states
#                        (model/tools/la32/capfits.json) through la32.cpp and the scheduled reference, each word against its
#                        documented result. About 1 minute
NEED_check-la32 = $(N_PCM)
check-la32: need/check-la32 build/la32sim
	python3 model/tools/la32/checkla32.py scripts
NEED_check-la32-plants = $(N_PCM)
check-la32-plants: need/check-la32-plants build/la32sim build/la32sim-plant-int
	python3 model/tools/la32/checkla32.py plants
NEED_check-la32-captures = assets/captures/2026-11-15/la32 $(N_PCM)
check-la32-captures: need/check-la32-captures build/la32sim
	python3 model/tools/la32/checkla32.py captures
# bench K1 (SMOOTH entry 1, the cutoff modulation, 30A0H-CF60H; model/tools/la32/k1cmp.py, docs/la32_registers.md SMOOTH):
#   check-la32-k1         needs the take's capture and build/fw-cov (its need line): the take's MIDI script in build/d550emu (its LA32
#                         and fx logs in build/k1/, reused while newer than the emulator, the script and the patch), the
#                         LA32 log replayed through la32sim --both (la32.cpp = the scheduled reference, every frame), the
#                         tone's LA32 words against the take's bench.wav in all 18 steps: resonance
#                         centre, fundamental, harmonic levels. About 1.5 minutes
NEED_check-la32-k1 = assets/captures/2026-12-06/k1 build/fw-cov $(N_EMU) $(N_PCM)
check-la32-k1: need/check-la32-k1 build/la32sim build/d550emu
	python3 model/tools/la32/k1cmp.py
.PHONY: check-la32 check-la32-plants check-la32-captures check-la32-k1

# The four chip-data packages are sources of the design, committed under their blocks' rtl/ (the chorus program ROM,
# the reverb's control ROM, the LA32's control and ROM tables, the CPU core's tables). write-chip-pkgs writes all four
# from their generators' sources (after a change of a source); check-<block>-pkg requires each to be what its
# generator gives, byte for byte
# (the CPU's by its own repository's write-upd78312-pkg, which mk/cpu.mk makes a prerequisite)
write-chip-pkgs:
	python3 hdl/mb87137/tools/gen_rom.py model/tools/ramprog/mb87137_rom.txt hdl/mb87137/rtl/mb87137_rom_pkg.vhd
	python3 hdl/mb87126/tools/gen_rom.py hdl/mb87126/rtl/mb87126_rom_pkg.vhd
	python3 hdl/la32/tools/gen_ctl.py hdl/la32/rtl/la32_gen_pkg.vhd
# emulator cycle mode (model/emu/busq.h, cpu78k3_cycle.cpp) against the chip: the stored bus captures cycle by cycle,
# and the timer measurements of all forms. Both need the chip data in build/itest (git-ignored, fw/itest/README.md).
# the traces known to differ are listed (set, test, cycle counts, sites); the check passes on exactly that list.
# After an emulator change that was looked at trace by trace: make check-cycle-bus CYCLE_BUS_EXPECT='--write-expect vhdl78312/hdl/upd78312/tools/cmp_bus_known.txt'
# CYCLE_BUS_MORE_SETS / CYCLE_BUS_MORE_KNOWN: further sets and their list, for a tree that has them (empty here)
CYCLE_BUS_EXPECT ?= --expect $(CPU)/hdl/upd78312/tools/cmp_bus_known.txt$(CYCLE_BUS_MORE_KNOWN)
# the chip's bus captures and timer measurements of fw/itest (build/itest/<set>, git-ignored: the bench's results)
N_ITEST_TR = $(addprefix build/itest/,s2 s3 s4 s5 camp phase bq)
NEED_check-cycle-bus = $(N_IROM) $(N_PCM) $(N_ITEST_TR)
check-cycle-bus: need/check-cycle-bus build/d550emu build/remon/remon.bin
	python3 $(CPU)/hdl/upd78312/tools/cmp_bus.py s2 s3 s4 s5 camp irq phase q1 q1b qx q4 q13 q6 q11 q12 q7b q9 q10 \
		q6b q6c q13b q13c q16 $(CYCLE_BUS_MORE_SETS) $(CYCLE_BUS_EXPECT) > build/cycle-bus.out 2>&1; rc=$$?; tail -40 build/cycle-bus.out; test $$rc -eq 0
# it replays the chip's stored programs, which ran on the measured chip's own mask ROM, and some of which call routines
# of it (the sets of fw/itest-rom, the campaign's and q6b's calls into the ROM): the emulator runs them with that ROM
# (TROM: mk/cpu.mk), not the test ROM
check-cycle-bus: TROM = $(N_IROM)
NEED_check-cycle-timing = $(N_PCM) build/itest/tbatches.json build/itest/tres_dev.json build/itest/timing.json
check-cycle-timing: need/check-cycle-timing build/d550emu build/remon/remon.bin
	mkdir -p build/cycle-timing
	SYS_EMU_ARGS=--cycle python3 $(CPU)/fw/itest/itest.py run build/itest/tbatches.json --emu -o build/cycle-timing/tres_cyc.json > build/cycle-timing/tres_cyc.log
	python3 $(CPU)/fw/itest/itest.py tcompare build/cycle-timing/tres_cyc.json build/itest/tres_dev.json build/itest/timing.json > build/cycle-timing/tcompare.out 2>&1; \
	  rc=$$?; tail -4 build/cycle-timing/tcompare.out; test $$rc -eq 0
.PHONY: check-cycle-bus check-cycle-timing

# the peripheral test programs and checks
# The µPD78312's peripherals on paper: the manual's SFR
# table against the project's lists, what the stored captures already say, and the bench list's programs assembled
# (vendored ASL, checked against MAME's disassembler) and tried in the emulator through the monitor image.
# A try-out shows that a program runs and returns; what the emulator answers is the model, not the chip.
.PHONY: check-periph
check-periph: build/d550emu build/dasm78k3 build/remon/remon.bin build/remon/adconv.bin
	SYS_EMU_SRC=model/emu/d550.cpp python3 $(CPU)/fw/periph/sfrmap.py
	python3 $(CPU)/fw/periph/adc_stored.py
	python3 $(CPU)/fw/periph/midiout_stored.py > build/midiout_stored.out; rc=$$?; tail -1 build/midiout_stored.out; test $$rc -eq 0
	python3 $(CPU)/fw/periph/pcap.py selftest
	python3 $(CPU)/fw/periph/aslw12.py
	python3 $(CPU)/fw/periph/periph.py try
# ---- the boot path (hdl/boot/README.md): the boot ROM fw/boot (ours: the only code in the bitstream), the boot block,
# the flash data image (hdl/boot/tools/mkflash.py: the directory of docs/system.md 7.4.1 and the images), the unit
# benches (check-hdl-boot-units), the joined boot gate on stage 1b's bench (check-hdl-stage1-boot), the flash targets
# (built here; programming the flash touches the hardware)
BOOT_W   = build/hdl/boot
IROM     = $(N_IROM)
build/boot/boot.bin: fw/boot/boot.asm $(CPU)/model/tools/aslcheck.py build/dasm78k3
	@mkdir -p build/boot
	python3 $(CPU)/model/tools/aslcheck.py --selftest
	$(ASL) -q -L -i $(ASLINC) -olist build/boot/boot.lst -o build/boot/boot.p $<
	$(P2BIN) -q build/boot/boot.p $@ -r '$$0-$$1fff' -l 0
	python3 $(CPU)/model/tools/aslcheck.py $@ build/boot/boot.lst
	python3 hdl/boot/tools/gen_bootrom.py $@ /dev/null 4096
# the planted fault 11 (hdl/boot/README.md 7): the flash CPU's RESULT ignored: build/boot/boot_f1.bin (the rule
# build/boot/boot_f%.bin below)
$(BOOT_W)/%.bin: hdl/boot/tb/%.asm $(CPU)/model/tools/aslcheck.py build/dasm78k3
	@mkdir -p $(BOOT_W)
	$(ASL) -q -L -i $(ASLINC) -olist $(BOOT_W)/$*.lst -o $(BOOT_W)/$*.p $<
	$(P2BIN) -q $(BOOT_W)/$*.p $@ -r '$$0-$$1fff' -l 0
	python3 $(CPU)/model/tools/aslcheck.py $@ $(BOOT_W)/$*.lst
# stage 1b's test images and its flash data images: the good one (the stock mask ROM, the monitor as the EPROM with
# the test pattern in its unused 0000-1FFF, 8 KiB of PCM A test pattern, settings 02H) and the failure boots
build/boot/s1_eprom.bin build/boot/s1_pcma.bin: build/remon/remon.bin hdl/stage1/tools/s1images.py
	@mkdir -p build/boot
	python3 hdl/stage1/tools/s1images.py build/remon/remon.bin build/boot/s1_eprom.bin build/boot/s1_pcma.bin
S1F_ARGS = --mrom $(IROM) --eprom build/boot/s1_eprom.bin --pcma build/boot/s1_pcma.bin --settings 2
build/boot/flash_s1.bin: build/boot/s1_eprom.bin hdl/boot/tools/mkflash.py
	python3 hdl/boot/tools/mkflash.py $@ $(S1F_ARGS)
	python3 hdl/boot/tools/mkflash.py --dump $@
build/boot/flash_s1_%.bin: build/boot/s1_eprom.bin hdl/boot/tools/mkflash.py
	python3 hdl/boot/tools/mkflash.py $@ $(if $(filter blank,$*),--blank,$(S1F_ARGS) --fault $*)
BOOT_FLASH = build/boot/flash_s1.bin $(foreach f,blank magic crc noeprom dircrc range,build/boot/flash_s1_$(f).bin)
BOOT_BIN = build/boot/boot.bin build/boot/boot_f1.bin $(BOOT_FLASH) $(BOOT_W)/mrom_test.bin $(BOOT_W)/mrom_ext.bin
BOOT_RTL = hdl/boot/rtl/boot_spi.vhd hdl/boot/rtl/boot.vhd
BOOT_TB  = hdl/flash_cpu/tb/fcpu_flash.vhd hdl/boot/tb/startupe2_cclk.vhd hdl/boot/tb/tb_boot_spi.vhd \
           hdl/boot/tb/tb_boot_bus.vhd hdl/boot/tb/tb_mrom.vhd
# the unit benches (hdl/boot/README.md 6): the SPI master against the flash model, the mask ROM's second port, d550_bus's
# boot decode and hold register, the gate array's read-to-clear race; about a minute. check-hdl-boot-units-plants (once,
# when a bench or its checker changes: docs/checks.md rule 3): the seven planted faults (README 7) and the verdicts'
# self-test
NEED_check-hdl-boot-units = $(N_IROM)
check-hdl-boot-units: need/check-hdl-boot-units $(C3_PKG) $(BOOT_BIN)
	python3 hdl/boot/tools/bootrun.py units
NEED_check-hdl-boot-units-plants = $(N_IROM)
check-hdl-boot-units-plants: need/check-hdl-boot-units-plants $(C3_PKG) $(BOOT_BIN)
	python3 hdl/boot/tools/bootrun.py units-plants
.PHONY: check-hdl-boot-units check-hdl-boot-units-plants
# the flash data image's slot store through the flash CPU's reference reader (hdl/boot/tools/mkflash.py --check,
# fw/flash's fcpu-ref): the 65 records, the selection 00H, every label, flag and image; seconds
# the loader's co-simulation (hdl/boot/tools/ldsim.cpp): the boot ROM on the emulator's 78K/3 core joined with fw/flash's
# host build and its hardware model (hwsim); driven by hdl/boot/tools/ldtest.py
LDSIM_EMU = $(CPU)/model/emu/cpu78k3.cpp $(CPU)/model/emu/cpu78k3_cycle.cpp $(CPU)/model/emu/decode.cpp \
            $(CPU)/model/tools/dasm78k3/mame/upd78kd.cpp $(CPU)/model/tools/dasm78k3/mame/upd78k3d.cpp
LDSIM_O = build/boot/ldsim_core.o build/boot/ldsim_hwsim.o build/boot/ldsim_res.o build/boot/ldsim_fws.o
build/boot/ldsim_core.o: hdl/boot/tools/ldsim.cpp $(LDSIM_EMU) $(CPU)/model/emu/*.h build/emu/sfr_names.inc \
                         build/emu/timing_table.inc fw/flash/host/hwsim.h
	@mkdir -p build/boot
	$(CXX) $(CXXFLAGS) -I$(CPU)/model/emu -Ifw/flash/host -Ifw/flash -I$(CPU)/model/tools/dasm78k3/mame -Ibuild/emu -include emu.h \
	  -r -nostdlib -o $@ hdl/boot/tools/ldsim.cpp $(LDSIM_EMU)
build/boot/ldsim_%.o: fw/flash/host/%.c fw/flash/host/hwsim.h fw/flash/hw.h fw/flash/fcpu.h
	@mkdir -p build/boot
	gcc -O1 -g -DFCPU_HOST -fno-common -c -o $@ $<
build/boot/ldsim_res.o: fw/flash/host/residues.c fw/flash/host/hwsim.h
	gcc -O1 -g -DFCPU_HOST -fno-common -c -o $@ $<
build/boot/ldsim_fws.o: fw/flash/host/fwstate.c fw/flash/host/hwsim.h
	gcc -O1 -g -DFCPU_HOST -fno-common -c -o $@ $<
build/boot/ldsim: $(LDSIM_O) $(wildcard fw/flash/*.c fw/flash/*.h)
	$(MAKE) -C fw/flash ../../build/flash/host/fw.o
	$(CXX) -o $@ $(LDSIM_O) build/flash/host/fw.o
# the loader's tests (hdl/boot/tools/ldtest.py: the co-simulation's cases, the class-1 breaks, the plants; a few
# minutes) and the boot ROM's planted faults BOOTFAULT = n (hdl/boot/README.md 7)
build/boot/boot_f%.bin: fw/boot/boot.asm $(CPU)/model/tools/aslcheck.py build/dasm78k3
	@mkdir -p build/boot
	$(ASL) -q -L -D BOOTFAULT=$* -i $(ASLINC) -olist build/boot/boot_f$*.lst -o build/boot/boot_f$*.p $<
	$(P2BIN) -q build/boot/boot_f$*.p $@ -r '$$0-$$1fff' -l 0
	python3 $(CPU)/model/tools/aslcheck.py $@ build/boot/boot_f$*.lst
check-hdl-boot-loader: build/boot/ldsim build/boot/boot.bin build/boot/boot_f2.bin build/boot/boot_f3.bin \
                       build/boot/boot_f4.bin $(BOOT_W)/ldhello.bin build/flash/host/fcpu-ref
	python3 model/tools/d550load.py selftest
	python3 hdl/boot/tools/ldtest.py
.PHONY: check-hdl-boot-loader
NEED_check-hdl-boot-flash = $(N_IROM)
check-hdl-boot-flash: need/check-hdl-boot-flash build/boot/flash_s1.bin
	$(MAKE) -C fw/flash ../../build/flash/host/fcpu-ref
	python3 hdl/boot/tools/mkflash.py --check build/boot/flash_s1.bin
.PHONY: check-hdl-boot-flash

# ---- the first-stage top level (hdl/stage1/README.md): the monitor fw/remon on the CPU core, d550_bus / d550_ga and the
# HyperRAM controller with a PCM traffic generator. stage1-sim compiles the joined bench (ghdl-gcc); check-hdl-stage1
# runs the host test tools/stage1test.py against it; stage1-build the bitstream ($(S1_OUT) with its reports;
# none committed); stage1-load
# RAM only, with hdl/boardtest's xsdb script. On the board: python3 hdl/stage1/tools/stage1test.py
# --port /dev/ttyUSB0
S1_W   = build/hdl/stage1
S1_RTL = hdl/vhla_synth/rtl/vhla_synth_pkg.vhd hdl/vhla_synth/rtl/vhla_synth_mem.vhd hdl/stage1/rtl/stage1_clkgen.vhd \
         hdl/vhla_synth/rtl/vhla_synth_pads.vhd hdl/vhla_synth/rtl/vhla_synth_lcd.vhd hdl/stage1/rtl/stage1_test.vhd hdl/stage1/rtl/stage1_core.vhd
S1_DEP = $(S1_RTL) hdl/stage1/tb/tb_stage1.vhd hdl/stage1/tools/build_sim.sh hdl/vhla_synth/tools/gen_eprom.py \
         $(BOOT_RTL) hdl/flash_cpu/rtl/fcpu_chan.vhd hdl/boot/tools/gen_bootrom.py \
         fw/boot/boot.asm hdl/boot/tools/mkflash.py hdl/stage1/tools/s1images.py \
         $(wildcard $(CPU)/hdl/upd78312/rtl/*.vhd) $(GA_RTL) $(HR_RTL) hdl/hyperram/tb/hyperram_dev_pkg.vhd \
         hdl/hyperram/tb/hyperram_dev.vhd hdl/hyperram/tb/hyperram_pins.vhd
S1_OUT := $(OUT_ROOT)/stage1
$(S1_W)/s1hyper.bin: hdl/stage1/tools/s1hyper.asm $(CPU)/model/tools/aslcheck.py build/dasm78k3
	@mkdir -p $(S1_W)
	$(ASL) -q -L -i $(ASLINC) -olist $(S1_W)/s1hyper.lst -o $(S1_W)/s1hyper.p $<
	$(P2BIN) -q $(S1_W)/s1hyper.p $(S1_W)/s1hyper_full.bin -r '$$0-$$ffff' -l 0
	python3 $(CPU)/model/tools/aslcheck.py $(S1_W)/s1hyper_full.bin $(S1_W)/s1hyper.lst
	$(P2BIN) -q $(S1_W)/s1hyper.p $@ -r '$$c000-$$c0ff' -l 0
$(S1_W)/sim/tb_stage1: $(C3_PKG) build/remon/remon.bin build/boot/boot.bin build/boot/boot_f1.bin $(S1_DEP)
	hdl/stage1/tools/build_sim.sh
# (the stand-in's images are the bench's inputs: bootrun.py and s1run.py name them, tb_stage1 stops without them)
stage1-sim: $(S1_W)/sim/tb_stage1 $(S1_W)/s1hyper.bin build/boot/s1_eprom.bin build/boot/s1_pcma.bin
# the boot on the joined bench (hdl/boot/README.md 6, check 2) with the flash CPU's stand-in: the boot ROM's cases
# (done, the keys, the loader's three reasons, the failure state, the failures 4 - 8, the reboot) and the boot path's
# joined planted faults (the good boot with the monitor behind it is check-hdl-stage1's)
check-hdl-stage1-boot: stage1-sim
	python3 hdl/boot/tools/bootrun.py boot cases plants > $(S1_W)/boot.out 2>&1; rc=$$?; cat $(S1_W)/boot.out; test $$rc -eq 0
# the short joined simulation (hdl/stage1/README.md 7.1: simulation keeps what only
# simulation sees, the volume is the board gate's): T_REL against the INTE edge detector (tb/tb_trel.vhd, seconds), then
# the good boot to done with every byte checked, the hello, and the minimal monitor exchanges (each kind of access
# once) with every bench monitor armed
$(S1_W)/trel/tb_trel: hdl/stage1/tb/tb_trel.vhd $(CPU)/hdl/upd78312/rtl/upd78312_extint.vhd $(CPU)/hdl/upd78312/rtl/upd78312_periph_pkg.vhd
	mkdir -p $(S1_W)/trel
	cd $(S1_W)/trel && ghdl -a --std=08 -frelaxed $(CPU_ROOT)/hdl/upd78312/rtl/upd78312_periph_pkg.vhd \
	  $(CPU_ROOT)/hdl/upd78312/rtl/upd78312_extint.vhd $(CURDIR)/hdl/stage1/tb/tb_trel.vhd && ghdl -e --std=08 -frelaxed tb_trel
	touch $@
check-hdl-stage1: stage1-sim $(S1_W)/trel/tb_trel
	cd $(S1_W)/trel && ghdl -r --std=08 -frelaxed tb_trel > trel_run.out 2>&1; rc=$$?; grep '^TREL min' trel_run.out > trel.out; \
	  test $$rc -eq 0 || { tail -5 trel_run.out; echo "check-hdl-stage1: tb_trel exit $$rc"; exit 1; }
	python3 hdl/stage1/tools/trelcheck.py $(S1_W)/trel/trel.out hdl/d550/rtl/d550_ga.vhd
	python3 hdl/stage1/tools/stage1test.py --sim > $(S1_W)/sim.out 2>&1; rc=$$?; cat $(S1_W)/sim.out; test $$rc -eq 0
# stage 1b: the boot path; no Roland code in the bitstream (hdl/boot/tools/romcheck.py on the block RAMs' INIT values
# and on the bit file; the build fails on a finding). The previous bitstream stays as stage1_top_1a.bit (the board's
# fall-back), the flash data images are built beside it (boot-flash-images).
S1_KEEP = stage1_top_1a.bit
S1_KEEP2 = stage1_top_1b.bit
S1_KEEP3 = stage1_top_1c.bit
S1_ROMS = $(IROM) build/boot/s1_eprom.bin build/remon/remon.bin
stage1-build: $(C3_PKG) build/remon/remon.bin build/boot/boot.bin build/boot/s1_eprom.bin \
              $(S1_RTL) $(BOOT_RTL) hdl/stage1/rtl/stage1_top.vhd hdl/vhla_synth/base.xdc hdl/stage1/build.tcl \
              hdl/vhla_synth/tools/mcp.py $(CPU)/hdl/upd78312/phases.txt hdl/boot/tools/romcheck.py
	@$(OUT_READY)
	@if pgrep -x vivado > /dev/null; then echo "another vivado runs: wait"; false; fi
	@df -h / | tail -1
	mkdir -p $(S1_OUT); find $(S1_OUT) -mindepth 1 -maxdepth 1 ! -name '$(S1_KEEP)' ! -name '$(S1_KEEP2)' ! -name '$(S1_KEEP3)' ! -name 'flash_*' \
	  ! -name 'plants' ! -name 'board' -exec rm -rf {} +
	mkdir -p $(S1_OUT)/gen
	python3 hdl/vhla_synth/tools/gen_eprom.py build/remon/remon.bin $(S1_OUT)/gen/eprom_init_pkg.vhd
	python3 hdl/boot/tools/gen_bootrom.py build/boot/boot.bin $(S1_OUT)/gen/boot_rom_pkg.vhd 4096
	python3 hdl/vhla_synth/tools/mcp.py $(S1_OUT)/gen/mcp_gen.xdc
	cd $(S1_OUT) && $(VIVADO) -mode batch -nojournal -nolog -source $(CURDIR)/hdl/stage1/build.tcl \
	  -tclargs $(S1_OUT) $(S1_OUT)/gen > $(S1_OUT)/vivado.out 2>&1 || (tail -30 $(S1_OUT)/vivado.out; false)
	rm -rf $(S1_OUT)/.Xil $(S1_OUT)/gen
	python3 hdl/boot/tools/romcheck.py $(S1_OUT)/brams.txt $(S1_OUT)/stage1_top.bit $(S1_ROMS) > $(S1_OUT)/romcheck.txt; \
	  rc=$$?; tail -3 $(S1_OUT)/romcheck.txt; test $$rc -eq 0
	@grep "^stage1: " $(S1_OUT)/vivado.out | tee $(S1_OUT)/summary.txt; ls -l $(S1_OUT)/stage1_top.bit
# the board gate (hdl/stage1/README.md 9; run with the board attached and stage1_top.bit with
# flash_data in the configuration flash, the FPGA rebooted from it): stage1test with a soak, the instruction tests
# against the chip (fw/itest), the failure boots. BOARD_PORT: the serial adapter
BOARD_PORT ?= /dev/ttyUSB0
stage1-board:
	python3 hdl/stage1/tools/board.py gate --port $(BOARD_PORT)
.PHONY: stage1-board
# The configuration flash (hdl/boot/README.md 9). boot-flash-images builds the files (offline, write_cfgmem: no
# hardware): $(S1_OUT)/flash_data.bin / .mcs (the stock mask ROM and the monitor as the EPROM: the reader's own
# board), flash_data_blank.bin / .mcs (the directory erased: "no images"), flash_full.mcs (the bitstream at 0 and the
# data). The three programming targets touch the hardware.
#   boot-flash-data    programs flash_data.mcs: erases only the 64 KiB sectors it covers (200000H ...), refused by
#                      flashguard.py if they would start below 200000H; the configuration design stays
#   boot-flash-full    programs flash_full.mcs: ERASES THE CONFIGURATION DESIGN (from 000000H); refused unless
#                      CONFIRM=erase-the-configuration-design
#   boot-flash-verify  reads back and compares flash_data.mcs's range (no erase, no program)
boot-flash-images: build/boot/flash_s1.bin build/boot/flash_s1_blank.bin
	@if pgrep -x vivado > /dev/null; then echo "another vivado runs: wait"; false; fi
	@test -f $(S1_OUT)/stage1_top.bit || { echo "boot-flash-images: no bitstream, run make stage1-build"; exit 1; }
	cp build/boot/flash_s1.bin $(S1_OUT)/flash_data.bin
	cp build/boot/flash_s1_blank.bin $(S1_OUT)/flash_data_blank.bin
	cd $(S1_OUT) && $(VIVADO) -mode batch -nojournal -nolog -source $(CURDIR)/hdl/boot/tools/flash.tcl -tclargs images \
	  $(S1_OUT) $(S1_OUT)/stage1_top.bit $(S1_OUT)/flash_data.bin $(S1_OUT)/flash_data_blank.bin > $(S1_OUT)/flash_vivado.out 2>&1 \
	  || (tail -20 $(S1_OUT)/flash_vivado.out; false)
	rm -rf $(S1_OUT)/.Xil
	python3 hdl/boot/tools/flashguard.py data $(S1_OUT)/flash_data.mcs
	python3 hdl/boot/tools/flashguard.py data $(S1_OUT)/flash_data_blank.mcs
	python3 hdl/boot/tools/mkflash.py --dump $(S1_OUT)/flash_data.bin
	for f in magic crc noeprom; do cp build/boot/flash_s1_$$f.bin $(S1_OUT)/flash_data_$$f.bin && \
	  (cd $(S1_OUT) && $(VIVADO) -mode batch -nojournal -nolog -source $(CURDIR)/hdl/boot/tools/flash.tcl -tclargs data \
	  $(S1_OUT)/flash_data_$$f.mcs $(S1_OUT)/flash_data_$$f.bin >> $(S1_OUT)/flash_vivado.out 2>&1) && \
	  python3 hdl/boot/tools/flashguard.py data $(S1_OUT)/flash_data_$$f.mcs || exit 1; done
	rm -rf $(S1_OUT)/.Xil
# FLASH_DATA: the data-area file to program or verify (flash_data, flash_data_blank, flash_data_magic, _crc, _noeprom)
FLASH_DATA ?= flash_data
boot-flash-data:
	python3 hdl/boot/tools/flashguard.py data $(S1_OUT)/$(FLASH_DATA).mcs
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(VIVADO) -mode batch -nojournal -nolog -source hdl/boot/tools/flash.tcl -tclargs program $(S1_OUT)/$(FLASH_DATA).mcs
boot-flash-full:
	python3 hdl/boot/tools/flashguard.py full $(S1_OUT)/flash_full.mcs
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(VIVADO) -mode batch -nojournal -nolog -source hdl/boot/tools/flash.tcl -tclargs program $(S1_OUT)/flash_full.mcs
boot-flash-verify:
	python3 hdl/boot/tools/flashguard.py data $(S1_OUT)/$(FLASH_DATA).mcs
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(VIVADO) -mode batch -nojournal -nolog -source hdl/boot/tools/flash.tcl -tclargs verify $(S1_OUT)/$(FLASH_DATA).mcs
# the FPGA configures itself from the flash (JPROGRAM through JTAG: boot_hw_device), as at power-up
boot-fpga-reboot:
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(VIVADO) -mode batch -nojournal -nolog -source hdl/boot/tools/flash.tcl -tclargs reboot
.PHONY: boot-flash-images boot-flash-data boot-flash-full boot-flash-verify boot-fpga-reboot
S1_BIT ?= $(S1_OUT)/stage1_top.bit
stage1-load:
	@test -f $(S1_BIT) || { echo "stage1-load: no bitstream $(S1_BIT), run make stage1-build"; exit 1; }
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(XSDB) hdl/boardtest/tools/load.tcl $(S1_BIT)
.PHONY: stage1-sim check-hdl-stage1 check-hdl-stage1-boot stage1-build stage1-load

# ---- the PCM images of the flash data (hdl/vhla_synth/PARTS.md 9)
S5_PCM = build/boot/s2_pcma.bin build/boot/s2_pcmb.bin
$(S5_PCM): hdl/vhla_synth/tools/pcmimages.py $(LA_PCM)
	python3 hdl/vhla_synth/tools/pcmimages.py build/boot

# ---- the full design's top level (hdl/vhla_synth/README.md, its parts PARTS.md): the instrument with the D-550's own
# firmware as the program (the flash data carries the EPROM v1.02 and a factory tone RAM) and a debug port (test only) that streams every write to the sound chips, the tone RAM, the LCD, P0, MIDI in /
# out and the chain's block CRC32 on J9-5 (hdl/vhla_synth/rtl/vhla_synth_dbg.vhd); the flash CPU joined.
# check-hdl-synth-quick the seconds-checks; check-hdl-synth-lcd the LCD's serialiser; check-hdl-synth-unit the debug port's unit bench (2 min);
# check-hdl-synth-int the LA32's /INT into the CPU's INTE0 with its plant (4 min); check-hdl-synth-join the flash
# CPU joined (15 min) and its plants;
# check-hdl-synth-fw the firmware bench (the firmware's first 330 ms on the design against the emulator and the chain's
# block CRC32 against the reference fed with the design's own writes; the computing host, about 45 min); bitfile
# the bitstream (DEBUG=1: with the debug port, for the board gate); flash-images the flash files; board-gate the board
# gate; board-song the
# song with the hang's watch; board-play a listening test.
S5_W   = build/hdl/vhla_synth
S5_RTL = $(foreach f,pkg mem pads lcd clkgen snd audio dbg core top,hdl/vhla_synth/rtl/vhla_synth_$(f).vhd)
# the sound cores and their memories as vhla_synth_snd uses them (not the blocks' wrappers), the audio output
S5_RV  = hdl/mb87126/rtl/mb87126_pkg.vhd hdl/mb87126/rtl/mb87126.vhd hdl/mb87126/rtl/mb87126_mem.vhd
S5_CHO = hdl/mb87137/rtl/mb87137_pkg.vhd hdl/mb87137/rtl/mb87137.vhd hdl/mb87137/rtl/mb87137_lines.vhd
S5_AU  = $(AU_W)/audio_out_coef_pkg.vhd hdl/audio_out/rtl/audio_out.vhd
# the generated packages and constraint, written into $$d/gen; the benches' and the build's prerequisites
S5_GEN = python3 hdl/vhla_synth/tools/gen_eprom.py build/remon/remon.bin $$d/gen/eprom_init_pkg.vhd && \
  python3 hdl/boot/tools/gen_bootrom.py build/boot/boot.bin $$d/gen/boot_rom_pkg.vhd 4096 && \
  python3 hdl/vhla_synth/tools/mcp.py $$d/gen/mcp_gen.xdc && cp $(AU_W)/audio_out_coef_pkg.vhd $$d/gen/
S5_PRE = $(C3_PKG) $(LA_PKG) $(RV_PKG) $(CHO_PKG) build/remon/remon.bin build/boot/boot.bin $(AU_W)/audio_out_coef_pkg.vhd
# the chain reference's models
S5_CHREF = model/emu/mb87126_step.h model/emu/mb87126_step_table.h model/emu/mb87126_core.h model/emu/mb87137_rom.h \
           model/tools/ramprog/mb87137_rom.txt
# the flash CPU in the full design (hdl/flash_cpu; its program fw/flash, the gcc RV32IC build, into fcpu_prog_pkg)
FCPU_RTL = $(foreach f,fcpu_mem fcpu_dbus fcpu_neorv32 fcpu_spi fcpu_crc fcpu_chan fcpu_hr fcpu_io flash_cpu,hdl/flash_cpu/rtl/$(f).vhd)
FCPU_NEO = $(wildcard hdl/ext/neorv32/rtl/core/neorv32_*.vhd)
FCPU_BIN = build/flash/gcc-rv32ic/fcpu.bin
$(FCPU_BIN): $(wildcard fw/flash/*.c fw/flash/*.h fw/flash/*.S fw/flash/*.ld fw/flash/Makefile)
	$(MAKE) -C fw/flash ../../$(FCPU_BIN)
# DEBUG=1: the development build with the debug port (bitfile, board-load, flash-images ...), in its own folder; the
# targets that read the debug port (board-gate, board-failboots, board-song, check-s5board) always use that build
DEBUG =
S5_DEBUG = $(filter 1,$(DEBUG))
$(if $(filter-out 1 0,$(DEBUG)),$(error DEBUG=$(DEBUG): 1 builds with the debug port, 0 or nothing without))
S5_DBG_OUT := $(OUT_ROOT)/vhla_synth_debug
S5_OUT := $(if $(S5_DEBUG),$(S5_DBG_OUT),$(OUT_ROOT)/vhla_synth)
board-gate board-failboots board-song check-s5board: S5_OUT := $(S5_DBG_OUT)
export S1_OUT S5_OUT       # the board tools read the build's folders from here
$(S5_W)/s5simboot.bin: hdl/vhla_synth/tb/s5simboot.asm $(CPU)/model/tools/aslcheck.py build/dasm78k3
	@mkdir -p $(S5_W)
	$(ASL) -q -L -i $(ASLINC) -olist $(S5_W)/s5simboot.lst -o $(S5_W)/s5simboot.p $<
	$(P2BIN) -q $(S5_W)/s5simboot.p $@ -r '$$0-$$7ff' -l 0
	python3 $(CPU)/model/tools/aslcheck.py $@ $(S5_W)/s5simboot.lst
# the tone RAM image of the flash data: the factory bank PN-D50-00 loaded one way from the panel in the emulator (as the
# coverage run bulkload1, hdl/vhla_synth/README.md 4.2)
build/boot/s5_tone.bin: build/d550emu hdl/vhla_synth/tools/s5tone.txt fw/cov/bulkload1.keys
	@test -f $(N_SYX) || { echo "s5_tone.bin: the factory bank $(N_SYX) is missing (not in git: docs/checks.md \"Inputs outside the public tree\")"; exit 1; }
	@mkdir -p build/boot
	build/d550emu --irom $(FW_IROM) --eprom $(FW_EPROM) --adcr 0xff --seconds 55 --keys fw/cov/bulkload1.keys \
	  --midi-in hdl/vhla_synth/tools/s5tone.txt --nvram-out $@ > build/boot/s5_tone.out 2>&1
	python3 -c "import sys; d = open(sys.argv[1], 'rb').read(); sys.exit(0 if len(d) == 32768 and \
	  d.find(bytes.fromhex('061b282e1b2d231b')) == 0x1c0 else 'the factory bank is not in ' + sys.argv[1])" $@
# the flash data images: the stock mask ROM, the EPROM v1.02, PCM A and B, the factory tone RAM, no card, settings 00H
# (48 kHz with the half-sample offset: docs/system.md 7.5's default); the failure boots reuse stage 1's
S5F_ARGS = --mrom $(IROM) --eprom $(FW_EPROM) --pcma build/boot/s2_pcma.bin --pcmb build/boot/s2_pcmb.bin \
           --tone build/boot/s5_tone.bin --settings 0
build/boot/flash_s5.bin: build/boot/s5_tone.bin $(S5_PCM) hdl/boot/tools/mkflash.py
	python3 hdl/boot/tools/mkflash.py $@ $(S5F_ARGS)
	python3 hdl/boot/tools/mkflash.py --dump $@
NEED_check-hdl-synth-quick = $(N_IROM) $(N_NEO)
check-hdl-synth-quick: need/check-hdl-synth-quick $(S5_PRE) build/remon/remon.bin build/boot/boot.bin $(FCPU_BIN)
	hdl/vhla_synth/tools/analyse.sh
	python3 hdl/vhla_synth/tools/s5dbg.py selftest
# the LCD's serialiser against the carrier's 74HCT595 and the LCD's write cycle (hdl/vhla_synth/README.md 5.1): every
# byte with RS 0 and 1, the data sheets' times; seconds. check-hdl-synth-lcd-plants (once, when the bench changes:
# docs/checks.md rule 3): SER and SRCLK exchanged, E inverted, the bits reversed: each must fail
S5_LCDW = $(S5_W)/lcd
$(S5_LCDW)/tb.stamp: hdl/vhla_synth/rtl/vhla_synth_lcd.vhd hdl/vhla_synth/tb/tb_lcd.vhd
	@mkdir -p $(S5_LCDW)
	ghdl -a --std=08 --workdir=$(S5_LCDW) hdl/vhla_synth/rtl/vhla_synth_lcd.vhd hdl/vhla_synth/tb/tb_lcd.vhd
	cd $(S5_LCDW) && ghdl -e --std=08 --workdir=. tb_lcd
	touch $@
check-hdl-synth-lcd: $(S5_LCDW)/tb.stamp
	cd $(S5_LCDW) && timeout 300 ghdl -r --std=08 --workdir=. tb_lcd > run.out 2>&1; rc=$$?; \
	  tail -3 run.out; test $$rc -eq 0 && grep -q 'TB PASS' run.out || { echo "check-hdl-synth-lcd: FAIL (bench exit $$rc)"; exit 1; }
check-hdl-synth-lcd-plants: $(S5_LCDW)/tb.stamp
	cd $(S5_LCDW) && for f in 1 2 3; do timeout 300 ghdl -r --std=08 --workdir=. tb_lcd -gFAULT=$$f > plant$$f.out 2>&1; \
	  grep 'TB FAIL' plant$$f.out || { echo "check-hdl-synth-lcd-plants: fault $$f not caught"; exit 1; }; done
.PHONY: check-hdl-synth-lcd check-hdl-synth-lcd-plants
# the debug port's unit bench (hdl/vhla_synth/README.md 7.1): every record kind at its clock, the block CRC32, the overflow
check-hdl-synth-unit: $(LA_PKG)
	python3 hdl/vhla_synth/tools/s5unit.py
# the flash CPU joined (hdl/vhla_synth/README.md 7.6): j1 a partial power-on with fw/flash's program and the
# boot ROM, j2busy / j2idle the boot to done with a test program and the CPU's HyperRAM reads beside its load (about
# 10 min); check-hdl-synth-join-plants the seven planted faults (six in the RTL, one fw/flash's program from before the
# boot followed the power-fail input), each must fail (about 30 min); check-s5cut the power-cut
# campaign's two scripts (the Pi's s5cutpi.py and the VM's s5cut.py) against fake devices and files (seconds)
build/flash/host/fcpu-ref build/flash/host/fcpu-judge: $(wildcard fw/flash/*.c fw/flash/*.h fw/flash/judge/* fw/flash/host/*)
	$(MAKE) -C fw/flash ../../$@
NEED_check-hdl-synth-join = $(N_NEO)
check-hdl-synth-join: need/check-hdl-synth-join $(S5_PRE) build/boot/boot.bin $(FCPU_BIN) build/flash/host/fcpu-ref build/flash/host/fcpu-judge
	python3 hdl/vhla_synth/tools/s5join.py
NEED_check-hdl-synth-join-plants = $(N_NEO)
check-hdl-synth-join-plants: need/check-hdl-synth-join-plants $(S5_PRE) build/boot/boot.bin $(FCPU_BIN) build/flash/host/fcpu-ref build/flash/host/fcpu-judge
	python3 hdl/vhla_synth/tools/s5join.py --plants j1 j1old j2busy
check-s5cut: build/flash/host/fcpu-ref build/flash/host/fcpu-judge
	python3 hdl/vhla_synth/tools/s5cutpi.py selftest
	python3 hdl/vhla_synth/tools/s5cut.py selftest
# check-romcheck5: romcheck5's check of the flash CPU's program RAM by content, on made-up cell dumps with plants (seconds)
check-romcheck5: $(FCPU_BIN)
	python3 hdl/vhla_synth/tools/romcheck5.py selftest $(FCPU_BIN)
.PHONY: check-hdl-synth-join check-hdl-synth-join-plants check-s5cut check-romcheck5
# the LA32's /INT into the CPU's INTE0, joined (hdl/vhla_synth/README.md 7.4: upd78312_chip + the LA32 core running
# tb/s5int.asm, the firmware's interrupt pattern; the board's hang); about 2 minutes here (GHDL mcode).
# check-hdl-synth-int-plants (once, when the check changes: docs/checks.md rule 3): its plant (the /INT rule before
# the hang's fix), caught only with its expected diagnostic
$(S5_W)/s5int.bin: hdl/vhla_synth/tb/s5int.asm $(CPU)/model/tools/aslcheck.py build/dasm78k3
	@mkdir -p $(S5_W)
	$(ASL) -q -L -i $(ASLINC) -olist $(S5_W)/s5int.lst -o $(S5_W)/s5int.p $<
	$(P2BIN) -q $(S5_W)/s5int.p $@ -r '$$0-$$ffff' -l 0
	python3 $(CPU)/model/tools/aslcheck.py $@ $(S5_W)/s5int.lst
NEED_check-hdl-synth-int = $(N_IROM)
check-hdl-synth-int: need/check-hdl-synth-int $(S5_W)/s5int.bin $(C3_PKG) $(LA_PKG)
	python3 hdl/vhla_synth/tools/s5int.py
NEED_check-hdl-synth-int-plants = $(N_IROM)
check-hdl-synth-int-plants: need/check-hdl-synth-int-plants $(S5_W)/s5int.bin $(C3_PKG) $(LA_PKG)
	python3 hdl/vhla_synth/tools/s5int.py --plant
# the firmware bench (hdl/vhla_synth/README.md 7.2): ghdl-gcc; the firmware's first S5FW_US microseconds on vhla_synth_core
S5FW_US ?= 330000
build/s5chain: hdl/vhla_synth/tools/s5chain.cpp $(S5_CHREF)
	g++ -O2 -std=c++17 -Wall -Wno-unused -Imodel/emu -o $@ $<
NEED_check-hdl-synth-fw = $(N_IROM) $(N_EMU) $(N_PCM) $(N_NEO)
check-hdl-synth-fw: need/check-hdl-synth-fw $(S5_PRE) $(FCPU_BIN) $(S5_W)/s5simboot.bin build/d550emu build/la32sim build/s5chain $(S5_PCM)
	hdl/vhla_synth/tools/build_fw.sh
	python3 hdl/vhla_synth/tools/s5fw.py run --us $(S5FW_US) > $(S5_W)/fw.out 2>&1; rc=$$?; cat $(S5_W)/fw.out; test $$rc -eq 0
# the bitstream: the build identity (tools/buildid.py over S5_ID_DEP, given to synthesis as BUILD_ID and kept in
# $(S5_OUT)/build_id.txt: the board gate compares it with the running design's), romcheck5 (no Roland bytes in
# any block RAM's INIT or the bit file; the EPROM v1.02 among the probed images)
S5_ID_DEP = $(S5_RTL) $(BOOT_RTL) $(wildcard $(CPU)/hdl/upd78312/rtl/*.vhd) $(GA_RTL) $(HR_RTL) \
  hdl/hyperram/rtl/hyperram_io.vhd $(LA_RTL) $(RV_PKG) $(S5_RV) $(CHO_PKG) $(S5_CHO) $(S5_AU) $(VP_RTL) \
  $(foreach f,base audio vhla_synth,hdl/vhla_synth/$(f).xdc) hdl/vhla_synth/build.tcl hdl/vhla_synth/tools/mcp.py \
  $(CPU)/hdl/upd78312/tools/mcpgen.py $(CPU)/hdl/upd78312/phases.txt hdl/hyperram/board/board.xdc \
  fw/boot/boot.asm hdl/boot/tools/gen_bootrom.py $(FCPU_RTL) $(FCPU_NEO) $(FCPU_BIN) hdl/flash_cpu/syn/neorv32_rf.xdc \
  hdl/flash_cpu/tools/bin2pkg.py
S5_ROMS = $(IROM) build/boot/s1_eprom.bin build/remon/remon.bin build/boot/s2_pcma.bin build/boot/s2_pcmb.bin $(FW_EPROM)
# the build's reports: kept with the bitstream in $(S5_OUT) and copied to build/ (never committed; a document
# quotes a figure with the build's identity); check-fcpu-rfcheck reads util_hier6.rpt there
S5_REP = $(S5_W)/reports$(if $(S5_DEBUG),_debug)
S5_GENERIC = $(if $(S5_DEBUG),DEBUG_PORT=true)
# No ROM image goes into the bitstream, so the build needs none; romcheck5's proof of that needs them. With all of them
# there it is part of the build; else the build says that it was not made. ROMCHECK=required: no build without it
BIT_IMAGES  = $(N_IROM) $(N_EPROM) $(N_PCM)
BIT_MISSING = $(filter-out $(wildcard $(BIT_IMAGES)),$(BIT_IMAGES))
ROMCHECK   ?=
BIT_ROMCHECK = $(if $(BIT_MISSING),$(filter required,$(ROMCHECK)),required)
NEED_bitfile = $(N_NEO) $(if $(BIT_ROMCHECK),$(BIT_IMAGES))
have-vivado:
	@command -v $(VIVADO) > /dev/null || { echo "bitfile: no Vivado at $(VIVADO): install AMD Vivado 2026.1 or name yours, make VIVADO=/path/to/bin/vivado"; exit 1; }
.PHONY: have-vivado
bitfile: need/bitfile have-vivado $(S5_PRE) $(FCPU_BIN) $(if $(BIT_ROMCHECK),build/boot/s1_eprom.bin $(S5_PCM))
	@$(OUT_READY)
	@if pgrep -x vivado > /dev/null; then echo "another vivado runs: wait"; false; fi
	@df -h / | tail -1
	mkdir -p $(S5_OUT); find $(S5_OUT) -mindepth 1 -maxdepth 1 ! -name 'flash_*' ! -name 'plants' ! -name 'cut' ! -name '*.dbg' \
	  ! -name '*.midi' ! -name '*_run.out' -exec rm -rf {} +
	d=$(S5_OUT); mkdir -p $$d/gen && $(S5_GEN)
	python3 hdl/flash_cpu/tools/bin2pkg.py $(FCPU_BIN) $(S5_OUT)/gen/fcpu_prog_pkg.vhd
	id=$$(python3 hdl/vhla_synth/tools/buildid.py "$(S5_GENERIC)" $(S5_ID_DEP)); echo "vhla_synth: build id $$id"; echo $$id > $(S5_OUT)/build_id.txt; \
	cd $(S5_OUT) && TMPDIR=$(VIVADO_TMP) $(VIVADO) -mode batch -nojournal -nolog -source $(CURDIR)/hdl/vhla_synth/build.tcl \
	  -tclargs $(S5_OUT) $(S5_OUT)/gen "BUILD_ID=32'h$$id $(S5_GENERIC)" > $(S5_OUT)/vivado.out 2>&1 || (tail -30 $(S5_OUT)/vivado.out; false)
	rm -rf $(S5_OUT)/.Xil $(S5_OUT)/gen
	rm -rf $(S5_REP); mkdir -p $(S5_REP)
	cd $(S5_OUT) && cp utilization.rpt util_hier.rpt util_hier6.rpt timing.rpt check_timing.rpt timing_en.rpt obligation_a.rpt \
	  wait_path.rpt io_timing.rpt skew.rpt pins.rpt spi_timing.rpt snd_brams.rpt fcpu_timing.rpt $(CURDIR)/$(S5_REP)/
	python3 hdl/flash_cpu/tools/rfcheck.py $(S5_REP)/util_hier6.rpt --block --root u_fcpu > $(S5_REP)/rfcheck.txt; \
	  rc=$$?; cat $(S5_REP)/rfcheck.txt; test $$rc -eq 0
ifneq ($(BIT_ROMCHECK),)
	python3 hdl/vhla_synth/tools/romcheck5.py --fcpu $(FCPU_BIN) $(S5_OUT)/brams.txt $(S5_OUT)/vhla_synth_top.bit $(S5_ROMS) > $(S5_OUT)/romcheck.txt; \
	  rc=$$?; cp $(S5_OUT)/romcheck.txt $(S5_REP)/; tail -3 $(S5_OUT)/romcheck.txt; test $$rc -eq 0
else
	@echo "NOT CHECKED for Roland data: no $(BIT_MISSING)" > $(S5_OUT)/romcheck.txt; cp $(S5_OUT)/romcheck.txt $(S5_REP)/
endif
	@grep "^vhla_synth: " $(S5_OUT)/vivado.out | tee $(S5_REP)/summary.txt; ls -l $(S5_OUT)/vhla_synth_top.bit
	$(if $(BIT_ROMCHECK),,@echo "bitfile: WARNING: not checked for Roland data, the images are missing: $(BIT_MISSING)")
# A release (hdl/vhla_synth/README.md 13): the tag's workflow makes a draft with the document and the sources; release
# adds the bitstream built here. release-files checks everything and writes the files into build/release, release also
# uploads them to the tag's draft. Both refuse a tree that is not the tag's, a bitstream that is not these sources',
# Roland data in it, and the build with the debug port. No board is needed. The check for Roland data is made again here
REL = hdl/vhla_synth/tools/release.py
NEED_release-files = $(N_NEO) $(BIT_IMAGES)
release-files: need/release-files $(S5_PRE) $(FCPU_BIN) build/boot/s1_eprom.bin $(S5_PCM)
	$(if $(S5_DEBUG),@echo "release: the build with the debug port is not released: without DEBUG=1"; exit 1)
	@test -f $(S5_OUT)/vhla_synth_top.bit || { echo "release: no bitstream, run make bitfile"; exit 1; }
	rm -rf build/release
	python3 hdl/vhla_synth/tools/romcheck5.py --fcpu $(FCPU_BIN) $(S5_OUT)/brams.txt $(S5_OUT)/vhla_synth_top.bit $(S5_ROMS) \
	  > $(S5_OUT)/romcheck.txt; rc=$$?; tail -1 $(S5_OUT)/romcheck.txt; test $$rc -eq 0
	python3 $(REL) files $(S5_OUT) build/release $$(python3 hdl/vhla_synth/tools/buildid.py "" $(S5_ID_DEP))
release: release-files
	python3 $(REL) upload build/release
.PHONY: release release-files
# the flash files (offline, write_cfgmem: no hardware): flash_data (the firmware's data area), flash_data_blank,
# flash_full (vhla_synth_top.bit at 0 and the data)
flash-images: build/boot/flash_s5.bin build/boot/flash_s1_blank.bin
	@if pgrep -x vivado > /dev/null; then echo "another vivado runs: wait"; false; fi
	@test -f $(S5_OUT)/vhla_synth_top.bit || { echo "flash-images: no bitstream, run make bitfile"; exit 1; }
	cp build/boot/flash_s5.bin $(S5_OUT)/flash_data.bin
	cp build/boot/flash_s1_blank.bin $(S5_OUT)/flash_data_blank.bin
	cd $(S5_OUT) && TMPDIR=$(VIVADO_TMP) $(VIVADO) -mode batch -nojournal -nolog -source $(CURDIR)/hdl/boot/tools/flash.tcl -tclargs images \
	  $(S5_OUT) $(S5_OUT)/vhla_synth_top.bit $(S5_OUT)/flash_data.bin $(S5_OUT)/flash_data_blank.bin > $(S5_OUT)/flash_vivado.out 2>&1 \
	  || (tail -20 $(S5_OUT)/flash_vivado.out; false)
	rm -rf $(S5_OUT)/.Xil
	python3 hdl/boot/tools/flashguard.py data $(S5_OUT)/flash_data.mcs
	python3 hdl/boot/tools/mkflash.py --dump $(S5_OUT)/flash_data.bin
	ls -l $(S5_OUT)/flash_*
# the board. BOARD_PORT: the MIDI adapter (J2-1 / J2-2); DBG_PORT: the
# debug port's adapter (J2-19 into its RXD, 921 600 baud)
S5_FLASH_DATA ?= $(S5_OUT)/flash_data.mcs
flash-data:
	python3 hdl/boot/tools/flashguard.py data $(S5_FLASH_DATA)
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(VIVADO) -mode batch -nojournal -nolog -source hdl/boot/tools/flash.tcl -tclargs program $(S5_FLASH_DATA)
flash-verify:
	python3 hdl/boot/tools/flashguard.py data $(S5_FLASH_DATA)
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(VIVADO) -mode batch -nojournal -nolog -source hdl/boot/tools/flash.tcl -tclargs verify $(S5_FLASH_DATA)
flash-full:
	python3 hdl/boot/tools/flashguard.py full $(S5_OUT)/flash_full.mcs
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(VIVADO) -mode batch -nojournal -nolog -source hdl/boot/tools/flash.tcl -tclargs program $(S5_OUT)/flash_full.mcs
# the bitstream alone into the flash (sectors below 200000H; the data area untouched): CONFIRM=erase-the-configuration-design
flash-bit:
	@test -f $(S5_OUT)/vhla_synth_top.bit || { echo "flash-bit: no bitstream, run make bitfile"; exit 1; }
	@if pgrep -x vivado > /dev/null; then echo "another vivado runs: wait"; false; fi
	cd $(S5_OUT) && TMPDIR=$(VIVADO_TMP) $(VIVADO) -mode batch -nojournal -nolog -source $(CURDIR)/hdl/boot/tools/flash.tcl -tclargs bit \
	  $(S5_OUT)/flash_bit.mcs $(S5_OUT)/vhla_synth_top.bit > $(S5_OUT)/flash_vivado.out 2>&1 || (tail -20 $(S5_OUT)/flash_vivado.out; false)
	rm -rf $(S5_OUT)/.Xil
	python3 hdl/boot/tools/flashguard.py bit $(S5_OUT)/flash_bit.mcs
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(VIVADO) -mode batch -nojournal -nolog -source hdl/boot/tools/flash.tcl -tclargs program $(S5_OUT)/flash_bit.mcs
S5_BIT ?= $(S5_OUT)/vhla_synth_top.bit
board-load:
	@test -f $(S5_BIT) || { echo "board-load: no bitstream $(S5_BIT)"; exit 1; }
	@if pgrep -x hw_server > /dev/null; then echo "a hw_server runs already (not ours): stop it first"; false; fi
	$(XSDB) hdl/boardtest/tools/load.tcl $(S5_BIT)
# GATE_EPROM: the EPROM image the board's flash holds; the gate's reference (the emulator run: the LCD, LEDs and
# registers at the quiet points, MIDI OUT, the tone RAM writes, HELLO's answer) runs it (hdl/vhla_synth/README.md 6.4). The
# stock image by default; the patched firmware SI1: GATE_EPROM=$(SI1_EPROM). The tone RAM the reference starts from is
# the flash data's (build/boot/s5_tone.bin, made with FW_EPROM); with another GATE_EPROM the gate makes the tone RAM
# image again on it (GATE_TONE: the same recipe) and runs only when the two are equal.
GATE_EPROM ?= $(FW_EPROM)
SI1_EPROM = build/si1/gen.asm/eprom.bin
$(SI1_EPROM): fw/patches/si1.patch $(wildcard fw/ann/* fw/ann/*/*) $(FW_EPROM) build/dasm78k3
	python3 model/tools/fwann.py generate --eprom $(FW_EPROM) --irom $(FW_IROM) --patch fw/patches/si1.patch \
	  -o build/si1/gen --assemble
GATE_OTHER = $(filter-out $(FW_EPROM),$(GATE_EPROM))
GATE_TONE = build/board-gate/$(subst /,_,$(GATE_EPROM)).tone
$(GATE_TONE): build/d550emu hdl/vhla_synth/tools/s5tone.txt fw/cov/bulkload1.keys $(GATE_EPROM)
	@mkdir -p build/board-gate
	build/d550emu --irom $(FW_IROM) --eprom $(GATE_EPROM) --adcr 0xff --seconds 55 --keys fw/cov/bulkload1.keys \
	  --midi-in hdl/vhla_synth/tools/s5tone.txt --nvram-out $@ > $@.out 2>&1
GATE_TONE_OK = $(if $(GATE_OTHER),@cmp $(GATE_TONE) build/boot/s5_tone.bin || { echo "board-gate: the tone RAM \
  image $(GATE_EPROM) makes is not the flash data's (build/boot/s5_tone.bin, made with $(FW_EPROM)): the reference \
  would not start from what the board holds; nothing judged"; exit 1; })
S5_HOST = build/d550emu build/la32sim build/s5chain build/boot/s5_tone.bin $(S5_PCM) build/boot/flash_s1.bin \
          $(foreach f,blank magic crc noeprom,build/boot/flash_s1_$(f).bin) $(GATE_EPROM) $(if $(GATE_OTHER),$(GATE_TONE))
DBG_PORT ?= /dev/ttyUSB1
NEED_board-gate = $(N_SYX) $(N_EMU) $(N_IROM) $(N_PCM)
board-gate: need/board-gate $(S5_HOST)
	$(GATE_TONE_OK)
	python3 hdl/vhla_synth/tools/s5board.py gate --port $(BOARD_PORT) --dbg $(DBG_PORT) --eprom $(GATE_EPROM)
# the failure boots on the board: only when the boot loader, the boot block or the flash layout changed
board-failboots: $(S5_HOST)
	$(GATE_TONE_OK)
	python3 hdl/vhla_synth/tools/s5board.py failboots --port $(BOARD_PORT) --dbg $(DBG_PORT) --eprom $(GATE_EPROM)
# check-s5board: the gate's firmware chain without the board (s5board.py selftest, hdl/vhla_synth/README.md 6.4a): the
# session's HELLO leaves the 19 checks' reference unchanged on both images, the firmware check on the emulator against
# itself and with a planted wrong answer, the quiet points' void rule; the session's time base on the two stored gate
# captures replayed by a fake port (S5_RAM_CAP, S5_FLASH_CAP: a RAM load's and a reboot's; part 4, about 40 s of the
# few minutes)
S5_RAM_CAP   ?= $(S5_DBG_OUT)/gate.dbg
S5_FLASH_CAP ?= $(S5_DBG_OUT)/gate-flash.dbg
NEED_check-s5board = $(N_EMU) $(N_SYX) $(S5_RAM_CAP) $(S5_FLASH_CAP)
check-s5board: need/check-s5board build/d550emu build/boot/s5_tone.bin $(SI1_EPROM)
	python3 hdl/vhla_synth/tools/s5board.py selftest --si1 $(SI1_EPROM) --ram-cap $(S5_RAM_CAP) --flash-cap $(S5_FLASH_CAP)
.PHONY: check-s5board
# the listening test (hdl/vhla_synth/README.md 9.3): notes and a patch change through the MIDI adapter; PLAY=FILE.mid plays a
# standard MIDI file instead
PLAY ?=
board-play: build/s5chain
	python3 hdl/vhla_synth/tools/s5board.py play --port $(BOARD_PORT) $(if $(PLAY),--smf $(PLAY))
.PHONY: check-hdl-synth-quick check-hdl-synth-unit check-hdl-synth-int check-hdl-synth-int-plants check-hdl-synth-fw bitfile \
        flash-images flash-data flash-verify flash-full \
        board-load board-gate board-failboots board-play
# the test song with the debug stream (hdl/vhla_synth/README.md 9.1a; not a gate, a listening test and the hang's watch):
# tools/s5song.py plays a two-part MIDI file over BOARD_PORT and records DBG_PORT into $(S5_DBG_OUT)/song.dbg;
# its last line is SURVIVED or HUNG (exit 0 / 3). SONG_ARGS passes further options (e.g. --start 10 --length 60)
SONG_ARGS ?=
board-song:
	python3 hdl/vhla_synth/tools/s5song.py --port $(BOARD_PORT) --dbg $(DBG_PORT) --capture $(S5_OUT)/song.dbg --stop-on-hang $(SONG_ARGS)
.PHONY: board-song

# The research document (paper/README.md): LuaLaTeX + biber through latexmk, output build/paper/d50-research.pdf.
# paper builds from the committed extracts in paper/data; paper-data regenerates them from the stored captures in
# (not in git: paper/tools/inputs.sh) and must leave them unchanged unless a script or its source changed.
PAPER_SRC := $(wildcard paper/*.tex paper/*.sty paper/*.bib paper/bib/*.bib paper/chapters/*.tex paper/figures/*.tex paper/data/*)
# PAPER_VERSION=v0.1.0: the title page names the version instead of "Draft" (paper/tools/version.sh)
PAPER_VERSION ?=
paper: build/paper/d50-research.pdf
.PHONY: FORCE
build/paper/version.tex: FORCE
	@sh paper/tools/version.sh $@ "$(PAPER_VERSION)"
build/paper/d50-research.pdf: $(PAPER_SRC) build/paper/version.tex
	@mkdir -p build/paper/chapters
	cd paper && latexmk -silent main.tex
	cp build/paper/main.pdf $@
# one script per chapter (paper/tools/data-<chapter>.sh), so that chapter sessions never edit this target
paper-data:
	@for f in paper/tools/data-*.sh; do echo "== $$f"; sh $$f || exit 1; done
	git status --short -- paper/data
paper-clean:
	cd paper && latexmk -C main.tex
	rm -f build/paper/d50-research.pdf
.PHONY: paper paper-data paper-clean

# ---- the flash CPU (docs/system.md 7.4.2; fw/flash/README.md, hdl/flash_cpu/README.md): its program and its core.
# flash-fw: every RV32 build and the bench programs; check-flash-fw-host: the host smoke test (seconds);
# flash-fw-sizes: the size table into hdl/flash_cpu/reports/sizes.txt; fcpu-cycles: the cycle benches (GHDL, NEORV32;
# 16 runs, 3 at a time) into hdl/flash_cpu/reports/cycles.txt; fcpu-syn: the out-of-context Vivado runs (8, one at
# a time, a few minutes each; FCPU_SYN="neorv32-<kind>-<isa> ..." for a part), reports in build/hdl/flash_cpu/reports/
# (never committed).
flash-fw:
	$(MAKE) -C fw/flash rv32 bench
check-flash-fw-host:
	$(MAKE) -C fw/flash check-host
# the power-cut judge (fw/flash/README.md "The judge"): check-flash-fw-cuts the merge set (the compute host, JOBS=8),
# check-flash-fw-cuts-quick its thinned form for the VM (4 processes, ~10 min), check-flash-fw-random the seeded
# runs with repeated cuts (the compute host), flash-fw-plants the planted faults (once)
check-flash-fw-cuts:
	$(MAKE) -C fw/flash check-cuts
check-flash-fw-cuts-quick:
	$(MAKE) -C fw/flash check-cuts-quick
check-flash-fw-random:
	$(MAKE) -C fw/flash check-random
flash-fw-plants:
	$(MAKE) -C fw/flash plants
flash-fw-sizes:
	$(MAKE) -C fw/flash sizes
	cp build/flash/sizes.txt hdl/flash_cpu/reports/sizes.txt
fcpu-cycles: flash-fw
	timeout 3600 python3 hdl/flash_cpu/tools/cycles.py -j 3 > build/hdl/flash_cpu/cycles.txt
	cp build/hdl/flash_cpu/cycles.txt hdl/flash_cpu/reports/cycles.txt
	cat hdl/flash_cpu/reports/cycles.txt
fcpu-syn:
	VIVADO=$(VIVADO) hdl/flash_cpu/tools/syn.sh
# check-fcpu-syn-guard: syn.sh's "another vivado runs" guard, called as fcpu-syn calls it (from make, VIVADO in the
# environment); passes when no Vivado runs. Its first form matched make's own command line and always refused.
check-fcpu-syn-guard:
	VIVADO=$(VIVADO) FCPU_SYN=guard hdl/flash_cpu/tools/syn.sh
# the block flash_cpu (hdl/flash_cpu/README.md 7): check-hdl-fcpu its unit benches and the page buffer's RAM
# inference (GHDL, ~20 s); fcpu-plants their
# planted faults (once, ~1 min); check-hdl-fcpu-rtl the program on the RTL: the cycle bench on the block and two
# partial power-ons (GHDL's GCC back end, three runs in parallel, ~15 min)
check-hdl-fcpu:
	timeout 600 python3 hdl/flash_cpu/tools/units.py
fcpu-plants:
	timeout 900 python3 hdl/flash_cpu/tools/units.py --plants
NEED_check-hdl-fcpu-rtl = $(N_NEO)
check-hdl-fcpu-rtl: need/check-hdl-fcpu-rtl
	python3 -c "import sys; sys.path.insert(0, 'hdl/flash_cpu/tools'); import fcpu_rtl as f; f.build(); f.build('bench')"
	timeout 1000 python3 hdl/flash_cpu/tools/fcpu_rtl.py --no-build bench & p1=$$!; \
	timeout 1100 python3 hdl/flash_cpu/tools/fcpu_rtl.py --no-build --store cards --limit 25000000 --timeout 1000 fixed & p2=$$!; \
	timeout 2600 python3 hdl/flash_cpu/tools/fcpu_rtl.py --no-build --limit 50000000 --timeout 2500 format1; \
	r=$$?; wait $$p1 || r=1; wait $$p2 || r=1; exit $$r
# check-fcpu-rfcheck: tools/rfcheck.py on the Vivado runs' reports under build/ (no report is committed): fcpu-syn's
# wrap run and block run (build/hdl/flash_cpu/reports) pass, the block's first run (the page buffer in flip-flops: the
# rows of its report the check reads, kept as the plant's input in syn/plants/) fails --block; the block report nested as in the full design (also behind a generate
# label, g_fcpu.u_fcpu) and bitfile's report (build/hdl/vhla_synth/reports) pass, the plant nested fails. A run that
# must fail passes only with exit 1 and its own diagnostic (rf_fails), never on a crash. Without the reports (no
# fcpu-syn and bitfile in this tree): SKIP, exit 77
RF_REP = build/hdl/flash_cpu/reports
rf_fails = @python3 hdl/flash_cpu/tools/rfcheck.py $(1) > build/flash_cpu/rf_fail.out 2>&1; rc=$$?; cat build/flash_cpu/rf_fail.out; \
  test $$rc -eq 1 && grep -q '$(2)' build/flash_cpu/rf_fail.out || { echo "check-fcpu-rfcheck: rfcheck.py $(1) did not fail with '$(2)' (exit $$rc)"; exit 1; }
NEED_check-fcpu-rfcheck = $(RF_REP)/neorv32-wrap-rv32ic/util_hier.rpt $(RF_REP)/neorv32-block-rv32ic/util_hier.rpt \
  $(S5_REP)/util_hier6.rpt
check-fcpu-rfcheck: need/check-fcpu-rfcheck
	@mkdir -p build/flash_cpu
	python3 hdl/flash_cpu/tools/rfcheck.py $(RF_REP)/neorv32-wrap-rv32ic/util_hier.rpt
	python3 hdl/flash_cpu/tools/rfcheck.py $(RF_REP)/neorv32-block-rv32ic/util_hier.rpt --block
	$(call rf_fails,hdl/flash_cpu/syn/plants/block-chan-ff.rows.txt --block,the page buffer is not in LUT RAM)
	mkdir -p build/flash_cpu && python3 hdl/flash_cpu/tools/rfcheck.py --nest $(RF_REP)/neorv32-block-rv32ic/util_hier.rpt build/flash_cpu/nested.rpt
	python3 hdl/flash_cpu/tools/rfcheck.py build/flash_cpu/nested.rpt --block --root u_fcpu
	$(call rf_fails,build/flash_cpu/nested.rpt --block,BLOCK u_chan$(comma) u_core or flash_cpu missing)
	python3 hdl/flash_cpu/tools/rfcheck.py $(S5_REP)/util_hier6.rpt --block --root u_fcpu
	python3 hdl/flash_cpu/tools/rfcheck.py --nest hdl/flash_cpu/syn/plants/block-chan-ff.rows.txt build/flash_cpu/nested_plant.rpt
	$(call rf_fails,build/flash_cpu/nested_plant.rpt --block --root u_fcpu,the page buffer is not in LUT RAM)
	sed 's/u_fcpu/g_fcpu.u_fcpu/' build/flash_cpu/nested.rpt > build/flash_cpu/nested_g.rpt
	python3 hdl/flash_cpu/tools/rfcheck.py build/flash_cpu/nested_g.rpt --block --root u_fcpu
	sed 's/u_fcpu/g_fcpu.u_fcpu/' build/flash_cpu/nested_plant.rpt > build/flash_cpu/nested_plant_g.rpt
	$(call rf_fails,build/flash_cpu/nested_plant_g.rpt --block --root u_fcpu,the page buffer is not in LUT RAM)
.PHONY: check-hdl-fcpu fcpu-plants check-hdl-fcpu-rtl check-fcpu-rfcheck
.PHONY: flash-fw check-flash-fw-host check-flash-fw-cuts check-flash-fw-cuts-quick check-flash-fw-random flash-fw-plants flash-fw-sizes fcpu-cycles fcpu-syn check-fcpu-syn-guard
# the phony targets of this part whose .PHONY line stood among another part's rules
.PHONY: fw-la32who
# the targets of this part that start the monitor in the emulator or on the machine from the test ROM (mk/cpu.mk TROM,
# model/tools/cpuroot.py irom; check-cycle-bus loads your mask ROM image instead); in a rule of its own, so that
# need/<target> stays their first prerequisite
check-remon check-gabench check-hdl-ga-gate2 check-emu-strexit check-emu-strexit-plants check-emu-serial \
check-emu-serial-plants check-cycle-timing check-periph: $(TROM)
