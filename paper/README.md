<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# The D-50 research document

A LaTeX document (target: PDF) on how the D-550 was reverse-engineered: the CPU (µPD78312), the LA32 (starting from
Nuked-MT32's work), the reverb (MB87126) and chorus (MB87137) chips, the gate arrays and board, the FPGA clone, and
its validation against the instrument. English.

## Build

    make paper        # build/paper/d50-research.pdf (LuaLaTeX, biber, latexmk); PAPER_VERSION=v0.1.0: on the title page
    make paper-data   # regenerate paper/data from the stored captures: runs tools/data-*.sh (inputs: tools/README.md)
    make paper-clean

`main.tex` sets `\draftfalse`, which hides the `\src{}` notes (each section's sources); `\drafttrue` there prints them.

## Layout

| path | what |
|---|---|
| `main.tex`, `d50paper.sty` | document, layout, fonts (Libertinus), TikZ styles for waveforms (`wave`) and block diagrams (`chip`, `mem`, `analog`) |
| `chapters/` | one file per chapter; `\src{}` names the repository documents a chapter draws from |
| `figures/` | hand-drawn TikZ (block diagrams) |
| `tools/` | figure scripts: stored capture → extract in `data/`; `data-<chapter>.sh` runs a chapter's scripts |
| `data/` | generated extracts (committed, small), with the script and source in their first line; never edited by hand |
| `references.bib`, `bib/<chapter>.bib` | shared sources; each chapter's own sources in its own file |

## Rules

- **No Roland ROM, firmware or PCM content** in text, figures or `data/`: firmware behaviour in words; bus traces only
  of the bench's own test programs and patterns; no audio of copyrighted music.
- Every measured figure comes from a script in `tools/` and names its capture; the appendix table lists them.
- Credit third-party work where it is used: Nuked-MT32 (LA32), MAME (78K/3 disassembler), John McMaster (die photos).
- Licence of the document and its figures: CC BY-SA 4.0. Code: GPL-3.0-or-later.

## Source notes

A `\src{}` closes a section and says where each of its statements can be checked. The public build
hides it, but it stands in the public source, so it names only what a reader of the public tree can open, or says in
words what kind of record it was:
1. a public file by its path, with the section (number or quoted heading) or the lines: `docs/mb87137.md "Clock and
   timing"`, `hdl/vhla_synth/README.md 6.3`, `model/tools/reverbir.py`; a figure's script by its path (its extract in
   `data/` names the input in its first line);
2. a stored capture by its set name, never by a folder of ours: "capture set `2026-11-10/hw/chorus` (`trem_d*`)",
   the CPU's bench sets by their names (`q47`) and the bus captures by theirs (`cpubus_bench_2026-11-28b/halt`);
   `docs/marks.md` "Capture sets" says what they are (they are not in the public tree);
3. a manufacturer's document by its title as in `references.bib` and its page ("NEC's µPD78312A user's manual
   p. 35"), never the path of our copy;
4. a private record by its kind in words, after "private:": "private: the chorus block's design record", "private:
   the board gate's log of build 5dd779d8", "private: the project's status record", "private: the review before the
   split", "private: the brief of the reverb reference"; where the same fact stands in a public file, that file is
   cited instead;
5. no commit hash, no host or folder of ours, no session name or number, no date that only says when something was
   done or decided. A date stays where it is a measurement's date or part of a name (a capture set, a file,
   the A/B of 2026-12-07). A bitstream build is named by its build identity (`build 5dd779d8`, the number the build writes
   into the bitstream; no commit).

The same holds for the comments of `figures/` and `tools/` and the first lines of `data/`. Test: `python3
model/tools/pubscan.py check --path paper`.

## Checks

`make paper` runs without warnings (`grep -c 'Overfull\|undefined' build/paper/main.log` is 0);
`make paper-data` leaves `paper/data` unchanged (`git status --short paper/data` empty after a second run).
