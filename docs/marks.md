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
ends with SKIP without it. The tools that took most of them (the scope reader, the hardware session runner) are in
`model/tools`; `docs/tools.md` describes them.

**Measurements in the tree.** What a check or a document needs of them is committed, as numbers and not as recordings:

| File | What | Needed by |
|---|---|---|
| `model/tools/reverb_step_timing.json` | the reverb DRAM's strobe times per program step | the scope reader `mso.py`, `docs/mb87126.md` |
| `model/tools/la32/capfits.json` | the LA32 states fitted to the captured DR-bus words | `check-la32-captures`, `docs/la32_registers.md` |
| `model/tools/audio_out/ab_treble_2026-12-07.json`, `ab_treble_2026-12-07_top.json` | the clone's treble against the D-550's, in 250 Hz bins | the audio output filter's coefficients (`hdl/audio_out/tools/gen_coef.py`) |
| `fw/itest/results` | the logs of check runs of the emulator against the chip's bus traces and timing | the CPU's records |
| `paper/data` | the extracts of the capture sets that the research document's figures and tables show | the research document; each file names its script |
| `vhdl78312/fw/captures`, `vhdl78312/fw/itest/results`, `vhdl78312/model/tools/extint` | the CPU's bus captures (an archive), its test results and its interrupt pulse table | the CPU repository's checks (its `fw/captures/README.md`) |
