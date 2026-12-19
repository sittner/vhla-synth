<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# fw/patches: the patched firmware

A patch is a file of `fwann.py make-patch`: replace / insert operations on items of `fw/ann`, anchored by item id
(`VIEW:ADDR`); the literal lines are our own code. `fwann.py generate --patch` gives the patched source tree and,
with `--assemble`, its images. The annotation `fw/ann` is not changed by a patch. `make check-fw-patches` (a target
where the hand-kept source is; here `make check-fw-ann-images` checks the patches) makes the
test patches of `model/tools/fwann_test.py` afresh and makes every patch here again through the leak guard
(`fw/ann/README.md`: copied instruction runs, the 3 + 3 pattern, `db` / `dw` bytes of an image, code in comments are
refused; a run that is not a copy is accepted by name with `--accept-copy`). `si1.patch` accepts one:
`main.asm:text_version`, the version line "        D-550 V1.02+SI1" holds the original banner's "        D-550 V1.02".

## si1.patch: SI1

The firmware V1.02 with the card panel and our run-time SysEx (docs/system.md 7.4.2, "The patched firmware's
design"). The version display reads "D-550 V1.02+SI1"; HELLO answers the same text.

**Build**

    python3 model/tools/fwann.py generate --eprom EPROM.bin --irom IROM.bin \
        --patch fw/patches/si1.patch -o build/si1/gen --assemble
    # -> build/si1/gen.asm/eprom.bin; a flash image: hdl/boot/tools/mkflash.py ... --eprom build/si1/gen.asm/eprom.bin

EPROM.bin and IROM.bin are your own dumps of the D-550's EPROM v1.02 and of its mask ROM (`fw/ann/README.md`).

**Where**

| Place | Item | What |
|---|---|---|
| H1, H2 | L:43E2, L:43E7 (the key dispatch: key down / key up) | every key goes to bank 6 first; it says: done, or the stock key_down / key_up with a code |
| H3 | L:245B (the main loop's last call) | one pass of ours (`si6_pass`) behind the tick's call; an idle pass costs a compare and a branch |
| H4 | L:5094 (the SysEx header table's first word) | the byte behind F0: 7DH starts our message, anything else the stock path |
| H5 | L:5084 (a body byte) | our message's bytes into our buffer |
| H6 | L:4C18 (F7) | our message ends: checked and taken in bank 6 |
| H7 | L:36E8 (`name_limits`) | in the label editor the cursor runs over the label's 16 characters |
| H8 | L:3B5E (`param_patch`'s cell) | in the label editor a name character's cell is the label buffer, not the edit buffer |
| H9 | L:2110 (power_on's jump into the main loop) | our state is set up again at every start |
| text | L:7FB0 (`text_version`) | "D-550 V1.02+SI1" |
| fixed code | L:66DF (the fixed area's free fill) | the hooks' code (`si_far`: bank 6 called with the bank bits kept) |
| logic | B6:833A (bank 6's free fill) | the modes, the channel, the SysEx, the LCD texts |
| RAM | C:D400-D577 (the gap behind the firmware's RAM) | our state; a magic byte tells it is set up |

**How it works**

- *The panel*: on the play page a CARD press opens our mode HELD (nothing is sent). ◁ / ▷ / ◁◁ / ▷▷ step the
  index (0-63, clamped); each step reads the shown card's label with CARD_INFO. CARD's release: the index unchanged
  and nothing else pressed = the stock CARD (H2 gives it the key code); the index changed = SELECT_CARD. EDIT:
  SELECT_CARD (when another card is shown), CARD_INFO, then the page C1H of the stock name editor with H7 / H8
  pointing at our label buffer; ENTER sends SET_CARD_LABEL, EXIT goes back. SHIFT + ENTER sends SET_CARD_FLAGS.
  COPY: "Enter loader ?"; ENTER sends LOADER.
- *MIDI while the label editor is open*: as in the stock name editor (docs/system.md 7.4.2). A program change is
  ignored (the stock firmware takes it on the play page only); a DT1 is stored in the patch's temporary area (a DT1
  is stored by `param_store`, not through H8) and the label page is not drawn again (H3 drops the redraw: nothing on
  the page comes from the patch); an RQ1 is answered from the patch; a bulk data set outside a transfer is ignored.
  The cursor, the label typed and ENTER / EXIT stay as they were. Our SET_CARD_LABEL to the editor's card is taken
  into the editor as a DT1 into the name being edited is in the stock one: when it is done, CARD_INFO reads the label
  back into the buffer, line 2 and the field under the cursor are drawn again, the cursor stays; ENTER saves it with
  what is typed after, EXIT keeps it. To another card it leaves the editor alone. While the mounted card is not known (after a
  SysEx command, until CARD_INFO answers) line 1 shows "Card" without a number.
- *The channel*: one command at a time. A pass of ours looks at STATUS once; when it is not busy, it takes the
  result of the command it wrote, then writes the next one (the panel's first, then the SysEx one). Nothing waits
  for BUSY in a loop. A failed command shows "command failed: nn" for about 1.5 s.
- *A switch* changes only the mounted card: the edit buffer, the sound and the card patch mark (T1:BF10 bit 6) stay.
- *SysEx*: `F0 7D 4C [unit] seq cmd nbuf want <ARG0-4 + 8 x nbuf, packed> s1 s2 F7`, the answer
  `F0 7D 6C [unit] seq cmd res st nbuf <packed> s1 s2 F7` (the loader's format, hdl/boot/README.md 4.1; the unit
  id = the firmware's MIDI channel 0-15, optional, told by the length, not in the check). At run time: nbuf <= 2,
  want <= 4; HELLO (7EH) answered by the firmware; the loader's own commands (01H-08H, 7FH) answer 01; LOADER (20H)
  is passed on and answered by nobody (the unit restarts into the loader with "requested by the firmware"). A bad
  check answers 40H, a bad length 41H. Our messages are taken whatever the Exclusive setting is.
  `model/tools/d550load.py` speaks both sides (`--unit N`, `hello`, `info`, `flush`, `loader`).

**Measured** (build/d550sys, model/sys/si1_test.py (h)): a switch that waits 230 ms for the flash CPU to save the
dirty card: the longest pass of the main loop 14.7 ms (the page drawn at the switch's end), one STATUS read per pass;
a label save: 14.7 ms; the stock firmware's CARD (a patch load): 64.8 ms. With a BUSY loop planted the longest pass is
243 ms.

**Tests**: `make check-fw-si1` (model/sys/si1_test.py on build/d550sys: (a)-(k), about 20 min on two cores),
`make check-fw-si1-plants` (the six planted faults: a switch on the step's press, a BUSY loop, a bad answer check, the
label page drawn again by a DT1, H7 / H8 on our label buffer after our editor has closed, our SET_CARD_LABEL taken into
the editor for any card),
`python3 model/tools/d550load.py selftest`.

**What (j) can say**: any code in the main loop moves the pass timing, so the stock runs' LA32 writes are not
identical in time. (j) compares, register by register, the sequence of the values written (a value written again in
a row once) and MIDI out byte for byte; the registers whose values follow the timing are found by the stock firmware
itself (the same run with the timer phase moved: `--clk128-phase 64`) and named in the output.

**Also**: at every start the firmware sends one CARD_INFO (card 0) to learn which card is mounted; the flash CPU
answers it at once (it is not a flash operation). An answer goes into the MIDI out ring only when the ring has room
for the whole message; else it waits for the next pass.
