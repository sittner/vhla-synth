<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# fw/ann: the D-550 firmware source as an annotation over your own ROM images

## What this is

This folder holds our work on the Roland D-550 firmware (v1.02 EPROM, mask ROM uPD78312G-022): the comments, the names,
the structure and `d550.inc`. It holds no byte of Roland's images and no instruction. Each source line is one of these:

- **our own text**, stored as it is: comment lines, blank lines, labels, directives, `equ` lines;
- **a reference** `KIND VIEW:ADDR LEN` into the images, plus the ways our source line differs from a plain disassembly
  of those bytes (the *overrides*), plus the line's trailing comment, which is ours.

`model/tools/fwann.py generate` rebuilds the commented source from the images you own and this folder. The result is
text-identical to the source we keep (not published: it holds Roland's code) and assembles back to your images.

## Building the source from your own images

You need the two images (they are identified by SHA-256 in `profile.json`; any other image is refused by name), the
vendored assembler (`make -C vhdl78312/asm/asl-current asl p2bin`) and the disassembler `build/dasm78k3` (`make build/dasm78k3`):

    python3 model/tools/fwann.py generate --eprom D550-V1.02.bin --irom upd78312-irom.bin \
            -o build/fw-ann/src --assemble

This writes `d550.asm` (the top file), the five region files, `d550.inc` and the shift test's files into
`build/fw-ann/src`. With `--assemble` the tool also assembles them and checks that the result has the input images'
hashes. Generate stops with the item's address if the annotation does not fit the bytes: a reference that is not
exactly one instruction of LEN bytes, a byte covered twice or not at all, an override that names an operand the
instruction does not have, or a name whose value in the original layout differs from the value in the bytes.

## Files

| File | What it is |
|---|---|
| `profile.json` | the images (name, size, SHA-256), the views (which image bytes the CPU sees where), the region files with their view and range, the assembler's output ranges, and the SHA-256 of every generated file |
| `FILE.ann` | one per generated file, one line per source line (format below) |

The views are `L` (mask ROM 0000-1FFF, EPROM 2000-7FFF), `B4` (EPROM 8000-BFFF in the window 8000-BFFF), `B6` (EPROM
C000-FFFF in the same window, assembled with PHASE 8000H) and `E` (the EPROM's own 0000-1FFF). `VIEW:ADDR` is an
address as the CPU sees it in that view, and it is also the item's id.

## The item format

    |TEXT                               our text as it is
    code VIEW:ADDR LEN [OVERRIDES]      one instruction
    db | text | fill | dw VIEW:ADDR LEN [OVERRIDES]   data (content from the image)

Anything after a tab is the line's comment, which is ours. For example (`bank6.asm.ann`):

    |voice_loop:
    code B6:8003 3 op1={cur_voice}
    code B6:800F 2	; VP -> the row of voice_partials in force: ...

**The default rendering** of an instruction is: a tab, the mnemonic in lower case, a tab, then the operands as MAME's
disassembler (`build/dasm78k3`) prints them. That means upper case, numbers in hex such as `0ABCDH`, branch targets of a
flow instruction as the label `VIEW_xxxx`, and the PSW bit names as `PSWL.n` / `PSWH.n`. This is the form in which the
source was first written, and most lines still have it: 8 628 of the 13 467 instruction lines need no
override (with lower-case hex, 2 964 more lines would need one).

**Overrides** (only where the line differs from the default):

| Override | Meaning |
|---|---|
| `opN={expr}` | the number of operand N is written as `expr` (`opN.K`: its K-th number). `expr` must contain a symbol and evaluate, in the original layout, to the value in the bytes |
| `opN=hex`, `opN=hex+1` | the number stays a number: dasm's hex (of the value minus the offset, then the offset). No number is stored |
| `opN=dec` | the number in decimal |
| `gap=...` | the white space before the comment, where it is not one tab (`\t`, `\s`) |
| `form=x2,s14,d16` (db) | how the line splits the bytes: 2 hex bytes, a 14-byte string, a 16-byte dup |

`db` writes hex bytes (`0xxh`), `text` writes strings of plain characters with the other bytes in hex, `fill` writes
`N dup (0xxh)`, and `dw` writes hex words or, through `opN={label}`, names.

## Known faults of the default rendering

When a data block is re-read as code, the default rendering of these instruction forms does not assemble back to the
same bytes. Such lines need a form of their own, which the annotation does not have yet. None of these forms occurs in
the code read so far: the render check passes on every instruction of this folder.

- **Two encodings, one text.** NEC's instruction set encodes some operations twice; MAME prints both alike, and ASL
  picks one:
  - a bit operand on an address in FF00-FF1F, which is both an `sfr` and an `saddr` address. MAME prints the SFR
    name for both forms (bit 3 of the second byte tells them apart), and ASL assembles the `saddr` form;
  - `MOV A,[DE+]` in its two-byte form (ASL assembles the one-byte form).
- **Texts the vendored ASL refuses:**
  - `MOV WDM,A` (the general SFR move with WDM as the target: "illegal addressing mode". Whether the chip executes
    it is a question for the user's manual);
  - `POP 0` (MAME's text for an empty register list).

The forms MAME prints `CY` for bit 0 of PSWL in the PSW bit instructions are written `PSWL.0` (a renderer fault that
the render check found and that is fixed).

## What this folder does not contain

No byte of the images, no instruction, no mnemonic sequence, no template. `make check-fw-ann` runs the leak check:
every literal line must be a comment, a blank line, a label, an `equ` / macro definition or an assembler directive,
and every override expression must contain a symbol. Table contents (pitch, envelope, parameter tables, texts) are
references only.

Some of our comments still quote the firmware: an instruction cited as a fact, or table values restated in a table's
line comments. `make fw-ann-comments` counts them per file (the leak guard's threshold: 4 instructions in a row).

## Patches

A patch (`fw/patches/NAME.patch`) changes the firmware as a list of operations anchored by item ids:

    insert after B6:8015 / insert before ID / replace ID .. ID / remove ID .. ID

A text line's id is `NEXT/k`: the k-th text line in front of the byte item NEXT (or `FILE:end/k`). A line that a patch
adds gets the id `PATCH#n`, so a later patch can anchor on it. Below an `insert` or `replace` comes the block: literal
lines `|...`, references (an original item with new overrides, for example `code B6:8017 3 op2=dec` where only the
number form changed), and copies `=code VIEW:ADDR ...`. The leak guard writes a run of original lines that appears
again in a patch as copies. A patch names its base (`base annotation SHA` or `base patch NAME SHA`) and stores the
hashes of the patched source files and of the images they assemble to. Two patches on one base that touch the same
item are refused.

    make fw-patch NAME=n EDITED=dir [BASE=fw/patches/m.patch] [ACCEPT="FILE:LABEL ..."]   edited tree -> fw/patches/n.patch
    python3 model/tools/fwann.py generate ... --patch fw/patches/n.patch [--assemble]

The leak guard refuses a patch (nothing is written) whose literal lines hold a copy that it cannot turn into references:
- 4 or more literal instructions in a row that disassemble like original code (addresses masked), and three and three
  copied from one original run with one line between them changed, inserted or left out (the 3 + 3 pattern);
- 8 or more bytes of literal `db` / `dw` lines (not all one value) found in an image: a table, or code written as bytes;
- a comment that quotes 4 or more instructions (the comment report's rule), or 4 or more comment lines in a row
  written as instructions.

Each refused run is named `FILE:LABEL` (the edited file's last label in front of it). A run that is not a copy is
accepted by name (`--accept-copy FILE:LABEL`, `make fw-patch ACCEPT=...`); the patch keeps the line
`# leak guard: ...: accepted (--accept-copy FILE:LABEL)`, and a rebase carries it. `check-patches` makes every committed
patch again with its accepted runs and fails where the guard refuses; `leakcheck` refuses a `# leak guard:` line that
is neither a copy written as references nor accepted, and the comment rules on every patch.

## Checks (repository targets)

Only `make fw-rebase` and `make check-fw-ann-images` (your own images: the annotation and every patch generate the
source, which assembles to the stored hashes) run in this repository. The other targets below need the hand-kept source and run
where that is.

- `make fw-ann`: unbake, which writes this folder from the commented source we keep and its listing (the private
  direction: it runs only where that source is). Run it after every change of that source.
- `make check-fw-ann`: this folder equals a fresh unbake; generate gives the kept source text-identically and assembles to the images; the leak check; the render check: the default rendering of every instruction in this folder, and of every PSW bit form, assembles back to its bytes.
- `make fw-rebase`: every patch in `fw/patches/` onto the current annotation (above).
- `make check-fw-patches`: the test patches (`model/tools/fwann_test.py`) are made afresh and round-tripped; every patch in `fw/patches/` regenerates its stored hashes (a stale one is named); the rebase cases (a comment edit and a rename, a moved text-line anchor, a data block re-read as code beside an insertion, a conflict, a chain).
- `make check-fw-ann-plants`: the planted faults, each caught with its diagnostic.

### Rebasing a patch onto a changed annotation

A patch is made against one annotation hash. After the kept source changes and `make fw-ann`, every patch made against
the old annotation is stale: `make check-fw-patches` names it and says `make fw-rebase`. `make fw-rebase` carries every
patch in `fw/patches/` onto the current `fw/ann` (bases first), in place:

    make fw-ann && make fw-rebase
    python3 model/tools/fwann.py rebase --eprom ... --irom ... PATCH ... [--old-ann DIR | --old-rev REV] [-o DIR]
            [--accept-rename OLD=NEW ...]

Rebase makes **the same change** on the new annotation A1, or refuses and writes nothing (one refusal stops the whole
run). How it works:

1. **The old annotation A0** is found by the hash in the patch's `base` line. It looks first at `--old-ann DIR` or
   `--old-rev REV` (checked against the hash), then at `build/fw-ann/bases/`, then at the commits of `fw/ann`.
   `make-patch` keeps a copy of the annotation it works against in `build/fw-ann/bases/`, so an annotation that was
   never committed is still found on the machine the patch was made on. An old base patch (`base patch NAME SHA`) is
   found the same way: this run, the file beside the patch, `build/fw-ann/bases/`, then the git history of the file.
   If A0 is not found, rebase stops with "A0 not found".
2. **Renames.** A symbol of A0 that is missing from A1, where a new symbol of A1 has the same value in the original
   layout, may have been renamed. For a symbol the patch uses, the rename is taken only if A1's `names.map` records
   it (`fwsrc.py rename` writes it there) or `--accept-rename OLD=NEW` confirms it (NEW must be new in A1 with OLD's
   value); a rename that only the value shows is refused. The patch's own lines (code, overrides, comments, as
   `fwsrc.py rename` does it) follow the rename. If a symbol used by the patch is gone with no rename, or has another
   value in A1, rebase refuses.
3. **The merge.** The texts of A0, A1 and A0 + the patch are merged line by line. A line is one item, so the
   conflict rule is the item rule:
   - a range the patch replaces or removes conflicts with any change by A1 inside it;
   - an insertion conflicts with a change of its anchor (the line in front of it, or the line behind it for
     `insert before` at the top of a file) and with an insertion by A1 at the same place.
   A change on the other side, such as a comment line added in front of the anchor or a data block re-read as code
   directly behind the insertion, is no conflict. On a conflict, rebase lists each one by item id, with the A0, A1
   and patch lines, and writes the merged tree with diff3 markers to `build/fw-ann/rebase-conflict/NAME/`. Resolve
   the markers there, then run `make fw-patch NAME=... EDITED=that tree`.
4. **The patch against A1** is made from the merged tree by `make-patch`. That gives the new anchors (an anchor
   `NEXT/k` moves with the comment lines in front of it), the new `base` line and hashes, and the leak guard.
5. **Two invariants**, checked by the tool. If either fails, rebase refuses.
   - The patch's change, as removed and added lines, is the same before and after, renames applied.
   - The rebased patch assembles to the same images as the old one.

The report gives, for each patch: the operations carried, the renames applied, and the anchors that moved.
