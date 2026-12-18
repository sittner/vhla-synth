<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# The marks used in this repository

The research documents, the block READMEs, the firmware annotation and the source comments mark where a statement
comes from with a short tag in square brackets, and they name the CPU's bench measurements by short set names. This
page says what the tags and the names mean. Most documents also list their marks at their head (`firmware.md` "How to
read this document", `system.md` before section 1 and at the head of section 6, the head of `fw/ann/d550.asm.ann`);
where a document's head gives a mark a narrower meaning, the head is the definition for that document. Marks not
listed here (`[E]` the emulator, `[S]` the schematic, `[B]` the instrument played, `[P]`, and the like) are defined
there.

| Mark | Meaning |
|---|---|
| `[F]` | read from the firmware's code (the instructions, the tables, the bytes of the images); `[F only]`: the code is the only source, no run or measurement shows it; `[F: the bytes]` and the like name what was read |
| `[D]` | measured or seen on the real instrument or chip: on the chip's pins or the bus on the bench, the capture or the document that holds it named beside the mark. Two documents use it more widely and say so at their head: `system.md` sections 1–5 (stated in another document of this repository, measured or analysed there) and sections 6–9 (a decision of the specification, the place where it is argued named) |
| `[O]` | open: no source decides the point. In the firmware documents a guess, with what would decide it (`[O: why]`, `[O: image]`); in a block's specification the simplest circuit that fits what is known, with the reason |
| `[M p.N]` | a manufacturer's document with its page: `[M p.N]` NEC's user manual of the µPD78312A (PDF page N); `[M: D-50 MIDI impl. p. N]`, `[M: owner's manual PDF N]` Roland's documents as named; a bare `[M]` where the sentence names the document. In `system.md` sections 6–9 and the block READMEs that write "measured [M]", `[M]` is a measurement instead: a synthesis report or a capture, cited beside it |
| `qN` | a bench set of the CPU (see also the capture sets below): a set of test programs run on the real µPD78312 in one bench session, the chip's pins captured for every test (`q59`, `q59b`: a letter after the number is a further set of the same kind or the same tests taken again). Its tests and its replay are in the CPU repository (`fw/itest`, the Python machine); the captures themselves are not part of the source tree. The CPU repository's `vhdl78312/docs/upd78312/marks.md` has the same table for its side |

**Capture sets.** The measurements on the real instrument (the scope's and logic pods' records of a chip's pins, the
DAC bus, the audio recordings) were stored by day and subject, and the documents name them so: "the capture set
`2026-11-12/dac`" is the DAC-bus records taken on that day. Like the CPU's bench sets they are not part of the source
tree; a check that replays one names it in its need line (`docs/checks.md`, "Inputs outside the public tree") and
ends with SKIP without it. The bench tools that took them (the scope reader, the hardware session runner) are not part
of this repository either; the documents say what was measured and how, in words.
