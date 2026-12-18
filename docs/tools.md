<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# Tools

The measurement and analysis tools of the research. Most of them work on stored recordings, captures and emulator logs
and need nothing but this tree, the emulator (`make build/d550emu`) and your own images of the instrument's ROMs.
The others drive the bench of a real D-550: they are described in the last section, "The bench of the real
instrument", by what they do and what a reader needs to use them with their own instrument. A capture named here by
its set (the capture set `2026-11-14/chorus` and the like, `docs/marks.md`) is not part of the source tree.

## D50 Librarian (Windows, runs under Wine)
A third-party patch librarian for the D-50 (not part of this repository; bring its installer). It runs under Wine:

```sh
WINEARCH=win32 WINEPREFIX=$HOME/d50-wine winecfg
WINEPREFIX=$HOME/d50-wine winetricks corefonts dotnet20 mdac28 jet40 gdiplus
WINEPREFIX=$HOME/d50-wine wine INSTALLER.exe
WINEPREFIX=$HOME/d50-wine wine "$HOME/d50-wine/drive_c/Program Files/D50 Librarian/D50Librarian.exe"
```

## Chorus click analysis (`model/tools/clicktaps.py`)
Finds the delayed copies of short clicks in a stereo capture. For each click, it gives the delay and signed gain of each copy
relative to the dry click, per channel, and can fit two triangle LFOs to one copy's delay over time. The click patch and
the results are in `docs/mb87137.md` ("Click measurement").
`model/tools/clickir.py` averages the clicks of a static setting and divides by the dry capture's click spectrum. The result is the
impulse response (taps to about 0.1 ms, gains relative to the dry click at balance 0). `clickir.py --clean` removes the
analysis side lobes. They come from the regularised division where the click spectrum is weak; without it even the dry
click against itself shows a −0.23 lobe at 0.57 ms (emulator, 32 kHz). Use it for the reverb responses (`--win 3900`).
`model/tools/mb87137.py` is the reference model of the chorus routing. It reads the register state from a `d550emu --fx-log`, then
prints the static impulse response (`--ir`) or processes a 32 kHz WAV (`--wav`).
`model/tools/ramprog/chorusfb.py` checks the exact chorus arithmetic at depth 0 (tap term, feedback product, Flanger 2 line 2 input,
Dimension output gains) against the combined SRAM + input captures and the DAC bus (`docs/mb87137.md`, "Exact arithmetic at depth 0").
`model/tools/chorusregs.py PATCH.syx` prints the chorus registers the firmware writes for a patch (emulator fx-log).
`model/tools/tremfit.py DRY.wav CAP.wav` fits the amplitude LFO (tremolo) from a click train: per-click wet/dry ratio, triangle vs
sine, rate, depth and the L/R phase offset (`docs/mb87137.md`, "Signal structure (routing equations)", the amplitude LFO).
`model/tools/reverbprog.py --eprom EPROM.bin` prints the reverb type programs (types 1–16 from the EPROM, 17–32 from a bulk
dump with `--dump`): delay-line layout, taps and coefficients (`docs/mb87126.md`).

## Reverb impulse responses (`model/tools/reverbir.py`)
`reverbir.py DRY.wav CAP.wav [--npy h.npy]` averages single clicks on a fixed schedule (every 4 s from 0.5 s: `--interval`,
`--start`), aligns them on the dry click with sub-sample precision and divides by the dry reference (click plus the
partial's leak, `--ref` ms).
h is relative to the dry tap (1.0). Prints the dry gain, early taps, and T60 per octave band. Needs a dry click in the capture for
the alignment (not usable at reverb balance 100). The result is band limited (`--bw`) and normalised to the band-limited dry tap.
`model/tools/mb87126.py` is the reverb model (hall/gate and delay classes, from the type programs); `--cmp h.npy` compares it with a
measured response on the chip's sample grid, through the same band limit (`docs/mb87126.md`, "Reverb signal flow").
The emulator (`model/emu/reverb.h`) produces the same output as this model; `d550emu --no-reverb` leaves the reverb out.
The bit-exact reverb chip core (`model/emu/mb87126_core.h`, the frame form of the step machine that is the emulator's reverb, below; `d550emu --reverb-behavioural` uses the fitted EQ and
behavioural reverb instead, `SYS_EMU_ARGS=...` passes options to the emulator when the bench tools run it) is checked by `model/tools/ramprog/verify.py`, `core_check.py`/`.cpp` (against the DRAM captures)
and `core_ir.cpp` + `core_vs_model.py` (against the behavioural model) — `docs/mb87126.md`, "Bit-exact core".
`model/tools/ramprog/tonesteps.py` (steps 13 / 53 = partial 2 of each tone) and `dacround.py` (rounding of the DAC output step) check the
re-analysis results of `docs/mb87126.md` against the existing DRAM and DAC-bus captures.
`model/tools/levelcheck.py EMU_DRY.wav HW_DRY.wav HW_CAP.wav --type N` is the exact level check: the model's wet response on the emulator's
dry click, through `reverbir.py` like the hardware; prints hardware/model gain, residual, and per window the correlation gain and rms ratio.

## Chorus and reverb bench through the monitor (`model/tools/ramprog/chsetup.sh`, `chbench.py`, `chcap.py`, `chorusint.py`)
These tools run the instrument under the monitor EPROM (`fw/remon`) instead of its firmware and reach it through the
bench (last section: the EPROM emulator, MIDI, the scope with its 16 logic channels). `chsetup.sh` loads the monitor image
through the EPROM emulator and replays LA32 init, the reverb configuration word, a patch's effect setup and a held chord
from emulator logs (about 80 s; it needs a factory patch bank, your own copy). `chbench.py` sets chorus registers over MIDI
(`remon.py` on the bench host) and returns the decoded chorus RAM frames of scope captures (`chcap.py`, combined probe
layout of `combo.py`); `chorusint.py` checks the integer model against the stored experiments (`docs/mb87137.md`, "Bench
through the monitor").

Output side (all 16 probes on the DAC bus, IC10): `chdac.py` sets the reverb chip's output path to unity (`direct()`, reverb
words with the parity bit: `reverb({step: 14-bit coefficient})`), runs lists of register settings and stores inputs and outputs
per frame (the capture set `2026-11-14/chorus`, its `*.json`); `chdacint.py` checks the output model, `chlfo.py` the LFO laws,
`mb87137int.py` is the per-sample integer reference model of the whole chip (`docs/mb87137.md`, "Output stage and LFOs").
`make check-chorus` compares `model/emu/mb87137_int.h` with it (`chint_check.cpp` / `.py`).
`chout.py` checks the output tremolo (C0 / C1 / C4 / C5), `chlower.py` the lower tone and the cross paths with a real lower
signal (`chlower.py capture` records them; bench patch: `CHDIR=build/chbench2 CHPATCH="--copy-upper --set 417=50" sh chsetup.sh`).
`chwrap.py` (line length and delay wrap), `chovf.py` / `chovf2.py` (width of the internal sums at full scale), `chstep.py` (frame of
each LFO's step). `chdac.run` refuses to overwrite an existing set of the capture set (`CHDAC_OVERWRITE=1` to replace it);
the delay-LFO set `O` holds 16 of its 24 windows, the overflow set is `OV`.
`chtime.py` times the use of each chorus coefficient inside the sample frame: `chtime.py capture 9B_1 D6_1 cal_1 …` loads
`fw/remon/prog/chtoggle.asm` (`build/remon/chtoggle.bin`), lets it toggle the register against the reference while capturing,
and `chtime.py table` lists all runs. `fw/remon/prog/chbusy.asm` measures the busy time after a chorus write.
`chwr.py` does the same against the CPU's write strobe (scope CH2 on CPU pin 54, CH1 on the sample sync): `chwr.py capture 9B 98 …`
loads `fw/remon/prog/chpulse.asm`, captures 12 windows per register and stores `W_<register>.json`; `chwr.py table` lists the
deadline step of every register (about 0.3 step).
`chprog.py` runs the chorus chip's program words (all 128 words of the frame, decided by the word bits alone, up to the output
latches and the /DOE reads) and compares every frame with `mb87137int.py` (`python3 chprog.py [sets] [frames]`, part of `make
check-chorus`). `chprogcap.py` runs it directly on the DAC-bus captures of the capture set `2026-11-14/chorus` next to the
model (not part of `make check-chorus`, which needs no capture set; about 15 s).
Its C++ form `model/emu/mb87137_rom.h` (the reference for the VHDL chorus) loads `mb87137_rom.txt` at run time:
`d550emu` runs the chorus from it (the default; `--chorus-rom FILE` another image), `CHORUS_DUMP=FILE[:FROM:COUNT]` writes one
line per executed word (format: `docs/mb87137.md`, "ROM interpreter in C++"); `build/chint_check rom mb87137_rom.txt [DUMP]`
runs it on a script, `build/chint_check take FILE` prints `take_word` for clocks read from stdin. `make check-chorus` adds
`chrom_check.py` (= `chprog.py` word for word) and `chrom_wav.py` (the emulator's default = the ROM image, the chorus heard),
and `chint_check.py` runs it against `mb87137_int.h`. `make check-emu-chorus-take`: `chtake.py` checks `take_word` against
the 63 registers' write timing records (`chwr.py`'s `W_*.json`); `make check-emu-chorus-take-plants` shows once that a
planted take rule fails. `make check-chorus-captures` (needs the capture sets):
`chorusexact.py` (the chorus output recovered exactly from the DAC words through the reverb chip's DAC rule) and `chdim.py` (the
factory Dimension patch, all three chorus models, 5244 / 5244).
`rvprog.py` runs the reverb chip as a step machine (one product and one add per step, 5 accumulators, 6 operand registers)
from a control table of 128 rows compiled from the sums (memory writes, tone inputs, dry sums, output stage, DAC-bus stores;
`docs/mb87126.md`, "Reference as a step machine"): `rvprog.py table` lists it, `rvprog.py check` runs it on random values
against the sums, `rvprog.py captures` on the DRAM captures and the Dimension DAC captures (needs the capture sets), `rvprog.py emit`
writes the C++ table `model/emu/mb87126_step_table.h` that the C++ step machine `model/emu/mb87126_step.h` runs.
`d550emu` takes the reverb from the step machine (its only reverb; `--reverb-step` is accepted;
`REVERB_DUMP=FILE[:FROM:COUNT]`: one line per step; `docs/firmware.md`, "Emulator"),
`--reverb-check` / `--reverb-check-old` run a second step machine beside a second frame core (chip timing / its own timing)
and print at exit how many stored words differ. `build/rvstep_check` (`dump`, `lock`, `old`) and `rvcheck.py` (`table`,
`dumps`, `emu`, `faults`, `captures`, `faults-captures`) are the checks: `make check-reverb` (no bench data), `make
check-reverb-plants` (`faults`) and `make check-reverb-captures` (needs the capture sets, each check against its documented
count). `heqcheck.py` checks the EQ writes (high and low EQ with their fine parts) on the full-precision captures.
`rvprobe.py` probes the reverb chip's steps on the bench (pods on DR8–DR23, sync on CH2, `chsetup.sh` state): `rvprobe.py check NAME`
compares one DRAM capture with the machine, `rvprobe.py probe STEP COEF NAME` captures before / with / after one changed
coefficient and names the write and operand that changed (`analyse` reruns the analysis); `rvprobe.py la32 NAME [N]` stores the
four LA32 output words of every frame (slots 15 / 47 / 79 / 111 on DR8–DR23) as `NAME.json` and checks them against the tone
input writes. `CHDIR` selects the program `chsetup.sh` replayed; the four-partial setup of the stored DRAM captures:
`CHDIR=build/chbench_map CHPATCH="--copy-upper --set 417=50 --set 35=100 --set 99=100 --set 227=100 --set 291=100 --set 407=36" sh chsetup.sh`. `mso.MSO.setup(trig=n)` selects the
analog channel with the sync (default `MSO_TRIG`, else 2).
`rvdac.py` does the same for the output stage with the pods on the DAC bus (IC10, D0–D15 = DC0–DC15): `rvdac.py capture NAME [N]
[iso] [SS=CCCC ...]` sets coefficients on top of the program (`iso`: dry sums = one EQ output each, gains 1 / 4, no wet, no chorus
return), captures N windows of the four bus words and the nibble words, restores; `rvdac.py show NAME` prints the exact frame
offsets between the outputs and the chorus sends (`docs/mb87126.md`, "DAC output"). The emulator's WAV is the chip's DAC value in
units of the PCM54's 16-bit word (about 3.3 dB below the earlier float mix; `d550emu --float-mix` for that).
`chrom.py` decodes the chorus chip's program ROM (`mb87137_rom.txt`, 160 words read through the chip's CPU port; listing;
`chrom.py scan <file>` compares another read scan; `chrom.py check` compares the
coefficient fetch steps with the measured deadlines).
`fw/remon/prog/chrd.asm` / `chrd2.asm` (loaded through the monitor) log raw reads of the chorus read port around a register
write / with a delay between reads; they gave the read port rule in `docs/mb87137.md`.

## The firmware against another gate array: emulator options
**The emulator's model of IC28 is the instrument's, as the CPU sees it** (the board model, from the bench
measurements of `docs/system.md` 4.1): two reports with an interrupt latch
each, INT2 on P2.2, one report per read of F9BF with a new edge for the next, F800 clears the status bits only, the
parity check (an even word is refused with bit 0 and dropped), the answer at the next frame start + 25.5 µs, the
LCD send 23 µs + 62.5 µs per byte up to the last buffer address written; F007 reads 7FH; the empty card slot F8H;
the LA32's status byte with bit 6. `gabench.py benchcmp` holds it against the 32 bench logs of the capture set
`2026-11-29/ga-sw` (next section). The options run the firmware against other ports (`docs/firmware.md`, "Emulator";
"The effect chips" the results):
```sh
R="--irom IROM.bin --eprom EPROM.bin"                 # your own dumps: the CPU's mask ROM, the EPROM v1.02
build/d550emu $R --cycle --seconds 15 --midi-in fw/cov/extra/fxtype.txt \
    --ga-fx-int 1000 \                         # the reverb port answers 1 ms after F804 (a fixed time, not the frame rule)
    --ga-lcd-byte 400 \                         # the LCD send takes 23 us + 400 us per byte
    --mark L:243D --mark-log passes.txt --watch F804:w --watch-log words.txt --fx-log fx.txt --lcd-log lcd.txt
build/d550emu $R --seconds 8 --ga-fx-resend 300          # the 300th reverb word is refused (bit 0, dropped: docs/firmware-findings.md B8)
build/d550emu $R --seconds 12 --keys fw/cov/fxrev.keys --ga-fx-resend 4-259                     # "Reverb Error !!"
build/d550emu $R --seconds 12 --keys fw/cov/fxcho.keys --chorus-busy 1-256                      # "Chorus Error !!"
build/d550emu $R --seconds 60 --nv-log nv.txt --an 1=0x90 --an 2=0x20   # tone RAM writes; the two batteries' inputs
build/d550emu $R --seconds 30 --keys K --nvram-in ram.bin --nvram-out ram2.bin \   # a tone RAM image that is only read; the image at exit
    --card card.bin --card-out card2.bin \     # a memory card (32768 bytes, banks 2 / 3; C3:BFFF = the status byte); its image at exit
    --card-protect \                           # C3:BFFF bit 0 = 0, writes to the card dropped ("Card Memory Protected")
    --card-drop 1-448 --nv-drop 100-547        # stores number A-B to the card / to the tone RAM do not take ("Verify Error")
build/d550emu $R --seconds 30 --keys K --card-status 0xFD   # the byte read at C3:BFFF: bit 1 clear = "Card Not Ready"
```
A time that decides a statement is taken in the cycle mode, the emulator's default (within 1 % of the
instrument on main code; the fast mode, `--fast`, is 5 % short; `--cycle` above names the default). The emulator
refuses `--ga-fx-busy` (a timed status) with the reason: the status bits are held until F9BF is read.

## Gate array and LA32 bench lists (`model/tools/gabench.py`, `fw/remon/prog/gaseq.asm`)
Tests of the gate array IC28 and the LA32's CPU side, run through the monitor as lists of bus accesses, tried out in the
emulator first; on the bench either without the scope (`run --noscope`: the list and its log only) or with the scope's
pods on a probe layout. The logs of the round without the scope are the capture set `2026-11-29/ga-sw`; the scope path
(`run` with the scope, `ident`, `decode`) has not been run on an instrument.
- `fw/remon/prog/gaseq.asm` (`make build/remon/gaseq.bin`): a routine for the monitor's `call` that runs a list of
  bus accesses and nothing else (write, read to a log, wait, samples of P2, the request flags EXIF1 / EXIF0, two
  writes at once, a write with a read of F007 behind it). The monitor's `poke` does the firmware's handshake by
  itself and cannot test it. List at C100, log at D100.
- `gabench.py list | show TEST`: the 29 lists (G… gate array, L… LCD, A… LA32, C2 chorus). The builder **refuses**
  every address from FE00 on (no SFR: no port, no mode register, WDM, STBC), the banked window, ROM, the routine
  and the stack. P0.3 is switched only by test G8 (monitor commands, not a list), with `chsetup.sh`'s own two monitor
  writes.
- `gabench.py emu TEST [--ga fx-int=US] [--ga lcd-byte=US] [--ga fx-resend=N[-M]] [--ga chorus-busy=N[-M]]`: the list in
  `build/d550emu` with the monitor image, cycle mode: the device accesses with their times, the log decoded. The
  `--ga` options are the emulator's own (`--ga-fx-int` …, section above). `gabench.py emuall`: all lists, one line
  each. `gabench.py circuits`: the stock firmware's power-on program and reverb type change under each candidate
  circuit of the serial port (1.5 min).
- `gabench.py layout G|L|A`: the wiring tables. `gabench.py check`: the self-test without bench or emulator: the
  refusals, the routine's listing (no 09 82 / 09 83, no CALLT, no port operand), the word format against three
  words of `firmware.md`, the decoder (SCK / SXD order and edge, INT2, BUSY, ERCL, the frame phase) on synthetic
  records of a gate array built as each of three circuits, the identity check on a right record and on three wrong
  wirings, the write-against-the-frame analysis on planted deadlines, the LA32 set-ups of the toggle tests in
  `build/la32sim`.
- **`make check-gabench`** = `check` + `emuall` + `benchcmp` (`benchcmp` holds the 32 bench logs of the capture set
  against the emulator; `emuhost` is a command, not in the target). Needs a factory patch bank for the patch whose words
  the lists send back (`build/chbench/chord_fx.txt`, the file `chsetup.sh` replays) and the capture set for the bench
  logs; about 2 min.
- Without the instrument: `gabench.py run TEST --noscope --emu-host bare|chsetup` sends the bench's monitor commands
  to `remon.py --emu --emu-session FILE` (cycle mode) instead of the bench host; `chsetup` queues `chsetup.sh`'s monitor
  commands in front (about 1 min of emulation per command). `gabench.py emuhost [TEST]`: every test of the round that
  way, its log equal to `emu()`'s byte for byte.
  `gabench.py g5 [--ta US] [-o DIR]`: G5a - c with the audio interface's recording and the level decision; `--emu-host
  chsetup` on the emulator's WAV, `--wav FILE` again on a stored one. `gaseq.asm` op `0A` (`Seq.ws`): a write, then
  P2 samples at once (3.8 µs behind it; a run behind the dispatch starts 20 µs late). One sample = 6.2 µs.
- On the bench: `gabench.py ident G|L|A`, `gabench.py run TEST [--ta US] [--tl US] [--scale S] [-o DIR]`,
  `gabench.py decode FILE.npz`. A record whose pods sample coarser than the test needs is refused (an analog
  channel left on).
- `vhdl78312/fw/remon/remon.py`: `Emulator.call_time` = how long a called routine may run in the emulator's schedule (the
  default stays 50 ms); `--emu-session FILE` / `--emu-queue` / `--emu-call-time S` for a session of command lines
  (`make check-remon` tests it); `Emulator.sched` = the emulated second each request went in.

## LA32 bench through the monitor (`model/tools/la32/`)
Single partials written straight into the LA32 over the monitor, their output words captured on the DR bus and reproduced bit for
bit by the model on its own (`docs/la32_registers.md`, "DR bus words and the bench through the monitor").
- `make build/la32sim`: the LA32 model driven by a command script (`w OFF VAL`, `run N`, `out N`, `slots N P…`, `ring N P`,
  `ram F I V`, `get`, `phasefit` = exact search over a state word, e.g. the phase, against captured values).
- `la32bench.py`: register writes over MIDI (`write([(offset, value)])`, control registers as words at 1C0 / 1C2), segmented
  capture of 500 consecutive frames (`Scope().capture('lo' | 'hi', name)`), monitor reload through `chsetup.sh` on a hang.
- `sweep.py run|check CASES` (synth sweep), `sweep2.py run|check CASES` (ring, pairs, pan, PCM, ramps, smoothing), `pairprobe.py
  1C0 1C1…` (which slots follow partial 16's reset), `slew.py run|check NAME ENTRY V1 V0` (smoothing slew: the loaded routine
  `fw/remon/prog/la32tog.asm` toggles a file-5 target, one switch per capture is fitted). Captures and results: the capture
  set `2026-11-15/la32`. `ringframe.py`: the one odd ring frame (r_ss2 466) against the same operands elsewhere.
  la32sim's `phasefit` lists at most `maxhits` candidates (default 50; `exp.phasefit(maxhits=0)` for all). `sweep*.py check`
  rewrites `sweep*.json` in that directory.
- Needs the bench state of `chsetup.sh`, probes as for `rvprobe.py` (pods = DR8–DR23, sync on CH2).

## Custom reverb programs (`model/tools/ramprog/`)
Build a bank with test programs in the RAM reverb types 17–32 (`mkbank.py`), load it with the handshake protocol (`host_hs.py` on the
host; the D-550 must be in bulk-load mode on the panel), then capture and analyse with `rx.py` (`RAMPROG_DIR` = working directory).
Details and results: `docs/mb87126.md`, "Custom programs in RAM". Restore the factory set by loading the factory patch bank (your own copy) the same way.
`round5.py` builds the round 5 bank (single coefficients zeroed), `an5.py` analyses it (role scan); `rx.activity_round(prefix)` captures the
DRAM activity of every RAM type with the scope on IC1.

## Playing MIDI files through the emulator
`model/tools/smf.py` reads Standard MIDI Files (format 0/1, tempo map) without extra packages. The D-550 is monotimbral, so one part
is played at a time: `smf.py info FILE.mid` lists the channels and GM programs; `smf.py script FILE.mid -o s.txt --channels 1
--patch P.syx --start 10 --length 245` writes an emulator `--midi-in` script (events remapped to channel 1; notes, mod wheel, volume,
expression, hold, aftertouch and pitch bend; program changes dropped; the notes start at `--offset`, default 3 s). Patch:
`d50syx.py temp BANK.syx N -o P.syx`. Render: `build/d550emu --irom … --eprom … --seconds T --midi-in s.txt --wav out.wav`
(about 3× real time per core). Several parts: render each with its own patch for the same length, cut the first 3 s, mix
them with gains of your choice, normalise and encode (FLAC with ffmpeg, say). Render into `build/`: a part of four minutes
writes about 32 MB.

## The bench of the real instrument
The tools of this section drive a real D-550's bench. They were written for one bench and name its devices as their
defaults; each takes the reader's own through an option or an environment variable. Where a tree does not hold one of
them, this section says what it does, so the same can be built for another bench.

**What the bench is.** The instrument with its program EPROM (IC22) socketed and an EPROM emulator in the socket (it loads
the monitor `fw/remon` or a firmware image and holds the CPU in reset while it loads); a scope with 16 logic channels
(an Agilent / Keysight MSO-X 3000 series, plain SCPI over USBTMC); an audio interface with at least two line inputs for
the instrument's outputs and a MIDI port to the instrument's MIDI IN and from its MIDI OUT (the monitor is reached over
MIDI); and one host computer that all of them hang on (a small Linux machine with `python3-serial` and `python3-numpy`).
The tools run in the repository on another machine and reach the host over ssh; the host is the environment variable
`BENCH_HOST` (`user@host`). The defaults are the devices' usual Linux names: the scope `/dev/usbtmc0`, the EPROM
emulator `/dev/ttyUSB0`, the audio capture `hw:1,0` (four inputs, S32_LE; the instrument on inputs 1 + 2) and its raw
MIDI port `/dev/snd/midiC1D0`.

### The bench host (`vhdl78312/model/tools/benchhost.py`)
Every bench tool takes the host and the device names from it.
```sh
python3 vhdl78312/model/tools/benchhost.py check          # copy the tools to the host, then test every link (run this first)
python3 vhdl78312/model/tools/benchhost.py sync           # copy the tools only (after changing remon.py, itest.py, hwcap.py, mso.py …)
python3 vhdl78312/model/tools/benchhost.py eprom IMAGE    # load a 27512 image through the EPROM emulator (holds the CPU in reset)
python3 vhdl78312/model/tools/benchhost.py ssh CMD        # a command on the host
```
`check` tests the packages, the scope's identity, the EPROM emulator's port, the MIDI port, the audio device and that no
sound server holds the audio device. `sync` puts the tools into the folder `bench/` (BENCH_DIR) of the host user's home (the monitor's
`remon.py` into the home and `itest/`). The tool also drives a GPIO of the host as a stimulus on a CPU pin through a
transistor (`nmi`, `pin`: its docstring has the wiring).

The EPROM emulator's own loader script (`eprom-emu.py`, from the emulator's maker mygeekyhobby.com, version 2.0rc3,
unchanged; needs pyserial) runs on the host, where the emulator's serial port is; the bench host's `eprom IMAGE` copies
the image there and loads it (`vhdl78312/fw/remon/README.md`).

### Scope / logic analyser (`model/tools/mso.py`)
Plain SCPI to an MSO-X 3000. `MSO()` reaches the bench host's scope through a relay (the command `relay`, run on the
host over ssh); `MSO('/dev/usbtmc0')` and the option `--dev` open a device of this machine, which needs read/write
permission, e.g. a udev rule `SUBSYSTEM=="usbmisc", KERNEL=="usbtmc*", MODE="0666"`. Commands: `idn` / `err`: identity,
error queue; `setup` configures the 16 logic channels (TTL) and triggers on the rising 32 kHz sample sync on an analog
channel (`MSO_TRIG`, default 2), 20 µs/div; `slots` decodes the chorus delay RAM bus per sample frame (`docs/mb87137.md`,
"Delay memory bus"); `reverb` the reverb DRAM: memory op and cell per program step (`docs/mb87126.md`, "Step program on
the DRAM bus"); `activity` the per-step signal activity (share of negative values) while a loud chord plays; `lines`
the toggle count per channel and the identical-line check. The docstring has the probe layouts.

Download an analog channel on the machine the scope is attached to: through a virtual machine's USB redirection the
download hung the scope's link. With an analog channel on, the pods sample slower than the analog channel (80 ns
against 10 ns at 1 ms / div): choose the time base for the pods. The scope's rule, found by test, not from its manual:
pods alone 500 000 points per record; with an analog channel on, 1 000 000 analog points and 125 000 pod points (an
eighth of the analog rate) over the ten divisions; a single acquisition waits for a real trigger also in auto sweep
(`:TRIGger:FORCe`). The CPU bus with the high address bits and analog ALE (probe set w17) is described in the CPU
repository's `vhdl78312/fw/itest/README.md`, "Probe set w17 and the pin tool".

### Hardware vs. emulator capture (`model/tools/hwcap.py`)
Plays the same MIDI test on the real D-550 and on `build/d550emu`, records both and compares them (`run`; `hw`, `emu`
and `compare` do one part each). It uses the audio and MIDI devices of the machine it runs on (`--audio`, `--midi`,
`--rate`, default 96 kHz): run `hw` on the machine the interface is attached to, `emu` and `compare` where the
emulator is built. The instrument's volume and the interface's gain stay fixed for a whole series; for the results
below the gain was set so a 6-note chord at velocity 127 (patch 1-1) peaked around −11 dBFS, with an idle noise floor
of about −87 dBFS.

```sh
python3 model/tools/d50syx.py temp BANK.syx 0 --dry -o p11dry.syx   # patch 1-1 of your factory bank, no chorus/reverb
printf '0.5 90 3C 64\n3.0 80 3C 00\n' > c4.txt
python3 model/tools/hwcap.py run --patch p11dry.syx c4.txt --tail 3 -o run1
```
- The patch goes to the temp area and is **read back with RQ1** and compared before recording.
- `run1/` holds `hw.wav`, `emu.wav` (cut to the note script's time 0), `emu.la32` and `envelope.svg`.
- Both recordings are aligned on their first sustained onset, because MIDI and USB latency are unknown.
- The report gives the level offset, the stereo balance, the envelope (10 ms RMS, every 100 ms) and the
  strongest spectral peaks.

Timing: the capture reads the audio stream directly and counts frames, so time 0 in both WAVs is time 0
of the note script, to within about 10 ms. The hardware sound starts 60–110 ms after the MIDI event is
sent. The comparison then aligns on the onsets.

Results (details in `docs/la32_registers.md`, "Routing and mixing"):
- **Envelope and pitch:** they match. Envelopes agree within about 0.1–1 dB, and spectral peak
  frequencies within 0.1 %.
- **Level:** once the emulator mixes the four partials with the reverb chip's coefficients (tone balance ×
  partial balance, total volume), the hw−emu offset is constant at −16 ± 0.5 dB for PCM and synth
  partials with flat EQ, and −15 to −17 dB with the behavioural EQ model (`docs/mb87126.md`). For the most
  precise comparisons, use `d50syx.py temp --flat-eq`.
- **Stereo:** the dry hardware output is mono.
- **Tests:** to isolate one partial, set the other partials' TVA level (partial +35) to 0 with
  `d50syx.py temp --set`. Partial mute has no effect.

### Hardware session runner (`model/tools/hwsession.py`)
The open hardware questions of the chorus, reverb and LA32 documents as one resumable job list: it builds every patch
and MIDI script, records each job with the capture tool above (on the instrument, or on the emulator with `--emu`) and skips jobs
whose WAV already exists. Groups (`--group`, single jobs `--job`):
- **check:** capture check (lost audio blocks), run first on every hardware run; the run stops if it fails (`--force`).
- **ref:** dry click references.
- **reverb:** impulse responses of one ROM type per class, the type 1 balance law, and the lower tone.
- **chorus:** interpolation of fractional delays, LFO phase after a patch load, tremolo depth law, lower-tone types.
- **verify:** long held tones (chorus LFO, LA32) that must show no steps with a clean capture.
- **session2:** reverb input with the chorus on, end-to-end check on four factory patches.
```sh
python3 model/tools/hwsession.py --list                       # jobs, groups, estimated time
python3 model/tools/hwsession.py --out OUT --reverb-ram       # read reverb types 17-32 (RQ1, read-only)
python3 model/tools/hwsession.py --out OUT                    # everything, resumable
python3 model/tools/hwsession.py --out OUT --emu              # the same on the emulator
python3 model/tools/hwsession.py --out OUT --check            # capture check only
```
Keep the recordings in a persistent, git-ignored folder, never in a temporary one. Record on the machine the audio
interface is attached to: through a virtual machine's USB redirection the recordings lost blocks of about 60 ms
(`docs/mb87137.md`, "Capture artifacts"), and the capture check finds them. On the bench host (it runs no sound server; a
host with PulseAudio needs `pasuspender --` in front of the command):
```sh
python3 vhdl78312/model/tools/benchhost.py sync
python3 vhdl78312/model/tools/benchhost.py ssh 'cd d50 && python3 model/tools/hwsession.py --out rec/SET'
scp -r "$BENCH_HOST":bench/rec/SET/hw OUT/
```

### Firmware bench (`model/tools/fwbench.py`, `vhdl78312/model/tools/adbench.py`)
A finding seen in the emulator, held against the instrument with its own EPROM image: the firmware bench plays one MIDI
script to the instrument and the same to the emulator and gives the same files for both.
```sh
python3 vhdl78312/model/tools/benchhost.py eprom EPROM.bin                          # your EPROM image: the firmware instead of the monitor
python3 model/tools/fwbench.py play SCRIPT.txt -o OUT/name_1 --audio      # on the instrument
python3 model/tools/fwbench.py emu  SCRIPT.txt -o OUT/name_emu --audio    # in build/d550emu, cycle mode
python3 model/tools/fwbench.py lines OUT.wav 2.5 9.5 0.5 240 310 370 460  # spectral line per band and window
python3 model/tools/fwbench.py starts OUT.wav     # the pitch each note begins with
python3 model/tools/fwbench.py notes OUT.wav      # onset, length, attack, level per note
python3 model/tools/fwbench.py watch arm          # the scope waits for an edge on NMI; `watch state` afterwards
```
- A script is the emulator's `--midi-in` format (`fw/cov/*.txt` play as they are, except lines with `+tm1:`). `play`
  logs every chunk the instrument sends with the time it was read (the interface delivers three bytes per
  millisecond, so times are good to 1 ms) and records inputs 1 + 2 with `--audio`; `emu` gives the same files from
  `build/d550emu --cycle` (the emulator's default; `emu --fast` passes `--fast`), a received byte's
  time being the write of TXB. `emu --binary PATH` renders with another emulator binary (a scratch build with a
  planted constant, say); `OUT.json` names the binary in `binary`. `devices` lists the host's capture
  devices, MIDI ports and serial adapters; `--host`, `--midi-dev`, `--audio-dev` choose others (`--host local`: the
  devices hang on this machine). The tool's docstring has the rest (`--ab`, `--dbg`, `--takes`).
- **The interface sends a status byte with every channel message, one byte every 353 µs**: where a script's rate
  matters, give the emulator the same bytes with `emu --usb`.
- `adbench.py all -o FILE` (monitor loaded): every A/D input with FR = 1 and FR = 0, as the firmware's
  `battery_low` reads it and conversion by conversion (`vhdl78312/fw/remon/prog/adconv.asm`, `make build/remon/adconv.bin`).
  `adbench.py --emu fw 13` runs the routine in the emulator with the monitor image (the inputs' values from
  `SYS_EMU_ARGS`: `--adcr V` for all four, `--an N=V` per input); the emulator's converter runs as ADM says and sets
  ADF (`docs/firmware.md`, "Emulator"), so `seq` runs there too.
