<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# The µPD78312 in the D-550: what the CPU repository does not say

The CPU repository (`vhdl78312/`) is a generic µPD78312 core: it names no instrument. Its measurements were taken on
one board it calls "the test board" (`vhdl78312/docs/upd78312/test-board.md`): that board is the D-550's main board, and the
chip is the D-550's µPD78312G-022 (IC25), its program EPROM IC22 replaced by the monitor (`fw/remon`) in an EPROM
emulator. This page keeps, as a record, what the CPU's documents and sources once said about the D-550 and what was
moved out of them when the CPU repository was made generic:

1. the monitor on the D-550 (its procedure on the unit, its commands for the D-550's chips: `model/tools/remonchips.py`);
2. how this repository uses the core's additions (the internal ROM's second port for the boot path, the wait input
   for the HyperRAM, the build constraints), from the core's README and sources;
3. the arguments the core's documents once took from the D-550's firmware and board. They are no argument for a
   generic core; each decision is restated in the CPU repository on NEC's documents and the chip's records
   (`vhdl78312/docs/upd78312/generic-audit.md`, `vhdl78312/docs/upd78312/open-questions.md`). The quoted reasons stand here as they were
   written.

The instruction-test sets that call one routine of the D-550's mask ROM (q59, q59b) are this repository's
(`fw/itest-rom`); the sets that hold code of that ROM are not public.

## 1. The monitor on the D-550

### From vhdl78312/fw/remon/README.md, head: what the monitor did on the D-550

The monitor replaces the D-550's program EPROM (IC22, socketed) and gives a host on MIDI access to the CPU's address
space. Beside the chip measurements it was used to:
- **write any register** of the LA32 (E000–E7FF), the chorus (F000–F007) and the reverb port (F800–F804) with the
  firmware's handshakes, with nothing else writing to the chips: arbitrary chorus coefficients, reverb programs without
  the bulk-load handshake, deterministic LA32 stimuli (`model/tools/remonchips.py` replays the emulator's logs);
- `dump-irom` on the D-550: identical to MAME's `d78312g-022` (CRC `9564903f`), two passes.

State on the D-550: works (the first run on the instrument); in the emulator (`make check-remon`: every command, the
error replies, the mask ROM dump, the chip writes; a complete patch load of the firmware, 4438 writes, replayed through
the monitor gives the identical write log). Used on the hardware: hello message at reset, `ping`, `read`, `write`,
`call`, `dump-irom`, chorus pokes and reverb words (no timeouts, no resend requests, F9BF reads 02 = done after each
word and 00 afterwards), complete reverb programs and LA32 replays with sound (a held chord), and several thousand chorus
register writes for the chorus bench (`docs/mb87137.md`, "Bench through the monitor").

**After a reset the effect chips need the firmware's configuration word before anything sounds** (`docs/mb87126.md`,
"Configuration word"): `write 0xFF00 20`, `poke F800=00 F801=80 F802=FE F803=FF F804=7F`, `write 0xFF00 28`, then the
program (`remonchips.py fx`). `model/tools/ramprog/chsetup.sh` does the whole sequence.

### From vhdl78312/fw/remon/README.md, "Protocol": the poke handshakes on the D-550's chips

- Before a write to F0xx the monitor waits while the chorus is busy (F007 bit 7); after a write to F804 (which starts
  the serial transfer to the reverb chip) it waits for P2.2 (BUSY) low, then for F9BF bit 1 (done) or bit 0 (resend
  requested), and writes F800, as the firmware does (B4:B033 and B4:AE27 / AF03). The first hardware run showed how the
  gate array really behaves (the emulator's model of it had been a guess). A reverb word is five pokes: F800 = step,
  F801/F802 = address word, F803/F804 = coefficient word (with the firmware's bit 14 and parity bit: take the bytes
  from a `d550emu --fx-log`).
- The bank window 8000–BFFF holds the battery-backed tone RAM and the memory card; the monitor selects the EPROM bank
  (P0 = 28H) and never the tone RAM. A read-modify-write of P0 as the firmware's bank selects do writes 1 into P0.4's
  output latch.

### From vhdl78312/fw/remon/README.md, "Host tool": the chip commands

```sh
python3 vhdl78312/fw/remon/remon.py --dev DEV read 0xE000 1                       # LA32 interrupt status
python3 vhdl78312/fw/remon/remon.py --dev DEV poke F007=9C F000=04 F001=00        # chorus register 9C = 0x400
python3 model/tools/remonchips.py --dev DEV fx fx.txt                   # all reverb / chorus writes of an emulator --fx-log
python3 model/tools/remonchips.py --dev DEV la32 la32.txt --from 13.0 --to 13.1
```
The host tool runs on a small host beside the instrument. **No sound without setup:** the dry path runs through the
reverb chip, so load a complete program first, e.g. the `--fx-log` of a patch load in the emulator (`fx`), then write
LA32 registers.

### From vhdl78312/fw/remon/README.md, "With an EPROM emulator": the check of the stock firmware

The EPROM emulator sits in the IC22 socket; it holds the CPU in reset while loading, so the D-550 can stay powered.
Back to the firmware: `python3 eprom-emu.py -mem 27512 -map n <the firmware's EPROM image> /dev/ttyUSB0`. Check that
the stock firmware runs from the emulator first (it answers a Roland data request:
`amidi -p hw:1,0,0 -S "F0 41 00 14 11 00 00 00 00 00 40 40 F7" -d -t 2`).

### From vhdl78312/fw/remon/README.md, "Procedure on the D-550 (burned EPROM)"

1. Power off. Note the orientation of IC22, swap in the burned 27C512, keep the original safe.
2. MIDI both ways: interface OUT → D-550 MIDI IN, D-550 MIDI OUT → interface IN.
3. Power on. The LCD shows "78312 remote monitor v3" (the monitor runs the display's init and a banner at start-up,
   about 60 ms). `remon.py --dev … ping` must answer "monitor version 3".
4. `dump-irom` first (read-only): compared with the image of the input `irom` (`docs/checks.md`, "Inputs outside the public tree") (on the D-550: MAME's
   `d78312g-022`) and a transfer check against the monitor image.
5. Power off and put the original EPROM back when done. The battery-backed tone RAM is never written.

### From vhdl78312/fw/remon/README.md, "Loaded programs": the programs for the D-550's chips (fw/remon/prog, clone side)

`chbusy.asm` (poll count of the chorus busy bit after a write) and `chtoggle.asm` (toggles two chorus registers in a loop
for the write timing test, `model/tools/ramprog/chtime.py`) and `chpulse.asm` (toggles one register with a constant
period and no other bus writes, for the timing against the CPU's write strobe, `chwr.py`). `chrd.asm` / `chrd2.asm` log
raw reads of the chorus read port around a register write and with a delay between reads (`docs/mb87137.md`, "Read port
and program ROM"). `la32tog.asm` toggles one 16-bit LA32 register between two values with a long delay (LA32 smoothing
slew, `model/tools/la32/slew.py`; about 0.69 ms per outer delay loop in the emulator). A long-running call needs
`remon.py --timeout`. `gaseq.asm` runs a list of bus accesses written by the host and nothing else, with a log: the
routine of the gate array / LA32 bench round (`model/tools/gabench.py`; `docs/tools.md`); one turn of its wait is
2.85 µs, one sample of P2 6.7 µs [emulator, cycle mode]. `t1card.asm` is card test T1 (`docs/firmware.md`, "The card
on the bench"): it selects the card's high and low half with the firmware's own instruction pairs (`bank_card_high`,
`bank_card_low`), copies C3:BFFF ten times, C3:B100–B10F and C2:8000–800F to DE00H on with P0 at each step, and puts P0
back to 28H with the firmware's bank-4 stub pair; its only SFR writes are those four read-modify-writes of P0 (`write
C000`, `call C000`, `read DE00 46`). Measured with them: six instructions (`mov a,!addr16` / `mov !addr16,a`) take
23 µs, one `dbnz c,$` iteration about 5 µs.

### From vhdl78312/fw/remon/README.md, "Open on the hardware": the D-550's chips

- The monitor stopped answering twice, once after chorus reads (see the CPU side's README for the general item).
- The reverb port's status bits (F9BF) and P2.2 timing: no timeouts, F9BF = 02 (done) after a good word, as the emulator
  models it.
- P0.3 low selects the reverb chip's configuration word; the monitor leaves it high. A resend request (F9BF bit 0) comes
  for every word with wrong parity (odd parity over step number and both words, `docs/mb87126.md`), e.g. the firmware's
  three all-zero init words.

## 2. The core in this repository (from the core README and sources)

### From vhdl78312/hdl/upd78312/README.md 1.7 The internal ROM's second port: why the clone has it, and its test

For the boot path (`hdl/boot/README.md`; `docs/system.md` 7.3.2, 7.4: no Roland code in a shipping bitstream) the
internal ROM is two block RAMs loaded at run time: `MROM_INIT` false (the default everywhere) = all zero at
configuration, loaded through the second port in boot mode (the instrument). Of the benches that pass the chip's image,
`hdl/vhla_synth/tb/tb_s5int.vhd` (on `upd78312_chip`) and `hdl/vhla_synth/tb/tb_s5fw.vhd` (through `vhla_synth_core`) take
`MASKROM_IMG` from `upd78312_maskrom_pkg` as the CPU's benches do. The port's rule (at most one write per state) holds
for the boot ROM: its window writes are a bus cycle apart. The port is tested by `hdl/boot/tb/tb_mrom.vhd`
(`hdl/boot/README.md`): with `MROM_INIT` false every byte written through the port, read back through RA by a program
that runs in it.

### From vhdl78312/hdl/upd78312/README.md 1.3 The core's bus: the data input's hold

`hdl/d550` must hold `bus_din` from the start of the last state (the constraint names it).

### From vhdl78312/hdl/upd78312/README.md 2.10 The one constraint in the instrument's build

For the instrument the multicycle constraint is generated by `hdl/stage1/tools/mcp_stage1.py` in `make bitfile`:
the chip's set under the top level's instance path.

### From vhdl78312/hdl/upd78312/README.md 2.16 The function tests on the FPGA board

On the board the same quick batches run through the monitor (`hdl/stage1/tools/board.py gate`).

### From vhdl78312/hdl/upd78312/README.md 3. Which synthesis counts

The synthesis that counts is the instrument's (`make bitfile`, its reports written to
`build/hdl/vhla_synth/reports`); a block is synthesised alone only to explain a failure of that build (`docs/checks.md`).
With the second port used (`hdl/stage1`, stage 1b) the core is 1 971 LUT, 4 RAMB36 + 3 RAMB18 (the lanes 1 RAMB36
each), in a design that meets timing (`hdl/stage1/README.md` 8.2). Against `docs/system.md`'s CPU budget (2 500 - 4 500
LUT, 1 000 - 1 800 FF) the joined chip (3 685 LUT, 1 261 FF) is inside both. `upd78312_adc` has no figure of its own:
in the full design's build the CPU with it is 3 700 LUT / 1 246 FF (`docs/system.md`).

### From vhdl78312/hdl/upd78312/README.md 4.4 One external cycle in clocks: the D-550's numbers

c = clocks per crystal period: the D-550's clone runs 98.304 MHz against a 12 MHz crystal, c = 8.192. p = 1 with
CK1 = 0 (fXX / 2) is the D-550 firmware's setting; p = 4 (fXX / 8) the set-up's 1.5 MHz phase; m = 3 after /RESET,
0 after the firmware's first instruction MM = 07H (`docs/system.md` 7.6). The contract with `d550_bus` is
`hdl/d550/README.md`'s (CPU side); a waited cycle stretches by the README's section 4.5. With /EA switching, the class
(internal ROM or external) comes from `ea_n`, a register of `d550_bus` (P0.4's latch).

### From vhdl78312/hdl/upd78312/README.md 4.5 The wait input in the D-550 clone: `d550_bus` and the HyperRAM

`d550_bus` raises `bus_wait` for a HyperRAM read whose byte is not there yet (`hdl/d550/README.md`); writes are
buffered, not waited. `d550_bus` registers the decode of the target at R = S of T2 + 1 (the edge at which it raises its
HyperRAM request `hq`): `bus_wait` is high from clock R + 1. The margin table's rows at c = 8.192 are the D-550's; the
last column is the HyperRAM's time R .. V; V is the edge at which `d550_bus` takes the byte (`hyd`) and drops
`bus_wait`; the controller's answer (`hy_valid`) comes one clock before V.

**Waits per arbiter case** at the D-550's fXX / 2 (the controller as built, PCM first: request to answer measured by
`hdl/hyperram`'s bench with the real `d550_bus`, tCKD 1–7 ns, `hdl/hyperram/README.md` 2.2; `docs/system.md` 7.8;
the m ≥ 1 columns computed from the README's table):

| Case | Request to answer | m = 0: waits (allowed, to spare) | m = 1 | m = 2 / 3 |
|---|---|---|---|---|
| alone | 19 clocks = 193 ns | **0** (29, 10 clocks) | 0 | 0 / 0 |
| one transaction in progress (a single read) | 33 clocks = 336 ns | **1** (46, 13) | 0 | 0 / 0 |
| a two-word PCM read in progress | 35 clocks = 356 ns | **1** (46, 11) | 0 | 0 / 0 |
| in progress + one two-word PCM read | 49 clocks = 498 ns | **2** (62, 13) | 1 | 0 / 0 |
| in progress + two single PCM reads (the worst, PCM first) | 63 clocks = 641 ns in 14 of 95 alignments, ≤ 62 in the rest | **3** in those 14, else 2 (78, 15) | 2 | 1 / 0 |

(The 641 ns of the worst answer and the 641 ns of two waits are different points: the byte is taken one clock after
the answer.) The extra waits are accepted for the clone (`docs/system.md` 7.8). In the instrument's normal mode
(m = 0) a HyperRAM read is 4 to 7 states (667 ns to 1.17 µs) instead of 4. `d550_bus` raises the input for reads only.

**The paths in the joined design.** (1) CA (S) → `bus_a` → `d550_bus`'s decode → its wait register: one clock, the path
that loads `hq` / `ha`. (2) `d550_bus`'s `wt_q` → `cs` is timed in one clock. In `d550_bus` one register `wt_q` drives
`bus_wait`: set at the edge that raises a HyperRAM read's request, cleared at the edge at which `hy_valid` loads `hyd`.

**Writes: buffered, not waited.** `d550_bus` takes a HyperRAM write's byte and address at the first `bus_wr` clock (`hq`,
`ha`, `hd` at S of T3 + 1) and does **not** raise `bus_wait` for it: the CPU's write cycle ends after 4 + m states
whatever the controller does. That is right because a write's request is never in the way of a later CPU request beyond
what the arbiter's worst case allows (the D-550, fXX / 2, m = 0, the fewest clocks):
- **back-to-back writes**: two external cycles start at least one cycle (4 + m states) apart, so two write requests
  are at least 8 phases = 65 clocks = **661 ns** apart; the controller takes the first within **45 clocks = 458 ns**
  of its request (`hdl/hyperram/README.md` 2.2, scenario 16). The CPU never has two writes at the controller.
- **a read right behind a write**: the write's request at its S of T3 + 1, the read's at its S of T2 + 1, 6 phases
  later = 49 clocks = **498 ns**: the write can still be at the controller (taken, in progress). The controller must
  serve the CPU's requests in their order and accept the read while the write is outstanding (one write and one read at
  the most: a read's cycle waits for its byte, so nothing follows it before it is done; a write is done before the next
  write). The read's worst case is then the write in progress + two PCM reads + its own = 63 clocks from the read's
  request (the write counts as the transaction in progress), i.e. **3 waits**, and the read sees the write's byte.
- At m >= 1 or at fXX / 8 every distance is longer.
Waiting the writes as well would cost 0 - 3 states per tone-RAM / card store for nothing; the stores stay buffered.

A wait that never ends: the `hdl/d550` test bench fails an access whose `bus_wait` does not fall within its bound.

### From vhdl78312/hdl/upd78312/README.md 6. Owed by the D-550's top level (`docs/system.md` 8.2)

- RxD comes from the MIDI input; it and the board's other inputs need two flip-flops on `clk` in front of `pN_in`.
- The core and `hdl/d550` joined: no test bench runs the core against `d550_bus` (both sides are checked against the
  same contract from their own sides); the joined simulation also covers `hdl/d550`'s gate 1 at the real phase
  lengths, deferred to it (the core README's former workaround 13, below).
- The wait's path `d550_bus`'s decode from the core's CA to `wt_q` (and `hq` / `ha` on the same path), one clock,
  timed in the joined design: `hdl/d550`'s synthesis times no input port [O]. The core's side (`wt_q` → `cs`) is
  single-cycle.
- The core against the HyperRAM controller's real latency and order rule: the controller is built and ran on the
  board (`hdl/hyperram/README.md`; its benches run the real `d550_bus`, not the core); until the top level joins them
  the core meets it only through `hdl/d550`'s `hyper` gate (the specification's 142 ns per transaction and random
  latencies up to 610 ns with an in-order responder).

### From vhdl78312/hdl/upd78312/README.md 7. Workaround 13 (former number in the core README)

`hdl/d550`'s gates play the CPU's accesses at one clock per phase and its HyperRAM at latency 0 (its README's
workarounds); the D-550's phase length and the latencies are its `hyper` gate's. Gate 1 at the real phase lengths is
deferred until the top level exists. Workaround 15's memory model of `tb_mcu` ends when the top level joins `hdl/d550`.

### From vhdl78312/hdl/upd78312/README.md 7. Workaround 10: why CALLF / CALLT run with /EA low

The D-550's mask ROM holds code at 0800H - 0FFFH and its own entries in the CALLT table, so the gates run CALLF and
CALLT with TPF = 0 from the external image.

### From vhdl78312/hdl/upd78312/README.md 11. Who runs `upd78312_chip`

`hdl/stage1` and `hdl/vhla_synth` run `upd78312_chip` too, and tie the converter's values to the D-550's (AN1 = AN2 = 99H,
AN0 = AN3 = 00H, busy '0') by named constants. `fw/remon` uses P2.2 only in `poke`'s reverb handshake; the gate array's
addresses (F840H - F87FH for the LCD, F007H, F800H - F804H, F9BFH) only as memory cycles.

### From vhdl78312/hdl/upd78312/README.md 12.1 INTE0's remover in the clone

The D-550 clone's case: an LA32 /INT that rose for less than two samples between two reports lost its edge and hung the
firmware.

### From vhdl78312/hdl/upd78312/README.md 17.1 The A/D converter's outside

The clone's outside of the converter (per channel a value, a start pulse and a busy input) is decided in
`docs/system.md` 7.3.2 and 9.1 [O], including the stretch rule ("busy counts only if it rises before the chip's time is
over").

### From vhdl78312/hdl/upd78312/rtl/upd78312_core.vhd, upd78312_chip.vhd, upd78312_mcu.vhd, phases.txt: the internal ROM's second port

The core's generic MROM_INIT (false, the default) leaves the internal ROM's block RAM all zero; the D-550 clone loads it
at run time through the second port in boot mode (docs/system.md 7.3.2, 7.4), so that a shipped bitstream holds no ROM
code. The port's pending byte write comes from the clone's boot block at any clock (phases.txt, single-cycle path).

### From vhdl78312/hdl/upd78312/rtl/upd78312_biu.vhd, upd78312_core.vhd, upd78312_mcu.vhd, tb/tb_core.vhd, tools/gate5.py: the bus and bus_wait

The core's bus is the one the clone's glue `d550_bus` (hdl/d550/README.md 1.2) takes. The wait input bus_wait exists
for the clone: `d550_bus` raises it for a HyperRAM read whose byte is not there yet; gate 5's run C and tb_core's
WSTUCK model a HyperRAM that never answers.

### From vhdl78312/hdl/upd78312/rtl/upd78312_adc.vhd, upd78312_chip.vhd, tb/tb_adc.vhd: the A/D converter's outside

The converter's outside (per channel an 8-bit value, a start pulse, a busy input, the stretch "busy counts only if it
rises before the chip's time is over") is the clone's decision, docs/system.md 7.3.2 and 9.1.

### From vhdl78312/hdl/upd78312/rtl/upd78312_serial.vhd

The manual-only functions (generic MANUAL_ONLY) are off in the D-550's build.

### From vhdl78312/hdl/upd78312/tb/tb_mcu.vhd, tb/tb_serial.vhd, tb/mcu_prog.asm, tools/mcu_run.py, tools/capreplay.py: the test board is the D-550's main board

tb_mcu's memory and pins follow the D-550's board (docs/system.md 3.1, 3.2): RAM C000H - DFFFH is the D-550's work
RAM; E000H - FFFFH read FFH as the board emulator gives for the gate arrays; every pin pulled up, /CTS (P27) and
P30 - P33 at ground. 31 250 baud at 6 MHz (BRG = 30H) is the D-550's MIDI rate. NMI, INTE0 and INTE2 are pulled up on
the D-550's board (docs/system.md 3.2).

### From vhdl78312/hdl/upd78312/tools/mcpgen.py

The full design's build generates the core's multicycle constraint through hdl/stage1/tools/mcp_stage1.py.

### From vhdl78312/hdl/upd78312/machine/m2.py, tools/cmp_bus.py, tools/cmp_bus_known.txt: the sets that call the D-550's mask ROM

q5, q5b, q6d, q59 and q59b call routines of the D-550's mask ROM. The programs of q59 and q59b are this
repository's (fw/itest-rom); the sets that hold or show the ROM's code (q5, q5b, q6d, and q41, q50) and their stored
comparison logs are not public.

### From vhdl78312/hdl/upd78312/tools/buscyc.py: the HyperRAM budget at the D-550's clock (code removed from `budget` and `wait`)

The CPU tool now takes a system clock (`--clk MHZ`, default 96); at `--clk 98.304` its tables are the numbers it gave
before (compared line by line). Removed: the budget's last column against docs/system.md 7.8's 637 ns and 568 ns,
and the arbiter's cases (docs/system.md 7.8: 142 ns per transaction; alone, one in progress, in progress + one or two
PCM words). The removed code, for a clone-side tool:

```python
def budget():
    def mn(periods):
        return math.floor(periods * 8.192 + 1e-9)
    print('buscyc budget: D-550 (98.304 MHz, fXX = 12 MHz, 8.192 clocks per crystal period, the fewest clocks taken);')
    print('  the clocks from the edge at which d550_bus raises its HyperRAM request to the edge by which the byte must be')
    print('  in its register hyd (bus_din valid 8 clocks before H of the last state: the core\'s held-input constraint)')
    print('  phase p = crystal periods per half state (1 at fXX / 2, 4 at fXX / 8); m = wait states')
    rows = []
    for ck, p in (('fXX/2', 1), ('fXX/8', 4)):
        for m in (0, 1, 2, 3):
            hl = (7 + 2 * m) * p                     # H of the last state, in crystal periods from S of T1
            asb = mn(hl - 2 * p) - 8 - 1             # as built: request at the edge behind S of T2 (CA, the marker)
            h1 = mn(hl - p) - 8 - 1                  # the request at the edge behind H of T1 (an ALE that rises there)
            k3 = mn(hl) - 8 - 3                      # the request 3 clocks behind S of T1 (a 3-cycle path from P)
            ub = mn(hl) - 1 - 1                      # bound: request at the first edge, the byte one clock before H
            rows.append((ck, m, asb, h1, k3, ub))
    print('  clock  m | as built (S of T2 + 1) | at H of T1 + 1 | at S of T1 + 3 | bound (every path one clock) | 637 / 568 ns')
    for ck, m, *c in rows:
        cells = ' | '.join(f'{x} = {x * TCLK:.0f} ns' for x in c)
        print(f'  {ck} {m} | {cells} | {math.ceil(637 / TCLK)} / {math.ceil(568 / TCLK)} clocks')



# ---- wait_table's tail ----
    print('  the arbiter\'s cases (docs/system.md 7.8: 142 ns per transaction) at the D-550, fXX / 2:')
    for m in (0, 1, 2, 3):
        for name, t in (('alone', 142), ('one in progress', 284), ('in progress + one PCM word', 426),
                        ('in progress + two PCM words (PCM first, the worst)', 568)):
            k = 0
            while math.floor((4 + 2 * m + 2 * k) * 8.192 + 1e-9) - 2 < math.ceil(t / TCLK):
                k += 1
            have = math.floor((4 + 2 * m + 2 * k) * 8.192 + 1e-9) - 2
            print(f'    m = {m}, {name}: {t} ns = {math.ceil(t / TCLK)} clocks -> {k} waits '
                  f'({have} clocks = {have * TCLK:.0f} ns, {have * TCLK - t:.0f} ns to spare)')


```

## 3. The arguments once taken from the D-550 (from the CPU documents)

### From `vhdl78312/docs/upd78312/generic-audit.md` (the whole document's framing, title and per-row firmware reasons)

Title before: "The µPD78312 core against the manual and the chip: where it argued from the D-550's firmware".

The rule as it stood: the core is a generic µPD78312; what the D-550's firmware does or never does is no argument,
because the chip was measured in a D-550 by coincidence. The list has one row per place where the core, its tests or
its documents took a decision on the firmware (or left something out on it), and settles each from NEC's documents
and the chip's own records. Evidence ranks: the Python machine, the emulator's CPU and the D-550's firmware are not
evidence.

How the places were found: by reading `cpu.md` 7 and 8, `open-questions.md` 3, the core README's sections 2, 4.6, 6,
7, 12, and by `git grep -i -E "firmware|D-550|instrument|never does|does not need|not reachable|the clone"` over
`vhdl78312/hdl/upd78312`, `vhdl78312/docs/upd78312` (its record folders left out), `model/emu/cpu78k3*`, `fw/itest`, `vhdl78312/fw/periph`. 196
hits outside the record folders; most named the D-550's mask-ROM file, its board or a record taken on it (not
decisions); the decisions are the rows of the table (the CPU repository keeps the table with the decisions and their
basis on the manual and the records; the reasons given from the firmware were these):

| Row | The firmware or board reason the core's documents gave |
|---|---|
| 1 (09 80, 81, 84, 85, 90, 91, 94, 95 as a four-byte no-operation) | "never to be run on the instrument"; "6 and 9: the firmware never does it" |
| 7 (a read of FFFEH / FFFFH through the 01 prefix returns the PSW) | `open-questions.md` 6: "the D-550 firmware never does" |
| 8 (POP PSW that sets IE clears the scan's phase as EI) | `open-questions.md` 4: "The firmware has no POP PSW" |
| 9 (the acceptance rules as stated also in three unexplained single captures) | `open-questions.md` 5: "not reachable by the firmware's use" |
| 13 (INTE0, INTE1 get INTE2's measured remover; NMI a six-state chain) | `open-questions.md` 10: "The firmware cannot see a difference"; the sentence "INTE0's remover is load-bearing in the instrument" (a D-550 usage note) |
| 14 (/RESET clears every stage of the clock chain) | `open-questions.md` 11: "The firmware reads no timer near reset" |
| 15 (the functions known from the manual only behind `MANUAL_ONLY`) | "off in the D-550's build, whose board ties or does not reach these pins" |
| 17 (timer 0 started by INTE2's edge with TRG = 1) | the record was named "the D-550's plain µPD78312 starts the timer on the edge" |
| 18 (PWM read-back as written; the PWM unit deferred) | `open-questions.md` 13: "The firmware never touches the PWM"; the unit "deferred ... the firmware does not need" it |
| 19 (macro service not built) | README 6: "the D-550's firmware does not need them" |
| 20 (context switching, HALT / STOP, the scan counter, P4 / P5 / PM5, MM's memory modes not built) | "the D-550 does not use them" for P4 / P5 / MM |
| 21 (an undefined opcode is a no-operation of its length) | `open-questions.md` 9: "never to be run on the instrument" |
| 22 (every string has the way out behind a complete element) | `cpu.md` 3.2.2: "the D-550's firmware does this and must take a MIDI byte within 320 µs" |
| 23 (latencies known to a range as named constants) | `open-questions.md` 14: "The firmware cannot see a difference" |
| 24 (the rows no capture pins, held against Table 10.1) | `open-questions.md` 15: "The firmware runs some of these rows" |
| 25 (the A/D, PWM and macro service not built) | `cpu.md` 7: "The firmware's battery check passes by this, not by design" |
| 26 (the CPU gate's coverage) | "the firmware's 152 / 152" classes as part of the CPU gate's coverage; the D-550's use made an optional input |

Usage notes, not reasons, that were moved out of the CPU documents or reworded: `cpu.md` 6.9 and the core README
12.1 "INTE0's remover is load-bearing in the instrument" (a usage note of the board, not of the chip); "(the D-550's
build)" for `MANUAL_ONLY` off (README 1.4, 2.12; `two-phase.md` 2 item 7; `cpu.md` 7); `vhdl78312/fw/itest/README.md` "The
firmware does not use these forms"; `vhdl78312/model/emu/cpu78k3.cpp` ("the D-550 stack is external") and DIVUX as the
firmware's delay, comments of the emulator; `vhdl78312/hdl/upd78312/machine/m3.py` "never run on the instrument again".
Records named by the code that ran (not arguments): `cpu.md` 3.1.5 "a call through the mask ROM" (q59b ran routines of
the D-550's mask ROM), the D-550's clock in `buscyc.py` / README 4.4 - 4.5 (the wait input's budget for the system the
core is used in), `tb_mcu`'s D-550 memory map and 31 250 baud in `mcu_prog.asm` / `tb_serial.vhd` (test settings).

In 2.3 the record was described as: "The chip in the D-550 (a plain µPD78312: 09 80 - 97 are not MOVW, row 1) does".

### From `vhdl78312/docs/upd78312/open-questions.md`

#### Section 1, the inventory of the old CPU documents (rows removed)

| `peripherals/firmware_sfr_use.md` | 834 lines | every SFR access of the D-550 firmware | current, but about the firmware, not the chip: belongs with the firmware documents |

`timers.md` was described as "manual notes on timer unit, count unit, time base, with firmware arithmetic".

#### Section 2, what was dropped

The class **F**: "about the D-550's firmware or board". Rows: `peripherals/firmware_sfr_use.md`: all (F);
`timers.md`: "the 1.5 MHz arithmetic" (F).

#### 3.0 The state of the list

"The reasons recorded with those decisions leaned on the D-550's firmware ("not reachable by the firmware's use",
"the firmware never does it", "after a check of the firmware's dependency"). That is no argument for a generic core:
each decision is restated on NEC's page and the chip's records in `generic-audit.md`."

#### `open-questions.md` question 1 (the fetch from the internal ROM)

"The last two sets (q59, q59b: the D-550's own ROM routines) do not [agree]"; "In the D-550 the sound engine runs
there: with (a) a call is about 1 % to 4 % off in length." The hand check named the D-550 mask ROM's labels,
addresses and instruction bytes of the three cases (not carried here: ROM content).

#### `open-questions.md` question 5 (three unexplained acceptance observations)

Recommendation's reason as recorded: "each is one capture, none is reachable by the firmware's use, and (b) has no
new data."

#### `open-questions.md` question 6 (the PSW read through the 01 prefix)

"No documented program does this; the D-550 firmware never does."

#### `open-questions.md` question 9 (the encodings 09 80 to 09 83)

Recommendation's reason as recorded: "undefined in this chip's manual, not explained, and never to be run on the
instrument; (a) carries a guess into the ROM."

#### `open-questions.md` question 12 (the blocks known from the manual only)

Options as recorded: "(c) Leave out what the D-550 does not use. (d) Build all from the manual behind a generic per
block, off in the D-550 build." What each changes: "whether the instrument's build carries logic that was never held
against a chip." Recommendation: "the D-550's board ties or does not reach every one of these pins, so its build
loses nothing by having them off and carries no logic that was never held against a chip."

#### Section 4 (what could not be checked), item 10

"m = 0 for the D-550's external cycles"; the CPU document now says the test board's.

### From `vhdl78312/docs/upd78312/cpu.md`

#### Chapter 7, the wait input's reason

"the HyperRAM behind the arbiter answers later than an external cycle at m = 0 allows (`docs/system.md` 7.8)"; and
"with the wait input the HyperRAM does not need the earlier request".

### From `vhdl78312/docs/upd78312/two-phase.md`

#### Section 8, item 8: the board's bus contract

"`hdl/d550`'s bus contract (its README 1.2) names the core's two edges, not only its state boundaries ...
`bus_wait`, a register of `d550_bus`, set with a HyperRAM read's request and cleared when its byte is there. Its test
bench plays the core's edges." Section 8 item 2: "the HyperRAM's late answer is handled by the wait input". The
answer: "in this project, from 98.304 MHz"; the block RAM cost: "11 of the project's 90 RAMB18".

### From `vhdl78312/docs/upd78312/check-lines.md`

"The sets q5, q5b and q6d (in `stored`), q59 and q59b call the D-550's mask ROM: they are the clone repository's sets
(`fw/itest-rom` there: their programs and stored results); the lines above read their captures as inputs."
