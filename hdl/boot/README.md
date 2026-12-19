<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# `hdl/boot`: the boot path

This file describes the current state.

The CPU starts from our own boot ROM. The **flash CPU** (`docs/system.md` 7.4.2; `hdl/flash_cpu`, `fw/flash`) reads
Roland's images from the board's SPI configuration flash into the block RAMs and the HyperRAM while the boot ROM shows
its progress on the LCD; the boot ROM then decides between the loader and "done", and done starts the instrument's
reset vector: **no Roland code in the bitstream** (`docs/system.md` 7.4, 7.4.1, 7.4.2). The boot path runs joined in the full design (`hdl/vhla_synth`, with the flash CPU) and in the
first-stage top level (`hdl/stage1`, with a stand-in for the flash CPU on its ports).

Checks: `docs/checks.md`, level-2 line `boot`.

## 1. The blocks and the cut

| Part | Where | What |
|---|---|---|
| boot ROM | `fw/boot/boot.asm` (78K/3, ASL, `aslcheck`), `build/boot/boot.bin`, package `boot_rom_pkg` (`tools/gen_bootrom.py`) | our program, 4 KiB of block RAM (2 RAMB18), section 4 |
| `boot` | `rtl/boot.vhd` | the boot ROM's block RAM, the boot devices FC06–FC0A (section 3), the done register, boot mode and the flash CPU's reboot pulse |
| boot decode | `hdl/d550/rtl/d550_bus.vhd` | boot mode's decode: /EA low, 0000–1FFF the boot ROM, FC00–FC0F the boot devices; the command channel FC10–FC1F (both modes) as strobes to the flash CPU |
| mask ROM RAM | `vhdl78312/hdl/upd78312/rtl/upd78312_core.vhd` | the internal ROM's block RAM with a second port (write a byte, read a word, both at the core's H; generic `MROM_INIT`): the flash CPU's |
| EPROM RAM | `hdl/vhla_synth/rtl/vhla_synth_mem.vhd` (`mem_eprom`) | the EPROM's 2000–FFFF: port A the CPU's (read), port B the flash CPU's (generic `EP_INIT`) |
| `boot_spi` | `rtl/boot_spi.vhd` | the SPI master (mode 0, x1, SCK = clk / 4, the STARTUPE2 preamble, 33 clocks a byte; generics `PRE`, `FAULT`): the flash CPU's byte engine, instantiated unchanged by `hdl/flash_cpu/rtl/fcpu_spi.vhd` (`u_spi`) inside its address gate; not instantiated by `boot` itself |
| top level | `hdl/stage1`, `hdl/vhla_synth` | the flash CPU's side as the cores' `fc_*` ports (`hdl/stage1/rtl/stage1_core.vhd`'s header), the resets of `docs/system.md` 7.1 |

**`d550_ga` is not held in reset in boot mode** (against `docs/system.md` 7.1 step 2, for the loader, which shows its
state on the LCD through `d550_ga`): the boot ROM writes the flash CPU's progress and the outcome to the LCD. The done
pulse resets it with every other block, and so does the flash CPU's reboot pulse.

## 2. The flash and its pins

Every flash access is the flash CPU's (`docs/system.md` 7.4.2), through `boot_spi`; this section is the flash's own
figures and `boot_spi`'s budget.

**The parts.** The board carries an **ISSI IS25LP064A** (JEDEC ID 9D 60 17 as Vivado read it), 8 MiB,
3 V; the schematic (`SCH-TE0890-01-25-1C.PDF` page 5, U6, read as an image) names a **Micron N25Q064A13ESE40F**. Both
are supported by one budget (the simplest circuit serves both: READ 03H, x1, mode 0). Wiring (the schematic): S#
through R19 (2 kΩ) to 3.3 V, C through R20 (33 Ω) from CCLK, **HOLD#/DQ3 and W#/VPP/DQ2 at 3.3 V**: one data line each
way (x1), W# high (the status register's write protection is not armed by the pin). Data sheets
(outside the repository): ISSI's IS25LP064A, Rev. A18 06/27/2024, 101 pages, and Micron's N25Q064A, Rev. K 08/13.

| Signal | Ball | Pin function (schematic page 3 / 4) | Port |
|---|---|---|---|
| S# | C11 | IO_L6P_T0_FCS_B_14 | `spi_cs_n` |
| DQ0 (MOSI) | B11 | IO_L1P_T0_D00_MOSI_14 | `spi_mosi` |
| DQ1 (MISO) | B12 | IO_L1N_T0_D01_DIN_14 | `spi_miso` |
| C (CCLK) | A8 | CCLK_0 (dedicated) | STARTUPE2 `USRCCLKO` |

Vivado's package data (the pin report of stage 1's build, the run of 2026-12-04) gives the same balls and functions.

**The read command: READ 03H** (Micron p. 39 Table 23, p. 40 Figure 16; ISSI p. 26, 8.1 "NORMAL READ OPERATION
(NORD, 03h)"): the command and three address bytes MSB first on DQ0, taken at SCK's rising edges; the data from the
falling edge behind the last address bit, MSB first on DQ1; the address counts on through the array (ISSI: "roll over
to the 000000h address"); S# high ends it. It is the one command 7.4.1 names as common to both flash types; both parts
take SPI mode 0.

| Figure | Micron N25Q064A (Rev. K; Table 38 p. 70 - 71) | ISSI IS25LP064A (Rev. A18; 9.6 p. 86, 9.8 p. 90) | The design | Worst margin of both |
|---|---|---|---|---|
| READ's clock | fR <= 54 MHz | fC <= 50 MHz "for read (03h)" | SCK = clk / 4 = 24.6 MHz (40.7 ns); the model and the benches bound 20 ns | +20.7 ns (ISSI) |
| SCK high / low | tCH, tCL >= 4 ns | tCKH, tCKL >= 0.45 / fC = 9 ns | 20.3 ns each | +11.3 ns (ISSI) |
| S# set-up / hold / high | tSLCH, tCHSH, tSHCH >= 4 ns; tSHSL1 >= 20 ns behind a READ | tCS, tCH >= 6 ns; tCEH >= 7 ns | >= 40 ns (whole SCK periods; >= 8 periods high) | > +20 ns |
| DQ0 set-up / hold | tDVCH >= 2 ns / tCHDX >= 3 ns | tDS >= 2 ns / tDH >= 2 ns | 20.3 - 16 = 4.3 ns either side of the rise the flash sees (the legs' bounds below) | +2.3 ns set-up (both), +1.3 ns hold (Micron) |
| DQ1 valid / held | tCLQV <= 7 ns (30 pF) / tCLQX >= 1 ns | tV <= 8 ns (30 pF; 7 at 15 pF) / tOH >= 2 ns | taken 40.7 ns behind the fall; needed 6 + 10 + 8 + 1 + 8 = 33 ns with the legs' bounds | +7.7 ns (ISSI) |
| power-up to the first command | tVTR = tVTW 150 µs (p. 61 - 62) | tVCE >= 300 µs (VCC,min to CE# low); VWI <= 2.1 V | > 11 ms behind the configuration's reset (and powered through the configuration) | > +10.7 ms (ISSI) |
| status register | bit 7 SRWD, 6 BP3, 5 TB, 4 - 2 BP2 - BP0, 1 WEL, 0 WIP (p. 21 Table 9); a flag status register (70H, Table 15) | bit 7 SRWD, 6 QE, 5 - 2 BP3 - BP0, 1 WEL, 0 WIP (p. 16 Tables 6.1, 6.2; top / bottom TBS in the function register) | the boot reads only (READ; the model also takes 05H, 70H) | the MIDI upload's writer must handle both layouts (BP3 in bit 6 / 5, TB / QE in bit 5 / 6; no 70H on the ISSI part) |
| program / erase | tPP 0.5 / 5 ms (256 bytes), 4 KiB tSSE 0.25 / 0.8 s, 64 KiB tSE 0.7 / 3 s, bulk tBE 60 / 120 s (typical / max) | tPP 0.2 / 0.8 ms, 4 KiB 70 / 300 ms, 32 KiB 0.1 / 0.5 s, 64 KiB 0.15 / 1.0 s, chip 16 / 45 s; WRSR tW 2 / 15 ms; WREN before PP 02H, SER D7H / 20H, BER32 52H, BER64 D8H, CER C7H / 60H, WRSR 01H (p. 17 Table 6.3) | not used by the boot | the writer's session: the Micron maxima are the longer (bulk 120 s, 64 KiB 3 s, page 5 ms) |

**No margin is negative for either part.** The one budget: the longer of each pair (tV 8 ns, tCHDX 3 ns, the power-up
300 µs) is the model's (`hdl/flash_cpu/tb/fcpu_flash.vhd`, the one flash model: tCLQV 8 ns, tCLQX
1 ns, the power-up 300 µs) and the shorter clock limit
(50 MHz) the benches' bound. The DQ0 hold: the bound below is 20.3 - (6 + 10) = 4.3 ns available, so +1.3 ns behind
Micron's 3 ns and +2.3 ns behind ISSI's 2 ns.

**The SPI master** (`boot_spi`): SCK = clk / 4 = 24.6 MHz (40.7 ns, against the 20 ns of the ISSI part's NORD and the
18.5 ns of the Micron part's fR); per bit SCK falls with DQ0's
new bit at the bit's first clock, rises at its third, and DQ1 is taken at the edge that makes the next fall: 40.7 ns
behind the fall that put the bit out (DQ1 is held tCLQX behind the fall the flash sees, which comes later than that
edge). A byte is 33 clocks.

**STARTUPE2** (`vhla_synth_top` and `stage1_top`, `u_su`): USRCCLKO drives CCLK after the configuration, USRCCLKTS = 0. The first three
USRCCLKO cycles after the end of the configuration are not passed to CCLK (Xilinx UG470 v1.17, PDF p. 89, "USRCCLKO": "The first three
clock cycles on USRCCLKO after End of Startup ... will not be output on the external CCLK pin"): `boot_spi` gives 8 SCK periods with S# high after reset (the preamble); the flash ignores
clocks while S# is high. The bench's stand-in `tb/startupe2_cclk.vhd` swallows three cycles and delays CCLK by 3 ns.

**The constraints** (`hdl/vhla_synth/vhla_synth.xdc`, on the flash CPU's instance of `boot_spi`; the reasons in
`hdl/vhla_synth/base.xdc`'s comment): every pin is a register of `boot_spi`; the path from USRCCLKO to the CCLK
pad has no timing arc in Vivado, so each leg is bounded by a maximum delay (`set_max_delay -datapath_only`): the SCK
register to USRCCLKO 6 ns, S# and DQ0 to their pads 10 ns, DQ1 from its pad 8 ns. The budget with the pad-to-CCLK delay
assumed <= 10 ns ([O]: no figure in the documents here): DQ1 needed 40.7 ns behind the fall, available after
6 + 10 + 7 + 1 (board) + 8 = 32 ns; DQ0 set up 20.3 ns before the rise the flash sees and held at least
20.3 - (6 + 10) - 3 = 1.3 ns behind it. The implementation: section 8.

## 3. The boot devices (boot mode only; `rtl/boot.vhd`'s header is the register list)

| Address | Register | Function |
|---|---|---|
| FC06 | LEDs, state | bits 0–1 = D14, C14 (1 = on); bits 7–4 = the boot ROM's state (section 5) |
| FC07 | done | A5H ends boot mode: `boot` := 0 and one done pulse (the board's /RESET, 7.1 step 3) |
| FC08 | HyperRAM status | bit 0 = the controller has initialised the device |
| FC09 | settings (read) | the flash CPU's settings register (7.4.1, 7.5; `fw/flash/hw.h` R_SETTINGS) |
| FC0A | card (read) | the flash CPU's card register: bit 1 = mounted, bit 0 = writable (R_CARD_REG; the bits of the card's status byte, `docs/system.md` 4.2) |
| FC00–FC05, FC0B–FC0F | none | read FFH, writes dropped |

Outside boot mode FC00–FC0F read FFH (7.6). The **command channel** FC10–FC1F (7.4.2: CMD, STATUS, RESULT, ARG0–4,
BUFPTR, BUFDATA, PROGRESS) is decoded in both modes by `d550_bus` and answered by the flash CPU (`chan_a`, `chan_wr`,
`chan_rd`, `chan_rdata`); the boot ROM reads STATUS (FC11), RESULT (FC12) and PROGRESS (FC1A). Boot mode starts with
the configuration and again with the flash CPU's reboot pulse (`R_MAIN`), which also clears FC06; done ends it.

**The flash layout** (`tools/mkflash.py`, 7.4.1): the directory at 200000H; the mask ROM at 210000H, the EPROM at
220000H, PCM A at 240000H, PCM B at 280000H; the slot store from 300000H, slot n at 300000H + n × 10000H. The
directory (little-endian):

| Offset | Size | Content |
|---|---|---|
| 00 | 8 | magic "D550BOOT" |
| 08 | 1 | format 01H |
| 09 | 1 | entries 08H |
| 0A, 0B | 1, 1 | the settings byte; its check = settings xor FFH (else 00H, the defaults) |
| 10 + 16 i | 16 | entry i (0 mask ROM, 1 EPROM, 2 PCM A, 3 PCM B; 4–7 absent, all FFH): +0 i (FFH absent), +1 flags 00H, +4 offset, +8 length, +12 CRC32 of the image |
| 90 | 4 | CRC32 of 00 ... 8F |

The slot store: the 65 records the flash CPU's format writes (card n in slot n with sequence number n + 1, the tone RAM
in slot 64 with 65; each the 48-byte header of 7.4.1, an empty log, the image at +8000; the empty card all FFH, flags
01H, label "CARD nn"; the tone RAM all FFH unless `--tone`, label "TONE RAM", the selection 00H: card 0). The
checks of an entry are the flash CPU's (RESULT 3 – 8); `mkflash.py` refuses what the flash CPU would.

## 4. The boot ROM (`fw/boot/boot.asm`)

**4 KiB of block RAM, two RAMB18** (since the loader); `make build/boot/boot.bin` checks the size with
`gen_bootrom.py` (3 522 bytes used) and the code with `aslcheck`.

1. `MOV MM,#07H` first (7.6), no refresh, 6 MHz (STBC = 00H), interrupts off, SP in the work RAM.
2. Wait for FC08 bit 0 (at most about 0.5 s: failure 2).
3. The LCD through the gate array: the firmware's init (38 38 38 38 08 01, 3 ms, 06 0C), line 1 "D-550 boot: loading
   images from flash".
4. Poll STATUS (FC11) until bit 0 ("loaded"); while it is clear, a new PROGRESS (FC1A) is shown on line 2 (section
   5); no time-out (the flash CPU's format can take tens of seconds, 7.4.1). STATUS bit 1 ("loader requested",
   cleared by its first read) is kept from any read.
5. RESULT (FC12) is taken; the keys are read (walking 0 on F93F, S0–S4, each read about 20 µs behind its write; the
   reader needs 5.1 µs): **exactly CARD (S2 / R1, 11H) and COPY (S3 / R3, 1BH)** held → the loader; else RESULT 3 – 7
   (no directory, its CRC, a bad entry, an image missing, an image's CRC) → the loader; else "loader requested" → the
   loader; else RESULT 8 (or any code above) → failure n; else (RESULT 0) the failure state (STATUS bit 4) shown 2 s;
   then FC06 = 60H, FC07 = A5H (done). (decided for the clone: a power cut inside STORE_FIXED leaves the old entry over a half-new image, RESULT 7; after any break the
   next power-on runs the complete old state or enters the loader)
6. **The loader** (section 4.1): FC06 = 72H, line 1 "D-550 loader: waiting for MIDI data", line 2 the reason; for
   the boot's RESULT n = 3 – 7 also `F0 7D 42 0n F7` once on MIDI OUT; then one request, one answer, for ever; LEAVE
   ends it with done.

The images' CRCs and read back are the flash CPU's (RESULT 7, 8); the boot ROM touches no flash and no image.

### 4.1 The loader over MIDI (`docs/system.md` 7.4.1)

The boot ROM is a relay between MIDI and the command channel (7.4.2): one request, one answer; it keeps no state of a
transfer (the staging area in the HyperRAM is the flash CPU's), and the host keeps none that the unit cannot rebuild.

**The messages** (system exclusive under 7DH; every byte between F0 and F7 is 00–7F):

| | Bytes | Field |
|---|---|---|
| request | F0 7D 4C | the header ("L": a loader request) |
| | seq | 00–7F, the host's counter, echoed |
| | cmd | a channel command code (01–15, 20; `fw/flash/cmd.c`), passed through; the loader's own: 7E HELLO, 7F LEAVE |
| | nbuf | buffer bytes sent, in units of 8 (0–32) |
| | want | buffer bytes wanted back, in units of 8 (0–32) |
| | packed | ARG0–ARG4 (5 bytes), then 8 × nbuf bytes for the page buffer from 0 |
| | s1 s2 | the check (below) |
| | F7 | |
| answer | F0 7D 6C | the header ("l": an answer; a looped-back cable is never taken for one) |
| | seq cmd | as received |
| | res | the channel's RESULT (00 done, 01 refused in this mode, 02 bad argument, 03 flash failure, 04 CRC, 05 unknown, 06 the failure state); the loader's own: **40 bad check, 41 bad length or format, 42 receive error** (an overrun or a framing error, a status byte inside the message, more than 511 bytes): the request was not taken, nothing was written; LEAVE: RELOAD's code (0, 3–8) |
| | st | STATUS behind the command (bit 7, busy, is 0) |
| | nbuf | the buffer bytes that follow, in units of 8 (want; HELLO 1) |
| | packed | the page buffer's 8 × nbuf bytes from 0 (HELLO: version, reason 1 keys / 2 no directory / 3 requested, the boot's RESULT, FC09, FC0A, 0, 0, 0) |
| | s1 s2 F7 | |

**Packed:** 7 bytes in 8, the group's first byte holds their MSBs (bit k = byte k's), then the seven low parts; a
short last group of n bytes takes n + 1. A block (STAGE_WR with 256 bytes) is 309 bytes, 98.9 ms at 31 250 baud.
**The check:** s1 = the sum of the bytes from seq to the last packed byte mod 128, s2 = the sum of s1 after each of
them mod 128 (Fletcher's sums on 7-bit symbols). It finds every changed byte, every exchange of two different bytes
next to each other, and random damage but for about 2^-14; a lost or added byte changes the length, which the boot
ROM checks exactly (5 + 8 × nbuf unpacked bytes). **It only asks for a repeat**: the image's integrity rests on
STORE_FIXED's CRC32 of the file over the staged bytes (the flash CPU refuses before any erase, RESULT 04) and, for a
record (STORE_RECORD has no CRC from the host), on the host's read back of the staging area before STORE_RECORD.

**Receive: polled** (SRF in SRIC, RxB; SEF in SEIC for an overrun or a low stop bit: the manual 4.4.2 – 4.4.4, PDF
p. 148 – 160, `vhdl78312/docs/upd78312/cpu.md` 6.8). Why it cannot lose a byte: the host sends a request only behind the answer
to the one before, and the boot ROM answers last (receive, check, command, line 2, answer), so while a command runs
(the longest, STORE_FIXED of a PCM image at the Micron part's maxima, about 20 s) no byte comes, and when one comes
the boot ROM is in its receive loop, which takes a byte in a few microseconds against 320 µs per byte. A host that
sends anyway (after its time-out) loses that request (an overrun: 42 or no answer) and repeats it: class 2. The same
holds for the 1.6 ms in which the loader sends its entry report (`F0 7D 42 0n F7`, RESULT 3 – 7): a request arriving
then loses its first bytes (F0 among them), gets no answer and is repeated after the host's time-out (HELLO 2 s);
the joined bench's loader cases therefore wait for the report before their first request.

**What the boot ROM does with a request:** the whole message into the work RAM (D000, 511 bytes at most; real-time
bytes F8–FF passed over, a new F0 starts again, another device's exclusive message is ignored); then in this order
a receive error → 42, the check → 40, nbuf / want / the length → 41; only then the arguments, the buffer, CMD
(`chan`: BUSY 0, ARG0–ARG4, BUFPTR 0, the buffer bytes, CMD, BUSY 0, then 8 × want bytes of the buffer read back);
line 2; the answer. HELLO answers from the boot ROM's own state; **LEAVE** issues RELOAD and writes done (FC07 =
A5H, 0.2 s behind its answer) only when RELOAD returns 0; otherwise it answers RELOAD's code, shows "boot error n:
..." on line 2 and stays in the loader.

**The host script** (`model/tools/d550load.py`): `fixed` (STAGE_WR for every page, then STORE_FIXED with the file's
length and CRC32), `record` (STAGE_WR, STAGE_RD of every page compared with the file, then STORE_RECORD with the
label and flags), `list` (LIST 0–8), `backup` (LIST, then READ_RECORD and STAGE_RD of every record), `restore`,
`select`, `label`, `flags`, `reset`, `settings`, `leave`, `hello`. It repeats a request on 40–42 and on a time-out
(per command, the longest at the Micron maxima with room: STORE_FIXED 60 s), five tries in all.

## 5. What the user sees

| State | FC06 bits 7-4 | LEDs | LCD line 1 / line 2 |
|---|---|---|---|
| waiting for the HyperRAM | 1 | off | as configured |
| the flash CPU loads | 2 | C14 on | "D-550 boot: loading images from flash" / the progress (below) |
| the keys, the decision | 3 | C14 on | as before; the failure state: line 2 "flash: saving failed, changes not saved" for 2 s |
| done | 6 | then the top level's | the firmware's |
| the loader waits | 7 | C14 on | "D-550 loader: waiting for MIDI data" / "(CARD + COPY held at power-on)", "(no images in flash)" (RESULT 3), "boot error n: <reason>" (RESULT 4 – 7) or "(requested by the firmware)"; for RESULT n = 3 – 7 MIDI OUT `F0 7D 42 0n F7` once |
| the loader at work | 7 | C14 on, D14 toggles with every request | "D-550 loader over MIDI" (from the first request) / the last request: its name (16 places), its number (a page, an id, a card: 5 digits), its result (17 places), e.g. "write block      00123 ok", "store image      00002 working ...", "store image      00002 CRC wrong", "write block            check wrong"; a refused LEAVE: "boot error n: ..."; LEAVE: "D-550 loader: leaving, the unit starts", then done |
| failure n (1, 2, 8) | 7 + n | D14 blinks n times (0.2 s on, 0.2 s off), pause 0.6 s; C14 off | line 2 "boot error n: <reason>"; and on MIDI OUT once per blink cycle `F0 7D 42 0n F7` |

The progress on line 2 (PROGRESS, `fw/flash`): 01–0F "flash CPU: starting"; 10, 11, 12, 13 "flash CPU: loading the
mask ROM / the EPROM / PCM A / PCM B"; 21–3B the slots' repair at the boot with more than two slots to erase and
sign (`fw/flash`, docs/system.md 7.4.2 "The count during the slots' repair"; the flash CPU sends 20H + ⌈left / 3⌉
before each slot, left = the slots still to do, this one included) "flash CPU: slots to prepare: at most  nn" with nn
= 3 × (PROGRESS − 20H), an upper bound, shown 80 at most (the store has 80 slots: 3BH stands for 79 or 80, so "81"
is never shown). The repair's two passes are counted each on its own, so the count can jump up once between them.
14H (one or two slots) is "flash CPU: working" (no count); 20H and 3C–3F are not sent and show "flash CPU: formatting
the slot store"; 40–7F "flash CPU: loading the
records, id nn" (nn = PROGRESS − 40H, decimal); 80–BF "flash CPU: writing a record, id nn" (− 80H); C0 "flash CPU:
loading the tone RAM", C1 "flash CPU: writing the tone RAM record";
FF "flash CPU: loaded"; any other "flash CPU: working". A numbered text is drawn whole once; while the next
PROGRESS stays in the same range only its two digits are sent (one LCD send of the address and two characters: no
"nn" between the numbers: a whole redraw flickered on the board; the boot case's 46H after 45H checks the
digits' place; the count's 3AH after 3BH the same). The main CPU runs during the load: `fw/flash` releases its
hold once the power-fail input reads high (within 5 ms of the filter settling; the joined bench `j1` shows it, `hdl/vhla_synth/README.md` 7.6).

Failures (line 2): 1 "interrupt" (an interrupt or BRK; none is enabled); 2 "HyperRAM not ready"; 8 "RAM check" (the
flash CPU's RESULT; 3 – 7 open the loader instead, with line 2 "(no images in flash)", "boot error 4: directory CRC",
"boot error 5: bad dir. entry", "boot error 6: image missing" (any of the four images, a PCM one too: [D]), "boot error 7: flash CRC"). None leaves
boot mode; the CPU never runs outside the boot ROM in boot
mode (checked: section 6).

## 6. The benches

What each bench covers; the targets and their levels are `docs/checks.md`'s.

1. **The units** (`tools/bootrun.py units`). `tb/tb_boot_spi.vhd`: `boot_spi` against the flash model
   (`hdl/flash_cpu/tb/fcpu_flash.vhd`) through the STARTUPE2 stand-in at 98.304 MHz. `tb/tb_mrom.vhd`: the core with
   `MROM_INIT` false, all 8 192 bytes written through the second port in a shuffled order, read back through the RA port
   by a program running in that ROM (`tb/mrom_test.asm`), 64 words of the second port's read. `tb/tb_boot_bus.vhd`:
   `d550_bus`'s boot decode (/EA, the boot ROM, the banks in boot mode with the tone RAM's store strobe, FC00–FC0F,
   FC80–FCFF none, the command channel in both modes with its strobes, the card window from the card base 15H and 63
   with the store strobe, a read-only card's write dropped, "no card": FFH and no HyperRAM access, the status bytes F8H /
   FEH / FFH, every store strobe with its HyperRAM write's request, the outside device, outside boot mode), the hold
   register, the race (an LCD report at 61 clock offsets around a read of F9BF).
2. **The joined boot.** In the full design with the real flash CPU and boot ROM (`hdl/vhla_synth/README.md` 7.6): the only check of
   `rtl/boot.vhd`'s own process below the board (the unit benches test copies of its parts). In stage 1's bench
   (`hdl/stage1`, `tools/bootrun.py boot cases plants`) with the flash CPU's stand-in (`hdl/stage1/tb/tb_stage1.vhd`'s
   header): the cases below and the joined plants 8, 11, 16 (section 7).
3. **The slot store image** (`tools/mkflash.py --check`): `build/boot/flash_s1.bin`'s slot store through `fcpu-ref`
   (`fw/flash/judge`, the flash CPU's reference reader): 65 records counted with empty logs, 15 slots blank, the
   selection 00H, every id's slot, sequence number, flags, label and image as written.
4. **The loader in a co-simulation** (`model/tools/d550load.py selftest`, `tools/ldtest.py`; `tools/ldsim.cpp`: the
   boot ROM on `model/emu`'s 78K/3 core, the real `fw/flash` program on its host hardware `fw/flash/host/hwsim.c`, the
   flash file from `mkflash.py`; made-up images, `tb/ldhello.asm` as the mask ROM's program): block (STAGE_WR /
   STAGE_RD), badcheck (40H, nothing staged, the repeat taken), badlen (41H; a status byte 42H; a real-time byte passed
   over), refused (LOADER 01, page 1024 02, code 30H 05), hello (CARD + COPY), image (a new unit: mask ROM, EPROM, PCM A
   through STORE_FIXED, LEAVE, the program runs, the next power-on boots them), leavebad (LEAVE refused with an image
   missing, the loader stays), record (tone RAM and a card, label, flags, select, settings; after a power-on list and
   backup). **The breaks, the class-1 statement**: the cable pulled after every request of the mask ROM and PCM A and at
   seven points of the EPROM; the power cut at every flash operation of PCM A's STORE_FIXED and six of the mask ROM's
   and the EPROM's, with 3 – 4 residues each: the next power-on runs every image whole as sent before or after, with its
   program running, or enters the loader for the boot's code 3 – 7 (its entry report and HELLO), never anything else.
5. **The loader on the RTL** (`tools/bootrun.py loader`, stage 1's joined bench; no make target): the core's serial
   port, `d550_bus`, the real channel `fcpu_chan` behind the stand-in: lblock (the entry report, HELLO, a block through
   STAGE_WR and STAGE_RD at 31 250 baud back to back), lbad (40H; LOADER refused 01). Each wait is capped at 0.3 s
   simulated (`RtlPort.WAIT_CAP`), so a lost answer ends the case with a diagnosis; about 21 minutes with one process.

**The joined cases** (stage 1's bench; the stand-in loads through the flash CPU's ports: the mask ROM's second port one
byte per H, `mem_eprom`'s port B, the HyperRAM's third port in two-word writes; reads every byte back through the same
ports; then PROGRESS 45H, 46H, 83H, 3BH, 3AH, 21H, 14H, 20H, 3CH, FFH held 6 ms each and "loaded" with its RESULT). The
times are simulated [M]:

| Case | Stand-in | Ends | LCD |
|---|---|---|---|
| good | RESULT 0, the images | done at 84.8 ms; 81 920 bytes read back, 0 wrong; 2 ms behind done the PC in the monitor (2415H) | line 2 at each PROGRESS: "flash CPU: loading the EPROM", "... PCM A", "flash CPU: loading the records, id    05", "flash CPU: writing a record, id       03", "flash CPU: slots to prepare: at most  80", "...  78", "...  03", "flash CPU: working", "flash CPU: formatting the slot store" (20H, 3CH), "flash CPU: loaded" |
| keys | CARD + COPY held | the loader at 17.9 ms (state 7) | "D-550 loader: waiting for MIDI data" / "(CARD + COPY held at power-on)" |
| keys3 | CARD + COPY + EDIT | done at 11.6 ms | |
| nodir | RESULT 3 | the loader at 17.7 ms | ... / "(no images in flash)" |
| req | STATUS bit 1 | the loader at 17.7 ms | ... / "(requested by the firmware)" |
| ffail | STATUS bit 4 | state 3 at 30 ms (done 2 s later: not simulated) | line 2 "flash: saving failed, changes not saved" |
| reboot | the reboot pulse 2 ms behind done | a second boot to done at 25.3 ms | |
| e4 – e7 | RESULT 4 – 7 | the loader (state 7) | ... / "boot error n: ..." (section 5); MIDI OUT `F0 7D 42 0n F7` once (nodir: `42 03`) |
| e8 | RESULT 8 | failure state F, D14 lit | "boot error 8: RAM check"; MIDI OUT `F0 7D 42 08 F7` |

In every case: no fetch outside the boot ROM (0000–0FFF) in boot mode, no HyperRAM write of the CPU's in boot mode, no
74HC165 timing assertion. Not simulated: failure 2 (the controller never ready) and failure 1 (an interrupt).

## 7. Planted faults

| # | The fault | Where | Caught by |
|---|---|---|---|
| spi 1 | MISO taken one clock behind SCK's fall | `boot_spi` FAULT 1 | `tb_boot_spi`: bytes taken as X / shifted |
| spi 2 | no preamble for STARTUPE2's three swallowed cycles | `boot_spi` FAULT 2 | `tb_boot_spi`: a second protocol violation |
| lanes | the second port's byte lanes swapped | a copy of `upd78312_core` | `tb_mrom`: 7 930 of 8 192 bytes differ |
| race | the read clears the first pending report (the rule before the fix) | `d550_ga` FAULT 1 | `tb_boot_bus`: reports lost at offsets 27 - 32 |
| hold | the hold register removed | `d550_bus` FAULT 1 | `tb_boot_bus`: the byte at H differs from the S's (40H, took 43H) |
| ea | /EA not forced low in boot mode | `d550_bus` FAULT 2 | `tb_boot_bus`: /EA high; joined (stage1_core FAULT 8): a fetch outside the boot ROM |
| base | the card window without the card base | `d550_bus` FAULT 3 | `tb_boot_bus`: card base 15H's write at 201234H, not 2A9234H |
| result | the flash CPU's RESULT ignored (BOOTFAULT = 1, `build/boot/boot_f1.bin`) | `fw/boot` | joined (FAULT 11) with RESULT 4: done instead of the loader |
| unpack | the unpack takes a group's MSB one bit off (BOOTFAULT = 2, `boot_f2.bin`) | `fw/boot` | `ldtest.py` image: the images stored differ, STORE_FIXED refuses with CRC |
| nocheck | the check bytes not compared (BOOTFAULT = 3, `boot_f3.bin`) | `fw/boot` | `ldtest.py` badcheck: a wrong check answered 00, not 40 |
| leave | LEAVE ignores RELOAD's code (BOOTFAULT = 4, `boot_f4.bin`) | `fw/boot` | `ldtest.py` leavebad: done with an image missing |
| dirfirst | STORE_FIXED writes the directory entry before the image (a copy of `fw/flash` built by `ldtest.py`; the program itself unchanged) | `ldtest.py build_dirfirst` | `ldtest.py` breaks: a cut runs a mixed or broken image (the class-1 statement) |
| ports | `mem_eprom`'s ports A and B crossed | `stage1_core` FAULT 16 | joined: the stand-in's read back wrong (`SUM BOOT wrong` > 0) |
| shipping | `MROM_INIT` left on in the shipping build | `stage1_top` generic | romcheck (section 8); no make target builds it; it no longer plants: the image is a bench's generic `MROM_IMG`, no top names it, so `MROM_INIT` on gives an all-zero ROM |

**The verdict rule**: a plant counts as caught only by the diagnostic of the last column (the unit benches: their
final `<bench>: FAIL` line and a FAIL line with the expected text, `bootrun.py UNIT_CASES`; the joined plants:
`PLANTS`); a run that fails any other way (a crash, no verdict, another check) is inconclusive and fails.

## 8. Implementation and "no Roland bytes"

No build of its own: the boot block is built inside the full design (`make bitfile`, `hdl/vhla_synth/README.md` 8.2; build
513e6f1b books `boot`, `mem_eprom` and `mem_work` with 16 RAMB36 / 1 RAMB18 in the core's own row). **The boot ROM is
4 KiB since the loader**: two RAMB18, 89 of 90 in the full design by the sum (`docs/system.md` 6.0.2); build
c1b89c52 places 44.5 of 45 tiles. The boot block has no SPI master, no CRC unit and no window registers
(the flash CPU's); `mem_eprom` has a second port (the same RAMs, true dual port). The stage-1 build
(the run of 2026-12-04; `hdl/stage1/README.md` 8, the boot ROM's own load, gone since): the boot block 125 LUT, 96 FF, 1 RAMB18;
`d550_bus` 125 LUT, 99 FF; the core's block RAMs 4 RAMB36 + 3 RAMB18. **No Roland code**: `tools/romcheck.py` (the
netlist's INIT values; the mask ROM, the EPROM, the work RAM all zero), run by `make stage1-build` (`hdl/stage1/README.md`
8.3) and by the full design's `romcheck5.py` (`hdl/vhla_synth/README.md` 8.3); a build with `MROM_INIT` on is refused.

## 9. The flash files and programming targets

Built by `make boot-flash-images` (offline: `write_cfgmem`, no hardware) into the Makefile's output folder `S1_OUT` (the full design's own:
`hdl/vhla_synth/README.md` 4.2):

| File | Content | What programming it erases |
|---|---|---|
| `flash_data.bin`, `flash_data.mcs` | the data area for a board: the directory, the stock mask ROM, the monitor as the EPROM (stage 1b's image, `hdl/stage1/README.md` 4.2), settings 02H, the slot store's 65 records (section 3) | the 64 KiB sectors 200000H - 70FFFFH |
| `flash_data_blank.bin`, `.mcs` | 64 KiB of FFH at 200000H: no directory (RESULT 3: the loader) | the sector 200000H - 20FFFFH only |
| `flash_full.mcs` | `stage1_top.bit` at 0 and the data at 200000H: the complete flash image for later | **from 000000H: the configuration design in the flash is erased** |

The targets that touch the board (ask the board's owner before a flash write) each start with `tools/flashguard.py`,
which reads the MCS file and prints the address range and the 64 KiB sectors programming erases:
- `make boot-flash-data`: `flash_data.mcs` through `tools/flash.tcl program` (Vivado's hardware manager, the flash part
  `is25lp064a-spi-x1_x2_x4`, SPI x1). **The erase range is bounded by the file**: `PROGRAM.ADDRESS_RANGE {use_file}`
  "Use only the address space required by the memory configuration file to erase, blank check, program, and verify"
  (Vivado 2026.1 `doc/eng/man/program_hw_cfgmem`, lines 32-40); `flashguard.py data` refuses the target if the file's
  first sector would lie below 200000H. Vivado loads its programming core into the FPGA first (the FPGA's running
  design is replaced until the next configuration); reboot before testing. The hardware manager needs about 130 MB of
  temporary space.
- `make boot-flash-full`: `flash_full.mcs`; `flashguard.py full` refuses unless `CONFIRM=erase-the-configuration-design`.
- `make boot-flash-verify`: reads back and compares `flash_data.mcs`'s range (no erase, no program).

**Open**: `tools/mkflash.py` fills a directory's unused bytes with FFH (the
header's 0C–0F, each entry's +2 / +3, the absent entries 4 – 7), while the flash CPU's `dir_write` (`fw/flash/boot.c`)
writes 00H there. Both are valid, but the built image and the directory after a loader's store differ in 76 bytes.
The cheap fix: mkflash writes 00H as the flash CPU does, then `check-hdl-boot-flash`.

**The board's flash is an ISSI IS25LP064A** (JEDEC ID 9D 60 17 as Vivado read it), not the N25Q064A of the
schematic (section 2): Vivado refuses to program with the wrong part, `tools/flash.tcl` names the ISSI part.

## 10. Workarounds in force

1. **The CPU's /RESET is N_RST = 16 crystal cycles behind the reset frame** (7.1 step 3 leaves it to "the CPU's VHDL
   brief", which does not fix it): a value, not derived; the core's own reset sequence takes /RESET as a level.
2. **The pad-to-CCLK delay of STARTUPE2 is assumed <= 10 ns** in the SPI budget (section 2): no figure in the
   documents here (the FPGA's data sheet was not at hand); SCK at clk / 4 leaves the margins of section 2.
3. (Ended: the one flash model, `hdl/flash_cpu/tb/fcpu_flash.vhd`, has the write commands too.)
4. (Ended: STARTUPE2's three swallowed cycles are UG470's, PDF p. 89 (section 2); the preamble gives eight.)

No other: no check weakened, no constant tuned to pass. The flash CPU's stand-in in `hdl/stage1/tb/tb_stage1.vhd` is a
bench model for stage 1's joined bench (the full design runs the real flash CPU), not a workaround.

## 11. History

The working record is not published; it is not needed to work on the block.
