<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `fw/flash`: the flash CPU's program

Our C program for the flash CPU of `docs/system.md` 7.4.2 (a small RISC-V core that owns the SPI flash): it loads
every image at power-on, keeps the slot store of 7.4.1, saves the tone RAM and the mounted card beside the running
firmware, carries out the command channel's commands, and makes the power-fail save. Written from 7.4.1 / 7.4.2.
Where the text left a choice open, the code took a proposal and marked it `[O]`; the questions of the core's
measurement (ten) and of the host program (eight) were decided as proposed and stand in docs/system.md
6.2, 7.4.1 and 7.4.2. The program is judged on the host against a flash that can lose power at any moment (`judge/`,
below); `hdl/flash_cpu` is its hardware.

**Open, for the next change of the program** [D] (decided after the review of the rare cases; the
program stays as built for the board): `pf_record_fits` and `T_PF_RECORD` (`save.c`, `fcpu.h`) are removable when the
program is next touched: with the deadline of 30 ms they never let the power-fail save start a record, so the rule
becomes "the power-fail save writes an entry or nothing"; about 80 bytes of code; the judge would drop `S8
PF-RECORD` and the long build `make judge-pflong` (deadline 2 s) with `pf-large-change`'s record.
Open [O] (found with the loader): `store_fixed` (`boot.c`) erases the image in place while the
old directory entry still names it: a cut there leaves RESULT 7 (the old entry's CRC over half-new bytes; the boot ROM
now enters the loader for it, `hdl/boot/README.md` 4). Writing an empty entry first (`dir_write` before the first erase)
would make it RESULT 6 and keep 7 for real damage; cost one more directory write per STORE_FIXED and the judge's model.
A scenario that boots at power-on with only a PCM entry absent (RESULT 6 and the loader) is still missing; the judge's
boot model takes the loader for 3 - 7 (below, "The boot ROM's side").

## The restart of the main CPU and RESULT

The boot ROM reads RESULT behind "loaded" at every start, a restart without a power-on too (`fw/boot/boot.asm` wl3 -
dc5: CARD + COPY, then RESULT 3 - 7 the loader, then "loader requested", 0 done, anything else `fail`). The flash CPU
restarts the main CPU in two places: the power-fail save's step 4 (the supply back after a dip, in every mode, the
loader included) and LOADER. **The boot's code is kept in `boot_code` (`boot.c`, in `.bss`: it lives until the next
power-on)**; the boot sets it from `load_fixed`, RELOAD sets it again (the HyperRAM then holds that load's images), no
other command touches it. **`main_restart` (`main.c`) writes it to RESULT before every `MAIN_REBOOT`**; it is the
only writer of `MAIN_REBOOT`. LOADER's own RESULT is not written behind the restart (`cmd_poll`: `R_RESTARTED`), so
RESULT stays the boot's code. So a dip after a refused command no longer ends in `fail`, and a dip in a loader
session on a unit without images ends in the loader again (the upload is sent again), never in "done" [D] (decided
in the review of the battery RAM's design).

## The modules

| File | What |
|---|---|
| `hw.h` | the hardware as the program sees it: the register addresses (as `hdl/flash_cpu` builds them) and the windows (HyperRAM 8000 0000, mask ROM 9000 0000, EPROM 9100 0000); the registers at FFFF F800 – FFFF FFFF, a 12-bit offset from x0. STATUS bit 4 (`ST_FAILURE`) is the failure state's one bit (the hardware XORs a 5.9 Hz blink onto the MIDI MESSAGE LED with it) |
| `fcpu.h` | what the modules share: the HyperRAM map (6.2), the flash layout (7.4.1), the times, the state |
| `flash.c` | the flash operations: READ (waits for a running erase, then auto mode), PROGRAM (WIP, WREN, PP, WIP with 5 ms, read back), ERASE (its end waited for at the next operation, 3 s; the last status read taken after the time-out), WRDI / 50H after a failure, RDID; the two load loops `fl_stream_hr` (one HyperRAM sink) and `fl_stream_hr2` (working copy and shadow) |
| `store.c` | the slot store: header and entry checks, the header scan, R-counted (newest valid record whose data CRC passes, else the next older; the tone RAM's selection only from the record that counts), the log (deltas, selection, label, flags; the append point; the entry's CRC from the SPI master's CRC unit), the clean-erase signature (docs/system.md 7.4.2 "A clean slot" [D]: a slot is clean when it holds the signature at +0030 and nothing was programmed since), the slots' repair at the boot (every slot neither counted nor clean: its signature's place cancelled, erased, signed; the format is this repair of all 80 and the 65 records), the ids' repair, the record write (a clean slot only, its signature read again; the cancel, data pages, header last, read back, no restart, three slots, the failure state; the old slot erased and signed after), the entry append (the taken mark, byte 1B, programmed alone first, then the rest: docs/system.md 7.4.2 "Log entries and a cut" [D]; the log ends at the first blank mark, a marked invalid place is passed over), the selection entry; PROGRESS during the slots' repair (20H + ⌈left / 3⌉ above two slots, 14H for one or two: 7.4.2 "The count during the slots' repair") |
| `boot.c` | the directory (`hdl/boot/README.md` 3; entries 0–3) and the fixed images (stream CRC, read back of every sink), the directory rewrite and `STORE_FIXED`, the boot sequence |
| `save.c` | the two windows' counters, the quiet time (2 s), R-snapshot, the compare `save_diff`, entry or record; one window's save per job (R-queue); the power-fail input: at the boot (the main CPU held while it is low, the boot's writes wait for it high) and in the run (main CPU held, working copy against shadow, the 30 ms deadline, the release) |
| `cmd.c` | the command channel: the codes (proposed), dispatch, every command's body |
| `main.c` | the job loop: power-fail, a command, one save; `main_restart`, the one restart of the main CPU (RESULT the boot's code first) |
| `util.c` | `memcpy` / `memset` / `memcmp`, `__mulsi3` (no libc, no libgcc / compiler-rt), `crc_buf` |
| `crt0.S`, `link.ld` | the start (stack, .bss) and the program RAM at 0: linked for 12 KiB (RV32IC / RV32EC) or 16 KiB (RV32I / RV32E) |
| `bench/bench.c` | the cycle bench's program (`hdl/flash_cpu/README.md` 4): the loops of the real modules between marks |
| `host/hwsim.c`, `host/hwsim.h` | the host hardware: the flash (both parts' commands and times, the cut residues, faults), the SPI master with the gate and the CRC unit, the HyperRAM with the main CPU's store path and its two counters, the channel, the card register, the power-fail pin, the main CPU's reset; an observer hook for the judge |
| `host/fwstate.c`, `host/fwstate-check.sh` | the program's state reset at every power-on: its objects are linked into one, `.data` / `.bss` renamed `fwdata` / `fwbss` and refilled; the script refuses any other writable section |
| `host/smoke.c` | the smoke test |
| `judge/` | the power-cut judge: `ref.c` (the reference reader), `judge.c` (the engine), `scen.c` (the scenarios), `refcli.c` (`fcpu-ref`), `plant.py` (the plants), `shards.sh` (parallel runs) |

## Build and checks

    make check-flash-fw-host        # host build (gcc -DFCPU_HOST) and the smoke test: PASS in a few seconds
    make check-flash-fw-cuts        # the merge set (below): a 6-12 core machine, JOBS=8, 1.5 h (level 3)
    make check-flash-fw-cuts-quick  # its thinned form for the VM: 4 processes, about 12 min (level 2, every merge)
    make check-flash-fw-random      # seeded runs with up to three cuts each: SEEDS=50000, JOBS=8
    make flash-fw-plants            # the planted faults (once, when the judge was written; not a gate)
    make flash-fw                   # RV32: gcc and clang x rv32i / rv32ic / rv32e / rv32ec, -Os
    make flash-fw-sizes             # the size table into hdl/flash_cpu/reports/sizes.txt

Both cut sets end with the long build (`make judge-pflong`: `-DT_PF_DEADLINE_MS=2000u -DT_PF_RECORD_MS=700u`, in
`build/flash/pflong`) running `pf-large-change` with all its cuts: the power-fail save then has a record's time and
must write the record.

One case or scenario: `build/flash/host/fcpu-judge --scenario NAME [--no-cuts] [--trace]`, `--cut N --res R`,
`--then M --res2 R` (a further cut M operations after the one before, in the recovery; up to three), `--random-one
SEED [--cut N --res R]`, `--random-only --random N`, `--list`; `FCPU_TRACE_OPS=1` adds every program / erase to the trace,
`FCPU_SAMPLE_SEED` draws another sample of the merge set, `FCPU_DUMP=FILE` writes the last flash (for `fcpu-ref`).
`FCPU_DUMP_SETUP=FILE` the flash a scenario's setup left. `build/flash/host/fcpu-ref FLASH.bin [--image ID FILE |
--slots]`: the load view of a flash image (a raw 8 MiB image, e.g. a JTAG read back), from the reference reader;
`--slots` one line per slot: clean (a blank header, the signature, nothing else) / clean-bits / opened (the
signature cancelled to 00H, nothing else) / opened-bits / blank (every byte FFH, no signature) / blank-header-bits /
valid / garbage, counted or not, the log's valid / failing / blank entries, and for the states with bits their kind:
a header partly programmed, data without a header, pages erased, pages of 00, bits all over, a foreign header.

Flags: `-Os -ffreestanding -fno-common -ffunction-sections -fdata-sections -Wall -Wextra -Werror`, linked with
`-nostdlib --gc-sections`; gcc is `riscv64-unknown-elf-gcc` 14.2.0, clang 19.1.7 with lld. The host build is gcc
`-O1 -DFCPU_HOST`, the judge `-O2`.

### Host-only lines in the program

The program is the same C on the host; four places differ, each under `#ifdef FCPU_HOST`, none in a measured loop's
body. They only let the host model skip time the program would spend polling:

| Where | What |
|---|---|
| `hw.h` | `hw_rd*` / `hw_wr*` are calls into `host/hwsim.c` instead of volatile accesses; `sim_idle`, `sim_wait` declared |
| `main.c:fcpu_step` | `sim_idle(save_due())`: with nothing to do the clock jumps to the next save's time or the next outside event |
| `save.c:save_due` | the time the next window falls due (host only; used by the line above) |
| `save.c:pf_block` | `sim_idle(0)` in the boot's wait for the power-fail input high |
| `flash.c:fl_ready` | `sim_wait(t0 + lim)`: the WIP poll jumps to the operation's end or the time-out |

`host/hwsim.c` also stands one busy SPI status read for the poll loop's further reads (the program reads that register
only in `spi_wait` / `fl_next`); the clocks are those of polling.

## The judge (`judge/`)

The program runs against the host hardware; the judge is the outside: the flash model (`host/hwsim.c`), the reference
reader, and a stand-in main CPU that plays the writers W1–W12 of `docs/firmware.md` on the model's clock (98.304 MHz;
a store counts at its strobe and lands in the HyperRAM behind it), the boot ROM's polling, the loader's commands, the
power-fail pin and the power. There is no second process model.

**The boot ROM's side** (`judge.c` `boot_rom_decides`, from `fw/boot/boot.asm` wl3 - dc5; the codes in
`hdl/boot/README.md` 4): at every start of the boot ROM, a power-on or a restart, the stand-in reads RESULT behind
"loaded" and decides as the boot ROM does: CARD + COPY, then RESULT 3 - 7, then "loader requested" (STATUS bit 1 seen
by any of its reads since its start) to the loader; 0 "done"; anything else stops in `fail` (`S9 BOOT-FAIL`, the run
ends). At a restart RESULT must be the boot's code (the power-on's RESULT, or the last RELOAD's): else `S9 RESTART`.
**The boot ROM's time** (`T_BOOTROM_LCD_MS`, 11.7 ms): from its start (a power-on's release, a restart) its first look
at STATUS comes behind the LCD's init and line 1 (`hr2`), so with "loaded" standing (a restart) "done" or the loader
comes 11.7 ms after the restart: `hdl/boot/README.md` 6, the joined case `reboot` (the second done 11.7 ms behind the
reboot pulse), as `keys3` (done at 11.6 ms) and the full design's `j2busy` (done at clock 1 148 340, 11.68 ms: "the HyperRAM's
power-up, the LCD's init and line 1", `hdl/vhla_synth/README.md` 7.6). With the failure state set (STATUS bit 4) "done" comes 2 s later (`dc4` - `dc6`: line
2 shown, ten `wait200`; `T_BOOTROM_FAIL_MS`). `ev_pf_after` times a pin edge from the event before it (a loader
phase's commands have no times of their own); a loader phase's board events count from its start.

**The hold of a dip** (7.4.2 "On its falling edge"; S10). The event times count from the firmware's start,
which is the boot ROM's "done": after a power-on and **after every restart** (`mc.t0`). While the main CPU is held
after "loaded" (a dip in run mode):
- a firmware event (a store, a command) listed between the dip's falling and rising edge whose time comes while the
  input is low **does not happen** (the firmware is in reset; the trace says "inside the hold", the case's count is
  in the trace's last line). Dropping, not refusing: the boundary is the program's hold (up to about 3 ms behind
  the edge, the firmware running until then), which a scenario cannot place; an event before the hold happens;
- every event behind the rising edge waits for the restart and counts from its "done": the firmware's next stores
  and commands are judged like any other (`S1` at the next power-on, `S8 CHANNEL` for the commands), board events
  too (a dip, a power-off, a clean power cycle behind the restart), **except** an edge given by `ev_pf_after`: a
  further dip inside the hold (`dip-in-save`) or in the restart's 11.7 ms (`dip-in-bootrom`), counted from the
  edge before. A further falling edge while the main CPU is held by the power-fail save is no new hold: the save
  goes on with its deadline from the first.

A dip in a loader phase holds the upload's next command until the restart (the loader again). The random runs' dips
are such: their later events count from the restart's "done".

**The reference reader** (`judge/ref.c`) reads a flash image as the load must give it: written from 7.4.1's tables a
second time, it includes nothing of `fw/flash`. `fcpu-ref` is the same code as a command for the host tools.

**The cut.** Every case runs the scenario's events and cuts the power at one flash operation (program or erase) with
one residue, or at a clock in an erase's middle. The residues are a table (`host/residues.c`: per operation kind the
classes of what a cut may leave, as steps over the page or sector; a program: nothing, part of its bits, done; an
erase: unchanged, erased, some pages, pre-programmed, random, a few bits); the classes the board's power-cut campaign
measured on the real parts are added there (`hdl/vhla_synth/README.md`) and the runs repeated. Then: the next power-on is judged; a loader phase that was cut is run
again as the upload tool would (a fixed image under way: every fixed image and the settings again); a patch write, a
selection and a card store; and a clean power cycle that must bring back everything (strict). A case may cut again
in the recovery (a chain): `--then M --res2 R` cuts the M-th operation after the cut before; the statements are
judged after every power-on.

**The merge set** [D] cuts every operation of a scenario with every residue and in every
erase once by time; only the long scenarios (more than 600 operations: the formats, the full logs, a foreign store,
many records) are thinned by the operation classes (a record's first / a middle / its last data page, its header, a
log entry, an erase, a fixed image's first / a middle / its last page, the directory: of each the first and the last
occurrence and 2 more at random, a fixed seed per scenario; a program's three residues, an erase's four and one cut
by time). **The chains** (`chain-*`): first cuts at the first, a middle and the last of the scenario's chosen
operations (the boot's: the repair's record, an erase of the second repair pass, the format; a record's pages: the first save into a
slot with stray bits; the old slot's erase: the next record), a program's "part", an erase's "pages" and "few bits";
then each recovery's operations (thinned by the classes) cut a second time with every residue. **The quick set**
(`--thin-all`) thins every scenario the long scenarios' way (the loader's scenarios: first and last only). **The
random runs** (`--random-only --random N`): seeded event lists with up to three cuts, the further ones 1–300
operations after the one before. `judge/shards.sh` runs N processes that take blocks of 100 cuts and random runs no
other has taken (`--claim DIR`); on a shared host `SHARDS_BUDGET=8 SHARDS_OTHERS=busy` starts them one by one
while the user's other busy processes (CPU ≥ 50 %, any name) and the judge's stay below 8 (`SHARDS_OTHERS` may also
list process names). `--shard K/N` splits by number instead. `--count` gives the cases without running
them.

**The statements** (each failure prints its name, a one-line reason and the command that repeats it). Two names
are older than the design they judge: `S4 CLEANUP` and the chain `chain-cleanup` name the boot's second repair pass
(the valid headers that do not count, erased and signed before "loaded").

| | Name(s) | What |
|---|---|---|
| S1 | `S1 MIX`, `S1 LOST`, `S1 SEL`, `S1 LABEL`, `S1 FLAGS` | one moment: every loaded image is the image at one moment of its stores, no older than its last read-back save (at a clean power cycle, FLUSH, LOADER: the newest); the selection, labels, flags old or new; a flash that names the new card at a switch holds the old card's every store |
| S2 | `S2 R-COMMIT` | no entry applied without its record: at a cut, on the slots the program wrote, no valid header over data failing their CRC and no valid entry without a valid header (a slot whose erase was cut is exempt until its next erase: a cut erase may leave the header page erased and entries behind it); at every header program, the slot's log area all FFH (where such entries would become valid) |
| S3 | `S3 LOADED` | after a power-on the working copies, shadows, labels, card base and register are what the reference reader says |
| S4 | `S4 CLEANUP`, `S4 FORMAT` | after the boot every id has one valid record, every other slot is clean (a blank header and the signature); a store with a valid header is repaired, never formatted |
| S5 | `S5 WRITES` | a power-on that finds every slot a valid counted record or clean writes nothing [D]; nor do W1's power-on store and W11's memory test |
| S6 | `S6 ERASE-COUNTED`, `S6 REFUSED`, `S6 REUSE`, `S6 CANCEL`, `S6 TWICE`, `S6 ERASE-CANCEL` | no erase of a slot the reference reader counts at that moment; the gate never refuses; a record's first page only into a slot whose last erase completed and no byte of which took a program since but the signature's (`REUSE`), the signature reading cancelled (`CANCEL`); since its sector's last completed erase a byte is programmed again only to 00H, and into a sector whose erase is open only 00H goes (`TWICE`, over the whole sector, the logs included: the taken mark); an erase starts only over a cancelled signature (`ERASE-CANCEL`). The model's truth: hwsim's `sim_touched` (a program marks the bytes it starts on, whatever they read after a cut; a completed erase clears the sector) and `sim_erase_open` (an erase started and not completed) |
| S7 | `S7 TRIES`, `S7 FAILSTATE` | three slots per record at most, no erase of a slot inside its record (no restart), no write in the failure state; STATUS bit 4 set when it comes |
| S8 | `S8 POLL`, `S8 CHANNEL`, `S8 OVERRUN`, `S8 QUEUE`, `S8 PF`, `S8 PF-DEADLINE`, `S8 PF-RECORD`, `S8 PF-BOOT`, `S8 PF-HELD` | after "loaded", the main CPU running: each counter read at least every 10 ms and the input every 9 ms (a jump of sim_idle / sim_wait counts as reads: hwsim jumps only within 10 us after the loop read both counters and the input); RESULT and effect of every command; OVERRUN; a command before a new save's snapshot; the power-fail save first and nothing started after the deadline (30 ms); a record in the power-fail save only with a record's time (`T_PF_RECORD`, 700 ms) left before the deadline, and then written (`pf-large-change` in both builds); no WREN with the input low unless the program looked since its last WREN and saw it high (in the boot never; after "loaded" until the main CPU is held); all of it on the filtered input (the model's filter: 1 ms, "low" for the first 1 ms after reset, as `fcpu_io.vhd`); in the boot the main CPU follows the filtered input within 5 ms both ways (held while low, let go while high); with the input high and "loaded" set, the main CPU let go within 10 ms (after a power-fail edge: within 10 ms of the save's latest end, the deadline plus 3 s) |
| S0 | `S0 STALL`, `SETUP` | the judge's own limit: a run with no change of the outside (no event taken, no state, no command) and no flash operation for 60 s of simulated time beyond the next event's time fails instead of hanging (the run ends there); a scenario whose setup failed fails every case (`SETUP`, with the setup's failure) |
| S9 | `S9 FIXED`, `S9 BOOT-FAIL`, `S9 RESTART` | the boot runs the old or the new fixed image (or reports the directory's failure while a loader store is under way); the directory after its commands names the images the flash holds; the boot ROM never stops in `fail`; at a restart of the main CPU without a power-on RESULT holds the boot's code (the power-on's or the last RELOAD's) |

**The scenarios** (`fcpu-judge --list`; 97): the format (blank, foreign, half formatted), plain power-ons (W1's
power-on store, W11), each writer W1–W10 with its spacing, the races of R-snapshot (`race-copy`: stores into parts
the copy has passed and still to come; `race-c1`: a store after the copy's last write and two at c1 itself;
`race-compare`; `race-record`: stores while a record's pages are programmed; `race-count`: a store counted in c0 whose
HyperRAM write lands behind it; the counter reads are calibrated by an uncut run), full logs of each entry type,
the card commands (switch with a pending change, the same card, none; flags both ways on the mounted card; reset;
labels on any card), the channel (both modes, overrun, unknown codes, bad arguments, R-queue with two windows and
during a record, FLUSH, LOADER during a record), the power-fail input (back, gone after an entry or a record, during a
record, during the erase behind a record, the deadline at the Micron maxima, a 50 ms low pulse whose edge falls into the old slot's erase behind a record
(`pf-pulse-erase`: the hold set inside the job, the input high again before it returns), a large change at power-fail (no
record in the normal build; its record in the long build `make judge-pflong`, deadline 2 s), low at power-on with a format / repair
/ an outdated record or every kind of garbage, going high later or never: with the input low the boot sends no write command at
all, not even WREN / WRDI; a plain power-on with the input low, going high before "loaded", after it, or never; the input low for 0.3 s during a load without writes),
a record into slots whose headers read blank but whose logs hold entries (`stale-log-record`), an old slot ahead in the
ring whose erase was cut reading FFH (`old-erase-open`), a slot whose cut erase reads the signature at the boot and
not at the save (`weak-signature`: hwsim's `F_WEAK`, a byte whose read moves once after the boot), the loader (records of every kind, a fixed image with a wrong CRC, the settings behind a record, the
backup path), faults (a page whose read back fails: the entry, three slots; a WIP that never clears; a slow erase; a
blank header page over a cut record's bits; a counted record failing its data CRC with and without an older copy; a
repair erase (the second pass) that never ends; every kind of garbage at once: `garbage-all`), the chains (`chain-repair`,
`chain-cleanup`, `chain-format`, `chain-stray-slot`, `chain-old-erase`), the Micron part at its maxima, many
records, the boot with all 65 logs full, the restart's RESULT (`loader-dip-nodir`: a unit without a directory, dips
before, between and after the stage writes, after STORE_FIXED and after RELOAD's 6, the loader each time;
`loader-dip-done`: the loader by the keys, RELOAD, a dip, done; `pf-after-failed-cmd`, `pf-after-good-cmd`: a dip
after a refused command and after one that wrote an entry, each with a command behind the restart), the firmware
behind a dip in run mode (`dip-then-entry`: a store inside the hold that does not happen, then an entry of each
window, one at "done" itself; `dip-then-record`: a patch write's record; `dip-then-switch`: a card change pending at
the dip, another behind it, a switch; `dip-twice`: two dips with a change pending at each, a record behind;
`dip-in-save`: a second falling edge while the power-fail save runs; `dip-in-bootrom`: a dip in the restart's way to
"done"), and seeded random runs (their dips' later events count from the restart's "done").

**The model's time jumps** (hwsim): `sim_idle` (the program's idle loop) jumps to the next event, the next due
quiet time or the input's next filtered change only when no input waits for the program: no command pending, no
counter changed since the program's last read, and the input equal to the hold (low and held, or high and let go);
`sim_wait` (inside a WIP wait) jumps to the operation's end, the next event or the input's next change, the loop's
looks being recent; the HyperRAM and SPI waits model one access's cost.

**What the judge does not model:** a cell that reads differently from boot to boot (decided: accepted), but for
`F_WEAK`'s one byte whose read moves once (the `weak-signature` scenario); the analog
side of the power-fail input (its 1 ms filter is hardware; the program sees the filtered signal); the main CPU's
firmware (the writers are stand-ins with the table's spacing); the HyperRAM's refresh and the PCM's bus share (the
host's clocks per access are fixed: the times are the model's, the cycle figures come from the core's cycle bench, `hdl/flash_cpu/tools/cycles.py`); the
FPGA's configuration in an erase (it counts as a cut, which the judge covers).

## The plants

`make flash-fw-plants` (`judge/plant.py`): each plant replaces one text in a copy of the program, builds the copy's
judge and runs the named scenario; the plant is caught when the run fails with the named statement. **34 / 34
caught**: 30 on the program of the taken mark, the three restart plants and `pf-state-kept-after-restart` on the
program as it stands (with `loader-reset-before-save` and `pf-save-keeps-hold`, whose texts moved to `main_restart`,
caught again there). A short signature that survives a cut erase is
not constructed (the model's erase residues start from the cancelled 00H: docs/system.md 7.4.2 "A clean slot").
Retired with the signature: `reuse-unerased`, `suspect-not-erased` (their program is gone), `record-over-stale-log`
(the same fault as `boot-trusts-unsigned` now), `read-without-wip-wait` (no erase runs on behind a job any more:
the READ's wait stays as a guard, no scenario reaches it).

| Plant | The fault | Caught by | Run | Failed cases |
|---|---|---|---|---|
| `no-drop-on-copy-store` | a store during the harbor copy keeps the copy | S1 MIX | `race-copy --no-cuts` | 1 / 1 |
| `c1-before-last-read` | c1 read before the copy's last read | S1 MIX | `race-c1 --no-cuts` | 1 / 1 |
| `selection-before-old-card` | a switch writes the selection before the old card's save | S1 LOST | `switch-pending` (cuts) | 1 / 10 |
| `header-before-data` | a record's header programmed before its data | S2 R-COMMIT | `w6-patch-write` (cuts) | 3 / 401 |
| `selection-entries-not-loaded` | the load skips selection entries | S3 LOADED | `switch-pending --no-cuts` | 1 / 1 |
| `repair-rewrites-all` | the repair formats a store with a valid header | S4 FORMAT | `fault-crc-none --no-cuts` | 1 / 1 |
| `save-without-compare` | a save writes without comparing with the shadow | S5 WRITES | `w1-poweron-same --no-cuts` | 1 / 1 |
| `erase-before-commit` | the old slot erased before the new record's header | S6 ERASE-COUNTED | `w6-patch-write --no-cuts` | 1 / 1 |
| `fourth-slot` | a record gets a fourth slot | S7 TRIES | `fault-three-slots --no-cuts` | 1 / 1 |
| `no-failure-state` | the failure state not entered | S7 FAILSTATE | `fault-three-slots --no-cuts` | 1 / 1 |
| `loader-in-boot-mode` | LOADER taken in boot mode | S8 CHANNEL | `cmd-modes --no-cuts` | 1 / 1 |
| `loader-reset-before-save` | LOADER resets the main CPU before its flush | S1 LOST | `loader-request --no-cuts` | 1 / 1 |
| `queue-both-windows` | one job saves both windows | S8 QUEUE | `queue-two-windows --no-cuts` | 1 / 1 |
| `fixed-crc-ignored` | the boot ignores a fixed image's CRC (both checks: the stream's and the read back's) | S9 FIXED | `loader-store-fixed --cut 100 --res 0` | 1 / 1 |
| `deadline-before-ready-wait` | the power-fail deadline checked before the ready wait | S8 PF-DEADLINE | `pf-during-erase --no-cuts` | 1 / 1 |
| `boot-writes-while-low` | the boot does not wait for the input high before its writes | S8 PF-BOOT | `pf-low-repair --no-cuts` | 1 / 1 |
| `boot-hold-not-followed` | the boot looks at the input only at its start and at "loaded" (the board's finding: the LCD blank for the whole load) | S8 PF-HELD | `plain-poweron --no-cuts` | 1 / 1 |
| `boot-low-not-held` | the boot's looks only release, never hold | S8 PF-BOOT | `pf-low-during-load --no-cuts` | 1 / 1 |
| `loaded-never-set` | the boot never sets "loaded" | S0 STALL | `plain-poweron --no-cuts` | 1 / 1 |
| `pf-record-without-time` | the power-fail save starts a record without a record's time before the deadline | S8 PF-RECORD | `pf-large-change --no-cuts` | 1 / 1 |
| `save-loops-without-look` | the snapshot's copy and the compare without the look (the RTL's finding: 14.67 ms) | S8 POLL | `flush --no-cuts` | 1 / 1 |
| `boot-trusts-unsigned` | a blank header taken as clean without the signature | S4 CLEANUP (in the setup's format) | `old-erase-open --no-cuts` | 1 / 1 |
| `no-cancel` | a record's pages without its signature cancelled first | S6 CANCEL | `w6-patch-write --no-cuts` | 1 / 1 |
| `sign-without-erase` | a slot whose erase did not complete (it reads FFH) signed as it is | S6 TWICE | `old-erase-open --no-cuts` | 1 / 1 |
| `save-without-sig-check` | the save trusts the boot's reading of the signature | S6 REUSE | `weak-signature --no-cuts` | 1 / 1 |
| `erase-without-cancel` | the boot's repair erases over a signature not cancelled | S6 ERASE-CANCEL | `old-erase-open --no-cuts` | 1 / 1 |
| `entry-without-mark` | an entry in one program, no taken mark before its body | S6 TWICE | `log-full-select --cut 1 --res 0` | 1 / 1 |
| `pf-card-lost` | the power-fail save skips the card's window (a real loss on the ISSI part, beside the accepted case) | S1 LOST | `pf-gone-entry --no-cuts` | 1 / 1 |
| `pf-save-keeps-hold` | the power-fail save never lets the main CPU go | S8 PF-HELD | `pf-pulse-erase --no-cuts` | 1 / 1 |
| `restart-last-result` | RESULT not written before a restart (the program without `main_restart`) | S9 RESTART | `loader-dip-nodir --no-cuts` | 1 / 1 |
| `restart-last-result-run` | the same, run mode | S9 RESTART | `pf-after-failed-cmd --no-cuts` | 1 / 1 |
| `reload-code-not-kept` | RELOAD does not become the boot's code | S9 RESTART | `loader-dip-nodir --no-cuts` | 1 / 1 |
| `pf-state-kept-after-restart` | the power-fail save's state not cleared at the restart (its deadline stays passed: no flash operation behind a dip; a judge that drops the firmware's store behind the dip passes it) | S1 LOST | `pf-back --no-cuts` | 1 / 1 |
| `writer-reuses-marked` | the load ends the log at a marked place whose entry is not valid (the next entry over a cut body) | S6 TWICE | `log-full-select --cut 2 --res 1` | 1 / 1 |

## Results

The program as it stands (the restart's RESULT, `main_restart`) with the judge as it stands (the firmware's events
behind a run-mode dip, "The hold of a dip"), the runs of 2026-12-15:

- `check-flash-fw-host` PASS; gcc RV32IC **10 936 bytes in all** (limit 11 264, enforced by `fwsize.py --limit`).
- Every scenario uncut 97 / 0 failed (ISSI typical); the quick set's 40 random runs 0 failed (29 of them with events
  behind a restart, 303 184 in all).
- `check-flash-fw-cuts-quick` 2 824 cases and the long build's 401, 0 failed, 20 min.
- Plants: the three restart plants and `pf-state-kept-after-restart` caught (the other 30: "The plants").

The full sets on the compute host last ran on the program before the restart's RESULT (the taken mark and the repair
count; the judge before the hold of a dip), recorded 2026-12-12 (5 h 6 min, 7-8 processes beside other jobs):

- Every scenario uncut 87 / 0 failed on both parts (ISSI typical and, `--part micron-max`, the Micron maxima:
  `pf-gone-entry` by `MARK_PF_SAVED`, the one case of the accepted outcome [D]: at the Micron maxima the card's last
  change may miss the power-fail save when no operation of the save went into a slot but the tone RAM's).
- `check-flash-fw-cuts` 25 106 cases run, 0 failed, the long build's 401, 0 failed (distinct: 20 323 cut cases, 87
  uncut, 585 of the chains, the 40 random runs; every process runs each scenario's uncut case and every chain in
  full, so the sum grows with the processes); `check-flash-fw-random` 50 000 seeds, 99 552 cases, 0 failed.
- Worst figures: the counter gap 2.84 ms (bound 10), the power-fail save to its last write's end 150.78 ms (an erase
  the program started inside the input filter's millisecond, before it saw the edge: `--random-one 20261244457 --cut
  0`) and 30.30 ms after the hold's start of a save (`--random-one 20261238974 --cut 0`: docs/system.md 7.4.2 "The
  power-fail input", the end's bound), the boot read 4 690 140 bytes (every log full).

The figures per program (every scenario uncut, ISSI typical / Micron maxima; `--part`): docs/system.md 7.4.2 "The
core and its size", "The complete program" and the paragraph on the RTL's and the board's findings.
