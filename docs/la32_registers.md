<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# LA32 (MB87136A) register interface as used by the D-550 firmware

Sources: the D-550 bench through the monitor (measured 2026-11-15, sections "DR bus words and the bench through the monitor" and
"Structure (for the VHDL)": the model is bit-exact against the chip's output words), Nuked-MT32 `la32.cpp` (die-derived
behaviour, adapted in `model/emu/la32/`) and register write
logs from the D-550 v1.02 firmware running in `build/d550emu`. Decoder: `model/tools/la32log.py`.

## Bus interface
- **CPU addresses:** 0xE000–0xE7FF. LA32 offset = `(A & 0x3F) | ((A >> 8) & 7) << 6`, which gives 9 bits (0x000–0x1FF).
- **Register files:** offsets 0x000–0x17F are 6 files × 32 partials × 16 bits, at offset = file·64 + partial·2 + byte.
  - The firmware writes the **low byte (even) first**, then the high byte (odd). The **high-byte write commits** the word. Each pair is wrapped in DI/EI.
- **Control registers:** offsets 0x1C0–0x1C3 (CPU E700–E703). Init: `1C2=00 1C3=00`, `1C2=00 1C1=E1 1C0=55 1C3=60`, then
  `1C0=55 1C1=C1`. **The firmware rewrites 1C0 / 1C1 at every patch change**,
  from the structures of the two tones (emulator, factory patch 0 with the structures set):

  | Upper / lower structure | 1C0 / 1C1 | Partial pairs (reset coupling) |
  |---|---|---|
  | both without ring (1, 3, 6) | 55 / E1 | slot v + 8 follows slot v (the firmware allocates partials v, v + 8) |
  | both with ring (2, 4, 5, 7) | 55 / C1 | slot v + 1 follows slot v (allocation v, v + 1) |
  | one with, one without | 75 / F1 | groups 0–1 and 2–3 differ |

  - 1C0 has 2 bits per 8-slot group (Nuked w50 / w49), 1C1 bits 5–4 select the pairing scheme, bits 3–2 a variant (Nuked
    `w47`): Nuked's decode was confirmed on the bench (`model/tools/la32/pairprobe.py`: E1 → slot 24 follows 16, C1 → slot 17
    follows 16, D1 / F1 → neither of 17, 18, 20, 24, 25 with 1C0 = 55). "Follows" = takes its reset hold from the leader's
    PITCH = Fxxx and ignores its own (next section).
  - 1C1 bit 6 selects the high-precision PCM decode (Nuked); 1C1 bits 4/5 also enter the output sign pattern.
  - 1C3 bits 4–7 are the file-2 ramp's level while a partial is held in reset (checked: 1C3 = F0 starts a level ramp from F0).
- **Reads (any offset below 0x1C0):** return the interrupt status. Any register write clears the pending interrupt.
- **Interrupt line:** active low. It goes to µPD78312 INTE0 (EXIF0, handler mask-ROM 0x0BAA) and is also readable on **P2.1** (the handler returns at once if P2.1 is high).

### Interrupt status byte
| Value | Meaning |
|---|---|
| `0x80 \| p \| (r << 5)` | ramp of partial p reached its target; r = 0 file-0 ramp ("TVA"), 1 file-2 ramp ("TVF"). **On the chip bit 6 is set as well:** a file-0 arrival of partial 16 reads **D0H** (the model 90H) [D: A1–A4, nine reads] (the capture set `2026-11-29/ga-sw`) |
| `(p + 1) & 31`, bit 5 = which segment | PCM partial p reached the end of its wave (one-shot); on the chip **51H** for partial 16 (the model 11H): bit 6 set here too [D: A4a] |
| no report pending | **not the last report's byte:** 6FH, 5DH, 60H, 62H in four reads (bit 7 = 0, bit 6 = 1, bits 5–0 changing) [D: A1, A4a, A4b]; the model keeps the last report. The firmware reads E000 only while /INT is low (the handler returns at once on P2.1 high) |

**Bit 6 does not reach the firmware:** `la32_int` tests bit 7 (L:0BBB), masks the byte with 3FH and then 1FH (L:0BBE, L:0BC2)
and tests bit 5 only (L:0BCA). Whether bit 6 is a constant 1 or means something (a file-2 arrival was not in the round) is not
decided [O]; the clone takes the simplest reading the firmware cannot tell from: bit 6 = 1 as measured.

Only one interrupt is pending at a time. The firmware reads the status, then writes the next envelope segment, which acknowledges it.

**From the handler's code and the model; the three statements measured on the bench 2026-11-29
through the monitor (`gabench.py` A1–A4, the LA32's /INT on P2.1 sampled every 6.2 µs; all other
partials on hold):**
- **[D]** *A ramp that has arrived reports until its own word is rewritten.* A1: after a write to partial 31's WAVE word
  /INT rises for two samples and falls again (EXIF0 set again), E000 the same report; behind the hold word `0000` for
  the ramp that reported /INT stays high (60 samples). The arrival itself came 175 samples (1.09 ms) after the word
  (the model 174); A2's rewritten ramp 134 samples after the second word (the model 125–136 by history).
- **[D]** *A ramp on the wrong side of its target arrives at once.* A3: "down" towards a higher target reported 5
  samples (35 µs) after the word, "up" towards a lower one 3 samples (22 µs): within about a frame. Details of the
  model's statement: In the model (`la32.cpp`, the ramp block) the arrival test
  is made in every frame: an arrived ramp raises the status again in each frame in which no other interrupt is pending, until its
  word has speed 0 (hold) or a target it has not reached. A write to another register only drops the pending request. The handler
  (mask ROM 0BAA) is written for exactly this: every path ends in a word for the ramp that reported (the next segment, or `0000`
  hold), and it returns at once if it finds P2.1 high at entry.
- *A ramp on the wrong side of its target arrives at once.* "Up" with the level at or above the target, or "down" passing below
  zero or below the target, snaps to the target in the next frame and interrupts. The firmware uses this on purpose: an envelope
  time of 0 is written as low byte `FF` (down, speed 127) towards a higher target (0A75, 1A03), and the end of a PCM wave is
  answered with `007F` (up to 0).
- **[D]** *The end of a PCM wave* (A4a / A4b: reported 1.96 ms after the release with b15 = 0, 51H; none in 12.4 ms with
  b15 = 1, as the model) is reported while the phase is beyond the length that CTRL b15–12 name **and b15 is 0**; b15 = 1 switches
  the test off (the wave loops), b11 likewise for the second code. The handler answers an end with `007F` to file 0, the CTRL
  word with b15 set (written twice), then `0000` to file 0. Bit 5 of the status says which of the two tests fired; the handler
  ignores it.
- Bench items that would turn these three into [D]: a ramp word changed mid-way and a wrong-direction word with the status read
  through the monitor (E000); a one-shot wave with and without b15.

## Register files
| File | Offsets | Name | Format (16 bit) |
|---|---|---|---|
| 0 | 000–03F | **ramp 0** ("TVA" in the log decoder) | hi = target level (0–255); lo bit 7 = direction (1 = down), lo bits 0–6 = speed (0 = hold). A 26-bit accumulator (level = bits 18–25) moves by calc_pow(lo << 9) per frame, linear in the log domain; on arrival it snaps to the target and interrupts. **Synth partial: the filter cutoff. PCM partial: the level.** |
| 1 | 040–07F | **WAVE** | PCM partial: hi = start address, lo = loop start, both in 4 KiB units, bit 7 = LA32 A19 (0x40 → 0x40000; PCM ROM at 0x40000–0xBFFFF). Synth partial: lo = pulse width; **hi = cutoff base**: hi × 64 is added to the file-0 ramp's level × 64 and the smoothed modulation (file 5) into one 14-bit cutoff value, 16 steps of either per octave, a ratio to the partial's own frequency (model `la32.cpp`, t6 + t10; bench cases s_res / s_res2 varied both and are exact). The bench tool's parameter `res` names this byte, but it is not the resonance: the firmware computes it from cutoff, bias and key follow (mask ROM 07B6), and the resonance is in CTRL. |
| 2 | 080–0BF | **ramp 2** ("TVF" in the log decoder) | same format as file 0. **Synth partial: the level** (16 steps per octave of amplitude). PCM partial: the level of the second wave in non-interpolating mode. |
| 3 | 0C0–0FF | **PITCH** | 16-bit log frequency (phase increment = calc_pow(value)), about 4096 per octave. **Top nibble F holds the partial in reset** for as long as it stays (measured on the bench 2026-11-15): output 0, phase 0, ramp levels 0 (file 2: 1C3 & F0), the low 16 bits of each ramp keep accumulating. The next PITCH write releases it; the phase restarts from 0 (checked: release-to-capture frame counts consistent in every case). A following slot (1C0 / 1C1 pairs) ignores its own Fxxx and is held and released with its leader. |
| 4 | 100–13F | **CTRL** | b15–12 wave length code (PCM one-shot / first part), b11–8 second length code (loop); **b15 = 1: the wave loops, no end-of-wave interrupt** (measured on the bench 2026-11-29, A4a / A4b: the same one-shot wave, b14–12 = 1, reports its end with b15 = 0 and not in 12.4 ms with b15 = 1; captured 2026-11-12, m_pcm60 / m_pcm90: CTRL 88C0 / A8C0 held 13 s exact, and with the test left on in a scratch model 1 / 10 and 0 / 10 windows; the firmware sets it from its wave table and after a one-shot wave has ended). **Synth partial: b12–8 = resonance amount** (the firmware writes resonance + 1 = 1–31; bench s_hi / s_hi2: 00 / 01 / 08 / 0F / 1F exact) and b15–13 = index of an 8-entry gain constant of the resonance path (127, 64, 48, 32, 20, 12, 8, 4; Nuked; the firmware writes the top three bits of resonance + 1 there, so index = (resonance + 1) >> 2). **Index 0 = 127** is pinned by the synth sweep (s_open, s_hi2: 126 in its place fails both) and **index 5 = 12** by m_res, a firmware-driven capture taken 2026-11-12 (resonance 20, CTRL B540, 10 / 10 windows; 11 or 13 in its place 0 / 10); indices 1–4, 6, 7 (resonance 3–18, 23–30) never reached the chip in a capture [O] ("Open points"); the waveform is b6. **b7 = PCM** (0 = synth), b6 = mode (PCM: interpolate; synth: **waveform, 1 = sawtooth, 0 = square/pulse**, from partial +6; e.g. `0110` for a square partial), **b5 = ring** (multiply with the output of the slot before it, **from the previous frame**; **on an even slot the slot adds nothing to the accumulators**, its output before the ring stage still feeds the odd slot after it: from Nuked-MT32 5dc6688, not measured by us: upstream's commit gives no reason, the firmware never sets b5 on an even slot (`structure_bits`, L:02E5 = 00 04 02 06 0C 0A 0E: partial 1's ring bit is 0 in every structure) and no capture has it; with the pan decode no other CTRL value silences a slot that must feed a ring partner (pan 7 drops side B, pan 0 side A, never both), so a gate on the ring bit is the simplest circuit for a pair that sounds only as the product), **b4–3 = output channel 0–3**, **b2–0 = pan**. |
| 5 | 140–17F | **SMOOTH** | parameter smoothing per 8-slot group g: the CPU writes three targets, entries 8g + 0, 1, 2 (index bit 2 = 0), and the chip slews its own working copies (8g + 5, 6, 7; Nuked w186–w188) towards them. **Entry 0 = pulse width, entry 1 = cutoff, entry 2 = level modulation** of all slots of the group; unit 256 = one step of the byte, the offsets 8000H / 8000H / FFFFH: on the chip for the ranges named below (the stored captures smooth1 / smooth2). |

**The three targets, from the firmware's code and the model.** The mask ROM
routine 0FF8 (`smooth_write`) computes the three words from the tone parameters WG pulse width (LFO select, LFO depth,
aftertouch range), TVF modulation and TVA modulation, in that order [code]. In the model (`la32.cpp`) w186 is added to
the WAVE low byte × 64 (pulse width), w187 to the WAVE high byte × 64 (cutoff base), w188 to the level; the chip takes
target >> 2 as a 14-bit value, so **256 in a target is one step of the byte** it modulates (cutoff and level: 1/16
octave).
- Pulse width and cutoff: 8000H is neutral (the clamp takes 2000H off target >> 2), the sum byte × 64 + (target >> 2)
  − 2000H is limited to 0 … 3FFFH (`la32.cpp` t4 / t9; this line had 1FFFH).
- Level: FFFFH is neutral, the distance below it is an attenuation; the firmware's resting value is F5FFH (10 steps
  down), from which an LFO takes up to 50 steps more. A ring slot (the odd slot of a ring pair) takes 7FFEH in place
  of w188.
- **Settled by the stored captures (firmware source, "LA32 marks after the stored captures")**: the sweep2
  cases smooth1 (A000 / 6000 / E000) and smooth2 (3000 / C000 / 7FFF), 500 / 500 each word, fitted again with a scratch
  copy of `la32.cpp` whose unit (× 2, × ½) or offset (± 1 step, ± ¼ step) was changed for one entry at a time:
  - *entry 0, pulse width:* every change fails smooth1 on both partials (≤ 62 / 500) and smooth2's square (≤ 159 / 500)
    **[D]**; smooth2's sawtooth at pulse width 0 sits on the clamp at 0 and does not see it.
  - *entry 1, cutoff:* every change fails smooth1's partial 16 (40 / 500) **[D]**, for 6000H, i.e. below neutral.
    smooth2's C000H drives both partials into the clamp at the top (unchanged by any change but the halving): above
    8000H only the clamp is seen, the unit there is the model's (one adder in `la32.cpp`).
    **Above 8000H, bench K1 (captured 2026-12-06, the capture set `2026-12-06/k1`, `make check-la32-k1`) [D]:** the same rule
    through CF60H, the largest word the firmware writes (aftertouch range 7 at full pressure). One SAW partial at cutoff
    base 9DH, resonance 30, C3; entry 1 = 8000H + 0A00H · n up to CF60H and down to 30A0H: the model's resonance centre is
    within 0.02 octave of the chip's in every step where it stands out (A800H-CF60H; one step = 0.0625 octave), the
    fundamental within 0.1 dB where it is above -40 dB, every harmonic above -40 dB within 2.6 dB (the instrument's analog
    output against the LA32's words; the same tilt below C000H). In the adders: t8 = base × 64 + (working copy >> 1 &
    3FFEH) is 15 bits with its carry, t9 = t8 − 2000H limited to 0-3FFFH (C600H: t8 = 58C0H, CF60H: 5B18H, far from the
    limit at 6000H, i.e. E300H for this base); the cutoff seen by the filter is t9 + ramp − 2000H limited to 0-1BFFH (t12:
    the limit of `calc_pow`'s exponent 14 for the multiplier's 7 + 7 bits), reached at D300H for this base, so K1 stays
    short of it; below 6300H t12 is 0 and the part of the sum below 0 lowers the level instead (t31 → t29, 2 × t31 in the
    level's units: 0.75 dB per step on the fundamental, chip and model alike through 3A00H). The departure read first
    from the take above C000H was the measure (one strongest harmonic where the peak spans two), not the model.
  - *entry 2, level:* every change fails all four words (≤ 3 / 500; one 123 / 500) **[D]**; every other sweep case
    holds F236H there, so the offset is in all of them.
  - *the slew:* entry 16 only (9 / 9, "Smoothing slew"); entries 1 and 2 are slewed by the same block of `la32.cpp`;
    on the instrument by MIDI + audio (recorded 2026-12-06, the capture set `2026-12-06/k2`): a square LFO jumps the target in
    one write, entry 2's edges are 8.12-8.25 ms on the chip and in the model, entry 1's slew too (8-8.5 / 4.5-5.5 ms,
    model 9.5-10 / 4-5) **[D]**; not on the bus.
  - *the ring slot's fixed value:* 7FFEH in place of w188 for the odd slot of a ring pair **[D]**: with w188 (the
    target F236H) r_ss and r_sq2 fall to 1 / 500 on the ring word.

### Partial numbering in the D-550 firmware
**partial = group × 8 + voice**: 4 groups × 8 voices = 32 partials.
- Groups 0 and 1 are **upper** partials 1 and 2; groups 2 and 3 are **lower** partials 1 and 2. A Dual-mode note (Fantasia) used partials 0, 8, 16 and 24.
- Each group is an 8-slot block in the LA32's file-5 smoothing logic, which matches one smoothing set per tone partial.
- **Ring structures use adjacent slots**: with a ring structure the firmware allocates partial 2 at v + 1
  (p01 / p17, CTRL `0177` / `0130`) instead of v + 8, and sets 1C1 = C1. The ring slot multiplies with slot v's output of the
  previous frame (bench, next sections).

## What the firmware does
**Background** (from the code; `model/tools/la32who.py --pitch --smooth`):
- PITCH of all 32 partials is rewritten **once per pass of the main loop's voice update** (L:287B), about 113 times per
  second (a pass takes 8.8–9.3 ms; it is not tied to a timer), by `voice_pitch_write` (mask ROM 04F1, the store at 0534),
  even when silent. What moves in it (pitch envelope, vibrato, portamento) is computed in the timer 1 handler every
  10.24 ms and only read by the pass; two passes without a tick between them write the same word.
- SMOOTH entries g·8 + 0, 1, 2 of the four groups (12 words) in the same pass, by `smooth_write` (mask ROM 0FF8).
  Values seen: 8000 (no pulse width / cutoff modulation) and F5FF − attenuation for the level (`F5FF` at rest,
  `EFxx`–`F4xx` with an LFO on the level).
- Nothing else is written while no note sounds. The timer 1 handler writes no LA32 register.
- The earlier wording here, "every 10 ms timer tick and between", was a guess from the log's rhythm.

**Note-on, per partial** (example: patch 1-1 Fantasia, C4, upper partial at p00). The names TVA / TVF are the log decoder's
file names (files 0 / 2); for this synth partial file 0 is the cutoff and file 2 the level ("Register files"):
```
TVA  p00 = 00FF   file 0: ramp to 0, fast (cut any previous sound)                      0FBB
TVF  p00 = 60FF   file 2: ramp to 96, fast: the level a held partial has (1C3 = 60)      0FBB
TVA  p00 = 0000   hold: the interrupt handler's answer to the arrival of file 0          0BAA
TVF  p00 = 0000   hold: its answer to the arrival of file 2                              0BAA
PITCH p00 = FFFF  reset hold (the note start has waited for both arrivals)               0545
CTRL p00 = 0140   synth, sawtooth, out 0, pan 0; resonance + 1 = 1                       0545
WAVE p00 = 9E00   synth: pulse width 0, cutoff base 158                                  0545 (07B6)
TVA  p00 = 0208   file 0, cutoff envelope, segment 1: target 2, up, speed 8              1971
TVF  p00 = DD5B   file 2, level envelope, segment 1: target 221, up, speed 91            09AE
PITCH p00 = 813D  the pitch: releases the partial (and its follower)                     0545
```
The last column is the mask ROM routine that writes the word (`model/tools/la32who.py`; the routines: `docs/firmware.md`,
"A note: start, envelopes, interrupt, release"). The two hold words are the interrupt handler's (0BAA), not the note
start's.
PCM partials (lower Fantasy PCM):
```
CTRL p16 = 18C7  PCM, out 0, pan 7, length codes 1/8
WAVE p16 = 5454  start 0x54000 = loop
CTRL p24 = 88D0  PCM, out 2, pan 0, length codes 8/8
WAVE p24 = B1B1  start 0xB1000 = loop
```
**Envelope progression** is interrupt-driven: each `0x80|p|r<<5` interrupt is answered with the next TVA or TVF segment for that partial. In the example, p00 TVF moves on at +49 ms and TVA at +1.02 s.

**Note-off:** release segments are written (`TVA p00 = 00BD` down to 0 at speed 61, `TVF p00 = 00B0` down at speed 48). Each arrival is answered with `hold, 0`. The busy table CD00[] (one byte per voice, one bit per ramp) is set only by 0FBB, the fast ramp-down before a note start or a patch set-up; the note start (06C0) and the patch set-up wait for it there, not for a release.

## Output routing (important for the audio path)
CTRL b4–3 select one of 4 output accumulators, and the pan field splits each one into side A and side B. Nuked's MT-32 mixer only sums **accumulators 2 and 3**. The D-550 uses outputs 0 and 2, on both sides, one combination per tone partial. The LA32 output (O0–15) goes to the reverb chip's DR bus, and the reverb chip mixes the four partial signals with the balance and volume coefficients (next section). The emulator's dry mix (`dry_mix` in `model/emu/d550.cpp`) does the same.

### Routing and mixing on the D-550 (measured on the instrument: patches sent and notes played over MIDI, the audio recorded)
- **Fixed CTRL routing.** In every patch tested, the firmware routes partial 1 of a tone to output 0 and
  partial 2 to output 2. The pan field is **only 0 or 7**, an A/B side select (pan 7 → accumulator A =
  `outch`, pan 0 → B = `outch|4`).
  - Upper partial 1 = out0-B, upper partial 2 = out2-A.
  - Lower partial 1 = out0-A, lower partial 2 = out2-B.
  - Example (Fantasia): p00 `0140`, p08 `0157`, p16 `18C7`, p24 `88D0`.
- **The reverb chip (MB87126) does the mix.** Tone balance, partial balance and total volume are **not**
  applied in the LA32: changing them leaves every LA32 write unchanged. The firmware writes them as
  coefficients to the reverb chip, as the low 11 bits of the second data word of a register (F800 port):

  | Register | Coefficient | Range |
  |---|---|---|
  | `70` | upper partial 1 | 0–647; 508 each at balance 50/50 |
  | `50` | upper partial 2 | same |
  | `30` | lower partial 1 | same |
  | `10` | lower partial 2 | same |
  | `01` (also `39`, `41`) | total volume | 0–2024, linear (≈ 20.24 per step) |

  - Each partial coefficient is tone balance × partial balance. Tone balance 100 makes upper = 647 and
    lower = 0; tone balance 75 makes 647 / 254.
  - The register→partial assignment was chosen by comparing against hardware: the other assignment is
    clearly worse for patches with partial balance ≠ 50.
  - The top bits of the data word are flags, still unknown.
- **The dry output is mono.** With chorus and reverb balance 0, the D-550's L and R are identical
  (correlation 0.998). The emulator's `--wav` writes this dry mix plus the chorus model (`--no-chorus`: dry only, mono).
  `--raw-mix` gives the old Nuked-style A/B stereo, without coefficients.
- **Match after mixing:** for tones whose EQ is flat (low and high EQ gain 0), the hardware−emulator
  level offset is −15.6 to −16.5 dB in every capture. With the EQ model it is −14.8 to −17.0 dB for patches
  with EQ as well. That covers PCM partials and synth partials (saw
  and square, C2 to C4, any cutoff or resonance), with envelope differences typically 0.1–1 dB. The
  per-harmonic difference is flat within about ±1 dB from 65 Hz to 10 kHz. Above about 12 kHz the hardware
  rolls off (DAC and analog output stage).
- **Per-tone EQ** (tone common Low/High EQ) is also applied by the reverb chip. It is modelled behaviourally
  from the ROM coefficient tables and hardware measurements; see `docs/mb87126.md`. A +5 dB low shelf (Fantasia
  upper tone) explained the earlier "synth partials 1.8 dB too loud".
- **Partial mute** (tone common +46) has no effect on the LA32 writes or the sound in play mode.
  A partial's level can be lowered with its TVA level (partial +35), but level 0 does not fully
  silence it. For a synth partial, the level shows up in the file-2 ramp; for a PCM partial, in file 0.

## Reproduce
```sh
python3 model/tools/d50syx.py temp PATCHES.syx 0 -o p11.syx      # PATCHES.syx: a D-50 factory patch bank, your own copy
printf '10.0 @p11.syx 50\n13.0 90 3C 64\n15.0 80 3C 00\n' > one.txt
build/d550emu --irom IROM.bin --eprom EPROM.bin \           # your own dumps of the mask ROM and the EPROM v1.02
  --seconds 20 --midi-in one.txt --la32-log one.la32
python3 model/tools/la32log.py one.la32 --summary --from 13.0 --to 13.02   # which partials
python3 model/tools/la32log.py one.la32 --from 13.0 --to 19 --partial 0    # one partial's sequence
```

## Held-tone phase steps: capture artifact
A held C4 sawtooth (263.73 Hz) recorded in the VM showed 30 "phase steps" in 58 s: pure time shifts, L = R, no pitch change, with a few
recurring sizes (−16.9°, −40.65°, −52.5°, −5.15°). They are **lost audio blocks of the capture** (`docs/mb87137.md`, "Capture
artifacts"): blocks of about 61 ms modulo the 3.792 ms period give exactly these angles (60.85 / 61.10 / 61.22 / 60.72 ms), and the
slowly drifting block length explains why one size dominated for a while. Recorded on the host, the same 60 s held tone has no steps
(phase residual 1.7°). The emulator's constant PITCH writes (0x813C) were right.

## Bit-exact check against the hardware (captured 2026-11-12)
Source: the reverb chip's tone input words in its DRAM (steps 73 upper / 33 lower), DRAM loud layout (bits 5–19 + sign), 2 ms windows
(63 frames), held notes; tools `model/tools/la32chk.py` (emulator `--tone-log`, alignment from key-on) and
`model/tools/ramprog/la32cap.py` (capture, compare); data: the capture set `2026-11-12/la32`. The LA32 restarts a partial's phase at key-on,
so a held tone is a fixed sequence from the note-on and every window is located in it by exact search.
- **Tone input = coefficient × (256 · LA32 sample + 255)**: the 16-bit sample at bit 8, the low byte all ones (the same wiring as the
  chorus return, `docs/mb87126.md`). At idle (sample 0) two partials at coefficient 2032 give 63 + 63 = 126, the idle value seen in
  the DRAM. The emulator applies it (`d550.cpp`).
- **One partial (the others off by the partial-mute bits, coefficients 0): 3780 / 3780 samples exact** — synth sawtooth at two
  pitches (cases `m_hold`, `m_hold_hi`), square at pulse width 60 (`m_sq60`), sawtooth through the TVF at cutoff 55 / resonance 20
  (`m_res`), PCM waves 60 and 90 (structure P-S, `m_pcm60`, `m_pcm90`); up to 13 s after the note-on.
- **Partials at TVA level 0 are not silent:** they leak ±5 LSB (a level ramp at 0 is exactly silent on the bench, so
  the firmware's "level 0" still leaves a small level; see "Open points"). The lower tone's two level-0 partials (patch 1-1's lower partials)
  match exactly in every case (step 33, 10 / 10 windows each). The upper partial 2 of patch 1-1 at level 0 (a synth saw with a TVF
  envelope) does not: the hardware's leak has the emulator's shape but is 1–2 LSB larger (step 73, 0 / 10 windows); switching off its
  pitch/PW/TVF/TVA LFO depths, its pitch envelope and its TVF envelope depth (`nolfo`, `nolfo2`, `nolfo3`) does not change that. Open,
  about −78 dB below full scale.

## Open points
Bench requests: none from these two items (both answered from the stored captures). Still open and needing the bench:
the timing items below.
- **Settled: a one-off of the capture, not the model** (`model/tools/la32/ringframe.py`): the ring frame r_ss2 466
  (−4076 on the bench, −4077 in the model). In that frame the ring slot's multiplier gets its pre-ring output −7834 (the
  square partner-17 plateau, the same value in the exact frames around it) and the partner's output 4263 of the previous
  frame, which its own word pins (pan 7 = 127/128 rounded: outputs 4262 / 4263 / 4264 give the words 4229 / 4230 / 4231; the
  bench has 4230). The true product is −4076.70, so −4077 is what the split 8 × 14 + 7 × 14 product with floor gives, and
  so does a single floored product. **The same operand pair occurs four times** in r_ss2 and its repeat r_sq1 (r_ss2 frames
  223 and 466, r_sq1 130 and 373), and the bench gives −4077 in the other three. So no product rule, rounding or operand
  timing can give frame 466. The word is clean on the bus: 0x7014 for 16 samples (250 ns) at 15.6 ns, all bits stable,
  with no transitional sample. It is a single event on the chip or board. A deterministic model cannot reproduce it, and it
  says nothing about the multiplier. Ring: 997 / 998 words over the two captures, 3999 / 4000 over all ring captures.
- **Settled: a tool fault, the model was right:** the smoothing slew is now 9 / 9 captures exact (next section). The
  late-slew capture 7, and also capture 1 (settled, listed as exact before but 496 / 500 when re-run), fitted 496 / 500 because
  `slew.edge_phases` took its phase candidates from la32sim's `phasefit`, which lists at most 50 hits. The 7 frames around a
  rising edge match thousands of phases, so the "candidates" were the first 50 of the window and missed the true phase. The
  four misses were edges in every other period (the 121.5-frame period puts alternate edges half a frame apart), which a
  wrong sub-frame phase gets wrong while the first edge still fits. Fix: `maxhits` in la32sim (cap documented, 0 = all),
  `exp.phasefit(maxhits=)`, and candidates intersected over all rising edges of the capture (31–33 left). Capture 7 is then
  6000 → A000 543 frames before, 500 / 500; capture 1 settled on A000, 500 / 500 (a full 2^19 phase search agrees: 264257).
  Nothing about the chip's slew changes: step = floor(d / 64) + [d ≥ 0] on the halved difference, ending in the ±1 limit
  cycle in the bits the generator drops, holds from the switch through the end of the slew.
- The upper level-0 partial's 1–2 LSB leak in the captures of 2026-11-12: a level-0 ramp is exactly silent on the bench, so that leak comes from a
  small non-zero level plus the LFO-moved smoothing offset (w188), i.e. from state the replay does not reproduce, not from the
  model's arithmetic.
- Outputs 1 and 3 (CTRL b4–3 = 1 / 3): not in the four LA32 bus slots; whether the LA32 drives them anywhere could not be told
  from the DRAM traffic (the D-550 firmware never uses them).
- Interrupt timing (ramp arrival, PCM end) through the monitor: **measured on the bench 2026-11-29** for the three statements under "Interrupt
  status byte" (now [D]; the status byte has bit 6 set, and E000 with nothing pending is not the last report). Still open:
  the frame step of /INT's edges and of a CPU write (bench items A5 - A7, dropped: at most one frame,
  inaudible; the clone stays bit-exact against the emulator), bit 6's meaning (a file-2 arrival was not read), and
  what the handler's two `DIVUX` delays (and the four of `engine_init`) have to cover: that one cannot be decided from
  outside, the clone runs the same instructions and so has the delays too.
- **Settled: CTRL b15–13 of a synth partial.** All eight gain constants (127, 64, 48, 32, 20, 12, 8, 4) are
  the chip's: 0 and 5 from captures (s_open / s_hi2, m_res), 1–4, 6, 7 on the bench over MIDI with the stock firmware
  (section "Resonance gain on the bench": three takes against the emulator line by line, spread 0.003 dB,
  the neighbour constants fail by 8 – 250 ×). The takes recorded 2026-11-29 could not decide them (section "Resonance
  constants and Doppler Organ against the stored audio takes"). L:043C's reduction of the level (0.375 dB per two
  resonance steps) does not keep the level: the resonance gives back 0.5 – 1.6 dB of 5.6 at R = 30, as the model.
- How chorus and reverb use the LA32 outputs and sides; the reverb program itself (`docs/mb87126.md`).
- **The output sum beyond 16 bits: no wrap (measured on the bench 2026-11-29; audio, stock firmware).** A word
  on the DR bus is the sum of one partial index over all voices; the model's sum is 32 bits wide and reaches 39 871 with
  patch 1-5 at full levels, Whole mode and 16 notes at velocity 127 (the stored captures reach 20.5 k at most). In the
  attack of each of three chords the wrap rendering (`LA32_SUM=wrap`, a test switch of `d550emu`) has peaks of 13.6 ×
  the sustain's RMS and sample-to-sample jumps of 16 – 20 × RMS; the instrument has 6.6 × and 1.5 × at most, as the
  unlimited and the saturating rendering do (4.8 – 7.4 × and 1.0 ×). The audio cannot tell saturation from a wider
  word, but the bus has 16 bits: **the VHDL saturates the output word at ±32767 / −32768** (`LA32_SUM=sat`; the
  emulator's default; `LA32_SUM=wide` gives the model's unlimited sum). Whether
  the chip limits the running sum or only the word that leaves is not known ([O], no effect below 2 × full scale).
- **Mixed pairing 75 / F1 and PCM as the ring partner (measured the same day):** ten factory patches with structures 2 – 7 in
  one or both tones, dry, flat EQ, three notes each, instrument against emulator: the level offset is −6.9 dB ± 0.3
  in all (as on two plain patches), the eight strongest lines agree within 2.5 dB, the ring side lines of 6-8 "Picked
  Guitar Duo" (structure 4) within 1 dB. PN-D50-05 4-2 "Doppler Organ" (structure 4 in both tones)
  differs by 7 – 9 dB in four strong bands on two of its three notes (takes `h42_*`). **Explained: not the
  LA32 but the emulator's fast CPU timing (`--fast`)** (the two tones sound the same lines, and their phase is set by the time
  between their note starts; with `d550emu --cycle` every strong line agrees within about 1 dB, section "Resonance
  constants and Doppler Organ against the stored audio takes" below). An interpolating
  PCM slot with the ring bit is never written by the firmware (every PCM ring slot of the six banks has CTRL b6 = 0).
  Data: the capture set `2026-11-29/final` (patches, scripts, takes, and the analysis scripts kept with them, of which `an3.py` is used below).

## Resonance constants and Doppler Organ against the stored audio takes
Stored data only: the takes recorded 2026-11-29 in
the capture set `2026-11-29/final` (`X.syx` patch, `X.txt` note script, `X_hw.wav`, `X.emu.txt` emulator script),
the comparison of `an3.py` (level offset, level-normalised bands, strongest lines) and per-line versions of it. Renders:
`build/d550emu --irom … --eprom … --seconds 19 --midi-in X.emu.txt --wav X_emu.wav` (this reproduces the session's
numbers: `h87` level hw − emu −6.9 / −6.8 / −6.7 dB as before); `t1`, `t2a`, `t2a_ctl` have no stored emulator
script and were rendered from `X.txt` (patch as `@X.syx 50` at 8.5 s, notes + 8 s; the same form gives a render
identical to `h87.emu.txt`'s). Planted constants: a scratch copy of `la32.cpp` whose table `la32_resrom` an
environment variable replaces (not committed; the model is unchanged).
**Modes:** "default" in this section is the emulator's default when the analysis was made: `--fast` with partial 2 in
the same frame (`--partial2-same-frame`, an option since removed) and `LA32_SUM=wide`; "`--cycle`" is the same with
`--cycle`. Rendered again with both of those and with today's defaults (renders `build/bundle/an/{old,oldcyc,new}`
of the bundle's branch, `an3.py h42 h85 h87`): the old modes give this section's numbers again; today's default gives
`h42`'s `--cycle` numbers exactly (level hw − emu −6.9 / −6.8 / −6.6, band rms 3.7 / 4.1 / 5.3) and moves `h85` / `h87`
by at most 0.2 dB (`h85` note 0: max |d| 5.5 → 5.3 dB, level −6.9 → −6.8; `h87` note 1: max |d| 10.9 → 11.0); partial 2
one frame late is what moves them.

**Step 1, what the takes cover.** Partials with CTRL b15–13 ≠ 0 in the emulator's LA32 log of each take (`--la32-log`,
CTRL = file 4; low byte at the even offset), against the formula (resonance + 1) >> 2: every one agrees. Share =
the partial's DR-bus word in the mix against both tones' sum (tone log `--tone-log`, mix weights fitted per tone),
for the takes' notes C3 / C4 / C5 (velocity 100, 0.3 – 1.8 s after the onset).

| Take | Patch | Partial | Resonance → CTRL | b15–13 | Share of the mix |
|---|---|---|---|---|---|
| `f13` | Jazz Guitar Duo | upper 2 (structure 2, ring) | 9 → 4A37 | 2 | −58 / −41 / −26 dB |
| `h65` | Ballad Piano | upper 2 (structure 2, ring) | 30 → FF37 | 7 | −32 / −34 / −34 dB |
| `h78` | STAR-TREK Voices | lower 1 (structure 5) | 30 → FF07 | 7 | −28 / −28 / −28 dB |
| `h85` | Husky Voices | upper 1 (structure 5) | 30 → FF00 | 7 | **−1.5 / −1.3 / −1.3 dB** |
| `h87` | Voyageur | lower 2 (structure 2) | 19 → B430 | 5 | −28 / −29 / −29 dB |
| `t2a`, `t2a_ctl` | Jazz Guitar Duo, lower tone made structure 1 (two square partials, cutoff 60, resonance 30), EQ not flat; 12 hits of C4 | lower 1, lower 2 | 30 → FF07, FF10 | 7 | **−6.8, −5.3 dB** (the upper tone's words are 0 in the render) |
| `t2a`, `t2a_ctl` | same | upper 2 (ring) | 9 → 4A37 / 4A17 | 2 | word 0 |

Every other synth partial of the takes (`b11`, `b55`, `f48`, `f68`, `h42`, `h44`, `t1` and the rest of the above) has
resonance 0 or 1: index 0. The resonance of PCM partials (`f13` lower 1: 30, `g81` lower 1: 20, `h65` lower 2: 9) does
not reach CTRL (the firmware takes L:04D4 only for synth partials; their b15–12 are the wave length code). **Covered:
indices 0, 2, 5, 7. Not covered: 1, 3, 4, 6.**

**Step 2, planted constants** (render with one table entry changed against the original render, and both against the
take; "diff" = level of the difference signal against the render, "level" = change of the render's level):

| Take, index | Planted | Effect on the render | Against the take |
|---|---|---|---|
| `f13`, 2 (48) | 64, 32 | diff ≤ −68 dB | nothing to see |
| `t2a`, 2 (48) | 64, 32 | identical render | nothing to see |
| `h87`, 5 (12) | 20, 8 | diff ≤ −72 dB | nothing to see (index 5 is [D] from m_res, see "Register files": the audio takes would not have found it) |
| `h65`, 7 (4) | 8, 2 | diff −43 … −85 dB | nothing to see |
| `h78`, 7 (4) | 8, 2 | diff −43 … −48 dB | nothing to see |
| `h85`, 7 (4), `--cycle` | 8 / 2 / 16 | level −0.46 / +0.38 / −0.92 dB (mean of 3 notes), lines up to 5.5 dB | level hw − render −6.94 (original) / −6.48 / −7.32 / −6.02 dB against the takes' −6.9 ± 0.3; line residual rms (14 / 13 / 15 lines within 30 dB) 0.67 / 1.16 / 2.14 dB original, 0.82 / 1.04 / 2.77 (8), 0.70 / 1.36 / 1.94 (2), 1.32 / 1.10 / 3.97 (16) |
| `t2a`, 7 (4) | 8 / 2 / 16 / 64 / 127 | level −0.44 / +0.34 / −0.85 / −1.24 / −1.38 dB | band rms (level-normalised, strong bands) 3.4 original, 3.4 / 3.5 / 3.9 / 7.1 / 8.7 |

So: 2 and 8 in place of 4 move `h85`'s level by 0.4 dB against a spread of 0.3 and leave the line fit as good as
before: they do not visibly fail. 16 fails on `h85` (level 0.9 dB off, line residual ×2 on C3 and C5), 64 and 127
fail on `h85` and `t2a` (line or band residual × 1.5 – 2.6). Index 7 is bounded to about 2 – 8, not pinned.

Model sensitivity (why the takes cannot do better): with one square partial (`t2a`'s lower 1 alone, cutoff 30 / 60 /
90, resonance 3, 7, 11, 15, 23, 27, notes C2 and C4), doubling or halving the constant of indices 1 – 4 changes the
render's level by ≤ 0.02 dB and no line within 30 dB of the strongest by more than 1.7 dB (most ≤ 0.6 dB); index 6
≤ 0.07 dB / 4.4 dB, index 7 ≤ 0.2 dB / 6.5 dB. In `la32.cpp` the constant multiplies the position inside the
resonance segment (t45 × t44 = t42), and only a product below 8000H reaches the attenuation with all its bits: a
decay rate of the resonance wave that shows mainly at high resonance.

**The `t2a` resonance peak does not match, and no constant makes it match** (observation, [O]): the lower tone's
peak (lines 2.5 – 9.5 kHz, C4) has its power centroid at 4188 Hz on the instrument and 4723 Hz in the render (2.1
semitones higher), spread 2.5 against 3.3 semitones; index 7 from 0 to 127 moves the render's centroid only between
4475 and 4730 Hz. The take has the lower tone's EQ at low +10 / high +7 (setting 22 / 19), so EQ and resonance
cannot be told apart in it; `--cycle` changes nothing there.

**Step 3, "Doppler Organ" (`h42`).** No resonant synth partial: both tones are structure 4 (PCM wave 47 rings a
synth partial, sawtooth upper / square lower), resonance 0, CTRL 0177 / 0130: index 0, already [D]. The constants
cannot explain it. The cause: both tones play the same lines (same PCM wave, coarse 36 / 52, fine 50), the lower
tone's lines about 6.5 dB above the upper's in every line, so each line of the sum depends on the phase between the
two tones, i.e. on the time between their note starts. In the default render the lower tone starts 2.12 / 3.91 /
2.03 ms after the upper (DR-bus words, tone log); with `--cycle` (the bus-timed CPU) 2.12 / 2.09 / 2.28 ms. Note
C3 is the same in both and agrees with the take within 1 dB; for C4 and C5 the default render puts lines 7 – 9 dB
off (C4: 131 / 262 / 393 Hz at −14.4 / −1.6 / −9.8 dB against the take's −7.3 / −8.0 / −0.9), the `--cycle` render
matches (−7.6 / −8.8 / −1.4; C5: every strong line within 1.2 dB), and the take's lines lie inside the range the
two tones' phase allows (all but one, which is 1.8 dB above it). `an3.py` on the `--cycle` render: level hw − emu −6.9 / −6.8 / −6.6 dB (default
−6.9 / −8.6 / −6.9), band rms 3.7 / 4.1 / 5.3 dB (default 3.7 / 6.5 / 7.0). `h85` is phase-sensitive too
(line residual 2.68 / 1.51 / 3.20 dB default, 0.67 / 1.16 / 2.14 dB with `--cycle`); `f13`, `h65`, `h78`, `h87` and
`t2a` are not (≤ 0.1 dB). **Audio comparisons of patches whose tones share lines need the cycle mode**, the
emulator's default.

**Verdict per b15–13 value**

| Index (constant) | Takes |
|---|---|
| 0 (127) | covered by every take; [D] already (s_open / s_hi2) |
| 1 (64), 3 (32), 4 (20), 6 (8) | not covered |
| 2 (48) | covered (`f13`, `t2a`), not pinned: the partial is a ring partner buried at −26 dB or below, a planted 64 or 32 changes the render by −68 dB or less |
| 5 (12) | covered (`h87`), not pinned by the takes: the partial is at −28 dB, a planted 20 or 8 changes the render by −72 dB or less; [D] already from m_res |
| 7 (4) | covered (`h65`, `h78` buried; `h85`, `t2a` audible), not pinned: 2 and 8 do not visibly fail, 16 and above do (`h85`), 64 and above also on `t2a` |

L:043C (half the resonance off the level): no take steps the resonance of one partial, so the takes say nothing about it.

**Workarounds of this analysis** (each with what would remove it)
1. The emulator renders of the takes recorded 2026-11-29 were not stored, nor the command; rebuilt from `X.emu.txt` and
   checked against the documented `h87` levels. Fix: the take directory keeps the render command (or the emulator
   render the recording tool writes beside a take) next to each take.
2. `t1`, `t2a`, `t2a_ctl` have no emulator script and no written purpose; their scripts were made from `X.txt`.
   Fix: the same, plus one line per take in the session's notes.
3. The note scripts name the patch at a temporary session path that no longer exists (`…/bench/X.syx`);
   the copies beside them were used. Fix: scripts with paths relative to their directory.
4. The planted constants needed a scratch copy of `la32.cpp`. Fix: a test switch of `d550emu` for the resonance
   table (as `LA32_SUM`), proposed, not built here; not to be built (all eight constants are
   [D]). The scratch build is rendered as an emulator binary of its own (no wrapper).
5. A partial's share was taken from the DR-bus words with fitted mix weights; muting it (TVA level 0) does not work
   in ring structures (the ring slot's level is fixed, 7FFEH). Fix: the tone log could carry the mix coefficients.

## DR bus words and the bench through the monitor (measured 2026-11-15)
**First question:** the small partial-2 words of the chord captures are what
the firmware writes, not a chip effect. In Fantasia's structure 1 the level ramp (file 2) of upper partial 2 ends at target
173 against 233 for partial 1 (60 steps = 3.75 octaves ≈ 22 dB), lower partial 2 at 121 (≈ 42 dB down); the firmware's "TVA
level 100" does not reach the chip's level unscaled. Replaying the same writes into the model gives the same picture (rms lower 2
/ lower 1 / upper 2 / upper 1 = 7 / 1240–1350 / 67–69 / 1330–1370; hardware 4–11 / 600–2550 / 30–112 / 540–1680). The chord
captures themselves cannot be checked bit for bit: each word is the sum of three voices whose phases, cutoffs (file 0 still
ramping at speed 1, about one level per second) and levels are unknown after a replay without timing.

**Method.** Controlled single partials instead: the monitor writes LA32 registers directly (`model/tools/la32/la32bench.py`;
bench state from `chsetup.sh`, which it re-runs when the monitor hangs), the scope captures the DR bus in segmented mode (one 10 µs
segment per sync edge: 500 consecutive frames of slots 15 / 47 = out2-B / out0-A; a segment ending later than ~25 µs after the
sync misses the next edge, so slots 79 / 111 come every second frame). Per case: all partials silent (both ramps to 0: the bus
reads exactly 0), the case's partials held (PITCH FFFF), registers written with ramp speed 127 (so ramps sit exactly on their
targets), released by the PITCH write. The model on its own (`build/la32sim`, a command script; `make build/la32sim`) then
reproduces each word: an exact search over the 19 phase bits the synth path uses (all 26 for PCM), over the frames since the
release, and for ramps still moving over the low 16 bits each ramp kept through the hold. Tools: `sweep.py` (synth sweep, results
`sweep.json` of the capture set `2026-11-15/la32`), `sweep2.py` (ring, pairs, pan, PCM, ramps, smoothing; `sweep2.json`),
`pairprobe.py` (1C0 / 1C1 reset coupling); `sweep*.py check` re-runs the comparison on the stored captures.

**Result: 68 of 69 words exact over 500 frames each** (one ring frame off by 1 LSB: a one-off of the capture, "Open points"):

| Block | Cases | Exact |
|---|---|---|
| synth wave + filter | sawtooth / square, cutoff 10–E0, resonance 40–FF, pulse width 30–FF, level 10–FF, pitch 6000–D123 (aliasing), CTRL b12–8 = 00 / 01 / 08 / 0F / 1F | 20 / 20 |
| pan | pan 1–6 (side A of out0, side B of out2), 0 and 7 | 12 / 12 |
| output sum | reset pairs (v, v + 8) on one output at slots 0/8, 7/15, 16/24, 23/31 | 4 / 4: each word sums all 32 slots of one frame |
| ring | synth × synth (6 cases, sawtooth and square ring slots), synth × PCM, partner silent (output 0) | 7 / 8 words exact, 1 word 466 / 500 |
| PCM | interpolating and two-level (non-interpolating) modes, waves 40 / 54 / 5A / 9C / B1, pitches 8000–A800 | 4 / 4 |
| ramps | cutoff ramps up, level ramps down from the 1C3 = F0 reset level, both moving at once | 4 / 4 |
| level 0, smoothing | level 0 with open filter (silent), file-5 targets other than 8000 / 8000 / Fxxx | 8 / 8 |

**Model changes** (`model/emu/la32/la32.cpp`, the emulator's sound changes accordingly):
- **Pan, side A rounds**: side A = (oo × pan + 64) >> 7, like side B's existing round bit (Nuked truncated). Found as a 0 / +1
  pattern in half the frames; 500 / 500 with it.
- **Ring operand from the previous frame**: the ring slot multiplies its own pre-ring output with slot i − 1's output **of the
  previous frame** (r_ss: 500 / 500, Nuked's same-frame value 1 / 500; the hardware's ring output changes sign one frame after the
  partner's sawtooth edge). `LA32_RING_DELAY=0` restores Nuked's behaviour.

**Corrections to this document from the bench:** control registers rewritten per patch (section "Bus interface"); PITCH Fxxx is a
hold, not a strobe; files 0 / 2 are cutoff / level for synth partials (level / second level for PCM); the ring partner. The earlier
single-partial check (captured 2026-11-12, DRAM) still locates every window of the single-partial cases with the changed model.

### Smoothing slew (captured 2026-11-15)
The file-5 working copies slew towards a new target in a few hundred frames, faster than a write over MIDI can be followed by a
capture. So the CPU toggles the target itself: `fw/remon/prog/la32tog.asm` (loaded through the monitor) switches entry 16 (group 2
pulse width, w186) between A000 and 6000 every ~48 ms (delay 70 = ~1500 frames, longer than the slew, so each switch starts from a
settled copy and at most one switch touches a 500-frame capture), under a square-wave partial 16 (`model/tools/la32/slew.py run
slew2_pw 16 A000 6000 10`). Fit: one switch at frame s (−700 ≤ s < 500, before or inside the capture) from the settled old
target, and the partial's phase, exact over all frames.

| Capture | Switch | Exact |
|---|---|---|
| 0, 1, 5 | none in reach (settled on 6000 / A000 / A000; the fit reports 0 as "A000 → 6000 700 before", the same state) | 500 / 500 each |
| 2 | A000 → 6000, 155 frames before | 500 / 500 |
| 3 | A000 → 6000, 21 frames before | 500 / 500 |
| 4 | 6000 → A000, 346 frames before | 500 / 500 |
| 6 | A000 → 6000 at frame 4 (the whole slew in the capture) | 500 / 500 |
| 8 | A000 → 6000 at frame 372 | 500 / 500 |
| 7 | 6000 → A000, 543 frames before | 500 / 500 (496 / 500 with capped phase candidates: "Open points") |

So the model's slew (step ≈ difference / 64 per frame, then ±1 steps into a bit-0 limit cycle) is the chip's, in both directions,
from the switch on and through the end of the slew: **9 / 9 captures** (`slew.py check slew2_pw 16 A000 6000 9`). A first run with a 20 ms toggle period (`slew_pw_*`) had two switches per capture or slews still running
at the next switch and was too ambiguous to fit.

## Structure (for the VHDL)
What the bench fixes about the chip's organisation beyond the arithmetic, and how the model maps onto blocks. The Nuked model computes
each slot in one go; its comments (`// 0` … `// 7` after the adders and log-sin lookups) are the cycle of an 8-cycle slot in which
the die's shared adder and ROMs do that step (32 slots × 8 cycles = 256 cycles per 32 kHz frame, an 8.192 MHz step clock from the
32.768 MHz crystal). The bench sees only the 16-bit output per frame, so the cycle placement inside a slot stays Nuked's die reading;
everything the outputs can show agrees with it except the two changes above.

| Block | State | Per slot | Checked by |
|---|---|---|---|
| CPU interface | low-byte latch; register files 6 × 32 × 16 bit; control 1C0–1C3 | high-byte write commits the word | every case |
| reset coupling | 8-bit shift register of reset bits (w46), pattern from 1C0 / 1C1 | own PITCH = Fxxx, or the leader's bit | pairprobe, T1 / T2, pair |
| ramps (2 per slot) | 26-bit accumulators (32 × 2) | + calc_pow(speed << 9), compare level with target, snap + interrupt; held: level cleared, low 16 bits kept | ramp3 / ramp4, every case (snap) |
| phase | 26-bit accumulator (32) | + calc_pow(pitch); 0 while held | release offsets, all phase fits |
| exp ROM | powrom 512 × 12, powdrom 512 × 4 | calc_pow: interpolated by 3 bits, shifted by 4 | pitches, ramp rates |
| synth generator | — | log-sin ROM (512 × 13), 14-bit adders with clamp at 0 (log-domain attenuation), 7 × 14 multiplier (resonance), pulse width / resonance / level + smoothing | sweep |
| PCM generator | — | address from phase and length codes (masks w271), two ROM samples, log level + exp, interpolation by 7-bit phase fraction | pcm3 / pcm4 |
| ring | **each slot's pre-ring output of the previous frame** (32 × 14 bit, or the per-slot output RAM read before slot i − 1 rewrites it) | product with slot i − 1's old value, split 8 × 14 + 7 × 14 bits | r_ss* , r_sp |
| pan + accumulate | 8 accumulators (4 outputs × 2 sides) | 7-bit pan multiply, both sides rounded | pan1–6, lag |
| output | the 8 sums of one frame | 4 driven on the DR bus (out2-B, out0-A, out2-A, out0-B in reverb slots 15 / 47 / 79 / 111), 16-bit offset binary | all |
| smoothing | 3 working copies per group (file 5) | slew towards the targets, ~1/64 of the difference per frame, then ±1; fixed points toggle in bit 0 | smooth1 / 2, slew2_pw (9 / 9 exact) |

The previous-frame ring operand is the one cross-slot timing effect the bench found. (A single 32-entry output store, written
at the end of each slot and read by the following slot before its own write-back, would give the *same*-frame value, since
slot i has written entry i before slot i + 1 reads it. What gives the previous frame is in "The machine of our own",
below: a store of two banks, or a read of the own entry before the write plus a one-slot register; they differ at slot 0.)

### The machine of our own (the first design on paper, written before the scheduled reference)
`la32.cpp` computes a slot in one go; Nuked's `// 0` … `// 7` comments are a die reading of an
8-cycle slot, never measured, and **not** the target. The target is the bench's: the words on the DR bus per frame, the PCM
address / data sequence as far as the model has it, the register file, the interrupt / status behaviour. A slot has 96 system
clocks (98.304 MHz, 32 slots per frame), so every look-up and product can go one after the other through single resources.

**Read first:** `la32.cpp` completely (1216 lines; the ROM tables now in `model/emu/la32/la32_rom.h`, shared by both models),
this document's "Bus interface", "Interrupt status byte", "Register files", "Open points" (with the interrupt
results of the bench), the DR bus and structure sections; `docs/system.md` 2.2, 6.3, 6.4, 7.3; `docs/mb87126.md` "4. The LA32 words".

#### State elements (everything that lives from one slot to the next)
| Element | Width × count | Bits | Where | Written by |
|---|---|---|---|---|
| register files 0–5 | 16 × 6 × 32 | 3072 | RAMB18 (port A CPU, port B machine) | CPU (files 0–5); machine (file 5 entries 8g + 5…7) |
| low-byte latch | 8 | 8 | FF | CPU even address |
| control 1C0 / 1C1 / 1C2 / 1C3 | 8, 8, 8, 8 (1C3 & F3) | 32 | FF | CPU |
| ramp accumulators (files 0 and 2) | 26 × 2 × 32 | 1664 | state RAM | machine |
| phase accumulators | 26 × 32 | 832 | state RAM (same RAMB18, 96 × 26) | machine |
| reset-coupling shift register (Nuked w46) | 8 | 8 | FF | machine, once per slot |
| smoothing working copies of the running group (w186–w188) | 15 × 3 | 45 | FF | machine, loaded at the end of slot 8g + 7 |
| interrupt pending, status byte | 1 + 8 | 9 | FF | machine (set), CPU write (clear) |
| ring store: each slot's output before the ring stage | 14 × 32 × 2 banks | 896 | distributed RAM (64 × 14) | machine; bank = frame parity |
| output accumulators (4 outputs × 2 sides) | 21 × 8 | 168 | FF (cleared at the frame end) | machine |
| output words (out2-B, out0-A, out2-A, out0-B) | 16 × 4 | 64 | FF | machine at the frame end |
| slot and clock counters | 5 + 7 | 12 | FF | — |

The ring store needs only **14 bits**: the ring product takes the partner's output through the 14-bit multiplier operand
(`mul()` sign-extends bit 13), so bits 14–15 of the stored value never reach anything. The accumulators need **21 bits**: a
slot adds at most |32 767| to a side (side A: the pan product of the 14-bit operand, |·| ≤ 8 129; side B: oo − that, oo ≤ 24 576 in
magnitude), so 32 slots stay within ± 2^20; the sum never wraps and the saturated 16-bit word equals `LA32_SUM=sat` of the 32-bit
model exactly.

#### Primitives per slot (from `la32.cpp`, counted on its expressions)
Every slot runs, every frame: there is **no idle slot** in `la32.cpp` (a held or silent partial runs the same path with its data;
held = phase 0 and ramp levels cleared). Common to every slot: 5 register-file reads (PITCH, CTRL, WAVE, file 0, file 2), 3
state reads and 3 state writes (two ramps, phase), the coupling shift, 3 exp look-ups (two ramp rates, the phase increment), 3
adds (26 bits: two ramps, phase), the two ramp tests (an 8-bit compare each, glue at the adder's output) and their interrupts, one
ring-store read and write, one pan product, two accumulates and one add (side B).

| Slot type | Exp look-ups (powrom/powdrom) | Log-sine look-ups | Products 14 × 8 | Adds | PCM word reads |
|---|---|---|---|---|---|
| synth | 3 + 4 = 7 (p1, p2, w1, w2) | 4 (ls1–ls4) | 5 + pan = 6 (m2–m5, the resonance t42) | 3 + 20 + 3 = 26 | 0 |
| synth, ring | 7 | 4 | 8 (+ ot5, ot6) | 27 | 0 |
| PCM interpolating (CTRL b6 = 1) | 3 + 2 = 5 | 0 | 2 + pan = 3 (o1, o2) | 3 + 6 + 3 = 12 | 2 |
| PCM two-level (b6 = 0) | 5 | 0 | 1 (pan) | 3 + 5 + 3 = 11 | 2 |
| PCM two-level, ring | 5 | 0 | 3 | 12 | 2 |
| + smoothing update (slots 8g + 1…3) | — | — | — | + 2 | (+ 1 file-5 read, 1 write) |
| + smoothing load (slots 8g + 7) | — | — | — | — | (+ 3 file-5 reads) |

The adds of a synth slot (14-bit unless said): t5, t9 (pulse width / cutoff base + smoothing, clamped), t12 / t31 (+ file-0 ramp),
t14 (carry only: which of t5 / t12 is smaller), t30 (level + smoothing), t29 → t32, l2 (17-bit), l3 and l4 (18-bit: the two halves
of each split product summed), t35 → t50 (resonance), t33 → t34, t51, t39, t54, t41, t47 (the log-domain subtractions with a floor at
0), oo (the two exp outputs, 15-bit operands). An interpolating PCM slot with the ring bit runs as a plain interpolating slot
(`la32.cpp` applies the ring stage only in the two-level branch; the firmware never sets it: kept, not reopened).

**The split products are kept split.** m2 + m3 (and m4 + m5) are a 14 × 14 product taken as two 14 × 7 halves whose sum drops
bits ((m2 >> 8) + (m3 >> 1), each masked): one full product would not be bit-equal. The ring product is split the same way
(ot5 = rs × ot8 >> 6, ot6 = rs × (ot7 & 127) >> 13). So every product of the chip is 14 × 8 signed; **one 14 × 8 multiplier
covers all of them** (operand a: 14 bits sign-extended, b: 8 bits sign-extended; product 22 bits). calc_pow's interpolation
(powdrom × low 3 bits >> 3) is a 4 × 3 product: two shifted adds inside the exp stage, not a multiplier use.

#### Resources and budget
| Resource | Use | Cost |
|---|---|---|
| RF | register file port B: one read or write per clock | 1 RAMB18 (192 × 16, CPU on port A) |
| STR / STW | state RAM: one read and one write per clock (96 × 26) | 1 RAMB18 (simple dual port) |
| POW, LS | exp ROM (512 × 16: powrom 12 + powdrom 4, one address) and log-sine ROM (512 × 13) | 1 RAMB18, one port each (1024 × 18, true dual port) |
| EXS | exp stage after POW: p = powrom + (powdrom × low) >> 3, \| 1000H, shift by hi (0…15), then >> 9; output inversion | glue (~120 LUT) |
| MUL | 14 × 8 signed, one product per clock, unregistered inside the clock | 1 DSP48E1 |
| ADD | one adder, 27-bit result (26-bit operands + carry), operand multiplexers, the output functions (clamps, floors, the ramp compare) | ~500 LUT, the largest item |
| ACC | one accumulator access (read, add through ADD, write) per clock | 168 FF + mux ~60 LUT |
| RGR / RGW | ring store, one read and one write per clock | 64 × 14 distributed RAM, ~28 LUT |
| PCMQ / PCMD | PCM port: request (address) and data take | port registers |

**Expected:** 3 RAMB18, 1 DSP48, about 1 200 – 1 500 LUT (adder and its operand muxes ~500, exp stage ~120, the synth glue of the
w4xx signals and t45 ~100, the PCM address glue ~80, sequencer decode ~150, the rest small) and about 900 FF. Inside the
supervisor's bound (1 DSP48, 4 RAMB18, about 1 500 LUT), with the LUT figure the uncertain one: the adder's operand muxes (about
25 distinct operand pairs) dominate. If synthesis exceeds it, the fall-back is to route intermediates through a small register
file (distributed RAM, two read ports) instead of named registers: fewer mux inputs, more clocks, of which there are plenty.

#### The cycle table (one slot, clocks 0–95; types after CTRL is read)
Convention: an operation in clock k reads registers as they were at the end of clock k − 1 and writes its result at the end of
clock k (a memory read: data in the register at the end of the clock; an exp look-up: POW in k, EXS in k + 1). Every resource at
most once per clock. The type (synth / PCM interpolating / PCM two-level, ring) is decoded from CTRL, read in clock 1, so no
operation before clock 2 depends on it.

| Clock | All types | Synth | PCM (both modes; *i* = interpolating only, *2* = two-level only) |
|---|---|---|---|
| 0 | RF PITCH; STR phase; decode (coupling select, sign flip) from slot number, 1C0, 1C1 | | |
| 1 | RF CTRL; STR ramp 0; coupling shift (w46) from PITCH; POW pitch | | |
| 2 | RF WAVE; STR ramp 1; EXS → phase increment | | |
| 3 | RF file 0; ADD phase (0 when held) | | |
| 4 | RF file 2; STW phase; POW ramp-0 rate | ADD t9 | PCM address 1 (glue: ph, the length mask, end 1, wa1) |
| 5 | POW ramp-1 rate; EXS → ramp-0 increment | ADD t5 | PCMQ wa1; *i*: ADD ph + 1 |
| 6 | EXS → ramp-1 increment; ADD ramp 0 (level, arrival) | | PCM address 2 (glue: end 2, wa2) |
| 7 | ADD ramp 1; STW ramp 0; interrupt test ramp 0 | | PCMQ wa2 |
| 8 | STW ramp 1; interrupt test ramp 1 | ADD t12 / t31 | ADD t27 |
| 9 | | POW p1; ADD t14; LS ls2 | ADD t22; interrupt test end 1 |
| 10 | | EXS → p1; POW p2; ADD t30 | interrupt test end 2 |
| 11 | | EXS → t21; ADD t50 | |
| 12 | | ADD l2; MUL m2 | |
| 13 | | MUL m3; ADD t32 | |
| 14 | | MUL m4; LS ls1 | |
| 15 | | MUL m5; ADD l3 | |
| 16 | | ADD l4; LS ls3 | |
| 17 | | LS ls4; glue: the w4xx signals, t45, t44; ADD t34 | |
| 18 | | MUL t42; ADD t52 | |
| 19 | | ADD t53 | |
| 20 | | ADD t56 | |
| 21 | | ADD t46; POW w1 | |
| 22 | | ADD t49 (+ zero); EXS → w1 (sign) | |
| 23 | | POW w2 | |
| 24 | | EXS → w2 (sign, zero) | |
| 25 | | ADD oo (pre-ring) | |
| 60–63 | smoothing update (slots 8g + 1…3): RF target; ADD t3 / t4; ADD t5; RF write working copy | | |
| 64–66 | smoothing load (slots 8g + 7): RF the next group's three working copies → w186–w188 | | |
| 80 | | | PCMD word 1 |
| 81 | | | PCMD word 2; ADD t23 |
| 82 | | | POW w1; ADD t25 |
| 83 | | | EXS → w1 (sign); POW w2 |
| 84 | | | EXS → w2 (sign); *i*: MUL o1 |
| 85 | | | *i*: MUL o2; *2*: ADD oo (pre-ring) |
| 86 | | | *i*: ADD o1 + o2 (pre-ring) |
| 87 | RGR partner (bank of the previous frame, slot i − 1); RGW own pre-ring output (this frame's bank) | | |
| 88–90 | ring only: MUL ot5; MUL ot6; ADD ot5 + ot6 | | |
| 91 | MUL pan | | |
| 92 | ACC side A (+ round bit) | | |
| 93 | ADD side B (oo − pan part) | | |
| 94 | ACC side B (unless pan 7) | | |
| 95 | slot 31 only: the four words (saturated) into the output latches, accumulators cleared, ring bank toggled | | |

The synth path ends in clock 25 and the PCM path waits for its data; the back part (87–95) is the same for every type, so the
sequencer is one counter with a few type conditions. **PCM bound:** the two addresses leave in clocks 5 and 7, the data are
taken in clocks 80 and 81: the memory must answer within 73 clocks (742 ns) of the second request. (As built in `hdl/la32`
the requests leave in clocks 6 and 8: 74 / 73 clocks; the HyperRAM controller answers within 37 / 50 clocks:
`docs/system.md` 7.8.)

#### Definitions of our own (the chip's are not measured; the firmware cannot tell)
- **Write commit point:** the high-byte write puts the word into the register file at once (port A). A slot reads its five words
  in clocks 0–4 and its file-5 entries at 60 / 64–66; a word written later in the slot counts for that partial from the next
  frame. The reference takes writes between slots (as `la32.cpp` and the emulator do), which is the same as "before clock 0".
  The firmware writes its words microseconds apart (each inside DI / EI with several instructions) and never two in one slot;
  within a slot nothing it does can tell where the word landed.
- **/INT step:** the status (INTF, INTV) is set in the clock of its test (7 / 8 for the ramps, 9 / 10 for the PCM ends, in that
  order, so a slot with several reports keeps `la32.cpp`'s priority); any high-byte write below 1C0 clears it at once. **The pin
  is INTF taken at every slot start** (one flip-flop): /INT falls at clock 0 of the slot behind the test that set INTF, and rises
  in the clock of any clear. So it is never high for less than 83 clocks (845 ns, 5 CPU states: the last test of a slot, the PCM end's, is in
  the core's clock 12, clock 10 of the reference's table)
  between a clear and the next report [O]. Why: the firmware's own handler needs it. `la32_int` answers one report per
  entry and lets its hold word's clear drop the rest ("an arrived ramp reports again"); the next report must then make a falling
  edge that µPD78312's INTE0 sees, and its digital noise remover takes the pin once per state and needs two equal samples in a
  row (`vhdl78312/docs/upd78312/cpu.md` 6.9, [M p.178]): a high level shorter than 2 states (333 ns) can make no edge. With /INT falling in
  the test's clock, a clear 10 clocks in front of another arrived ramp's test gave a high pulse of 10 clocks: no edge, INTF stayed
  set, no further report could come, and `voice_start`'s wait (no write, no time-out) never ended: the stage-5 board hung this way (seen 2026-12-06).
  A real D-550 would hang the same way within a minute of chords if the chip
  did this, so the chip's pin keeps such a margin; how it does (a slot step, a frame step, a minimum time) was never measured
  (bench items A5–A7 were dropped; the bench is closed): the slot step is the simplest circuit that gives the margin and
  moves no report by more than one slot (1 µs). The emulator has the same step (`la32.cpp`: the pin
  takes INTF at the slot's start, before the slot is computed; `make check-la32` compares it with the reference's `pin`,
  with a planted fault) and the CPU's noise remover on INTE0 (`vhdl78312/model/emu/extint.h`); with the old rule restored as a
  planted fault it meets the hang (`make check-emu-int`, `check-emu-int-song`). An INTE0 that takes every rise of INTF as an
  edge, with no noise remover, never meets the case.

#### Port list of the future entity
| Port | Dir | Width | Meaning |
|---|---|---|---|
| `clk`, `rst` | in | 1 | system clock 98.304 MHz, reset |
| `frame_start` | in | 1 | the reverb chip's frame strobe (`docs/system.md` 7.3); slot 0 clock 0 follows it by a fixed parameter |
| `cpu_addr` | in | 9 | LA32 offset ((A & 3F) \| ((A >> 8) & 7) << 6) |
| `cpu_wdata`, `cpu_we` | in | 8, 1 | byte write (even: low-byte latch; odd: commit; 1C0–1C3: control) |
| `cpu_re`, `cpu_rdata` | in, out | 1, 8 | read: the status byte below 1C0, FFH above |
| `int_n` | out | 1 | /INT (to µPD78312 INTE0 and P2.1) |
| `pcm_req`, `pcm_addr` | out | 1, 19 | word request (byte address bits 19–1; the two bytes of one even-aligned word) |
| `pcm_valid`, `pcm_data` | in | 1, 16 | the word (low byte = even address); must be valid by clock 80 / 81 of the slot |
| `la_word` | out | 16 | output word, **saturated** to −32768 … 32767, two's complement here (the DR bus carries it offset binary: bit 15 inverted) |
| `la_slot`, `la_strobe` | out | 2, 1 | which word: 0 = out2-B (lower partial 2), 1 = out0-A (lower 1), 2 = out2-A (upper 2), 3 = out0-B (upper 1) |

The reverb step machine takes the four words in the refresh slots of its steps 0D / 2D / 4D / 6D (`docs/mb87126.md`, "4. The
LA32 words": W13 = P(c10, 256 · s + 255), …), all four of the same LA32 frame, partial 2's word used one frame later by the reverb
itself (R2E / R6E). So the LA32 latches the four words once per frame (clock 95 of slot 31) and presents word k from step
0D + 32k, as 16 bits already saturated: the reverb's workaround 2 (`sat16` in `d550.cpp`) is this latch. Outputs 1 and 3 are
accumulated and never driven (known, not reopened).

#### Findings about `la32.cpp` while writing this
1. **The ring operand of slot 0 is one slot old, of every other slot 33.** `ring_src(i)` = `prev_last[(i − 1) & 31]`, copied at the
   frame end: slot i ≥ 1 gets slot i − 1 of the previous frame (33 slots back), slot 0 gets slot 31 of the previous frame (1 slot
   back). A machine with one uniform rule (read the own entry before writing it, hold it one slot) gives slot 0 the value of 33
   slots back, i.e. frame − 2 for slot 31. The two-bank store (write bank f & 1, read bank (f − 1) & 1) reproduces `la32.cpp` and
   is as simple; the table uses it. The bench pairs were 16 / 17 only, the firmware's ring slot is always odd, so slot 0 never has
   the ring bit: nothing can decide it [O], and it costs nothing either way. Since slot 0 is even, its ring product never
   reaches the outputs (CTRL b5, Nuked-MT32 5dc6688): the question is visible only inside the slot (the S lines' oo).
2. **The pan product takes the output's low 14 bits.** `mul(oo, pan1)` sign-extends bit 13 of oo, but oo reaches ± 24 576 (two
   15-bit exp outputs added, the second halved). Side A of a partial louder than ± 8 191 is therefore wrapped; side B (oo − the
   pan part) is not. The stored captures peak at 7 777; the machine's 14-bit operand does the same as `la32.cpp`, so equality
   holds, but whether the chip does it is unknown [O].
3. Nothing in `la32.cpp` uses a value before a sequential machine can have it: the reset shift precedes the ramps, the ramps
   precede the wave path that takes their new levels, the working copies are loaded after the last use of the old ones, and the
   ring operand comes from the previous frame. Checked by the table checker (below), not by eye.

### The scheduled reference
`model/tools/la32/la32sched.h` (class `la32sched_t`, `la32_t`'s interface; GPL like `la32.cpp`, whose arithmetic it transcribes)
executes the cycle table above literally: `TABLE` holds (clock, operation, condition) entries, each operation declares the
resources it uses and the named registers it reads and writes, and the slot loop only runs clocks 0–95 (types from the CTRL
register after clock 1). Nothing is computed outside the table. `la32sim --sched` runs it, `la32sim --both` runs it beside
`la32.cpp` and compares after every frame the 8 accumulators, every slot's output before and after the ring stage, the status
byte and /INT after every slot, the 96 ramp / phase words and the file-5 entries; `la32sim --table` prints the table (below),
`--table-check` checks it.

```
$ build/la32sim --table        (resource in [ ], slot types in ( ); glue = no shared resource)
 0  RD_PITCH[RF]  STR_PH[STR]  DEC[glue]
 1  RD_CTRL[RF]  STR_V0[STR]  RST[glue]  POW_PH[POW]
 2  RD_WAVE[RF]  STR_V1[STR]  EXS_PH[EXS]
 3  RD_RW0[RF]  ADD_PHASE[ADD]
 4  RD_RW1[RF]  STW_PH[STW]  POW_R0[POW]  ADD_T9[ADD](syn)  GL_PCMA[glue](pcm)
 5  EXS_R0[EXS]  POW_R1[POW]  ADD_T5[ADD](syn)  PCMQ1[PCMQ](pcm)  ADD_PH2[ADD](pcm-i)
 6  EXS_R1[EXS]  ADD_R0[ADD]  GL_PCMB_I[glue](pcm-i)  GL_PCMB_2[glue](pcm-2)
 7  ADD_R1[ADD]  STW_R0[STW]  INT_R0[glue]  PCMQ2[PCMQ](pcm)
 8  STW_R1[STW]  INT_R1[glue]  ADD_T12[ADD](syn)  ADD_T27[ADD](pcm)
 9  POW_P1[POW](syn)  ADD_T14[ADD](syn)  LS_2[LS](syn)  ADD_T22[ADD](pcm)  INT_E1[glue](pcm)
10  EXS_P1[EXS](syn)  POW_P2[POW](syn)  ADD_T30[ADD](syn)  INT_E2[glue](pcm)
11  EXS_P2[EXS](syn)  ADD_T50[ADD](syn)
12  ADD_L2[ADD](syn)  MUL_M2[MUL](syn)
13  MUL_M3[MUL](syn)  ADD_T32[ADD](syn)
14  MUL_M4[MUL](syn)  LS_1[LS](syn)
15  MUL_M5[MUL](syn)  ADD_L3[ADD](syn)
16  ADD_L4[ADD](syn)  LS_3[LS](syn)
17  LS_4[LS](syn)  GL_FL[glue](syn)  ADD_T34[ADD](syn)
18  MUL_T42[MUL](syn)  ADD_T52[ADD](syn)
19  ADD_T53[ADD](syn)
20  ADD_T56[ADD](syn)
21  ADD_T46[ADD](syn)  POW_W1S[POW](syn)
22  ADD_T49[ADD](syn)  EXS_W1S[EXS](syn)
23  POW_W2S[POW](syn)
24  EXS_W2S[EXS](syn)
25  ADD_PREW[ADD](syn)
60  RD_TG[RF](smooth-upd)
61  ADD_SM3[ADD](smooth-upd)
62  ADD_SM5[ADD](smooth-upd)
63  WR_SM[RF](smooth-upd)
64  RD_SM0[RF](smooth-load)
65  RD_SM1[RF](smooth-load)
66  RD_SM2[RF](smooth-load)
80  PCMD1[PCMD](pcm)
81  PCMD2[PCMD](pcm)  ADD_T23[ADD](pcm)
82  POW_W1P[POW](pcm)  ADD_T25_I[ADD](pcm-i)  ADD_T25_2[ADD](pcm-2)
83  EXS_W1P[EXS](pcm)  POW_W2P[POW](pcm)
84  EXS_W2P[EXS](pcm)  MUL_O1[MUL](pcm-i)
85  MUL_O2[MUL](pcm-i)  ADD_PREW[ADD](pcm-2)
86  ADD_PREI[ADD](pcm-i)
87  RG_R[RGR]  RG_W[RGW]
88  MUL_OT5[MUL](ring)
89  MUL_OT6[MUL](ring)
90  ADD_OOR[ADD](ring)
91  MUL_PAN[MUL](no-ring)  MUL_PAN_R[MUL](ring)
92  ACC_A[ADD+ACC]
93  ADD_OT2[ADD](no-ring)  ADD_OT2_R[ADD](ring)
94  ACC_B[ADD+ACC]
95  OUTL[ACC](slot31)
```
101 entries; per slot type 47 (PCM two-level) to 73 (synth with ring, smoothing update, slot 31) operations. The register widths
are in `LA32S_REGS` (the persistent ones: control 3 × 8, w46 8, w186–w188 3 × 15, interrupt 1 + 8; the temporaries of one slot:
about 95, from 1 to 26 bits) and are checked on every write with `LA32SCHED_CHECK=1`.

**The checks** (`make check-la32`, no bench data; `make check-la32-captures`, needs the capture set `2026-11-15/la32`):
- `table_check` (gate 4): for each of the 30 slot types (3 wave types × ring × smoothing role × slot 31, an interpolating PCM slot
  never runs the ring stage): every resource at most once per clock; every temporary read in a slot was written in an earlier
  clock of that slot (no value from the previous slot, no use before it exists); no operation reads a register another
  operation of the same clock wrote (an operation that reads a register in the clock it is rewritten, like EXS reading the exp
  pipeline register while POW loads the next address, sees the old value: a register); nothing before clock 2 depends on CTRL.
- `LA32SCHED_CHECK=1`: every register an operation reads or writes and every resource it uses against its declaration (so the
  static check above is about the code that runs), every written value against its register's width.
- The check scripts (`checkla32.py`, generated, deterministic): synth (every CTRL b15–8 value), PCM (both modes, both decodes,
  every length code, one-shot ends), ring (synth × synth, synth × PCM, the ring bit in an interpolating PCM slot, in slot 0 and in
  an even slot, where the ring slot adds nothing), ramps (rates, both directions, arrivals, the wrong side, holds and releases with 1C3 = 00 / 60 / F0 / FF,
  rewrites between slots), pairings (55 / E1, 55 / C1, 75 / F1 and seven others, held and released leaders), pan 0–7 on all four
  outputs, an overflowing sum, smoothing (file-5 targets over their range, rewrites between slots), eight random scripts (any
  register, any control value, writes between slots). Interrupts are acknowledged by writes between slots (file-5 entry 8g + 3,
  which the machine neither reads nor writes). What the scripts reached is counted (`LA32SCHED_COVER=1`) and printed; each item
  must be non-zero.
- Saturation: on the overflowing sum, the four words of every frame = the accumulators clamped to −32768 … 32767.
- Where the clamp acts (`clamp_place`): the running sums rebuilt from the overflow script's slot outputs equal the F lines'
  sums in every frame, and a word whose running sum left 16 bits and came back inside by slot 31 carries that sum: the clamp
  acts on the frame's sum, not on the running sum (as Nuked-MT32 8998a09 clamps the 8 sums after slot 31).
- The ring bit on an even slot (`ringeven`, the script `s_ringeven`): synth, two-level and interpolating PCM slots with the
  ring bit on even slots 16, 4, 6 and on the odd slots 17, 5 beside them, each on its own accumulator; la32.cpp and the
  reference each run alone: the even slots' accumulators are 0 in every frame, the others mostly not. Before the even ring slots
  were made silent both failed it (accumulators 1, 5, 6 non-zero in 90, 148, 206 of 240 frames).
- Planted faults (gate 3), each must make `--both` differ: `LA32SCHED_FAULT=rom` (log-sine entry 100 one too large) and
  `LA32SCHED_FAULT=ring` (the ring operand from this frame's bank: the product taken a slot after its partner instead of a frame,
  Nuked's original timing).
- `LA32_FWLOG="FILE ..."`: emulator LA32 logs replayed with every write between the slots its time falls in (`logt`).
- Captures (gate 2): the DR-bus words captured 2026-11-15 replayed from the states la32sim fitted (`model/tools/la32/capfits.json`,
  made by `checkla32.py fits`: the phases of `sweep.json` / `sweep2.json`, r_ss2's ring word from `ringframe.py`, `slew.py`'s
  fits of the nine smoothing captures), through `la32.cpp` and through the scheduled reference; `checkla32.py captures --search`
  in addition runs the original phase searches (all 2^19 phases, every candidate kept) through both models and compares the sets.

**Results** (the runs of 2026-11-29; the runs of 2026-12-15, the even ring slots silent, as noted):
- `make check-la32`: table_check 101 entries, 30 slot types, 0 violations; 16 scripts, 56 359 frames: 450 872 accumulator words
  (225 436 of them DR-bus words), 3 606 976 slot outputs, 3 606 976 status / INT samples, 7 213 952 state words, **0 differ**;
  access / width check clean on all 16; every coverage item reached (reports of all four kinds: 12 100 / 4 046 / 144 / 187; ring
  in slot 0 5 329 slots; coarse PCM decode 275 220; held 349 056; …); saturation 1500 / 1500 frames (45 with a sum beyond 16 bits);
  faults: rom 418 differences, ring 66 337: both caught. With the even ring slots silent: the same counts, 0
  differ; the ring fault 55 768 differences (fewer: the even ring slots' products no longer reach the sums); clamp place 35 /
  35 words; the even ring slots' accumulators 0 in 240 / 240 frames in both models.
- Firmware logs of two coverage runs (`build/fw-shift/ref-pin/envelopes.la32`, `overflow.la32` of the main checkout, `logt`):
  925 868 and 445 863 frames, 0 differ in every category (logs of the fast timing; `make fw-shift-ref` keeps that
  timing, `--fast`).
- `make check-la32-captures`: 84 captured words of 500 frames (the 75 words of `sweep.json` / `sweep2.json` and the nine slew
  captures; the "68 / 69" of the table above counts the cases captured 2026-11-15 before r_sq1 / r_sq2 and the slew set): exact in every
  frame 83 / 84 through `la32.cpp` and 83 / 84 through the scheduled reference; the one miss is r_ss2 lower2, 499 / 500 frames,
  first difference at frame 466 (documented: 466 / 500, the one-off of the capture), the same in both models.
- `checkla32.py captures --search` (all 2^19 phases, every candidate kept, through both models): started once, stopped after four
  words by the session's memory guard (the machine was short of memory; not this process): s_open lower1 / lower2, s_cut lower1 /
  lower2 gave the same candidate sets through both models (1, 22, 224, 1 candidates). The other words are still to run
  (about 25 minutes, one process).
- Not in these runs: the Doppler Organ item (h42). The hardware take is stationary per note (fundamental and level constant over 2 s at
  0.1 s resolution), so a pitch envelope sweep or an LFO is not visible in the hardware; the emulator render and the band
  comparison were not made (no build of `d550emu` while the machine was short of memory). Settled later: the
  emulator's fast CPU timing, not the LA32 ("Resonance constants and Doppler Organ against the stored audio takes").

**Dump** (`LA32_DUMP=FILE[:FROM:COUNT[:regs]]`, frames FROM … FROM + COUNT − 1; not with `phasefit`, whose candidates copy the model):
```
S frame slot ramp0 ramp1 phase w46 sm0 sm1 sm2 intf intv pre oo rs   per slot, after it: the slot's three state words (hex, 26 bits),
                                                                     the persistent registers (hex), its output before and after the
                                                                     ring stage and the ring operand (decimal)
R NAME=hex ...                                                       with ':regs': every temporary after the slot
F frame acc0 … acc7 w0 w1 w2 w3                                      per frame after slot 31: the 8 accumulators (decimal, unsaturated;
                                                                     side A out 0–3, side B out 0–3) and the four output words
                                                                     (saturated; out2-B, out0-A, out2-A, out0-B = la_slot 0–3)
```

#### Workaround list
1. **Gate 2 replays fitted states** (`capfits.json`, found by la32sim with `la32.cpp`) instead of fitting each capture again with the
   scheduled reference; the slew fits and the r_sp PCM search (2^26 phases) would take hours through the reference. Bounded by
   `captures --search`, which repeats every 2^19-phase search through both models (so far four words, all equal). Removed when the VHDL testbench replays the same
   states from the dump.
2. **`--both` does not compare the ring operand as `la32.cpp` reports it**: the reference's ring store holds 14 bits (all that the
   product uses), `la32.cpp`'s `prev_last` the full output; the products and so every output are compared. Not a workaround of the
   machine, a difference of the probe; listed so that nobody reads `ring` output of the two as a disagreement.

## Square waves, pulse width and DC (measured on the hardware 2026-11-12)
Factory patch 50 (lower tone: structure P + S, the synth partial a square wave at pulse width 60, tuned two octaves down) came
out 9–10 dB too loud in the emulator. Single-partial captures on the unit (the capture set `2026-11-12/p50`, variants of coarse
pitch, PCM wave, cutoff and pulse width) traced it to DC, not to the LA32 model:
- The model's pulse wave carries a large DC component at narrow widths (mean −0.37 of full scale at pulse width 60); the hardware
  output has none. With the DC removed, hardware − emulator is −10.4 / −8.9 / −9.3 dB at pulse width 0 / 60 / 82, the same as the
  upper-tone reference (−11 ± 1). The level also drops with the pulse width by the same amount on both (−7.7 / −7.9 dB at 60).
- The DC is removed by the analog output's high pass (25 Hz, `docs/hardware.md`), which the emulator now models. End to end, patch
  50's lower tone is then at −8.5 dB like the other patches (−7.6 to −9.2 dB).
- Not settled: the hardware pulse is narrower than the model's at the same setting (time above the mean 20 % against 38 % at
  pulse width 60), and the model shows a second small bump in the period. The levels agree, so this is a detail of the waveform
  shape (pulse width scale or the cutoff/resonance interplay of the LA32 wave generator), to look at with a waveform-level comparison.
- The EQ low boost (+10 dB, patch 50's lower tone): flattening it changes the hardware by −1.6 dB and the emulator by −2.5 dB, within
  the EQ model's known error for low boosts.

## Resonance gain on the bench (measured 2026-12-02)
The D-550 with its stock firmware over MIDI, audio only, against
`build/d550emu` (`--cycle`, `--usb`) playing the same script. Data and scripts: the capture set `2026-12-02/resonance`;
analysis `model/tools/la32/resgain.py`. **Result: the six open gain constants (CTRL b15–13 = 1–4, 6, 7: 64, 48, 32, 20,
8, 4) are those of the chip [D]**; with the two pinned before (127, 12) the whole table of `la32.cpp` / `hdl/la32` is
confirmed. L:043C's level reduction does not keep the level: measured below.

**The test** (`mkres.py`, patch `res.syx`, script `res.txt`): the base patch of the takes recorded 2026-11-29 with Whole mode, upper tone
structure 1 with partial 2 muted, lower tone muted; upper partial 1 a synth **square** (pulse width 0), cutoff 90, TVF
key follow 0, bias 0, TVF envelope depth 0, no LFO / P-ENV / bender / aftertouch, TVA level 100, velocity range 0,
envelope flat at 100; chorus and reverb balance 0, EQ gains 0 dB. Per resonance value R = 0 … 30 one DT1 of
upper partial 1's TVF Resonance (00 00 0E) and three notes, keys 48 / 60 / 72 (the LA32's square sounds an octave
below its sawtooth at the same pitch word: 65 / 131 / 262 Hz), 1.0 s each, 0.35 s apart: 93 notes, all eight b15–13
values with three or four R each. The instrument's temporary area was saved first (RQ1, `save.txt` → `save_hw.json`,
it held "Fantasia") and sent back at the end (`restore.txt`); a second RQ1 (`save_after_hw.json`) gave the same bytes.

**The measure** (`resgain.py fit`): the notes found by onset, per note the levels of its harmonics up to 12 kHz in the
middle of the note. Per take (and per render) and key, the notes with R = 0–2 (b15–13 = 0, pinned, no resonance in the
sound) are the reference: every note is taken line by line relative to its own take's reference, which takes out the
level offset and the analog response. Then instrument − candidate on the lines of each step, rms over the lines and
the takes (`err`), for the model and for renders of a scratch emulator with changed constants (only the open indices
changed; `step0/la32_resrom_scratch.diff`, a `getenv` table, never committed). `move` is what the change does to the
render on the same lines, `spread` the takes' standard deviation per line. Two line selections: the lines a changed
constant moves by more than 0.02 dB (`--move 0.02`, needed for b15–13 = 1–3, whose resonance lifts no line by 1 dB) and
the resonance peak (`--lift 1`: lines lifted more than 1 dB over R = 0–2 against the median line's change); both
within 45 dB of the note's strongest line.

**Sensitivity before the bench** (`step0/`: scripts, renders, `*.sens45`): the neighbour constants in a scratch build, the
largest change of a line within 45 dB of the strongest. Sawtooth, cutoff 30 / 60 / 90, keys 36–60, R 4 … 30
(`e30` / `e60` / `e90`): b15–13 = 1–3 ≤ 0.6 dB, 4 ≤ 1.3 dB, 6 ≤ 4.3 dB, 7 ≤ 4.9 dB; the level ≤ 0.03 dB (1–4), 0.2 (6),
0.65 (7). Square, cutoff 75, keys 36–60 (`q75`): 1–3 ≤ 0.5, 4 ≤ 1.3, 6 ≤ 4.6, 7 ≤ 9.3 dB. Square, the top R of each
index, keys 48–72 (`s60` / `s90`): 1–2 ≤ 0.2 dB, 3 ≤ 0.6, 4 ≤ 1.6, 6 ≤ 7.1, 7 ≤ 12 dB; the square at cutoff 90 was taken
for the peak's size and its steadiness over the keys (at cutoff 90 the same harmonic number moves at every key). Against the spread of the takes recorded 2026-11-29 (0.3 dB in level,
0.7–2 dB per line between patches) this decided 4, 6, 7 and left 1–3 open; the first repeat then showed the spread of
this test is far smaller (0.003 dB per line, below), which decides all six.

**Takes and renders**: `res_hw1` / `res_hw2` / `res_hw3` (three takes, 93 notes each, peaks −24 dBFS, the notes
−29 … −35 dBFS), `res_emu` (the model), `res_pert_lo` (each open constant to its lower-index neighbour: 127, 64, 48, 32,
—, 12, 8), `res_pert_hi` (to the higher-index neighbour: 48, 32, 20, 12, —, 4, 2), `res_pert_dbl`, `res_pert_half`,
`res_pert_m1` / `res_pert_p1` (each − 1 / + 1). Two notes were disturbed in one take each (R 16 key 72 take 2, 0.54 dB
from the other two; R 17 key 72 take 1, 1.9 dB), the other two takes agree there to 0.00 dB: `resgain.py` leaves a take
out of a note when it is more than 0.1 dB rms from the takes' median (listed in its output).

**Per b15–13 value** (`fit_move.txt`; peak lines `fit_peak.txt`; ± 1 `fit_pm1.txt`; err in dB, rms per line)

| b15–13 | R | constant | lines | spread | err model | err lower neighbour | err higher neighbour | err ×2 / ×½ | err −1 / +1 | verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 3–6 | 64 | 780 | 0.003 | 0.004 | 0.050 (127) | 0.024 (48) | 0.092 / 0.067 | moves < 0.02 | **[D]** |
| 2 | 7–10 | 48 | 684 | 0.003 | 0.010 | 0.053 (64) | 0.092 (32) | 0.115 / 0.163 | moves < 0.02 | **[D]** |
| 3 | 11–14 | 32 | 861 | 0.003 | 0.011 | 0.156 (48) | 0.204 (20) | 0.248 / 0.313 | 0.019 / 0.034 | **[D]** |
| 4 | 15–18 | 20 | 946 | 0.003 | 0.012 | 0.358 (32) | 0.429 (12) | 0.506 / 0.589 | 0.064 / 0.076 | **[D]** |
| 5 | 19–22 | 12 (pinned) | 438 (peak) | 0.003 | 0.009 | — | — | — | — | the method's check |
| 6 | 23–26 | 8 | 1164 | 0.003 | 0.033 | 0.805 (12) | 1.142 (4) | 1.389 / 1.142 | 0.280 / 0.273 | **[D]** |
| 7 | 27–30 | 4 | 1386 | 0.007 | 0.068 | 2.087 (8) | 1.775 (2 = ½) | 2.087 / 1.775 | 0.836 / 0.696 | **[D]** |

In every row the model's value fits best, the instrument is at the model to within 1–11 × the repeat's spread, and
the nearest planted wrong value fails by 8 × (b15–13 = 1: 0.024 against 0.003) to 250 × the spread. On the peak lines
alone (`fit_peak.txt`): b15–13 = 4 / 6 / 7 model 0.010 / 0.045 / 0.096, neighbours ≥ 0.61 / 1.16 / 2.53.
Index 5 (pinned) fits to 0.009, so the normalisation itself adds no error. The 0.03 / 0.07 dB rms left for 6 and 7 is a
measurement artifact, not a property of the chip; ± 1 on the constant makes it 4–10 × worse.

**The peak's frequency** (per step, the line the resonance lifts most, instrument / model): from R 19 on 5916 / 5916,
5784 / 5784, 5786 / 5786 Hz for keys 48 / 60 / 72 at every R up to 30 (lift 3–33 dB, instrument and model within
0.7 dB); at R 15–17, where the peak lifts its lines by 0.1–2.7 dB only, the strongest-lifted line differs at times.
With flat EQ, a square at R = 30 the peak sits where the model puts it: the 2.1 semitones of take t2a (recorded 2026-11-29, square,
R 30, EQ not flat) do not come from the resonance constants. Not an open point.

**L:043C (half the resonance off the level)**: the level (rms) against R = 0–2 falls in steps of 0.375 dB at every even
R (R = 2: −0.25 / −0.25 / −0.30 dB from the mean of R = 0–2 for keys 48 / 60 / 72; one level step = 1/16 octave), and the
resonance adds less than that back: R = 30 −5.07 / −4.68 / −3.96 dB on the instrument (model −5.28 / −5.03 / −4.52; the
analog response is not taken out of the rms, which the higher peak of key 72 shows). **The reduction does not keep
the level** for this patch: it takes 15 steps (5.6 dB) off at R = 30, the resonance gives back 0.5–1.6 dB. It is the
firmware's choice, not a balance of the gain constant; the instrument and the model agree on it to 0.04 dB up to R 22.

Re-running the analysis:
```
cd RESONANCE        # your copy of the capture set 2026-12-02/resonance
python3 PATH/TO/model/tools/la32/resgain.py fit res.txt --hw res_hw1.wav res_hw2.wav res_hw3.wav --emu res_emu.wav \
    --pert lo=res_pert_lo.wav hi=res_pert_hi.wav dbl=res_pert_dbl.wav half=res_pert_half.wav --move 0.02
```
A new take: `res.txt` played on the instrument over MIDI with the audio recorded, after `save.txt` and with `restore.txt` at the end; a render with
other constants needs a scratch build (`step0/la32_resrom_scratch.diff`, `step0/pemu.py`).
