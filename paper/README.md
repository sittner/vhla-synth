<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# The D-50 research document

A LaTeX document (target: PDF) on how the D-550 was reverse-engineered: the CPU (µPD78312), the LA32 (starting from
Nuked-MT32's work), the reverb (MB87126) and chorus (MB87137) chips, the gate arrays and board, the FPGA clone, and
its validation against the instrument. English. Meant for publication later (through a split-out repository; this
repository itself stays private).

## Build

    make paper        # build/paper/d50-research.pdf (LuaLaTeX, biber, latexmk)
    make paper-data   # regenerate paper/data from the stored captures: runs tools/data-*.sh (inputs: tools/README.md)
    make paper-clean

`\draftfalse` in `main.tex` hides the `\todo{}` and `\src{}` notes.

## Layout

| path | what |
|---|---|
| `main.tex`, `d50paper.sty` | document, layout, fonts (Libertinus), TikZ styles for waveforms (`wave`) and block diagrams (`chip`, `mem`, `analog`) |
| `chapters/` | one file per chapter; `\src{}` names the repository documents a chapter draws from |
| `figures/` | hand-drawn TikZ (block diagrams) |
| `tools/` | figure scripts: stored capture → extract in `data/`; `data-<chapter>.sh` runs a chapter's scripts; `outline_stubs.py N` prints section stubs of chapter N from the outline |
| `data/` | generated extracts (committed, small), with the script and source in their first line; never edited by hand |
| `references.bib`, `bib/<chapter>.bib` | shared sources; each chapter's own sources in its own file |
| `outline.md` | the outline and source map: per section the story, sources, captures, figure candidates and content risks; chapter sessions start here |

## Rules

- **No Roland ROM, firmware or PCM content** in text, figures or `data/`: firmware behaviour in words; bus traces only
  of the bench's own test programs and patterns; no audio of copyrighted music.
- Every measured figure comes from a script in `tools/` and names its capture; the appendix table lists them.
- Credit third-party work where it is used: Nuked-MT32 (LA32), MAME (78K/3 disassembler), John McMaster (die photos).
- Licence of the document and its figures: CC BY-SA 4.0. Code in the split-out repositories: GPL-3.0-or-later.

## Writing a chapter (for chapter sessions)

One chapter per session, from a written plan of the chapter (private). Chapter 2 (`chapters/method.tex`) is the
reference for voice and depth.

**Files a chapter session owns** (and no others, so that sessions can run in parallel): `chapters/<chapter>.tex`,
`bib/<chapter>.bib`, `tools/data-<chapter>.sh`, its own scripts `tools/fig_<chapter>_*.py` and spec files
`figures/<chapter>-*.{tex,txt}`, its extracts `data/<chapter>-*`. A change to a shared file (`d50paper.sty`,
`main.tex`, `references.bib`, `outline.md`, the shared tools `fig_cpubus.py`, `fig_frame.py`, the Makefile) is
proposed in the report, not made. Reading anything in the repository is fine.

**Style**
- English, past tense for what was done and found ("the DAC bus showed …"), present tense for what the chip does
  ("the chip saturates …"). Numbers with `\num{}` / `\SI{}{}`; counts as found (\num{3780}~/~\num{3780}).
- **Not a logbook.** Report the findings and the turns the understanding took: the first
  reading, what showed it wrong, what replaced it, in the order of the argument, not of the calendar. No date in the
  running text unless it carries meaning (e.g. "before the bench closed"); a measurement's date goes into `\src{}`. Test:
  a paragraph that starts with or is organised by a date ("On DATE …", "The bench session the same day …") is
  rewritten. A dead end is told where it matters, in two or three sentences, with what it taught.
- Each chip chapter opens with a **chip-level block diagram** (pins / interfaces and the internal blocks found, with
  the bus widths), drawn in TikZ with the `chip` / `mem` / `bus` styles; the detailed datapath / state-machine
  figures stay where they are.
- Allowed: register addresses; Nuked-MT32's published constants (cited); measured values of
  factory reverb / chorus types (delays, gains); factory patch names, given as the instrument shows them ("1-1 Fantasia");
  extracts whose regeneration needs private inputs (say so in the
  script's docstring).
- Each section ends with one `\src{}` naming the repository documents it rests on (hidden in the public build,
  visible in the source; its form: "Source notes" below).
- Every claim either cites a repository document (`\src{}`), a capture, or a public source (`\cite{}`).
  Nothing from memory or analogy; if a source is missing, say so in the report.
- Our work and others' are kept apart: what came from Nuked-MT32, MAME or the datasheets is credited where it is used.
- Figures: TikZ / pgfplots only, the styles in `d50paper.sty`; a measured figure comes from a script in `tools/` that
  reads a stored capture and writes `data/`; hand-drawn figures name their source in a comment. Captions say what was
  measured, when, and from which set.
- Leave the `\todo{}` of a section only if its content is out of reach (say why in the report).

**Source notes.** A `\src{}` closes a section and says where each of its statements can be checked. The public build
hides it, but it stands in the public source, so it names only what a reader of the public tree can open, or says in
words what kind of record it was:
1. a public file by its path, with the section (number or quoted heading) or the lines: `docs/mb87137.md "Clock and
   timing"`, `hdl/stage5/README.md 6.3`, `model/tools/reverbir.py`; a figure's script by its path (its extract in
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

**Content test** (run on the chapter and its data before reporting; every hit must be justified in the report or
removed): (1) `grep -nE 'L:[0-9A-F]{4}|([0-9A-F]{2} ){3,}'` over the chapter and its data finds no firmware
address and no run of code bytes; (known false hit: the decimal `ticks` lines of frame-figure specs); (2) every table of numbers is a count, a measurement, a fitted value of ours or a
value published by others (cite it); no coefficient, wave, register or program table read out of a Roland ROM or of
a chip's mask; (3) every bus window that shows Roland code uses `fig_cpubus.py --blank`; (4) no audio file, no
spectrum of a factory patch or of a commercial song, no `.syx`.

**Checks**: `make paper` without warnings (`grep -c 'Overfull\|undefined' build/paper/main.log` is 0);
`make paper-data` leaves `paper/data` unchanged (`git status --short paper/data` empty after a second run).
