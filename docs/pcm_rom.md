<!-- Copyright (C) 2026 Sascha Ittner -->
<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# PCM ROM format (D-50 / D-550)

Tool: `model/tools/d50pcm.py` — decodes the ROM to WAV, one file per wave, with loop points.

```sh
model/tools/d50pcm.py PCM-A.bin PCM-B.bin --fw EPROM.bin -o build/pcm [--raw] [--repeat N]
```

`PCM-A.bin` and `PCM-B.bin` are your own dumps of the two PCM ROMs (IC30 and IC29), `EPROM.bin` your own dump of the
D-550's firmware EPROM (v1.02); none of them is part of this repository.

## ROM images
- Our dumps are 512 KiB each, but each one is a **256 KiB chip read twice** (both halves are the same).
  - Lower half of A (ic30) = MAME `d50o` `tc532000p-7469` (CRC `1461c0fb`).
  - Lower half of B (ic29) = MAME `d50o` `tc532000p-7470` (CRC `e50599bf`).
- A[0:256K] + B[0:256K] = MAME `d50`/`d550` single `tc534000` image (CRC `e2aed2d9`, SHA-1 `e9f5b38b…`). ✔
- Firmware dumps D-50 v2.22 and D-550 v1.01 and v1.02 match MAME. ✔

## Sample word
The ROM uses the same layout as the MT-32, with no address or data scrambling. A smoothness test confirmed this: every address-bit swap or byte-order swap made the decoded signal rougher.

| byte | bit 7 | bit 6 | bits 5..0 |
|---|---|---|---|
| even | sign | m[12] | m[11:6] |
| odd  | 0 (unused, always 0) | m[13] | m[5:0] |

`m` is a 14-bit **log** magnitude (larger = louder; 1024 steps per octave). Linear output (Munt):
`lin = 2^(13 + (2m − 32787)/2048)`, max ≈ 8136. Negative sign gives −lin.
The die-exact conversion (`calc_pow` with `powrom`/`powdrom`, plus the log-domain envelope add) is in
Nuked-MT32 `la32.cpp`. The Python tool uses the float formula and is accurate enough for listening, but it is **not bit-exact**.

## Wave table in firmware
The table is identical in D-50 v2.22 and D-550 v1.01/v1.02, apart from one byte (see below).

| addr | size | content |
|---|---|---|
| `0xfc00` | 100 × 6 chars | wave names (`Marmba`, `Vibes `, …, `Loop24`) |
| `0xff00` | 128 × u8 | bit 3 = loop; bits 2..0 = n; length = 2048 << n samples |
| `0xff80` | 128 × u8 | start = LA32 PCM address bits 19..12 |

- Start values run from `0x40` to `0xb8`. So the 512 KiB ROM sits at **LA32 byte addresses `0x40000–0xbffff`**: ic30 at `0x4xxxx–0x7xxxx`, ic29 at `0x8xxxx–0xbxxxx` (bit 7 of the register is LA32 address bit 19, as in Nuked's `base_h & 0x80`).
  Sample index = (start − 0x40) × 2048.
- Every wave is a power of two in length, ≥ 2048 samples. All but one start at a multiple of their own length. This fits the LA32's address generation as Nuked models it: `addr = (base & mask) | (phase & ~mask)`, i.e. the high bits come from the base register and the low bits from the phase counter.
  - **Exception: Loop19** (start `0x42` = sample 0x1000, length 32768). If the address really is OR'd as above, the hardware plays samples 0x0000–0x7fff, not 0x1000–0x8fff. The tool currently exports it from 0x1000. **To verify on the D-550.**
- Waves 1–47 are one-shots. Waves 48–76 are single-cycle or short loops. Waves 77–100 are loops over parts of the other waves, up to 64 K samples (e.g. Loop22 = 0x10000–0x1ffff).
- **Difference between versions:** D-550 v1.02 has length code 0 (2048 samples) for wave 1 Marimba; D-50 v2.22 and D-550 v1.01 have 1 (4096 samples).
- Nominal playback rate is 32 kHz (32.768 MHz / 1024). The root key or pitch of each wave has not been found in the firmware yet.

## Open questions
- Where the per-wave pitch / root-key data lives in the firmware (the MT-32 keeps it in the same table).
- Bytes 100–127 of both tables are padding (`0x08` / `0xa4…0xb8`). Check whether the firmware ever indexes them.
