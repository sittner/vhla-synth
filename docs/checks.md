<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# Checks

Why this scheme: a review of the checks found that real faults were found by comparing with the real thing, by fresh
reviews and by synthesis timing. Long comparisons against our own references, checks of checkers and checks of
documents used most of the effort and found nothing. The firmware runs on the board now, so the board is the judge.

## The goal these checks serve

The D-550 firmware runs on the clone and behaves like the real D-550: audio, MIDI, display, keys, and the timing the
firmware can observe. Anything else is a diagnostic.

## Level 1: the top judge (per new bitstream)

| Check | What it judges | Cost |
|---|---|---|
| `make bitfile` | timing met, pins, romcheck, rfcheck (the flash CPU) | ~9-11 min |
| `make board-gate` (on `make bitfile DEBUG=1`, the build with the debug port) | the firmware against the emulator, audio CRC32s against the reference | ~4.5 min |
| **A/B against the real D-550** (the bench's MIDI player `model/tools/fwbench.py play --ab`, the test material `model/tools/ab`, the comparison `model/tools/abcmp.py`) | the same MIDI into both, both outputs captured and compared line by line | a bench session (~15 min a take plus a calibration take); rerun when the audio path changes (a new DAC / analog stage: the carrier), not per bitstream |

The A/B comparison is the only check against the real instrument: two sessions so far (about 30 000 lines,
median 0.00 dB; the output high pass and the treble refit found and fixed). Grow the song and A/B runs with the
emulator run list (patches, the panel, bulk dumps, long play) rather than growing block gates.

## Level 2: the merge set (every merge, ≤ 10 min for the lines a change touches)

Run the line of each folder the change touches. Nothing else. `make check-level2 LINES="boot vol"` runs the named
lines (the Makefile's `L2_<line>`; without `LINES` every line) one target after the other, each under a 900 s time-out,
and prints PASS / NOT RUN / FAIL with the seconds of each (logs in `build/level2/`). NOT RUN is a target whose private
input is missing (next section); it is neither a pass nor a fail.

| Change touches | Run | Cost |
|---|---|---|
| the `Makefile`, a build script or file list, a tool's file names, this file | `check-live-paths` (every path a live target or script names exists; every target this file names exists), `check-need-lines` (every target this file names: each path outside the public tree that its recipes, its prerequisites, the programs its recipes run or the C / C++ sources of the programs it builds name stands in a need line of its tree, next section; `need/<target>` first), `check-public-imports` (no public program imports or runs a private one, no program of the CPU repository one of the clone's; `model/tools/livepaths.py imports`) | ~2 min; seconds; seconds |
| a tracked file added, moved or deleted; `docs/split-map.txt`, `model/tools/splitmap.py` | `check-split-map` (every tracked path placed on one side, cpu / clone / both / fork / private, by exactly one rule of `docs/split-map.txt` or one override; no stale rule) | seconds |
| a public file added or moved; `REUSE.toml`, `model/tools/headers.py`, the generator of a committed source (`gen_core.py`, `gen_ctl.py`, the two `gen_rom.py`, `gen_table.py`, `rvprog.py emit`) | `check-headers` (every public source file of ours carries its copyright and `SPDX-License-Identifier` lines in its comment form, a generated source from its generator; every other public file is listed in `REUSE.toml`, no listed path is stale; a new file: `headers.py apply` writes its header) | seconds |
| `model/tools/pubscan.py`, `docs/public-text-rest.txt`, the private word list of host names; a tool's or document's host, path or device; the public set's text before a release | `check-public-machine` (the class machine alone: no host, address, user, home or session path in the public set; a level-2 line, `L2_public-machine`), and by hand before a release `python3 model/tools/pubscan.py check` (every class: the operator's machines and person, private places, project shorthand (the evidence tags and bench sets' names are no hit where the side's legend, `docs/marks.md` or `vhdl78312/docs/upd78312/marks.md`, defines them; a tag with a date or a person in it always is; a date or a commit hash used as a pointer), Roland data by name in the public set; a hit not in `docs/public-text-rest.txt` fails (the list is grouped by the later piece that clears each group; a file's hits of one rule that two pieces clear stand on two lines, whose counts add); `pubscan.py check --path P` scans one folder or file against its rest lines) | ~25 s; ~25 s |
| `fw/ann`, `fw/patches`, `model/tools/fwann.py` | `check-fw-ann-images` (your own images: the annotation and every patch generate the source, which assembles to the stored hashes; no instruction and no image number in `fw/ann` and `fw/patches`; the default rendering assembles back to its bytes); after a change of `fw/ann`, `make fw-rebase` carries the patches | ~1 min |
| `vhdl78312/asm/` | `check-asl` | seconds |
| `vhdl78312/hdl/upd78312` (with `machine/`), `model/emu/cpu78k3*` | `check-upd78312-pkg` (the committed tables `rtl/upd78312_tab_pkg.vhd` are what `tools/gen_core.py` gives from the micro-program, byte for byte; ~30 s from a fresh tree), `check-hdl-cpu-quick` (gate 2, gate 4, gate 5, gate 1's monitor family, gate 3 `--quick`, itest quick) | ~6 min |
| `hdl/la32`, `model/emu/la32`, `model/tools/la32/la32sched.h` | `check-la32-pkg` (the committed `rtl/la32_gen_pkg.vhd` is what `tools/gen_ctl.py` gives, with its checks; seconds), `check-hdl-la32-quick` (the collision bench at four PCM latencies, the no-image cases, the even ring slots), `check-la32` | ~3 min |
| LA32 /INT or the CPU's interrupt inputs | `check-hdl-synth-int`, `check-emu-int` | ~5 min |
| `hdl/d550` | `check-hdl-ga-keys`, `check-hdl-ga-hyper`, `check-hdl-ga-int2` | ~30 s |
| `hdl/hyperram` | `check-hdl-hyperram-quick` | ~20 s |
| `hdl/boot` | `check-hdl-boot-units`; `check-hdl-boot-flash` when `mkflash.py` or the store format changes (seconds); `check-hdl-synth-join` when `rtl/boot.vhd` changes (the boot ROM's process itself in the joined design: the unit benches test copies of its parts) | ~3 min; ~12 min |
| `hdl/mb87126`, `model/tools/ramprog/rvprog.py` | `check-mb87126-pkg` (the committed `rtl/mb87126_rom_pkg.vhd` is what `tools/gen_rom.py` gives; seconds), `check-hdl-reverb-quick` (gate 1's random programs `lock0` and `dense0`, nothing private, with the testbench's strobe monitor: `y3a_stb` only in step 39, `y3b_stb` only in 79, `dac_upper_stb` only in 43, `dac_lower_stb` only in 03, each one clock, the DAC word = `dcbus` at its strobe) | ~2 min |
| `hdl/mb87137`, `hdl/audio_out`, `model/tools/ramprog/mb87137_rom.txt` | `check-mb87137-pkg` (the committed `rtl/mb87137_rom_pkg.vhd` is what `tools/gen_rom.py` gives; seconds), `check-hdl-chorus-gate2`, `check-hdl-audio-gate1` | short |
| `hdl/audio_out`'s volume (`gain`, the frame load, `tbrun.py volume`) | `check-hdl-audio-volume` | ~6 min |
| `hdl/vol_pot` | `check-hdl-vol` (the table and the scaled bench); a change of the window or the divider: `check-hdl-vol-real` | seconds; ~20 min |
| `hdl/vhla_synth` | `check-hdl-synth-quick`; the debug port (`rtl/vhla_synth_dbg.vhd`, `tools/s5dbg.py` / `s5unit.py`): `check-hdl-synth-unit`; the flash CPU's join (`vhla_synth_core`'s `u_fcpu` and its signals, `tb/tb_s5join.vhd`, `tools/s5join.py`) or a change of `fw/flash` / `fw/boot` that the joined boot runs: `check-hdl-synth-join` (the plants `check-hdl-synth-join-plants` once when a check is written or changed: rule 3); `tools/s5cut.py` / `s5cutpi.py`: `check-s5cut`; `tools/romcheck5.py` or `hdl/boot/tools/romcheck.py`: `check-romcheck5` | ~15 s; ~2 min; ~12 min; seconds; seconds |
| `fw/flash` (the flash CPU's program), `fw/flash/judge`, `fw/flash/host` | `check-flash-fw-host`, `flash-fw-sizes` (RV32IC total ≤ 11 KiB) | seconds |
| `hdl/flash_cpu` (the block `flash_cpu`) | `check-hdl-fcpu` (the unit benches, the page buffer's RAM inference); a change of `tools/rfcheck.py`: `check-fcpu-rfcheck` | ~15 s |
| any RTL | then level 1 on the next bitstream | |

Measured on this VM (2026-12-15, `make check-level2`, every line, one target after the other, seconds):
`check-asl` 1, `check-hdl-cpu-quick` 394,
`check-hdl-la32-quick` 126, `check-la32` 6, `check-hdl-synth-int` 109, `check-emu-int` 0 (builds up to date),
`check-hdl-ga-keys` 0, `-hyper` 3, `-int2` 4, `check-hdl-hyperram-quick` 32, `check-hdl-boot-units` 39,
`check-hdl-boot-flash` 1, `check-hdl-synth-join` 757, `check-hdl-reverb-quick` 69, `check-hdl-chorus-gate2` 10,
`check-hdl-audio-gate1` 33, `check-hdl-audio-volume` 208, `check-hdl-vol` 11, `check-hdl-synth-quick` 1,
`check-hdl-synth-unit` 121, `check-s5cut` 30 (its selftest needs more than the 850 MB left on the `/tmp` tmpfs and
failed there with "No space left on device"; the Makefile now exports `TMPDIR` = `build/tmp` for every recipe), `check-romcheck5` 0, `check-flash-fw-host` 3,
`flash-fw-sizes` 6, `check-hdl-fcpu` 10, `check-fcpu-rfcheck` 0. Over the 900 s limit, and so moved to level 3:
`check-flash-fw-cuts-quick` (the four shards passed, 2823 cases; the time ran out in `pf-large-change`, which alone then
passed 401 cases in 220 s) and `check-hdl-fcpu-rtl` (one of its three GHDL runs alone took 619 s; the "fixed" run
passed). The whole set then: 64 min, those two lines alone over a quarter hour; 37 min without them in a later run with the ROM images present.
**The one exception to the 10 min budget: `check-hdl-synth-join`, 757 s** (850 s in a later run, close to the 900 s
limit: after a time-out run it alone, `make check-hdl-synth-join`, which has none) (lines `boot` and `synth`; the joined boot is
the only check of `rtl/boot.vhd`'s own process and of the flash CPU inside `vhla_synth_core` below level 1). It stays at
level 2 by decision; `check-level2` runs it once even when both lines are named.

Drop the plant "static still-applies" steps from these targets (`plants.sh --static`, `gates.py static`, `tbrun.py
static`, `s5board.py static`).

A check fails when its bench fails: no recipe line pipes a bench into `grep` / `tail` / `tee` and keeps the pipe's
status, no `|| true`, no `-` prefix; a runner that prints FAIL exits non-zero, and a check over nothing (no case, no
patch, no instruction, no frame) fails. The form for a bench whose output is trimmed:
`bench > out; rc=$$?; tail -3 out; test $$rc -eq 0`.

## Continuous integration

`.github/workflows/checks.yml` runs the checks that need no ROM image, no capture of yours and no Vivado, in a Debian 13
container (its GHDL is 5.0.1, the version the gates were run with; the workflow's first step lists the packages):

| When | What |
|---|---|
| every pull request, every push to `main` | the tree: `check-headers`, `check-split-map`, `check-public-machine`, `check-live-paths`, `check-need-lines`, `check-public-imports`; the committed tables: `check-la32-pkg`, `check-mb87126-pkg`, `check-mb87137-pkg`; the flash CPU: `check-flash-fw-host`, `flash-fw-sizes`, `check-hdl-fcpu`, `check-romcheck5`, `check-s5cut`; the short simulations: `check-hdl-ga-keys`, `check-hdl-ga-hyper`, `check-hdl-ga-int2`, `check-hdl-vol`, `check-hdl-hyperram-quick`, `check-hdl-reverb-quick`, `check-hdl-chorus-gate2`, `check-hdl-audio-gate1` |
| every push to `main`, or started by hand | also `check-hdl-cpu-quick`, `check-hdl-audio-volume`, `check-hdl-synth-unit`, `check-hdl-synth-join`, each in its own job |

Not run there, so run them here before a merge that touches their folders: the level-2 checks that read the ROM images or
Vivado's reports (next section: they say NOT RUN without them), and level 1. The CPU core's own checks run in the CPU
repository's workflow. `.github/workflows/paper.yml` builds the research document, `.github/workflows/release.yml` drafts a release
from a tag (`hdl/vhla_synth/README.md` 13).

## Inputs outside the public tree

The public tree holds no ROM image, no firmware source, no bench capture. A check that needs one (your own ROM dumps,
the firmware source, stored captures, a large-data folder outside the tree, the chip's function-test data in the main
checkout's `build/itest`, a submodule not checked out) has `NEED_<target>` in the Makefile and the prerequisite `need/<target>`
first; when an input is missing it ends before any build with one line and exit status 77 (`model/tools/need.py`):

    SKIP check-la32: needs the PCM ROM images roms/pcm/D50-PCM-ROM-A-IC30.bin, ... (your own dumps in roms/pcm, not in git)

make prints "Error 77" and exits 2; `check-level2` reports the target as NOT RUN. A tool can say the same itself
(`from need import need`). A worktree reads the chip data from the main checkout (`CHIP_ITEST`).

Where the inputs are expected: one table, `INPUTS` in `model/tools/need.py`; a tool names an input by its key
(`need.path('pcm_a')`, in a shell script `python3 model/tools/need.py --path pcm_a`), never by its path. Put your own
dumps and captures there:

| Key | Place (relative to the tree) | What |
|---|---|---|
| `irom` | `roms/firmware/upd78312-irom.bin` | the µPD78312's mask ROM, dumped (8 KiB) |
| `ic25` | `roms/firmware/d78312g-022_15179266.ic25` | the same 8 KiB image under MAME's file name, which the emulator runs read; a link to `irom`'s file is enough |
| `eprom`, `eprom101` | `roms/firmware/D550-V1.02.bin`, `D550-V1.01.bin` | the D-550 EPROM, v1.02 and v1.01 |
| `pcm_a`, `pcm_b`, `pcm` | `roms/pcm/D50-PCM-ROM-A-IC30.bin`, `D50-PCM-ROM-B-IC29.bin`, their folder | the PCM ROMs |
| `sysex` | `assets/sysex/PN-D50-00.syx` | the factory patch bank |
| `assets`, `captures` | `assets`, `assets/captures` | the stored bench captures; a capture set `DATE/NAME` below `captures` |
| `memcard` | `fw/cov/memcard.card` | a memory card image of the factory data |

The CPU's own gates need neither name: they load the test ROM of the CPU repository (`TROM` in its `mk/cpu.mk`). Only
`check-cycle-bus` sets `TROM` to your `irom`, because the chip ran those programs with its own mask ROM.

Three programs keep their own default places, the same as the table's: the emulator (`model/emu/d550.cpp`, the PCM
ROMs; its source is not changed for this), `model/tools/la32/la32sim.cpp` (the PCM ROMs) and the LA32 dump bench
`hdl/la32/tb/tb_la32_dump.vhd` (its generics `PCMA` / `PCMB`). Every target that runs the emulator or the LA32 model
names the PCM ROMs in its need line. `make check-need-lines` checks the need lines of the targets this page names
against what their recipes, prerequisites and programs name (`model/tools/livepaths.py needs`).

Outputs: the bitstream builds and the board runs write their large outputs under `OUT_ROOT` (default `build/out`:
`stage1`, `vhla_synth`, `hyperram`), Vivado's temporary files under `VIVADO_TMP` (default `build/tmp`). A machine with a
disk for large data sets both in an untracked `local.mk` beside the Makefile, which the Makefile reads when it exists:

    OUT_ROOT = /path/to/disk
    VIVADO_TMP = /path/to/disk/tmp

## Level 3: diagnostics (on demand, never a merge condition)

Every other block gate stays runnable and is run **only** when (a) level 1 fails and the fault must be found, or (b) a
change rewrites the inside of a block (for example a new CPU bus unit). Then the session runs that block's full set
once and names it in the commit message. No tiers, no triggers, no stamps.

This covers `check-flash-fw-cuts-quick` (every scenario thinned, 4 processes, over 15 min on this VM: out of level 2) and `check-hdl-fcpu-rtl` (the cycle bench on the block, two partial power-ons judged by `fcpu-ref`, three
GHDL runs in parallel, over 15 min: out of level 2), both run when the program's flash-writing code, the judge
or the block's `rtl/` changes; `check-flash-fw-cuts` (the merge set: every operation of every scenario but the long ones cut with
every residue, the chains' second cuts; the compute host, `JOBS=8`) and `check-flash-fw-random` (seeded runs with
up to three cuts, `SEEDS=50000`; the compute host), run when the program's flash-writing code or the judge changes
(`fw/flash/README.md` "The judge"), the CPU's full gates, `check-hdl-cpu-itest`, the periph benches, `check-hdl-ga-gate1/2/3`,
`check-hdl-la32-gate1`, the reverb, chorus and audio gates, `check-hdl-hyperram`, `check-hdl-stage1-boot`,
`check-hdl-synth-fw`, `make board-song` with `--stop-on-hang` (a whole song without a stop: out of level 1, since
the hang it found is solved; the song itself stays as a listening test, `s5song.py`), the model-against-capture checks and the emulator checks
(`check-cycle-*`, `check-emu-extint`, `check-gabench`, `check-remon`).

The plants (rule 3), each its own target in no aggregate, run once when its check or checker is written or rewritten:
`check-emu-chorus-take-plants`, `check-reverb-plants`, `check-la32-plants`, `check-hdl-ga-keys-plants`,
`check-emu-extint-plants`, `check-emu-int-plants`, `check-emu-strexit-plants`, `check-emu-serial-plants`,
`check-hdl-boot-units-plants`, `check-hdl-synth-int-plants`, `check-hdl-synth-join-plants`,
`check-fw-si1-plants`.

## Retired (delete the targets; git keeps them)

- **Stages 2 to 4** (superseded by stage 5, now `hdl/vhla_synth`): every target, top level, chain bench and
  their tools are deleted (`stage2-sim`, `check-hdl-stage2`, `check-hdl-stage2-unit`, `check-hdl-stage3-quick` / `-chain`,
  `check-hdl-stage4-quick` / `-chain`, `stage3-logs` no longer exist). What the full design uses of them
  (`vhla_synth_clkgen`, `vhla_synth_snd`, `vhla_synth_audio`, the PCM images) is in its folder and tested by its gates.
- **Multi-hour runs with no catch**: `check-hdl-la32-gate2` (3 h), `check-hdl-audio-gate2-music` (5.4 h),
  `check-hdl-cpu-gates-xp4`, `check-emu-int-song` (the board song covers it), `check-fw-shift`, `check-machine` (a
  verification aid, not part of the design).
- **Recurring plant runs**: a plant inside a recurring target, every `*-fault` / `*-plant-run` target and the plant
  stamps. The plants still wanted are the level-3 `*-plants` targets (rule 3).
- **Per-block synthesis** (`check-hdl-*-syn`, `check-hdl-cpu-mcp`): `bitfile` is the synthesis that counts.
  Synthesise one block alone only to explain a failure of the joined build.
  Deleted but for two: `check-hdl-la32-syn` (the 1100 FF bound) and
  `fcpu-syn` (it makes the reports `check-fcpu-rfcheck` reads); both write their reports under `build/`.
- **Document checks as gates**: `check-system-doc`, `check-core-doc` (with its document `core.md` and its generator
  `coredoc.py`: both gone; `vhdl78312/docs/upd78312/check-lines.md` is its last output, kept as a record), `check-hdl-readme-refs`
  (the citation check), `check-fw-docs`. A wrong document is fixed when someone notices, not gated.
- **Stamp machinery**: carry rules, migration, `*-stamps` checks, the per-gate input hashes. A diagnostic's result is
  the commit message line "ran X at <hash>: PASS".

## Rules (all of them)

1. **A new check names a real fault** it would have caught, or a concrete risk to the level-1 goal in one sentence:
   "if this breaks, the firmware does X". No check without that sentence.
2. **Retire by default.** A merge-set check that has not failed on a real change for four weeks goes to level 3, unless
   it costs under 30 s. The merge set is reviewed once a month against the commit history.
3. **Plant a fault once**, when the check is written or its checker is rewritten: it must fail with its own message.
   Record it in the commit. No plant reruns after design changes, no plant stamps.
4. **No run to prove plumbing.** (unchanged)
5. **One heavy job at a time on this VM**; long diagnostics go to the computing host. (unchanged)
6. **Budget.** Verification and documents take at most a third of a session. A session that needs more stops and asks
   whether the check is worth it.
7. **A fresh review at every milestone**: a new session that has not seen the work reads the RTL against the manual and
   the system spec. Reviews found the three biggest CPU defects and the broken test tools; plan for them.

## Records

- No per-session history record. The commit message and the merge message carry what was done and what ran.

## Amendments (proposed; item 5 not applied)

1. **The CPU core has its own goal.** The µPD78312 core is generic and gets its own repository: there the instruction
   gates and the chip's function tests (itest, 3 710 tests against the real chip) are the judge, not a diagnostic. A
   change to `vhdl78312/hdl/upd78312` RTL runs the function tests on the board (minutes), or `check-hdl-cpu-itest` on the
   computing host (~35 - 55 min) while the board is away.
2. **Level 1 while the hardware is away:** `check-hdl-synth-fw` on the computing host stands in for `board-gate`
   until the board is set up again; the A/B waits for the bench.
3. **The A/B exists** (`model/tools/abcmp.py`, `model/tools/ab`; its first run found the output
   filter's treble). Missing: the bench set up
   again, a dry patch set, the scripts prepared and dry-run beforehand. A take is about 15 min plus a calibration take.
4. **Findings have a home.** A result that explains the design or closes a question ("the records cannot separate 7
   from 6 states") goes into the block's README or the chip's document in the same commit; the commit message says
   what ran.
5. **Rule 2** (retire after four weeks without a failure): proposed to drop it for the merge set, which is under 10
   min and runs only when its folder is touched. Not applied: rule 2 stands.
6. **The review's method** counts catches that reached git: a gate that failed while its block was being built and was
   fixed before the commit left no trace. "Never found a fault" in the review means "on reruns after the block was
   finished".

## The computing host

Any Linux machine with the simulators and more cores (no Vivado needed) runs the long simulation targets: the tree is
copied there, each target runs in its own copy of the tree and leaves its log beside it. Its address, user and folders
are the operator's own setting and are not written here. Synthesis and bitstreams run where Vivado is installed.
