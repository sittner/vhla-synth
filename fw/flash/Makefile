# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# fw/flash: the flash CPU's program (README.md). Called from the top Makefile (flash-fw, check-flash-fw-host,
# flash-fw-sizes); every product under ../../build/flash.
B      ?= ../../build/flash
MODS    = flash store boot save cmd main util
SRC     = $(MODS:%=%.c)
HDR     = hw.h fcpu.h
WARN    = -Wall -Wextra -Werror
HOSTCC ?= gcc

# the RV32 builds: compiler x ISA; -Os, freestanding, no libc, no libgcc / compiler-rt (util.c has the one helper)
GCC     = riscv64-unknown-elf-gcc
CLANG   = clang --target=riscv32-unknown-elf
ISAS    = rv32i rv32ic rv32e rv32ec
TCS     = gcc clang
abi     = $(if $(findstring e,$(subst rv32,,$(1))),ilp32e,ilp32)
CFLAGS_RV = -Os -ffreestanding -fno-common -ffunction-sections -fdata-sections $(WARN)
LD_gcc   = -nostdlib -Wl,--gc-sections -Wl,--no-warn-rwx-segments
LD_clang = -nostdlib -fuse-ld=lld -Wl,--gc-sections
# the program RAM the image is linked for (link.ld RAM_SIZE: the link fails when it does not fit): whole 4 KiB banks of
# hdl/flash_cpu/rtl/fcpu_mem.vhd, 12 KiB for the compressed builds, 16 KiB for the others (README.md)
ram      = $(if $(findstring c,$(subst rv32,,$(1))),0x3000,0x4000)
# the link's RAM: the decided build (gcc RV32IC) at its 12 KiB, so an overflow stops the build; the comparison builds
# are measured only, linked in 64 KiB so that one over its RAM still gets its row (fwsize.py marks it OVER)
linkram  = $(if $(filter gcc-rv32ic,$(1)-$(2)),$(call ram,$(2)),0x10000)
CC_gcc   = $(GCC)
CC_clang = $(CLANG)

all: host rv32

# the host build: the program's objects linked into one relocatable object whose .data / .bss become fwdata / fwbss
# (host/fwstate.c resets them at every power-on; host/fwstate-check.sh refuses any other writable section)
PFDEFS   ?=
HOSTFLAGS = -O1 -g -DFCPU_HOST -fno-common $(WARN) $(PFDEFS)
HOSTSIM   = host/hwsim.c host/residues.c host/fwstate.c
host: $(B)/host/smoke
$(B)/host/fw.o: $(SRC) $(HDR) host/hwsim.h host/fwstate-check.sh
	mkdir -p $(B)/host
	for m in $(MODS); do $(HOSTCC) $(HOSTFLAGS) -c -o $(B)/host/fw_$$m.o $$m.c || exit 1; done
	ld -r -o $(B)/host/fw_all.o $(MODS:%=$(B)/host/fw_%.o)
	objcopy --rename-section .data=fwdata --rename-section .bss=fwbss $(B)/host/fw_all.o $@
	sh host/fwstate-check.sh $@
$(B)/host/smoke: $(B)/host/fw.o $(HOSTSIM) host/hwsim.h host/smoke.c
	$(HOSTCC) $(HOSTFLAGS) -o $@ $(B)/host/fw.o $(HOSTSIM) host/smoke.c

check-host: $(B)/host/smoke $(B)/host/fcpu-ref
	$(B)/host/smoke
	sh judge/refcheck.sh $(B)/host/fcpu-ref $(B)/host/refcheck

# the judge (judge/: the reference reader, the engine, the scenarios) on the same host build of the program
JUDGE = judge/ref.c judge/judge.c judge/scen.c
$(B)/host/fcpu-judge: $(B)/host/fw.o $(HOSTSIM) host/hwsim.h $(JUDGE) judge/ref.h judge/judge.h
	$(HOSTCC) -O2 -g -DFCPU_HOST -fno-common $(WARN) $(PFDEFS) -o $@ $(B)/host/fw.o $(HOSTSIM) $(JUDGE)
# the long build: the power-fail deadline 2 s, so the power-fail save has a record's time (the scenario pf-large-change
# then writes its record; in the normal build it writes nothing)
PFLONG = -DT_PF_DEADLINE_MS=2000u -DT_PF_RECORD_MS=700u
judge-pflong:
	$(MAKE) B=$(B)/pflong PFDEFS="$(PFLONG)" $(B)/pflong/host/fcpu-judge
# the reference reader as a command, for the host tools (judge/refcli.c)
$(B)/host/fcpu-ref: judge/ref.c judge/refcli.c judge/ref.h
	@mkdir -p $(B)/host
	$(HOSTCC) -O2 -g $(WARN) -o $@ judge/ref.c judge/refcli.c
judge: $(B)/host/fcpu-judge $(B)/host/fcpu-ref
# the merge set [D]: every operation of every scenario cut with every residue, a cut by time
# in every erase; only the long scenarios (more than 600 operations: the format, full logs, a foreign store) thinned
# by the operation classes; the chains' second cuts; 40 random runs. 16 900 cases: hours, the compute host (JOBS=8)
JOBS ?= 8
check-cuts: $(B)/host/fcpu-judge
	sh judge/shards.sh $(B)/host/fcpu-judge $(JOBS) 86400 --random 40
	$(MAKE) judge-pflong
	$(B)/pflong/host/fcpu-judge --scenario pf-large-change

# the quick set for the VM (level 2 at every merge [D]): every scenario thinned by the classes (of
# each the first, the last and 2 at random), a program's three residues, an erase's four and one cut by time; 4
# processes, about 15 min (each process's limit 1 500 s: 840 s ran out with the entry's two programs,
# the scenarios done and the 40 random runs not)
check-cuts-quick: $(B)/host/fcpu-judge
	sh judge/shards.sh $(B)/host/fcpu-judge 4 1500 --thin-all --random 40
	$(MAKE) judge-pflong
	$(B)/pflong/host/fcpu-judge --scenario pf-large-change

# seeded random runs with up to three cuts each (the further ones in the recovery); the compute host, SEEDS runs
SEEDS ?= 50000
check-random: $(B)/host/fcpu-judge
	sh judge/shards.sh $(B)/host/fcpu-judge $(JOBS) 86400 --random-only --random $(SEEDS)

plants:
	python3 judge/plant.py --build $(B)/plants

# one build directory per compiler and ISA: the objects (so the link map names each module), the ELF and its map
define build
$(B)/$(1)-$(2)/%.o: %.c $(HDR)
	mkdir -p $(B)/$(1)-$(2)
	$(CC_$(1)) -march=$(2) -mabi=$(call abi,$(2)) $(CFLAGS_RV) -c -o $$@ $$<
$(B)/$(1)-$(2)/crt0.o: crt0.S
	mkdir -p $(B)/$(1)-$(2)
	$(CC_$(1)) -march=$(2) -mabi=$(call abi,$(2)) -c -o $$@ $$<
$(B)/$(1)-$(2)/fcpu.elf: $(B)/$(1)-$(2)/crt0.o $(MODS:%=$(B)/$(1)-$(2)/%.o) link.ld
	$(CC_$(1)) -march=$(2) -mabi=$(call abi,$(2)) $(LD_$(1)) -Wl,--defsym=RAM_SIZE=$(call linkram,$(1),$(2)) -Wl,-T,link.ld -Wl,-Map,$$@.map -o $$@ $$(filter %.o,$$^)
# the cycle bench's program: the same objects, main.c without its main, bench/bench.c
$(B)/$(1)-$(2)/main_bench.o: main.c $(HDR)
	$(CC_$(1)) -march=$(2) -mabi=$(call abi,$(2)) $(CFLAGS_RV) -DFCPU_BENCH -c -o $$@ $$<
$(B)/$(1)-$(2)/bench.o: bench/bench.c $(HDR)
	$(CC_$(1)) -march=$(2) -mabi=$(call abi,$(2)) $(CFLAGS_RV) -c -o $$@ $$<
$(B)/$(1)-$(2)/bench.elf: $(B)/$(1)-$(2)/crt0.o $(B)/$(1)-$(2)/bench.o $(B)/$(1)-$(2)/main_bench.o $(BENCHMODS:%=$(B)/$(1)-$(2)/%.o) link.ld
	$(CC_$(1)) -march=$(2) -mabi=$(call abi,$(2)) $(LD_$(1)) -Wl,--defsym=RAM_SIZE=$(call ram,$(2)) -Wl,-T,link.ld -o $$@ $$(filter %.o,$$^)
$(B)/$(1)-$(2)/%.bin: $(B)/$(1)-$(2)/%.elf
	riscv64-unknown-elf-objcopy -O binary $$< $$@
endef
BENCHMODS = $(filter-out main,$(MODS))
$(foreach t,$(TCS),$(foreach i,$(ISAS),$(eval $(call build,$(t),$(i)))))

ELFS = $(foreach t,$(TCS),$(foreach i,$(ISAS),$(B)/$(t)-$(i)/fcpu.elf))
rv32: $(ELFS)
BINS = $(foreach t,$(TCS),$(foreach i,$(ISAS),$(B)/$(t)-$(i)/bench.bin $(B)/$(t)-$(i)/fcpu.bin))
bench: $(BINS)

# the size table: per build and module .text / .rodata / .data / .bss from the link map, the stack from the linked
# code's call graph (hdl/flash_cpu/tools/fwsize.py); the shipped build (gcc RV32IC) at most 11 KiB in all
# (docs/checks.md): over it the target fails, after the table
SIZE_LIMIT = gcc-rv32ic=11264
sizes: $(ELFS) ../../hdl/flash_cpu/tools/fwsize.py
	python3 ../../hdl/flash_cpu/tools/fwsize.py --limit $(SIZE_LIMIT) $(ELFS) > $(B)/sizes.txt; s=$$?; cat $(B)/sizes.txt; exit $$s

.PHONY: all host check-host rv32 sizes bench judge check-cuts check-cuts-quick check-random plants
