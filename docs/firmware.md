<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# Firmware analysis (µPD78312)

## How to read this document

The words below are used from the first sections on; each is defined here once (the source's conventions are the
head of its top file, the legend in `fw/ann/d550.asm.ann`).

- **The source:** the commented source of the firmware (the top file `d550` with the region files `irom`, `main`,
  `bank4`, `bank6`, `eprom_low` and the symbols `d550.inc`). This tree carries it as the annotation `fw/ann` (one
  `.ann` file per source file); `model/tools/fwann.py generate` rebuilds the source from your own images
  (`fw/ann/README.md`). A file of that source is named here by its annotation (`fw/ann/main.asm.ann`: the comments
  and names of the source file `main`).
- **Evidence marks** (the legend at the head of `fw/ann/d550.asm.ann`; `docs/marks.md`): [F] read from the code; [E] seen in the emulator (a coverage run of
  `fw/cov`, or the run named); [D] seen on the chip's pins on the bench (the document is named); [B] the instrument
  played on the bench (MIDI in / out, audio); [S] the schematic or Roland's service notes; [M] a manufacturer's
  document with its page; `[O: class …]` open, a guess with what would decide it.
  Documents quoted by name: [M50] the D-50 MIDI implementation, [M550] the D-550's own in its owner's manual, [OM]
  the D-550 owner's manual (PDF pages), [SN] the D-550 service notes.
- **Targets that are not here.** Some `make` targets this document names as a statement's evidence compare with the
  hand-kept source, which is not public; they ran where that source is and do not exist in this repository:
  `check-fw`, `check-fw-ann` (with `-plants`), `-docs`, `-etimes`, `-gen`, `-interface`, `-mem`, `-names`, `-open`,
  `-patches`, `-ram`, `-shift` (with `-static`), `-src`, `-tools`, `-versions`, and `fw-ann` (with `-comments`),
  `fw-etimes-update`, `fw-ram-update`, `fw-routines`, `fw-runfields`, `fw-scan`, `fw-shift-ref`. The other firmware
  documents, `fw/ann/README.md` and `fw/patches/README.md` name them in the same sense. What runs here with your own
  images: `make check-fw-ann-images`, `fw-gen`, `fw-patch`, `fw-rebase`, `fw-cov`, `fw-stats`, `fw-callgraph`.
- **Cycle mode, fast mode:** the emulator's two timings. The cycle mode (the default) models the
  bus and is within 1 % of the chip on main code; the fast mode (`--fast`) counts the manual's states and is about
  5 % short. A time without a mode is the cycle mode's; older fast-mode times say so. A string instruction (MOVM,
  MOVBK, XCHM, XCHBK, the CMPM / CMPBK strings) is left for an interrupt between two elements and started again
  behind the RETI, as on the chip; in the cycle mode in the chip's state,
  in the fast mode for any request pending when an element ends, with 2 states for the way out.
- **Generated figures:** a figure followed by a key in braces, "e:" and the key (`message_show.mean_x`,
  `main_loop.dist_mean@boot`), is the emulator's `--calls` / `--mark` statistic of the coverage runs in the cycle
  mode: the routine (a label of the source), the quantity and, behind "@", a single run (without it: all runs of
  `fw/cov/runs.txt`). `make fw-etimes-update` writes them from `build/fw-cov` into `fw/cov/etimes.txt` and the
  text; `make check-fw-etimes` fails on a figure that differs at the text's own rounding and refuses a run set
  made from other emulator sources or images. The quantities: `model/tools/fwetimes.py`. Every other [E] figure
  is written by hand and says its run.
- **Addresses:** `VIEW:ADDR` is an address of the original images: `L:` the CPU's 0000–7FFF (mask ROM below 2000),
  `E:` the EPROM's own low 8 KiB (the chip test, seen while /EA is low), `B4:` / `B6:` EPROM banks 4 and 6 seen
  through the window 8000–BFFF. **T0: / T1: / C2: / C3:** are the window's other four banks: the two 16 KiB halves of
  the tone RAM (battery RAM, IC24) and of a memory card ("Bank switching"). "T1" alone also names TVF / TVA time 1
  and row T1 of the card table: the context says which.
- **Names:** the source's (`d550.inc`). A name of the form `IR_FExx` (internal RAM), `W_xxxx` (work RAM) or
  `L_xxxx` is a cell or label whose whole job is not named yet; its comment in `d550.inc` says what is known, e.g.
  `IR_FE31` = the MIDI receive flags (bit 0 reception error, bit 1 active sensing seen, bit 2 its time-out),
  `rx_mode` = MIDI state bits (mono / poly mode by a mode message, a non-registered parameter selected, bit 5 "the
  display wants a refresh", bits 6 / 7 the exclusive message being received),
  `xfer_events` = the events of an exclusive transfer for the bulk routines' waits.
- **The temporary area** (C400–C5BF, `tmp_…`): the patch being played or edited, 448 bytes in the layout of the
  exclusive addresses 00-00-00 … 00-03-3F: four partial blocks, two common blocks, the patch block.
- **Pages:** a display page is a number BEH–FDH (`disp_page`): BEH the play page, ECH the data transfer page
  after Enter, … ("The pages").
- **Rows:** a row name like K3, L1, R5, C2, W1, T1 or D1 is a row of one of the requirement tables ("What the firmware
  requires of …": K key port, D LEDs, L LCD, R reverb port, C chorus chip, T the card's tests) or of the table of
  writers (W). **Findings codes** (B13, O18, D6, S4, …) are entries of
  [firmware-findings.md](firmware-findings.md): B bug, S suspect, O oddity, D a difference to Roland's documents.
- **The LA32's registers** (`la32_registers.md`): a partial has two ramps, **file 0** (the cutoff of a synth partial,
  the level of a PCM partial) and **file 2** (the level of a synth partial); **SMOOTH** is the register file of
  targets the chip slews itself (pulse width, cutoff and level modulation, three words per 8-slot group).
- **CPU registers:** `UF` is the PSW's user flag (the mask ROM keeps "upper / lower tone" in it), `VP` and `UP` the
  register pairs RP4 / RP5, used as pointers.
- **The board model:** the emulator's model of the gate array IC28 as the CPU sees it, taken from the gate array
  round's captures of 2026-11-29 (`docs/tools.md`); every run uses it.

## Tools
- `build/dasm78k3`: MAME's µPD78312 disassembler (BSD-3, `vhdl78312/model/tools/dasm78k3/mame/`) built standalone with a small `emu.h` shim. It prints one line per address: `ADDR LEN FLAGS TEXT` (flags: 8 = normal, 9 = call, A = return, C = conditional).
  ```sh
  make build/dasm78k3
  ```
  Local fix: `upd78k3d.cpp` lines 440/444 passed an integer to `%s` (MOVW !abs,rp). Patched to use `s_rp_names[]`. This crashes with printf; MAME's type-safe formatter only printed it as a number. **Worth reporting upstream.**
- `model/tools/fwtrace.py`: recursive-descent tracer → `build/fw-*/{L,B4,B6}.lst` + `report.txt`. With your own images of the EPROM (v1.02) and the mask ROM:
  ```sh
  model/tools/fwtrace.py D550-V1.02.bin --irom upd78312-irom.bin \
      --entries fw/cov/d550-v102.entries -o build/fw-comb
  ```
  With `--irom` the mask ROM is the low 8 KiB (the image as the CPU sees it); without it the EPROM's own low 8 KiB.
  - **Views:** `L` = CPU 0x0000–0x7FFF; `B4`/`B6` = EPROM 0x8000/0xC000 seen through the 0x8000 window; `E` = the
    EPROM's own 0x0000–0x1FFF, which the CPU reads while /EA is low (P0.4 and /EA are one net, schematic).
  - **Entry points:** the 19 vectors of the manual's Table 3-1, nothing else. The vector table (0000–003F) and the CALLT
    table (0040–007F) are words, not code. `--entries FILE` adds what the emulator showed and the code does not say
    (`X VIEW:ADDR run`, `J VIEW:ADDR VIEW:ADDR run`; written by `fwcov.py entries`); `--entry VIEW:ADDR` adds one by hand.
  - **Flow instructions:** the manual's list (`FLOW`): relative, immediate, `CALLF`, `CALLT`, register and register
    indirect `BR` / `CALL`, `BRK`, `BRKCS`, `RETCS`, `RET`, `RETI`.
  - **Port state** (bank of a call into the window, /EA for a branch below 2000): P0.7–P0.4 and PM0.4 as a data-flow
    state (`AND / OR / MOV P0,#n`, `SET1 / CLR1 P0.n`, the same for PM0; merged at joins). Behind a call: what the
    subroutine's `RET`s leave when entered with the caller's ports. Through RAM: A is followed from `MOV A,P0` over
    `AND A,#n`, `MOV !cell,A`, `MOV A,!cell`, `OR A,P0` to `MOV P0,A`. Across a flag: kept apart for UF = 0 / 1 between
    `MOV1 UF,CY ; BC / BNC` and `BT / BF UF`. A bank is known when all values still possible name the same one.
    Rounds until nothing changes (3). Fallback, unused at present: a `J` line of the entries file [E]. (A rule
    "only one bank holds code there" was taken out: it fired nowhere.)
  - **Vectors into RAM:** a traced `MOVW HL,#rom ; MOVW DE,#ram ; MOV R2,#n ; MOVBK` makes the ROM bytes the entry
    (view `E`'s vector table points at DEC3 …, copied from E:0040).
  - **Indirect flow:** `ADDW AX,#tbl ; BR / CALL [RP0]`; the helpers 3F8E (keyed: key bytes at DE, words at HL, one
    default word more than keys) and 3FAA (indexed) through their callers' `MOVW HL,#table`; `CALL HL` through the
    immediates and the byte-indexed word table of the subroutine called just before it.
  - **Table length:** from the index range if the code gives it: `CMP A,#n ; BNC` on the way to the only store of the
    index cell (6B95: 38), or byte tables read with the same index, whose distance bounds it (6A52: 64). Else one word
    per round after everything else is traced; a table ends where code, a label, another table or text begins. Every target is probed first: a path that reaches no instruction, overlaps traced bytes or goes
    through an empty CALLT entry is not code and is reported.
  - **Text:** `--sigs FILE` (by default the v1.02 file, which is kept with the source in the private repository) names the print primitives (`text L:3FBE ptr=HL len=(FE3C)`,
    `text L:2635 ptr=HL len=R2`). At every call the pointer and the length are followed back over all paths: an
    immediate is a text; a subroutine entry leads to the callers (wrappers); `MOVW HL,cell` to the cell's immediate
    stores; `[HL+]` reads to a record; `MOV A,tbl[B] ; MOV L,R1` to a table of record addresses; arithmetic on HL
    makes the immediate the base of an array (count from the index cell's range, else only the first text).
  - **Addresses:** `find_addresses` asks `reach` from every address use (bracket and index operands,
    string instructions, register branches) which immediates the pointer comes from: through copies, `ADDW rp,rp`,
    `PUSH` / `POP`, cells, subroutines, with the register bank followed; pointer variables stored byte by byte
    (`ptr_cells`), tables of data pointers (`wtabs`); the bank of a window address from the ports on the way from
    the load to the use (`ports_between`). An index word that lies inside an instruction never gets that
    instruction's label: `index_floor` takes the least value of the index from a `BF reg.n` directly in front
    (`voice_bit_tab-8[B]`), else the word stays a number.
  - **Index ranges:** `index_range(view, pc)` reads what the code in front of an operand `base[reg]`
    says about the index register: a constant (`MOV reg,#n` on the straight way, nothing between that can change
    the register, no path joining), a loop counter (the operand inside a loop closed by `DBNZ reg` or `DEC reg ;
    BNZ` that nothing else enters, `MOV reg,#n` in front: n … 1; a `SHL` in the body in front of the operand that a
    `SHR` undoes behind it multiplies), or a compared cell (`MOV A,cell` with `compare_bound`); else the reason why
    it says nothing ("computed at …", "paths join at …", "set by the callers of …"). It changes nothing of the trace;
    `fwsrc.py interface` prints it as the fourth column of the table "Indexed operands", next to the range read by
    hand.
  - **Report:** vector table with the slots, how each bank is known, every register branch with its tables, jump tables
    with the reason they end, the port cells and RAM copies, pointer tables, texts with the call that prints each, the
    open list, I/O references with LA32 offsets decoded.

- **The source is kept by hand** (in the private repository; here as the annotation `fw/ann`, "The source" above).
  `make check-fw` assembles it (`FW_SRC`: the folder of the source; one assembly: EPROM at 0000–FFFF, mask ROM at
  10000 with `PHASE`) and compares with the images; conventions in the head of the top file
  (`fw/ann/d550.asm.ann`); `d550.inc` = RAM and I/O symbols; `shift.cfg` = what the shift test must know.
- `model/tools/fwshift.py` (`make check-fw-shift`, `make fw-shift-ref`): the shift test. `places [SRC]` lists the
  padding places (`-v` all of them); `ref [SRC]` runs the original images and the control → `build/fw-shift/ref`,
  `ref-pin`; `run [SRC] [--set first|default|all] [--place FILE:LABEL] [--runs NAME …] [-n N] [--keep]` builds each
  shifted source, checks it statically and compares LA32 / LCD / MIDI / effect logs of the runs of `fw/cov/runs.txt`
  with time stamps (`build/fw-shift/report.txt`); `build SRC FILE:LABEL -o DIR` one shifted build. `FW_SHIFT_SET`
  (default `first`: 6 places) and `FW_SRC` select set and source for the make target. **The run-time pass is not a
  recurring gate:** its purpose, every address migrated to a label, is reached;
  a source change is checked by `make check-fw-shift-static`, and an emulator change does not change the source.
  The runs and the reference (`ref`, `make fw-shift-ref`) take the emulator's `--fast` timing (padded against
  unpadded under one emulator: timing adds nothing, and the cycle mode's fetches could differ by odd / even
  alignment). The run-time pass ran once on the final source, set `first`: 6 places, all equal, 37 min wall on a loaded
  machine. `shift.ref` is static (no emulator) and does not depend on the mode. A place that
  moves what the mask ROM names is built with `-D FREE_IROM`; a build that changes the code bytes the firmware reads
  as random numbers (`shift.cfg`, `pin`) is compared with a control. **`run … --static`** (`make
  check-fw-shift-static`, set `first`, 15 s) builds and checks statically only, in `build/fw-shift/work-static`, and
  compares the words that move at each place with the source's `shift.ref`: a word that moves no longer or moves newly
  is listed with its source line (an operand that changed between number and label). The first
  label behind code that nothing reaches (`; end unreached`) is a place too: nothing falls out of instructions that
  are never executed (`L_0592` in the mask ROM's file `irom`). `--static --write-ref` (`make
  fw-shift-writeref`) writes `shift.ref`; only for a source on which a pass with runs was equal. Every change of the source needs the static
  pass; an operand newly written `label±offset`, or moved from one label to another of the same value, also needs
  `run --place` at a place between the label and what is really read, with the runs (the static pass cannot see it:
  the same word moves). `default` is 16 places (in the cycle mode a place took 22 minutes on a loaded machine). A place that a relative branch spans does not
  assemble with the full padding; it is built with one byte and its report line says so. Needs
  `build/fw-cov/*.syx` (`make fw-cov` once).
- `model/tools/fwsrc.py` (`make check-fw-src`): the trace written as ASL source into `build/fw-src/`, assembled and
  compared with the mask ROM and EPROM images (0 bytes differ): since the freeze the tool's own round trip. It fails
  if a branch or call target has no label. `report.txt` there has the "Symbols" section: every immediate that is an
  address with its evidence, every address-like operand left as a number with the reason. `make check-fw-gen`
  compares `build/fw-src` with the hand-kept source (equal at the freeze; later: what was edited by hand).
  `fwsrc.py fragment VIEW:LO-HI [--entry VIEW:ADDR] [--text VIEW:ADDR:LEN] [--table VIEW:ADDR:WORDS]` prints a range
  re-read as code / text / table of addresses for pasting (names through the source's `names.map`);
  `fwsrc.py rename OLD NEW [--src DIR]` renames a symbol in the hand-kept source (all `.asm`, `d550.inc`, `shift.cfg`;
  whole words, also inside `label±offset` operands and comments), records it in `names.map` and lists the lines of
  this document and of `firmware-findings.md` that quote the old name (documents are not rewritten). A line of `names.map` keeps the names a symbol had by hand before (`GEN NEW # was OLD1 OLD2`), and
  `interface --update` reads the row keys of this document through them: a row whose cell was renamed keeps its
  hand-written column (it lost it before; `make check-fw-tools` renames an interface cell twice in a copy).
  `fwsrc.py runfields VIEW:LO-HI [--src DIR]` (`make fw-runfields FW_RANGE=…`): after a coverage run was
  added, the run list of every header's Runs field in the range is rewritten from `build/fw-cov` ("all N" or the runs
  in the order of `runs.txt`; a field that is only `@RUNS@` is filled in); the rest of each field stays the writer's
  and is checked by `routines`. Test: `fwtooltest.py` (a wrong list in a copy is put right).
  `fwsrc.py routines VIEW:LO-HI [--src DIR]` (`make fw-routines FW_RANGE=VIEW:LO-HI`, default `L:0000-08FA`): the
  routine list of a range. From the trace: every entry (call target, jump-table target, vector), the bytes it owns
  inside the range, the executed bytes, every call site, the runs that execute it, the instructions no run takes.
  From the hand-kept source: header yes / no (the line `; NAME  (VIEW:ADDR)`, the fields In, Out, Changes, Callers,
  every call site named), instructions the trace does not reach (they must stand between `; unreached:` and `; end
  unreached`), the data blocks with their first comment line ("open" = still "data, not yet read"), the count of
  evidence marks. Exit status 1 while a routine has no complete header. Needs `build/fw-cov` and the listing of
  `make check-fw`. An entry is also the handler that a vector's slot jumps to (`la32_int`: call
  site "L:2006 (slot of vector 04)"), and a block that the source marks `; continues NAME  (VIEW:ADDR)` above its
  label is listed with the jumps into it (the mask's patches at L:1949 and L:1971); that comment must name them.
  **The command also checks the comments of the range**, and fails on a finding:
  (1) *addresses:* every `VIEW:ADDR`, and each bare four-digit address that follows it behind `,` `/` `and` (the
  same view) or behind `-` / `–` (the end of a range), against the listing: a single address and the start of a
  range must be the start of a statement of that view (an instruction, a `db` line, each word of a `dw` line), the
  end of a range a start or the last byte of a statement. An address without a view is not read: write the view.
  (2) *runs:* for every routine with a complete header the Runs field (required): its run list in front of "[E]"
  against the runs that execute the entry ("all 18" = all), "every instruction", the addresses after "In no run"
  (there, or in the comment above the routine's `; continues` label) and the inline marks "in no run" against the
  coverage files in both directions, "… in the run NAME only" / "in NAME only" for the addresses in front of it in
  the same sentence, and inline "[E: run NAME]". Its last lines give the counts.
  `fwsrc.py interface [--check DOC | --update DOC] [--src DIR]` (`make check-fw-interface`, `make
  fw-interface-update`): what mask ROM and EPROM name of each other, as seven tables (`mask-names-eprom`,
  `eprom-names-mask`, `cells`, `reach`, `sfr`, `bank`, `intc`) and the list of cells only the mask ROM names. ROM
  addresses come from the source's symbols and from the trace and must agree; cells and SFRs from the symbols in
  each side's operands (W / R / RW / A; a symbol defined in `d550.inc` as another symbol ± a number counts as that
  symbol; a star marks a site in code nothing reaches); `reach` lists each indexed operand with a cell of the other
  side within 255 bytes. `--check` compares with the tables of the document between `<!-- fw-interface:NAME begin
  … -->` and `… end -->` (every column but the last, which is hand-written and must not be empty); `--update`
  rewrites the tool's columns and keeps the last one by the row's first cell. The tables are in "Power-on and the
  mask ROM's fixed interface" below.
  `routines` also takes as an entry the routine the RESET vector's code reaches by plain jumps
  (`reset_entry` → the slot L:2000 → `power_on`: "L:2000 (slot of vector 00)"), lists a slot (three bytes of `br`
  that a vector points at) without asking for a header, and takes **a block with a header of its own** (`; NAME
  (VIEW:ADDR)` above the label NAME) as a routine although nothing calls it: `main_loop`, entered by a jump and
  never left, and `engine_init`, which the call target B6:8000 jumps to; the jumps into such a block are its call
  sites and must be in its Callers. Under each routine it prints what the coverage runs measured: calls, stack own
  / with interrupts, average and longest time (`build/fw-cov/*.calls`). The trace itself (90 s) is kept in
  `build/fw-src/trace.pickle` under a key made of the tracer, the images, the entries and the signature file
  (`FW_NO_TRACE_CACHE=1`: trace anew).
  `fwsrc.py ram [--check DOC | --update DOC] [--src DIR]` (`make check-fw-ram`, `make fw-ram-update`;
  `model/tools/fwram.py`): the RAM map [firmware-ram.md](firmware-ram.md). Every address symbol of `d550.inc` with
  the routines whose operands write / read it or take its address (as `interface` classes them), what the
  coverage runs' `.wsum` files show beyond that (accesses through pointers), the work ranges that hold the
  sites (the source's `sessions.map`: `VIEW:LO-HI NAME [done]`, a range with the name of its work step), and the symbol's comment in `d550.inc`. `--check`:
  the document's table must be the tool's, and a symbol with a site in a range marked done must have a comment.
  **A symbol has a size:** a comment in `d550.inc` that begins with `{N}` (bytes, decimal); a
  described symbol without the field is one byte, an undescribed one has no size yet. An access of the runs
  belongs to the innermost symbol whose extent holds it; behind a symbol without a size it is counted there and
  the row says "(no size …)"; behind the end of a sized symbol it belongs to no symbol and is listed above the
  tables. Extents that cross are an error. The routine of an instruction is the one `routines` gives it (one
  function, `fwsrc.reach_owner`: the nearest entry in front that reaches it).
  `fwsrc.py scan [--src DIR]` (`make fw-scan`): every block "data, not
  yet read" of all files is searched for (B) byte runs that disassemble, from any offset, through at least three
  instructions to a `RET` / `RETI` / `BR` inside the block, with every `!addr16` / `$addr` target an instruction
  of the traced code, a place in the run or RAM / I/O, and (A) two or more words within 16 bytes that are labels
  of the source. Not reported: a run of which seven bytes in ten are printable (a text; 56H, `RET`, is the letter
  V), and a run that needs a mnemonic, a register or an SFR the traced code uses nowhere (`CALLT`, PWM0, an
  unnamed address in FF00–FFFF: tables are full of those). (C) a block that an unconditional
  `BR` directly in front skips exactly and whose bytes disassemble exactly to its end, with traced code behind
  it: a second entry that nothing uses (L:2EBA, one instruction: rule B wants three and an end inside the block). It is a search, exit status 0; its test: L:408D found
  in a copy where the twelve bytes are `db` again.
  `fwsrc.py docs [DOC …]` (`make check-fw-docs`): every `VIEW:ADDR` of the living documents against
  the listing, with the rule of the comment check, except that an address inside a `db` / `dw` statement is good
  (a table entry, a byte of a fill block). Living = every `docs/*.md` but the working briefs (written before the work); inside a document a section whose
  heading carries a date (a work step's record, a status paragraph's title) is a record of that day and is skipped. So the rule, not a list,
  decides what is history.
  `make check-fw-tools` runs `model/tools/fwtooltest.py` for the three: a removed row and a changed writer in a
  copy of the RAM map, a description removed from a copy of `d550.inc`, an address inside an instruction in a
  copy of this document, and the scan's L:408D; also the size field of `rx_ring` taken out and
  made too large, and L:2EBA as bytes again for the scan's rule C.
  `fwsrc.py names [DOC …] [--src DIR]` (`make check-fw-names`): every name of `names.map` is defined and its old
  name is gone; every symbol of the generated form (`L_xxxx`, `W_xxxx`, …) quoted in a comment of the source, in
  this document or in `firmware-findings.md` is defined. A document names a renamed thing by its new name or by
  its address (`L:045E`); the working logs are not checked.
  `make check-fw-tools`: rename and the shift test on a copy (`build/fw-tooltest`): a label of `shift.cfg`, an index
  base and a label used with an offset get lower-case names; the copy must assemble to the images and two shifted
  places must run equal (runs boot and play; about a minute). Then, on a second copy (`build/fw-tooltest2`), one
  planted fault each for the address check, the runs check (three kinds) and the interface check: each must fail
  with its message.
  `fwsrc.py stats …` (`make fw-stats`): bytes per class and region, the evidence of each class, code bytes per entry,
  the open list; a last table "the hand-kept source by class" from the hand-kept source and the listing
  (instructions, instructions nothing reaches, tables and data explained, fill, data not yet read: what the
  sessions have explained; the tables above it are the trace's own classes). `fwsrc.py callgraph … [--cut 2000-27FF,B4:AA00-B0F8,…]` (`make fw-callgraph`): `build/fw-src/callgraph.txt`
  (per subroutine: bytes, executed bytes, run signature, callers, callees, what it touches) and a table per 512-byte block
  or per given range.

- `model/tools/la32who.py` (`make fw-la32who FW_SCRIPT=… FW_FROM=… FW_TO=… [FW_WHO_OPT="--pitch --partial 0"]`): which
  instruction wrote each LA32 word of an emulator run. `la32who.py SCRIPT --from T0 --to T1 [--seconds N] [--partial P
  …] [--pitch] [--smooth] [--keep DIR]`: runs `d550emu` with the MIDI script, `--la32-log` with `--la32-log-pc`, and
  `--trace` (through a FIFO: no disk), and lists the words of the window with their meaning (`la32log.py`'s decoder),
  `VIEW:ADDR` and the instruction, and every status byte read. PITCH and SMOOTH words only on request (they are
  rewritten all the time). **The writer's address and the status reads come from the emulator's log** (its fourth
  column); the trace adds the instruction's text and the registers for `--watch`. Log and trace
  are joined by sequence and checked at every byte: each store to E000–E7FF found in the trace must have the
  address and the register offset of the log's next line, and none may be left over; the tool stops otherwise. A
  store through `[saddrp]` (no address in its trace line) is an LA32 store exactly if the log names its instruction;
  before the log had the column it was guessed by its place in the handler. Scripts that are not coverage runs live in `fw/cov/extra/`: `note.txt` (one note of
  patch 1-1, the default of the make target), `keyfollow.txt` (the evidence of findings B1 / B2), and
  `pitchmod.txt` (one note with pitch envelope and vibrato: the note followed in "While a note sounds"),
  `lfomodes.txt` (key mode Whole, sync KEY, SAW / SQU, portamento in 18 s: the paths of L:0FF8–1948 that only the
  coverage run `envelopes` takes; run it with `d550emu --cover`, its head says how), `penvrace.txt` (findings B3 by counting notes) and
  `penvsync.txt` with `penvsync.py` (B3 hit on purpose: notes at chosen times after the timer 1 tick, read from a memory watch of `penv_state`); each says in
  its first lines how to run it. About 25 s per run.
  A RAM cell or a ROM table is watched with the memory watch, `--watch LO[-HI][:r|w]` with `--watch-log` /
  `--watch-sum` (every data access of the CPU, reads too, with the instruction: "Memory watch" under "Emulator"
  below; `model/emu/d550.cpp`, the option `--watch`). An older register watch `--watch ADDR[:REG=HEX]` is gone
  from the emulator.

- `model/tools/fwcov.py` with `fw/cov/` (`make fw-cov`, `make check-fw-cov`, `make fw-entries`): the coverage runs.
  - `fw/cov/runs.txt`: one run per line, `NAME SECONDS [emulator options]`; `fw/cov/NAME.txt` is its MIDI script
    (`--midi-in`), `fw/cov/NAME.keys` its key script (`--keys`), `fw/cov/NAME.nvram` a tone RAM image and `fw/cov/NAME.card` a memory card: lines `OFFSET hex bytes` over a fill of FF (T1:BF00, the settings, is offset 7F00), `factory` (the factory bank in the memory's layout), `header` (the card's 32 header bytes), `fill XX`; `fwcov.py run` writes them to `build/fw-cov/NAME.nv` / `NAME.crd`, and **the run names the file in its options of `runs.txt`** (`--nvram-in build/fw-cov/NAME.nv`, `--card build/fw-cov/NAME.crd`): the emulator only reads it, so the shift test runs the same thing. `fw/cov/mkscripts.py` writes the scripts (stored; rerun
    only to change them). The patches come from the factory bank PN-D50-00 as a SysEx file at run time (your own copy, the Makefile's
    input `N_SYX`; not in git); `fwcov.py run`
    also writes `build/fw-cov/bank-dat.syx` (the bank as DAT messages with an EOD, for the handshake bulk load).
    42 runs (uikeys, every place of the key matrix on the play page, with `fw/cov/uikeys.chk`, the
    presses `make check-fw-keys` looks at; uitest, the test mode's LCD test, panel test, card item and memory test;
    uiedit, every edit page with value keys on each field, held keys, the name pages, Tone Copy, the balances, the
    edit programs, the write pages; fxparam, every effect parameter in several key modes, with `fw/cov/fxparam.chk`,
    the times at which `make check-fw-fxparam` compares the work areas with `model/tools/fxparam.py`): boot, battery, play, pchange, params, envelopes (patch 1-1 with the parameters the
    factory notes leave untried: negative ranges, end levels, key follows 1–4, bender NOM, LFO (−), P-ENV velocity
    range 1, LFO SAW / SQU / RND, sync KEY, full controllers, key mode Whole, portamento), overflow (2 s of
    notes at the full rate of the line, the receive ring overflows: "MIDI Communication Error"), chase (the key CASE with key mode Dual, notes through the chase queue, after bend range − 12 / + 12 with pressure and bender at full), panel, edit (Copy with a partial as source, Copy with a pair that does not fit, a partial's Init twice, Compare on / off, Shift + Edit, a parameter received while its page is open), bulkdump, bulkload (handshake), bulkload1 (one way), card,
    test-edit / -exit / -enter / -write (Write held: the L.A. chip test in view `E`), channels (the channel and mode messages play leaves out: other channels, 62H / 63H, RPC 0 / 1, every mode message in every state, mono mode with a bender per voice, key mode Separate, exclusive messages that are not taken), control (settings from `control.nvram`: basic channel 10, Control G.CH, the Chase and Tone Balance controllers), rxerror (an overrun during the init, framing errors), bulkerr (six faulty answers on the Bulk Load page, each ending in RJC and "MIDI Communication Error"); separate (key mode Separate with the second channel 3: every message of `sep_byte`; exclusive bodies outside a transfer: limits, 256 / 257 bytes, the end of the temporary area, patch memory write, requests, the reverb work area on the page C4H), sepoff (the second channel with the six function switches off, `sepoff.nvram`), bulkdump1 (Bulk Dump one way, and one ended by Exit), bulkhs (the handshake transfers with RQD / WSD / ERR / RJC / EOD from the other side, and Exit), bulk1err (the one way load with faulty data sets), pdump (Exclusive = P-Dump, `pdump.nvram`), exoff (Exclusive = Off, `exoff.nvram`: what each transfer does then); and, each with an emulator option that makes an effect chip fail: fxrev (the reverb port answers the configuration word "again" 256 times, the test mode's keys: "Reverb Error !!"), fxagain (one program word answered "again"), fxcho (the chorus chip busy for 256 reads of F007 four times, the test mode's keys: "Chorus Error !!").
  - **`make check-fw-keys`** (`model/tools/keycheck.py`): the key matrix table of "The key matrix" as a
    checked statement: every row's code, name (the image's L:6AF5) and handler (L:6B95) against the image; the names
    against what the test mode's panel test showed in the run uitest; the handler against the routine a press
    reached first in the run uikeys (`--mark` on every handler, `--mark-log`); `--selftest`: the check must fail on
    two planted faults. Two emulator runs, several minutes.
  - **`make check-fw-fxparam`** (20 s): the effect parameters as a checked statement.
    `model/tools/fxparam.py words EPROM WATCHLOG [CHECKPOINTS]` makes, from the parameter bytes an emulator run
    left in the temporary area, every word the parameter code stores (what bank 4's B4:B0F9–BABA and L:604C–66DD
    do, routine by routine, with the tables read from the image) and compares them with the work areas of the
    run, at the end or at each time of a check-point file; `selftest` requires the comparison to fail on each of
    seven formulas made wrong on purpose; `table` prints the three level tables and the chorus types' records.
    The target runs the script fxparam with the areas watched: 105 check points, 23 752 words.
  - `fwcov.py run [NAME …]` → `build/fw-cov/NAME.cov` (also `.lcd`, `.out` = MIDI out, `.log`;
    `.calls` = calls, stack and time per entry with the marks L:243D, L:2015, L:2018, and `.wsum` = every data
    access below FF00 counted per address and instruction; `.nvlog` = every write to the tone RAM and the
    card window with its time and instruction: "Emulator" below); all runs in parallel, about 12 minutes.
  - `fwcov.py check`: every executed address must be an instruction start of the source, every transfer the emulator
    recorded must be in the trace; prints executed / traced per view. Exit status 1 otherwise. An address executed in
    RAM counts as the ROM address it was copied from, if the trace has that copy.
  - `fwcov.py entries`: rewrites `fw/cov/d550-v102.entries` (kept in git, so `check-fw-src` needs no emulator run).

Code in D-550 v1.02 (`make fw-stats`, the run of 2026-11-23): 21.6 KiB in L (5.3 KiB of it in the mask ROM), 3.3 KiB in B4 (AA00–BABA), 0.65 KiB in B6 (8000–8338), 1.0 KiB in E (the chip test); 20.9 KiB of the 26.6 KiB were executed in the coverage runs. B4 8000–A9FF is data (tone tables, factory patches). `fw/cov/d550-v102.entries` is empty: the trace needs nothing from the emulator.

## Structure (D-550 v1.02)
- **0x2000: jump table**, 3-byte slots (`BR !x` or 0xFF): 2000 → 20D9 reset, **2006 → 0BAA LA32 interrupt**, 2009 → 26D5, 2015 → 26E1, 2018 → 27AA, 202A → 4B8E, 202D → 4B92, 2030 → 2757. One slot per vector of the mask ROM's table (vector at 0000 + 2k → slot 2000 + 3k; the slots' comments in `fw/ann/main.asm.ann` at `L_2000`); the other 11 slots are erased.
- **Reset (0x20D9, `power_on`):** every step with its time and every SFR value decoded is in "Power-on: the EPROM's
  half" below; the main loop (0x243D) and the handlers in "The main loop and the interrupts".
- **Low 8 KiB (0x0000–0x1FFF)** is the mask ROM's sound engine: the voice routines, `smooth_write` (L:0FF8, called at L:296A; L:1003 / 10AE / 1206 are its blocks per group) and the three tick routines, which the EPROM calls, and `la32_int` (L:0BAA), which the slot L:2006 reaches. So the D-550 depends on the internal ROM contents for core synth work. The mask ROM's side of the interface: "Power-on and the mask ROM's fixed interface" below.
  - The EPROM's low 8 KiB is identical in D-550 v1.01 and v1.02 (CRC `a00e91b5`) and differs in D-50 v2.22 (`be6a890a`; the same -022 mask: a chip test of the D-550's kind with the D-50's key loop, the mask's code copied at 07C0–1A2F).
  - **The real internal ROM is MAME's `d78312g-022_15179266.ic25`** (CRC `9564903f`). It is the same mask part (-022, Roland 15179266) on the same "D-50, D-550 MAIN BOARD"; MAME just lists the D-550 copy as `NO_DUMP`. It fits the D-550 v1.02 firmware:
    - Reset vector 0x0351: `MOV MM,#07H ; BR !2000H`, which enters the EPROM jump table (2000 → 20D9). The other vectors point at the 0x2003… slots, so the slot ↔ vector mapping comes straight from the vector table at 0x0000.
    - Every call from the main program into the low area hits real code there, e.g. 0x0357 `MOV A,!0C598H`, where the EPROM copy has an illegal opcode.
  - **The EPROM's low 8 KiB is the L.A. chip test** (and not otherwise used: /EA is high). It equals the mask ROM in 0x07BC–0x1A2F (LA32 driver: 0x0BAA, 0x1508, 0x1610, …: a dead copy) and differs in 2963 bytes elsewhere. Its own code: entry 0080, vectors through a RAM copy of the slots at 0040, four tests by key (D/A Adjustment, Muting, Exit!, Memory Card ID Display) and a fifth that no key reaches; "Exit" starts a program from a memory card if the card holds "D-50 Application" at 8010, else restarts the firmware at 2000. All of it, with the table of differences: "The EPROM's low 8 KiB: the L.A. chip test" below.
  - Analyse with the combined image (mask ROM + EPROM from 0x2000), as the CPU sees it.
- **Bank switching:** `AND P0,#1FH ; OR P0,#bank ; CALL 8xxx ; AND P0,#1FH`.
  - Bank 6 is `BR !81ACH` at 8000 (`engine_init`: clock, timer and RAM init) and **code from 8003**: `voice_loop`
    (B6:8003–80FE), which the voice update `voice_update` (L:287B) calls once per pass (`CALL !8003H` at 294B, with
    P0 = A0H set at 2881); it calls the mask ROM's `voice_start`, `voice_pitch_write` and `voice_release`.
    B6:80FF–81AB is unreached code (findings O8; it is what calls 0FBB). Bank 4's code is AA00–BABA.
  - Fixed-area code at 6000–67FF runs with bank 4 selected (2800: `OR P0,#20H ; CALL !6277H`) and calls it directly.
  - `patch_bank_select` (L:280D) saves the bank bits in `bank_saved` and selects the high half of the memory the
    loaded patch came from (T1 for the internal memory, C3 for the card); `bank_restore` (L:2832) restores them.
- **Key at power-on** (with PATCH BANK 2 and PATCH NUMBER 6 held; "The service modes at power-on" below): the init
  code reads scan line 4 and goes through the keyed table 2192: Exit → 21C4, Edit → 219C,
  Write → 21A5, Enter → 21B6. **21A5** is `DI ; CLR1 P0.4 ; CLR1 PM0.4 ; 4 × MULU ; BR !0080H`: **P0.4 (CPU pin 5) and /EA
  (pin 51) are one net with R40 to +5 V** (schematic [S]), so
  this drives /EA low and the branch enters the EPROM's own 0080: the service notes' "L.A. Chip Test Mode".
- **Battery check, bend words, display pages, Copy / Init** (L:2E08–3207): the section of that name below.
- **Text:** two primitives, `shadow_text` L:3FBE (HL, length (FE3C), position (FE3D), into the shadow C340) and
  `lcd_send` L:2635 (HL, R2 bytes to the LCD buffer F840); wrappers `line2_show` L:2EB5 (40 characters into line 2
  and one turn of the LCD service), `text_record` L:3FB4 (record: position, length, text; its table 7880 is empty in
  v1.02), `message_show` L:25B5 (message pair from the pointers FEA0 / FEA2). The mask ROM's 1C00–1F1F holds 20 message
  lines. `build/fw-src/report.txt`, "Text".
- **P0.0** is tested in several places (e.g. 0x297A): the output latch is read back as the flag "the chase function is
  on" (`tick_chase` L:276F, L:2CAD), and the pin drives one of the three LEDs. P0.2 is the output the code treats as
  the MIDI LED (`midi_led_off` L:2793) [F]; which lamp of the unit it lights is `[O: board]` in the source, the
  schematic draws Q7 "MIDI" ([S]: `system.md` 3.2).

## Power-on and the mask ROM's fixed interface

The source (`fw/ann/irom.asm.ann`, `fw/ann/main.asm.ann`) holds every statement of this section at the place named, with its
evidence; names are the source's, `L:xxxx` the address in the original image.

**Power-on, the mask ROM's part:** six bytes, `reset_entry` (L:0351; its header): `MOV MM,#07H ; BR !2000H` into
the EPROM's first slot and `power_on`. The mask ROM has no power-on test and no other power-on code (0270, 0325,
0402, 0467 are routines of the EPROM's own low 8 KiB, the chip test).

**Power-on: the EPROM's half** (written from the commented source: `power_on` L:20D9 and the routines
it calls in `fw/ann/main.asm.ann`, `engine_init` B6:81AC in `fw/ann/bank6.asm.ann`). The times are the cycle mode's, from reset [E: run
boot, `--mark` on every site of the table, the run of 2026-12-06, with the emulator aligned with the clone
(INT2's release and the CPU's noise remover make each of the reverb program's words
about 4 µs longer, everything from `engine_init` on 0.53 ms later than without them); a fast-mode run before that
alignment had them about 6 % shorter, the first pass at 312.1 ms]; every SFR value is decoded from the NEC manual, the figure and its
PDF page (printed page) in brackets. Reset leaves PSW = 0000H (interrupts off, register bank 0), SP and the port latches undefined, all ports
inputs, every interrupt masked at level 7, MM = 30H, RFM = 10H, STBC = 2xH: no external bus, refresh pulses on,
fCLK = 12 MHz / 8 = 1.5 MHz [Table 3-3, PDF 72–76; Table 7-1, PDF 222 (7-2)].

| Time | Site | Write | What it sets |
|---|---|---|---|
| 0 | L:0351 `reset_entry` (mask ROM) | MM = 07H | address / data bus on P4 and P5 for 56 K of external memory, no wait cycle [Figure 4-6, PDF 87 (4-8)]; then `BR !2000H` → slot → `power_on` |
| 22 µs | L:20D9 `power_on` | SP = DFFFH | the stack: down from DFFEH ([firmware-ram.md](firmware-ram.md)) |
| 35 µs | L:20DD | MM = 07H | the same value again; needed on no path that reaches it (also not after the chip test's return, which never writes MM) [F]; why [O: why] |
| 48 µs | L:20E0 | RFM = 00H | refresh pulses off [Figure 8-8, PDF 238 (8-14)]; the board has no pseudo-static RAM |
| 92 µs | L:2235 `serial_init` | SCM = 49H, SCC = 00H, BRG = 0CH | asynchronous, 8 bits, no parity, 1 stop bit, receiver on, transmitter off [Figure 4-47, PDF 151 (4-72)]; fCLK / 2 into the baud rate generator [Figure 4-49, PDF 153]; 1 500 000 / (4 × 12) = 31 250 baud [PDF 154 (4-75)] |
| 124 µs | L:223E | SEIC, SRIC, STIC = 00H | the three serial interrupts unmasked; level 0 for the group, set by SEIC [Figure 5-4, PDF 190 (5-9)] |
| 184 µs | L:2248 `timers_init` | MD0 = 0074H, TMC0 = C0H, TMIC0 = 07H | timer 0: interval timer on fCLK / 128, started: (74H + 1) × 128 / 1.5 MHz = 9.984 ms [Figure 4-38, PDF 131 (4-52)]; unmasked, level 7 for the timer group |
| 225 µs | L:2252 | UDCC1 = 81H, CRC = 00H, CUIM = 00H, CRIC11 = 47H, CR11 = 0D40H | counter 1 counts fCLK / 3 up to CR11 and starts again [Figure 4-13, PDF 100 (4-21)]; its interrupt masked. Nothing reads it (findings O18) |
| 313 µs | L:2263 `ports_init` | INTM = 00H, EXIC1 = 07H, EXIC2 = 07H | external interrupts on the falling edge [Figure 4-65, PDF 179 (4-100)]; INTE1 (gate array) and INTE2 unmasked. **Their level is EXIC0's** (the 07H cannot set one): 7 until 192.8 ms, then 6 |
| 345 µs | L:226C | P0 = 00H, PM0 = 10H, PM1 = 60H, P0 = 08H | latch before mode. P0.7–5 outputs = bank 0; P0.4 input (the /EA net, held high by R40); P0.3 output = 1 (effect port line); P0.2–0 outputs = 0 (the LEDs, read back as flags: P0.0 chase on, P0.2 the MIDI LED). P1.5 / P1.6 inputs, the rest of P1 outputs with undefined latches (P1.3 / P1.4 → IC21a, used by the chip test only) [Figure 4-5, PDF 86 (4-7)] |
| 387 µs | L:2278 | PM2 = CFH, PMC2 = FFH, PMC3 = 0FH, PM3 = 40H | P2.4 = TxD, P2.5 = RxD, P2.6 = /SCK, P2.7 = /CTS [Figure 4-7, PDF 88 (4-9)] (P2.0–2.3 are NMI, INTE0, INTE1, INTE2 always); P3.4–3.7 port pins, P3.6 input [Figure 4-8, PDF 89 (4-10)] |
| 437 µs | L:2230 `sfr_init` | STBC = 20H | fCLK stays 12 MHz / 8 [Figure 6-1, PDF 211 (6-2)] (the reset value; a restart from the chip test arrives with 00H) |
| 0.46–64.3 ms | L:20E6 | | `delay_120`: a counted loop, 64 ms at this clock; what it waits for [O: why] |
| 64.3–73.5 ms | L:20E9 `ram_init`, L:20EC | | FE00–FE6E = 00H; `key_state` = FFH × 8; the voice tables (`midi_keys` … with bit 7, `free_list` = 1 … 16, `voice_velocity` = 0); `rx_ring` = FFH × 512; D316–D327, C600–C7FF, C3DA–C3F9 = 00H; then single cells: the voice masks, both rings' indexes = 0, `protect_on` = 1, `compare_buf` = FFH |
| 73.5–192.8 ms | L:21FC `devices_init` → L:27F3 `reverb_init_call` | | bank 4, `reverb_init` (B4:ADD5): the reverb chip's work area, its configuration word with P0.3 (INCK) low, its 127 program words; still at 1.5 MHz; interrupts off up to the configuration word, on from B4:AE90 (`reverb_update`, 87.7 ms) while the program goes out. Write by write: "The effect chips", "Power-on of the two chips". Result → `reverb_error` |
| 192.78 ms | B6:81AC `engine_init` (through L:27CF, B6:8000) | STBC = 00H | **fCLK = 12 MHz / 2 = 6 MHz**; six `NOP` |
| 192.79 ms | B6:81B6 | BRG = 30H, EXIC0 = 46H, MD0 = 01D3H, CR11 = 4E20H | 6 000 000 / (4 × 48) = 31 250 baud again; the LA32's interrupt masked at **level 6, and with it INTE1 and INTE2**; the tick again 9.984 ms: (1D3H + 1) × 128 / 6 MHz |
| 192.81 ms | B6:81C4 | TMC1.7 = 0, TM1 = MD1 = 2800H, CRC.0 = 1, UDCC0.7 = 1, TMC1.7 = 1, TMIC1 = 00H | **timer 1**: fCLK / 6, (2800H + 1) × 1 µs = 10.241 ms [Figure 4-39, PDF 132 (4-53)], unmasked (level 7 with timer 0); counter 0 started, CR00 to capture mode: unused (O18) |
| 192.8–200.7 ms | B6:81DD | | CB00–CFFF = 00H; **the LA32**: control registers 1C2 = 00H, 1C1 = E1H, 1C0 = 55H, 1C3 = 60H; per partial both ramps "up to 0, fastest" (arrived at once), WAVE = A000H, PITCH = 9064H, CTRL = 0010H / 0017H (even / odd), a delay, both ramps = hold; SMOOTH targets 8000H / A000H / F3FFH per group. Then the engine's RAM: table pointers, `penv_state` = 05H, `ramp0_seg` = `ramp2_seg` = 6, the CTRL copies = 0100H, CD74–CDA3 = FFH, the "in force" cells = 00H |
| 200.69 ms | B6:830D | EXIC0.7 = 0, EXIC0.6 = 0, CRIC00.7 = 0 | the LA32's request dropped and its interrupt unmasked. Result (P2.1 low = FFH) → `syn_chip_error` |
| 200.80 ms | L:27E4 | `EI` | interrupts on again (they were on during the reverb program, off since `engine_init_call`'s `DI`), now with the LA32 and timer 1 unmasked; `DI` again at L:2211 (210.83 ms) |
| 200.9–210.8 ms | L:220A → L:27E6 `chorus_init_call` | | bank 4, `chorus_init` (B4:AF35): the chorus chip's work area and its 84 registers (the same list). Result → `chorus_error` |
| 210.8–252.9 ms | L:20F2 `lcd_init` | | the LCD: 38H, 38H, 38H, 38H, 08H, 01H, 06H, two glyphs, 0CH, with counted waits |
| 252.9–284.1 ms | L:20F5, L:20FD `settings_load` | | the banner as the pending message; the 19 system settings from the tone RAM (T1:BF00), checked against their limits; if they fail (or the records at T1:BF40): the defaults and "Check Internal Battery" |
| 284.1–327.4 ms | L:2100 `patch_restore` | | the patch last selected (settings byte 16): battery check (A/D), load into the temporary area, the play page into the display's shadow |
| 327.4–327.9 ms | L:2103 | | `midi_init` (L:59FA): controller and MIDI state |
| 327.9–328.6 ms | L:2106 `power_on_keys` | | the service modes (below) |
| 328.65 ms | L:2109 | `EI` | interrupts on for good |
| 328.6–334.0 ms | L:210A `message_show` | | the pending message (the banner, or what a step above left) on the LCD, for 2 s |
| 334.05 ms | L:2110 → L:243D | | `main_loop`, first pass |

Three things to note: (1) the init runs **at 1.5 MHz up to `engine_init`** (192.8 ms), including the reverb chip's
set-up. (2) **INTE1 and INTE2 are at the LA32's level 6**,
not 7. (3) The count unit is started and never used, and `MM`, `STBC = 20H`, `CRC`, `CUIM`, `INTM`, `PMC3` are
written with the values a reset leaves; a restart from the chip test's exit (L:2000 without a reset) finds STBC =
00H and CRC.0 = 1 from `engine_init`, and there the writes change them [F].

**MIDI during the init, and the first note** [F; E: scratch runs of 2026-12-06, the default memory, one note-on
each; the times from `engine_init` on measured before the alignment of the same day and moved by its 0.53 ms (the
sequence before it is unchanged)]. Interrupts are off from reset to B4:AE90 (87.7 ms), on while the reverb program goes out at 1.5 MHz (to 192.8
ms), off in `engine_init` (192.8–200.8 ms), on during the chorus set-up (200.8–210.8 ms), off from L:2211 to L:2109
(210.8–328.6 ms) and on for good from 328.6 ms. The receiver is on from 92 µs and holds one byte: a second byte
while interrupts are off is an overrun, and at 1.5 MHz `tick_int` alone keeps them off for 0.5 ms (row R5), longer
than a frame. At the next `EI` the overrun gives the mark FEH, and the main loop's first pass answers it with
`midi_reset` (no message): **a message sent before 328.6 ms is lost, in part or whole** [E: a note-on at 250 ms: two
overruns, `midi_reset` at 334.2 ms, no voice; at 150 ms: one overrun, the same]. Bytes that arrive after 328.6 ms
wait in the ring for the first pass (334.0 ms), whose `voice_update` starts the note: **`voice_start` at 375.2 ms**
for a note-on at 329.0 ms. That first pass is 51 ms long because `effects_update` sets the restored patch up:
`structure_setup` (B4:AA00 at 335.1 ms; skipped only for a patch in Whole with structure 1, which `engine_init`'s
00H already count as set up) and every effect word that differs from the power-on images. The chorus chip plays its
power-on image until 367–410 ms ("The work areas").

**The service modes at power-on** (`power_on_keys`, L:2163). After four key scans, with PATCH BANK 2 and PATCH
NUMBER 6 held (key codes 01H and 0DH; the firmware's own table of key names at L:6AF5 has "BNK2", "NMB6", and
"EXIT", "EDIT", "WRIT", "ENTR" for the four keys of scan line 4), exactly one more key selects:

| Key | Handler | What happens | Run [E] | Roland's service notes (p. 10 / 11) [S] |
|---|---|---|---|---|
| Exit | `test_mode_enter` L:21C4 | patch 0, the test menu "D-550 Test Mode. Select Type … Memory Panel Card" (page FAH); if `devices_init` kept an error: "Reverb Error !!", "Syn Chip Err !!" or "Chorus Error !!" first | test-exit | "TEST MODE": the English text has **EDIT**, the Japanese text **EXIT**; the error lines for IC9 and IC8 as here |
| Edit | `show_version` L:219C | "D-550 Ver 1.02" / "Thanks to Eric & Adrian. 20G7 D.000/1.0" for 2 s, then normal operation | test-edit | "IDENTIFYING ROM VERSION NUMBER": PATCH BANK **6**, PATCH NUMBER 6 and **EXIT** |
| Write | `chip_test_enter` L:21A5 | `DI`, P0.4 low and output: /EA low, jump to the EPROM's own 0080H: the "L.A. Chip Test Mode" | test-write | as here |
| Enter | `settings_factory` L:21B6 | the system settings and the records at T1:BF40 back to the EPROM's defaults, "Complete ." | test-enter | "RECOVERING TONE RAM DATA", step 2: as here |

The two lines that differ are a matter of the notes, not of the code [F: the key codes and the name table]: for
the test mode the Japanese column agrees with the code; for the version display the notes name two other keys
than v1.02 reads. **v1.01 reads the same keys** (`power_on_keys` and its table are in no change block of
[firmware-versions.md](firmware-versions.md) [F: `make check-fw-versions`]), so the notes' PATCH BANK 6 / EXIT
fits neither dumped version; v1.00, which the notes name once ("with ROM Ver. 1.00 the display automatically shows
a test title", the chip test, PDF 10), is not dumped [O: image].

**The CPU's tables:** the comments at `L_0000`, `L_0040` (`fw/ann/irom.asm.ann`) and at the slots `L_2000` … (`fw/ann/main.asm.ann`).
All 19 vectors except RESET point at 3-byte slots of the EPROM, 2000 + 3k; seven are used (INTE0 → `la32_int`,
INTE1 → `ga_int`, TMF0 → `tick_int`, TMF1 → `timer1_int`, SEF / SRF / STF → `rx_error_int` / `rx_int` /
`tx_int`), the rest erased. **INTE2 is unmasked by the init although its slot is erased** (findings O21). The
CALLT table holds no address; the firmware has no `CALLT`.

**What the range is:** the sound engine, routine by routine in the headers of `fw/ann/irom.asm.ann`. The routines the EPROM
calls for a voice (a voice = two LA32 partials playing one tone; voices 0–15) are `tone_values_derive` (L:0357,
once per pass of `voice_update`), `partial_ctrl_set` (L:045E, also from bank 4's patch set-up), `voice_pitch_write`
(L:04F1), `voice_start` (L:0545, continuing at L:1949), `voice_release` (L:077D) and `partial_wave_word` (L:07B6);
the envelopes, the interrupt handler and the pitch are "A note: start, envelopes, interrupt, release"; what moves
while a note sounds (L:0FF8–1948) the section after it; the formulas "Tone parameter → LA32 word". Behind the code
(from `L_1A26`) the mask ROM holds nothing the engine needs: rows of 00 and FF that nothing reads, 20 message lines
of which the EPROM prints 13 (and a line of 40 bytes FF), fill, and two jump stubs nothing reaches.

**The fixed interface: the complete list**. The mask ROM cannot be changed, so each line is a constraint
on any EPROM that is to run on the real chip. "EPROM" is the source files `main`, `bank4`, `bank6`; the EPROM's own low
8 KiB (the chip test) runs with /EA low, without the mask ROM, and is not part of it.

*How the list is made and kept.* `make check-fw-interface` (`fwsrc.py interface --check docs/firmware.md`) builds
the seven tables below from the hand-kept source and compares them with this section: every row and every column
but the last must be equal, and the last column, written by hand, must not be empty; a difference in either
direction is an error. ROM addresses are taken twice, by symbol from the source (an operand of one side that is a
label of the other) and by number from the trace (call and jump targets, direct and index operands, the immediates
`find_addresses` decides are addresses, the vector words); the two sets must be equal for all code the trace
reaches. RAM cells and SFRs are the symbols of `d550.inc` / `reg78310.inc` in the operands of each side, with W =
written, R = read, RW = both, A = the address is taken (`#symbol`: what happens through the pointer is not
classed). A site with a star lies in code that nothing reaches. `fwsrc.py interface --update docs/firmware.md`
rewrites the tool's columns and keeps the hand-written ones.

*What the check cannot see:* an access through a pointer (the temporary area is reached through DE / HL: the row
says "A" and the offsets are the `PP_` / `CP_` / `PT_` constants); a cell reached by an index from a neighbouring
symbol, unless the symbol is defined as that array's base ± n in `d550.inc` (the EPROM's `W_CCFF[B]`, B = 16 … 1,
is `voice_busy`: such symbols are written `voice_busy-1` there and counted with the array) or the table "Indexed
operands" shows it; the registers and flags at an entry (in each routine's header: In / Out / Changes). Stack and time are measured, not checked (5 below).

**1. EPROM addresses the mask ROM names.** Fixed for the EPROM; `fixed` in the top file (`fw/ann/d550.asm.ann`) stops the assembly if one
moves (`-D FREE_IROM` drops that for emulator-only builds).

<!-- fw-interface:mask-names-eprom begin (model/tools/fwsrc.py interface; the last column is written by hand) -->
| EPROM address | As | Sites in the mask ROM | What an EPROM change must respect |
|---|---|---|---|
| `L_2000` (L:2000) | jump | L:0354 | reset: the mask ROM sets MM = 07H and jumps here; a jump to the init (L:20D9). An erased slot must never be entered: FF is `CALLT [7EH]` through the word FFFF |
| `L_2003` (L:2003) | table word | L:0002 | slot of NMI: erased; the pin has a pull-up and no source |
| `L_2006` (L:2006) | table word | L:0004 | slot of INTE0, the LA32: must be `br !la32_int` (L:0BAA) or a handler that does its job |
| `L_2009` (L:2009) | table word | L:0006 | slot of INTE1 (gate array): the EPROM's handler L:26D5 |
| `L_200C` (L:200C) | table word | L:0008 | slot of INTE2: erased although the init unmasks it (findings O21) |
| `L_200F` (L:200F) | table word | L:000A | slot of watchdog: erased; it is never started |
| `L_2012` (L:2012) | table word | L:000C | slot of time base counter: erased; masked |
| `L_2015` (L:2015) | table word | L:000E | slot of timer 0: the EPROM's 10 ms tick L:26E1 |
| `L_2018` (L:2018) | table word | L:0010 | slot of timer 1: the EPROM's handler L:27AA, which must call the three tick routines (table 2) |
| `L_201B` (L:201B) | table word | L:0012 | slot of timer 2: erased; masked |
| `L_201E` (L:201E) | table word | L:001A | slot of CRF00: erased; masked |
| `L_2021` (L:2021) | table word | L:001C | slot of CRF01: erased; masked |
| `L_2024` (L:2024) | table word | L:001E | slot of CRF10: erased; masked |
| `L_2027` (L:2027) | table word | L:0020 | slot of CRF11: erased; masked |
| `L_202A` (L:202A) | table word | L:0022 | slot of serial reception error: the EPROM's L:4B8E (MIDI in) |
| `L_202D` (L:202D) | table word | L:0024 | slot of serial reception: the EPROM's L:4B92 (MIDI in) |
| `L_2030` (L:2030) | table word | L:0026 | slot of serial transmission: the EPROM's L:2757 (MIDI out) |
| `L_2033` (L:2033) | table word | L:0028 | slot of A/D converter: erased; masked (the converter is polled) |
| `L_2036` (L:2036) | table word | L:003E | slot of BRK: erased; the firmware has no `BRK` |
| `L_2049` (L:2049) | data read | L:0509, L:054F | 144 bytes: [16 × key mode + voice] → the voice's number within its tone, 0–7, or 8; read into `bend_index` by `voice_pitch_write` and `voice_start` |
| `pcm_length_tab` (B6:BF00) | data read | L:04B3 | bank 6, 128 bytes: per PCM wave number the length code for CTRL b15–12. Read through the window with the bank the caller selected (bank 6 at L:287E; bank 4 has nothing there: findings O7) |
| `pcm_start_tab` (B6:BF80) | data read | L:04C7 | bank 6, 128 bytes: per PCM wave number the start address for the WAVE word; as BF00 |
<!-- fw-interface:mask-names-eprom end -->

**2. Mask ROM addresses the EPROM names.** The EPROM must call these and no others: an address *inside* a mask ROM
routine is named only by code nothing reaches (fourth column; bank 6's unused routines, findings O8, and the unused
message setter L:408D).

<!-- fw-interface:eprom-names-mask begin (model/tools/fwsrc.py interface; the last column is written by hand) -->
| Mask ROM address | As | Sites in the EPROM | Named only by code nothing reaches | What an EPROM change must respect |
|---|---|---|---|---|
| `voice_partials` (L:00F1) | address (immediate) | B4:AA74, L:27D2 | - | 4 rows of 32 bytes, [2 × voice + i] → LA32 partial number; the EPROM adds 32 × row (ring modulation of the two tones) and keeps the pointer in `voice_partials_ptr`, from which it loads VP for the voice routines |
| `partial_voice` (L:0171) | address (immediate) | B4:AA84, L:27D5 | - | the inverse, row for row; the pointer to the row in force is `partial_voice_ptr`, read by `la32_int` |
| `structure_bits` (L:02E5) | data read | B4:AA55, B4:AA5B | - | 7 bytes [structure 0–6]: per partial bit 1 = PCM, bit 0 = ring modulation; bank 4 takes the ring bits of both tones from it |
| `pct_to_byte` (L:02EC) | data read | L:2888 | - | 101 bytes: 0–100 → 0–255; the EPROM reads it for the master tune |
| `tone_values_derive` (L:0357) | call | L:2898 | - | once per pass of the voice update, before `voice_loop`; register bank 0; reads the whole temporary area |
| `partial_ctrl_set` (L:045E) | call | B4:AAB4, B4:AABE, B4:AAE4, B4:AAEE | - | `cur_partial`, UF, DE as in its header; returns the CTRL low byte in R4; with bank 4 selected its two window tables read erased bytes (O7) |
| `voice_pitch_write` (L:04F1) | call | B6:8078 | - | `cur_voice`, UF, DE, VP; advances VP by 2; writes two PITCH words |
| `voice_start` (L:0545) | call | B6:8027 | - | as `voice_pitch_write`; waits for `voice_busy`[voice] = 0, which only `la32_int` clears: INTE0 must be enabled when it is called |
| `L_0592` (L:0592) | jump | - | B6:81A9 | inside `voice_start`: named only by bank 6's unused copy of its head (findings O8). Nothing to respect while that stays uncalled |
| `voice_release` (L:077D) | call | B6:80C5 | - | `cur_voice`, UF, DE, VP as above; for voices whose bit in release_mask is set |
| `tvf_env_release` (L:0ABF) | call | - | B6:8123 | called by the mask ROM itself; from the EPROM only by bank 6's unused copy of `voice_release` (O8) |
| `L_0B3E` (L:0B3E) | jump | - | B6:814A, B6:8155 | inside `tva_env_release`: named only by bank 6's unused code (O8) |
| `L_0B4C` (L:0B4C) | jump | - | B6:8152 | inside `tva_env_release`: named only by bank 6's unused code (O8) |
| `L_0B4E` (L:0B4E) | jump | - | B6:8143 | inside `tva_env_release`: named only by bank 6's unused code (O8) |
| `la32_int` (L:0BAA) | jump | L:2006 | - | the slot of INTE0 jumps here; it selects register bank 3 and ends in `RETI` |
| `voice_silence` (L:0FBB) | call | B4:AA17, L:2863 | B6:816D | R4 = the low byte of the ramp words, R5 = the target of the level ramps (the EPROM passes 00FFH); sets `voice_busy`[voice] = 0FH; the caller waits for 0 |
| `smooth_write` (L:0FF8) | call | L:296A | - | at the end of each pass of the voice update; writes the twelve SMOOTH words |
| `penv_tick` (L:127E) | call | L:27B0 | - | second call of the timer 1 handler; register bank 2, interrupts on |
| `lfo_tick` (L:1508) | call | L:27B3 | - | third call of the timer 1 handler; its four words `pmod_ctrl` / `pmod_lfo` need the EPROM's loop L:27B6–27CC behind it (findings O12) |
| `lfo1_key_sync_upper` (L:1610) | call | L:28F0, L:2915 | - | called from the voice update with timer 1 masked (`SET1 TMIC1.6` under `DI`); the routine unmasks it |
| `lfo1_key_sync_lower` (L:162C) | call | L:28F8, L:2948 | - | called from the voice update with timer 1 masked (`SET1 TMIC1.6` under `DI`); the routine unmasks it |
| `lfo_restart_lower` (L:1641) | call | L:28D7, L:2936 | - | called from the voice update with timer 1 masked (`SET1 TMIC1.6` under `DI`); the routine unmasks it |
| `lfo_restart_upper` (L:164C) | call | L:28CF, L:2924 | - | called from the voice update with timer 1 masked (`SET1 TMIC1.6` under `DI`); the routine unmasks it |
| `portamento_tick` (L:1866) | call | L:27AD | - | first call of the timer 1 handler; register bank 2, interrupts on |
| `L_1C00` (L:1C00) | address (immediate) | L:382C, L:53A9, L:53CB | - | the line "Sending", 40 characters |
| `L_1C28` (L:1C28) | address (immediate) | L:37FA, L:55E1, L:561C | - | the line "Loading", 40 characters |
| `L_1C50` (L:1C50) | address (immediate) | L:3716, L:3999 | - | the line "Writing", 40 characters |
| `L_1C78` (L:1C78) | address (immediate) | L:5395, L:55C9, L:5610 | - | the line "Waiting .", 40 characters |
| `L_1CA0` (L:1CA0) | address (immediate) | L:409D, L:40BD, L:40CD | L:4091 | the line "Cancel ...", 40 characters |
| `L_1D18` (L:1D18) | address (immediate) | - | L:408D | the line "Int Memory Protected": named only by the message setter L:408D, which nothing calls |
| `L_1D40` (L:1D40) | address (immediate) | L:4099 | - | the line "Card Memory Protected", 40 characters |
| `L_1D90` (L:1D90) | address (immediate) | L:4241 | - | the line "Set key mode WHOLE or DUAL", 40 characters |
| `L_1DB8` (L:1DB8) | address (immediate) | L:40E1 | - | the line "Check Internal Battery", 40 characters |
| `L_1DE0` (L:1DE0) | address (immediate) | L:2E86 | - | the line "Check Card's Battery", 40 characters |
| `L_1E08` (L:1E08) | address (immediate) | L:40C9 | - | the line "Data Mismatch", 40 characters |
| `L_1E80` (L:1E80) | address (immediate) | L:21D7 | - | the line "********** Reverb Error !! ***********", 40 characters |
| `L_1EA8` (L:1EA8) | address (immediate) | L:21E5 | - | the line "********** Syn Chip Err !! ***********", 40 characters |
| `L_1ED0` (L:1ED0) | address (immediate) | L:21F3 | - | the line "********** Chorus Error !! ***********", 40 characters |
| `L_1F20` (L:1F20) | address (immediate) | L:3F38, L:40ED, L:40F1 | - | 40 bytes FF, used as a message line (both lines at L:40ED); behind it the mask ROM's fill |
<!-- fw-interface:eprom-names-mask end -->

*Registers at the entries:* the last column of table 2 and each routine's In / Out / Changes in `fw/ann/irom.asm.ann`
(register bank 0 from `voice_update`'s `SEL RB0`; the tick routines in bank 2, `la32_int` in bank 3).

**3. RAM cells both sides name.**

<!-- fw-interface:cells begin (model/tools/fwsrc.py interface; the last column is written by hand) -->
| Cell | Address | Mask ROM | EPROM | What it is; what an EPROM change must respect |
|---|---|---|---|---|
| `panel_keys` | C310 | R: L:0568 | R: B6:817B*, L:5DEF, L:5ECF; A: L:2972, L:298C, L:29AC, L:29CA and 3 more (as `panel_keys_m1`) | [voice]: the key of the voice's note; written by the EPROM's voice assignment through pointers, read by `voice_start` |
| `voice_velocity` | C320 | R: L:0562, L:1458, L:1466 | W: L:2A61, L:2BDE; R: B6:8175*; A: L:22B5 | [voice]: the velocity; read by `voice_start` and `penv_note_setup` |
| `tmp_upper_p1` | C400 | A: L:0367, L:03E9, L:040C, L:04F3 and 4 more | A: B4:AAAC, B6:801A, B6:806B, B6:80B8 and 11 more | the temporary area C400–C5BF begins here: four partial blocks of 40H, two common blocks, the patch block (`PP_` / `CP_` / `PT_` offsets, Roland's MIDI implementation). The EPROM writes, the mask ROM reads on every pass and at every envelope segment: the layout is fixed |
| `tmp_upper_p2` | C440 | A: L:0383, L:03F4, L:1277 | A: B4:AABB | upper partial 2; as `tmp_upper_p1` |
| `tmp_upper_structure` | C48A | A: L:1280 | R: B4:AA36, B4:AA4D, L:3359, L:629C and 1 more | structure 0–6 of the upper tone; the mask ROM takes the address as the base of the P-ENV parameters behind it (`penv_tick`) |
| `tmp_lower_p1` | C4C0 | A: L:03AF, L:03FE, L:0456, L:06EB and 1 more | A: B4:AADF, L:2EE8, L:2EF5, L:2F83 and 2 more | lower partial 1; as `tmp_upper_p1` |
| `tmp_lower_p2` | C500 | A: L:03CB, L:0406 | A: B4:AAE9 | lower partial 2; as `tmp_upper_p1` |
| `tmp_lower_structure` | C54A | A: L:1294 | R: B4:AA47, L:3360, L:62BD | the same for the lower tone |
| `tmp_upper_key_shift` | C596 | R: L:0574*, L:194C | R: B6:8187* | patch block: key shift 0–48 of the upper tone; read by `voice_start` |
| `tmp_lower_key_shift` | C597 | R: L:057C*, L:1954 | R: B6:818F* | the same for the lower tone |
| `key_pitch_target` | CB00 | W: L:05A2; R: L:05C1, L:187E | W: B6:82DB, B6:82DF; A: B6:81E3 (as `W_CB10`) | [voice], word: the mask ROM's; the EPROM's init clears it, one byte off (findings O11) |
| `key_pitch` | CB20 | W: L:05C5, L:18D2; R: L:0F0A, L:188A | W: B6:82D3, B6:82D7 (as `W_CB30`) | [voice], word: the mask ROM's; cleared by the EPROM's init as `key_pitch_target` |
| `la32_ctrl_lo` | CB50 | W: L:070D; R: L:073D, L:0798, L:0C00, L:0C07 and 3 more | W: B4:AACB, B4:AAD6, B4:AB05, B4:AB10 and 2 more; R: B6:811A* (as `W_CB4E`, `W_CB4F`) | [2 × partial number]: copy of the CTRL word's low byte. Bank 4's patch set-up presets it (pan), `voice_start` writes it, `voice_release` and `la32_int` read it; the init stores 00 |
| `la32_ctrl_hi` | CB51 | W: L:0720; R: L:0793, L:0BF8 | R: B6:8115* | the high byte; the init stores 01 (as `W_CB4F`, counted with the low byte) |
| `penv_state` | CC30 | W: L:05D6, L:06CF, L:0773, L:0787 and 4 more; R: L:12A3 | W: B6:8109*, B6:82E9 (as `W_CC2F`) | [voice]: the pitch envelope's state; the EPROM's init stores 05H (two ticks to "stopped") |
| `ramp0_seg` | CC40 | W: L:099E*, L:0AA2, L:0B1A, L:0B9A and 4 more; R: L:0C23 | W: B6:82F3 (as `W_CC3F`) | [partial number]: segment number of the file 0 ramp; the init stores 6 = at rest |
| `ramp2_seg` | CC60 | W: L:0A8F, L:0B87, L:0FEA | W: B6:82F7 (as `W_CC5F`) | the same for file 2 |
| `voice_busy` | CD00 | W: L:0FC4; RW: L:0C7A; R: L:06C2 | W: B6:82E3; R: B4:AA24, L:2870 (as `W_CCFF`) | [voice]: ramps still running down after `voice_silence`; the EPROM waits for 0 on all 16 voices before a patch set-up |
| `pmod_ctrl_h` | CD49 | R: L:0E46 | A: L:27B8 | the EPROM's timer 1 handler walks the four words CD48–CD4F from here and adds 1 to each negative one (the mask ROM negates by ones' complement: findings O12) |
| `structure_upper_now` | CD74 | R: L:0477 | W: B4:AA3A, B6:8327, L:62A8; R: L:62A2; A: B6:831E | the structure in force for the upper voices: written by bank 4's patch set-up, read by `partial_ctrl_set` |
| `structure_lower_now` | CD84 | R: L:0471 | W: B4:AA51, B6:832B; R: L:62C3 | the same for the lower voices |
| `key_mode_now` | CD94 | R: L:0501, L:0547, L:0C53, L:0FF8 and 1 more | W: B4:AA32, B6:832F, L:6284; R: B4:AA3F, B4:AAF3, B4:B488, B4:B48F and 9 more; A: L:64E8 | the key mode in force: the mask ROM reads it to let all 16 voices play the upper tone in Whole / Whole-S |
| `partial_voice_ptr` | CDA6 | R: L:0C2D | W: B4:AA8E, B6:82C3 | word: the row of `partial_voice` in force (bank 4); read by `la32_int` |
| `partial_voice_ptr_h` | CDA7 | R: L:0C33 | W: B4:AA89, B6:82BE | its high byte |
| `smooth_group_swap` | CDB0 | R: L:1006, L:10B1 | W: B4:AAA8 | 00H or 20H: written by bank 4's patch set-up, xored into the SMOOTH address by `smooth_write` |
| `tone_ring_bits` | CDB1 | R: L:100C, L:10B7, L:1270 | W: B4:AA67 | bit 0 / 1: the upper / lower tone has ring modulation; written by bank 4, read by `smooth_write` |
| `bend_word_lo` | D3C0 | R: L:0E5C, L:0EAB | W: L:3104 (as `W_D3BF`) | [`bend_index` 0–8]: the bend word of a group of voices, low byte: bender term + aftertouch term, ±12 semitones in 1/256; written by the EPROM's `bend_word_set`, read by `partial_pitch` |
| `bend_word_hi` | D3C9 | R: L:0E61, L:0EB0 | W: L:30FF (as `W_D3C8`) | the same, high byte |
| `LA32_E000` | E000 | R: L:0BB7; A: L:06F3, L:077F, L:0BB3, L:0FC8 and 1 more | A: B6:8101*, B6:8204 | the LA32. Both sides write it; every byte pair of a word under `DI` (the chip has one low-byte latch). The EPROM's own writes are in its init |
| `LA32_E500` | E500 | A: L:1003, L:10AE | A: B6:8288 | the LA32's SMOOTH file: `smooth_write`; the EPROM's init |
| `modulation_upper` | FE00 | A: L:153E | W: L:4E99, L:5AB2, L:5C7B; A: L:229E, L:5B37 | modulation 0–127 of the upper tone (FE08: lower); `lfo_tick` takes the address |
| `porta_time_upper` | FE01 | R: L:05B8, L:18A0 | W: L:4EB7, L:59D1, L:5AC4, L:5CDF | portamento time 0–100 of the upper tone; the lower tone's is porta_time_lower, read with the index 8 |
| `aftertouch_upper` | FE03 | R: L:1019, L:121A | W: L:4CDC, L:5AB6, L:5BF1; R: L:2FD1 | aftertouch 0–127 of the upper tone |
| `modulation_lower` | FE08 | A: L:154C | W: L:4E92, L:5AE9; A: L:5B4E | modulation of the lower tone |
| `aftertouch_lower` | FE0B | R: L:10C1 | W: L:4CD3, L:5AED; R: L:2FE5 | aftertouch of the lower tone |
| `hold_porta` | FE33 | R: L:05A7, L:1866 | W: L:249B, L:249E, L:24B4, L:24BA and 11 more; RW: L:24EB, L:58F2, L:5AD0, L:5B07; R: L:24E7, L:24FF, L:2512, L:251E and 10 more | bits 0 / 1: portamento on for voices 0–7 / 8–15; the other bits are the EPROM's |
| `pitch_base` | FE74 | R: L:0F3D, L:0F93 | W: L:2896 | word: 1064H + master tune; the EPROM writes it before each pass |
| `bend_index` | FE77 | W: L:050D, L:0553; R: L:0E57, L:0EA6 | W: B6:8166* | the mask ROM's; the EPROM writes it only in bank 6's unused code |
| `cur_velocity` | FE78 | W: L:0566; R: L:0609, L:0611, L:0633, L:063B and 6 more | W: B6:8179* | the mask ROM's; the EPROM writes it only in bank 6's unused code |
| `cur_voice` | FE7E | R: L:0507, L:051D, L:054D, L:055F and 7 more | W: B4:AA05, B6:8003, B6:8058, B6:80A5 and 1 more; RW: B4:AA1A, B6:802A, B6:807B, B6:80C8 and 1 more; R: B4:AA1C, B6:802C, B6:8047, B6:807D and 7 more | the voice 0–15 the voice routines work on: set by the EPROM's loops, read by the mask ROM |
| `cur_partial` | FE7F | W: L:03EC, L:04FE, L:0660, L:06E2 and 1 more; RW: L:03F2, L:03FA, L:0404, L:053C and 3 more; R: L:045E, L:0481, L:049F, L:050F and 15 more | W: B4:AAAF, B6:810D*; RW: B4:AAB9, B4:AAE2, B4:AAEC, B6:8129*; R: B6:8131* | 0 / 1: bank 4 sets it for `partial_ctrl_set`; the mask ROM's loops leave 2 |
<!-- fw-interface:cells end -->

*Indexed operands that could reach a cell of the other side.* An operand `symbol[register]` reaches up to 255
bytes beyond its symbol. The table has every such operand for which a cell that only the other side names lies in
that reach, with the nearest one; the last column says from the code what the index can be.

<!-- fw-interface:reach begin (model/tools/fwsrc.py interface; the last column is written by hand) -->
| Indexed operand | Sites | Nearest cell of the other side beyond it | Index from the code in front (tracer) | Index range at the sites; does it reach |
|---|---|---|---|---|
| `panel_keys`[index], mask ROM | L:0568 | `free_list` (EPROM alone), 32 bytes on | not bounded: computed at L:0561 (XCH A,R3) | voice 0–15: no |
| `voice_velocity`[index], mask ROM | L:0562, L:1458, L:1466 | `free_list` (EPROM alone), 16 bytes on | L:0562: not bounded: computed at L:0561 (XCH A,R3); L:1458: not bounded: paths join at L:1455; L:1466: not bounded: paths join at L:1466 | voice 0–15: no (C32FH is the last element; the EPROM's `W_C32F` is the base of `free_list` for an index from 1) |
| `key_pitch_target`[index], EPROM | B6:82DB, B6:82DF | `key_pitch_target_h` (mask ROM alone), 1 bytes on | 16 ... 1 (loop B6:82D1-82ED, loaded at B6:82CF) | B = 16 … 1 from the array and from + 16: CB01–CB20, the 16 words one byte off: yes, by intent (findings O11) |
| `key_pitch`[index], EPROM | B6:82D3, B6:82D7 | `key_pitch_h` (mask ROM alone), 1 bytes on | 16 ... 1 (loop B6:82D1-82ED, loaded at B6:82CF) | the same: CB21–CB40; CB40H is `voice_key`[0], cleared too (`voice_start` writes it at every note start) |
| `la32_ctrl_lo`[index], EPROM | B4:AACB, B4:AAD6, B4:AB05, B4:AB10, B6:811A*, B6:82FF and 1 more | `penv_pitch` (mask ROM alone), 64 bytes on | B4:AACB: not bounded: computed at B4:AAC8 (SHL R3,1); B4:AAD6: not bounded: computed at B4:AAD3 (SHL R3,1); B4:AB05: not bounded: computed at B4:AB02 (SHL R3,1); B4:AB10: not bounded: computed at B4:AB0D (SHL R3,1); B6:811A: not bounded: code nothing reaches; B6:82FF and 1 more: 32 ... 1, times 2 (loop B6:82F1-830B, loaded at B6:82EF) | 2 × partial number, at most 62 (bank 4); 2 × (32 … 1) − 2 and − 1 (init): CB50–CB8F: no |
| `la32_ctrl_hi`[index], EPROM | B6:8115* | `penv_pitch` (mask ROM alone), 63 bytes on | not bounded: code nothing reaches | code nothing reaches; 2 × partial number: no |
| `penv_state`[index], EPROM | B6:8109*, B6:82E9 | `tvf_env_scale` (mask ROM alone), 80 bytes on | B6:8109: not bounded: code nothing reaches; B6:82E9: 16 ... 1 (loop B6:82D1-82ED, loaded at B6:82CF) | B = 16 … 1 from − 1 (init): CC30–CC3F: no; B6:8109 is code nothing reaches |
| `ramp0_seg`[index], EPROM | B6:82F3 | `tvf_env_scale` (mask ROM alone), 64 bytes on | 32 ... 1 (loop B6:82F1-830B, loaded at B6:82EF) | B = 32 … 1 from − 1: CC40–CC5F: no |
| `ramp2_seg`[index], EPROM | B6:82F7 | `tvf_env_scale` (mask ROM alone), 32 bytes on | 32 ... 1 (loop B6:82F1-830B, loaded at B6:82EF) | B = 32 … 1 from − 1: CC60–CC7F: no |
| `tvf_env_scale`[index], mask ROM | L:0947*, L:0AC8, L:0ADE, L:0D56, L:0D5D, L:19BE | `hf_upper_now` (EPROM alone), 245 bytes on | L:0947: not bounded: code nothing reaches; L:0AC8: not bounded: computed at L:0AC1 (XCH A,R3); L:0ADE: not bounded: paths join at L:0ADC; L:0D56 and 1 more: not bounded: set by the callers of L:0D56; L:19BE: not bounded: paths join at L:19BE | LA32 partial number 0–31: no |
| `tvf_time_ofs`[index], mask ROM | L:096B*, L:0AF0, L:0D72, L:19E2 | `hf_upper_now` (EPROM alone), 213 bytes on | L:096B: not bounded: code nothing reaches; L:0AF0: not bounded: paths join at L:0AE8; L:0D72: not bounded: paths join at L:0D6A; L:19E2: not bounded: paths join at L:19E2 | LA32 partial number 0–31: no |
| `tva_base`[index], mask ROM | L:0A17, L:0B3E, L:0D01 | `hf_upper_now` (EPROM alone), 181 bytes on | L:0A17: not bounded: paths join at L:0A17; L:0B3E: not bounded: paths join at L:0B3E; L:0D01: not bounded: computed at L:0CFD (SHR R1,1) | LA32 partial number 0–31: no |
| `tva_time_ofs`[index], mask ROM | L:0A51, L:0B5B, L:0D27 | `hf_upper_now` (EPROM alone), 149 bytes on | L:0A51: not bounded: paths join at L:0A51; L:0B5B: not bounded: paths join at L:0B53; L:0D27: not bounded: computed at L:0D26 (XCH A,R3) | LA32 partial number 0–31: no |
| `voice_busy`[index], EPROM | B4:AA24, B6:82E3, L:2870 | `lfo_phase` (mask ROM alone), 16 bytes on | B4:AA24: 16 ... 1 (loop B4:AA24-AA28, loaded at B4:AA20); B6:82E3: 16 ... 1 (loop B6:82D1-82ED, loaded at B6:82CF); L:2870: 16 ... 1 (loop L:2870-2874, loaded at L:286C) | B = 16 … 1 from − 1: CD00–CD0F: no |
| `voice_busy`[index], mask ROM | L:06C2, L:0C7A, L:0FC4 | `hf_upper_now` (EPROM alone), 117 bytes on | L:06C2: not bounded: the cell FE7E, loaded at L:06C0; no compare bounds its stores; L:0C7A: not bounded: computed at L:0C6C (SHR R3,1); L:0FC4: not bounded: computed at L:0FBE (MOV R3,R1) | voice 0–15: no |
| `lfo_out`[index], mask ROM | L:10D8, L:1145, L:11B3 | `hf_upper_now` (EPROM alone), 89 bytes on | L:10D8: not bounded: computed at L:10D3 (ADD R1,R3); L:1145: not bounded: computed at L:1140 (ADD R1,R3); L:11B3: not bounded: computed at L:11AE (ADD R1,R3) | 2 × LFO 0–5: no |
| `lfo_out_h`[index], mask ROM | L:10DD, L:114A, L:11B8 | `hf_upper_now` (EPROM alone), 88 bytes on | L:10DD: not bounded: computed at L:10DC (XCH A,R0); L:114A: not bounded: computed at L:1149 (XCH A,R0); L:11B8: not bounded: computed at L:11B7 (XCH A,R0) | 2 × LFO 0–5: no |
| `pmod_ctrl`[index], mask ROM | L:0E41 | `hf_upper_now` (EPROM alone), 45 bytes on | not bounded: computed at L:0E3C (MOV1 A.1,CY) | 2 × tone 0 / 1: no |
| `pmod_ctrl_h`[index], mask ROM | L:0E46 | `hf_upper_now` (EPROM alone), 44 bytes on | not bounded: computed at L:0E45 (XCH A,R0) | 2 × tone 0 / 1: no |
| `pmod_lfo`[index], mask ROM | L:0E12, L:0E2A | `hf_upper_now` (EPROM alone), 41 bytes on | L:0E12: not bounded: computed at L:0E0D (MOV1 A.1,CY); L:0E2A: not bounded: computed at L:0E25 (MOV1 A.1,CY) | 2 × tone 0 / 1: no |
| `pmod_lfo_h`[index], mask ROM | L:0E17, L:0E2F | `hf_upper_now` (EPROM alone), 40 bytes on | L:0E17: not bounded: computed at L:0E16 (XCH A,R0); L:0E2F: not bounded: computed at L:0E2E (XCH A,R0) | 2 × tone 0 / 1: no |
| `start_wave_lo`[index], mask ROM | L:06A3, L:06AF, L:072A, L:0734, L:0805, L:08E7 | `hf_upper_now` (EPROM alone), 33 bytes on | L:06A3: not bounded: computed at L:06A1 (XCH R3,R4); L:06AF: not bounded: computed at L:06AD (XCH R3,R4); L:072A: not bounded: computed at L:0726 (SHL R1,1); L:0734: not bounded: computed at L:0733 (MOV A,R0); L:0805: not bounded: computed at L:0803 (XCH A,R3); L:08E7: not bounded: computed at L:08E4 (MOV R3,R1) | 2 × partial 0 / 1: no |
| `partial_ctrl_lo`[index], mask ROM | L:042F, L:04BB, L:04C0, L:04E7, L:04EC, L:0517 and 5 more | `hf_upper_now` (EPROM alone), 25 bytes on | L:042F: not bounded: computed at L:042D (SHL R3,1); L:04BB and 1 more: not bounded: computed at L:04AF (XCH A,R3); L:04E7 and 1 more: not bounded: computed at L:04D9 (XCH A,R3); L:0517: not bounded: computed at L:0515 (MOV1 A.2,CY); L:066B: not bounded: computed at L:0669 (MOV1 A.2,CY); L:068C: not bounded: computed at L:068B (XCH A,R3); L:0703: not bounded: computed at L:06FF (MOV1 A.2,CY); L:0717: not bounded: computed at L:0716 (MOV A,R0); L:09B6: not bounded: computed at L:09B4 (SHL R1,1) | 2 × partial + 4 × tone, at most 6: no |
| `pcm_wave_lo`[index], mask ROM | L:04CB, L:04CF, L:069D, L:06A9 | `hf_upper_now` (EPROM alone), 17 bytes on | L:04CB and 1 more: not bounded: computed at L:04AF (XCH A,R3); L:069D: not bounded: paths join at L:0698; L:06A9: not bounded: computed at L:06A7 (XCH R3,R4) | 2 × partial + 4 × tone, at most 6: no |
| `pitch_ofs_lo`[index], mask ROM | L:0DA1 | `hf_upper_now` (EPROM alone), 9 bytes on | not bounded: computed at L:0D9D (MOV1 A.1,CY) | partial 0–3: no |
| `pitch_ofs_hi`[index], mask ROM | L:0DA6 | `hf_upper_now` (EPROM alone), 5 bytes on | not bounded: computed at L:0DA5 (XCH A,R0) | partial 0–3: no |
| `structure_upper_now`[index], EPROM | L:62A2 | `partial_tva_level` (mask ROM alone), 52 bytes on | 0 (loaded at L:62A0) | B = 00H, loaded in front of each site (`MOV R3,#00H ; CMP A,cell[B]`: the firmware's compare with a cell): no |
| `structure_lower_now`[index], EPROM | L:62C3 | `partial_tva_level` (mask ROM alone), 36 bytes on | 0 (loaded at L:62C1) | B = 00H, loaded in front of each site (`MOV R3,#00H ; CMP A,cell[B]`: the firmware's compare with a cell): no |
| `key_mode_now`[index], EPROM | L:627E, L:6284 | `partial_tva_level` (mask ROM alone), 20 bytes on | 0 (loaded at L:6278) | B = 00H, loaded in front of each site (`MOV R3,#00H ; CMP A,cell[B]`: the firmware's compare with a cell): no |
| `pbal_upper_now`[index], EPROM | L:649E, L:64C3 | `partial_tva_level` (mask ROM alone), 19 bytes on | L:649E: 0 (loaded at L:649C); L:64C3: not bounded: paths join at L:64BF | B = 00H, loaded in front of each site (`MOV R3,#00H ; CMP A,cell[B]`: the firmware's compare with a cell): no |
| `pbal_lower_now`[index], EPROM | L:64A8, L:64CB | `partial_tva_level` (mask ROM alone), 18 bytes on | L:64A8: 0 (loaded at L:649C); L:64CB: not bounded: paths join at L:64BF | B = 00H, loaded in front of each site (`MOV R3,#00H ; CMP A,cell[B]`: the firmware's compare with a cell): no |
| `pmute_now`[index], EPROM | L:64AF | `partial_tva_level` (mask ROM alone), 17 bytes on | 0 (loaded at L:649C) | B = 00H, loaded in front of each site (`MOV R3,#00H ; CMP A,cell[B]`: the firmware's compare with a cell): no |
| `tone_bal_now`[index], EPROM | L:64B9 | `partial_tva_level` (mask ROM alone), 16 bytes on | 0 (loaded at L:649C) | B = 00H, loaded in front of each site (`MOV R3,#00H ; CMP A,cell[B]`: the firmware's compare with a cell): no |
| `out_mode_now`[index], EPROM | L:62D2, L:669F, L:66A5 | `partial_tva_level` (mask ROM alone), 15 bytes on | L:62D2: 0 (loaded at L:62D0); L:669F and 1 more: 0 (loaded at L:669D) | B = 00H, loaded in front of each site (`MOV R3,#00H ; CMP A,cell[B]`: the firmware's compare with a cell): no |
| `rev_type_now`[index], EPROM | L:6516 | `partial_tva_level` (mask ROM alone), 14 bytes on | 0 (loaded at L:6514) | B = 00H, loaded in front of each site (`MOV R3,#00H ; CMP A,cell[B]`: the firmware's compare with a cell): no |
| `rev_bal_now`[index], EPROM | L:6681 | `partial_tva_level` (mask ROM alone), 13 bytes on | not bounded: paths join at L:6681 | B = 00H, loaded at L:6514; the only way in is `br !L_665D` at L:651C [F]: no |
| `total_vol_now`[index], EPROM | L:66B2, L:66B8 | `partial_tva_level` (mask ROM alone), 12 bytes on | 0 (loaded at L:66B0) | B = 00H, loaded in front of each site (`MOV R3,#00H ; CMP A,cell[B]`: the firmware's compare with a cell): no |
| `partial_tva_level`[index], mask ROM | L:044A, L:0A0B | `eq_started` (EPROM alone), 7 bytes on | L:044A: not bounded: paths join at L:044A; L:0A0B: not bounded: computed at L:0A09 (MOV1 A.1,CY) | partial 0–3: no |
| `start_pitch_hi`[index], mask ROM | L:0680, L:08D2 | `eq_started` (EPROM alone), 3 bytes on | L:0680: not bounded: computed at L:067E (XCH A,R3); L:08D2: not bounded: the cell FE7F, loaded at L:08D0; no compare bounds its stores | partial 0 / 1: no |
| `bend_word_lo`[index], mask ROM | L:0E5C, L:0EAB | `bender_value_lo` (EPROM alone), 18 bytes on | L:0E5C: not bounded: the cell FE77, loaded at L:0E57; no compare bounds its stores; L:0EAB: not bounded: the cell FE77, loaded at L:0EA6; no compare bounds its stores | `bend_index` 0–8: no |
| `bend_word_hi`[index], mask ROM | L:0E61, L:0EB0 | `bender_value_lo` (EPROM alone), 9 bytes on | L:0E61: not bounded: computed at L:0E60 (XCH A,R0); L:0EB0: not bounded: computed at L:0EAF (XCH A,R0) | `bend_index` 0–8: no. Index 8 is D3D1H, the ninth high byte, which the EPROM writes as `W_D3C8`[9] (`bend_word_set`, B = 1–9); the array behind it, `bender_value_lo` from D3D2H, is not reached |
| `porta_time_upper`[index], mask ROM | L:05B8, L:18A0 | `volume_upper` (EPROM alone), 1 bytes on | L:05B8: not bounded: computed at L:05B6 (AND A,#08H); L:18A0: not bounded: computed at L:189E (AND A,#08H) | index 0 or 8 (UF, or the voice half): porta_time_upper or porta_time_lower, never FE02 |
<!-- fw-interface:reach end -->

*Cells only the mask ROM names* (address, symbol; the meaning of each is in `d550.inc`). The EPROM must not use
them, nor the array each one heads (voices: 16 bytes, partials: 32, LFOs: 6 words). Checked as a list.

<!-- fw-interface:mask-cells begin (model/tools/fwsrc.py interface) -->
```
C496  tmp_upper_pmod_depth
C497  tmp_upper_pmod_lever
C499  tmp_upper_lfo1
C556  tmp_lower_pmod_depth
C557  tmp_lower_pmod_lever
C559  tmp_lower_lfo1
C598  tmp_upper_fine_tune
C599  tmp_lower_fine_tune
CB01  key_pitch_target_h
CB21  key_pitch_h
CB40  voice_key
CB90  penv_pitch
CB91  penv_pitch_h
CBB0  penv_step
CBB1  penv_step_h
CBD0  penv_target
CBD1  penv_target_h
CBF0  penv_value
CBF1  penv_value_h
CC10  penv_time_ofs
CC20  penv_velo_factor
CC80  tvf_env_scale
CCA0  tvf_time_ofs
CCC0  tva_base
CCE0  tva_time_ofs
CD10  lfo_phase
CD16  lfo_phase_lower
CD1C  lfo_out
CD1D  lfo_out_h
CD40  lfo1_raw
CD42  lfo1_raw_lower
CD48  pmod_ctrl
CD4C  pmod_lfo
CD4D  pmod_lfo_h
CD54  start_wave_lo
CD5C  partial_ctrl_lo
CD64  pcm_wave_lo
CD6C  pitch_ofs_lo
CD70  pitch_ofs_hi
CDA8  partial_tva_level
CDAC  start_pitch_hi
E300  LA32_E300
FE79  cur_key
FE7A  pitch_tmp
FE7B  pitch_ctrl
FE7C  la32_int_ptr
FE7D  la32_int_ptr_h
```
<!-- fw-interface:mask-cells end -->

**4. Special function registers, register banks, interrupts.** Every SFR the mask ROM names is in the first
table; it names no other, in particular not P0 (the bank bits and /EA are the EPROM's alone) and no port mode or
timer control register.

<!-- fw-interface:sfr begin (model/tools/fwsrc.py interface; the last column is written by hand) -->
| Register | Mask ROM | EPROM | What an EPROM change must respect |
|---|---|---|---|
| `P2` | R: L:0BAE | R: B4:AE2B, B6:8333 | P2.1 = the LA32's /INT: `la32_int` returns at once if it is high. The EPROM owns the port's mode and the other bits |
| `MM` | W: L:0351 | W: L:20DD | the mask ROM writes 07H (bus on P4 / P5, no wait) before the EPROM can be read; the EPROM's init writes it again |
| `TM0` | R: L:16DC | - | read as the index of a random number (0 … MD0 = 01D3H): timer 0 must run with the EPROM's MD0, or the bytes read (0400–0601 + C) change (findings O1) |
| `TMIC1` | W: L:1627, L:16B9 | W: B6:81DA, L:28CB, L:28D3, L:28EC and 5 more | the mask ROM clears bit 6 (unmasks timer 1) at the end of the four LFO restart routines, whatever it was: the caller masks before the call and must want it unmasked after |
| `PSWL` | R: L:05B4 | R: B4:AF2C, B4:B495 | read for UF (bit 3) as an index 0 / 8 |
| `UF` | W: L:03E7, L:03FC, L:1012, L:10BF and 4 more; R: L:046E, L:04AB, L:04D5, L:04F6 and 21 more | W: B4:AAB2, B4:AADD, B4:B497, B6:8015 and 8 more; R: B4:B50C, B4:B725, B4:B78F, B4:B7C2 and 13 more | the tone: 0 upper, 1 lower. The caller of a voice routine sets it; the mask ROM changes it in its own loops (`tone_values_derive`, `smooth_write`, `la32_int` saves the PSW): the EPROM must not expect it kept |
<!-- fw-interface:sfr end -->

<!-- fw-interface:bank begin (model/tools/fwsrc.py interface; the last column is written by hand) -->
| Instruction | Mask ROM | EPROM | What an EPROM change must respect |
|---|---|---|---|
| `di` | L:0531, L:059C, L:05C0, L:0641 and 46 more | B4:ADD5, B4:AE8B, B4:AE9B, B4:AF21 and 46 more | every pair of the mask ROM is `DI … EI`: its routines return with interrupts **on**. A caller cannot hold them off across a call into the mask ROM |
| `ei` | L:0535, L:05A6, L:05D1, L:064B and 42 more | B4:AA00, B4:AE90, B4:AEAD, B4:AED2 and 54 more | see `di`; `la32_int` enables interrupts while it computes a ramp word (only MIDI, level 0, can interrupt it) |
| `reti` | L:0BB2, L:0C94, L:0CDC, L:0D55 | L:26E0, L:26FF, L:276E, L:27CE and 2 more | the four exits of `la32_int` |
| `sel RB0` | - | L:27CF, L:287B | the EPROM selects bank 0 before the voice update and the init call the mask ROM; the voice routines take their registers from it |
| `sel RB2` | - | L:27AA | the timer 1 handler; the three tick routines work in the bank it selected and select none |
| `sel RB3` | L:0BAA | - | `la32_int`: bank 3 is the mask ROM's; the EPROM must not use it |
| `sel RB4` | - | L:26D5, L:26E1, L:2757, L:4B92 | the EPROM's other handlers; the mask ROM never selects a bank but 3 |
<!-- fw-interface:bank end -->

*Interrupt control registers* (every instruction of mask ROM and EPROM that writes one; bit 7 = request flag, bit
6 = mask, bits 2–0 = priority level, 0 highest [M: NEC manual 5.1.1]). Levels after the init: MIDI (SEIC, SRIC,
STIC) 0; the LA32, the gate array's INTE1 and INTE2 6 (EXIC1 and EXIC2 have no level bits of their own: the
external group takes EXIC0's); both timers 7 (TMIC1 likewise
takes TMIC0's). "The main loop and the interrupts" below has the table of the handlers.

<!-- fw-interface:intc begin (model/tools/fwsrc.py interface; the last column is written by hand) -->
| Site | Instruction | What it sets |
|---|---|---|
| B4:AE59 | `clr1 EXIC1.7` | INTE1, the gate array: the request flag cleared |
| B6:81B9 | `mov EXIC0,#46H` | INTE0, the LA32: masked, level 6; the level is the external group's: INTE1 and INTE2 get it too |
| B6:81DA | `mov TMIC1,#00H` | timer 1: enabled; the 00H gives it no level (TMIC1 has no level bits: the group has TMIC0's 7) |
| B6:830D | `clr1 EXIC0.7` | INTE0, the LA32: the request flag cleared |
| B6:8310 | `clr1 EXIC0.6` | INTE0, the LA32: unmasked |
| B6:8313 | `clr1 CRIC00.7` | CRF00: the request flag cleared |
| L:1627 | `clr1 TMIC1.6` | timer 1: unmasked (mask ROM: the end of an LFO restart routine) |
| L:16B9 | `clr1 TMIC1.6` | timer 1: unmasked (mask ROM: the end of an LFO restart routine) |
| L:223E | `mov SEIC,#00H` | serial error: enabled, level 0 |
| L:2241 | `mov SRIC,#00H` | serial reception: enabled, level 0 |
| L:2244 | `mov STIC,#00H` | serial transmission: enabled, level 0 |
| L:224F | `mov TMIC0,#07H` | timer 0 (and the level of the timer group): enabled, level 7 |
| L:225B | `mov CRIC11,#47H` | CRF11: masked (the reset value; its level bits cannot be written: the count unit's level is CRIC00's, 7 from reset) |
| L:2266 | `mov EXIC1,#07H` | INTE1, the gate array: unmasked. The 07H sets no level (no level bits): EXIC0's, 7 from reset, 6 from B6:81B9 on |
| L:2269 | `mov EXIC2,#07H` | INTE2: unmasked, level as INTE1; no handler (findings O21) |
| L:28CB | `set1 TMIC1.6` | timer 1: masked |
| L:28D3 | `set1 TMIC1.6` | timer 1: masked |
| L:28EC | `set1 TMIC1.6` | timer 1: masked |
| L:28F4 | `set1 TMIC1.6` | timer 1: masked |
| L:2911 | `set1 TMIC1.6` | timer 1: masked |
| L:2920 | `set1 TMIC1.6` | timer 1: masked |
| L:2932 | `set1 TMIC1.6` | timer 1: masked |
| L:2944 | `set1 TMIC1.6` | timer 1: masked |
| L:2E92 | `mov ADIC,#47H` | A/D converter: masked, level 7 |
<!-- fw-interface:intc end -->

**5. Fixed, and in no table.**
- *The bytes 0400–0601 of the mask ROM's code are read as random numbers* (findings O1): the end of
  `tone_values_derive`, `partial_ctrl_set`, `voice_pitch_write` and the first part of `voice_start`. Nothing in the
  EPROM depends on their values, but a clone's mask ROM image must have them.
- *The stack.* The mask ROM has no stack of its own: its calls and pushes go below the caller's SP, and `la32_int`
  can arrive in any mask ROM routine that runs with interrupts on. How deep each entry goes, and how long it
  takes, measured over 16 coverage runs (emulator `--calls`, `build/fw-cov/*.calls`; bytes below
  the caller's SP with the entry's own return address; times in µs, the emulator's fast mode, about 5 %
  short of the chip):

  | Entry | Calls | Stack: own / with the interrupts that arrived | Time without them: least / average / most |
  |---|---|---|---|
  | `tone_values_derive` | 113 944 | 4 / 22 | 359 / 362 / 362 |
  | `partial_ctrl_set` | 455 977 | 2 / 20 | 48 / 50 / 52 |
  | `voice_pitch_write` | 1 822 045 | 6 / 26 | 218 / 285 / 326 |
  | `voice_start` | 970 | 10 / 28 | 689 / 1177 / 3949 (it waits for the old sound's ramps) |
  | `voice_release` | 946 | 8 / 26 | 118 / 155 / 209 |
  | `voice_silence` | 1850 | 2 / 16 | 52 / 52 / 53 |
  | `smooth_write` | 113 931 | 4 / 22 | 347 / 435 / 640 |
  | `portamento_tick` | 112 061 | 2 / 14 | 341 / 498 / 525 |
  | `penv_tick` | 112 061 | 6 / 12 | 179 / 184 / 1716 |
  | `lfo_tick` | 112 059 | 8 / 16 | 715 / 791 / 936 |
  | `lfo_restart_upper` / `_lower` | 88 / 98 | 6 / 6, 6 / 12 | 84 / 94 / 123, 85 / 102 / 163 |
  | `lfo1_key_sync_upper` / `_lower` | 10 / 27 | 4 / 8, 4 / 4 | 124, 126 |
  | `la32_int` (as an interrupt: PC and PSW included) | 15 427 | 6 / 14 | 21 / 84 / 123 |

  An EPROM must leave that much below SP wherever it calls an entry, plus up to 26 bytes for the handlers that can
  arrive (timer 1: 12, the LA32 on top of it: 6, MIDI on top of that: 8, each with its own interrupt frame as in
  the table of "The main loop and the interrupts"; 20 was the most in the runs). The EPROM's bank 6 loop `voice_loop`, which calls the first
  five, needs 14 / 32 itself.
- *Time.* The three tick routines run inside the timer 1 handler every 10.241 ms and `la32_int` at level 6 above
  it; the voice update calls the others once per pass of the main loop. Their durations are in the table above;
  the handler's whole length and the pass are in "The main loop and the interrupts".
- *The texts.* Of the mask ROM's 20 message lines the EPROM prints 13 and the FF line `L_1F20` (it names 14:
  `L_1D18` only from L:408D, which nothing calls); the other seven (L:1CC8, 1CF0, 1D18, 1D68, 1E30, 1E58, 1EF8) are
  free for an EPROM to print, and are not printed by v1.02.

## The main loop and the interrupts

Written from the commented source (`fw/ann/main.asm.ann` L:2000–27FF and L:4B8E–4BFF with L:5364, `fw/ann/bank6.asm.ann`
B6:81AC–8338); the evidence for each statement is at the
place named. **The times are the emulator's cycle mode over the coverage runs** [E: `--calls` and `--mark` over the runs of
`fw/cov/runs.txt`, `build/fw-cov/*.calls`; the columns say whether the interrupts that arrived inside are counted];
the cycle mode, the emulator's default, is the chip's within 1 % on main code (the legend in
`fw/ann/d550.asm.ann`), and the handler headers carry the same numbers. A figure followed by a key in braces is generated from
the runs ("Generated figures" at the top).

**The shape.** After `power_on` the firmware is one loop, `main_loop` (L:243D), and seven interrupt handlers. The
loop does not wait for anything: a pass is as long as its eleven calls. The handlers do the things that have a
time: the two timers, the LA32, the gate array, MIDI in and out. Handlers and loop talk through single bytes of
the internal RAM (flags set by `SET1`, tested and cleared by `BTCLR`: one instruction each), two rings (MIDI in:
512 bytes, MIDI out: 256 bytes) and the engine's cells, which the main code reads and writes under `DI`.

**One pass of the main loop**

| # | Call | What it does | When it does work | Time without interrupts: least / average / most | Stack |
|---|---|---|---|---|---|
| 1 | L:243D `keys_service` | the key scan; a changed key to its handler | not while a message is shown; a handler can keep the loop for seconds: the bulk transfers and the memory test wait inside it (28 s {e:bulk_dump.max@bulkdump} in the run bulkdump) | 10 µs {e:keys_service.min_x} / 0.74 ms {e:keys_service.mean_x} / 22 s {e:keys_service.max_x} | 58 {e:keys_service.stack} |
| 2 | L:2440 `rx_read` | every byte in the MIDI receive ring through the parser ("MIDI in: from a byte to a change") and through the second channel's parser `sep_byte` | while the ring is not empty: it stays until it is (0.4 s {e:rx_read.max_x@overflow} in the run overflow) | 10 µs {e:rx_read.min_x} / 39 µs {e:rx_read.mean_x} / 0.4 s {e:rx_read.max_x} | 46 {e:rx_read.stack} |
| 3 | L:2443 `effects_update_call` | bank 4: the patch set-up if the key mode or a structure of the temporary area differs from the one in force (`structure_setup`), every effect parameter compared with its copy in force and acted on (`effects_update`: "The effect parameters"), **and at its end, in every pass, the two effect updates** `reverb_update` (B4:AE7A, called at L:6591) and `chorus_update` (B4:AF43, called at L:6594): every word of the reverb chip and the chorus chip that a parameter change has marked is sent here, the loop waiting for the reverb port's answer to each ("The effect chips") | on a change; else four compares and two flag tests (15 µs + 13 µs for the updates) | 0.38 ms {e:effects_update_call.min_x} / 0.49 ms {e:effects_update_call.mean_x} / 41.8 ms {e:effects_update_call.max_x}; with a reverb type's 71 words 33–35 ms in cycle mode, more with a slower port [E: the board model] | 16 {e:effects_update_call.stack} |
| 4 | L:2446 `chase_play` | the chase function's delayed notes | only with P0.0 set | 10 µs {e:chase_play.min_x} / 12 µs {e:chase_play.mean_x} / 1.2 ms {e:chase_play.max_x} | 18 {e:chase_play.stack} |
| 5 | L:2449 `voice_update` | **the voice update**: `tone_values_derive`, the LFO restarts, `voice_loop` (note starts, PITCH of all 32 partials, releases), `smooth_write` | always: 6.4 ms {e:voice_update.min_x} with all voices idle | **6.4 ms {e:voice_update.min_x} / 6.9 ms {e:voice_update.mean_x} / 20.0 ms {e:voice_update.max_x}** | 18 {e:voice_update.stack} |
| 6 | L:244C `lcd_service` | one transfer to the LCD: a line of the display's shadow, the blinking field, or the end of a message | if the gate array has reported the end of the last send (bit 2) and something is due | 12 µs {e:lcd_service.min_x} / 25 µs {e:lcd_service.mean_x} / 0.44 ms {e:lcd_service.max_x} | 6 {e:lcd_service.stack} |
| 7 | L:244F `bend_update` | the bend words of the voices made again: bender range × bender + 2 × after bend range × aftertouch per tone, limited to ± 12 semitones, into `bend_word_lo` / `_hi` for `partial_pitch` ("Bend words" below) | if `bend_changed` ≠ 0: a bender or channel pressure message, a new range, a controller reset; set by the MIDI code in the same loop (L:4CD7, L:4D5D, L:4E37, L:59F6 …: sessions 8 / 9) | 10 µs {e:bend_update.min_x} / 14 µs {e:bend_update.mean_x} / 0.95 ms {e:bend_update.max_x} (all four terms: the first pass after power-on and every reset) | 10 {e:bend_update.stack} |
| 8 | L:2452 `portamento_flags` | the portamento switch into hold_porta.0 / .1 for the engine | always | 20 µs {e:portamento_flags.min_x} / 74 µs {e:portamento_flags.mean_x} / 76 µs {e:portamento_flags.max_x} | 8 {e:portamento_flags.stack} |
| 9 | L:2455 `hold_update` | the hold pedal into hold_porta.2 / .3; held notes released when it falls | always; work at a pedal change | 18 µs {e:hold_update.min_x} / 55 µs {e:hold_update.mean_x} / 18.1 ms {e:hold_update.max_x} | 22 {e:hold_update.stack} |
| 10 | L:2458 `sensing_check` | the active sensing time-out: `midi_reset`, more than an all notes off: every voice released, also those the pedal holds and the panel's note; the controllers and bender values reset; mono mode off (the assignment's row 0); the ring emptied. It clears IR_FE31.1, so the time-out is checked again only after the next FEH | when active sensing was seen (IR_FE31.1) and `tick_int` has set IR_FE31.2 (0.43 s without a byte: `rx_int` clears the timer at every byte, real-time bytes such as F8H included). While a transfer or another key handler holds the loop the time-out is not served: the bits wait for the next pass | 9 µs {e:sensing_check.min_x} / 12 µs {e:sensing_check.mean_x} / 0.80 ms {e:sensing_check.max_x} | 8 {e:sensing_check.stack} |
| 11 | L:245B `tick_flags_serve` | the tick's requests: MIDI LED off (every 71 ms), the display page drawn again from the parameters when a value was changed over MIDI (`page_redraw`, at most every 102 ms, 2.7 ms on the play page; the cursor and the blinking field are kept: "Display pages" below), held UP / DOWN, cursor and page keys | per flag; the last four not while a message is shown | 13 µs {e:tick_flags_serve.min_x} / 63 µs {e:tick_flags_serve.mean_x} / 3.6 ms {e:tick_flags_serve.max_x} | 40 {e:tick_flags_serve.stack} |

- *A pass* (from one L:243D to the next): **7.6 ms {e:main_loop.dist_min@boot} at the least** in the run boot (7.3 ms {e:main_loop.dist_min@play} in the run play),
  **9.4 ms {e:main_loop.dist_mean@pchange} on average** in the run pchange, a run without a long operation, i.e. **about 106 {e:main_loop.rate@pchange} passes a
  second** (the play page at rest: 7.8–12.8 ms, mean 9.3, row K3); the voice update is 6.9 ms {e:voice_update.mean_x} of it and
  the interrupts that fall into a pass about 1.7 ms (15 % of all time is `timer1_int`). Longest passes: 48 ms at
  a patch change, 100–130 ms with notes and exclusive messages, 0.7 s {e:main_loop.dist_max@overflow} in the run overflow, 28 s {e:main_loop.dist_max@bulkdump} in the bulk dump.
  So a pass is about as long as a tick, and longer under load: everything the tick asks of the loop comes late by
  up to a pass, and a flag set twice in a long pass is served once.
- *Stack:* bytes below the caller's SP, the callee's return address included, without the interrupts that
  arrived. The main code's deepest point in the runs is 58 bytes {e:keys_service.stack} (a key handler); the handlers add what their
  table says; the lowest SP of all 42 runs is DFBFH, 64 bytes {e:runs.stack_used} in the cycle mode (with its external interrupt pins and the string instructions' exit; the deepest nesting moves with the interrupts' timing, the depth stays; the fast timing reaches DFBDH, 66 bytes: [firmware-ram.md](firmware-ram.md)). The worst case
  the levels allow is main code + `timer1_int` + `la32_int` + `rx_int` = 58 {e:keys_service.stack} + 12 {e:timer1_int.stack} + 6 {e:la32_int.stack} + 8 {e:rx_int.stack} = 84 bytes (the sum written by hand).
- *Order:* `rx_read` in front of the voice update, so a note-on is started in the pass in which it is read;
  `lcd_service` behind the routines that change the display's shadow.

**The interrupt handlers**

| Vector, source | Handler | Level | Register bank | Enables interrupts? What can interrupt it | What it does and calls | How often | Time without the nested handlers: least / average / most | Stack: own / with nested |
|---|---|---|---|---|---|---|---|---|
| 0024 SRF, MIDI in | `rx_int` L:4B92 | 0 | 4 | no (`EI` directly in front of `RETI`, see below): nothing | the byte through a filter into the receive ring (`rx_ring_put`): F1H–F6H as the mark FDH, after a reception error the mark FEH, real-time bytes dropped, active sensing noted; `sensing_timer` = 0 | per byte, at most every 320 µs | 34 µs {e:rx_int.min_x} / 62 µs {e:rx_int.mean_x} / 68 µs {e:rx_int.max_x} | 8 {e:rx_int.stack} / 8 {e:rx_int.stack_int} |
| 0022 SEF, receive error | `rx_error_int` L:4B8E | 0 | none | no | IR_FE31.0 = 1 for `rx_int` | in no run | (four instructions) [F] | 4 [F] |
| 0026 STF, MIDI out | `tx_int` L:2757 | 0 | 4 | no | the next byte of the transmit ring into TXB; with an empty ring the transmitter stays off | per byte sent | 24 µs {e:tx_int.min_x} / 33 µs {e:tx_int.mean_x} / 34 µs {e:tx_int.max_x} | 4 {e:tx_int.stack} / 4 {e:tx_int.stack_int} |
| 0004 INTE0, LA32 | `la32_int` L:0BAA (mask ROM) | 6 | 3 | on the ramp path: MIDI only | the next envelope segment or a hold for the ramp that reported | per ramp arrival | 21 µs {e:la32_int.min_x} / 86 µs {e:la32_int.mean_x} / 123 µs {e:la32_int.max_x} | 6 {e:la32_int.stack} / 12 {e:la32_int.stack_int} |
| 0006 INTE1, gate array | `ga_int` L:26D5 | 6 (EXIC0's; default priority behind the LA32) | 4 | no | `ga_status` \|= GA_F9BF: the end of an LCD send, the reverb chip's two answers (one report per read [D]) | per LCD transfer and reverb word | 22 µs {e:ga_int.min_x} / 29 µs {e:ga_int.mean_x} / 89 µs {e:ga_int.max_x} | 4 {e:ga_int.stack} / 4 {e:ga_int.stack_int} |
| 000E TMF0, timer 0 | `tick_int` L:26E1 | 7 | 4 | no | nine counters of the EPROM, one cell each: chase clock, blink, active sensing time-out, three key repeats, MIDI LED, message time, display refresh; seven set a flag for the loop, the chase clock and the message time none (`chase_play` and `lcd_service` read their cells) | 9.984 ms | 134 µs {e:tick_int.min_x} / 139 µs {e:tick_int.mean_x} / 565 µs {e:tick_int.max_x} (the most at the init's 1.5 MHz) | 6 {e:tick_int.stack} / 6 {e:tick_int.stack_int} |
| 0010 TMF1, timer 1 | `timer1_int` L:27AA | 7 (TMIC0's; default priority behind timer 0) | 2 | yes, at once (`DI` before `RETI`): MIDI, the LA32, the gate array; not timer 0 | the engine's tick: `portamento_tick`, `penv_tick`, `lfo_tick` (mask ROM: "While a note sounds"), then + 1 on the four negative pitch modulation words (findings O12) | 10.241 ms | **1.27 ms {e:timer1_int.min_x} / 1.51 ms {e:timer1_int.mean_x} / 3.13 ms {e:timer1_int.max_x}** | 12 {e:timer1_int.stack} / 22 {e:timer1_int.stack_int} |
| 0008 INTE2 | none: slot erased | 6 | | | unmasked by `ports_init`; the pin has a pull-up and no driver (findings O21) | never | | |

- *Levels* [M: NEC manual 5.1.1, Figure 5-4]: only the first control register of each of the five groups has level
  bits. After `engine_init`: serial 0 (SEIC), external 6 (EXIC0), timers 7 (TMIC0); count unit and A/D masked.
  A handler that enables interrupts can be interrupted by a higher level only (a lower number); within a level
  the default priority decides who is taken first, never who interrupts whom.
- *What waits for what:* a MIDI byte waits for `tick_int` (0.13 ms {e:tick_int.min_x} at 6 MHz; a frame is 0.32 ms and the receive
  buffer holds one byte, so the handler must start within a frame: it does, unless the main code holds interrupts
  off that long, which no `DI` section of the range does) and for `la32_int` / `ga_int` only while they have
  interrupts off; the LA32 waits for `tick_int`, for `ga_int` and for any MIDI handler; `tick_int` waits for all
  of `timer1_int` if that one is running (up to 3.1 ms {e:timer1_int.max_x} + what interrupts it: 4.51 ms {e:timer1_int.max} in the runs) and the other
  way round for 0.13 ms. A request waits in its flag and the timers reload by themselves, so nothing is lost as
  long as a wait is shorter than the source's period; the one exception is the init, which keeps interrupts off
  for 118 ms (L:2211 to L:2109, 210.8–328.6 ms, cycle mode; also 0–87.7 and 192.8–200.8 ms) and loses the ticks
  and MIDI bytes of that time ("MIDI during the init" under "Power-on").
- *Register banks:* main code 0 (selected by `SEL RB0` at the voice update and the init), `timer1_int` 2,
  `la32_int` 3, the EPROM's other handlers 4. The four that share bank 4 never interrupt each other (levels 0, 6
  and 7 with interrupts off). `rx_error_int` uses no register. The PSW, and with it the bank, is restored by
  `RETI`.
- *The `EI` in front of `RETI`* in five handlers opens one instruction boundary for a higher level a few states
  before `RETI` would open everything (it restores the interrupted code's PSW). Whether the chip takes a request
  there follows from its priority scan (restarted when IE is set, 2 states per level [M: 5-5, PDF 186]); the
  emulator takes none (its rule: one more instruction after `EI`) [E]. At most a nested handler comes of it; for
  the three MIDI handlers, at level 0, nothing can. `timer1_int` and `la32_int` (on its ramp path) are the
  handlers that mean their `EI`.

**The MIDI receive ring:** the headers of `rx_int` (L:4B92), `rx_ring_put` (L:5364) and `rx_read` (L:4BBA), and
`rx_ring` in `d550.inc`. In short: 512 bytes at C000, 511 usable; **a byte that arrives at a full ring is dropped
and FFH is written over the oldest unread byte**, which the reader answers with "MIDI  Communication  Error", all
notes off and an empty ring [F][E: run overflow]. **Not when the byte comes inside `rx_read`'s take** (7.1 µs from
its read of the byte to its store of `rx_rd`): then the mark lands in the slot just read and is never read, and the
overflow is silent (findings B13, `fw/cov/extra/ringwin.txt`); FDH stands for a system common message, FEH for a reception
error; real-time bytes never get in, active sensing only as a flag (time-out 0.43 s [D]).

**The LCD:** the headers of `lcd_service` (L:259C), `message_show` (L:25B5) and `lcd_send` (L:2635); the main loop
sends at most one line per pass, and only after the gate array has reported the end of the last send (`ga_int`,
bit 2, an event flag [D]); a message is sent at once by `message_show`. The rows K / L under "The panel" say what
this requires of the gate array.

**Faults and oddities:** findings B13 (an overflow inside `rx_read`'s take is silent), O18 (the count unit runs unused), O19 (IR_FE6B cleared twice), O20 (four
instructions for a `MOV A,L`), O21 (INTE2 unmasked without a handler), and under "Not findings"
the keys of the service notes, the values written twice and the `EI` in front of `RETI`.

## The battery check, bend words, display pages (L:2E08–3207)

Written from the commented source (`fw/ann/main.asm.ann` L:2E08–3207); the evidence for each statement is at the
place named. NEC manual pages are PDF pages of NEC's µPD78312A user manual; the LCD controller's data sheet is
Hitachi's HD44780U data sheet.

**The battery check** (`battery_check_int` L:2E72, `battery_check_card` L:2E7E, `battery_low` L:2E92)

| | |
|---|---|
| What is measured | the internal battery BT1 (CR2032) on **A/D input AN1** (CPU pin 34), the card's battery (CR2016 in an M-256D [M: owner's manual, error message table, PDF 118]) on **AN2** (pin 35) [F: ADM = 13H / 15H] [M: Figure 4-58, PDF 168] |
| The circuit | each battery net (BATT, CRBT) through 100 kΩ (R43, R44) into a voltage follower (IC26b, IC26a, µPC4062 on +5 V) and from there to the pin: **no divider**, the pin sees the battery's voltage. BATT is the battery's positive pole, in front of R37 1.5 kΩ and the diode D5 that feed the tone RAM. AN0 is tied to ground through R42, AN3 directly. **The reference pin AVREF (pin 37) is fed from +5 V through R41 10 kΩ**, with C45 1 nF to AVSS [S: service notes p. 13] |
| The mode | ADM = 13H / 15H = select mode (MS = 1), input AN1 / AN2, no external trigger, **FR = 1: 120 states = 20 µs per conversion at 6 MHz** (the manual has FR = 1 for fCLK ≤ 4 MHz and 180 states = 30 µs above: findings O22), CS = 0; then ADIC = 47H (request cleared and masked, level 7: the reset value), one read of ADCR that is dropped, `SET1 ADM.7` (CS: start) [F] [M: PDF 167–170, 476] |
| The wait | `delay_1`: 138 µs from the start to the read, by a counted loop; the converter repeats by itself, so the value read is the sixth conversion's. The request ADF is not used [F] [E: `--watch FF68-FF6A`, run boot] |
| The threshold | a result **below 84H (132)** is "low" [F: `CMP A,#84H`] [E: boot runs with `--adcr 0x83` (message) and `--adcr 0x84` (none)]. As a voltage it is 132 / 256 = 0.516 of the voltage **at pin 37** [M: PDF 165: 256 steps between AVREF and AVSS]: **2.60 V at the battery** [B: measured 2026-11-27: 5.047 V at pin 37; the battery at 3.196 V reads A2H / A3H through the monitor, 162.1 expected]. R41 and the manual's reference current (1.5 mA typical [M: PDF 476]) do not fit each other; the measurement decides: the pin is at the supply (findings S5) |
| When | internal battery: `patch_load` for a patch of the internal memory, i.e. at power-on (266 ms after reset) and **at every patch change** (L:2565); and around the memory operations (L:3409, 3437, 3753, 3773, 3780, 39C7, 3A13: before a write or a transfer, some again behind it). Card battery: where the patch or the operation is on the card (L:254C, 341C, 3758, 39CC), before the card is looked at [F: first level of the callers] |
| What it shows | "Check Internal Battery" / "Check Card's Battery" in line 1, line 2 blank, for 1.5 s, then the page comes back (`message_show`). Nothing else: no flag is kept, no operation is refused, the patch is loaded all the same [F]. The D-550's owner's manual has both lines in its error table ("The back-up battery in the D-50 is low. Consult your local Roland Service Department"; for the card "Replace it with a new one") and says of the first "at power-up" [M: PDF 118, PDF 7]: the code shows it at every patch change too |
| What it costs | 179 µs {e:battery_check_int.min_x} without a message (the least of the runs); about 3.5 ms with it (two LCD transfers, the second behind the first's 2.6 ms; the 41 fast-mode runs with the board model, about 5 % short); 31 ms {e:battery_check_int.mean@boot} at power-on (run boot), where interrupts are still off, `message_show` gives up after 25 ms and the message appears through `power_on`'s own call [E: `--calls`] |
| What it leaves | **the converter running**: CS is never cleared, so from the first check on it converts the last battery 50 000 times a second and sets ADF each time, masked (findings O23) [F][M: PDF 169] |
| In the emulator | a converter that runs as ADM says ("Emulator" below): `--an 1=N --an 2=M` sets the two batteries' inputs, `--adcr N` all four (without either 00H: both batteries low). With the empty tone RAM "Check Internal Battery" is made the pending message twice, by `settings_load` and by the A/D result; with `--adcr 0x90` only by the first [E: runs boot, battery] |

For the clone: AN1 and AN2 as inputs of the generic core, fed with constants of 84H or more (and FR, CS and ADF
as the chip has them: O22, O23); the message is the only thing the firmware does with the result.

**Bend words:** the headers of `bend_update` (L:2F98, the main loop's seventh call) and its fourteen routines to
L:30DE (`after_bend_upper`, `bender_upper`, `bender_spread`, `bender_term_set`, `bend_word_set`, …), and
`bend_changed`, `bend_word_lo` / `_hi` in `d550.inc`. In short: nine words, chosen per voice by `bend_index`, each
the sum of a bender term (bender range 0–12 × (value − 8000H) / 128) and an aftertouch term (2 × aftertouch ×
(After Bend Range − 12)), limited to − 0C00H … + 0BFFH (± 12 semitones in 1/256 semitone); eight words for the
voices of one tone, the ninth for the other tone; the eight share one bender value unless the unit is in MIDI mono
mode, where each voice has its own (`bender_upper`, `bender_store_voice` [F]). `bend_changed` says which terms to
make again; the words are made in the main loop, so a bender message acts at the next voice update, up to a pass
later. The formula as the pitch word takes it: "Tone parameter → LA32 word", formula 10.

**Display pages:** the headers of `page_show` (L:3109; 1.6–5.8 ms a page, the 1.47 s of page FBH's memory test),
`page_remember`, `page_redraw`, `page_back`, `page_draw` (the 64 page routines at L:6A52, 14 of them the empty
`page_none`) and `play_page_draw`; the table of every page: "The pages" below. `page_show` saves the ten page
cells as "the page before", stores the page, releases the panel's note (`panel_notes_off`), writes the two text
lines, calls the page's routine, draws up to five fields and puts the cursor on the first; nothing is sent and
nothing waits (`lcd_service` sends the shadow lines in the next passes). In the same range: **Copy** (`tone_copy`,
page F6H; "Data Mismatch" for a pair that does not fit), a partial's **Init** (`partial_init`, page E7H; findings
B4), `line2_show` (the status lines of the memory and bulk code), `lcd_char_at` (the progress dots, waiting for the
LCD without a limit: findings O24), `lcd_init` (the data sheet's "Initializing by Instruction"); the chase
function's queue (L:2E08–2E71) is in "Voices" (`chase_remove`, `chase_insert`, `chase_room`).

## The panel: keys, pages, values, the test mode (L:3208–3703, L:3A66–4B8D)

Everything between the key matrix and the display's shadow: the scan, the keys' routines, the 64 pages, the
parameters the pages show with their formats, the test mode. The LCD's sender is described in "The main loop and
the interrupts" (`lcd_service`, `lcd_send`, `message_show`), the page mechanism in "Display pages" (`page_show` …). [SN] = the D-550 service notes, [OM] =
the D-550 owner's manual, [HD] = the HD44780U data sheet, each with the page of the PDF, read as page images.
Times are cycle-mode times [E: cycle mode] unless they say otherwise.

### The key matrix

*The circuit* [S: [SN] PDF 14 "PANEL BOARD", PDF 13]. Five scan lines S0–S4 (IC28 pins 50, 51, 53, 54, 55) and
eight return lines R0–R7 (pins 59–66), 36 switches, each in series with a diode 1SS133 whose anode is on the
return line. 15 k to +5 V on every return line (RA12) and on all eight scan pins (RA11; S5–S7, pins 56–58, end
there). Nothing else between the matrix and the gate array. A return line is high unless a pressed key's diode
pulls it into a scan line that is low: **the selected line is the low one, a pressed key reads 0**, and any number
of keys can be down without a false one (a diode per key).

*The code* [F]. `key_scan` (L:3F46) writes a walking 0 to `KEY_F93F` (7FH first), reads the same address 7.3 µs
later and compares with `key_state`, a byte per scan line as last reported (FFH after power-on). The first bit that
differs gives **the key code 8 × S + R**, its old state (was it up?), and is turned over in `key_state`: one change
per call. `key_is_down` (L:4446) asks `key_state` for a single key (0 = down). Polarity and position are the
same in the schematic, in the scan and in the firmware's own panel test, which prints a name for each code
(`key_names`, L:6AF5). The table is checked by `make check-fw-keys` (below).

| Code | S | R | Schematic [S] | Firmware's name [F] | Handler [F] | What the key does (the play page first) |
|---|---|---|---|---|---|---|
| 00H | S0 | R0 | PATCH BANK 1 | "BNK1" | `key_bank` (L:4659) | the patch's bank. Edit pages: BANK 1–6 call lower partial 1 / 2, upper partial 1 / 2, lower common, upper common. Patch Write, Tone Copy: the bank of the destination / source |
| 01H | S0 | R1 | PATCH BANK 2 | "BNK2" | `key_bank` (L:4659) | as 00H |
| 02H | S0 | R2 | PATCH BANK 3 | "BNK3" | `key_bank` (L:4659) | as 00H |
| 03H | S0 | R3 | PATCH BANK 4 | "BNK4" | `key_bank` (L:4659) | as 00H |
| 04H | S0 | R4 | PATCH BANK 5 | "BNK5" | `key_bank` (L:4659) | as 00H |
| 05H | S0 | R5 | PATCH BANK 6 | "BNK6" | `key_bank` (L:4659) | as 00H |
| 06H | S0 | R6 | PATCH BANK 7 | "BNK7" | `key_bank` (L:4659) | as 00H |
| 07H | S0 | R7 | PATCH BANK 8 | "BNK8" | `key_bank` (L:4659) | as 00H |
| 08H | S1 | R0 | PATCH NUMBER 1 | "NMB1" | `key_number` (L:46DB) | the patch's number. A partial's page: NUMBER 1–4 mute lower partial 1 / 2, upper 1 / 2. With EDIT (and WRITE) held: the edit programs. Patch Write, Tone Copy: the number |
| 09H | S1 | R1 | PATCH NUMBER 2 | "NMB2" | `key_number` (L:46DB) | as 08H |
| 0AH | S1 | R2 | PATCH NUMBER 3 | "NMB3" | `key_number` (L:46DB) | as 08H |
| 0BH | S1 | R3 | PATCH NUMBER 4 | "NMB4" | `key_number` (L:46DB) | as 08H |
| 0CH | S1 | R4 | PATCH NUMBER 5 | "NMB5" | `key_number` (L:46DB) | as 08H |
| 0DH | S1 | R5 | PATCH NUMBER 6 | "NMB6" | `key_number` (L:46DB) | as 08H |
| 0EH | S1 | R6 | PATCH NUMBER 7 | "NMB7" | `key_number` (L:46DB) | as 08H |
| 0FH | S1 | R7 | PATCH NUMBER 8 | "NMB8" | `key_number` (L:46DB) | as 08H |
| 10H | S2 | R0 | INT | "INTR" | `key_int` (L:4A6C) | the internal memory: for the patch, for the two write destinations, for Tone Copy's source |
| 11H | S2 | R1 | CARD | "CARD" | `key_card` (L:4A89) | the card, in the same places |
| 12H | S2 | R2 | ▷▷ | " >> " | `key_scroll_right` (L:4B1C) | the next page of the menu's ring; balance page: the upper partial balance up; test menu: the LCD blank |
| 13H | S2 | R3 | ◁◁ | " << " | `key_scroll_left` (L:4B13) | the page before; balance page: the upper partial balance down; test menu: all dots on |
| 14H | S2 | R4 | ▷ | " >  " | `key_cursor_right` (L:44CB) | the cursor to the next field (on the play page: to the first); a name's next character; balance page: the lower partial balance up |
| 15H | S2 | R5 | ◁ | " <  " | `key_cursor_left` (L:44E7) | the field before; a name's character before; balance page: the lower partial balance down |
| 16H | S2 | R6 | VALUE △ | " UP " | `key_value_up` (L:48EF) | the value under the cursor + 1, up to its largest; with SHIFT on a partial's page the partial balance; balance page: the tone balance up; play page with no cursor: `play_value_up` → `panel_note_upper`, the note A4 (45H) of the upper tone [F] |
| 17H | S2 | R7 | VALUE ▽ | "DOWN" | `key_value_down` (L:4905) | the value − 1, down to 0; the same three other uses downwards (`panel_note_lower`) |
| 18H | S3 | R0 | TUNE | "TUNE" | `key_tune` (L:4A58) | the page F4H "Master Tune  Protect  Reverb" |
| 19H | S3 | R1 | MIDI | "MIDI" | `key_midi` (L:4A52) | the page EEH "MIDI-1" (▷▷: MIDI-2 … 4) |
| 1AH | S3 | R2 | DATA TRANS | "DTRN" | `key_transfer` (L:4A2C) | the page EBH "* Data Transfer *" |
| 1BH | S3 | R3 | COPY | "COPY" | `key_copy` (L:4823) | the page F6H "* Copy *" with its four fields at UPPER, ALL, UPPER, ALL |
| 1CH | S3 | R4 | UNDO | "UNDO" | `key_undo` (L:49D8) | the value the field had when the cursor came to it |
| 1DH | S3 | R5 | COMPARE | "CMPR" | `key_compare` (L:483B) | Compare on (the patch as the memory has it; page F7H) and off; with SHIFT the edited data called into the patch selected meanwhile |
| 1EH | S3 | R6 | no switch | "$$$$" | `key_none` (L:4B8D) | a `ret` |
| 1FH | S3 | R7 | no switch | "$$$$" | `key_none` (L:4B8D) | a `ret` |
| 20H | S4 | R0 | EXIT | "EXIT" | `key_exit` (L:48B8) | the page above; at a question "Cancel ..." and the play page; leaves the balance page; with SHIFT the play page |
| 21H | S4 | R1 | EDIT | "EDIT" | `key_edit` (L:4A37) | the Edit Menu (BFH), from the play page only; with SHIFT the page Tone / Partial Balance (F2H) |
| 22H | S4 | R2 | WRITE | "WRIT" | `key_write` (L:49E5) | Patch Write (E9H); with SHIFT Reverb Write (EAH); at "Turn Protect off once ?": yes |
| 23H | S4 | R3 | ENTER | "ENTR" | `key_enter` (L:4628) | opens the menu item under the cursor; starts a write, a transfer (after "Are you sure ?"), Copy, Init |
| 24H | S4 | R4 | SHIFT | "SIFT" | `key_shift` (L:4A5E) | nothing of its own: the other keys ask for it (on a partial's page it restarts the VALUE keys' repeat) |
| 25H | S4 | R5 | CHASE | "CASE" | `key_chase` (L:4235) | the chase function on / off (P0.0, its LED) in the key modes Whole and Dual; else the message "Set key mode   WHOLE or DUAL" |
| 26H | S4 | R6 | no switch | none | dropped (L:43DA) | the code is taken from `key_state` and forgotten |
| 27H | S4 | R7 | no switch | none | dropped (L:43DA) | the code is taken from `key_state` and forgotten |

The scan lines 5–7 do not exist on the board; the firmware scans them first, finds FFH, and would drop their
codes (28H–3FH) with 26H and 27H. **[S] and [F] agree in every row; [E] adds only that the run reached the
routine** (`make check-fw-keys`). The positions earlier sessions found by trial in the emulator are all rows of
this table.

**`make check-fw-keys`** (`model/tools/keycheck.py`; about ten minutes of CPU): each row's code is 8 × S + R; its name is
the four characters at L:6AF5 + 4 × code of the image; its handler is the word at L:6B95 + 2 × code; the run
`uitest` (the test mode's panel test, every one of the 64 places of the matrix pressed in order) showed these
names on the LCD in this order; in the run `uikeys` (every place pressed on the play page) the place reached
`key_down` and then this handler first, the two places of scan line S3 without a switch reached `key_none`, and the 26
other places without a switch reached nothing. Two planted faults (two names exchanged, one handler changed) must
each make it fail.

*Key combinations* (all by `key_is_down` in the second key's routine; Shift has no routine of its own) [F], each
with the manual's sentence in its routine's header [M: [OM]]:

| Held | Pressed | What | Routine |
|---|---|---|---|
| SHIFT | EXIT | straight to the play page | `exit_up` |
| SHIFT | EDIT | the page Tone / Partial Balance (F2H), from every page below E9H | `key_edit` |
| SHIFT | VALUE | the partial balance of the tone being edited, on a partial's page | `updown_class` → `pbal_up` / `pbal_down` |
| SHIFT | WRITE | Reverb Write (page EAH) | `key_write` |
| SHIFT | COMPARE | the edited data called back into the patch now selected | `compare_recall` |
| EDIT, WRITE | NUMBER n | this display stored as edit program n (three bytes into the tone RAM at T1:BF40 + 4 (n − 1)) | `edit_program_store` |
| EDIT | NUMBER n | edit program n called | `edit_program_call` |
| DATA TRANS | ENTER on B.Dump / B.Load | the one way transfers "Bulk Dump.O" / "Bulk Load.O" | `transfer_dump`, `transfer_load` |
| **CARD** | **ENTER on Crd~Int** | **"[ Verify Card ]": the card compared with the internal memory. In neither manual** (findings O40) | `transfer_from_card` |
| ▷ | EXIT | the end of the test mode's panel test (the held ▷ then repeats once in the menu: the cursor comes back on "Panel" [E: run uitest]) | `test_panel_key` |
| ▷▷ or ◁◁, ▷ or ◁ | VALUE | nothing: the VALUE keys are off while a scroll or cursor key is down | `updown_class` |
| ▷▷ or ◁◁ | ▷, ◁ | nothing | `cursor_class` |
| one VALUE key | the other | both act one after the other; held together neither repeats (`keys_updown_held`: "both or none: nothing"). The manual's "Pressing one side while holding the other side will quicken the change" ([OM] PDF 21) is not in the code (findings D13) | `keys_updown_held` |
| BANK 2, NUMBER 6 | EXIT, EDIT, WRITE or ENTER, at power-on | the four service modes (`power_on_keys`) | |

### What the firmware requires of the panel port, the LEDs and the LCD send

Rows in the form of "What the firmware requires of IC28 …" (the reverb port's table further down, which keeps L1
and L2); K = the key port, D = the LEDs, L3–L7 = the LCD.

| # | The firmware requires | Where [F] | Run [E: cycle mode] | Only the bench can say |
|---|---|---|---|---|
| K1 | **A write of F93F sets the eight scan outputs (a 0 selects a line) and they stay until the next write; a read of F93F gives the eight return lines, 1 = no key.** Bits 5–7 of the pattern select lines the board does not have | `key_scan` L:3F4D, L:3F53; `key_state_init` (FFH) | `--watch F93F`: 7F, BF, DF, EF, F7, FB, FD, FE written, FF read with no key; FE stands on the latch from one pass to the next | whether the read path inverts (the firmware's reading says no); whether DSCAN (pin 37) moves with the write |
| K2 | **A return line must be right 7.3 µs (44 CPU clocks) after the write** that selects or deselects its line: one `mulu` stands between the write and the read. With a key down the line is pulled low through a diode; released, or when the scan moves on, it rises through 15 k | L:3F51 | write L:3F4D → read L:3F53: 7.3 µs; 21.0 µs from line to line; 168 µs for a scan | **the rise time of a return line** (15 k × the line's capacitance: 7.3 µs allow about 100 pF for 5 time constants): if it is longer, the key of the line before is read into the next line, and a key would act twice with two codes; it does not on the instrument, so the lines are fast enough or the gate array samples otherwise |
| K3 | **The matrix is read once per pass of the main loop, and one change is taken per pass.** At rest a pass is 7.8–12.8 ms (mean 9.3). Nothing debounces: a key that is down in one pass acts; **a contact that bounces across two passes acts twice** (down, up, down). A key held shorter than a pass can be missed | `main_loop` L:243D → `keys_service` | the key trace (`fw/cov/extra/uitrace.keys`, cycle mode): 760 passes from the first scan (2.30 s in that run; 2.33 s in the run of 2026-12-06, K5) to 9.4 s on the play page, 7.8–12.8 ms (mean 9.34); the key of the run acted in the pass it was first seen in, 3.6 ms after it went down [E: the run of 2026-11-29, the board model] | the bounce of the SKHHBS switches against 7.8 ms; for the clone: keys that bounce longer need a filter in front, of less than a pass |
| K4 | **No scan while the main loop is held:** a message (1.5 s: the matrix is not read at all), the memory test (1.5 s), a transfer's waits, a patch selection (up to 35 ms with the port's measured time, as the board model has it). Keys pressed and let go inside are lost; keys still down afterwards act then | `keys_service` L:43D4 (`bt IR_FE37.2`) | the run `uikeys` waits out the messages for this reason | |
| K5 | **At power-on the matrix is read four times 328 ms after reset, 190 µs apart** (0.76 ms in all): the service modes' three keys must be down then; a fourth change makes the code give up | `power_on_keys` | the key trace, `--watch F93F`: the four scans begin at 327.88, 328.07, 328.26, 328.45 ms; the main loop's first scan at 2.33 s (behind the banner) [E: cycle mode, the run of 2026-12-06, the emulator aligned with the clone ("Power-on: the EPROM's half"); the fast mode has 306.01 … 306.54 ms and 2.31 s] | the gate array's reset state of the scan latch and its time after reset do not matter: the first write precedes the first read |
| K6 | **Repeat is the firmware's:** a held cursor, scroll or VALUE key acts again after 1 s, then every 30–500 ms by key and page (`tick_int`'s three timers). The port sees only the scans | `key_cursor_right` … (the timers loaded with 100 ticks), `keys_updown_held` … | the run `uiedit` (held VALUE and scroll keys) [E] | |
| D1 | **P0.0, P0.1, P0.2 are levels, high = LED on** (CHASE, MONO, MIDI MESSAGE through Q5–Q7). The firmware reads P0.0 and P0.1 back as its flags "chase on" and "mono mode": the port latch must read back what was written. No LED is pulsed or dimmed; the shortest light is the MIDI LED's, at least 71 ms | `chase_set` …, `test_panel_show` (the test mode turns all three over by key) | the run `uitest` executes the three `not1` of `test_panel_show` (CHASE, ENTER, SHIFT pressed twice each) [E] | |
| L3 | **The buffer is sent in few lengths: 41 bytes (an instruction and a line: a line is always sent whole) and 2, 3, 4, 5 or 7 (the blinking field of 1, 2, 3, 4 or 6 characters) in normal use; 17 once (the two glyphs) and 1 eight times (the instructions of power-on).** A short send follows a long one within one pass, so the gate array must send exactly the bytes written since F840, not the buffer's old rest | `lcd_send` L:2635 with C = 40 (lines) or blink_len (the field); `lcd_char_at`; `lcd_glyphs_load`; `lcd_command` | `--watch F840-F87F:w` over the run `uiedit`: 2290 sends: 1391 of 41 bytes, 648 of 4, 175 of 2, 22 of 5, 38 of 7, 7 of 3; one of 17 and eight of 1 at power-on; every send written from F840 on without a gap [E: fast mode, the run of 2026-11-29; counts, not times] | how the gate array knows the length (bench L3): **every length of this row must come out right** |
| L4 | **The instruction byte is "Set DDRAM address" in every send after power-on:** 80H / C0H (a line), 80H + column or C0H + column − 40 (the blinking field), D6H + n (`lcd_char_at`). **Clear display is sent once, at power-on, with 12.5 ms behind it; Return home, shifts and reads never.** So after power-on every byte costs the controller the same 37–40 µs ([HD] p. 24, 25) and the gate array needs no longer pause for any instruction | `lcd_init` (38H × 4, 08H, 01H, 06H, 40H + 16 glyph bytes, 0CH: [HD] Figure 23 p. 45), `lcd_service` L:25E5, 25F5, 2608 | the same watch: 38H four times, 08H, 01H, 06H, 40H, 0CH at power-on; then 80H (432 sends), C0H (983) and 27 different bytes C1H–E7H = line 2's columns 1–39 (the fields); nothing else [E: fast mode, the run of 2026-11-29] | |
| L5 | **At power-on the gate array must have sent a one-byte buffer within 125 µs and the 17 bytes of the glyphs within 12.5 ms, without being asked:** interrupts are off, the code waits by counted loops and does not look at GA_F9BF bit 2 | `lcd_command` | run boot: the one-byte instructions 165 µs apart in cycle mode (150 µs in fast mode), the glyphs 13.5 ms after the clear [E: the run of 2026-11-29] | **the gate array's time per byte must be below 62 µs** (two periods for one byte, if it sends a period late as the model did), else the display's set-up fails on the instrument; with the data sheet's 40 µs it holds. **Captured 2026-11-29 [D]:** 23 µs + 62.3 µs per byte: one byte in 85 µs, the 17 glyph bytes in 1.08 ms, both inside the firmware's waits (the bound of 62 µs was the old model's "a period late"); the board model has it. A slower gate array: row L1 |
| L6 | **After power-on two sends are never closer than the gate array's report of the end of a send (bit 2):** `lcd_service` sends one buffer per pass and only with bit 2 seen; `message_show` waits up to 25 ms for it in front of line 1 and 12.5 ms in front of line 2 and gives the message up; the page code never sends (it writes the shadow) | `lcd_service` L:259C, `message_show`, `shadow_text` | a page change: line 1 sent 15.6 ms after the key went down, line 2 one pass later (25.6 ms), the field after another pass (35.7 ms) [E: the key trace, the run of 2026-11-29] | |
| L7 | **Character codes sent:** 20H–7EH (7EH = the right arrow of the controller's ROM), FFH (all dots: the LCD test and the cursor on a blank of a name), 00H and 01H (the two glyphs: the menu arrow, the bars) | `show_name_char`, `menu_arrow`, `bar_draw`, `msg_all_dots` | | the character ROM of the LCD unit LM402551 (A00 has → at 7EH and the block at FFH: [HD] p. 17) |

### A key from the matrix to the display

Two keys of one run (`build/d550emu --cycle`, TUNE at 9.000 s, VALUE △ at 9.600 s: `fw/cov/extra/uitrace.keys`,
the run of 2026-11-29 with the board model, `--mark` on each instruction named; the times are ms after the key went down).

*TUNE: a key that changes the page.*

| ms | Instruction [F] | What [E: cycle mode] |
|---|---|---|
| 3.44–3.54 | `key_scan` L:3F4D / 3F53 | the patterns 7FH, BFH, DFH, EFH read FFH; F7H (scan line S3) reads FEH: R0 is low |
| 3.61 | `key_change` L:3F83 | `key_state`+3 = FEH; A = 18H, X = 01H (it was up) |
| 3.65 | `key_down` L:440F | key_code = 18H; the page is BEH: `key_dispatch`, word 18H of `key_tab` = `key_tune` |
| 3.75 | `page_show` L:310C | `disp_page` = F4H |
| 4.68–4.85 | `page_texts` → `shadow_text` L:3FD7 | text 2BH " Master Tune     Protect         Reverb " into `lcd_shadow1`, the blank line into `lcd_shadow2`; IR_FE37 = C0H: both lines to send |
| 5.00–5.98 | `page_fields_draw` → `param_draw` | the fields 0, 2, 4: parameters 9DH, B2H, 9EH: largest value (field_max = 100, 1, 3), format (field_format = 01H, 68H, 65H), value (field_value = 58, 1, 3), each drawn into line 2: "442Hz", " ON", "  3" |
| 6.05–6.43 | `field_next` → `field_choose` L:45E6 | the cursor on field 0: field_param = 9DH, page_flags.3 set, the value read again, field_undo = 58 (for Undo), the blinking field = column 44, length 3 |
| 11.33 | `tick_blink` L:2731 | IR_FE37.1: the field is due too |
| 15.60–15.99 | `lcd_service` → `lcd_send` L:263A–2647 | the next pass: F840 = 80H, 40 characters, F87F: line 1 (0.39 ms of writes) |
| 18.58 | `ga_int` L:26D7 | the gate array's report of the send's end, 2.59 ms after F87F (23 µs + 41 × 62.5 µs: the board model's default; measured 62.3 µs per byte [D]) |
| 25.57–25.96 | `lcd_service` | the pass after: C0H and line 2 |
| the pass after | `lcd_service` L:2608 | C4H and three characters: the field (blank in the negative half of `blink_phase`) |

*VALUE △ on that page: a value key.*

| ms | Instruction [F] | What [E: cycle mode] |
|---|---|---|
| 3.21 | `key_change` L:3F83 | `key_state`+2 = BFH (scan line S2, return R6); the code 16H |
| 3.25 | `key_down` → `key_value_up` → `value_up_do` → `value_up` | a field is chosen, no other key is down, field_param is a parameter: class 0; 58 + 1 is not above field_max |
| 3.52 | `value_store` → `field_store` L:36A5 | field_value = 59, page_flags.5 set (store) |
| 3.60 | `param_setting` L:3B3C | **T1:BF00 = 59: the setting's byte in the battery RAM** |
| 3.66 | `param_value` L:3BD1 | `settings` = 59: the working copy, which the engine reads |
| 3.65–5.33 | `show_tune` → `shadow_text` (`timer1_int` falls between its two calls) | "4$$Hz" and then "42" over the two "$" in `lcd_shadow2`; IR_FE37.6 |
| | `value_store` | `blink_phase` = 80H: the value is not blanked while the key works |
| 13.06–13.45 | `lcd_service` | the next pass: C0H and the whole line 2 |
| 23.02–23.09 | `lcd_service` L:2608 | C4H "442": the field |

So a key acts within a pass after it goes down (3.6 and 3.2 ms here; a pass is 7.8–12.8 ms), the cells the sound reads change in the same pass, and the
display follows one or two passes later; the tone RAM is written before the working copy.

### The display as a machine

Who writes what [F]:

| Writer | Runs in | Writes |
|---|---|---|
| the page code (`shadow_text` and its callers; every routine of this section) | the main loop | the shadow `lcd_shadow1` / `lcd_shadow2` and IR_FE37.7 / .6; the blinking field's cells blink_col, blink_len, blink_text; **never the LCD** |
| `lcd_service` | the main loop, once per pass | one buffer if GA_F9BF bit 2 was seen: line 1 (bit 7), else line 2 (bit 6), else the field (bit 1); nothing while a message stands (bit 2) |
| `message_show` | the main loop, called by the code that has something to say | both lines of a message directly, waiting for the LCD (25 ms, 12.5 ms); sets bit 2 and `msg_timer` = 150 |
| `lcd_char_at` (7b) | the main loop, inside a transfer | one character, waiting without a limit |
| `memory_test` | the main loop, inside the page FBH | three results through the shadow, each sent by a call of `lcd_service` of its own |
| `tick_int` | the 10 ms interrupt | counts: `msg_timer`, `blink_phase` (sets IR_FE37.1 every 0.43 s), the three key timers and their requests in IR_FE68; **writes neither shadow nor LCD** |
| `ga_int` | INTE1 | `ga_status` (the end of a send that `lcd_service` waits for) |
| `page_redraw` (7b) | the main loop, by `tick_int`'s request IR_FE68.4 | the page again when a parameter arrived over MIDI |

**Nobody can meet anybody:** every writer of the shadow and of the LCD runs in the main loop; the handlers only
set bits (each with one instruction that cannot be torn: `set1`, and `btclr` on the reader's side). The one cell
written from both sides is IR_FE37: the page code's `set1 IR_FE37.6` / `.7` and `lcd_service`'s `btclr` against
`tick_blink`'s `set1 IR_FE37.1`: single instructions on a short address, so no bit is lost [M: NEC manual, the bit
instructions work on the byte in one instruction].

*The blinking field.* `field_choose` leaves in blink_col / blink_len the column and length of what the value's routine
drew last, and in blink_text the text for the other half period: the blank line for a value (it blinks), the one
character 00H for a menu item (`menu_arrow`: the shadow has a blank in front of the item, so the arrow blinks),
the line of FFH for a blank character of a name (a block shows where the cursor is). `tick_blink` takes 3 from
`blink_phase` every tick: every 0.43 s the field is sent, from the shadow while the phase is positive, from
blink_text while it is negative. `value_store` sets the phase to 80H after every step of a VALUE key. IR_FE37's bits:
7 line 1, 6 line 2, 2 a message stands, 1 the field; 0, 3, 4, 5 are used by nothing [F: every site of the cell
is now read].

*page_flags*, the page's flags, all read now: bit 7 the page belongs to the patch (set by `play_page_draw` and
`page_name_patch`, cleared by the tone menus and `edit_block_key`: `name_limits` takes it for "the patch's name"); bit 6 the upper tone is edited;
bit 5 the direction of `param_value` (store / read); bit 3 a field is chosen; bit 0 partial 2. Bits 1, 2, 4:
unused [F].

### The edit logic: a field, its parameter, its value

A page has up to five fields (B6:B800[5 × (page − BEH) + field]): a parameter number 00H–BDH or a page number (a
menu item). Line 2 of a parameter page is five places of eight columns: a label from the page's text and the
value in the columns 4–6. `field_choose` puts the cursor on a field; `param_show` (L:3A73) does everything else
through one path:

1. `param_do` (L:3AB8) finds **the cell and the largest value** by the parameter's class:

| Parameter | Cell | Largest value | Routine |
|---|---|---|---|
| 00H–38H | the tone being edited (page_flags.6), partial 1 or 2 (page_flags.0), byte n | `param_max_tab`[n] | `param_partial` |
| 39H–6CH | that tone's common block, byte n − 39H | `common_max_tab` (L:7D0E) | `param_common` |
| 6DH–9CH | `tmp_patch` + (n − 6DH) | `patch_max_tab` (L:7D4E) | `param_patch` |
| 9DH–B1H | `settings` + (n − 9DH), **and at a store the same byte of T1:BF00 in the tone RAM** | `setting_max_tab` (L:7D8E) | `param_setting` |
| B2H–BDH | the panel's own cells behind the settings: Protect, Tone Copy's source, the two write destinations, the Copy page's four fields | `setting_max_tab` (L:7D8E) | `param_panel` |

2. `param_routine` (L:3B80) takes **the display routine** from the parameter's type (`param_format_tab`, L:7960[n]):
   the formats below.
3. Every display routine begins with `param_value` (L:3BC7): with page_flags.5 clear it reads the cell into field_value,
   with it set it stores field_value into the cell; then it draws. **Reading, storing and drawing a parameter are one
   routine per format**; a store is "show with bit 5 set" (`field_store`).
4. After a read, `param_read` keeps the value in field_undo for Undo. After a store, `param_changed` ("Voices: from a note to a voice") (and
   `setting_changed` for a setting) gets the parameter's number: what the change means for the sound [first level].

The VALUE keys count field_value up to field_max and down to 0 without wrapping (`value_up`, `value_down`); the patch
keys set bits of the destinations on the write and copy pages (`write_bank_key` …). The numbers are the offsets of
the exclusive address map, block behind block (partial n, common n − 39H, patch n − 6DH): **every parameter a
page shows stands in the table below with the label the page prints, and the label agrees with the name both
MIDI implementations give that offset** ([M50] p. 10 / 11, [M550] [OM] PDF 127 / 128, as the sessions 8–12b
entered them in `d550.inc`'s `PP_` / `CP_` / `PT_` lines and the settings' names): the parameter offsets of the
edit pages are no longer "from a scan" (workaround 32).

| Parameter | Page.field | Label on the page [F] | Cell | The offset's name in `d550.inc` [M] | Largest | Format |
|---|---|---|---|---|---|---|
| 00H | D9H.0 | "Cors···" | partial + 0 | `PP_WG_PITCH_COARSE` | 72 | 02H |
| 01H | D9H.1 | "Fine···" | partial + 1 | `PP_WG_PITCH_FINE` | 100 | 3EH |
| 02H | D9H.2 | "KF ···" | partial + 2 | `PP_WG_PITCH_KEYFOLLOW` | 16 | 5AH |
| 03H | DAH.0 | "LFO ···" | partial + 3 | `PP_WG_MOD_LFO_MODE` | 3 | 52H |
| 04H | DAH.1 | "ENV ···" | partial + 4 | `PP_WG_MOD_PENV_MODE` | 2 | 52H |
| 05H | DAH.2 | "Bend···" | partial + 5 | `PP_WG_MOD_BEND_MODE` | 2 | 54H |
| 06H | DBH.0 | "Wave···" | partial + 6 | `PP_WG_WAVEFORM` | 1 | 55H |
| 07H | DBH.1 | "PCM···:" | partial + 7 | `PP_WG_PCM_WAVE` | 99 | 08H |
| 08H | DCH.0 | "PW···" | partial + 8 | `PP_WG_PULSE_WIDTH` | 100 | 3CH |
| 09H | DCH.1 | "Velo···" | partial + 9 | `PP_WG_PW_VELO_RANGE` | 14 | 41H |
| 0AH | DCH.3 | "LFO···" | partial + 10 | `PP_WG_PW_LFO_SELECT` | 5 | 50H |
| 0BH | DCH.4 | "LFOD···" | partial + 11 | `PP_WG_PW_LFO_DEPTH` | 100 | 3CH |
| 0CH | DCH.2 | "Aftr···" | partial + 12 | `PP_WG_PW_AFTER_RANGE` | 14 | 41H |
| 0DH | DDH.0 | "Freq···" | partial + 13 | `PP_TVF_CUTOFF` | 100 | 3CH |
| 0EH | DDH.1 | "Reso···" | partial + 14 | `PP_TVF_RESONANCE` | 30 | 3CH |
| 0FH | DDH.2 | "KF ···" | partial + 15 | `PP_TVF_KEYFOLLOW` | 14 | 5AH |
| 10H | DDH.3 | "BP ····" | partial + 16 | `PP_TVF_BIAS_POINT` | 127 | 00H |
| 11H | DDH.4 | "Blvl···" | partial + 17 | `PP_TVF_BIAS_LEVEL` | 14 | 41H |
| 12H | DEH.0 | "Dpth···" | partial + 18 | `PP_TVF_ENV_DEPTH` | 100 | 3CH |
| 13H | DEH.1 | "Velo···" | partial + 19 | `PP_TVF_ENV_VELO_RANGE` | 100 | 3CH |
| 14H | DEH.2 | "DKF···" | partial + 20 | `PP_TVF_ENV_DEPTH_KF` | 4 | 3CH |
| 15H | DEH.3 | "TKF···" | partial + 21 | `PP_TVF_ENV_TIME_KF` | 4 | 3CH |
| 16H | DFH.0 | "T1···" | partial + 22 | `PP_TVF_ENV_TIME1` | 100 | 3CH |
| 17H | DFH.1 | "T2···" | partial + 23 | `PP_TVF_ENV_TIME1` + 1 | 100 | 3CH |
| 18H | DFH.2 | "T3···" | partial + 24 | `PP_TVF_ENV_TIME1` + 2 | 100 | 3CH |
| 19H | DFH.3 | "T4···" | partial + 25 | `PP_TVF_ENV_TIME1` + 3 | 100 | 3CH |
| 1AH | DFH.4 | "T5···" | partial + 26 | `PP_TVF_ENV_TIME1` + 4 | 100 | 3CH |
| 1BH | E0H.0 | "L1···" | partial + 27 | `PP_TVF_ENV_LEVEL1` | 100 | 3CH |
| 1CH | E0H.1 | "L2···" | partial + 28 | `PP_TVF_ENV_LEVEL1` + 1 | 100 | 3CH |
| 1DH | E0H.2 | "L3···" | partial + 29 | `PP_TVF_ENV_LEVEL1` + 2 | 100 | 3CH |
| 1EH | E0H.3 | "SusL···" | partial + 30 | `PP_TVF_ENV_SUSTAIN` | 100 | 3CH |
| 1FH | E0H.4 | "EndL···" | partial + 31 | `PP_TVF_ENV_END` | 1 | 60H |
| 20H | E1H.0 | "LFO···" | partial + 32 | `PP_TVF_MOD_LFO_SELECT` | 5 | 50H |
| 21H | E1H.1 | "LFOD···" | partial + 33 | `PP_TVF_MOD_LFO_DEPTH` | 100 | 3CH |
| 22H | E1H.3 | "Aftr···" | partial + 34 | `PP_TVF_MOD_AFTER_RANGE` | 14 | 41H |
| 23H | E2H.0 | "Levl···" | partial + 35 | `PP_TVA_LEVEL` | 100 | 3CH |
| 24H | E2H.1 | "Velo···" | partial + 36 | `PP_TVA_VELO_RANGE` | 100 | 3EH |
| 25H | E2H.3 | "BP ····" | partial + 37 | `PP_TVA_BIAS_POINT` | 127 | 00H |
| 26H | E2H.4 | "Blvl···" | partial + 38 | `PP_TVA_BIAS_LEVEL` | 12 | 40H |
| 27H | E3H.0 | "T1···" | partial + 39 | `PP_TVA_ENV_TIME1` | 100 | 3CH |
| 28H | E3H.1 | "T2···" | partial + 40 | `PP_TVA_ENV_TIME1` + 1 | 100 | 3CH |
| 29H | E3H.2 | "T3···" | partial + 41 | `PP_TVA_ENV_TIME1` + 2 | 100 | 3CH |
| 2AH | E3H.3 | "T4···" | partial + 42 | `PP_TVA_ENV_TIME1` + 3 | 100 | 3CH |
| 2BH | E3H.4 | "T5···" | partial + 43 | `PP_TVA_ENV_TIME1` + 4 | 100 | 3CH |
| 2CH | E4H.0 | "L1···" | partial + 44 | `PP_TVA_ENV_LEVEL1` | 100 | 3CH |
| 2DH | E4H.1 | "L2···" | partial + 45 | `PP_TVA_ENV_LEVEL1` + 1 | 100 | 3CH |
| 2EH | E4H.2 | "L3···" | partial + 46 | `PP_TVA_ENV_LEVEL1` + 2 | 100 | 3CH |
| 2FH | E4H.3 | "SusL···" | partial + 47 | `PP_TVA_ENV_SUSTAIN` | 100 | 3CH |
| 30H | E4H.4 | "EndL···" | partial + 48 | `PP_TVA_ENV_END` | 1 | 60H |
| 31H | E5H.0 | "Velo···" | partial + 49 | `PP_TVA_ENV_VELO_FOLLOW` | 4 | 3CH |
| 32H | E5H.1 | "TKF···" | partial + 50 | `PP_TVA_ENV_TIME_KF` | 4 | 3CH |
| 33H | E6H.0 | "LFO···" | partial + 51 | `PP_TVA_MOD_LFO_SELECT` | 5 | 50H |
| 34H | E6H.1 | "LFOD···" | partial + 52 | `PP_TVA_MOD_LFO_DEPTH` | 100 | 3CH |
| 35H | E6H.3 | "Aftr···" | partial + 53 | `PP_TVA_MOD_AFTER_RANGE` | 14 | 41H |
| 39H | CAH.0 | "(the name's characters, ten / eighteen parameters)" | common + 0 |  | 63 | 04H |
| 43H | CDH.0 | "Str···" | common + 10 | `CP_STRUCTURE` | 6 | 06H |
| 44H | CEH.0 | "Velo···" | common + 11 | `CP_PENV_VELO_RANGE` | 2 | 3CH |
| 45H | CEH.1 | "TKF···" | common + 12 | `CP_PENV_TIME_KF` | 4 | 3CH |
| 46H | CFH.0 | "T1···" | common + 13 | `CP_PENV_TIME1` | 50 | 3CH |
| 47H | CFH.1 | "T2···" | common + 14 | `CP_PENV_TIME1` + 1 | 50 | 3CH |
| 48H | CFH.2 | "T3···" | common + 15 | `CP_PENV_TIME1` + 2 | 50 | 3CH |
| 49H | CFH.3 | "T4···" | common + 16 | `CP_PENV_TIME1` + 3 | 50 | 3CH |
| 4AH | D0H.0 | "L0···" | common + 17 | `CP_PENV_LEVEL0` | 100 | 3EH |
| 4BH | D0H.1 | "L1···" | common + 18 | `CP_PENV_LEVEL0` + 1 | 100 | 3EH |
| 4CH | D0H.2 | "L2···" | common + 19 | `CP_PENV_LEVEL0` + 2 | 100 | 3EH |
| 4DH | D0H.3 | "SusL···" | common + 20 | `CP_PENV_SUSTAIN` | 100 | 3EH |
| 4EH | D0H.4 | "EndL···" | common + 21 | `CP_PENV_END` | 100 | 3EH |
| 4FH | D1H.0 | "LFOD···" | common + 22 | `CP_PMOD_LFO_DEPTH` | 100 | 3CH |
| 50H | D1H.2 | "Levr···" | common + 23 | `CP_PMOD_LEVER` | 100 | 3CH |
| 51H | D1H.3 | "Aftr···" | common + 24 | `CP_PMOD_AFTER` | 100 | 3CH |
| 52H | D2H.0 | "Wave···" | common + 25 | `CP_LFO1_WAVEFORM` | 3 | 56H |
| 53H | D2H.1 | "Rate···" | common + 26 | `CP_LFO1_WAVEFORM` + 1 | 100 | 3CH |
| 54H | D2H.2 | "Dely···" | common + 27 | `CP_LFO1_WAVEFORM` + 2 | 100 | 3CH |
| 55H | D2H.3 | "Sync···" | common + 28 | `CP_LFO1_WAVEFORM` + 3 | 2 | 57H |
| 56H | D3H.0 | "Wave···" | common + 29 | `CP_LFO1_WAVEFORM` + 4 | 3 | 56H |
| 57H | D3H.1 | "Rate···" | common + 30 | `CP_LFO1_WAVEFORM` + 5 | 100 | 3CH |
| 58H | D3H.2 | "Dely···" | common + 31 | `CP_LFO1_WAVEFORM` + 6 | 100 | 3CH |
| 59H | D3H.3 | "Sync···" | common + 32 | `CP_LFO1_WAVEFORM` + 7 | 1 | 57H |
| 5AH | D4H.0 | "Wave···" | common + 33 | `CP_LFO1_WAVEFORM` + 8 | 3 | 56H |
| 5BH | D4H.1 | "Rate···" | common + 34 | `CP_LFO1_WAVEFORM` + 9 | 100 | 3CH |
| 5CH | D4H.2 | "Dely···" | common + 35 | `CP_LFO1_WAVEFORM` + 10 | 100 | 3CH |
| 5DH | D4H.3 | "Sync···" | common + 36 | `CP_LFO1_WAVEFORM` + 11 | 1 | 57H |
| 5EH | D5H.0 | "Lf ···" | common + 37 | `CP_LFO1_WAVEFORM` + 12 | 15 | 5DH |
| 5FH | D5H.1 | "Lg ···" | common + 38 | `CP_LFO1_WAVEFORM` + 13 | 24 | 40H |
| 60H | D5H.2 | "Hf ···" | common + 39 | `CP_LFO1_WAVEFORM` + 14 | 21 | 5CH |
| 61H | D5H.3 | "HQ ···" | common + 40 | `CP_LFO1_WAVEFORM` + 15 | 8 | 5BH |
| 62H | D5H.4 | "Hg ···" | common + 41 | `CP_LFO1_WAVEFORM` + 16 | 24 | 40H |
| 63H | D6H.0 | "Type···" | common + 42 | `CP_CHORUS_TYPE` | 7 | 3DH |
| 64H | D6H.1 | "Rate···" | common + 43 | `CP_CHORUS_TYPE` + 1 | 100 | 3CH |
| 65H | D6H.2 | "Dpth···" | common + 44 | `CP_CHORUS_TYPE` + 2 | 100 | 3CH |
| 66H | D6H.3 | "Bal···" | common + 45 | `CP_CHORUS_TYPE` + 3 | 100 | 3CH |
| 6DH | C1H.0 | "(the name's characters, ten / eighteen parameters)" | patch + 0 |  | 63 | 04H |
| 7FH | BEH.0 | "······" | patch + 18 | `PT_KEY_MODE` | 8 | 69H |
| 80H | BEH.1 | "SP ···" | patch + 19 | `PT_SPLIT_POINT` | 60 | 0BH |
| 81H | C3H.1 | "Mode···" | patch + 20 | `PT_PORTAMENTO_MODE` | 2 | 53H |
| 82H | C2H.3 | "Hold···" | patch + 21 | `PT_HOLD_MODE` | 2 | 53H |
| 83H | C5H.1 | "UKey···" | patch + 22 | `PT_UPPER_KEY_SHIFT` | 48 | 3FH |
| 84H | C5H.0 | "LKey···" | patch + 23 | `PT_LOWER_KEY_SHIFT` | 48 | 3FH |
| 85H | C5H.3 | "UTun···" | patch + 24 | `PT_UPPER_FINE_TUNE` | 100 | 3EH |
| 86H | C5H.2 | "LTun···" | patch + 25 | `PT_LOWER_FINE_TUNE` | 100 | 3EH |
| 87H | C2H.0 | "Bend···" | patch + 26 | `PT_BENDER_RANGE` | 12 | 3CH |
| 88H | C2H.1 | "AfPB···" | patch + 27 | `PT_AFTER_BEND_RANGE` | 24 | 40H |
| 89H | C3H.0 | "Time···" | patch + 28 | `PT_PORTAMENTO_TIME` | 100 | 3CH |
| 8AH | C4H.0 | "Mode···" | patch + 29 | `PT_OUTPUT_MODE` | 3 | 3DH |
| 8BH | C4H.1 | "Rev···" | patch + 30 | `PT_REVERB_TYPE` | 31 | 3DH |
| 8CH | C4H.2 | "Rbal···" | patch + 31 | `PT_REVERB_BALANCE` | 100 | 3CH |
| 8DH | C4H.3 | "Vol···" | patch + 32 | `PT_TOTAL_VOLUME` | 100 | 3CH |
| 8EH | BEH.2 | "Bal=··" | patch + 33 | `PT_TONE_BALANCE` | 100 | 3CH |
| 8FH | C6H.0 | "Mode···" | patch + 34 | `PT_CHASE_MODE` | 2 | 5EH |
| 90H | C6H.1 | "Levl···" | patch + 35 | `PT_CHASE_LEVEL` | 100 | 3CH |
| 91H | C6H.2 | "Time···" | patch + 36 | `PT_CHASE_TIME` | 100 | 3CH |
| 92H | C7H.0 | "TxCH···" | patch + 37 | `PT_MIDI_TX_CHANNEL` | 16 | 61H |
| 93H | C7H.2 | "epCH···" | patch + 38 | `PT_MIDI_SEP_CHANNEL` | 16 | 62H |
| 96H | C3H.3 | "Port···" | patch + 41 | `PT_PORTA_SWITCH` | 1 | 51H |
| 97H | C3H.4 | "Sep···" | patch + 42 | `PT_PORTA_SWITCH_SEP` | 1 | 51H |
| 9DH | F4H.0 | "Master" | `settings+0` |  | 100 | 01H |
| 9EH | F4H.4 | "Reverb" | `set_reverb` |  | 3 | 65H |
| 9FH | EFH.1 | "After" | `set_aftertouch` |  | 1 | 68H |
| A0H | EFH.2 | "Bender" | `set_bender` |  | 1 | 68H |
| A1H | EFH.3 | "Mod" | `set_modulation` |  | 1 | 68H |
| A2H | EFH.4 | "Volume" | `set_volume` |  | 1 | 68H |
| A3H | F0H.1 | "Hold" | `set_hold` |  | 1 | 68H |
| A4H | F0H.2 | "Porta" | `set_portamento` |  | 1 | 68H |
| A5H | F0H.3 | "Prog.C" | `set_prog_change` |  | 1 | 68H |
| A6H | F0H.4 | "Exclu" | `set_exclusive` |  | 2 | 68H |
| A7H | EEH.4 | "Omni" | `set_omni` |  | 1 | 68H |
| A8H | EEH.1 | "MIDICH" | `set_channel` |  | 15 | 3DH |
| A9H | EEH.2 | "Control" | `set_control` |  | 2 | 64H |
| AAH | EEH.3 | "SepCH" | `set_sep_channel` |  | 15 | 3DH |
| ABH | F1H.3 | "Chase" | `set_chase_cc` |  | 30 | 42H |
| ACH | F1H.4 | "ToneBal" | `set_balance_cc` |  | 28 | 44H |
| B2H | F4H.2 | "Protect" | `protect_on` |  | 1 | 68H |
| B3H | CBH.0 | "Copy" | `tcopy_card` |  | 1 | 09H |
| B4H | CBH.1 | "...   f" | `tcopy_source` |  | 127 | 03H |
| B5H | E9H.0 | "Writ" | `write_dest` |  | 127 | 05H |
| B6H | EAH.0 | "Writ" | `rev_write_dest` |  | 31 | 0AH |
| B7H | F6H.0 | "* Copy *" | `copy_src_tone` |  | 1 | 6BH |
| B8H | F6H.1 | "From" | `copy_src_item` |  | 9 | 0DH |
| B9H | F6H.3 | "... (Ent" | `copy_dst_tone` |  | 1 | 6BH |
| BAH | F6H.4 | "er/Exit)" | `copy_dst_item` |  | 3 | 6CH |

*The value formats* (`param_format_tab`, L:7960; `param_routine`; the name lists through `name_list3_tab` L:7A1E
and `name_list6_tab` L:7BCE):

| Type | Routine | Shows | Parameters on a page |
|---|---|---|---|
| 00H | `show_bias_point` | a bias point: "<" or ">" and a note name from A1 | 10H, 25H |
| 01H | `show_tune` | the master tune "4xxHz": (value + 2) / 4 + 427 | 9DH |
| 02H | `show_note` | a note name, 0 = C1 | 00H |
| 03H | `copy_source_show` | Tone Copy's source: "U" / "L" and bank, number; a store copies the tone | B4H |
| 04H | `show_name_char` | one character of a name | 6DH, 39H |
| 05H | `show_write_dest` | Patch Write's destination "I-11" | B5H |
| 06H | `show_structure` | the structure: "S S R" … and its number | 43H |
| 08H | `show_pcm` | a PCM wave: number and the six-character name B6:BC00 + 6 × value (100 names) | 07H |
| 09H | `copy_memory_show` | Tone Copy's source memory "I" / "C"; a store copies the tone | B3H |
| 0AH | `show_rev_dest` | Reverb Write's destination "I-17" … "C-32" | B6H |
| 0BH | `show_split` | a note name, 0 = C2 (the split point) | 80H |
| 0DH | `show_copy_item` | the Copy page's source item, ten characters | B8H |
| 3CH | `show_plain` | the value as it is | 8EH, 87H, 89H, 8CH, 8DH, 90H … (56) |
| 3DH | `show_plus1` | value + 1 | 8AH, 8BH, 63H, A8H, AAH |
| 3EH | `show_minus50` | value − 50 with sign | 86H, 85H, 4AH, 4BH, 4CH, 4DH … (9) |
| 3FH | `show_minus24` | value − 24 with sign | 84H, 83H |
| 40H | `show_minus12` | value − 12 with sign | 88H, 5FH, 62H, 26H |
| 41H | `show_minus7` | value − 7 with sign | 09H, 0CH, 11H, 22H, 35H |
| 42H | `show_off_plus65` | "OFF" or value + 65 | ABH |
| 43H | `show_minus12_at25` | value − 12 at column 25: **no parameter has it** | – |
| 44H | `show_balance_cc` | "OFF" or the controller 0, 2, 3, 4, 8 … 31 | ACH |
| 50H | `show_name`, L:7A5C | 6 names of 3: "+1" / "-1" / "+2" / "-2" / "+3" / "-3" | 0AH, 20H, 33H |
| 51H | `show_name`, L:7A44 | 2 names of 3: "OFF" / "ON" | 96H, 97H |
| 52H | `show_name`, L:7A50 | 4 names of 3: "OFF" / "(+)" / "(-)" / "A&L" | 03H, 04H |
| 53H | `show_name`, L:7B40 | 3 names of 3: "U" / "L" / "UL": the list has two, value 2 reads the next list's first (`names_chase_mode`) | 82H, 81H |
| 54H | `show_name`, L:7A83 | 3 names of 3: "OFF" / "KF" / "NOM" | 05H |
| 55H | `show_name`, L:7A4A | 2 names of 3: "SQU" / "SAW" | 06H |
| 56H | `show_name`, L:7A6E | 4 names of 3: "TRI" / "SAW" / "SQU" / "RND" | 52H, 56H, 5AH |
| 57H | `show_name`, L:7A7A | 3 names of 3: "OFF" / "ON" / "KEY" | 55H, 59H, 5DH |
| 5AH | `show_name`, L:7A98 | 17 names of 3: "-1" / "-/2" / "-/4" / "0" / "1/8" / "1/4" / "3/8" / "1/2" / "5/8" / "3/4" / "7/8" / "1" / "5/4" / "3/2" / "2" / "s1" / "s2" | 02H, 0FH |
| 5BH | `show_name`, L:7ACB | 9 names of 3: "0.3" / "0.5" / "0.7" / "1.0" / "1.4" / "2.0" / "3.0" / "4.2" / "6.0" | 61H |
| 5CH | `show_name`, L:7AFE | 22 names of 3: "250" / "300" / "350" / "420" / "500" / "600" / "700" / "840" / "1.0" / "1.2" / "1.4" / "1.7" / "2.0" / "2.4" / "2.8" / "3.4" / "4.0" / "4.8" / "5.7" / "6.7" / "8.0" / "9.5" | 60H |
| 5DH | `show_name`, L:7AE6 | 16 names of 3, the first 8 its own, values 8–15 the first 8 of the next list (`names_high_freq`): "63" / "75" / "88" / "105" / "125" / "150" / "175" / "210" / "250" / "300" / "350" / "420" / "500" / "600" / "700" / "840" | 5EH |
| 5EH | `show_name`, L:7B46 | 3 names of 3: "UL" / "ULL" / "ULU" | 8FH |
| 60H | `show_name`, L:7B4F | 2 names of 3: "00" / "100" | 1FH, 30H |
| 61H | `show_name`, L:7B55 | 17 names of 3: "B" / "01" / "02" / "03" / "04" / "05" / "06" / "07" / "08" / "09" / "10" / "11" / "12" / "13" / "14" / "15" / "16" | 92H |
| 62H | `show_name`, L:7B88 | 17 names of 3: "OFF" / "01" / "02" / "03" / "04" / "05" / "06" / "07" / "08" / "09" / "10" / "11" / "12" / "13" / "14" / "15" / "16" | 93H |
| 64H | `show_name`, L:7C28 | 3 names of 6: "B.CH" / "G.CH" / "MdeOff" | A9H |
| 65H | `show_name`, L:7C5E | 4 names of 6: "OFF" / "1" / "2" / "3" | 9EH |
| 68H | `show_name`, L:7BE0 | 3 names of 6: "OFF" / "ON" / "P-Dump" | A7H, 9FH, A0H, A1H, A2H, A3H … (10) |
| 69H | `show_name`, L:7BF2 | 9 names of 6: "WHOLE" / "DUAL" / "SPLIT" / "SEP" / "WHOL-S" / "DUAL-S" / "SPL-US" / "SPL-LS" / "SEP-S" | 7FH |
| 6BH | `show_name`, L:7C3A | 2 names of 6: "UPPER" / "LOWER" | B7H, B9H |
| 6CH | `show_name`, L:7C46 | 4 names of 6: "ALL" / "COMMON" / "PART-1" / "PART-2" | BAH |

Types that no parameter has (from `param_format_tab` and the dispatch L_3BAB / L_3BE1): 07H and 0CH
(empty words of the dispatch), 43H (above), 58H, 59H, 5FH, 63H, 66H, 67H, 6AH. Of these only 59H has a list,
`names_1_2_4_8` (L:7A8C: "1" / "2" / "4" / "8"), which nothing reads [F] [E: no read in the 42 coverage runs]; 58H,
5FH, 66H, 67H and 6AH have the word 0000H in `name_list3_tab` / `name_list6_tab`, and 63H has no word at all
(`name_list3_tab`'s 19 words end at 62H; `show_name` would take the first two characters of `names_off_on`). Two lists are shorter than their values and run
into the next one (53H, 5DH above): the bytes agree with the pages, so it is the lists' layout, not an error [F].

### The pages

A page is a number BEH … FDH (`disp_page`). The six tables, one row per page: the two text numbers
(`page_text_tab`, L:78E0), the page's routine (`page_routine_tab`, L:6A52), the five fields (`page_field_tab`,
B6:B800: a parameter, → a page, – none; its last 17 bytes, FFH for the pages FAH–FDH, are entries, not fill), and the
pages ◁◁, ▷▷ and Exit go to (`page_left_tab`, `page_right_tab`, `page_exit_tab`: B6:B940, B980, B9C0; C8H / D7H as Exit's page stand for C9H / D8H with the upper tone / partial 2:
`page_up`).

| Page | Text 1 (line 1, or its title) | Text 2 (line 2) | Routine | Fields | ◁◁ | ▷▷ | Exit |
|---|---|---|---|---|---|---|---|
| BEH | 67H "   U: ··········" | 2CH " ······  SP ···  Bal=··    L: ··········" | `play_page_draw` | 7F 80 8E – – | – | – | BE |
| BFH | 68H "Edit Menu" | 06H " Patch   L-Tone  U-Tone  P-Name" | `page_patch_head` | →C0 →C8 →C9 →C1 – | – | – | BE |
| C0H | 51H "Patch Edit Menu" | 05H " Control Output  T-Tune  Chase   MIDI" | `page_patch_head` | →C2 →C4 →C5 →C6 →C7 | C1 | C8 | BF |
| C1H | 52H "Patch Name Edit" | 00H "" | `page_name_patch` | 6D – – – – | C9 | C0 | BF |
| C2H | 53H "Control Edit" | 07H "Bend··· AfPB···         Hold···" | `page_patch_head` | 87 88 – 82 – | C7 | C3 | C0 |
| C3H | 65H "Portamento Edit" | 0CH "Time··· Mode···         Port···  Sep···" | `page_patch_head` | 89 81 – 96 97 | C2 | C4 | C0 |
| C4H | 54H "Output Mode Edit" | 08H "Mode···  Rev··· Rbal···  Vol···" | `page_patch_head` | 8A 8B 8C 8D – | C3 | C5 | C0 |
| C5H | 50H "Tone Tune" | 04H "LKey··· UKey··· LTun··· UTun···" | `page_patch_head` | 84 83 86 85 – | C4 | C6 | C0 |
| C6H | 55H "Chase Edit" | 09H "Mode··· Levl··· Time···" | `page_patch_head` | 8F 90 91 – – | C5 | C7 | C0 |
| C7H | 56H "MIDI Channel" | 0AH "TxCH···        SepCH···" | `page_patch_head` | 92 – 93 – – | C6 | C2 | C0 |
| C8H | 66H "·-Tone Edit Menu" | 0BH " Common  Part-1  Part-2  T-Name  T-Copy" | `page_tone_menu_lower` | →CC →D7 →D8 →CA →CB | C0 | C9 | BF |
| C9H | 66H "·-Tone Edit Menu" | 0BH " Common  Part-1  Part-2  T-Name  T-Copy" | `page_tone_menu_upper` | →CC →D7 →D8 →CA →CB | C8 | C1 | BF |
| CAH | 57H "Tone Name Edit" | 00H "" | `page_name_tone` | 39 – – – – | D8 | CB | C8 |
| CBH | 58H "Tone Copy" | 0DH "    Copy ...   from  K-··  ·: ··········" | `page_tone_copy` | B3 B4 – – – | CA | CC | C8 |
| CCH | 59H "Common Menu" | 0EH " Struct  P-ENV   LFO     EQ      Chorus" | `page_tone_head` | →CD →CF →D2 →D5 →D6 | CB | D7 | C8 |
| CDH | 5AH "Structure" | 0FH " Str··· (· · ·)" | `page_tone_head` | 43 – – – – | D6 | CE | CC |
| CEH | 5BH "P-ENV Edit" | 10H "Velo···  TKF···" | `page_tone_head` | 44 45 – – – | CD | CF | CC |
| CFH | 5BH "P-ENV Edit" | 11H "  T1···   T2···   T3···   T4···" | `page_tone_head` | 46 47 48 49 – | CE | D0 | CC |
| D0H | 5BH "P-ENV Edit" | 12H "  L0···   L1···   L2··· SusL··· EndL···" | `page_tone_head` | 4A 4B 4C 4D 4E | CF | D1 | CC |
| D1H | 5CH "Pitch Mod Edit" | 13H "LFOD···         Levr··· Aftr···" | `page_tone_head` | 4F – 50 51 – | D0 | D2 | CC |
| D2H | 5DH "LFO-· Edit" | 14H "Wave··· Rate··· Dely··· Sync···" | `page_lfo` | 52 53 54 55 – | D1 | D3 | CC |
| D3H | 5DH "LFO-· Edit" | 14H "Wave··· Rate··· Dely··· Sync···" | `page_lfo` | 56 57 58 59 – | D2 | D4 | CC |
| D4H | 5DH "LFO-· Edit" | 14H "Wave··· Rate··· Dely··· Sync···" | `page_lfo` | 5A 5B 5C 5D – | D3 | D5 | CC |
| D5H | 5EH "EQ Edit" | 15H " Lf ···  Lg ···  Hf ···  HQ ···  Hg ···" | `page_tone_head` | 5E 5F 60 61 62 | D4 | D6 | CC |
| D6H | 5FH "Chorus Edit" | 16H "Type··· Rate··· Dpth···  Bal···" | `page_tone_head` | 63 64 65 66 – | D5 | CD | CC |
| D7H | ABH "Menu" | 17H " Pitch   Form    TVF     TVA     Init" | `page_partial_menu1` | →D9 →DB →DD →E2 →E7 | CC | D8 | C8 |
| D8H | ABH "Menu" | 17H " Pitch   Form    TVF     TVA     Init" | `page_partial_menu2` | →D9 →DB →DD →E2 →E7 | D7 | CA | C8 |
| D9H | A0H "WG Pitch" | 18H "Cors··· Fine···  KF ···" | `page_partial_head` | 00 01 02 – – | E6 | DA | D7 |
| DAH | A1H "WG Mod" | 19H "LFO ··· ENV ··· Bend···" | `page_partial_head` | 03 04 05 – – | D9 | DB | D7 |
| DBH | A2H "WG Form" | 1AH "Wave···  PCM···: ·····" | `page_partial_head` | 06 07 – – – | DA | DC | D7 |
| DCH | A3H "WG PW" | 1BH "  PW··· Velo··· Aftr···  LFO··· LFOD···" | `page_partial_head` | 08 09 0C 0A 0B | DB | DD | D7 |
| DDH | A4H "TVF" | 1DH "Freq··· Reso···  KF ··· BP ···· Blvl···" | `page_partial_head` | 0D 0E 0F 10 11 | DC | DE | D7 |
| DEH | A5H "TVF ENV" | 1EH "Dpth··· Velo···  DKF···  TKF···" | `page_partial_head` | 12 13 14 15 – | DD | DF | D7 |
| DFH | A5H "TVF ENV" | 1FH "  T1···   T2···   T3···   T4···   T5···" | `page_partial_head` | 16 17 18 19 1A | DE | E0 | D7 |
| E0H | A5H "TVF ENV" | 20H "  L1···   L2···   L3··· SusL··· EndL···" | `page_partial_head` | 1B 1C 1D 1E 1F | DF | E1 | D7 |
| E1H | A6H "TVF Mod" | 1CH " LFO··· LFOD···         Aftr···" | `page_partial_head` | 20 21 – 22 – | E0 | E2 | D7 |
| E2H | A7H "TVA" | 21H "Levl··· Velo···         BP ···· Blvl···" | `page_partial_head` | 23 24 – 25 26 | E1 | E3 | D7 |
| E3H | A8H "TVA ENV" | 1FH "  T1···   T2···   T3···   T4···   T5···" | `page_partial_head` | 27 28 29 2A 2B | E2 | E4 | D7 |
| E4H | A8H "TVA ENV" | 20H "  L1···   L2···   L3··· SusL··· EndL···" | `page_partial_head` | 2C 2D 2E 2F 30 | E3 | E5 | D7 |
| E5H | A8H "TVA ENV" | 10H "Velo···  TKF···" | `page_partial_head` | 31 32 – – – | E4 | E6 | D7 |
| E6H | A9H "TVA Mod" | 1CH " LFO··· LFOD···         Aftr···" | `page_partial_head` | 33 34 – 35 – | E5 | D9 | D7 |
| E7H | AAH "* Init *" | 22H "      Are you sure ? ...    (Enter/Exit)" | `page_partial_head` | – – – – – | – | – | D7 |
| E8H | – | – | `page_none` | – – – – – | – | – | – |
| E9H | 60H "Patch Write" | 23H "    Write to  ·-··.  Sure ? (Enter/Exit)" | `page_patch_head` | B5 – – – – | – | – | BE |
| EAH | 61H "Reverb Write" | 23H "    Write to  ·-··.  Sure ? (Enter/Exit)" | `page_patch_head` | B6 – – – – | – | – | BE |
| EBH | 24H "* Data Transfer *       Select Type ..." | 25H " B.Dump  B.Load  Int~Crd Crd~Int" | `page_none` | →EC →EC →EC →EC – | – | – | BE |
| ECH | 24H "* Data Transfer *       Select Type ..." | 22H "      Are you sure ? ...    (Enter/Exit)" | `page_transfer_sure` | – – – – – | – | – | BE |
| EDH | 01H "              Complete ." | 00H "" | `page_none` | – – – – – | – | – | BE |
| EEH | 27H "MIDI-1   MIDICH  Control  SepCH   Omni" | 00H "" | `page_none` | – A8 A9 AA A7 | F1 | EF | BE |
| EFH | 28H "MIDI-2    After  Bender   Mod    Volume" | 00H "" | `page_none` | – 9F A0 A1 A2 | EE | F0 | BE |
| F0H | 29H "MIDI-3    Hold   Porta   Prog.C   Exclu" | 00H "" | `page_none` | – A3 A4 A5 A6 | EF | F1 | BE |
| F1H | 2AH "MIDI-4  Control Change    Chase  ToneBal" | 00H "" | `page_none` | – – – AB AC | F0 | EE | BE |
| F2H | 33H "Tone/Partial Upper P1                 P2" | 34H "Balance      Lower P1                 P2" | `page_balance` | – – – – – | – | – | BE |
| F3H | 26H "      Int Memory Protected ." | 2EH "    Turn Protect off once ? (Write/Exit)" | `page_none` | – – – – – | – | – | BE |
| F4H | 2BH " Master Tune     Protect         Reverb" | 00H "" | `page_none` | 9D – B2 – 9E | – | – | BE |
| F5H | 00H "" | 00H "" | `page_none` | – – – – – | – | – | BE |
| F6H | 2DH "* Copy *   From ...  To ... (Enter/Exit)" | 00H "" | `page_none` | B7 B8 – B9 BA | – | – | BE |
| F7H | 36H "  ************  Compare  *************" | 00H "" | `page_none` | – – – – – | – | – | BE |
| F8H | 03H "      MIDI  Communication  Error" | 00H "" | `page_none` | – – – – – | – | – | BE |
| F9H | 02H "              Verify Error ." | 00H "" | `page_none` | – – – – – | – | – | BE |
| FAH | 64H "Select Type ..." | 30H " Memory  Panel   Card" | `page_test_head` | →FB →FC →FD – – | – | – | – |
| FBH | 63H "Memory Check" | 31H "W-RAM  ...    T-RAM  ...    Card  ..." | `page_test_memory` | – – – – – | – | – | FA |
| FCH | 62H "    Key = [    ]" | 32H "        Hit any key  ( end= [>]+[EXIT] )" | `page_test_head` | – – – – – | – | – | FA |
| FDH | 00H "" | 00H "" | `page_test_card` | – – – – – | – | – | FA |

E8H and F5H are empty rows. F3H (the protect question), F8H, F9H (two errors) and EDH are shown by the memory and
MIDI code. **Texts** (`text_show`, L:363B): numbers below 50H are 40-character lines at L:6E00 (55 of them: 53 on a
page, also named directly by the message setters; **2FH and 35H, rows of "-", are printed by nothing**); 50H–9FH
16-character titles at B6:BA00, shown at column 24 (30: 25 used, **69H–6DH, rows of "-", by nothing**); A0H–C7H
8-character titles at L:7820, shown at column 32 (12, all used); C8H–FEH records through the pointer table
L:7880, which is 48 times FFFFH: **that path (`text_record`) prints nothing in this version**. The other texts of
the range are named by their one printer in the source (the forms of the first lines, the seven job names, the
value lists).

### The test mode

Entered by PATCH BANK 2 + PATCH NUMBER 6 + EXIT at power-on (`test_mode_enter`; [SN] PDF 10 prints EDIT
in its English column). It is a set of three pages on the ordinary page and key machine; the keys are taken by
the pages' own routines before the key table (`key_down`).

| Test | Keys | What the code does [F] | What it asks of the hardware | Service notes [S: [SN] PDF 10, 11] | Run |
|---|---|---|---|---|---|
| the menu (page FAH) | ▷, ◁ move the cursor over "Memory  Panel  Card", ENTER opens; EXIT does nothing (no page above), SHIFT + EXIT shows the play page; every other key but ▷▷, ◁◁ is ignored | `test_menu_key` | the LCD, the keys | " D-550 Test Mode.  Select Type . . .", the arrow "Flashing" | test-exit, uitest |
| error line at entry | | the first of `reverb_error`, `syn_chip_error`, `chorus_error` that is not 0 is shown for 2 s in place of the banner | the three chips' set-up answers (rows R8, C4 of "The effect chips") | "Reverb Error" → IC9, "Chorus Error" → IC8; "Syn Chip Err !!" is not in the notes | fxrev, fxcho |
| LCD, all dots off | ▷▷ in the menu | `msg_blank`: 80 blanks for 1.5 s | | "All LCD dots cleared for approx. 1 second?" | uitest |
| LCD, all dots on | ◁◁ in the menu | `msg_all_dots`: 80 × FFH for 1.5 s | **the LCD's character FFH must be the full block** ([HD] p. 17: ROM A00) | "All LCD dots light for approx. 1 second?" | uitest |
| Memory: W-RAM | ENTER on Memory; ENTER again repeats, EXIT leaves | `test_wram`: all 8192 cells C000–DFFF: a byte of the firmware's own code and its complement written and read back, the cell's byte put back, interrupts off around each cell | **the work RAM readable and writable in all of C000–DFFF**, the stack and the handlers' cells included | "W-RAM OK displayed?" → IC23 | test-exit, uitest |
| Memory: T-RAM | | `test_tram` → `ram_bank_test` with P0.7 = 0: 16 384 cells at 8000H with P0.6 = 0, then with P0.6 = 1 (BFFFH of the second let off); then `ram_bank_differ`: 55H and AAH at 8000H of the two banks | **the tone RAM: 32 KiB behind the window, P0.6 as its address line 14; every cell keeps what is written at once** (a flash-backed copy must still read back at once) | "T-RAM OK displayed?" → "IC22" (the tone RAM is IC24) | test-exit, uitest |
| Memory: Card | | `test_card`: C3:BFFF bit 1 = 0 → "Not Rdy"; bit 0 = 0 → "Prtcted"; else the tone RAM's test with P0.7 = 1 | **the card's status at BFFFH of its high bank: bit 1 = present, bit 0 = not protected; a card of two banks of 16 KiB** | "Card Not Rdy", with the protect switch on "Card Prtcted", off "Card OK" | uitest: "Not Rdy" (the empty slot reads F8H, as the board model has it); "Prtcted", " OK" and "R/W Err" [F only] |
| Panel (page FCH) | every key shows its name in "Key = [    ]"; CHASE, ENTER, SHIFT turn P0.0, P0.2, P0.1 over; ▷ held + EXIT ends | `test_panel_key`, `test_panel_show`: the names `key_names` | **every key at its place of the matrix (the table above), the three LEDs on P0.0–P0.2** | "Button name appears in Key = [ ]? Three LEDs light?", "CHASE / CHASE, ENTER / MIDI, SHIFT / MONO" | uitest: all 38 names; `make check-fw-keys` |
| Card (page FDH) | ENTER on Card | `card_pattern_test`: 32 761 bytes of the card against the counter 181 … 1, 181 times: "Complete ." or "Data Mismatch / Cancel ..."; then the menu | a card filled by the routine at L:429D, which nothing calls | **no flow chart in the notes**; the CAUTION "Leave card slot disengaged" | uitest: "Card Not Ready" (the empty slot); "Complete ." and "Data Mismatch" [F only] |

A clone passes the test mode if the rows' fourth column holds; the item "Card" cannot be passed on the
instrument either, without a card that only an uncalled routine can write (findings O41).

## MIDI in: from a byte to a change (L:4BE8–51F8)

The code between the receive ring and the cells the engine
reads: the parser, every channel message, the header of an exclusive message. The body of an exclusive message,
the bulk transfers and the transmitter are L:51F9–57FF. Two Roland documents are quoted: **[M50]**, the
"D-50 MIDI Implementation" version 2.00 (Roland's PDF; PDF page = printed page), and **[M550]**, the D-550's
own "MIDI Implimentation" of Jun. 27 1987, version 1.00, in the D-550's owner's manual (PDF 124–128); both read as page images. Where they differ, v1.02 does what
[M550] says. Marks as in the source: "How to read this document" at the top.

### The parser

`rx_read` takes every byte out of the ring and gives it to `midi_byte` (and then to `sep_byte`, the separate
parser of the second channel, below). The parser's whole state is five cells [F]:

| Cell | Holds |
|---|---|
| `rx_status` (FEAB) | 00H = nothing is being received: data bytes are dropped. 80H–EFH = a channel message: the status in the high nibble, **in the low nibble the channel's distance above the basic channel**, (channel − basic) and 0FH, and 0 for every channel when omni is on. F0H = inside an exclusive message whose header has fitted so far |
| `rx_count` (FEAA) | channel message: bit 0 = the first data byte is in `rx_data1`. Exclusive message: the index 0–9 of the header byte to come, then a count of body bytes. 00H at every status byte |
| `rx_data1`, `rx_data2` (FEA4, FEA5) | the two data bytes; inside an exclusive message the command and the body byte that is held back |
| IR_FE31.3 | the status last received is on the basic channel itself (also with omni on) |

- **A status byte** (`midi_status`) clears `rx_count`, so a message that was half received is gone, and stores the
  new status. It is not acted on until its data bytes are there.
- **Running status** is the status staying in `rx_status`: `rx_count`.0 alternates between first and second data
  byte for 8n, 9n, An, Bn, En; under Cn and Dn every data byte is a message [F][E: a run of a short script, notes, a bend and a DT1, with the cells watched].
- **Real-time bytes** F8H–FFH never reach the ring (`rx_int`); FEH (active sensing) sets a flag there.
- **The three marks** that `rx_int` and `rx_ring_put` put into the ring in place of bytes: **FDH** (a system
  common byte F1H–F6H arrived): `rx_status` = 0, so its data bytes are dropped and a running status ends. **FEH**
  (a reception error): `rx_status` = 0, the transfer's error event `xfer_events`.7, and `midi_reset`: controllers and voices
  are reset and the rest of the ring is thrown away. **FFH** (the ring overflowed): the same with the message
  "MIDI Communication Error" first. F7H without a message open only clears `rx_status`.
- **Which channel.** The tests come in this order [F]:
  1. While the page ECH is shown (a handshake transfer: Bulk Dump, Bulk Load) no channel message is taken; a
     status byte that interrupts an exclusive message there is an error of the transfer.
  2. **Notes and pitch bend** (`note_msg`, `bender_msg`): the distance must be ≤ `mono_span`, the number of mono
     channels − 1: 0 in poly mode, so the basic channel alone; in mono mode the channels basic … basic +
     `mono_span`, one voice each ("individual" in [M50] p. 9). Omni on: every channel (distance 0).
  3. **Control changes below 7AH, program change, channel pressure** (`ctrl_channel_test`): the basic channel; in
     mono mode with omni off and the setting Control = G.CH the channel below it ("Global channel is equal to
     basic channel − 1. And if basic channel is 1, global channel is 16"). Omni on: every channel.
  4. **Mode messages** 7AH–7FH (`mode_msg`): the basic channel itself, omni or not, G.CH or not.
  5. **Exclusive messages**: the device ID must be the basic channel (`sysex_device`); omni does not matter.
  A channel message on a channel that is not taken clears `rx_status` (a control change does not), so the data
  bytes that follow under running status are dropped without another test.
- **The second channel** of the key modes Separate and Separate-S has a parser of its own, `sep_byte`
  (L:5B9D–5D04): it is called with every byte after `midi_byte`, works only while
  `key_mode_flags`.0 is set and the page is not ECH, takes 8n, 9n, Bn, Dn, En on the channel `sep_channel` (the
  patch's "MIDI Separate Rcv Channel", or the setting SepCH if that is OFF: `sep_channel_set`) and writes the
  **upper** tone's cells; the basic channel then drives the **lower** tone alone [M550 owner's manual PDF 36: "The
  Basic channel controls the Lower Tone, and the channel set here controls the Upper Tone"]. Its table of
  messages: "Exclusive messages, bulk transfer, MIDI out; the second channel" below.

### The settings the parser reads

The fourteen MIDI functions of [M550] PDF 114 are the bytes 2–15 of `settings` (the working copy of T1:BF00; limits
in the table L:7D8E, defaults in `settings_default_tab`), each identified by the code that reads it [F]:

| Byte | Symbol | Function ([M550] PDF 114) | Values, limit (L:7D8E) | Default | Read by |
|---|---|---|---|---|---|
| 2 | `set_aftertouch` | After Touch | 0 Off, 1 On | 1 | `midi_data1` (Dn) |
| 3 | `set_bender` | Bender | 0 / 1 | 1 | `bender_msg` |
| 4 | `set_modulation` | Modulation | 0 / 1 | 1 | `cc_modulation` |
| 5 | `set_volume` | Volume | 0 / 1 | 1 | `cc_volume` |
| 6 | `set_hold` | Hold | 0 / 1 | 1 | `cc_hold` |
| 7 | `set_portamento` | Portamento | 0 / 1 | 1 | `cc_porta_time` **and** `cc_portamento` |
| 8 | `set_prog_change` | Program Change | 0 / 1 | 1 | `midi_data1` (Cn) |
| 9 | `set_exclusive` | Exclusive | 0 Off, 1 On, 2 Patch Dump | 1 | `sysex_end_rq1`, the body (8b) |
| 10 | `set_omni` | Omni | 0 Off, 1 On | 0 | `midi_status` and nine more; **written by the Omni messages** |
| 11 | `set_channel` | MIDI CH | 0–15 = channel 1–16 | 0 | `midi_status`, `sysex_device`, `mono_span_get` |
| 12 | `set_control` | Control | 0 B.CH, 1 G.CH, 2 MdeOFF | 0 | `ctrl_channel_test`, `mode_poly`, `mode_mono` |
| 13 | `set_sep_channel` | Separate Mode Receive CH | 0–15 | 0 | `sep_channel_set` |
| 14 | `set_chase_cc` | Chase | 0 Off, 1–30 = controller 66–95 | 0 | `cc_chase` |
| 15 | `set_balance_cc` | Tone Balance | 0 Off, 1–28 = controller 0, 2, 3, 4, 8–31 | 0 | `balance_cc` for `cc_tone_balance` |

The order of the bytes is not the order of the function table (Exclusive stands in front of Omni and the channel).

### The channel messages

"Switch" = the function switch of the table above; the MIDI LED (P0.2, `midi_led_on`) is lit by every message of the
table that passes its channel test, **before** the switch is looked at, except by a note off, all notes off,
Local and 62H / 63H. "Not Separate / Separate" = `key_mode_flags`.0.

| Message | Handler | Condition | What it writes | For the main loop | Documents |
|---|---|---|---|---|---|
| 8n kk vv | `midi_data2` → `note_msg` | channel (2) | the velocity is replaced by 0 | `note_basic` with R4 = key, R5 = 0, B = distance | [M50] p. 8 "Note OFF, velocity ignored": as documented |
| 9n kk vv | `note_msg` | channel (2) | – | `note_basic` with R4 = key 0–127, R5 = velocity (0 = off), B = distance | as documented; "Note numbers outside the range 12 – 108 are transposed" is the voice code's |
| An | `midi_data2` | – | `rx_status` = 0 | – | "×": as documented |
| Bn 01 vv | `cc_modulation` | channel (3), switch | `basic_modulation`, `modulation_lower`; not Separate: `modulation_upper` | – (read by `lfo_tick`) | as documented |
| Bn 05 vv | `cc_porta_time` | (3), switch Portamento | vv − (vv × 56 >> 8), i.e. 0–127 → 0–100 (`scale_127_100`), into `basic_porta_time`, `porta_time_lower`; not Separate: `porta_time_upper` | – | as documented; the patch's parameter is not changed |
| Bn 06 vv | `cc_data_msb` | (3); not after 62H / 63H | RPC 0: min(vv, 12) into `basic_bender_range`, `bender_range_lower`; not Separate: `bender_range_upper`. RPC 1: `tune_entry_msb` | `bend_changed`.3 (and .1); RPC 1: see 26 | as documented (no switch) |
| Bn 26 vv | `cc_data_lsb` | (3); RPC 1 only | `tune_entry_lsb`; with both bytes received: `settings`[0] (master tune 0–100) = ((MSB:LSB 14 bits) / 64 − 64, limited to 0–127) scaled to 0–100 | rx_mode.5 (display) | [M550] PDF 124: −50 cent at 00H 00H, 0 at 40H 00H, +50 at 7FH 7FH: holds; the ends are reached at MSB 20H and 60H |
| Bn 07 vv | `cc_volume` | (3), switch | `basic_volume`, `volume_lower`, `volume_upper` (both tones in every key mode) | – | as documented |
| Bn 40 vv | `cc_hold` | (3), switch | bit 6 of vv into rx_switches.1, hold_porta.7; not Separate: hold_porta.6 | `hold_update` at once | as documented (0–63 off, 64–127 on) |
| Bn 41 vv | `cc_portamento` | (3), switch Portamento | bit 6 of vv into rx_switches.3 and as 0 / 1 into `tmp_porta_switch` (**the patch block's offset 41**) | rx_mode.5; `portamento_flags` reads the parameter | [M550] PDF 128 has the offset as "MAIN CH PORTAMENTO SWITCH"; [M50] p. 11 as "Extension (for future)" |
| Bn 62 / 63 vv | `cc_nrpn` | (3) | rx_mode.2: data entry is ignored until 64H / 65H | – | **in neither document** (D1) |
| Bn 64 / 65 vv | `cc_rpn_lsb` / `_msb` | (3) | `rpn_number` low / high byte; rx_mode.2 clear | – | as documented |
| Bn cc vv, cc = the setting Tone Balance | `cc_tone_balance` | (3), setting not Off | vv scaled to 0–100 into `tmp_tone_balance` (patch block offset 33) | rx_mode.5 | [M550]: as documented. [M50]'s "External Control" modes AFTER and MOD do not exist (D2) |
| Bn cc vv, cc = the setting Chase | `cc_chase` | (3), setting not Off; key mode Whole or Dual | bit 6 of vv: the chase function on / off (`chase_from_cc`: P0.0, patch block offset 40) | – | [M550]: as documented. [M50]'s "Pedal Switch" modes P-SFT and PORTA do not exist (D2) |
| Bn 7A vv | `mode_local` | channel (4) | nothing | – | [M50] lists Local; [M550] does not |
| Bn 7B 00 | `mode_all_notes_off` | (4); value 0; **omni off, not mono mode, chase off** | – | `notes_off_all` / `notes_off_lower` | the three conditions are in neither document (D3) |
| Bn 7C 00 / 7D 00 | `mode_omni_off` / `_on` | (4); value 0 | `set_omni`; in mono mode P0.1 | rx_mode.5; `mode_assign_reset` or `mode_notes_off` (notes off) | as documented; not stopped by MdeOFF, as [M50] has it |
| Bn 7E mm | `mode_mono` | (4); Control ≠ MdeOFF; mm ≤ 16 | `mono_span` = 7 for mm = 0 and 9–16, mm − 1 for 1–8, **cut so that the last channel is 16**; rx_mode.0; with omni off P0.1 | `mode_assign_reset` / `mode_notes_off` | the table of [M50] p. 9: as documented; the cut at channel 16 is not in it |
| Bn 7F 00 | `mode_poly` | (4); value 0; Control ≠ MdeOFF | `mono_span` = 0, rx_mode.1 set, .0 clear, P0.1 clear | `mode_assign_reset` / `mode_notes_off` | as documented |
| Cn pp | `midi_data1` | (3); switch; **the play page** (`disp_page` = BEH) | IR_FE39 = pp (bit 6 = card) | `patch_select` at once: what it does and keeps, "A program change" under "Voices" | "Recognized only in play mode": as documented |
| Dn vv | `midi_data1` (L:4CBA) | (3), switch | `basic_aftertouch`, `aftertouch_lower`; not Separate: `aftertouch_upper` | `bend_changed`.2 (and .0) | [M50]'s *2-8 ("Ignored if ExtCont … is 'AFTER'") has no counterpart (D2) |
| En ll mm | `bender_msg` | (2), switch | the word (mm << 9) or (ll << 2), centre 8000H. Poly, or omni on (`bender_store`): `basic_bender_lo` / `_hi`, the first of the eight bender values; not Separate: also the ninth. Mono with omni off (`bender_store_voice`): the value of the voice group = the channel's distance | `bend_changed`.3 / .1 | all 14 bits are kept here; `bender_term_set` uses the top nine: the chart's "9 bit resolution" |
| F0 … F7 | `sysex_begin` … `sysex_end` | device ID = basic channel | below | | |
| F1–F6 | (mark FDH) | – | `rx_status` = 0 | – | "×": as documented |

Differences to the MIDI implementation are listed with both sides in [firmware-findings.md](firmware-findings.md)
(D1–D4); bug B5 is in the same code (after a mode message in a key mode Separate the basic channel's bender value
lands on the upper tone).

**A note on, from the ring to the door of the voice code** (`90 3C 64` on the basic channel, poly mode; every step
[F], the cells [E: the same run]): `rx_read` takes 90H → `midi_byte` (bit 7) → `midi_status`:
`rx_count` = 0, `rx_status` = 90H (distance 0), IR_FE31.3 set. 3CH → `midi_byte` → `midi_data`: a status is there,
`rx_count`.0 clear → `midi_data1`: `rx_data1` = 3CH, `rx_count`.0 set. 64H → `midi_data`: bit 0 set, cleared →
`midi_data2`: `rx_data2` = 64H; 90H → `note_msg`: distance 0 ≤ `mono_span`; velocity ≠ 0: the MIDI LED; R4 = 3CH, R5
= 64H, B = 0; `call !note_basic` at L:4DA8. The bytes wait in the ring for the main loop's next `rx_read` (up to a pass: 7.8–12.8
ms at rest in the cycle mode, row K3); the parser itself needs about 0.1 ms per byte (three bytes from 8005.48 to
8005.69 ms in that run, in the fast mode, about 5 % short of the chip). Nothing in
between waits. What `note_basic` does with the three registers (assignment,
key mode, the chase function) is in "Voices: from a note to a voice"; the transposition into 12–108 is not there:
the key is stored as received and `voice_start` folds it.

### The header of an exclusive message

`sysex_data` adds every byte to `rx_sum` and gives the first ten to one routine each (table L:5094): 41H; the
device ID = `set_channel`; 14H; the command; address MSB, middle, LSB; size MSB, middle, LSB. A byte that does not
fit clears `rx_status`: the rest of the message is ignored and its F7H does nothing. **Which commands are taken
depends on the page:**

| | Outside a transfer | On the page ECH (handshake transfer) |
|---|---|---|
| commands | 11H RQ1, 12H DT1 | 40H WSD, 41H RQD, 42H DAT, 43H ACK, 45H EOD, 4EH ERR, 4FH RJC; 11H is an error; 12H and the rest are ignored |
| address MSB | 00H, 01H (the address word counts from 00-00-00; which addresses have a cell: `addr_to_cell`, next section) | 02H–04H (the memory area; the word counts from 02-00-00); 00H / 01H are an error |
| after the address | DT1: the body (`sysex_body`). RQ1: the size (MSB below 4), then its checksum | DAT: only if the transfer is a Bulk Load (xfer_job = 1) and the address is the one expected (`xfer_addr`), else an error; WSD, RQD: the size |

At F7H (`sysex_end`) the command's routine is called if the message got that far (table L:51BF): **DT1** only asks
for a display refresh: its bytes were stored as they came, each when the next one arrived, and **the checksum is
not tested** (D4; [E: run channels]). **RQ1**: with a right sum and Exclusive not Off the answer is sent
(`rq1_answer`); else nothing. **DAT**: a right sum is the event `xfer_events`.5 for the transfer, a wrong one the
error `xfer_events`.7. The other six set events of a transfer too. An error event on the page ECH makes the unit
send RJC and show "MIDI Communication Error" [E: run bulkerr]. The one way bulk load ("Bulk Load.O") does not use
this parser: it reads the ring itself through a second copy of the status and header code (`load1_read`). **The
bodies, the transfers, the sender and the table of every exclusive message are the next section.**

### Reception errors

The path is three places [F], and the emulator makes both errors of NEC's manual (PDF 160,
4-81) [E: run rxerror; `make check-fw-tools`]:

1. `rx_error_int` (SEF, served before SRF): IR_FE31.0.
2. `rx_int`: reads RXB as always, finds the flag, clears it and stores **the mark FEH in place of the byte**.
3. `midi_status` when the main loop gets to the mark: `rx_status` = 0, `xfer_events`.7, `midi_reset` (all notes off, the
   controllers reset, the ring emptied). No message on the display; the overflow mark FFH has one.

**An overrun needs interrupts off for more than one frame (320 µs) with two bytes arriving.** In the 42 coverage
runs that happens in the init only (the run rxerror sends three bytes at 0.23 s: two overruns, one mark, answered in
the first pass of the main loop; its framing error comes later, `XX!` in the script); no run has an overrun after
the init, also not the run overflow at the full rate of the line (`tick_int` keeps interrupts off for 0.13 ms {e:tick_int.min@overflow} to 0.56 ms {e:tick_int.max@overflow}
[E: run overflow's `--calls`; the cycle mode, the chip's within 1 %]). A framing
error replaces one byte by the mark: a note in progress is cut off with everything else.

## Exclusive messages, bulk transfer, MIDI out; the second channel (L:51F9–5816, L:5B9D–5D04, L:5EF2–604B)

Written from the commented source (`fw/ann/main.asm.ann`, with
the routines L:5960–5990 and L:5A0D–5A4A and the message table L:6BE1–6C24); the evidence for each statement is in
the header named. [M50] is Roland's "D-50 MIDI Implementation" (version 2.00), [M550] the D-550's own in its
owner's manual (PDF 124–128); both were read as page images before the code. Times are the emulator's [E] unless
they follow from the baud rate or are marked [B] (the bench): the cycle mode (the chip's within 1 % on main code)
where a cell says so, else the fast mode, about 5 % short (the legend in `fw/ann/d550.asm.ann`).

### Every exclusive message

All have the frame F0 41 *dev* 14 *cmd* … F7 with *dev* = the basic channel (`set_channel`; tested by `sysex_device`); a DT1 of a Patch
Dump is sent with *dev* = the patch's transmit channel. "Normal" = any page but ECH; "transfer" = the page ECH
after Enter on the Data Transfer page (xfer_job = the job). "Exclusive" is the MIDI function Off / On / P-Dump.

| Message | Received: when taken, what it does | Sent: when | Against [M50] sections 4–9 and [M550] sections 4–8 |
|---|---|---|---|
| **RQ1** 11H | normal, Exclusive not Off, sum right (`sysex_end_rq1`): the cells from the address on are sent as DT1 (`rq1_answer`): only for an address in the temporary area, up to its end 00-03-3F; a size of 0 or of 01-00-00 and more: nothing. Transfer (handshake): an error | never | as both (6.1). [M50] 9.1 "time interval about 20 ms" between the DT1: **5.4 ms of idle line** [B] (one pause of `tx_pause` while the first DT1 is still being sent: "The 20 ms of the documents" below, D6) |
| **DT1** 12H | normal, Exclusive not Off (`sysex_body` → `temp_store`): each byte to the cell of its address when the next byte arrives; the checksum is not tested (D4); at most 256 data bytes, the byte behind them ends the message. Addresses: 00-00-00 … 00-03-3F the temporary area (a value above the parameter's limit is skipped); 00-20-00 with 00 00: patch memory write; 00-40-00 … 00-45-7F on the page "Output Mode Edit" only: the reverb work area. Transfer, handshake: ignored. Transfer, one way load (`load1_*`): into the memory, see below | the answer to RQ1; Patch Dump (`patch_dump`: a patch selected by a key with Exclusive = P-Dump: the temporary area as two DT1 on the patch's transmit channel); Bulk Dump one way (`bulk_dump_oneway`: 136 DT1 from 02-00-00) | 6.2, 5.1, 7.1.1, 8.1.1 as both, with: the system area is in [M550] only (4.1 / 4.6) and in the code; the area 00-40-00 is in neither (D8); no program change in front of a Patch Dump, which [M50] 9.2 draws (D5); a one way DT1 outside the memory area is an error, not "ignored" ([M50] *8-1), and the data sets must follow each other without a gap (D7) |
| **WSD** 40H | transfer, job Bulk Load, Exclusive not Off, sum right, no range agreed yet (`sysex_end_wsd` → `xfer_range_take`): its address and size become the range to load; the unit answers ACK. In another job: an error | Bulk Dump: first message, address 02-00-00, size 02-0F-00 (`bulk_dump`) | 7.2.1 / 8.2.1 as both; that a size whose low byte is 00 is ignored is a bug (B6) |
| **RQD** 41H | transfer, job Bulk Dump, the same conditions (`sysex_end_rqd`): its range is dumped, without an ACK in front. In another job: an error | Bulk Load: first message, the same address and size (`bulk_load`) | 7.2.2 / 8.2.2 as both; B6 |
| **DAT** 42H | transfer, job Bulk Load, Exclusive not Off, address = the one the load is at (`sysex_dat_check`): each byte into the tone RAM as it comes (`memory_store`); at F7H a right sum is the event "data set" → ACK, a wrong one an error | Bulk Dump: up to 256 bytes each, the next after the ACK for the one before (`bulk_dump_loop`) | 7.2.3 / 8.2.3 as both |
| **ACK** 43H | transfer, job Bulk Dump: the dump begins / goes on. In another job: an error | Bulk Load: after an accepted WSD, after every DAT, after EOD | 7.2.4 / 8.2.4. The dumping unit does not wait for the ACK of its EOD ([M50] p. 5 draws one): it shows "Complete ." at once |
| **EOD** 45H | transfer, job Bulk Load, with nothing left of the size: the last ACK, "Complete .". Earlier, or in another job: an error | Bulk Dump: when the size is used up | 7.2.5 / 8.2.5 as both |
| **ERR** 4EH | transfer: an error (RJC, the error page). The data set is not sent again | **never** (its bytes are in the table at L:6C17; no instruction names them) | 8.2.6; [M50] section 9: "It sends RJC and stops the sequence when it receives ERR": so. Not in section 7 of either: so |
| **RJC** 4FH | transfer, handshake: "Cancel ...", the play page, nothing sent. One way load: an error | on every error of a handshake transfer (`xfer_error`) and when Exit ends one (`xfer_cancel`) | 7.2.6 / 8.2.7 and the three notes of [M50] section 9: so |
| any other command | normal: ignored. Transfer: ignored (handshake), an error (one way load) | | |

**With Exclusive Off** no byte behind a header is looked at (`sysex_body`, its first instruction). ACK, EOD, ERR and
RJC have no such byte and work; **DAT, WSD and RQD do not: a handshake Bulk Load cannot work with Exclusive Off**
(the unit waits; a second DAT ends it with an error), a handshake dump and both one way transfers can. The
owner's manual says "Data transfer can be done whether the Exclusive ON or OFF … is selected" (PDF 109):
findings B7 [E: run exoff].

### A data set from the ring to the cell

`F0 41 00 14 12 00 00 00 24 5C F7`: the header as in "MIDI in" (`rx_addr` = 0000H, IR_FE31.7). The byte 24H:
`sysex_body` holds it back in `rx_data2` (FFH before = none) and sets rx_mode.6. The byte 5CH: 24H comes out and
goes to `body_store` → `temp_store` → `addr_to_cell` (C400H, limit index 0, parameter number 0) → `param_store`:
24H ≤ `param_max_tab`[0] = 72, so C400H = 24H [E: at L:530A]; `rx_addr` + 1. F7H: `sysex_end_dt1` asks for a
display refresh. 5CH, the sum, is never stored and never tested.

| Limit | Code | What happens |
|---|---|---|
| 256 data bytes ([M50] *6-2) | `rx_count` wraps → rx_mode.7 | the 256th is stored; the byte behind it may only be the sum; one more sets `rx_status` = 0 (what was stored stays) |
| the end of the temporary area | `addr_normal`: 01C0H–0FFFH have no cell | `rx_status` = 0 at the first such byte; a data set may run across the seven blocks up to there |
| a value above the parameter's limit | `param_store`, `param_max_tab` | that byte is skipped, the address goes on |
| Exclusive Off | `sysex_body` | nothing is stored, the display is not refreshed |
| the sum | — | not tested (D4) |

**What a stored parameter triggers.** `param_store` calls `param_changed` with the parameter number: 00H–3FH
a partial's offset, 39H + a common block's offset, 6DH + the patch block's offset. It acts for eleven patch
offsets only: 18 key mode, 19 split point, 26 bender range, 28 portamento time, 30 reverb type, 34 chase mode,
37 transmit channel (`tx_channel_set`), 38 separate receive channel (`sep_channel_set`), 40–42 the three
switches. **A tone parameter sets no flag:** the partial and common blocks are read when the next note starts
(`tone_values_derive`; sessions 10 / 11 say which values a sounding note takes up). First level.

The address spaces (`addr_to_cell`; "bytes" = the address as hh × 16384 + mm × 128 + ll):

| Address | Bytes | Cells | Where |
|---|---|---|---|
| 00-00-00 … 00-03-3F | 0000H–01BFH | C400H–C5BFH: upper partial 1, 2, upper common, lower partial 1, 2, lower common, patch, 64 each | normal |
| 00-20-00, 00-20-01 | 1000H, 1001H | none: 00H 00H = write the temporary area to the patch memory selected (`sysarea_store`; not for a card patch) | normal; [M550] only |
| 00-40-00 … 00-45-7F | 2000H–22FFH | DC00H–DEFFH, one cell per address, written from two message bytes (low half first) | normal, page C4H only; in neither document |
| 02-00-00 … 03-5F-7F | 0000H–6FFFH from 02-00-00 | the 64 patches, 448 bytes each: T0:8040–BF3F, then T1:8000–B0FF | transfer |
| 03-60-00 … 04-0E-7F | 7000H–877FH | the 16 reverb types 17–32, 376 addresses each = 188 bytes: T1:B100–BCBF, two addresses per byte, **the low half first** (D9) | transfer |

### The two bulk transfers

The four routines are called from the Enter key of the Data Transfer page and return when the transfer is over:
**the main loop stands still meanwhile** (22 s for a handshake dump in the run bulkdump, fast mode): no voice update, no
battery check; the interrupts run, and the parser runs because the wait loops call `rx_read` themselves. On the
page ECH no channel message is taken on either channel.

*Handshake.* A dump and a load each open with their own message, and each takes the other's: two units started in
either order agree.

| Step | Bulk Dump (`bulk_dump`) | Bulk Load (`bulk_load`) | Display |
|---|---|---|---|
| 1 | sends WSD 02-00-00, size 02-0F-00 | sends RQD 02-00-00, size 02-0F-00 | "Waiting ." |
| 2 | waits (`wait_ack_or_rqd`) for ACK (range: everything) or RQD (range: what it asks for) | waits (`wait_dat_or_wsd`) for the first DAT (range: everything) or WSD (range: what it announces) | |
| 3 | per round: a DAT of up to 256 bytes; waits for ACK (`wait_ack`) | sends ACK; per round waits for DAT or EOD (`wait_dat_or_eod`), sends ACK | "Sending" / "Loading", a progress character at place 2EH |
| 4 | sends EOD; does not wait for its ACK | the ACK for the EOD is its last message | page EDH: "Complete ." |

*One way.* The dump (`bulk_dump_oneway`) sends 136 DT1 with two pauses of 25 ms (`tx_pause`, fast mode) in front of each and reads
nothing; the load (`bulk_load_oneway`) reads the ring with a parser of its own (below) until all 8780H bytes have
arrived, in order.

*Every wait and what ends it.* None has a time-out. `xfer_poll` runs the parser, then looks at `xfer_events`:

| Event | Set by | Effect |
|---|---|---|
| bit 7, an error | a mark FEH / FFH of the receive ring; on the page ECH a status byte inside a message, RQ1, a message that does not belong to the job, a wrong sum, a DAT with another address or more bytes than are left, a 258th byte, an EOD too early; ERR; in the one way load every fault of a data set | handshake: RJC is sent; both: the page F8H "MIDI Communication Error" (left with Exit) |
| bit 5, a data set | DAT / one way DT1 complete with a right sum | the load goes on (ACK) |
| bit 4, a range is agreed / running | ACK, an accepted RQD or WSD | the dump starts; a second WSD / RQD is an error; an EOD needs it |
| bit 3, ACK | ACK | the next DAT |
| bit 2, EOD | EOD with nothing left | the last ACK, "Complete ." |
| bit 0, RJC | RJC | "Cancel ...", the play page; nothing is sent |
| bit 1 | **nobody** | would be `xfer_cancel`; cannot happen |
| the Exit key (`exit_key_test`; also the key with the code 1CH) | | handshake: RJC, then "Cancel ..." and the play page; one way: the same without a message |

*The 20 ms of the documents.* Between two DAT there is no pause: the ACK is the pace. The pause routine
`tx_pause` (a counted loop of 25 ms, fast mode) is used once between the two DT1 of an RQ1 answer and of a Patch Dump, twice
in front of every DT1 of the one way dump. It starts when the last byte of the message before is in the transmit
ring, and the ring is still being sent: a byte of a data set is stored in 0.21 ms and sent in 0.32 ms, so a full
data set leaves about 95 bytes = 30 ms in it, and the transmit interrupts stretch the loop to 35 ms. **On the
line the second DT1 of an RQ1 answer follows the first after 5.4 ms** [B: measured 2026-11-27, twelve
answers, 4.7 … 6.0 ms; the emulator's cycle mode 6.1 … 6.8 ms, its fast mode 0 … 1.1 ms (six answers of 448 bytes on its TxD pin, `--txd-log`, the run of 2026-12-07 with the chip's transmitter)]. The same for a Patch Dump
(4.6 … 6.1 ms); in the one way dump 30.8 ms are left (28.2 … 36.7, 136 data sets) [B: the same round]. Receiving
needs no interval: every byte is taken from the ring of 511 bytes as it comes.

*What a transfer that is broken off leaves in the tone RAM.* Everything up to the last data byte received:
`memory_store` / `load1_store` write each byte when the next arrives, before the sum of the data set is known
and before the ACK. A DAT or DT1 with a wrong sum has overwritten its range; the error only ends the transfer.
Nothing is restored, and "Complete ." after a WSD for a part of the memory means that part only.

### MIDI out: the transmitter

**Who fills the ring.** Main code only, through four routines: `tx_msg` / `tx_msg_txch` (a message of the table
L:6BE1: WSD, RQD, the heads of DT1 and DAT, ACK, EOD, RJC, with the device byte put in), `tx_bytes` (the three
address bytes), `tx_byte` (data, sum, F7H). Each first waits in `tx_wait_room` until the ring has room for what
it brings, stores its bytes at `tx_ring`[`tx_wr`], advances `tx_wr` with one instruction and then sets SCM.7.

**How the chain starts and is kept.** `tx_int` (STF) clears SCM.7, and if the ring holds a byte writes it to TXB
and sets SCM.7 again; with the ring empty it leaves SCM.7 clear and the chain rests. The sender's `set1 SCM.7`
then starts it: "By setting the transmission enable state when the transmit buffer (TxB) is empty, a
transmission completion interrupt request is generated" (NEC PDF 158, 4-79). Clearing SCM.7 in the handler does
not cut the frame being sent: "the entire frame of the data being transmitted is transmitted" (PDF 159, 4-80)
[E: SCM = C9H at L:568A, then at L:2759 / 2766 / 276A 49H, TXB, C9H per byte].

**A full ring** (255 bytes): the sender waits in a loop without a limit; main code stands still until the
handler has sent enough, 0.32 ms per byte. The chain runs whenever a byte is in the ring, so the wait ends.

**Can writer and handler meet?** Yes, and without harm, so there is no `di`: the sender writes `tx_wr` and the
ring, the handler `tx_rd` and TXB; each reads the other's index as one byte; a byte is in the ring before the
index that makes it visible moves [F]. No handler writes the ring.

**Everything the unit sends:** the answer to RQ1 (Exclusive not Off; basic channel), the Patch Dump (Exclusive =
P-Dump; a key, not a program change; the patch's transmit channel), the four bulk messages and DAT / DT1 of a
dump, ACK and RJC. **No channel message:** a sender for them exists (L:5655, with a control change sender at
L:5645 in front) and nothing calls it; the patch's "MIDI Transmit Prog. Change" is stored and edited and read
by nothing else (D5, O25). [M550] section 1 lists exclusive messages only.

### The second channel

In the key modes Separate and Separate-S every byte goes to a second parser after the first (`sep_byte`), with
three cells of its own (`sep_status`, `sep_count`, `sep_data1`). Its channel `sep_channel` is the patch's
"MIDI Separate Rcv Channel", or with OFF the MIDI function "Separate Mode Receive CH" (`sep_channel_set`). It
knows nothing of omni or mono mode: a message on its channel that the first parser also takes (omni on, or both
channels equal) acts on both tones. Each message lights the MIDI LED; "switch" = the same function switch as on
the basic channel.

| Message | Condition | Cells | [M50] section 3 (p. 9) | [M550] section 3 (PDF 125 / 126) |
|---|---|---|---|---|
| 8n, 9n | — | a note to `note_sep` with key and velocity, 0 for 8n | "Note OFF, velocity ignored", range 12–108 | the same |
| Bn 01 | switch Modulation | `modulation_upper`, `sep_modulation` | "*3-2 Received if the corresponding function switch is ON" | "Modulation" |
| Bn 05 | switch Portamento | `porta_time_upper`, `sep_porta_time`, scaled to 0–100 | listed | listed |
| Bn 06 | RPC 0 selected, no NRPN | `bender_range_upper`, `sep_bender_range`, at most 12 | "*3-3 RPC# 0 BEND RANGE" | "Data Entry MSB"; RPC table: bender range only |
| Bn 26 | | not taken | not listed | **"Data Entry LSB" listed**; the range's LSB is "ignored" in its table: no difference in effect |
| Bn 07 | | not taken (a key that leads to a `ret`) | chart p. 7: × | not listed |
| Bn 40 | switch Hold | rx_switches.4, hold_porta.6, `hold_update` | listed | listed |
| Bn 41 | switch Portamento | rx_switches.5, the patch's offset 42 | listed | listed |
| Bn 62, 63 | | rx_mode.3: data entry ignored | not listed | not listed (D1) |
| Bn 64, 65 | | `sep_rpn` | listed | listed |
| Bn 7B 00 | — (no test of omni, mono, chase) | the upper tone's notes off (`notes_off_upper`, `keys_clear_sep`) | "ALL NOTES OFF" | "All Note Off" |
| Bn 7A, 7C–7F | | not taken | "Local OFF / ON" listed | not listed |
| Bn cc (External Control), Bn ss (Pedal Switch) | | not taken | "*3-4 AFTER, MOD", "*3-5 PORTA" | not listed (D2) |
| Dn | switch After Touch | `aftertouch_upper`, `sep_aftertouch` | listed; "*3-6 Ignored if ExtCont … is 'AFTER'" | listed, no note |
| En | switch Bender | the ninth bender value, `sep_bender_lo` | listed | listed |
| Cn, An, exclusive | | not taken: the status is dropped | chart: × | not listed |

So v1.02 does what [M550] lists, plus 62H / 63H. `sep_reset` (called when the channel changes, when the key mode
becomes Separate, and by the controller resets) clears the parser and presets the copies D300–D306.

### The one way load's parser

`bulk_load_oneway` does not call `rx_read`: `load1_read` takes the bytes from the ring and gives them to
`load1_byte`, a second copy of the status and exclusive code on the same cells (`rx_status`, `rx_count`,
`rx_sum`, `rx_data2`, `rx_addr`, IR_FE31.7, rx_mode.6 / .7).

| | First parser (`midi_status`, `sysex_*`) on the page ECH | The copy (`load1_*`) |
|---|---|---|
| the same | F0H begins, the header bytes 41H / device / 14H are compared and a mismatch ignores the message; the address word is made the same way; a body byte is stored when the next arrives; 256 data bytes at most; the store itself (`load1_store` is `memory_store` with two other calls) | |
| commands | a keyed table of eight | **12H only**; any other is an error |
| address | 02–04 taken, 00 / 01 an error, 05 and above ignored; a DAT's must be the next expected | 02–04; everything else an error; **must be the next expected** |
| the setting Exclusive | tested for every body byte (`sysex_body`) | **not tested** |
| the checksum | DAT: tested at F7H. DT1 outside a transfer: not tested | **tested** at F7H (`load1_end`) |
| channel messages | dropped on the page ECH | dropped; a status byte inside a message is an error in both |
| a reception error (FEH / FFH) | the error event, and `midi_reset`: voices and controllers reset, the ring emptied; FFH with its message | the error event only |
| the second channel's parser | called (does nothing on the page ECH) | not called |
| an answer | RJC on an error | none |

**Why the copy exists the code does not say** [O: why]. What it makes possible is in the table: a DT1 into the
memory area (which the first parser's table drops on the page ECH), a strict order of data sets, and a load that
ignores the setting Exclusive.

## The effect chips: reverb port, chorus, the set-up (B4:AA00–B0F8)

Written from the commented source (`fw/ann/bank4.asm.ann` B4:AA00–B0F8); the evidence for each statement is at the place named. This range holds
every instruction that writes the reverb port (F800–F804) or the chorus chip (F000–F007), the routine that puts a
new key mode or structure in force (`structure_setup`), and the tables of the three. **It does not hold the code
that turns a parameter into a word:** that is bank 4 from B4:B0F9 and L:604C–66DD: the section
"The effect parameters" below.
**The emulator's model of the gate array was a guess that satisfies the firmware, not evidence,** until the board
model ("How to read this document"), which is the instrument's as measured from the CPU's side; the
runs of the rows below were made again with it, and the rows that had a run with `--ga-fx-busy` (gone: the status is held until read) say what
replaced it. A row below carries
[F] with the instruction for what the firmware does, and [E: cycle mode, option] only for the firmware's reaction
when the model's time is set to the value named (`--ga-fx-int`, `--ga-lcd-byte`, `--ga-fx-resend`,
`--chorus-busy`: "Emulator" below). Times are cycle-mode times of the script `fw/cov/extra/fxtype.txt` (power-on,
patch 1-1 loaded at 8 s, reverb type 6 at 10 s, the upper high EQ frequency 10 at 11 s, the upper chorus rate 16 at
12 s, a note at 13 s; its head says how to run it) unless a run is named.

**The shape.** Both chips are written from a copy in RAM, the *work area*: the reverb chip's 128 program steps as
two words each (`rev_word1` DC00, `rev_word2` DD00, index 2 × step), the chorus chip's 84 registers as one word each
(`cho_word` DE00). Bit 7 of a word's high byte is its mark: clear = "to send". The parameter code stores a word with
the mark clear and clears a flag (`rev_sent` = the first byte of the area, `cho_sent` DEAF); the main loop calls
`reverb_update` and `chorus_update` at the end of its third call in every pass (L:6591, L:6594), and each sends
every marked word, sets the marks and stores FFH in its flag. So the work area is the truth and the chip a copy of
it; a word changed twice between two passes is sent once; **and all marked words go out inside one call, the main
loop waiting in it for the port's answer to each.**

### What the firmware requires of IC28, the reverb chip and the chorus chip

"Run" = the row was seen in a run; "not yet in a run" would mark a row that waits for one (none is left). The last
column is what only the instrument could say, with the answers of the gate array bench (the capture set `2026-11-29/ga-sw`) in each row. Two of the bench's open points are answered here from the
schematic: **P0.3 goes to the reverb chip's pin 22 (INCK), not to the gate array**, and the chip's pin BUSY is its
parity error output (service notes p. 6, p. 13).

**The reverb port**

| # | The firmware requires | The instruction that makes it true [F] | Run [E] | Only the bench can say |
|---|---|---|---|---|
| R1 | **A word is five writes: F800 = step, F801 / F802 = word 1 low / high, F803 / F804 = word 2 low / high, in this order; the write of F804 starts the transfer.** F800–F803 need no answer. **F800 alone is written for every step that has nothing to send:** a call that finds the flag clear writes all 127 step numbers, one every 55 µs, with the four data writes only behind those whose marks are clear | `reverb_update` B4:AE92, AED4, AEDE, AEE6, AEFF; `reverb_init` B4:AE0B–AE23; `reverb_null_word` B4:AE61–AE71 | every run: at 6 MHz F801 55 µs behind F800, then 18.5, 18.5, 40.5 µs; a scan with one word to send: 126 writes of F800 without data; at the set-up's 1.5 MHz 14.6 µs apart (null word) and 20 µs (configuration word) | the order on SCK / SXD; that a write of F800 without data does nothing in the chip (it must not: 126 of them per scan) **Bench [D]** (the capture set `2026-11-29/ga-sw`): sixteen lone writes of F800 start nothing (no INT2 edge, status 00H: G7). **Not measured** (the round of 2026-11-29 dropped it): the clone takes the simplest reading (the firmware cannot tell): the order on SCK / SXD. |
| R2 | **The five bytes of a word have an odd number of ones; bit 14 of word 2 is set; word 1 has 14 bits.** The firmware makes bit 15 of word 2 so (`parity_count`, B4:AEF6–AEFD), from the bytes as they go out | B4:AEDC `and A,#3FH`, B4:AEED–AEFD | every word of every run but the three null words (all zero: even, bit 14 clear) | that the chip tests exactly this [D: `mb87126.md`, 737 of 740 words; a word with wrong parity gets "again"] **Bench [D]** (the capture set `2026-11-29/ga-sw`): a word with bit 15 flipped is answered 01H (G4, G4b, G5a), the three null words too (G6); every right word 02H. |
| R3 | **Every write of F804 is answered: a falling edge on INTE1 (P2.2), with GA_F9BF bit 1 = "go on" or bit 0 = "again" readable when the edge is served.** The edge must stay low for three clocks of the CPU: 0.5 µs at 6 MHz, 2 µs during the set-up (1.5 MHz) [M: NEC PDF 178] | `ga_int` L:26D7 (`ga_status` \|= GA_F9BF), `reverb_update` B4:AF03 / AF07 (`btclr ga_status.1` first, then `.0`); `reverb_init` B4:AE2B (`bt P2.2,$`), B4:AE31–AE3C | every run (the board model: the answer at the next frame start + 25.5 µs, held until read: `ga_int` reads 02H 36–186 µs after F804, 51 µs on average, in the script's run) | what the two bits are in the gate array (latched until read? levels?), what releases INT2, the time from F804 to the edge **Bench [D]** (the capture set `2026-11-29/ga-sw`): **INT2 falls 53.4–59.6 µs (a program word) and 28.6–34.8 µs (a null word) after F804** and stays low until F9BF is read; bit 1 (or 0) is held with it (02H read 3.4 ms and 20 ms after the word); **the read releases INT2 and clears the bits; a write of F800 clears the bits but not INT2** (G3b, three runs). |
| R4 | **No answer, no return.** `reverb_update` waits for either bit without a limit, with interrupts on: the main loop stands, the handlers run on (the LFOs and envelopes move, MIDI fills the ring, no note starts, no display). `reverb_init` waits for P2.2 low without a limit **with interrupts off**: nothing runs. It then waits for bit 1 = 0 without a limit | B4:AF03–AF0B (`br $B4_AF03`); B4:AE2B; B4:AE38–AE3C | a port that never answers (`--ga-fx-int 100000000`, run boot in cycle mode): the unit stands in the set-up's wait for P2.2 (B4:AE2B) from 86.83 ms on, no interrupt is taken, the display stays blank. The update's wait cannot be reached by a slow answer any more (the status is held until read, row R5): it needs an answer that never comes, which no option gives after the set-up | whether INT2 can fail to fall (a reverb chip that does not answer) **Not measured** (the round of 2026-11-29 dropped it): the clone takes the simplest reading (the firmware cannot tell): not provokable without taking the reverb chip off its lines; every one of about 20 words in the round was answered. |
| R5 | **The answer must still be readable when `ga_int` gets to it.** In the update that is the handler's latency: at most 0.66 ms during the set-up (INTE1 has the timers' level 7 until `engine_init`, and `tick_int` takes 0.52 ms at 1.5 MHz in the fast mode, 0.56 ms in the cycle mode), less afterwards. In the set-up the status is read **2.93 ms** after the write of F804 (256 turns of `dbnz` at 1.5 MHz). So either the bits are held until GA_F9BF is read, or the answer is a level of more than 0.66 ms (and the set-up's two tests see nothing: below) | `ga_int`; the levels: `ports_init` L:2266, `engine_init` B6:81B9; B4:AE29 | since the board model the status is held until read, as measured: the set-up's reads at B4:AE31 / AE38 return 02H and then 00H in every run; run fxrev answers the configuration word with "again" without any further option. (The runs with a timed status, `--ga-fx-busy`, are gone with the option.) | **which of the two it is: the first thing to measure** (GA_F9BF read at chosen times after F804 through the monitor) **Bench [D]** (the capture set `2026-11-29/ga-sw`): **held until read** (the first of the two readings): 02H at 3.4 ms and at 20 ms, INT2 low throughout; the set-up's loop for bit 1 = 0 is ended by its own read. |
| R6 | **The port may answer as fast as it likes, and as slowly: nothing but time depends on it.** A call that finds the flag clear costs 8.3 ms for the scan of the 127 steps (55 µs each, interrupts included), and per word sent 123 µs of the firmware's own at 6 MHz (0.73 ms per word in all at 1.5 MHz) plus the time to the answer | B4:AE87–AF18, one turn | `--ga-fx-int` (a fixed answer time in place of the frame rule): 0 µs: all logs' contents as by default, a type's record passes 30.1 / 30.6 ms; the default (the frame rule: 36–186 µs to the handler): 33.0 / 34.7 ms; 250 µs: 50 ms; 1 ms: 106 ms; 4 ms: 326 ms; 16 ms: 1.18 s, and the note sent at 13.0 s starts 792 ms late (the type change of 10.0 s still runs: its second record pass holds the main loop from 12.475 to 13.653 s). The display's seven screens are the same in all six; the 1016 reverb words and 308 chorus registers (924 writes) of the run are the same up to 1 ms, and fewer reverb words go out at 4 ms (980) and 16 ms (766): a fade's word that is stored again before the update gets to it is sent once; at 4 and 16 ms the chorus writes differ too (as many, others) | **the real time per word**: with it the real length of the passes below. On the instrument the pass of the main loop around a reverb type change, or the gap between two words' edges on INTE1 **Bench [D]** (the capture set `2026-11-29/ga-sw`): the answer 29–60 µs after F804 (two words; the time moves by about a frame: the transfer waits for the frame). With it a word costs 123 µs + about 45 µs of waiting at 6 MHz; the board model has this rule, and the run column has its passes. **Not measured** (the round of 2026-11-29 dropped it): the clone takes the simplest reading (the firmware cannot tell): the spread over many words (G2). |
| R7 | **A write of F800 behind every answer, with a value that means nothing** (the status byte in the set-up, the last data byte in the update), 25 µs after `ga_int` in the update, and before the configuration word behind a read of the status | B4:ADFD, AE3F, AE53; B4:AF0D, AF14 | every run | what the write does besides clearing the status bits (below): whether it pulses ERCL, the reverb chip's "Busy reset input" (service notes p. 6) [O: chip: the serial wire is not measured, `system.md` 4.1] **Bench [D]** (the capture set `2026-11-29/ga-sw`): **a write of F800 clears the status bits (the answer's 02H reads 00H behind it) and leaves INT2 low**; it is not needed for the next word (a right word behind a refused one gets 02H without it: G4b); ERCL itself not seen. |
| R8 | **"Again" (bit 0) is acted on in the set-up only.** The configuration word is sent again, at most 255 times; the 256th "again" ends the set-up with FFH. In the update the word is **not** sent again: its marks were set before the first try, and the jump back finds nothing to send (findings B8). So a port that answers "again" to a program word loses that word until its parameter changes | `reverb_init` B4:AE2E–AE35; `reverb_update` B4:AEB6, AEC2 (the marks), B4:AF0D–AF11 | run fxrev (`--ga-fx-resend 4-259`; until the board model also `--ga-fx-busy 5000`): 256 configuration words, "Reverb Error !!" in the test mode; run fxagain (`--ga-fx-resend 300`): B4:AF0D once, the effect log has the words of a run without it | whether the chip ever answers "again" to a right word (noise on SCK / SXD) **Bench [D]** (the capture set `2026-11-29/ga-sw`): every right word of the round got 02H (about 15 words); a refused word is **dropped**, not stored (G5: the step's level unchanged; two runs, the second below the threshold set beforehand): B8 loses a word only when a word is refused. |
| R9 | **A word is never written before the answer to the one in front, with one exception:** the three null words of the set-up, 834 µs apart, unanswered, and the configuration word 3.65 ms behind the third. The first write of the next word (F800) comes 19 µs behind the write of R7 | B4:ADEC–ADF2 (three calls), `reverb_null_word`: no wait but 64 turns | every run | whether the port is still busy with a null word after 0.83 ms; what the chip does with a word of even parity and bit 14 clear (on the instrument the three get "again" [D]) **Bench [D]** (the capture set `2026-11-29/ga-sw`): the first null word is answered 29–35 µs after F804, so the port is free long before the second (834 µs); each null word is refused (01H 3.65 ms behind the third). What the chip does with a word arriving during a transfer: not measured (no SXD). |
| R10 | **How many words, how long.** Power-on: 127 steps in one call, 104 ms at 1.5 MHz (0.76 ms per word). A reverb type's record: 71 steps (39 first words and 55 second words on 71 steps) in one pass, and a type change is two such passes (a silent record first) with the levels faded around them: 256 words in 0.5 s. A patch loaded over MIDI: 344 reverb words and 92 chorus words in 0.9 s. A chorus parameter: 52 chorus words and 12 reverb words (the dry levels) in two passes | `reverb_update` (the loop over 01H–7FH); the writers are outside the range | passes of the main loop: 9.1 ms at rest; **33.0 and 34.7 ms at a type change**, 17.3–21.7 ms through the fades (a scan each); 28.9 ms at the chorus change; power-on 104 ms (0.76 ms per word) | R6: the real time per word. With R6's measured answer, which the board model has: the run column. |
| R11 | **Power-on:** the reverb chip's INCK (P0.3) low for 3.1 ms around the configuration word 00H, 80H, FEH, FFH, 7FH, which is answered by a *polled* INT2 and status; three null words in front, the 127 words of the program behind. The whole sequence, write by write: "Power-on of the two chips" below. **P0.3 is the reverb chip's pin 22, INCK** ("Data latch clock input for initialization"), wired to the CPU and not to the gate array [S: service notes p. 6, p. 13] | `reverb_init` B4:ADD5–AE4E | every run [E: cycle mode] | what the word does besides the frame length [D: `mb87126.md` "Configuration word"]; whether INCK low changes how the port answers; how soon after reset the port and the chip take a word **Not measured** (the round of 2026-11-29 dropped it): the clone takes the simplest reading (the firmware cannot tell): INCK's role besides the frame (G8 dropped). |
| R12 | **GA_F9BF is read in three places and nowhere else:** `ga_int`, the set-up (four reads), `lcd_init` (one, dropped). Only bits 0, 1, 2 are ever tested; `ga_int` ORs all eight into `ga_status` | L:26D7; B4:ADF9, AE31, AE38, AE4F; L:231A | every run (the model returns 0 in bits 3–7) | bits 3–7 on the instrument **Bench [D]** (the capture set `2026-11-29/ga-sw`): **bits 3–7 read 0** (driven: the undecoded F9BE / F9FF read their own low address byte); F97F = F9BF; at rest 00H (bit 2 is not "LCD idle": row L1). |
| R13 | **One edge can stand for two reports** (the LCD's end and a reverb answer): the handler reads the status once and ORs it in; each reader clears its own bit. `reverb_update` clears bits 0 / 1 under `di` so that bit 2 is not lost; **`reverb_init` clears all three** (B4:AE07) and relies on the configuration word's own request, served after its `ei`, to bring bit 2 back | B4:AE8B–AE90; B4:AE07; `ga_int` | run boot: the first `ga_int` behind the `ei` (35 µs) reads 00H: the set-up's own read took the configuration word's report; bit 2 comes back with the first report of an LCD send, after `lcd_init` (row L1) | whether INT2 falls again for a second event while it is still low **Bench [D]** (the capture set `2026-11-29/ga-sw`): **one read returns one report:** with an answer and an LCD end pending the read gives 02H, INT2 stays low, the next read 04H; **INT2 makes a new falling edge for the second report** (EXIF1 set again after the first read; the high time below one sample, 6.2 µs). So one edge never stands for two reports, and `ga_int`'s single read is enough. |

**The chorus chip**

| # | The firmware requires | The instruction [F] | Run [E] | Only the bench can say |
|---|---|---|---|---|
| C1 | **A register is three writes: F007 = its number, F000 = the high byte (the value's bits 11–8), F001 = the low byte, in this order.** Registers written: 80H–BFH, D0H–DFH, C0H, C1H, C4H, C5H, in this order within a call | `chorus_write` B4:B040, B051, B062; `chorus_update` (four loops) | every run: 13.3 µs from write to write, a register every 85 µs in the set-up | (measured: `mb87137.md`, "Write timing": F001 is the write that takes the word over) |
| C2 | **In front of each write F007 is read until bit 7 = 0.** No interrupt. A read costs about 18 µs | B4:B035–B03C, B046–B04D, B057–B05E | every run (the model returns 7FH, as measured: one read per write) | what sets bit 7 [D: never seen set, `mb87137.md`] **Bench [D]** (the capture set `2026-11-29/ga-sw`): never set in 105 reads at 32 phases behind a write, a working cell and an address without storage; **F007 reads 7FH** (the board model has it). S7 cannot be provoked from the CPU's side. |
| C3 | **After 256 reads with bit 7 set the write is given up** (4.5 ms), with what was written before left as it is. The word's mark is already set, so no later pass sends it; the words behind it go out at the next call (findings S7). The set-up's FFH becomes `chorus_error`; the main loop's is dropped | B4:B039 (`inc R6 ; bz`), B4:B069; `chorus_update` B4:AF63 (the mark), B4:AF7B | run fxcho (`--chorus-busy`): each of the four loops left once; "Chorus Error !!" in the test mode | – |
| C4 | **Power-on** (`chorus_init`, at 6 MHz, interrupts on): 176 bytes B4:AD24 → DE00–DEAF, then all 84 registers: 200.9–210.8 ms after reset | B4:AF35 | every run | – |
| C5 | F000–F006 are never read; F002–F006 never written | a search of the operands | – | – |

**The LCD send** (the routines are described in "The main loop and the interrupts" and "Display pages"; here only what the runs of this section add)

| # | The firmware requires | Where [F] | Run [E] |
|---|---|---|---|
| L1 | a write of F87F is answered by a falling edge on INTE1 with GA_F9BF bit 2 = 1, at any time later | `lcd_send` L:2645–2647, `lcd_char_at`, `ga_int` | for the main loop's sends: `--ga-lcd-byte` 0, 400, 1000, 4000 and 20 000 µs (42 bytes: 0 to 0.84 s per line): every screen from the first patch's on the same, in the same order, as with the default 62.5 µs; with 20 ms per byte each a line later. **Not for the power-on's:** `lcd_init` sends 165 µs apart by counted waits with interrupts off (row L5), and from 400 µs per byte on a send starts while the one before still runs, which the model ignores (what a gate array would do then is not measured; at the measured time, 85 µs for one byte, the firmware never does it: after power-on `lcd_service` waits for `ga_status.2` before every send, row L6): the glyph bytes land on line 1 as "#" until the first message overwrites them (400 µs: 16 characters, 1000 µs: 13, 4000 µs: 3) [E: cycle mode, the script's run of 2026-11-29] **Bench [D]** (the capture set `2026-11-29/ga-sw`): a send takes **23 µs + 62.3 µs per byte** (two frames), from F840 to **the last buffer address written**; then INT2 falls with **bit 2, an event flag cleared by the read** (04H, then 00H; at rest 00H). **With the board model:** `lcd_init` runs with interrupts off, its last send's report waits in the gate array and `ga_int` takes it behind the `EI` at L:2109; the two `message_show` calls of the init find no bit 2 and send nothing (row 2 of the housekeeping's Step 0) [E: run boot] |
| L2 | `lcd_service` sends only when bit 2 has been seen; `message_show` waits 25 + 12.5 ms and then goes on; **`lcd_char_at` waits without a limit** (a bulk transfer stops there if the edge never comes) | "The main loop and the interrupts", "Display pages" | as described there; no new run **Bench [D]** (the capture set `2026-11-29/ga-sw`): a full line (41 bytes) arrives exactly; a send whose middle bytes were not written since the last one showed two wrong characters (`system.md` 4.1); the firmware never sends such a buffer (row L3) [F]. |

**What the table says before the bench does.** (1) The firmware's two users of the status disagree unless the bits
are held: the update needs bit 1 *set* when the handler reads the status up to 0.66 ms after the edge, the set-up
reads it 2.9 ms after the word, tests bit 0 and then waits for bit 1 *clear*. A status that is latched at the answer
and cleared by the read of GA_F9BF satisfies both without any time; a level needs to be longer than 0.66 ms, and
then the set-up's test for "again" can only work if the level lasts 2.9 ms. The bench decided for the first
(below). (2) No time of the port is a requirement of the firmware; the
real time per word is a property of the instrument's *sound* (how long a patch change holds the main loop), which
the clone should match, not a condition for the firmware to run. (3) For the clone's port: answer every word with
"go on"; "again" is safe for the configuration word only (R8).

**After the bench (the gate array bench's software-only round, the capture set `2026-11-29/ga-sw`).** (1) The first reading of
the paragraph above holds, with one refinement: the answer is held until F9BF is read, and INT2 and the status
bits are two things: the read releases INT2 and clears a bit; a write of F800 clears the bits only. (2) The port's
answer comes 29–60 µs after F804, waiting for the frame; the passes of the main loop are near the emulator's
default. (3) The gate array presents one report per read and pulls INT2 low again for the next: R13's case cannot
lose a report. (4) Bit 2 is an event flag (set at a send's end), not a level; the emulator's board model
(`d550.cpp`) has all four, and the power-on's first send gets through with it
(row L1).

### Power-on of the two chips

One account of the two calls that "Power-on: the EPROM's half" has as two rows (`devices_init` → L:27F3 → `reverb_init`;
L:27E6 → `chorus_init`). Times from reset in cycle mode [E: run boot with `--cycle --watch` on the ports, with the board model; the rows from 87.66 ms on from
the run of 2026-12-06 with `--mark`, the emulator aligned with the clone, which makes each reverb word about 4 µs longer; up to 87.66 ms nothing moved]; the fast
mode's times of that table are 4–12 ms earlier (69.7–180.7 ms and 188.5–198.0 ms for the two calls).

| Time | Site | Write or wait | |
|---|---|---|---|
| 73.50 ms | L:27F6 | P0 = 28H | bank 4; P0.3 high since `ports_init` (0.38 ms) |
| 73.54 ms | B4:ADD5 `reverb_init` | `di`; LA32 E702 = 00H, E703 = 00H | the LA32's control registers 1C2, 1C3; why here [O: why]; fCLK = 1.5 MHz for all of the reverb's set-up |
| 73.6–78.3 ms | B4:ADE8, ADEA | 512 bytes B4:AB24 → DC00–DDFF | the reverb work area's image: every word marked "to send" |
| 78.40, 79.23, 80.06 ms | B4:AE61–AE71, three times | F800 = F801 = F802 = F803 = F804 = 00H, 14.6 µs apart; then 64 turns of `dbnz` | three null words, 834 µs apart, no answer waited for |
| – 83.78 ms | B4:ADF7 | 256 turns of `dbnz` | 2.9 ms |
| 83.78 ms | B4:ADF9, ADFD | GA_F9BF read (01H: the null words were refused, as on the instrument [D]); F800 = that byte | the status dropped; the lone write of F800 (row R7) |
| **83.81 ms** | B4:AE01 | **P0.3 = 0** | the reverb chip's INCK low |
| 83.83 ms | B4:AE07 | `ga_status` = 00H | all three collected bits |
| 83.84–83.92 ms | B4:AE0B–AE23 | F800 = 00H, F801 = 80H, F802 = FEH, F803 = FFH, F804 = 7FH, 20 µs apart | **the configuration word**: step 00H, word 1 = FE80H, word 2 = 7FFFH |
| – 86.85 ms | B4:AE29, AE2B | 256 turns; then wait while P2.2 is high | no limit; interrupts are off, so the edge only sets EXIF1 |
| 86.85 ms | B4:AE31, AE35 | GA_F9BF read (02H): bit 0 set → back to B4:AE09 (the word again) | at most 255 repeats; the 256th: B4:AE4F: GA_F9BF read, F800 written, P0.3 = 1, EXIF1 cleared, A = FFH → `reverb_error`, and nothing more is sent until the main loop's first pass |
| 86.87 ms | B4:AE38, AE3C | GA_F9BF read until bit 1 = 0 (00H: the read at AE31 took the report) | no limit |
| 86.90 ms | B4:AE3F | F800 = the status byte | the lone write |
| **86.91 ms** | B4:AE43 | **P0.3 = 1** | INCK was low for 3.11 ms |
| – 87.66 ms | B4:AE47 | 64 turns | |
| 87.66–192.59 ms | B4:AE49 → `reverb_update` | P0.3 = 1 again; `ei` at B4:AE90 (the first `ga_int`, for the configuration word's request still in EXIF1, 35 µs later: it reads 00H); the steps 01H–7FH, each F800, F801, F802, F803, F804 and its answer | 127 words, 0.76 ms each; `rev_sent` = FFH at 192.06 ms; A = 00H |
| 192.6 ms | L:27FC | P0 = 08H | back in `devices_init`: `reverb_error` = A |
| 192.8–200.8 ms | `engine_init` (bank 6) | | 6 MHz from here; `rev_sent` = 00H again at 200.70 ms (B6:8318) |
| 200.96 ms | B4:AF35 `chorus_init` | 176 bytes B4:AD24 → DE00–DEAF | the chorus work area's image; interrupts on |
| 201.4–210.8 ms | `chorus_update` | 84 registers: F007 = number, F000 = high byte, F001 = low byte, 13.3 µs apart, each write behind a read of F007 with bit 7 = 0; a register every 85 µs (more where an interrupt falls in) | 80H–BFH, D0H–DFH, C0H, C1H, C4H, C5H; `cho_sent` = FFH; A = 00H → `chorus_error` |
| the first pass of the main loop, about 0.3 s | L:6591 | `reverb_update`: a scan (the flag is 00H from `engine_init`) that finds every mark set, unless the set-up failed: then all 127 words go out here, at 6 MHz | |

**What must be true at power-on, then:** the gate array and the reverb chip accept writes 73 ms after reset at the
latest; three words without parity, 0.83 ms apart, do no harm; INCK low for 3.1 ms around one word; INT2 falls
after that word and the status shows bit 0 clear and, when read again, bit 1 clear; then 127 words, each answered.
The chorus chip accepts its 84 registers at 200 ms. Neither set-up is repeated: a chip that is not ready then stays
unset (the reverb gets its program in the first pass anyway, without the configuration word; the chorus gets its
registers at the first patch's set-up, but for any that was given up).

### Who can meet whom

The two updates and `structure_setup` are main code; `ga_int`, `la32_int` and the timer handlers run against them
with interrupts on. For every cell with a writer on one side and a reader on the other:

| Cell | Main code | Handler | Single instruction? Harm? |
|---|---|---|---|
| `ga_status` bits 0 / 1 | `reverb_update`: both cleared by `mov A,#0FCH ; and A,ga_status ; mov ga_status,A` (B4:AE89–AE8E); tested and cleared by `btclr` (B4:AF03, AF07) | `ga_int`: `ga_status` \|= GA_F9BF (three instructions, interrupts off) | the clear is three instructions and stands under `di` (B4:AE8B–AE90): without it a report of the LCD between the read and the store would be lost (bit 2), and `lcd_service` would never send again. `btclr` is one instruction. No harm |
| `ga_status` bit 2 | `reverb_init`: `mov ga_status,A` with A = 0 (B4:AE07), interrupts off | `ga_int` | interrupts are off; the bit is lost on purpose or by oversight and comes back with the next report (row R13). `lcd_send` / `lcd_char_at` clear it with `clr1` |
| `rev_word1`, `rev_word2`, `rev_sent`, `cho_word`, `cho_sent` | every writer and both updates | none [E: no access from a handler in any run] [F: no operand in a handler] | main code on both sides: nothing can meet; the `di` / `ei` around each store guard nothing (findings O31) |
| `voice_busy`[0 … 15] | `structure_setup` ORs the 16 bytes in a loop (B4:AA24), again and again until the sum is 0 | `la32_int` clears one bit per arrival | single byte reads; a bit cleared behind the read only costs one more turn |
| `key_mode_now` (the key mode in force) | `structure_setup`: one `mov` (B4:AA32) | `la32_int`, `penv_tick` (timer 1) read it | one byte; all voices are silent and their ramps have arrived when it changes |
| `partial_voice_ptr` (word) | `structure_setup`: **two stores**, high byte first (B4:AA89, AA8E), interrupts on | `la32_int` reads the word to find a partial's voice | can be read half written. No harm, by the table's address: all four rows of `partial_voice` (L:0171, 0191, 01B1, 01D1) have the same high byte, so the half-written pointer is the old row. (`voice_partials_ptr`, whose rows do differ in the high byte, is read by main code only.) An interrupt can arrive there at all only for a PCM wave that reaches its end: the ramps have all arrived |
| `la32_ctrl_lo`[2 × n] | `structure_setup` presets all 32 (B4:AACB …) | `la32_int`'s end-of-wave path writes the byte back to the LA32 | one byte each; what the preset holds: findings O10, O29 (no audible effect: the partial is silent) |
| LA32 control 1C0 / 1C1 (E700, E701) | `structure_setup`: two writes (B4:AA96, AA9E) | `la32_int` writes other registers of the LA32 | each a single write; between the two the LA32 has the new 1C0 with the old 1C1 for a few microseconds, with every partial silent [O: chip: whether the LA32 minds; the instrument does this at every structure change, and the clone's LA32 core runs the same writes] |
| `tone_ring_bits`, `smooth_group_swap`, `structure_upper_now`, `structure_lower_now`, `voice_partials_ptr`, voices_sounding | `structure_setup` | none: `smooth_write`, `partial_ctrl_set`, `voice_loop`, `voices_silence_all` are main code | – |

### The work areas

The source has each area at its symbols (`rev_word1`, `rev_word2`, `cho_word` in `d550.inc`) and each image word by
word at `rev_work_image` / `cho_work_image` (`fw/ann/bank4.asm.ann`); this is the summary across them.

**Reverb, DC00–DDFF** (`rev_word1` {256}, `rev_word2` {256}): for step n = 00H–7FH, DC00 + 2n = word 1 (the 14-bit
address: `mb87126.md`, "Register writes"), DD00 + 2n = word 2 (the coefficient: bits 13–12 exponent, 11–0
mantissa); bit 15 of each = "sent". Bit 14 and the parity are made at the port, not kept. **Step 00H is never sent
by the update** (the loop runs from 01H): its four bytes are `rev_sent` (DC00: 00H = something is marked, FFH =
nothing), one unused byte and the two unused bytes DD00 / DD01; the chip's step 00H gets the three null words and
the configuration word of the set-up, nothing else. Writers [E: the runs' access counts]: `reverb_init` (the image),
`reverb_update` (marks and flag), the parameter code (38 instructions for word 2, two for word 1: a reverb type's
record through L:60FB / L:6100), `engine_init` B6:8318 (`rev_sent` = 0: a second scan in the first pass, which finds
every mark set), `reverb_work_store` (below), the chip test, the memory test. Readers: `reverb_update` only.

**The image B4:AB24–AD23** (`rev_work_image`, 512 bytes, copied at power-on): all 256 words with bit 15 clear, so
the set-up sends all 127 steps. Its words are **the silent record** (the seventeenth record of the reverb types'
table, B4:A228, which the type change loads between two types: its 39 first words are a type's step addresses
like every record's, its 55 second words, the coefficients, are all 0000H) on the
steps a type owns, except step 01H's first word (0000H, the record has 0040H), **and the fixed part**: the first
words of the 89 steps no type writes (65 of them not 0: small numbers 0001H–0038H, the scratch cells of the dry
path), and fourteen second words that no list of this range's tables names: 2200H at steps 01H, 10H, 20H, 30H,
36H, 41H, 50H, 5FH, 70H, 76H (exponent 2, mantissa 200H: × 1.0), 2400H at 37H, 77H (× 2.0), 37FFH at 39H, 79H. Which of
the fourteen the parameter code replaces: "What the first patch replaces of the two power-on images" below.

**Chorus, DE00–DEAF** (`cho_word` {168}, `cho_sent` DEAF): word i = 00H–53H at DE00 + 2i, twelve bits, bit 15 =
"sent"; i = 00H–3FH registers 80H–BFH, 40H–4FH D0H–DFH, 50H / 51H C0H / C1H, 52H / 53H C4H / C5H. DEA8–DEAE are
unused, DEAF is the flag. **The image B4:AD24–ADD3** (`cho_work_image`): 80H–8FH and 90H–9FH = 000 000 018 00C 000
000 026 05F 428 428 000 000 7FF 7FF EB6 DD9 (the second block with the gains in +A / +B: 000 000 428 428), A0H–AFH
and B0H–BFH = 428 at +8 / +9 (A0) or +A / +B (B0), D65 C87 at +E / +F, else 0; D4H = D6H = DCH = DDH = 7FFH; all
others 0. (In `mb87137.md`'s terms: delay LFO rates 18H / 0CH, depths 26H / 5FH, taps −330 and −551 samples in the first
blocks. The chip runs with it from 210 ms until the first passes of the main loop have sent the restored patch's
words, 366–409 ms after reset [E: run boot, cycle mode, the board model]. A patch writes 800H where the image has 7FFH in D4H, D6H, DCH and DDH [F: `cho_index_lower` / `cho_index_upper`] [E: the script's run].)

**DC00–DEFF from outside: findings D8, O27, S6.** A DT1 to 00-40-00 … 00-45-7F on the page "Output Mode Edit"
(`reverb_work_store`) writes these 768 cells raw, two message bytes per cell. With this
layout that is: any word of the reverb program and of the chorus registers, with its mark (bit 7 of the odd cell:
clear = send), and the two flags (the cell 00-40-00 = `rev_sent`, the cell 00-45-2F = `cho_sent`). So a message that
stores a word with the mark clear and then 00H into the flag makes the next pass send it: **a door for loading
reverb programs and chorus settings from a computer while the unit plays**, which is what the type editing of the
D-50's reverb needed at the factory [O: why: the purpose; the mechanism is F]. DEB0–DEBF are unused by the firmware
[E: no access in any run but the memory test]; DEC0–DEFF hold the chip test's copy of the vector slots (E:008B),
so the upper end of the address range reaches RAM that only the chip test uses.

### A word from the parameter to the port (at first level; the parameter code's own account: "The effect parameters" below)

*An EQ coefficient: the upper tone's high EQ frequency set to 10 (1.4 kHz)* (`F0 41 00 14 12 00 01 27 0A 4E F7` at
11.0 s of the script). Common block offset 39 (27H; both MIDI implementations print "Low EQ Frequency 0–21" there, with the high band's 22 values: findings D12) of the
upper tone is `tmp_upper_common` + 27H = C4A7. `effects_update` compares the three bytes from there (frequency, Q, gain)
with `hf_upper_now` (L:62E5), copies them (L:62F9: 0AH, 00H, 0CH), clears the high half of eq_state_upper and calls `eq_high_upper`,
which works through its states in six passes [F] [E: the store's instruction; the times with the board model]:

| Pass, time | eq_state_upper | Stored (instruction) | Sent by `reverb_update` in the same pass |
|---|---|---|---|
| 11.0088 s | 80H | the gain's first step silenced: 0000H (`eq_null_word`) → DD64 / DD65 = step 32H (B4:B195 / B19A); `rev_sent` = 0 (B4:B1A6) | step 32H: F800 = 32H, F801 = 05H, F802 = 00H, F803 = 00H, F804 = C0H |
| 11.0248 s | 10H | the record B4:8000 + 240 × 10 + 20 × 0 = **B4:8960**, ten words → DD00 + `eq_hi_upper_steps`[0 … 9], the ten reverb steps that table names (B4:B159 / B15E); then the gain record's second word (B4:95A0 + 4 × 12 + 2: 232BH) → step 33H (B4:B195 / B19A) | in the order of the steps, 24H first; **step 28H: F800 = 28H (B4:AE92), F801 = A2H (B4:AED4), F802 = 3DH (B4:AEDE): word 1 = 3DA2H, the step's address, as it was; F803 = F1H (B4:AEE6), F804 = DBH (B4:AEFF): 1BF1H with bit 14 set and bit 15 = the parity** |
| three passes | 20H, 30H, 40H | nothing | nothing (no scan: the flag is FFH) |
| 11.0716 s | 00H | both gain words: 0000H, 232BH → steps 32H, 33H | steps 32H, 33H |

So the table word reaches the port unchanged but for bits 14 and 15; the order of the stores is the step list's,
the order on the wire the step numbers'. The gain 12 (0 dB) has 0000H as its first word.

*A reverb coefficient: reverb type 6* (`… 00 03 1E 05 …` at 10.0 s). Patch block offset 30 (1EH; "Reverb Type 0–31
(1–32)") = `tmp_reverb_type`; the state machine of `rev_type_state` (`reverb_type_step`, L:6131, seven states, one per pass): the levels faded in four passes, two cells zeroed (`rev_input_off`), **the silent record** B4:A228 loaded
(`reverb_record_load`: 39 first words into DC00 + L:6078[i], 55 second words into DD00 + L:609F[i]), sixteen passes, then
`reverb_type_load` with the type (below 16: B4:9668 + 188 × type = B4:9A14; else the tone RAM's record through `patch_bank_select`),
eleven passes of fading in. Step 02H: the silent record sends F800 = 02H, F801 / F802 = FEH / 3FH, F803 / F804 =
00H / 40H at 10.116 s (word 2 = 0000H: bit 14, parity 0); the type's record sends **F801 / F802 = 60H / 3FH (the
record's second word 3F60H, L:60FB / L:6100), F803 / F804 = 00H / E2H (its fortieth word 2200H at B4:9A62, L:6118 /
L:611D, with bit 14 and the parity)** at 10.296 s [E].

*A chorus register: the upper tone's chorus rate set to 16* (`… 00 01 2B 10 …` at 12.0 s). Common block offset 43
(2BH; "Chorus Rate 0–100") = C4AB; `effects_update`'s neighbour copies the four chorus bytes to `cho_type_upper_now` … (L:6396: type
00H, rate 10H, depth 35H, balance 30H) and bank 4's chorus code (`chorus_upper`, B4:B70D) stores the type's words
again through `cho_store_lower` / `cho_store_upper` (B4:B9C2 / B9C7, into `cho_word` + the tables B4:B6C9 / B6EB) and clears
`cho_sent` (B4:B9A4). `chorus_update` sends 40 registers in that pass and 12 in the next: 88H, 89H, 8BH, 90H–97H,
99H–9FH, A8H, A9H, ABH, B0H–B7H, B9H–BFH, D6H, DAH, DDH, DFH; **register 92H (the first delay LFO's rate in the
upper tone's first block, `mb87137.md`): F007 = 92H, F000 = 00H, F001 = 01H** [E]. Twelve reverb steps go with it
(the dry levels behind the chorus balance: the writer stores all of the tone's level words whichever changed).

**`mb87126.md` and `mb87137.md` from the inside.** Those two documents were written from sweeps and dumps. What
this range confirms gets [F] there; what it corrects: what P0.3 switches is the reverb chip's pin 22
(INCK) [S]; F800 is the step number, not a unit select; the configuration word's "usual handshake" is a
poll of P2.2 with interrupts off, the status read 2.9 ms after the word. The level rows, the EQ tables and the
chorus registers' layout are checked against the parameter code in `mb87126.md` ("Checked against the parameter
code") and `mb87137.md` ("Register layout, checked against the parameter code").

### The patch set-up (`structure_setup`, B4:AA00)

`structure_setup`'s header (`fw/ann/bank4.asm.ann`) has it step by step with its times. In short: called by `effects_update`
when the key mode or a structure differs from the one in force, it takes all 16 voices down and waits without a
limit for every ramp's arrival, stores the key mode and the two structures in force, makes the row from the two
structures' ring bits and with it the pointers into `voice_partials` / `partial_voice`, **the LA32's control
registers 1C0 / 1C1** (`la32_pair_tab`) and `smooth_group_swap`, and sets up the four partials' CTRL words (two
slips without audible effect: findings O10, O29).

## The effect parameters: from a byte to the chips' words (B4:B0F9–BABA, L:604C–66DD)

Written from the commented source: `effects_update` and
its routines in the main area, the EQ, level and chorus routines of bank 4, with their tables in B4:8000–A9FF. The
section above has the two ports and the work areas; this one has what feeds them. **Every formula of this section
is also a program, `model/tools/fxparam.py`, and `make check-fw-fxparam` compares it with an emulator run**: the
run fxparam sets every effect parameter to several values in the key modes Dual, Whole, Whole-S and Split, and at
105 times at which every machine is at rest all words the parameter code stores (39 first words, 121 second words
of the reverb chip, 68 chorus registers) are the ones the program makes of the parameter bytes: 23 752 words, 0
differ; the check fails on each of seven formulas made wrong on purpose. Times are cycle-mode times [E: cycle
mode]; where a pass sends words to the reverb port, the port's answer is in the number: the board model's, the instrument's as
measured (the next frame start + 25.5 µs), and the statement for another port is "the firmware's part + words ×
the port's time" (requirements row R6).

**The shape: compare, copy, call.** `effects_update` (L:6277) is the main loop's third call (L:2806, bank 4
selected), behind the key scan and `rx_read`, in front of the voices. Nothing that changes a parameter (a DT1, the
panel, a patch load, a controller) leaves a flag: every pass compares the bytes of the temporary area with a copy
"in force" (`structure_upper_now` … `total_vol_now`, `volume_now`), and for every group that differs it copies the
bytes and calls the group's routine, which stores words into the work areas and clears `rev_sent` / `cho_sent`
(`reverb_request`, `chorus_request`). At its end it steps a running chorus machine and calls `reverb_update` and
`chorus_update`, which send what is marked. So a change is at the chip at most one pass later; a byte changed and
changed back between two passes is not seen; and `engine_init` fills the copies with FFH (B6:831E–8323; structure and key mode 00H), so the
first pass after power-on acts on every group [F] [E: run boot]. In that first pass `level_word_265` and
`rev_output_levels` still see the balances FFH: the doubled index wraps and reads FFFFH from the fill behind
`level_tab_265` (B4:A73C / A740); the patch's balances replace those words within 6 ms (0.3445 / 0.3473 / 0.3490 s),
and no word FFFFH is sent [F] [E: run boot with `--watch A642-A9FF:r` and `--fx-log`, cycle mode, the chip's within 1 %]
(findings O51; the fill's comment in `fw/ann/bank4.asm.ann`).

**Limits.** The effect code limits no byte. A DT1 is limited before it is stored (`param_store`:
`param_max_tab` holds one maximum per parameter, eleven for the common block's offsets 37–47 and five for the
patch block's 29–33 [F: the bytes]; a value above its maximum is dropped [E: a DT1 with Q = 10, chorus
type 9, output mode 5: nothing is stored]). A byte that reaches the temporary area another way (a patch of the
memory or a card) indexes the tables as it is.

### Every parameter, from its byte to the words

"Store" names the instructions that write the two bytes of a word into the work area (low byte / high byte); a
step is a program step of the reverb chip (its second word unless said), a register one of the chorus chip.
Roland's names and ranges: [M: D-50 MIDI impl. p. 10 / 11; D-550 MIDI impl., owner's manual PDF 127 / 128].

| Parameter (byte of the temporary area) | Compared at, copy in force | Routine | What is stored | Store |
|---|---|---|---|---|
| Key mode (patch 18, `tmp_key_mode`) | L:627E, `key_mode_now` | `structure_setup`, `out_mode_levels` | the 14 words of the output mode's row below. Whole and Whole-S (`and #0FBH` = 0) are one case for all effect code: all 16 voices play the upper tone, and the lower voices' EQ, chorus and partial levels are made from the upper tone's bytes | below |
| Output mode (patch 29, `tmp_output_mode`) | L:62D2 and L:669F, `out_mode_now` | `out_mode_levels`: `chorus_levels`, `rev_input_full`, `rev_output_full` | steps 1FH, 20H, 21H, 5FH, 60H, 61H (dry levels and chorus return: by mode and key mode, next table); 7EH, 7FH (reverb input) and 75H, 34H, 35H, 74H (reverb output) by the mode's row of `rev_io_fac`; the chorus registers' gains | B4:B5F3 / B5FC, B4:B615 / B61E; B4:B693 / B69C |
| Reverb type (patch 30, `tmp_reverb_type`) | L:6516, `rev_type_now` | `reverb_type_step` (the machine below), `reverb_type_load` | 39 first words and 55 second words of the type's record (`rev_type_tab` + 188 × type for 0–15; B100H + 188 × (type − 16) of the tone RAM or the card for 16–31) on the 71 steps of `rev_record_steps1` / `rev_record_steps2`, unchanged | L:60FB / 6100 (first words), L:6118 / 611D |
| Reverb balance (patch 31, `tmp_reverb_balance`) with the setting "Reverb" (`set_reverb`) | L:6681, `rev_bal_now` = the balance (setting 3), >> 1 (2), >> 2 (1), 0 (OFF) | `rev_output_full` → `rev_output_levels` | with w = (fade × balance) >> 8 (fade = FFH at rest): steps 75H, 34H, 35H, 74H = `level_tab_265`[(row factor × w) >> 8]; steps 76H, 36H = `level_tab_265`[d], d = 100 up to a balance of 50, then 100 − 2 × (balance − 50). **The reverb rises over the whole range; the direct sound is whole up to 50 and falls to 0 from 50 to 100** | B4:B693 / B69C; B4:B6B0, B6B4 / B6BC, B6C0 |
| Total volume (patch 32, `tmp_total_volume`) and the volume controller (`volume_upper`, Bn 07H) | L:66B2, `total_vol_now`; L:66CE, `volume_now` | `volume_words` | v = volume × ((total volume × 255) / 100), 0 … 32385. Steps 01H, 41H = 1000H \| (v >> 4): v / 32768 of full scale, linear in both; steps 79H, 39H = the same number × 16 as a floating word (3000H \| v >> 4, 2000H \| v >> 2, or 1000H \| v) | L:622D / 6232; L:6264 / 6269 |
| Tone balance (patch 33, `tmp_tone_balance`), partial balance (common 47) and partial mute (common 46) of both tones | L:649E–64B9 (in Whole L:64EF–6504), `pbal_upper_now`, `pbal_lower_now`, `pmute_now`, `tone_bal_now` | `partial_levels` | steps 70H / 50H (the upper tone's partial 1 / 2) and 30H / 10H (the lower voices') = `partial_level_tab`[(p × t) >> 8]: p = 0 for a muted partial (mute bit 0 = partial 1 sounds, bit 1 = partial 2), else the partial's factor from the partial balance b: partial 2 gets f(b), partial 1 f(100 − b), f(x) = 1.6 x up to 50, 80 + 0.4 (x − 50) above (80 / 80 at the middle); t = min(255, 4 × tone balance) for the upper tone, min(255, 4 × (100 − tone balance)) for the lower, 200 for both in Whole. A level is i × 0.004: 0.248 at 50 / 50 / 50 | B4:B3D9 / B3E1, B4:B3F8 / B400, B4:B420 / B428, B4:B43F / B447 |
| Low EQ frequency, gain (common 37, 38) | upper: L:6316, `lf_upper_now`, `lg_upper_now`; lower: L:65CF (in Whole L:63ED, from the upper tone's bytes), `lf_lower_now`, `lg_lower_now` | `eq_low_upper`, `eq_low_lower` (a machine of six passes) | eight words of `eq_low_tab` + 16 × frequency on steps 18H 17H 15H 14H 1AH 1BH 1CH 1EH (lower: 59H 5CH 5DH 62H 63H 64H 65H 66H); the two words of `eq_low_gain_tab` + 4 × gain on 23H, 22H (lower: 68H, 69H); unchanged | B4:B2AF / B2B4, B4:B2E6 / B2EB (lower: B4:B34E / B353, B4:B385 / B38A) |
| High EQ frequency, Q, gain (common 39, 40, 41) | upper: L:62ED, `hf_upper_now` …; lower: L:65A6 (Whole: L:63C4) | `eq_high_upper`, `eq_high_lower` | ten words of `eq_high_tab` + 240 × frequency + 20 × Q on steps 28H 25H 24H 27H 26H 29H 2AH 2BH 2CH 2EH (lower: 67H 6AH 6BH 6CH 6DH 6EH 6FH 72H 73H 78H); the two words of `eq_high_gain_tab` + 4 × gain on 32H, 33H (lower: 7BH, 7CH) | B4:B159 / B15E, B4:B195 / B19A (lower: B4:B20B / B210, B4:B247 / B24C) |
| Chorus type, rate, depth (common 42, 43, 44) | upper: L:638A, `cho_type_upper_now` …; lower: L:6643 (Whole: L:6461) | `chorus_upper`, `chorus_lower` (three phases in two passes) | the type's record `cho_type_tab` + 32 × type as 34 registers of the tone (next table but one): rates = byte + rate − 50 (1 … 200), depths = (byte + depth − 50, 0 … 127) × 16, 0 for a byte of 0 | B4:B9C2 / B9C7 |
| Chorus balance (common 45) | with the type's three bytes (the same comparison) | `chorus_levels`, `chorus_gains_upper` / `_lower` | with (d, w) = the two factors of the balance (75 / 75 at the middle: f(x) = 1.5 x up to 50, 75 + 0.5 (x − 50) above): the dry levels 1FH, 20H, 5FH, 60H from d, and the chorus part either in the reverb chip's return (21H, 61H) or in the chorus registers' gains, by mode (next table) | B4:B5F3 / B5FC, B4:B615 / B61E; B4:B9C2 / B9C7 |

*The dry levels and the chorus return by key mode and output mode* (`chorus_levels`; dry L = 1FH × upper + 20H ×
lower, dry R = 5FH × upper + 60H × lower, 21H / 61H scale the chorus's return [D: `mb87126.md`, "Output stage"]):

| | 1FH (upper → L) | 5FH (upper → R) | 20H (lower → L) | 60H (lower → R) | 61H (upper tone's return) | 21H (lower voices' return) | Chorus registers' gains |
|---|---|---|---|---|---|---|---|
| Output mode 1, key mode not Whole | T265[d_u / 2] | the same | T265[d_l / 2] | the same | 0.64, fixed (`level_tab_100`[64]) | the same | **from the balance**: byte × 256 w / 100 >> 4 (`cho_gain_bal`) |
| Output modes 2–4, key mode not Whole | 0 | T265[d_u] | T265[d_l] | 0 | T100[0.85 w_u] | T100[0.85 w_l] | fixed: byte × 12 (`cho_gain_fixed`: the gain at balance 50) |
| Whole, Whole-S (any output mode) | T265[d_u / 2] | the same | the same | the same | T100[0.85 w_u] | the same | fixed |

(T265[i] = i × 0.0265, T100[i] = i / 100; d_u, w_u from the upper tone's chorus balance, d_l, w_l from the lower's;
exact: factor × level >> 8 with the factors FFH, 80H, DAH.) Examples: chorus balance 48 gives d = 76, w = 72: a
dry level of 1.008 to each side on mixed outputs and 1.988 on a separate output; a return of 0.60 where it follows
the balance.

*The reverb's input and output by output mode* (`rev_io_fac`, a row per mode; both routines take row 0 in Whole
and Whole-S):

| Output mode | 7EH, 7FH (input from dry L, dry R) | 75H, 34H, 35H, 74H (output: wet L = 75H × out0 + 74H × out1, wet R = 34H × out1 + 35H × out0) | [M: owner's manual PDF 47] |
|---|---|---|---|
| 1 | 80H, 80H | FFH, FFH, 00H, 00H | "Stereo reverb works on the mixed sound of Upper and Lower Tones" |
| 2 | 80H, 80H | FFH, FFH, 00H, 00H | the same reverb; "the direct sound is sent out separately" (the dry levels' row above) |
| 3 | 00H, FFH | 00H, 80H, 80H, 00H | "Only the Upper Tone takes on reverb": the input from the right alone, both outputs to the right |
| 4 | FFH, 00H | 80H, 00H, 00H, 80H | the same for the Lower Tone, on the left |

*A chorus type's record → 34 registers of a tone* (`chorus_upper` writes the blocks 90H and B0H, `chorus_lower` 80H
and A0H; twelve bytes of the record per block, then four):

| Record byte | Register | Value |
|---|---|---|
| 0 | +0 and +1 (amplitude LFO rate, both sides the same word) | byte + rate − 50, 1 … 200 |
| 1, 2 | +2, +3 (the two delay LFOs' rates) | the same |
| 3 | +4 and +5 (amplitude LFO depth) | (byte + depth − 50, 0 … 127) × 16; a byte of 0 gives 0 |
| 4, 5 | +6, +7 (the two delay LFOs' depths) | the same |
| 6, 7 (g1, g2; bit 7 = negative) | upper tone: +A, +B, +9; lower voices: +8, +9, +B | Whole: fixed(g1), 0, fixed(g2). Output mode 1: bal(g1), 0, bal(g2). Separate outputs: fixed(g1), fixed(g2), 0: **both taps to the tone's own side**. Tremolo (type 6) with separate outputs: 7FFH, 0, 0 in the first block and 0, 0, 0 in the second |
| 8–11 | +C, +D, +E, +F | byte × 16 |
| 24–27 | upper: D6H, DAH, DDH, DFH; lower: D4H, D8H, DCH, DEH | byte × 16 |
| 28–31 | – | read by nothing |

### The three machines

**The reverb type's change** (`reverb_type_step`, state `rev_type_state`, counter `rev_type_count`; one state per
pass of the main loop):

| State | What the pass does [F] | Passes | Words stored, steps sent | Length of a pass [E: cycle mode] |
|---|---|---|---|---|
| 0 | the reverb's four output words at 3FH / 256 of their level (the dry gains with them, unfaded) | 1 (the pass that sees the change) | 6, 6 | 20.2 ms |
| 1 | the output at 0FH, 03H, 00H / 256; then, in a pass of its own, on to state 2 | 3 + 1 | 6, 6 each; none in the fourth | 17.3–21.7 ms; 9.6 ms |
| 2 | the reverb's input closed (steps 7EH, 7FH = 0) | 1 | 2, 2 | 18.5 ms |
| 3 | the silent record (number 16 of `rev_type_tab`: a type's first words, all 55 coefficients 0) | 1 | 94, 71 | **33.0 ms** |
| 4 | sixteen passes counted | 16 | – | 9.1–9.3 ms (two of 7.7 ms) |
| 5 | the type's record | 1 | 94, 71 | **34.7 ms** |
| 6 | input and output up by 25 / 256 per pass; the eleventh pass stores the full levels | 11 | 8, 8 each | 17.6–19.3 ms |

**35 passes, 302 words stored, 256 steps sent, 525 ms** (run: type 6 on factory patch 1-1, with the board model; the
same passes and words as counted by hand from the code). What moves it: nothing but the pass; no timer. The way down is a quarter per
pass and fades the output only, the way up is linear and fades input and output. Of a record's pass, 9 ms are the
pass at rest, 8.3 ms the scan, 2.1 ms the 188 byte stores, and 71 × (123 µs + the port's time per word) the
sending: 33.0 and 34.7 ms with the board model's port (the next frame start + 25.5 µs, as measured).

*A second change while the first runs* [F: L:6567–656D] [E: cycle mode; run fxparam]: `effects_update` stores the
new type and sets the state to 0, whatever it was. From state 4 (the silent program is loaded): the four fading
passes run again (the output words go from 0 to a quarter and down, with nothing to hear), the input is closed
again, **the silent record is stored and sent a second time**, sixteen passes are counted anew, then the newest
type is loaded, and the first change's type never is (in the run `fw/cov/extra/fxtwice.txt`: a second change 0.2 s behind the first: 0.73 s
from the first change to rest, for 0.525 s). From state 6 (the new type is fading in): the output drops from where the fade was to a quarter in
one pass and the whole sequence follows. Nothing is queued: the type that is loaded is the one in `rev_type_now`
when state 5 is reached. **A change of the reverb balance while the machine runs** stores the output words at
full level (`rev_output_full`) and so undoes the fade until the machine's next store of them: in state 4 that is
the first pass of the fade-in, behind the type's load [E: cycle mode, `fw/cov/extra/fxtwice.txt` (balance 80 at 18.2 s): step 34H = 2422H for 0.13 s around the load].
A change of the output mode stores input and output at full; the machine's store later in the same pass puts the
output back, the input stays open if it was closed already (findings O38). A type change seen in the same pass as
either is acted on last, so within one pass the fade holds.

At power-on the machine runs once (the copy in force is FFH): the first patch's reverb is there 35 passes after
the main loop starts.

**An EQ change** (`eq_high_upper` and its three twins; a machine per tone and band, in the halves of
`eq_state_upper` / `eq_state_lower`):

| Pass | State | Stored [F] | Length [E: cycle mode, upper high EQ frequency → 10] |
|---|---|---|---|
| 0 (sees the change) | 0 → 8 | 0000H into one of the gain's two steps (high EQ: the record's first word, 32H / 7BH; low EQ: its second, 22H / 69H) | 19.1 ms |
| 1 | 8 → 1 | the frequency's record (ten or eight words) and the gain's other word | 19.4 ms |
| 2, 3, 4 | → 2, 3, 4 | nothing | 9.2, 9.2, 9.2 ms |
| 5 | 4 → 0 | the gain's two words | 20.9 ms |

Six passes, 87 ms (the board model), 14 words (12 for the low EQ). The order is a way to change a filter that is in use: the band's
gain is taken away, the coefficients are changed while nothing passes, three passes are waited, the gain comes
back [F: the order] [O: why]. A change that arrives while the machine runs starts it again (the half is
cleared first). When both of a tone's machines run, the one that was not started in this pass is stepped
(`eq_started`).

**A chorus change** (`chorus_upper`, `chorus_lower`; the halves of `cho_state`):

| Call | Half | Stored [F] |
|---|---|---|
| 1, from the comparison (L:63A2; L:6479 / L:6654) | 0 → bit 0 | the tone's chorus return = 0 (step 61H or 21H; both unless Whole with an output mode above 1). `effects_update` then calls `chorus_levels`, which stores the return again |
| 2, at the end of the same pass (L:6584 / L:658D) | bit 0 → bit 1 | the 34 registers from the type's record |
| 3, at the end of the next pass | bit 1 → 0 | `chorus_levels`: the six dry and return words, the twelve gains |

Two passes [E: cycle mode, the board model: 28.9 and 22.0 ms for a change of the rate: 46 + 12 register words and 6 + 6 reverb words
stored].
Three things are wrong or odd here: **the zero of call 1 never reaches the chip** (the return is stored again 0.2
ms later, before `reverb_update` runs: findings O33); the Tremolo's gains of call 2 are wrong for one pass
(findings O34); and **for the lower tone in a key mode that is not Whole a second change seen in the pass after
the first is lost** (L:664A calls the machine without clearing its half, so it takes call 3 instead of starting:
the registers keep the first change's words although the copy in force holds the second's; findings B9) [E: cycle
mode, `fw/cov/extra/fxpairs.txt` with the board model: two DT1s to the lower tone's chorus rate 4–40 ms apart in Dual: 13 pairs of 19 (10–32 and 38 ms apart); the upper tone: none].

### The fades, the scan and a note that starts then (findings O32)

Every store ends in `reverb_request`, and a `reverb_update` that finds `rev_sent` clear writes F800 for all 127
steps before it sends anything: 8.3 ms. So **every pass of a fade is twice a pass at rest** (17–22 ms for 9.1),
fifteen of them in a type change, and the two passes that send a record are four times (33–35 ms with the board
model's port, as measured). The main loop reads MIDI in front of `effects_update` and starts notes behind it, so a note waits for the
update. From the first byte of a note-on to `voice_start` [E: cycle mode, `fw/cov/extra/fxnotes.txt` with the board
model: 64 type changes with a note 0 … 157.5 ms behind the DT1 and a note at rest behind each]:

| The note arrives | Delay to `voice_start` |
|---|---|
| at rest (64 notes) | 3.1–12.1 ms, mean 7.7 |
| in the fade-out (states 0, 1) | 3.5–33 ms |
| in the pass before a record is sent (state 2 → 3) | **up to 44.4 ms**: read from the ring at the top of the record's pass, started behind the 71 steps |
| in a record's pass | 36 ms at its start, falling to 3 ms at its end (a note late in the pass is read at the top of the next one) |
| in the waiting passes (state 4) | 4.6–11.7 ms |

With the port's time as measured (the board model) the worst case is 44.4 ms; a port that is slower by t per word
adds about 73 × t (the 71 steps of the record and the two of the pass before) [F: the count]. A patch change does all
of this at once (a type's record, both EQs' records, the chorus registers), which is where a player would meet it.

### What the first patch replaces of the two power-on images

`rev_work_image`: of its 127 second words the parameter code ever stores **121**: 55 of a type's
record, 44 of the two tones' EQ, and 22 level words (01H, 10H, 1FH–21H, 30H, 34H–36H, 39H, 41H, 50H, 5FH–61H, 70H,
74H–76H, 79H, 7EH, 7FH). The six it never stores keep the image's value for ever: **37H and 77H = 2400H (× 2.0)**,
and 11H, 31H, 51H, 71H = 0000H [F: no store names them; the step lists] [E: no write in any run but the image's].
Of the image's fourteen level words (2200H at 01H, 10H, 20H, 30H, 36H, 41H, 50H, 5FH, 70H, 76H; 2400H at 37H, 77H;
37FFH at 39H, 79H) **twelve are replaced in the first pass of the main loop** (the copies in force are FFH, so
every group acts) and two never. Of the 127 first words 39 are a type's (replaced 35 passes later, when the
machine has run); the other 88 keep the image's (65 of them not 0: the dry path's addresses).
`cho_work_image`: of its 84 registers **68 are stored by the first pass** (34 per tone); the sixteen never stored
are 8AH, AAH (lower) and 98H, B8H (upper: the gain register a tone's list leaves out), D0H–D3H, D5H, D7H, D9H, DBH,
and C0H, C1H, C4H, C5H: all 000H in the image, and they stay so. The image's 7FFH in D4H, D6H, DCH, DDH becomes 800H
(the records' byte 80H).

## The memory: tone RAM, card, bank switching, the write paths (L:3704–3A65, L:2800–2843)

The code: the nine jobs of the page "Are you sure" (table `transfer_job_tab`), of
which five are this range's (Patch Write, Int~Crd, Crd~Int, "Verify Card", Reverb Write); the tests of the card
(`card_ready`, `card_writable`, `card_header_test`) and of the Memory Protect (`protect_test`); the five bank selects for data
(L:38D1–38EA); the three stubs L:2800–2843. Read at first level in other ranges, each named where it is used: the
settings' writer L:3B3C, the edit programs L:4721 / L:477C, the load of a patch into the temporary area `patch_fetch`,
the test mode's memory test L:42F8–43D3 ("The test mode"); `patch_load`, `settings_load` ("The main loop and the
interrupts"); the bulk loads ("The two bulk transfers"); `reverb_type_load` ("The effect parameters"); the chip
test's two card routines E:0467 / E:055A ("The EPROM's low 8 KiB"). [SN] = the D-550 service
notes, [OM] = the D-550 owner's manual (PDF page), [M50] = the D-50 MIDI implementation; the documents were read
as page images. **The card in the emulator is this project's model of the firmware's side (`d550emu --card …`,
"Emulator" below); nothing here rests on it as evidence for what a card or IC27 does:** a mark [E: option] says
"the firmware's reaction when the model answers so".

### The layout of the tone RAM and of a card

IC24 is 32 KiB (HM62256) in two halves of 16 KiB behind the window 8000–BFFF: T0 (P0.6 = 0) and T1 (P0.6 = 1). A
card is the same 32 KiB (C2, C3) with the same layout [F: `patch_addr`, `memory_copy`, `addr_memory`].

| Region | Bytes | What | Written by | Read by |
|---|---|---|---|---|
| T0:8000–803F | 64 | **nothing** in the tone RAM. On a card: C2:8000–801F the header `card_header` ("Roland D-50 ", four bytes, sixteen 00H), C2:8020–803F nothing | W12 (a card only: the header) | card: `card_header_test` (twelve bytes); the chip test (E:055A: 32 bytes; E:0467: "D-50 Application" at C2:8010, then a jump to C2:8020) |
| T0:8040–BF3F | 16128 | patches 1–36 (I-11 … I-54), 448 bytes each: upper tone (partial 1, partial 2, common: 3 × 64), lower tone (3 × 64), patch block (64) [M50 p. 10: *4-3] | W6, W7, W9, W10 | `patch_fetch` (a patch selected), `copy_tone` (a tone copied), the dumps, `memory_copy` / `memory_compare` |
| T0:BF40–BFFF | 192 | nothing | - | - |
| T1:8000–B0FF | 12544 | patches 37–64 (I-55 … I-88) | W6, W7, W9, W10 | as the first 36 |
| T1:B100–BCBF | 3008 | reverb types 17–32, 188 bytes each: 94 words, the record of `rev_type_tab` [F: `reverb_type_load`] ("All the 188 data (376 byte) are related each other" [M50 p. 11]) | W7, W8, W9, W10 | `reverb_type_load` (through `patch_bank_select`), `reverb_copy`, the dumps, the copies |
| T1:BCC0–BEFF | 576 | nothing | - | - |
| T1:BF00–BF12 | 19 | the system settings (`settings` is the working copy): master tune, "Reverb", the fourteen MIDI functions, **byte 16 (BF10) the patch last selected** (bit 6 = a card patch), bytes 17 / 18 = 00H | W1, W2, W3 | `settings_load` at power-on |
| T1:BF13–BF3F | 45 | nothing | - | - |
| T1:BF40–BF5F | 32 | the eight edit programs, four bytes each: the page, the field, page_flags, 00H ("Up to eight Edit Displays can be programmed and written into memory" [OM PDF 30]) | W4, W5 | L:477C (a number key on the edit pages), `edit_programs_check` at power-on |
| T1:BF60–BFFE | 159 | nothing | - | - |
| T1:BFFF | 1 | nothing in the tone RAM. **On a card (C3:BFFF) not memory: the status byte** (below) | - | card: `card_ready`, `card_writable`, L:4326, E:056D |

31 680 bytes of the 32 768 are patches and reverb types; 51 are settings and edit programs; 1037 are never
used. "Nothing" means: no instruction reads or writes it outside the test mode's memory test, which writes and
restores every byte [F] [E: checked by a program against the write log of all runs: `make check-fw-mem`]. The
memory area of the exclusive messages (02-00-00 … 04-0F-00, [M50] p. 9–12) is the 31 680 bytes in this order, a
reverb byte as two nibbles: `addr_memory`. **Neither the settings nor the edit programs can be reached over
MIDI or copied to a card** [F: every transfer ends at BCBF].

*What the firmware checks of this at power-on:* the 19 settings against their limits `setting_max_tab` and the eight edit
programs against `edit_program_limits` (`settings_load`, `edit_programs_check`): a range check, not a sum; if it fails, both get their
defaults and "Check Internal Battery" is shown. **Nothing checks a patch or a reverb type**: no sum, no mark; a
byte above its range is cut to its largest value when the patch is loaded into the temporary area (`bytes_limited`,
with the tables `param_max_tab`, L:7D0E, L:7D4E: findings O36's question, answered), a reverb record is taken as
it is.

### The table of writers

Every instruction that stores into the tone RAM or a card [F: read; the stores through a register pointer were
found by reading the routines, the log of the runs is the check, not the source]. Times [E: cycle mode] are the
firmware's on the emulator's CPU; the access time of the RAM itself is the board's (120 ns parts).

| | Instruction | Routine | Event | Bytes | Time of one job | Between two stores of the job | A second try | What a power loss in the middle leaves; is it found |
|---|---|---|---|---|---|---|---|---|
| W1 | L:256D | `patch_load` | **every patch selection** (a panel key, a program change, power-on) | 1: T1:BF10 | one store | - | - | old or new; nothing to find |
| W2 | L:3B3C | the value keys on the Tune / MIDI pages (`param_setting`, "The edit logic") | one step of a setting | 1: T1:BF00 + n | one store | - | - | old or new |
| W3 | L:23AD | `settings_default` | power-on with settings out of range; Enter held at power-on | 19: T1:BF00–BF12 | one block move, 45 µs | 2.3 µs | - | a mix of old and default bytes: **found** only if a byte is out of range |
| W4 | L:23F2 | `edit_programs_default` | the same | 32: T1:BF40–BF5F | one block move | 2.3 µs | - | the same |
| W5 | L:4738, L:473E, L:4744 | L:4721 (an edit program, "The panel") | Edit + Write + a number key | 3 of a record's 4 | three stores | 4 µs | - | a record with a new page and an old field: in range, **not found** |
| W6 | L:37BD, L:37BF | `patch_store_bytes` | Patch Write (the job 7, `patch_write_job`), the exclusive message PATCH MEMORY WRITE (`patch_write_midi`) | 448: one patch | 1.1 ms stored, compared by about 2.3 ms | 2.3 µs; an interrupt's handlers between two bytes (up to 1.5 ms) | panel: up to four; MIDI: none | **a patch half new, half old; no check byte, no mark: not found** |
| W7 | L:38A0 | `memory_copy` | Crd~Int (into the tone RAM), Int~Crd (onto the card, behind W12) | 31 680 | 0.44 s copied, compared by 0.89 s | 11.7 µs; with handlers up to 1.5 ms | up to four, each from the first byte | the first n bytes new: patches of the new bank in front, of the old behind, one cut in two: **not found** |
| W8 | L:39EB | `reverb_copy` | Reverb Write (job 8) | 188: one type | 4.4 ms, each byte compared at once | 23.5 µs | up to four | a record half new: not found; the type sounds wrong |
| W9 | L:5346 | `memory_store` (handshake load) | Bulk Load: each data byte as the next arrives | up to 31 680 (34 688 data bytes) | the sender's: a DAT of 256 bytes is 82 ms on the line, then the ACK | 0.32 ms inside a data set; **between two sets as long as the sender likes: no time-out** | none | everything up to the last byte received (also of a set whose sum is wrong): not found |
| W10 | L:6030 | `load1_store` (one way load) | Bulk Load.O | the same | 136 data sets, "time interval about 20 ms" [M50 p. 13]; this unit's own dump leaves 31 ms | the same | none | the same |
| W11 | L:4388 … L:439D, L:43C3–43D1 | the test mode's memory test ("The test mode") | "Memory" in the test mode | all 32 768 (and a card's), four stores per byte | 1.3 s | each byte: a test value, the old value, the inverse, the old value, with interrupts off | - | one byte with a test value in it: not found |
| W12 | L:3862 | `card_header_write` | Int~Crd, in front of every try's copy | 32: C2:8000–801F, a card only | one block move, 75 µs | 2.3 µs | with the copy | a header and old patches: the card is taken as a D-50 card with whatever it holds |

*What follows for a writer that saves the image elsewhere (`system.md` 7.4.2):*
1. **Wear is W1's:** one byte at every patch selection, by key or by program change. Everything else is a user's
   action at the panel or a transfer.
2. **The longest gap inside one job of the panel is 1.5 ms** (W6–W8: the handlers of one interrupt between two
   stores; between a failed try and the next lies the compare, at most 0.45 s). A quiet time of 2 s is longer
   than any of them by three orders (W7's compare: by a factor of four). **It does not bound W9 / W10:** a
   sender may pause between two data sets as long as it likes, and the firmware waits without a time-out. A save
   made in such a pause holds a half-loaded bank; so does the original's RAM if the power goes then.
3. **"Consistent" cannot mean more than the original gives:** the firmware writes no check byte and no mark for
   any region but the settings' range check (W3–W5 rows). An image saved at any moment is one the firmware could
   meet after a power loss on the original, and it treats it the same way: it takes it. What the saved image
   must be is **one point in time** (every byte as the RAM had it at one moment between two stores of the CPU),
   not a mix of times; the dirty flag set by a store during the save, and the save repeated, gives that.
4. **A minimum of state:** nothing in the firmware reads back whether a store "took" later than 0.45 s after it
   (W7's compare), so a writer that only watches the stores never has to answer the CPU.

### What the firmware requires of the card and of IC27

The form of the table of IC28's requirements ("The effect chips"). [F] = the instruction; [S] = [SN] with the page; [M] = a manual; [E: option] = the
firmware's reaction when the emulator's model answers so (never evidence for the card); the column "Open" names what only a card could say, with its test T2–T6 below;
those tests are not possible (no card) and are not on the bench list: the clone emulates the card, so each such point is `[O: board]`. [B: test] = measured on
the bench (T1, the empty slot, measured 2026-11-28).

| | Requirement | Where | Evidence | Open |
|---|---|---|---|---|
| K1 | The card answers in the window 8000–BFFF while P0.7 = 1 and P0.5 = 0; P0.6 selects its half. IC27 gets /CS = IC21b Y1, the multiplexed bus with ALE, /RD, /WR, and P0.6 on its "A14" pin; it drives the card's address CA0–14 and passes the data both ways (CD0–7) | every card access of the table of writers | [F] [S: [SN] PDF 7, 13, 14] | the polarity of CCS (the card's "CE", with R1 15 kΩ to ground), CWR, CRD; what MR ("M/R") is: T5 |
| K2 | **A read of C3:BFFF returns a status byte: bit 1 = 1 "a card is ready", bit 0 = 1 "it may be written".** The firmware reads it before every operation and nothing else of the card's presence; the bits 7–2 are not looked at | `card_ready` L:38EE, `card_writable` L:3905, L:4329, E:056D | [F]; [E: `--card-status 0xFD`: "Card Not Ready"; `--card-protect`: "Card Memory Protected"] | **who makes the byte and from what:** the connector has one status line, CST → SENS [S], and the code reads two bits: T2, T3 (no card: not possible here). [B: T1, no card: F8H, bit 1 = 0 and bits 2 and 0 low too] |
| K3 | C3:BFFF need not hold a value written to it: the test mode's read / write test forgives a failure at exactly this address (and at no other) | L:4352 (`cmpw AX,#0BFFFH`) | [F] | whether a write to it reaches the card's RAM: T4 |
| K4 | Without a card the read of C3:BFFF has bit 1 = 0 ("If the Memory Card is not connected securely, or not connected at all … Card Not Ready" [OM PDF 19]; the test mode: "Card Not Rdy" [SN PDF 11]) | `card_ready` | [F] [M] [S] | **[B: T1, measured 2026-11-28]: C3:BFFF reads F8H (ten of ten), the rest of the window FFH** (C3:B100–B10F, C2:8000–800F). Whether bits 7–3 are driven high or float onto the pull-ups: not told by a read |
| K5 | A card with its protect switch on reads bit 0 = 0 ("Card Prtcted" [SN PDF 11]; "Card Memory Protected" [OM PDF 118]); the firmware then writes nothing, so what such a card does with a write is never asked | `card_writable`; every write path calls it first | [F] [M] [S] | a ROM card (the PN-D50-00): bit 0?: T3 |
| K6 | **"A D-50 card" = twelve bytes "Roland D-50 " at C2:8000.** Asked before a card patch is loaded, before a patch is written, before Crd~Int. Not asked: by Int~Crd (it writes the header), by Reverb Write onto a card (findings O40), by "Verify Card", by `reverb_type_load` | `card_header_test`; `card_header_write` | [F]; [E: a card of zeros: "Illegal Card"; after Int~Crd the same card is taken] [M: [OM PDF 99, 105]] | - |
| K7 | A byte written reads back at once: 448 bytes are stored in 1.1 ms and compared from 1.1 ms on; in the copies a byte is read 0.43 s after its store at the latest (`memory_compare`); in Reverb Write 4 µs after it. **No wait, no busy bit, no second read** | `patch_store`, `memory_copy` / `memory_compare`, `reverb_copy` | [F] [E: cycle mode] | the card's and IC27's access time against the CPU's bus cycle (no wait input on this CPU's bus): T6 |
| K8 | The bank bits may change between two accesses 2.9 µs before the access and 1.5 µs behind it: the copies switch P0.7 twice per byte (tone RAM ↔ card), Reverb Write switches all three bits | L:389D / L:38A1, L:38C3 / L:38C6, L:39DE–39E8 | [F] [E: cycle mode: times of the model's bus] | - |
| K9 | A write that does not take is found by the compare and the job is done again from its first byte, four times in all; then page F9H "Verify Error" (the MIDI patch write: one try, the message "Verify Error ."). Nothing is restored | job_tries; `verify_error_show`; L:376B | [F]; [E: `--card-drop`, `--nv-drop`: run memfail] | - |
| K10 | **Interrupts stay on while a card bank is selected, for as long as the job lasts** (0.9 s for a copy) **and beyond: nothing selects another bank afterwards until the next routine that needs one.** No handler reads the window or switches a bank ("Bank switching" below) | all card code but the test mode's per-byte `di` | [F] [E] | - |
| K11 | The card's battery is measured by the CPU's A/D converter (AN2 ← CRBT ← the connector's VBB), below 84H = "Check Card's Battery"; IC27's BATT pin is tied to ground and has no part in it | `battery_check_card`: before a card patch is loaded, after a write to the card, on the transfer page | [F] [S: [SN] PDF 13, 14] | what a ROM card gives on VBB: T3 |
| K12 | A card can be pulled at any time: every operation asks K2 first; **but** `reverb_type_load` reads a type 17–32 from the card whenever the patch in the temporary area is a card patch and the type changes, without asking; and a job asks K2 once per try, not per byte | L:60E4; `memory_copy` | [F] | **[B: T1]: the empty slot reads FFH there: the record loaded is 188 bytes of FFH** |
| K13 | The chip test (Write held at power-on) looks for "D-50 Application" at C2:8010 and, if it is there, **jumps to C2:8020 with the card's low half in the window**: a program on a card, run by the CPU. No status read before; a slot that reads the sixteen bytes by chance starts whatever follows | E:0467–0495 (the chip test) | [F only] | whether such a card existed: [O: image], no document names one |
| K14 | The test mode's "Card" item reads 32 761 bytes from C2:8000 on and compares each with a count B5H … 01H: a card with a fixed pattern, which the uncalled routine L:429D writes | `card_pattern_test` (the test mode) | [F only] | what card it was made for: a factory test with a prepared card [O: why] |

*What the clone may leave out, with the reason.* K13 and K14 need a card that no document describes and no user
has; the clone's card is a RAM image (K1–K12), and a program at C2:8020 would run from it like from any card
image: nothing to build, nothing to forbid. **What it must do:** answer C3:BFFF with bit 1 set when an image is
mounted and bit 0 set when it may be written (K2), keep bit 0 clear for a read-only image (K5), and take a
store in the cycle it is made (K7).

### A patch from the key to the bytes

*Into the memory* [E: run panel, and cycle mode]: Write (page E9H "Patch Write: Write to I-11. Sure ?", the
destination in `write_dest`: "The pages") → Enter → `transfer_start`: job_tries = 4, the job 7 through `transfer_job_tab`,
`patch_write_job` (L:3716): line 2 "Writing"; `bank_ram_low` (the tone RAM in the window); `write_dest_test`:
`battery_check_int`, then `protect_test`: the Memory Protect is on (01H in `protect_on` since power-on) → page F3H "Int
Memory Protected . / Turn Protect off once ?", the job ends. Write (protect_once_flag.0 = "off once") → the page again →
Enter → the job again; `protect_test` passes; `patch_store`: `patch_addr` (the patch's address: 8040H + 448 × n, P0.6);
**L:37BD `movbk [DE+],[HL+]` 192 bytes, L:37BF 256 bytes** from `tmp_upper_p1` on; then the two `cmpbke` of
`patch_compare`; equal → "Complete ." (`msg_complete`), `battery_check_int`, the play page. `transfer_start` clears "off once"
behind the job.

*Onto the card* [E: run memcard, cycle mode]: the same page with the CARD key (`write_dest` bit 6) → Enter →
`patch_write_job`: `bank_card_low` (the card's low half, P0 = 8xH); `write_dest_test` sees P0.7: `card_writable` (`bank_card_high`,
C3:BFFF bit 1, 16 µs later bit 0), `card_header_test` (`bank_card_low`, twelve bytes at C2:8000 compared); then as above with
P0.7 = 1: the stores go to C2 / C3. **The Memory Protect is not asked for a card.** From the status read to the
first store 0.18 ms; 448 bytes in 1.1 ms; the compare runs from 1.2 to about 2.3 ms after the first store; `battery_check_card`
(AN2).

*Every check on the way:* the battery (a message, nothing else depends on it); the protect or the card's two
bits; the header; the compare. *None:* of the patch's content; of the destination's number against the card
bit when the message comes over MIDI (findings B11).

### Bank switching

Bank = P0.5 · 4 + P0.7 · 2 + P0.6 [F] = [S: IC21b's inputs and the EPROM's A14, [SN] PDF 13]: 0 / 1 the tone
RAM's halves, 2 / 3 the card's, 4 (and 5) the EPROM's 8000–BFFF, 6 (and 7) its C000–FFFF. **70 instructions
write one of the three bits** [F: a search of the listing for every instruction with P0 or P0.5–P0.7 as its
destination]:

| Who | Where | Bank selected | Sets it back |
|---|---|---|---|
| the stubs for code in bank 4: `reverb_init_call`, `chorus_init_call`, `effects_update_call` | L:27E6–280C | 4 around the call | to 0 (`and P0,#1FH`) |
| the stubs for code in bank 6: `engine_init_call`, L:287B (`voice_update`, for `voice_loop`), L:296D | L:27D8, L:287E, L:296D (the voice code's) | 6 | to 0 |
| the five data selects | L:38D1 (0), L:38D5 (1), L:38DB (2), L:38E1 (3), L:38E7 (6 / 7) | as said | **never: the next user selects its own** |
| `patch_addr` | L:37D7 / L:37E2 | P0.6 only: the half of a patch | no |
| the jobs of this range | L:3806, L:3835 (P0.7 for the copy's direction), L:388B–38A1, L:38AC–38C6 (per byte), L:39DE–39E8 (per byte, from R5 / R4) | 0–3 (and 4 for a ROM reverb type) | no |
| `patch_bank_select` / `bank_restore` | L:2827–282C, L:2839–283E | 1 or 3, then what `bank_saved` holds | yes: the one pair that saves |
| the panel's code | L:3EFE (6), L:416D / L:41A7 (P0.7 from the card bit), L:4320–4399 (the memory test) | | no |
| power-on | `ports_init` L:226C / L:2275 | 0 | |
| the chip test (the EPROM's low 8 KiB) | E:00E5–071D | 4, 2, 3 | |

`bank_saved` has one writer and one reader, the pair above.

*Which code runs with which bank.* Code in the window runs only in banks 4 and 6, always entered through a stub
in the main area that selects the bank and clears it afterwards. All code of this range and all of the panel's
is in the main area: it runs with any bank and selects what it reads. **Between two selects the window shows
whatever the last routine left**: after a card patch was loaded, the card's half stays selected until the main
loop's next stub puts 0 there (one pass, about 10 ms); during a job with a card, for the whole job.

*Who can meet whom.*

| What | Can a handler meet it? | Does it matter? |
|---|---|---|
| a card bank selected, interrupts on | **yes**, in every job of this range (0.9 s for a copy) and from `patch_fetch` to the next stub | no: **no handler reads or writes the window and none writes P0.5–P0.7** [F: the handlers' code, sessions 5, 7; no operand of them names 8000–BFFF or the bank bits] [E: the data accesses to 8000–BFFF of all 42 runs come from 61 instructions, none of them in a handler: `make check-fw-mem`] |
| the two instructions of a select (`and P0,#1FH ; or P0,#xx`), a handler between them | yes | no: the handler sees bank 0 and does not look |
| `or A,P0 ; mov P0,A` in `patch_bank_select` / `bank_restore` | no: `di` | **yes, and guarded:** `tick_led` clears P0.2 (the MIDI lamp) in the tick's handler; without the `di` the lamp bit could be put back |
| a bit instruction on P0 (`set1 P0.7`, `not1 P0.7`, `and P0,#…`) against the handler's `clr1 P0.2` | yes | no: one instruction each |
| the copy's read with one bank and store with the other, a handler between them | yes | no: the byte is in A |
| `patch_bank_select` … `bank_restore` around the 188 bytes of a reverb type | yes | no; **must not be nested** (one save cell) |
| a block move of a patch write, a handler between two bytes | yes [M: NEC manual: a block instruction takes interrupts between two elements] | the write is 1.5 ms longer; the patch is half written meanwhile, which no handler reads |
| the memory test's per-byte `di` (L:43BC, L:437D) | no | the byte holds a test value for 30 µs; a handler that needs the cell cannot meet the test: `di` from the read of the old byte to the write that restores it (`ram_test_byte`) [F] |

*What must never be interrupted:* by the firmware's own standard nothing in this range but the two `or A,P0 ;
mov P0,A`. For the clone: a store into the tone RAM or the card is complete in its bus cycle; the bank bits
are stable from 2.9 µs before an access to 1.5 µs behind it [E: cycle mode, the model's bus].

**The card on the bench: what only a card can say** (with a prediction each; T1 was taken, T2–T6
need a card and are not possible)

| | Test | How | Prediction | Decides |
|---|---|---|---|---|
| T1 | an empty slot | no card; the monitor reads C3:BFFF ten times, and C2:8000–800F, C3:B100–B10F | C3:BFFF bit 1 = 0 (the manual's "Card Not Ready"). The other addresses: FFH (RA14, 15 kΩ × 8 on the CPU's AD bus, if IC27 does not drive it) or the same value everywhere (if it passes the open CD lines) | K2's bit 1; K4; what `reverb_type_load` gets with a card patch and no card (K12); the emulator's default (F8H, as the board model has it) |
| | **T1 taken on the bench** (`fw/remon/prog/t1card.asm`; the capture set `2026-11-28/w17slot`) | the monitor called the routine once, the firmware's selects | **C3:BFFF = F8H in ten of ten reads**: bit 1 = 0 as predicted, **bits 2–0 low**, 7–3 high: a byte something drives (the pull-ups alone give FFH). **C3:B100–B10F and C2:8000–800F: FFH** (the prediction's first branch: nothing drives them, or IC27 passes the open CD lines high). P0 read 38H at entry and at the end (P0.4 is an input, the /EA net high) | K2's bit 1 [B]; K4 [B]; K12 [B]: 188 bytes of FFH |
| T2 | an M-256D, protect switch off and on | the same reads; the switch moved between two series; also with a card whose battery is out | off: bits 1 / 0 = 1 / 1; on: bit 0 = 0, bit 1 = 1; bits 7–2 recorded. A difference in bits 7–2 between the two would show which bits come from CST | K2, K5; how one line (CST) gives two bits: if the switch alone changes bit 0 and pulling the card clears bit 1, IC27 makes "present" from something else (the CE line's R1? the card's own pull on CST?) |
| T3 | the ROM card PN-D50-00 | the same reads; AN2 with the monitor's A/D program | bit 1 = 1; bit 0 = 0 (a ROM card is "protected": the firmware has no other answer for it, [OM PDF 19] names none); AN2 at or above 84H (no "Check Card's Battery" when a factory card is used) | K5 for ROM; K11 |
| T4 | a write to C3:BFFF | with an M-256D, protect off: the monitor writes 00H, 55H, AAH to C3:BFFF and reads after each | the read returns the status byte each time, whatever was written (K3: the firmware does not expect the byte to hold a value) | K3; whether the clone's register may ignore writes |
| T5 | IC27's strobes | scope on CCS (CN10-2), CWR (CN10-1), CRD (CN10-3), MR (CN8-5) against IC27's /CS (pin 63), /RD, /WR, during a card patch write (448 stores) and during the copy (per-byte bank switches) | CCS high only while /CS is low (the card's CE without overbar, R1 to ground); CWR low with /WR, CRD low with /RD, each only with /CS; MR: static [O: board] | K1's polarities and what MR is; the clone's card port if a real card slot is ever wanted |
| T6 | the access | CA0–14 and CD0–7 against CRD at the connector during the compare (`memory_compare`, a read every 12 µs) | the address stable before CRD falls; the card's data valid well before /RD rises (the CPU adds no wait cycle: MM = 07H at L:0351, PW = 00 [F][M: Figure 8-2]) | K7: whether a store reads back in the next bus cycle on the original too |

T2–T6: **not possible here: no card was at hand**; their predictions stay, and the rows that rest on them (K1, K2's bit 0, K3, K5, K7, K11) stay [F] / [S].

## Voices: from a note to a voice (L:2844–2E07, L:5817–595F, L:5991–5A0C, L:5A4B–5B9C, L:5D05–5EF1, L:69B0–6A51)

Written from the commented source (`fw/ann/main.asm.ann`);
the evidence for each statement is at the routine named. [OM] = the D-550 owner's manual (PDF pages), [M50] = the
D-50 MIDI implementation. Voices 0–7 are the upper tone's, 8–15 the lower tone's, except in Whole / Whole-S, where
all 16 play the upper tone (`voice_loop`).

### The machine

Two **sources** of notes play the same 16 voices: MIDI (`note_basic` for the basic channel, `note_sep` for the
second channel of the key modes Separate) and the panel (VALUE up / down on the play page with no field chosen:
`panel_note_upper` / `panel_note_lower`, always A4 = 45H, velocity 64). Each source has a table of 16 bytes, one per
voice: `midi_keys` (C300) and `panel_keys`; a byte is the voice's key, bit 7 = this source does not hold the voice.
`voice_take` writes the key into the taking source's table and key | 80H into the other's, so a voice is held by one
source at most and `panel_keys & 7FH` is always the voice's last key: `voice_start` reads it there.

| Cell | What it is | Written by | Read by |
|---|---|---|---|
| `midi_keys`, `panel_keys` [16] | the voice's key per source, bit 7 = not held | `voice_take`, `poly_note_off`, `mono_note_off`, `keys_up`, `source_release`, `voice_tables_init` | the assignment, `hold_release`, `in_use_upper_clear`, `voice_start` (C310) |
| `voice_velocity` [16] | the voice's velocity | `voice_take`, `chase_mono_on` | `voice_start`, `penv_note_setup` |
| `free_list` [16] (`free_list_lower` = its second half) | the free voices, a queue of voice + 1, 0 = empty; one list of 16 in Whole, two of 8 otherwise | `free_list_take` (head), `free_list_put` (first 0), `free_list_remove` | the same |
| `keys_basic`, `keys_sep` [16] | the keys down per channel, a bitmap of 128 keys | `key_bitmap_set`, `keys_clear_basic` / `_sep` | `midi_led_off`, `chase_last_key_up` |
| `start_mask` (FE8A) | voices given a note since the last pass | `voice_start_req` | `voice_update` |
| `start_mask2` (FE8E) | a second start mask that nothing sets (findings O50) | – (cleared only) | `voice_update`, `voice_loop` |
| release_mask | voices to release in this pass | `voice_release_req`, `voice_release_unheld`, `voices_reset` (FFFFH); a start takes the bit out | `voice_update`, `voice_loop` |
| voices_starting | voices that start in this pass = start_mask \| start_mask2 | `voice_update` | `voice_loop` (pass 1) |
| voices_sounding | voices that sound | `voice_loop` (+ started), `voice_update` (− released), `voices_silence_all`, `structure_setup` | `voice_update` (LFO restarts, the release mask) |
| `voices_in_use` (FE6E) | voices held by a MIDI note (or kept by the hold) | `note_in_use`, the in-use clears, the resets | `midi_led_off` |
| `misc_flags.0` | the last MIDI note was assigned over all 16 voices | the assign_ routines | `notes_off_all`, `panel_notes_off` |
| hold_porta bits 0 / 1, 2 / 3, 6 / 7 | portamento on, hold in force, pedal down: voices 0–7 / 8–15 | `portamento_flags`, `hold_update`, `cc_hold`, the resets | the assignment, `voice_release_unheld`, `voice_start`, `portamento_tick` |
| the chase queue (`chase_time`, `chase_key`, `chase_vel`, `chase_voice`; `chase_count`, `chase_ons`, `chase_pos`, `chase_now`) | the notes to echo, each with the clock when it was queued | `chase_insert`, `chase_delete`, `chase_entry_play` / `_keep` | `chase_play` |

### A note followed: 90 3C 64 in Whole, then 80 3C 00 (`fw/cov/extra/voices.txt`, factory patch 1-1 with key mode 0)

The times are the emulator's fast mode, about 5 % short of the chip;
the LA32 words are named by file (file 0 = the cutoff ramp of a synth partial, file 2 = its level ramp).

| Time (s) | Where | What |
|---|---|---|
| 10.007089 | `note_msg` → `note_basic` (L:4DA8) | R4 = 3CH, R5 = 64H, B = 0. `key_down_basic`: `keys_basic`[7] \|= 08H (key 60 = byte 7, bit 7 − 4) |
| | `assign_index` → `assign_tab_midi`[0] = `assign_whole` | index 0: no mode message in force; Whole: `misc_flags.0` set, R7 = 2 (all 16 voices) |
| | `assign_poly` → `free_list_take` | portamento off; the head of the list of 16 is 1: **voice 0**; the list moves down, 0 at its end (C33F) |
| 10.007266 | `voice_take` | `midi_keys`[0] = 3CH, `panel_keys`[0] = BCH, `voice_velocity`[0] = 64H; `voice_start_req`: `start_mask` = 0001H |
| 10.0074775 | `note_in_use` | `voices_in_use` = 0001H (the MIDI LED stays on) |
| next pass | `voice_update` | voices_starting = 0001H; voices_sounding = 0 and one starts: `lfo_restart_upper` and `_lower` (Whole: both); `voice_loop` |
| 10.008558 | `voice_loop` B6:8027 → `voice_start` (voice 0) | the key from `panel_keys`[0] & 7FH, the key shift and the fold into 12–108 there (mask ROM) |
| 10.008589 | L:0FDF (`voice_silence`) | **the first LA32 word**: file 0 (cutoff) of p00 = 00FFH, target 0 down speed 127; then CTRL p00 10.009564, WAVE, TVA / TVF starts, partial p08 (the voice's second partial) 10.009770 |
| | end of `voice_loop` | voices_sounding \|= start_mask: voice 0 sounds; `start_mask`, release_mask cleared |
| 10.50776 | `note_basic` (off) | `keys_basic` bit cleared; `assign_whole` → `assign_poly` → `poly_note_off`: `group_key_find` finds voice 0 (`midi_keys`[0] = 3CH), `midi_keys`[0] = BCH |
| 10.507965 | `voice_free` | `free_list_put`: C33F = 01H (voice 0 at the end of the queue); `voice_release_unheld`: no hold, release_mask = 0001H; `note_in_use` clears the in-use bit |
| 10.516031 | `voice_loop` B6:80C5 → `voice_release` | |
| 10.516088 | L:0B24 (`tvf_env_release`) | file 0 (cutoff) of p00 = 00BDH, the release (target 0, speed 61) |

**In Dual** (the same note, key mode 1: `assign_dual` = `assign_upper` then `assign_lower`): voice 0 from the upper
list and voice 8 from the lower; `voice_loop` starts them in their order: CTRL p00 at 10.011456, CTRL p16 (voice 8)
at 10.014336, 2.9 ms later; the note off releases both in one pass (10.511783 / 10.512173) [E: `make fw-la32who`
with a Dual script, scratch]. `note_in_use` sees the lower voice only (O50). As in Whole, each voice's first LA32 word
comes from L:0FDF (`voice_silence` in `voice_start`). Voices 0 and 8 are the heads of the two free lists only in a
fresh queue (after power-on or a reset); otherwise each list gives its voice released longest ago ("The order of free
voices" below). **With the chase function on, a Dual note takes one upper voice only** (`note_chase`: `assign_poly`
with R7 = 0, voices 0–7); the lower tone plays it as the echo one round of the chase clock later.

**With hold** (`B0 40 7F` at 11.0, the note at 11.2, its note off at 11.5, the pedal up at 12.0): the note takes
voice 1, the next of the queue. At the note off `voice_free` puts the voice back into the free list, but
`voice_release_unheld` sets nothing (hold_porta.2 / .3: in Whole both halves hold) and `note_in_use` keeps the in-use
bit. The pedal up: `cc_hold` → `hold_update` (in the handler of the message) → `hold_upper_end` / `hold_lower_end`
→ `hold_release_upper` / `_lower`: every voice that neither source holds goes to release_mask and `voice_update` runs at once:
`voice_release` of voice 1 at 12.011215, before the main loop's next pass. **A voice the hold keeps sounding is in
the free list**: a new note may take it and cut it (no voice is reserved for the hold).

### The assignment, as one statement

- **Which routine.** `note_basic` (basic channel), `panel_note_upper` / `_lower` (the panel) choose a routine from
  a table of 27 words (`assign_tab_midi`, `assign_tab_up`, `assign_tab_down`) at 2 × (key mode + row): **row 0 when
  neither a Poly nor a Mono message is in force** (power-on, every controller reset), row 9 in mono mode with omni off,
  row 18 after a Poly message and in mono mode with omni on (`assign_index`). With the chase function on (P0.0) the
  table is not used: `note_chase`. The second channel (`note_sep`) has no table: Separate = the upper tone poly,
  Separate-S = voice 0 solo, in every row.
- **Voices per key.** Whole: 1 of 16; Dual: 1 upper + 1 lower; Split: 1 of the side's 8; Separate: 1 of the tone's
  8; solo / mono: voice B of the tone (B = the channel's distance above the basic channel in mono mode, 0 for MIDI in
  the solo modes, 7 for the panel; a lower voice is B + 8).
- **The order of free voices.** A queue per group: the voice released longest ago is taken first; at power-on 0,
  1, … 15. A voice in its release is in the queue (it is cut by `voice_start`), a held key's voice is not. With
  portamento on for the group (hold_porta.0 / .1): the lowest voice that neither source holds (`voice_find_free`), so
  that the glide starts from the last note played on it.
- **No stealing.** Group empty: the note on is dropped (R6 = FFH) and its note off finds nothing (findings D15).
- **The same key twice** takes a second voice; the note offs release the lowest voice with the key first.
- **A mono / solo voice** takes each new note at once (last note priority); the old key's note off then does
  nothing. No free list.
- **The transposition into 12–108** ([M50] *2-1) and **the key shifts** (patch offsets 22 / 23) are the tone code's:
  the assignment stores the key as received; `voice_start` (mask ROM) shifts and folds the voice's key.
- **The split point.** Key < split point + 36 (C2 = 36) → the lower tone; **the key on the point plays the upper
  tone** (`split_side`; D15).
- **Mono mode.** Row 9: one voice per channel, voice B of the tone (both in Dual, by the split point in Split; the
  lower tone in Separate, whose upper tone stays poly on the second channel).
- **Hold.** A note off under hold frees the voice but does not release it; the pedal's release releases every
  voice of its half that no source holds (`hold_release`) and runs `voice_update` at once. Hold is per half (hold_porta.2 /
  .3), both halves together in Whole / Whole-S.
- **The chase function** (Whole and Dual only): the note on voices 0–7 (the upper tone) and, one turn of the chase
  clock later, its echo on the other tone (`chase_play`, `chase_note`) with the velocity × Chase Level; UL echoes
  once, ULL keeps echoing on the lower tone, ULU alternates; at most 50 note ons queued, 128 entries.

### The key modes (`key_mode_flag_tab`, the three tables) against the manual

| Key mode | flags | Row 0 (no mode message) | Row 9 (mono, omni off) | Row 18 (Poly) | Panel up / down (row 0) | [OM] PDF 42 / 43 |
|---|---|---|---|---|---|---|
| 0 Whole | 0EH | `assign_whole` (16) | `assign_upper_mono` (voice B) | `assign_whole` | whole / whole | 16 upper; mono: 8 channels, one upper voice each |
| 1 Dual | 06H | `assign_dual` | `assign_dual_mono` | `assign_dual` | dual / dual | as the code |
| 2 Split | 10H | `assign_split` | `assign_split_mono` | `assign_split` | upper / lower | as the code; the split key's side: not documented |
| 3 Separate | 01H | `assign_lower` (+ `note_sep`: upper poly) | `assign_lower_mono` | `assign_lower` | upper / lower | as the code |
| 4 Whole-S | 0AH | `assign_upper_mono` (solo) | `assign_upper_mono` | `assign_whole` | voice 15 / voice 15 | MdeOFF: 1 voice; poly / mono as Whole |
| 5 Dual-S | 02H | `assign_dual_mono` (solo) | `assign_dual_mono` | `assign_dual` | voices 7 + 15 | MdeOFF: 1 + 1 |
| 6 Split-US | 10H | `assign_split_us` (lower poly, upper solo) | `assign_split_mono` | `assign_split` | voice 7 / lower | MdeOFF: 8 lower, 1 upper |
| 7 Split-LS | 10H | `assign_split_ls` (lower solo, upper poly) | `assign_split_mono` | `assign_split` | upper / voice 15 | MdeOFF: 1 lower, 8 upper |
| 8 Separate-S | 01H | `assign_lower` (+ `note_sep`: voice 0 solo) | `assign_lower_mono` | `assign_lower` | voice 7 / lower | 8 lower, 1 upper in every mode |

Flags: bit 0 Separate (a second channel, the upper tone's); bit 1 Whole / Dual / -S (read by nothing); bit 2 Whole,
Dual (chase allowed); bit 3 Whole / Whole-S (16 voices of one tone: one hold, one portamento); bit 4 the split modes.

**Differences to the manual:** (1) the column "Mode Messages OFF" is the state whenever no mode message is in force,
not only with Control = MdeOFF: after power-on and after every controller reset the -S modes play solo until a Poly
message comes (findings D14); (2) the split key plays the upper tone and a note with no free voice is dropped (D15,
in neither document); (3) a Whole patch at power-on is not set up: `key_mode_flags` stays 0 (findings B12); (4) all
notes off keeps held notes (D3). The panel's note is in neither document.

### Every reset

| Routine | Callers | Clears | Keeps |
|---|---|---|---|
| `voices_reset_silent` | Tone Copy, transfer start, Compare on / off | the chase queue; every voice down to 0 at once (`voices_silence_all`, waits for the ramps); both tables, the free lists 1 … 16; `voices_in_use` | the key bitmaps, the hold, the controllers |
| `voices_reset` | a patch (`patch_fetch`, `copy_tone`), the chase switch (`chase_set`), `mode_assign_reset`, `midi_reset`, `channel_changed`, the split point in a split mode, the key mode, the Chase Mode | the chase queue; both tables, the free lists; `voices_in_use`; release_mask = FFFFH: every sounding voice released in the next pass | the key bitmaps; `start_mask` (a note given a voice in this pass starts and is released in the same pass) |
| `notes_off_all` / `notes_off_upper` / `notes_off_lower` (`midi_notes_off`) | all notes off (`mode_all_notes_off`), `mode_notes_off`, `sep_all_notes_off` | every MIDI key of the group up, as note offs; MIDI's chase entries | held notes (hold in force), the panel's note |
| `notes_cut_upper` / `notes_cut_lower` (`midi_notes_cut`) | the second channel changed, `mode_assign_reset` and `channel_changed` in Separate | every MIDI voice of the group and every voice a hold keeps: released; MIDI's chase entries; their in-use bits | hold_porta (a new note is held again) |
| `panel_notes_off` | a page shown, the cursor keys | the panel's note (and the voices a hold keeps, `source_release`); the panel's chase entries | MIDI's notes |
| `basic_reset` | `midi_reset`, `channel_changed`, `midi_init` | running status, `keys_basic`, mono mode (`mono_off`: row 0), the basic channel's controllers, its bender 8000H | the voices |
| `basic_ctrl_reset` | `basic_reset`, `controllers_reset_basic` | RPN / tune entry FFFFH, modulation 0, aftertouch 0, volume 7FH, portamento time and bender range from the patch, the received hold / portamento bits; the portamento switch from `porta_switch_kept` | the bender value |
| `upper_reset` / `lower_reset` | `midi_reset`, `channel_changed`, `midi_init`, `key_mode_set` (into Separate: upper), `sep_channel_set` (upper) | the tone's controllers (`upper_ctrl_reset` / `lower_ctrl_reset`: also hold_porta.6 / .7, the pedal: a hold ends) and its bender group(s) centred, chosen by `key_mode_flags.0` the right way | – |
| `mode_assign_reset` | Mono, Poly, Omni on / off in mono mode, `omni_changed`, `control_changed` | G.CH: the controllers; the eight bender values centred, then `bender_restore` (**B5**: in Separate it writes the wrong group); the voices (`voices_reset`; Separate: `notes_cut_lower`) | – |
| `midi_reset` | reception error (`midi_status`), the sensing time-out | `voices_reset`, `basic_reset`, `sep_reset`, `upper_reset`, `lower_reset`, the receive ring | settings, patch |

**B5 followed through `bender_eight_centre`:** the eight groups are the upper tone's outside Separate and the lower
tone's in it; `upper_reset`, `lower_reset`, `upper_bender_from_basic`, `lower_bender_from_basic` choose by
`key_mode_flags.0` accordingly (the last two have the Separate branch unreachable: they run only when Separate ends).
`bender_restore` alone restores into the eight unless Separate and into the ninth always: in Separate the lower tone
loses its bend and the upper tone gets the basic channel's. **B5 stands.**

### A program change: what it does and what it keeps

`Cn pp` on the control channel, with the function Program Change on and the play page shown (`midi_data1` →
`patch_select`; on another page nothing happens) [F]. It is the path of a patch key without `patch_dump`: the keys go
through `patch_select_dump`, so **a program change never sends a Patch Dump**, also with Exclusive = P-Dump. In the
order of the code (`patch_select` → `patch_load` → `patch_fetch` → `patch_reactions`; then the main loop) [F]:

| What | Done or kept | Where |
|---|---|---|
| a card patch that cannot be read | nothing else is done (the card's battery was measured); IR_FE39.7 set | `patch_load` |
| the battery | measured: the internal one, or the card's | `battery_check_int` / `battery_check_card` |
| the patch number | **written into the battery RAM at every program change**: T1:BF10 (settings byte 16) | `patch_load` L:256D (row W1) |
| sounding voices | **every voice released**, also those the pedal holds and the panel's note: release_mask = FFFFH, no hold test. A note given a voice earlier in the same pass still starts and is released in that pass | `voices_reset` (`patch_fetch` L:4191 calls it first) |
| keys still down | their voices forgotten: `midi_keys` / `panel_keys` marked "no key", so their note offs find no voice and do nothing; the key bitmaps `keys_basic` / `keys_sep` are kept | `voice_tables_init` |
| the patch | the 448 bytes into the temporary area, each limited | `patch_limited` |
| the portamento switches | the patch's, but a switch last received on (Bn 41: rx_switches.3, the second channel's .5) stays on | `patch_limited` |
| the hold pedal | kept (hold_porta.6 / .7): a new note under the pedal is held, in the halves the new patch's Hold Mode gives the hold | `hold_update` in the next pass |
| bender range, portamento time | **reloaded from the patch** into the tones' and both channels' cells: a value received by RPN 0 or controller 5 is overwritten | `bender_range_set`, `porta_time_set` |
| modulation, aftertouch, volume, the bender value | kept; but a change into a Separate mode resets the upper tone's (and its pedal) and the second channel's (`upper_reset`, `sep_reset`), a change out of one gives both tones the basic channel's (`upper_from_basic` / `lower_from_basic`) | `key_mode_set` |
| the key mode | a change: `key_mode_flags`, the voices reset once more, the chase function off where the mode has none | `key_mode_set` |
| the chase function | the patch's switch into P0.0; a change resets the voices | `chase_from_patch` |
| the transmit channel, the second receive channel | from the patch; a new second channel in a Separate mode cuts the upper tone's notes and resets the second channel and the upper tone | `tx_channel_set`, `sep_channel_set` |
| the write destinations | Reverb Write's from the patch's reverb type, Patch Write's from the patch number | `rev_write_dest_set`, `patch_select_dest` |
| the display | the play page drawn | `page_show` (BEH) |
| the LA32 set-up | in the next pass: a new key mode or structure **silences every voice at once** (speed 127, the wait for all arrivals) and sets the pairing | `effects_update` → `structure_setup` |
| the effects | in the next passes: every effect parameter that differs from its copy in force; a new reverb type starts the type change (fades, the silent record, "The three machines") | `effects_update` |

The basic channel's controller reset (`basic_ctrl_reset`, "Every reset") does not run: but for the two cells above, the basic channel's controller values stay as received.

### Who can meet whom

Every cell of the assignment is written and read in the main code, by one instruction each; no interrupt handler
writes any of them. The handlers that read: `penv_note_setup` (timer 1) reads `voice_velocity` at the first tick after
`voice_start` has stored 80H into `penv_state`, i.e. after the velocity is in place; `portamento_tick` reads
hold_porta.0 / .1, written by `portamento_flags` with single bit instructions; `lfo_tick` reads the controller cells,
which `upper_from_basic` / `lower_from_basic` copy with one MOVBK (five bytes: a tick between two bytes sees the
old and the new values mixed for 10 ms, harmless). The MIDI parser is main code too (`rx_read` from `main_loop`):
`cc_hold` → `hold_update` → `hold_release` calls `voice_update` itself, so the pedal's release happens before the main
loop's next pass, not in an interrupt. The one race is B3's (the pitch envelope's state byte), not this code's.

### What the voice code hands to the tone code (the input of "Tone parameter → LA32 word")

| Cell | Meaning at `voice_start` / `voice_release` |
|---|---|
| voices_starting (bit per voice) | start this voice now; voices_sounding tells whether any voice of the tone already sounds (LFO restart) |
| release_mask (bit per voice) | release this voice now (only voices that sound or start) |
| `panel_keys`[voice] & 7FH | the key as received, 0–127: key shift and the fold into 12–108 are the tone code's |
| `voice_velocity`[voice] | the velocity 1–127 |
| hold_porta.0 / .1 | portamento on for voices 0–7 / 8–15: glide from the voice's previous key (the voice choice above keeps a line on the lowest voice) |
| `key_mode_now` / `key_mode_flags` | which tone a voice plays (Whole: all upper), which bend group (bit 0) |
| `bender_value_lo` / `_hi` [9] | the bender per group: 0–7 the eight (mono channels), 8 the ninth (the other tone) |
| `modulation_upper` … `bender_range_lower` (FE00–FE0C) | the tones' controller values |

## A note: start, envelopes, interrupt, release

Written from the commented source (`fw/ann/irom.asm.ann` L:08FB–0FF7 and L:1971–1A24, `fw/ann/bank6.asm.ann`
B6:8003–80FE); the evidence for each statement is at the place named, and one note was followed word by word in an
emulator run (`fw/cov/extra/note.txt`: factory patch 1-1, C4, velocity 100, held 2 s). Parameter names are Roland's (owner's
manual p. 82–90); `p` is an LA32 partial number 0–31; a voice is two partials.

**Who does what.** Once per pass the EPROM's voice update (L:287B) sets `pitch_base`, calls `tone_values_derive`
and then `voice_loop` in bank 6, which walks the 16 voices three times. The start bits (voices_starting = `start_mask` |
`start_mask2`) and the release bits (release_mask) are set by the voice assignment (`voice_start_req` when a voice is
given a note, `voice_release_req` / `voice_release_unheld` at its note off or a reset; `start_mask2` is never set):
"Voices: from a note to a voice" above.

| Pass of `voice_loop` | For | Calls (mask ROM) |
|---|---|---|
| 1 | voices whose bit in voices_starting is set | `voice_start` |
| 2 | all the others | `voice_pitch_write` (PITCH of both partials, from `partial_pitch`) |
| 3 | voices whose bit in release_mask is set | `voice_release` |

Voices 0–7 play the upper tone, voices 8–15 the lower, except in the key modes Whole and Whole-S, where all 16
play the upper tone (decided in `voice_loop`, repeated in `la32_int`). Between the passes the envelopes run by
themselves: the LA32 interrupts when a ramp arrives, and `la32_int` writes the next segment.

**The LA32 side** (`la32_registers.md`): two ramps per partial. File 0 is the cutoff of a synth partial (added in
the chip to the cutoff base in the WAVE word's high byte) and the level of a PCM partial; file 2 is the level of a
synth partial. A ramp word is target (high byte, 0–255) and direction + speed (low byte; speed 0 = hold); eight
speed steps double the rate; at speed s one level takes 1.024 s × 2^(−s / 8). An arrival raises an interrupt with
the status `80H | p | file bit`; the end of a one-shot PCM wave raises one with `p + 1`.

**Note start** (`voice_start`, per voice; the times are from that note, fast mode):
1. `voice_silence`: both ramps of both partials down at speed 127, file 0 to 0, file 2 to 96 (the level a held
   partial has); `voice_busy[voice]` = 0FH. Each arrival interrupts; `la32_int` answers with a hold and clears one
   bit. `voice_start` computes pitch and WAVE words meanwhile and then waits for 0 (in the note the reset hold
   follows 0.9 ms after the first ramp word).
2. PITCH of the first partial = FFFFH: both partials are held in reset. CTRL, WAVE, then per partial
   `tvf_env_start` (synth only) and `tva_env_start`, then the two PITCH words: both start in one frame.
3. Voices are started one after the other: the two tones of a Dual note begin 3 ms apart.

**The envelopes as arithmetic.** key = semitones from C4 after key shift (−48 … +48), vel = velocity,
tab[n] = `dist_speed_tab` = 8 · log2(100 / n), `>>` arithmetic, all values bytes.

| | TVF envelope (file 0 of a synth partial) | TVA envelope (file 2; file 0 of a PCM partial) |
|---|---|---|
| per note | scale = min(255, depth · f / 64), f = 109 − VR + VR · vel / 64 − (key >> (4 − DKF)) [DKF 0: no key term]; kt = key >> (5 − TKF) [TKF 0: 0] | base = max(0, level + 31 − (\|VR\| + \|VR\| >> 1: 1.5 · \|VR\| truncated) − resonance / 2 [synth] + velocity term − bias); velocity term = VR · vel / 64 (VR > 0) or \|VR\| · (128 − vel) / 64 (VR < 0); bias = `tva_bias_gain`[Blvl] · semitones beyond the bias point / 32, but a product ≥ 1000H gives base 0 (the levels are still added: target = L1; the partial is not silenced); kt = key >> (4 − TKF) [TKF 4: key; 0: 0]; vt = (vel − 64) >> (6 − velocity follow): velocity follow 0 is not "off", −1 for velocities 1–63 |
| level L → target | scale · L / 256 | base + L; a sustain level 0 → 0 |
| segment 0 (at the start: to L1) | x = tab[target] + T1 − kt | x = tab[L1] + T1 − vt − kt (TKF 4: − vt − 4, findings B2) |
| segments 1–3 (`la32_int`: to L2, L3, the sustain level) | x = tab[scale · \|ΔL\| / 256] + 1.25 · max(1, T − kt) | x = tab[\|ΔL\|] + 1.25 · max(1, T − kt) |
| release (`voice_release`) | x = 1.25 · max(0, T5 − kt); target 0 or scale · 100 / 256 by EndL | x = 1.25 · max(0, T5 − kt); target 0 or base + 100 by EndL; a one-shot PCM wave always 0 |
| the word | speed = 128 − x, x limited to 1 … 127; direction by the levels (release: by EndL); T1 = 0 (TVA also L1 = 0): low byte FFH = at once | the same |

- *Units:* a file 0 level is 1/16 octave of cutoff relative to the partial's pitch; a file 2 level is 1/16 octave
  of amplitude (0.376 dB). Level 100 + 31 + envelope level 100 + the largest velocity term 24 = 255.
- *Time:* a segment over the distance its tab[] entry was taken for lasts 1.5625 ms × 2^(τ / 8), τ = the time term
  of x (T1 as it is; 1.25 · T for the others: findings O9). The first level segment starts at the hold level 96 (PCM:
  0), not at base, so its real distance differs from L1.
- *Example* (the note of `fw/cov/extra/note.txt`: patch 1-1, upper partial 1, C4, velocity 100): depth 5, VR 5 → f = 111, scale = 8; L1 86 →
  target 2; x = tab[2] + T1 = 45 + 75 = 120 → the word 0208 (target 2, up, speed 8), as logged. TVA: base = 100 + 31
  − 9 + 9 = 131, L1 90 → target 221; x = tab[90] + 36 = 37 → DD5B; the ramp reported after 48.26 ms = 1544 frames
  for 125 levels (model at speed 91: 12.34 frames per level).
- *Faults:* findings B1 (the key term of f is not limited: a soft high note with DKF and a large VR gets the full
  depth), B2 (TKF 4 of the TVA), S4 (the releases compute tab[] and do not use it), O9 (T1 on another scale).

**The interrupt** (`la32_int`, L:0BAA, INTE0 through the slot 2006; register bank 3). It reads the status and
writes, for the ramp that reported, by its segment number (`ramp0_seg` / `ramp2_seg`):

| Segment number | Meaning | The handler writes |
|---|---|---|
| 0, 1, 2 | on the way to L1, L2, L3 | the number + 1 and the next segment's word (to L2, L3, the sustain level) |
| 3 | on the way to the sustain level | 0000H: hold |
| 5 | a release ramp or a `voice_silence` ramp | 6, the ramp's bit in `voice_busy` cleared, 0000H |
| 6 | at rest (also the init value) | — |
| (end of a PCM wave) | | 007FH to file 0 (silent at once), CTRL with b15 set, twice; then as 5 |

Every path ends in a word for the ramp that reported: in the LA32 model an arrived ramp reports again in every
frame until its word holds or has a new target. On the ramp path the handler enables interrupts (`EI`) while it
computes; each pair of bytes of an LA32 word is written under `DI`, in the handler and in the main code, because the
chip has one low-byte latch. The envelope parameters are read from the temporary area when a segment begins: an
edit acts from the next segment on, and the EPROM silences all voices (`voice_silence`, all 16, and waits) before
it sets up a patch.

**Release** (`voice_release`): the pitch envelope's state to 83H (its key-off step), then per partial
`tvf_env_release` (synth) and `tva_env_release`: one ramp each to the end level, segment number 5. The direction
follows the end level; in the note of `note.txt` the words come 9.5 ms after the note-off message (fast mode). When the ramps
arrive the handler holds them; nothing else marks a voice as finished in this range, and the EPROM's voice
assignment does not ask: a released voice is back in the free list at its note off, its release is cut when the
voice is taken again ("Voices").

**The pitch word** (`partial_pitch`): pitch_base (1064H + master tune) + key · key follow + the partial's offset
(coarse, fine, tone fine tune) ± pitch envelope ± modulation ± bender, − 4000H for a PCM partial; the offset, the
bender and the key term are converted from 1/256 semitone to the LA32's 4096 per octave by × 4/3 (hence the thirds
in `keyfollow_tab`), the pitch envelope and the modulation words are in the LA32's unit already ("Tone parameter → LA32 word"), limited
to 8000H … 6800H and written with bit 15 inverted: 0000H … E800H, never the reset hold Fxxx.

**Old and unused code.** Mask -022 carries two patches (jumps to L:1949 and L:1971 with the old code left behind
them; the second turned the TVF depth key follow round and made B1), and bank 6 carries the EPROM's own versions of
the same two corrections, uncalled (findings O6, O8).

## While a note sounds: pitch envelope, LFOs, portamento, modulation

Written from the commented source (`fw/ann/irom.asm.ann` L:0FF8–1948); the evidence for each statement is at the
place named, and a note with pitch envelope and vibrato was followed word by word in an emulator run
(`fw/cov/extra/pitchmod.txt`). Parameter names are Roland's (owner's manual p.
64–68, 77 / 78, 85, 91; patch factors p. 43 / 44).

**Two clocks.** Everything that moves is computed in RAM by the **timer 1 handler** (L:27AA, every 10.24 ms, register
bank 2): `portamento_tick`, `penv_tick`, `lfo_tick`. It writes no LA32 register. The **voice update** of the main
loop (L:287B, a pass every 8.8–9.3 ms, 113 a second in that note, fast mode) reads those cells: `voice_pitch_write` puts
`partial_pitch`'s sum into the PITCH word of every partial, and `smooth_write` writes the twelve SMOOTH words. So a
value changes at most every 10.24 ms and reaches the chip up to one pass later; the chip slews SMOOTH entry 0
itself (about 1/64 of the difference per 32 kHz frame [D]; entries 1 and 2: [D: bench K2, MIDI + audio: both slew, entry 2 8.2 ms on chip and model]), PITCH steps.
Interrupt levels (NEC manual 5.1.1; the timer group's level is TMIC0's): MIDI 0, the LA32's interrupt 6, both timers
7. `la32_int` can interrupt the timer 1 handler, not the other way round. The main code reads and writes every
shared word under `DI`, and the four routines that restart LFOs from the voice update run with timer 1 masked.

| Quantity | Routine, clock | Cell (unit) | Arithmetic |
|---|---|---|---|
| key pitch with portamento | `voice_start`; `portamento_tick`, 10.24 ms | `key_pitch`[voice] (1/256 semitone from C4) | target = 256 × key. Portamento off, or time 0: the target at once. Else ± 4 × `porta_rate_tab`[time] per tick, not beyond the target: a rate, 389 semitones / s at time 1, 165 at 50, 1.5 at 100. `partial_pitch` multiplies the cell by the key follow |
| pitch envelope | `voice_start` (level 0), `voice_release` (83H), `penv_voice`, 10.24 ms | `penv_value`[voice] (1/4 LA32 pitch unit); `penv_pitch` = value / 4 (4096 per octave) | level L (−50 … +50) → ± `penv_level_tab`[\|L\|] × f, f = 65 / (vel + 65) / 2 / vel + 2 for velocity range 0 / 1 / 2: ±50 = ±1 / ≤1.48 / ≤1.98 octaves. Segment n (to level 1, 2, sustain; after key off to the end level): t = time + ((−key) >> (5 − TKF)) [TKF 0: no key term], limited to 0 … 50; step per tick = ±(\|target − value\| / d(t) + 1), d = `penv_time_tab`[t] for t < 32, 4 × `penv_time_tab`[t] from 32 on (1 tick at t = 1, 40 at 20, 130 at 31, 1020 at 50 = 10.4 s); t = 0: at once. Every segment takes at least one tick |
| LFO (3 per tone) | `lfo_tick`, 10.24 ms | `lfo_out`[LFO] (−4000H … +3FFFH) | phase −= `lfo_rate_tab`[rate] = 16 × 2^(rate / 10) per tick: 0.0238 Hz × 2^(rate / 10) (41.9 s … 41 ms). TRI and SAW ±8000H starting at the top, SQU 7FFFH / 0, RND a new word of mask ROM code twice per period (findings O1). Value × fade / 2. Delay: 3F00H / `lfo_rate_tab`[100 − delay time] ticks at 0 (1 tick … 10.3 s), then the fade amount grows by `lfo_fade_tab`[delay time / 8] per tick to FFH (2 ticks … 2.6 s) |
| LFO restart | `lfo_restart_upper` / `_lower`, `lfo1_key_sync_upper` / `_lower`, voice update | | first note of a tone after all its keys are up: sync ON or KEY → phase to the top; delay time ≠ 0 → the delay starts again. Another note while one sounds: only LFO-1 with sync KEY → phase to the top, the delay left alone |
| vibrato | `lfo_tick` (`pmod_lfo_word`) | `pmod_lfo`[tone] (LA32 pitch units, ≤ ±2047) | LFO-1 before fade (±8000H) × D >> 16, D = min(0FFFH, 65 × ((c[LFO depth] × fade) >> 9) + 65 × ((c[lever] × modulation) >> 8) + 65 × ((c[aftertouch sens.] × aftertouch) >> 8)), c = `pmod_depth_tab` (0–100 → 0–127). `partial_pitch`: + for LFO mode (+), − for (−) |
| vibrato, mode A&L | `lfo_tick` (`pmod_ctrl_word`) | `pmod_ctrl`[tone] | the same with the two controller terms only, no delay |
| pulse width modulation | `smooth_write` (`pw_mod_word`), per pass | SMOOTH entry 8g + 0 (256 = one step of the pulse width byte; 8000H neutral) | 8000H + ((4000H ± lfo) × 2.5 × depth × 257 >> 16) ± (\|range\| + \|range\| >> 1: 1.5 × \|range\| truncated) × aftertouch × 32: an LFO only widens, by up to 125 steps at depth 100 |
| cutoff modulation | `smooth_write` (`tvf_mod_word`) | SMOOTH entry 8g + 1 (256 = 1/16 octave; 8000H neutral) | 8000H ± lfo × depth / 256 ± (\|range\| + \|range\| >> 1: 1.5 × \|range\| truncated) × aftertouch × 16: ±25 steps (1.56 octaves) at depth 100, up to 79 steps by aftertouch; above 8000H the same rule through CF60H, the largest aftertouch word [D: bench K1, `make check-la32-k1`] |
| level modulation | `smooth_write` (`tva_mod_word`) | SMOOTH entry 8g + 2 (256 = 1/16 octave of amplitude, below FFFFH) | F5FFH − ((4000H ∓ lfo) × depth / 256) − (2 × \|range\|)² × a, a = 127 − aftertouch (range ≥ 0) or aftertouch (range < 0): 10 steps down at rest, the LFO takes up to depth / 2 steps more |

lfo = `lfo_out` of the LFO that the partial's "LFO Select" names, negated for a "−n" setting; range = aftertouch
range − 7; aftertouch and modulation 0–127 from the EPROM's controller cells. Group g = the LA32's 8-slot group in
which the partial plays: upper partial 1, 2, lower partial 1, 2 = groups 0–3 (the tones swapped when only the lower
one has ring modulation; in Whole mode groups 2, 3 = upper partial 1, 2 again). **A tone with ring modulation gets
partial 1's three words in both its groups** (the manual's "Ring" mark on these parameters). The units of the SMOOTH
words are the LA32 model's (`la32_registers.md`, "Register files").

**The pitch envelope's state** (`penv_state`[voice]): 80H + n = segment n begins at the next tick (80H from
`voice_start`, 83H from `voice_release`, 81H / 82H from `penv_voice` on arrival); n = running; C3H = at the sustain
level, held; C4H / 44H = stopped. `voice_start` also writes 00H for the time it sets the partials up, which the tick
reads as "segment 0 running" with the previous note's step: **findings B3**.

**Examples checked against a log** (`fw/cov/extra/pitchmod.txt`: patch 1-1, upper partial 1 with P-ENV (+), levels
+20 / −20 / +10 / 0 / −10, times 20; LFO depth 8, LFO-1 delay 50; C4, velocity 100; `make fw-la32who
FW_SCRIPT=fw/cov/extra/pitchmod.txt FW_FROM=9.9 FW_TO=13 FW_WHO_OPT="--pitch --smooth --partial 0 --partial 2
--watch 0DEA:BC=00 --watch 0E17:BC=00"`):
- *Pitch envelope:* level 0 = +20 → `penv_level_tab`[20] = 42, × 65 = 2730, / 4 = 682: the first PITCH word is
  013DH + 682 = 03E7H, written 83E7. Level 1 = −20: distance 5460, d(20) = 40 ticks, step 137 → 34 per tick in the
  word: 83E7, 83C5, 83A3 …, −683 after 0.41 s. Sustain 0; after key off down to −244 (−975 / 4).
- *Vibrato:* 0 for 0.33 s (delay), then fading in; at full fade D = 65, the word swings ±31 (32767 × 65 >> 16).
  All 351 PITCH words of 3.1 s equal 013DH + `penv_pitch` + `pmod_lfo`.
- *Level modulation* (TVA MOD LFO +3, depth 10, range +1, no aftertouch): F5FFH − ((4000H − lfo) × 10 / 256) − 508;
  with lfo = +2065 the word is F1D4, as logged; all 350 words of 3.1 s agree.
- *Portamento* (`fw/cov/extra/lfomodes.txt`, controller 5 = 60 → time 47, C3 then C5): `key_pitch` goes from −3072
  by 528 = 4 × `porta_rate_tab`[47] per tick to +3072 in 12 ticks.

**Faults and oddities:** findings B3 (the state 00H), O1 (the random numbers), O12 (ones' complement, finished by
the EPROM), O13 (one table entry), and the explained items there (delay and sync KEY, portamento as a rate, SQU).

## Tone parameter → LA32 word

Every LA32 word the tone code writes, as a formula of the tone parameters, with the instructions it comes from. The
code is the mask ROM's (`fw/ann/irom.asm.ann`) but for the bend words (EPROM, `bend_update` L:2F98), the structure set-up (bank
4, `structure_setup` B4:AA00) and the +1 of the timer 1 handler (L:27B6-27CC). **Each formula is restated in
`model/tools/tonecheck.py`** (one function per routine, the tables read from the images at the addresses the code
uses) **and compared word by word with five emulator runs** (`make check-fw-tone`; the emulator runs the images' own
code, so a difference is a wrong reading here first). The program is the exact statement; this section says it in
words. Notation: `pct[]` = `pct_to_byte` L:02EC (0-100 → 0-255), `kf[i]` = the word of `keyfollow_tab` L:01F1 (i = the
key follow parameter 0-16; 0-2 count as negative), `tab[]` = `dist_speed_tab` L:008C, v = the voice, p = the LA32
partial, a "word" lands at file · 40H + 2p (low byte first, the high byte commits).

**The runs** (`fw/cov/extra/tone_*.txt`, written by `tonecheck.py scripts`; factory patch 1-1 "Fantasia" loaded at
8.0 s: key mode Dual, upper structure 1 synth + synth, lower structure 6 PCM + PCM with wave 12 one-shot and wave 68
looped, so every note starts a synth pair on voices 0-7 and a PCM pair on voices 8-15; then DT1 edits of the temporary
area and notes; `--fast`, `--la32-log-pc`, `--watch` on the cells the formulas read, `--mark` at the timer 1 tick's
start and end. The word contents do not depend on the emulator's timing: every input that moves on its own clock is
taken from the cell as the reading instruction read it.)

| Run | What it varies | Formulas it covers | Emulated / wall |
|---|---|---|---|
| `tone_ctrl` | structure pairs (2,1), (1,4), (7,5) and back to (1,6); structure 3 with PCM waves 0, 46, 47, 99; waveform 0 / 1; resonance 0, 2, 3, 20, 30; key mode Whole | pairing (1C0 / 1C1), CTRL low and high, PCM selection, O7 | 26.4 / 17.6 s |
| `tone_wave` | pulse width × velocity range × velocity; the five pairs (TVF key follow, pitch key follow) at C2 / C6; bias point "<C4" / ">C4" × level 0 / 7 / 14; both cutoff clamps; coarse 72 with cutoff 28-100 at C8 (the limit against the pitch) | the WAVE word | 24.8 / 13.8 s |
| `tone_env` | TVF depth, velocity range, depth and time key follow, T1 0 / 1 / 100, levels equal and reversed, end level 0 / 1, B1's wrap; TVA velocity range, bias both sides incl. a product ≥ 1000H, velocity follow 0 / 2 / 4, time key follow 0 / 2 / 4, T1 = 0, L1 = 0, the x overflow, sustain 0, resonance 30; a one-shot PCM wave held past its end | the first ramp words, the segment and release words, the end of a wave | 49.9 / 30.5 s |
| `tone_pitch` | coarse 0 / 36 / 72, fine, tone fine tune, key shift with the octave fold, pitch key follow 0, 2, 3, 11, 14, 15, 16, the master tune (RPN 1), both clamps, the bender's three modes with E0 at three values, bender range, after bend range, portamento up / down / times | the PITCH word, pitch_base, the key, portamento, the bend words | 31.9 / 20.8 s |
| `tone_mod` | P-ENV velocity range 0 / 1 / 2, levels ±50, times 0 / 1 / 31 / 32 / 50, time key follow; LFO waveforms × rate × delay × sync; LFO modes + / − / A&L with modulation and aftertouch; PW / TVF / TVA LFO select 0-5, depth, aftertouch range; ring, the swap of row 2, Whole | P-ENV, the LFOs and vibrato words, SMOOTH | 35.6 / 21.8 s |

**Results** (`tonecheck.py check`, the run of 2026-12-06): every group equal.

| Group | Words / cells compared, all equal | Branches reached |
|---|---|---|
| per pass (`tone_values_derive`'s cells) | 304 988 | PCM loop / one-shot, synth saw / square, ring, the TVA level of both kinds |
| pairing 1C0 / 1C1 | 44 | rows 0-3, two tones, Whole |
| CTRL | 738 | synth / PCM loop / PCM one-shot, ring, voices 8-15 |
| WAVE | 738 | every sign case of the pulse width term, both pulse width clamps; bias "<" / ">" with +, −, 0 and outside; the four key follow sign cases and the four key × follow cases; both cutoff clamps; the pitch limit kept at 157H, at 158H, applied |
| TVF start | 375 | DKF 0, 1-3, 4 with key < 0 and ≥ 0, B1's wrap; scale 255; T1 0; x at 1 and 127 |
| TVA start | 738 | file 0 / 2, base 0, bias < / > / ≥ 1000H / outside, L1 0, T1 0, TKF 4 (B2), velocity range ±, the x overflow, velocity follow 0 / 2 / 4 below and above 64 |
| segments | 4 524 | TVF and TVA segments up and down, sustain 0, the hold |
| releases | 1 113 | end level 0 / 1 for both, the one-shot PCM wave → 0 |
| end of a wave | 570 | – |
| PITCH | 578 001 | key ± × follow +, −, 0, s1 / s2; the bender NOM ±, KEY in all four sign cases; LFO + / − / A&L; P-ENV ±; PCM − 4000H and its overflow; the clamps 6800H (also by overflow) and 8000H |
| pitch_base, the key | 18 054, 369 | the octave fold and none |
| P-ENV level 0 | 738 | velocity range 0 / 1 / 2 |
| timer 1 tick: portamento, P-ENV, LFO | 16 322 ticks each | up / down; P-ENV set-up for the three ranges, rise / fall, t = 0, t ≥ 32, t clamped at 0 / 50, arrival, overflow; LFO delay, delay end, fading, faded, all four waveforms, RND's new value, both limits |
| SMOOTH | 216 600 | select 0-5, aftertouch range ±, the PW clamp, ring, the swap, Whole |
| bend words | 531 | bender ± with after bend +, − and 0 |

`tonecheck.py selftest` plants one fault in each group's restatement and requires that the runs find it: all 17 found
(16 min; the end of a wave has no restatement to make wrong: its words are copies of cells). While the checker was
written, four differences came up; each was a fault of the checker (a byte read where the code reads a word; an input
taken from the restatement instead of the cell; a word restated before a timer tick that came between the two
`partial_pitch` calls of `voice_start`; state carried from one run into the next), none of the code's reading.

**Not reached by any case** (from the branch lists above): a TVF segment 1 or 3 that rises, a TVA segment 3 that
rises (the words written at the arrival of TVF segment 0 or 2 and of TVA segment 2: `tonecheck.py`'s branch "seg s"
names the segment that arrived), a TVA first word with x below 1, velocity follow 2 with a velocity ≥ 64, the bend word with the bender down and
after bend ≠ 0. They are the same
instructions with the other sign as cases that were reached; they stay [F] for these runs. The source's "in no run"
statements are about the 42 coverage runs (`fw-routines` checks them), not about these five.

### TVF cutoff, all terms

The cutoff of a synth partial is the sum of three words the firmware writes, which the chip adds and takes relative
to the partial's pitch ("A note", *Units*; `la32_registers.md`). Each term is stated in one place:

| Term | Word, when written | Parameters | Where |
|---|---|---|---|
| the base | the WAVE word's high byte, at the note start only (an edit of the cutoff acts from the next note) | cutoff, TVF bias point and level, TVF key follow against the pitch key follow; limited, and lowered against the start pitch (158H) | formula 3 below; `partial_wave_word` L:07B6 |
| the envelope | the file 0 ramp: the first word at the start, a word at each arrival, the release at key off | TVF depth, velocity range, depth and time key follow, the levels and times | the TVF column of "The envelopes as arithmetic" ("A note"); formulas 4 and 5 below |
| the modulation | SMOOTH entry 8g + 1, every pass (the chip slews it) | LFO select and depth, aftertouch range × the aftertouch | "cutoff modulation" in the table of "While a note sounds"; `tvf_mod_word` L:113B |

### The formulas

**1. Structure and pairing** (`structure_setup` B4:AA00, at a structure or key mode change). The row = the ring bit
(bit 2) of `structure_bits[upper]` (L:02E5) + 2 × that of the lower tone (B4:AA51-AA5F; in Whole the lower voices take
the upper structure, B4:AA4D). 1C0 / 1C1 = 55 / E1 for row 0, 75 / F1 for rows 1 and 2, 55 / C1 for row 3
(`la32_pair_tab`); `smooth_group_swap` = 20H in row 2 only. The partials of a voice: `voice_partials` (L:00F1) row r.

**2. CTRL** (`partial_ctrl_set` L:045E, four calls from `tone_values_derive`; written at a note start only,
`voice_start` L:070D-071E). Low byte from `structure_bits[s]`: b7 = PCM, b5 = ring, b6 = (PCM: not ring; synth:
`PP_WG_WAVEFORM` bit 0), b4-0 = 00H for partial 1, 17H for partial 2 (output 0, pan 7); voices 8-15 get the pan
inverted (XOR 07H, L:070B). High byte, a synth partial: r = resonance + 1, `r | ((r << 3) & E0H)` (L:04D4-04E7): b12-8
the resonance amount, b15-13 the index of the resonance gain [D: `la32_registers.md`]. A PCM partial: `(pcm_length_tab[w]
<< 4) | 08H` (L:04B3-04BA), b15 set for a looped wave. O7: with bank 4 selected (the set-up's own calls) the window
reads FFH; the next pass rewrites the cells with bank 6 before a note start reads them [F] [E: tone_ctrl].

**3. WAVE** (written at a note start only; L:0724-0737). A PCM partial: `pcm_start_tab[w] × 0101H` (L:04C7-04CF,
copied at L_0698). A synth partial (`partial_wave_word` L:07B6): low byte, the pulse width, = `pct[PW] + (velocity −
64) · (PW velocity range − 7)`, limited to 0 … 255 (L:07C5-07FC). High byte, the cutoff base: c = 128 · (cutoff + 27) +
bias + key · D (16-bit signed), with key = the note − 60 after the key shift and fold (no portamento):
- bias (L:0809-083B): the distance = (point − 27) − key on the "<" side, key − (point − 27) on the ">" side (bias point
  bit 6), 0 if negative; bias = `tvf_bias_gain[level]` (L:08EC) × distance, negative for levels 0-6;
- D (L:0847-088B) = kf_hi[TVF key follow] − kf_hi[pitch key follow], each the high byte of `keyfollow_tab` with the
  sign of its parameter; the product key · D in four sign cases (L_088C-08B7);
- c ≥ 4000H → 3FC0H, c < 0 → 0 (L:08B9-08CC); hi = c >> 6; **if start_pitch_hi + hi ≥ 158H, hi is lowered so that the
  sum is 158H** (L:08D2-08DF).

**4. The first ramp words.** TVF, file 0 of a synth partial (`tvf_env_start` L:08FB → L_1971): f = (109 − VR + (VR ·
velocity · 4) >> 8) & FFH; the depth key follow term kt = key >> (4 − DKF) (DKF 0: none; DKF 4: the key itself, taken as not negative, so a key
below C4 wraps as well) is taken off f, and a kt larger than f wraps (findings B1; the limit to 0 at L:19A7 is reached
by no parameter: f ≤ 207, a negative term ≥ −24); `tvf_env_scale[p]` = 255 if depth · f ≥ 4000H, else (depth ·
f) >> 6; `tvf_time_ofs[p]` = key >> (5 − TKF) (0 for TKF 0); target = (scale · L1) >> 8; the low byte FFH for T1 = 0, else
80H − x with x = tab[target] + T1 − tofs limited to 1 … 127. TVA, file 2 (PCM: file 0) (`tva_env_start` L:09AE): the
per-pass level (L:0411-045D) `partial_tva_level` = max(0, level + 31 − (|VR − 50| + |VR − 50| >> 1) − (synth:
resonance >> 1)); the bias as for the TVF with `tva_bias_gain` (L:0AB2): a product ≥ 1000H gives base 0 (the levels are
still added), else bias = product >> 5; the velocity term (4 · (VR − 50) · velocity) >> 8 for VR ≥ 50, (4 · |VR − 50| ·
(128 − velocity)) >> 8 below; `tva_base` = max(0, level + velocity term − bias); target = base + L1; time terms vt2 =
(velocity − 64) >> (6 − velocity follow) (arithmetic: **−1 for velocities 1-63 at velocity follow 0**) and the key term
key >> (4 − TKF) (TKF 4: `tva_time_ofs` = key but the term is 4: findings B2); low byte FFH for T1 = 0 or L1 = 0, else 80H
− x with x = T1 − (vt2 + key term) + tab[L1] limited to 1 … 127.

**5. Segments and releases** (`la32_int` L:0BAA at each arrival; `tvf_env_segment` L:0D56; the TVA segment inline at
L_0CDD). Segments are numbered as `ramp0_seg` / `ramp2_seg` count them: 0 = to L1 (formula 4), 1 = to L2, 2 = to
L3, 3 = to the sustain level, 5 = a release. At the arrival of segment s = 0-2 the TVF gets the word of segment s + 1
(from Lcur = L(s+1) to Lnext = L(s+2) or the sustain level, time T(s+2)): target = (scale · Lnext) >> 8; d = (scale ·
|Lnext − Lcur|) >> 8; t = T − tofs (≤ 0 → 1), t' = t + t >> 2 (> 127 → 127); x = tab[d] + t' (0 → 1, negative → 127);
low byte = (−x & 7FH) | 80H when falling. TVA: the same with target = base + Lnext (a sustain level 0 gives 0, L:0D0B),
d = |ΔL| unscaled, the key term `tva_time_ofs`. At the arrival of segment 3: the word 0000H (hold). Releases (`tvf_env_release` L:0ABF,
`tva_env_release` L:0B2A, at key off): end level 1 → target (scale · 100) >> 8 (TVF) / base + 100 (TVA), up; end level 0 →
0, down; x = t + t >> 2 with t = max(0, T5 − tofs), limited 1 … 127; a one-shot PCM wave always ends at 0 (L:0B36-0B3D).
The end of a PCM wave (L_0BD3): file 0 = 007FH, CTRL with b15 set twice, then 0000H.

**6. PITCH** (`partial_pitch` L:0D99, every pass from `voice_pitch_write` and at a note start): the static offset
(`tone_values_derive`) o = 256 · coarse + pct[fine] − 2480H + pct[tone fine tune] − 80H; then
- O4 = ±(min(1FFFH, (|o| · 5555H) >> 16) << 2) (L:0DA6-0DD5): × 4/3 into the LA32's unit, the two low bits lost;
- UP = O4 ± `penv_pitch` (P-ENV mode, L:0DDB-0DFE) ± `pmod_lfo` or + `pmod_ctrl` for A&L (LFO mode, L:0E00-0E4B): these
  two are in the LA32's unit already;
- the bender (mode OFF / NOM / KEY) with b = the bend word of the voice: NOM ±(min(1FFFH, (|b| · 5555H) >> 16) << 2)
  (L:0E52-0E8F), KEY (min(1FFFH, (|b| · kf[pkf]) >> 16) << 2) with the sign of b times that of pkf (L:0E92-0EF4);
- the key term K = ±((|key_pitch| · kf[pkf]) >> 14) with the high part limited to 1FFFH (L:0F0A-0F3C; L_0F65 below
  C4), key_pitch = 256 · key moving under portamento;
- P = K + pitch_base (positive overflow → 7FFFH); a PCM partial P − 4000H (overflow → 8000H) (L:0F44-0F50); P + UP, on
  overflow 6800H if the result is negative else 8000H, then above 6800H → 6800H (L:0F51-0F63); the word = P XOR 8000H.
- pitch_base (EPROM L:2884-2896) = 1064H + (pct[master tune] · 155H) >> 8: 0-339 above 1064H (11B7H seen at master
  tune 100; over MIDI the master tune takes RPN 1's data entry LSB and MSB, the MSB alone changes nothing).
- the key (L_1949-196E): (panel_keys[v] & 7FH) − 60 + key shift − 24, folded into −48 … +48 by octaves.

**7. Portamento** (`portamento_tick` L:1866, every tick): key_pitch moves 4 · `porta_rate_tab[time]` (L:18E3) towards
256 · key without passing it; the time cell by voice group (voices 0-7 / 8-15); at a note start key_pitch keeps its old
value when the switch is on and the time ≠ 0 (L:05A7-05D1).

**8. The bend words** (EPROM `bend_update` L:2F98): bender term = range · ((value >> 7) − 256) (L:3083); after bend
term = 2 · aftertouch · (range − 12) (L:3006); the word = their sum limited to F400H … 0BFFH (`bend_word_set` L:30DE);
the voice's word by `L_2049`[16 · key mode + voice].

**9. P-ENV** (`penv_tick` L:127E → `penv_voice` L:12A1, `penv_note_setup` L:1444; level 0 in `voice_start`
L:05DC-065F): the velocity factor f = 65 (range 0), (velocity + 65) >> 1 (1), velocity + 2 (2); a level's value =
±`penv_level_tab[|L − 50|]` (L:14D5) · f; `penv_pitch` = value >> 2; a segment's time t = Tn + (−key) >> (5 − TKF),
limited 0 … 50; t = 0 jumps; else step = ±(|target − value| / `penv_time_tab[t]` (L:14A2) (/ 4 more for t ≥ 32) + 1) per
tick until it passes the target.

**10. LFOs and vibrato** (`lfo_tick` L:1508, `lfo_wave` L:16C1): phase −= `lfo_rate_tab[rate]` (L:0213) per tick;
TRI 2(p − C000H) for p ≥ 8000H, else 2(3FFFH − p); SAW p − 8000H; SQU 7FFFH / 0; RND the word at 0400H + TM0 (+ C) when
bit 15 of the phase changes (findings O1); the delay grows by `lfo_rate_tab[100 − delay]` to 3F00H, the fade by
`lfo_fade_tab[delay >> 3]` (L:1859); lfo_out = ±(|v| · ((amount · 257) >> 1)) >> 16 in ones' complement. Vibrato:
CD44 = min(FFFH, 65 · ((`pmod_depth_tab`[lever] · modulation) >> 8) + 65 · ((`pmod_depth_tab`[after] · aftertouch) >>
8)) (L:17F4), CD50 = 65 · ((`pmod_depth_tab`[depth] · amount) >> 9); `pmod_lfo` = lfo1_raw · min(FFFH, CD50 + CD44) >>
16, `pmod_ctrl` = lfo1_raw · CD44 >> 16; a negative pmod word gets +1 from the EPROM (L:27B6-27CC, findings O12).

**11. SMOOTH** (`smooth_write` L:0FF8, every pass; file 5, entries 8g + 0 / 1 / 2): PW (`pw_mod_word` L:10CE) =
8000H + (((±lfo + 4000H) · (257 · 2.5 · depth)) >> 16) ± 32 · (1.5 |range| · aftertouch), the aftertouch term limited to
7FFFH; TVF (`tvf_mod_word` L:113B) = 8000H ± (|lfo| · depth) >> 8 ± 16 · (1.5 |range| · aftertouch); TVA (`tva_mod_word`
L:11A9) = F5FFH − (((4000H ∓ lfo) · depth) >> 8) − (2 |range|)² · a with a = 127 − aftertouch for a range ≥ 0, else
aftertouch; lfo = lfo_out[select & 0EH (+ 6 for the lower tone)], negated for an odd select; 1.5x = x + x >> 1. Groups
0 / 1 = upper partials 1 / 2, 2 / 3 = lower (swapped when `smooth_group_swap` = 20H); a tone with ring uses partial 1's
words in both groups; Whole: L_1206. What the chip makes of entry 1 above 8000H and how entries 1 / 2 slew: the bench
takes K1 / K2 (`la32_registers.md`, the SMOOTH entries).

**Points that are easy to misread in the code** (each read again, each settled by the runs): the cutoff base's limit is
158H, not 157H (`partial_wave_word`'s header); pitch_base's range is 0-339, not 0-340; a TVA bias product ≥ 1000H sets
the base to 0 and does not silence the partial (`tva_env_start`'s header); velocity follow 0 is −1 for velocities 1-63,
not "off"; the pitch word's × 4/3 applies to the offset, bender and key terms only (the paragraph "The pitch word"
above).

## The EPROM's low 8 KiB: the L.A. chip test (E:0000–1FFF)

What the CPU reads at 0000–1FFF while /EA is low: the source file `eprom_low` (`fw/ann/eprom_low.asm.ann`), every routine with its header, every
table explained, the mask ROM's code under it written as instructions between `; unreached:` marks (`make
fw-routines FW_RANGE=E:0000-1FFF`: 20 routines and 18 slots, 0 failing, 0 blocks "not yet read"). The image is
the same in v1.01 and v1.02 ([firmware-versions.md](firmware-versions.md)). One way in: Write held at power-on with
PATCH BANK 2 and PATCH NUMBER 6 (`chip_test_enter` L:21A5, /EA low, `br !0080H`); a reset leaves /EA high, so the low
image's own reset vector (E:07B5) is never taken [F][M].

**What it does** [F: the instructions; E: run test-write]:
- `chip_test` (E:0080) copies its nineteen slots (E:0040) to RAM DEC0, because its vectors point there: INTE0 →
  its own LA32 handler `ctest_la32_int` (E:0779), INTE1 → L:2009 (the EPROM's `ga_int`), every other source →
  L:2000 (`power_on`, a restart without reset). It masks every interrupt but INTE0 / INTE1, stores A (left by
  `chip_test_enter`'s MULU) to the LA32's E530 / E531, clears the display, prints the title, silences partial 0,
  selects bank 4 and loads its own chorus and reverb images (`ctest_chorus_load`, `ctest_reverb_load`, through the
  stubs E:1FFA / E:1FFD into bank 4's `chorus_update` / `reverb_update`).
- The key loop (`ctest_loop` E:00F9) scans four keys of the panel's matrix and calls on a newly pressed one:
  COMPARE → **D/A Adjustment** (`ctest_da_adjust`: a square wave on partial 0 at level A0H, dry only, the effects'
  returns 0: the service notes' DAC adjustment, VR1 for least distortion [S: PDF 10]); UNDO → **Muting** (partial 0
  silent); EXIT → **Exit!** (`ctest_exit`: a program on a memory card if C2:8010 holds "D-50 Application", entered at
  8020, else the firmware from L:2000); CARD → **Memory Card ID Display** (`ctest_card_id`: the card's first 32
  bytes, or "Insert Memory Card."). The fifth routine, **Audio Signal Path Check** (`ctest_audio_path`: a looped PCM
  wave through chorus and reverb), has its bit in the key byte, but no key sets it: **unreachable on the D-550**
  (findings O55). The D-50's low image (v2.22) has the same routine and a key for it.
- The texts are two lines of 40 characters; `ctest_lines` sends the second with the address instruction A8H (DDRAM
  28H), which the HD44780U's two-line layout does not have, and the service notes show it on the second line [S: PDF
  10]: findings O56.
- P1.3 / P1.4, set per test (11 / 01 / 10 / 00 for path check, D/A, muting, exit), drive IC21a, whose outputs are
  not connected on the D-550 [S: system.md 2]: on this board they select nothing.
- **Exit into the firmware is a restart without a reset** (`ctest_exit` → `br !L_2000`, `power_on`'s header): it
  arrives with interrupts on (the `ei` at E:0480), /EA low, the chip test's vectors in RAM and INTE0 / INTE1
  unmasked, and `power_on` has no `DI` before `reverb_init` (B4:ADD5). So `serial_init` (L:223E) and `timers_init`
  (L:224F) unmask MIDI and timer 0 while /EA is still low, until `ports_init` makes P0.4 an input (L:226F): a
  request in that time goes through the chip test's RAM table, MIDI and the timer to L:2000 (the restart begins
  again). After it the firmware's handlers run during `delay_120` and `ram_init`, and the LA32's interrupt reaches
  `la32_int` until `engine_init` masks it [F]. A reset's path has interrupts off up to B4:AE90.

**The two images** (which work area, against the firmware's power-on images; the lists in the source, at the
labels): `ctest_cho_image` (E:0631, 176 bytes) → `cho_word` (DE00), the layout of `cho_work_image` (B4:AD24); 31
of 84 words differ: no LFO, all taps 801H, gains only in block B0H, three feeds and five D-registers 7FFH.
`ctest_rev_image` (E:1D00, 512 bytes) → `rev_word1` / `rev_word2` (DC00), the layout of `rev_work_image`
(B4:AB24); 38 first words and 15 second words differ: wet output (35H / 75H) × 1.0, chorus return (21H / 61H) × 1/16,
the dry paths (20H / 60H, 36H / 76H, 5FH) 0. The step lists `ctest_path_steps` (E:02BB) and `ctest_da_steps`
(E:0398) switch between this routing and the D/A test's (dry × 0.375, wet 0).

**Every difference between the low image and the mask ROM** (2963 bytes; [F: a byte comparison by a script]):

| Range | Bytes differing | Mask ROM there | Low image there | Why |
|---|---|---|---|---|
| 0000–003F | 44 of 64 | vector table (RESET → L:0351, the rest → the EPROM's slots 2003 …) | vector table (RESET → E:07B5, the rest → RAM DEC3 … DEF6) | each image's own vectors |
| 0040–007F | 50 of 64 | CALLT table: rows of 00H / FFH (unused) | the nineteen slots (copied to RAM) and seven bytes FF | the chip test's slots |
| 0080–07BB | 1825 of 1852 (in 0000–07BB 1919 of 1980: 61 bytes equal by chance) | tables, reset entry L:0351, voice code to L:07BB | the chip test (code, texts, step lists, the chorus image, `ctest_la32_int`) and at E:07B5 a reset entry equal to the mask's L:0351 + RET | the chip test laid over the image, ending one byte into the instruction at L:07BB |
| 07BC–1A2F | 0 of 4724 | the mask ROM's code from the second byte of L:07BB to L:1A25, ten bytes FF | the same | not overlaid: dead copy (written as instructions in the source file `eprom_low`) |
| 1A30–1BFF | 240 of 464 | rows of 00H / FFH, read by nothing (the source file `irom`) | FF | erased |
| 1C00–1CFF | 256 | message lines (L:1C00 …) | FF | erased |
| 1D00–1EFF | 512 | message lines to L:1F1F | `ctest_rev_image` | the chip test's reverb image |
| 1F00–1FF9 | 32 of 250 | the last message lines (to L:1F1F), then FF | FF | erased |
| 1FFA–1FFF | 4 of 6 | `br !0ACD8H ; br !0AC0FH` | `br !0AF43H ; br !0AE7AH` | the stubs aimed at this EPROM's `chorus_update` / `reverb_update` (findings O16) |

**Unreached in the low image** [F: the trace; every piece between `; unreached:` marks]: the reset entry E:07B5 and
the RAM copy of slot 0 (`br !E_07B5`), Audio Signal Path Check (E:0270–02BA, text and step list), a gate array
handler behind the title (E:01FF–020D: `ga_int`'s body with PUSH PSW / PUSH RP0, never named; the slot of INTE1 goes to
the EPROM's `ga_int`), the copy of the mask ROM (E:07BD–1A25), and in the runs also the card paths (no card) and
the wave-end path of `ctest_la32_int`.

## Versions

D-550 v1.01 against v1.02 (the whole account: [firmware-versions.md](firmware-versions.md); `make check-fw-versions`):
the low 8 KiB and bank 4 are equal; bank 6 differs in two bytes (B6:8F80, read by nothing; B6:BF00, the length code
of PCM wave 1, Marimba: v1.01 plays its 4096 samples, v1.02 only the first 2048); in the main area 1620 statements
only moved, and seven blocks changed: `lcd_init` sends the HD44780's full initialization by instruction in v1.02
(display off, clear, entry mode, missing in v1.01), the four MIDI senders lost a redundant `CLR1 SCM.7`, the fill
L:66DF–69AF is six bytes shorter, and the version text. The service modes, the test mode, the parser, the voice
and effect code are the same in both: what this document says of v1.02 holds for v1.01, but for those blocks [F].

## Next steps

The four items once listed here (the combined view, the LA32 routines, the devices, the emulator) are done.

## Emulator (`model/emu`, `make build/d550emu`)
µPD78312 core plus the D-550 memory map. Each instruction is decoded by MAME's disassembler (linked in) and then executed with the semantics transcribed into `vhdl78312/docs/upd78312/` from the NEC datasheet and user manual.
With your own images of the mask ROM and the EPROM:
```sh
build/d550emu --irom d78312g-022_15179266.ic25 --eprom D550-V1.02.bin \
  --steps 10000000 [--trace t.txt] [--io-log io.txt] [--la32-log la32.txt] [--fx-log fx.txt] [--midi-out out.bin]
```
- **Dump EPROM in the emulator:** the image runs on the real mask ROM, and `decode_dump.py` gets the internal ROM back (CRC `9564903f`) with all 512 blocks over 3 passes.
- **D-550 v1.02 firmware** boots through the mask ROM, init, LCD init, chorus and reverb setup, then shows "Check Internal Battery" (tone RAM starts empty) and the play screen `I-11 … WHOLE SP C2 Bal 00`. The 10 ms timer tick, timer 1, the reverb/LCD handshakes on INTE1 and the chorus status are modelled. `--lcd-log` prints every screen change.
- **The defaults follow the bench.** Each earlier default stays
  reachable, so that a log or a capture comparison made before can be made again; `build/d550emu --help` lists them:

  | | default (the bench's) | the earlier default |
  |---|---|---|
  | CPU timing | the cycle mode (below); `--cycle` names it and changes nothing | `--fast`: the manual's estimate (about 3 × faster) |
  | the LA32's four output words | saturated to 16 bits (the DR bus; `docs/la32_registers.md`, "The output sum beyond 16 bits") | `LA32_SUM=wide`: the model's wider sum (`LA32_SUM=wrap`: its low 16 bits) |
  | the reverb chip | the step machine (`model/emu/mb87126_step.h`, = `hdl/mb87126`) | none: the frame core's `frame_tone` is gone (`--reverb-step` / `--reverb-core` are accepted and change nothing; `--partial2-same-frame` is gone) |
  | the chorus chip | the program ROM interpreter (`model/emu/mb87137_rom.h`, ROM image `model/tools/ramprog/mb87137_rom.txt`, `--chorus-rom FILE` another), fed with Y3 as the clone pairs it | none: the integer model `mb87137_int.h` left the emulator (it stays checked against the ROM in check-chorus); `--chorus-float` is the behavioural model, a listening option |

  Items 2 – 4 reach only a run with `--wav` (the mix runs for the WAV alone); the CPU timing reaches every log.
  `LA32_SUM=wide` changes only the behavioural path (`--reverb-behavioural`): the four bus words the step machine takes
  have 16 bits whatever the switch. The earlier reverb and chorus defaults have no option: they were not
  the chip's (`docs/emu-clone-differences.md`, D1 / E2).
- **The effect chips' take of a write** (`docs/emu-clone-differences.md`, E2). The chorus takes a program
  write (F001, behind F007 / F000) by one rule, `Mb87137Rom::take_word`: from the commit's clock in the chorus frame,
  the first clock with phase ≥ 6 (of 24) in a word without a coefficient fetch; the program acts from the word behind
  it, inside the running frame, and from the next frame if no such word is left (chip evidence: the 63 registers' write
  timing records, `docs/mb87137.md`; `make check-emu-chorus-take`). The commit is **in the cycle mode the end of the
  F001 write cycle** (the strobe's rise, exact on the emulator's crystal grid); **in the fast mode the end of the
  instruction**, the nearest instant it has (no bus cycles): a write can act up to one instruction's length (a few µs,
  at most a word or two of the chorus frame) later than on the chip. The reverb / EQ words are applied in the next
  frame, as the clone's step 7F takes them: no chip record measures their take time, so there is no other rule to apply.
- **The serial transmitter** (`vhdl78312/model/emu/sertx.h`, cpu.md 6.8): the baud rate generator counts from the
  BRG write, TxB moves to the shifter at its middle output, STF 6 states later, the 16 SCM formats and the I/O mode,
  /CTS the pin (ground on the board) in control mode. The cycle mode takes a write in its cycle's state 1; the fast mode
  at the instruction's end. MIDI OUT logs (`--midi-out`) get a byte when it moves into the shifter. `--txd-log FILE`
  writes the TxD / /SCK pins and STF's sets (`make check-emu-serial`). The receiver is the byte-level model as before.
- **CPU timing:** the cycle mode (the default; `--cycle`) takes the states of every step from the state-by-state bus /
  queue model (`vhdl78312/model/emu/busq.h`); `--fast` takes the manual's
  estimate instead (below, "Timing follows the manual"). `--bus-trace f` writes one line per bus cycle (not with
  `--fast`); `--pclk-phase n` sets the counter-unit clock phase at reset. At exit the run lists the timing classes it used
  that are not measured on the chip.
- **The external interrupt pins:** INTE0 (the LA32's /INT), INTE1 (the
  gate array's INT2), INTE2 and NMI (both tied high) are pins of the CPU (`Cpu::set_pin`), and their requests come from
  the chip's input circuit (`vhdl78312/model/emu/extint.h`; `vhdl78312/docs/upd78312/cpu.md` 6.9): the pin sampled once per state, a
  change of level taken at the second equal sample in a row, INTM's edge selection on that, EXIF0 - 2 set two states
  behind the deciding sample (NMI at the sequencer five states behind it, taken with IE = 0 through 0002H). A pulse
  shorter than two states makes no request. The LA32's /INT is the clone's (`docs/la32_registers.md` "/INT step":
  INTF taken at every slot start, raised by a clear); INT2 is high for `T_REL` = 32 crystal cycles behind every read of
  F9BF, whatever is pending or arrives meanwhile (`docs/system.md` 7.7). A pin change made by a CPU access (the LA32's clear, the
  F9BF read) takes the end of that access's bus cycle; **`--fast` has no cycles: there it takes the end of the
  instruction, and the samples run on fast mode's state count** (the manual's estimate), so its edges stand against
  the program as its states do. The emulator couples the CPU to the LA32 by whole instructions: a test of the LA32
  that lies in front of a clear's time makes no report (`la32_t::clear_at`); a pin change given behind a later one
  is taken at the later one's time and counted (the exit line `external pins: N changes given behind a later one`).
  P2's bits read the pins; P0's input bits read 1 (the /EA net). `make check-emu-extint`, `check-emu-int`.
- **LA32 log:** `--la32-log f` writes one line per register write, `<microseconds> <offset> <value>` (the format the shift
  test compares and `la32log.py` and `remonchips.py la32` read). With `--la32-log-pc` every line has a
  fourth column, `VIEW:ADDR` of the instruction that made the access (the views of `--cover`), and the reads of the
  interrupt status are logged too (`<microseconds> RD <value> VIEW:ADDR`). Off by default: an instruction's address
  moves in a shifted build. `la32who.py` uses it.
- **Debugging:** `--tail f` writes the last `--tail-n` instructions at exit; `--profile f` writes a PC histogram. Avoid `--trace` for long runs (~100 bytes per instruction).
- **Memory watch:** `--watch LO[-HI][:r|w]`
  (hexadecimal, repeatable; without `:r` / `:w` both directions) with `--watch-log f` writes one line per **data
  access of the CPU** to an address of a range: `<microseconds> R|W VIEW:ADDR VALUE VIEW:PC` (time and views as in
  the LA32 log with `--la32-log-pc`; `R:` = C000 and up). Every memory counts: mask ROM, EPROM, the window with its
  bank, work RAM, the devices, internal RAM, SFRs. Instruction fetches are not accesses; registers used as registers
  are not accesses (a register reached through its saddr address is). The pushes and the vector read of an
  interrupt entry have `INT` in place of the instruction. `--watch-sum f` counts the same accesses instead of
  listing them (a run of minutes makes millions): at exit one line per address, direction and instruction, `R|W
  VIEW:ADDR VIEW:PC COUNT`. Examples: `--watch FF00-FFFF:w` is the order of the init's SFR writes; `--watch
  CC30-CC3F` every access to `penv_state`; the coverage runs write `build/fw-cov/NAME.wsum` for 0000–FEFF.
- **Call statistics:** `--calls f` keeps a shadow call stack (opened by `CALL` and by an interrupt
  entry, closed by the `RET` / `RETI` that finds SP where the frame left it) and writes per entry `C VIEW:ADDR`
  (called) or `I VIEW:ADDR` (interrupt: the vector's target, i.e. the slot in the EPROM): the number of calls; **the
  stack it needed below the caller's SP**, its own return address (interrupt: PC and PSW) included, without and
  with the interrupts served inside it; **the time** in µs from the start of the `CALL` (the interrupt entry) to the
  end of the return, min / mean / max, and the same without those interrupts. `S` = the lowest SP of the run and
  the instruction that reached it; `F` = frames abandoned (a return address dropped from the stack), returns
  without a frame, frames open at the end. `--mark VIEW:ADDR` (repeatable; `M` lines of the same file) gives the
  distance in time between the executions of one instruction (`--mark L:243D`: the pass of the main loop);
  `--mark-log f` writes every execution. The times are the emulator's: the measured bus model by default, the
  manual's state counts with `--fast`.
- **A MIDI byte at a phase of timer 1:** a script line `<seconds> +tm1:<microseconds> <hex bytes>`
  sends its bytes that long after the first reload of timer 1 (the 10.24 ms tick) at or after `<seconds>`, so that
  a message can be put at a chosen place of the tick (the evidence of findings B3). Lines without it are unchanged.
- `make check-fw-tools` tests the four (`model/tools/fwemutest.py`: the first stack write, the readers of the
  mask ROM's bytes 0400–0601, the timer 0 handler's stack and time, the main loop's pass, a byte 2000 / 6000 µs
  after the tick), and that the LA32, LCD and effect logs are the same with and without them.
- **The gate array's times, the two error answers.** The board model of IC28 (`system.md` 4.1) has the measured
  times as its defaults (`docs/tools.md`); its constants are options so that the firmware can be run against other
  ports. The status is held until F9BF is read; `--ga-fx-int US` = a fixed answer time after the write of F804 in place of the
  measured rule (the next frame start + 25.5 µs); `--ga-lcd-byte US` = the time per byte of a send, 23 µs + bytes × this
  (default 62.5 µs). Microseconds, fractions allowed, kept as crystal cycles (12 per µs).
  `--ga-fx-resend A[-B]` (repeatable): the reverb words number A … B, counted from 1 over the writes of F804, are
  answered with bit 0 ("again"; the reverb chip's parity error output) in place of bit 1, and not
  passed to the chip's model, as the instrument drops a refused word; the effect log has every word the CPU wrote. `--chorus-busy A[-B]` (repeatable): the reads number A … B of F007
  return 80H. With either option the exit prints `effect ports: N reverb words, K answered "again"; M reads of F007,
  L busy`. P2.2 reads the gate array's INT2 as a pin (low while a report is pending, high for `T_REL` behind a read
  of F9BF; "The external interrupt pins" above), so the set-up's poll of it (B4:AE2B) waits for the report.
- **Writes to the tone RAM and the card:** `--nv-log FILE` writes one line per write to the window
  8000–BFFF while the tone RAM or the card is selected, `<microseconds> W VIEW:ADDR VALUE VIEW:PC` (the line of
  `--watch-log`; `T0` / `T1` the two halves of the tone RAM, `C2` / `C3` the card). Every write is logged, also one that is not stored (no card, `--card-protect`, `--card-drop`,
  `--nv-drop`). The coverage runs write `build/fw-cov/NAME.nvlog`.
- **The memory card:** **a model of the firmware's side, not of a card or
  of IC27**; each option says which byte, bit or store it sets. `--card FILE`: a card, 32768 bytes behind banks 2 /
  3 (offset = address − 8000H, + 4000H with P0.6 = 1), read at start and never written back; `--card-out FILE`: its
  image at exit. **C3:BFFF is not memory:** it reads the status byte (FFH; the firmware tests bit 1 "ready" and bit
  0 "not protected"), a write to it is dropped. `--card-protect`: C3:BFFF bit 0 reads 0 and every write to the card
  is dropped. `--card-status VALUE`: the byte a read of C3:BFFF returns, with or without a card (FDH: "Card Not
  Ready"). `--card-drop A[-B]` (repeatable): the card's stores number A … B (from 1) are not stored; `--nv-drop
  A[-B]`: the same for the tone RAM (counted over its writes, the lines `T0` / `T1` of `--nv-log`): a write that
  does not take ("Verify Error"). **Without any of them: no card, every read of the card's banks FFH, every write
  dropped, and C3:BFFF = F8H** (the instrument's empty slot, measured 2026-11-28 in the bench test T1): the firmware sees "Card
  Not Ready", as on the instrument (with FFH it would take the slot for a ready card and fail on its header, "Illegal
  Card"). The exit summary gets a
  line `card: …` only when one of the options is given. Tests: `fwemutest.py`.
- **Tone RAM images:** `--nvram-in FILE` (32768 bytes) is the tone RAM at start and is only
  read; `--nvram-out FILE` is its image at exit. `--nvram FILE` stays "loaded if present, written back at exit".
- **A/D converter** (NEC manual 4.5, PDF 165–170): `--an N=VALUE` sets the value of input ANN (N = 0–3,
  repeatable), `--adcr VALUE` all four; without either every input is 0. The converter runs as ADM says: CS (bit 7)
  starts it, **every write of ADM stops it and starts it anew**, one conversion takes 180 states (120 with FR = 1),
  select mode (MS = 1) converts the input of bits 2–1 again and again, scan mode AN0 … that input in turn; at the
  end of each conversion ADCR gets the input's value and ADF (ADIC bit 7) is set. Not modelled: the external
  trigger (TRG = 1: the converter stands still), the analog side (a value is a byte).
- `fwemutest.py` (in `make check-fw-tools`) tests the three: the logs with every option at its default value are
  those of a run without; the distance between two reverb words follows `--ga-fx-int`; a line to the LCD takes ten
  times as long with ten times the byte time; `--ga-fx-resend 4-259` makes the set-up give up (B4:AE4F), `300` makes
  the update send one word twice (B4:AF0D); `--chorus-busy 1-256` enters B4:B069; the write log has as many lines as
  the exit line counts writes; the battery check reads the value of the input its ADM selects, and ADIC has ADF set.
- **Coverage:** `--cover f` writes every executed instruction start with its memory view (`X VIEW ADDR COUNT`; `L`, `B4`,
  `B6`, `T0`/`T1` tone RAM, `C2`/`C3` card, `R` = C000 and up) and the transfers the code does not spell out
  (`J VIEW ADDR VIEW ADDR COUNT TEXT`: `BR` / `CALL` with a register operand, and every `BR` / `CALL` from outside the window
  into it). Used by `model/tools/fwcov.py`.
- **Panel keys:** `--keys script.txt`, lines `<seconds> <scan line 0-7> <return line 0-7> [hold seconds, default 0.2]`. The
  firmware writes a walking 0 to F93F and reads it back; a pressed key pulls its return line low while its scan line is
  0 (active low assumed; without `--keys` F93F reads FF as before). Positions found so far: `fw/cov/mkscripts.py`.
- **`--fast`: timing follows the manual** (§10.1 table in `vhdl78312/docs/upd78312/timing_part*.csv`,
  the §10.2 formula of NEC's manual for the access states):
  - Per instruction: the state count (taken / not taken, SFR-area saddr, mem addressing mode, n for shifts, PUSH/POP and strings), plus fetch (mask ROM 1 per byte, EPROM 4+m per byte, internal RAM 3) minus idle states, plus (2+m) per external data access.
  - Interrupt entry: 16+8+4m (the stack is external).
  - m = MM.PW (0 after MM=07H). Time runs in crystal cycles: 1 state = 2/8 cycles at STBC CK=00/10.
  - Not modelled: the k waits on timer/counter SFR access, and refresh cycles (RFM=00H, off).
- **MIDI in:** `--midi-in script.txt`, with lines `<seconds> <hex bytes>` or `<seconds> @file.syx [gap_ms]`. Bytes arrive at 31250 baud in RXB with SRF. `--seconds N` runs N emulated seconds.
- **Reception errors** (NEC manual PDF 160, printed 4-81: "… the stop bit is low (framing
  error), or new data is transferred to the receive buffer when the receive buffer is full (overrun error), the
  reception error flag is set to 1 and a reception error interrupt request occurs"). **Overrun:** a byte that arrives
  while the byte before it has not been read from RXB puts itself into RXB and raises SRF and SEF. **Framing:** a
  script byte written `XX!` (hex, then an exclamation mark) arrives with its stop bit low: RXB, SRF and SEF. Chosen
  where the manual is silent [O: chip]: the buffer is "full" from the transfer until the CPU reads RXB (or RXE is
  cleared); the erroneous byte raises SRF like every byte (the firmware relies on it); after an overrun RXB holds
  the new byte. The exit line counts them: `MIDI bytes in: N of M; reception errors: K overrun, L framing` (the
  second part only if there were any). A script line may have any length; a word that is no hex byte stops the emulator
  with an error. Tests: `fwemutest.py` (three
  bytes with interrupts off; `3C!`; a line of 9000 characters; a bad word).
- **LA32:** Nuked-MT32's die-based `la32.cpp` (GPL-2.0-or-later, adapted in `model/emu/la32/`) drives time: one 32 kHz sample is 46.875 CPU states, and the CPU catches up after every partial slot.
  - **INT:** active low on P2.1 and the falling edge of INTE0 (EXIF0, handler 0BAA). The status byte at E000 has bit 7 = ramp done, bits 0–4 = partial, bit 5 = which ramp; bit 7 = 0 means "partial n−1 ended".
  - **PCM:** ROM A at LA32 byte address 0x40000, ROM B at 0x80000 (1 MiB address space).
  - **Output:** `--wav out.wav` writes 32 kHz stereo. By default it goes through the chips' bit-exact models (the table above: the reverb chip's step machine with the per-tone EQ and the reverb, `docs/mb87126.md`; the chorus chip's program ROM, `docs/mb87137.md`) and the analog output high pass of 25 Hz (`--no-output-hp` leaves it out); the LA32's words enter the mix as the DR bus carries them, saturated to 16 bits. `--no-reverb`: dry and chorus; `--no-chorus`: dry only (mono); `--reverb-behavioural`: the fitted EQ (`eq.h`) and the behavioural reverb (`reverb.h`); `--chorus-float` and `--float-mix`: the earlier behavioural chorus and float mix. `--raw-mix` writes the LA32's A/B sides as L/R instead (see `docs/la32_registers.md`).
- **Battery RAM:** starts filled with FF, so the firmware's range check against the limit table at 7D8E fails and loads its defaults. With zeros, the setting "Exclusive" is Off: no DT1 is stored, and a handshake Bulk Load does not work either (`sysex_body` tests `set_exclusive` before anything else; findings B7) [F][E: run exoff]. `--nvram file` loads and saves it.
- **SysEx:**
  - Outside a transfer DT1 and RQ1 are accepted with the device ID = the basic channel: the temporary area 00-00-00 … 00-03-3F, for DT1 also 00-20-00 (patch memory write) and, on the page "Output Mode Edit", 00-40-00 (the reverb work area); the checksum of a DT1 is not tested (findings D4). The memory area 02-00-00 … needs a transfer started from the panel. **Bulk load in the emulator:** handshake: the unit sends RQD and wants DAT … EOD, answering each with ACK (or WSD first; it then takes the range of the WSD); one way: DT1 from 02-00-00 in order, all 34 688 bytes; the bytes are in the tone RAM as they arrive, "Complete ." comes with the EOD or the last byte. Section "Exclusive messages, bulk transfer, MIDI out" has the sequences [F; the sentences here were first written from trials and are confirmed by the code: the handshake wants DAT, not DT1].
  - `model/tools/d50syx.py temp BANK.syx N -o p.syx` turns patch N of a bulk dump into DT1 for the temporary area.
  - Demo: patch 1-1 "Fantasia" (U: Fantasynth, L: FantasyPCM, Dual, split C4, balance 78) plays, see `build/emu/fantasia_demo.wav` after running the example below.
  With the factory bank as a SysEx file (PN-D50-00.syx) and the two images, your own copies:
  ```sh
  python3 model/tools/d50syx.py temp PN-D50-00.syx 0 -o p11.syx
  printf '8.0 @p11.syx 50\n10.0 90 3C 64\n11.5 80 3C 00\n' > demo.txt
  build/d550emu --irom d78312g-022_15179266.ic25 --eprom D550-V1.02.bin \
    --seconds 14 --midi-in demo.txt --wav demo.wav --lcd-log lcd.txt
  ```
- **/EA:** P0.4 as an output at 0 (PM0.4 = 0) switches 0000–1FFF to the EPROM (`ea_update`; PM0 = FFH after reset): Write held at power-on runs the L.A. chip test. It sends each text's second line with the address instruction A8H (DDRAM 28H), and the LCD model, as the HD44780U's two-line layout, has no position for 28H–3FH: the line's first 24 characters are not shown, the last 16 start line 2. The service notes show the line on the display's second line (findings O56).
- **Not modelled:** the A/D converter's external trigger (the memory card's firmware side is modelled: "The memory card" above).

### Reproducibility
Renders are bit-identical from run to run: the LA32 model (`model/emu/la32/la32.cpp`, from Nuked-MT32) initialises
its phase / ramp state RAM (`ram2`), which left uninitialised made the first notes of a render vary between runs. The
valgrind memcheck run of 2026-11-12 on `build/d550emu` was clean. Effects: the chips' bit-exact models are the default;
`--reverb-behavioural` selects the fitted EQ (`eq.h`) and the behavioural reverb (`reverb.h`).
