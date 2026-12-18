#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Roland D-50 / D-550 PCM ROM decoder.

Decodes the LA32 PCM sample ROM to linear PCM, using the wave table in the
firmware to split it into the 100 named waveforms, and writes WAV files with
loop points (RIFF 'smpl' chunk) for the looped waves.

ROM image
    The PCM data is 512 KiB.  Accepted inputs:
      * one 512 KiB image (MAME 'd50'/'d550': tc534000 @ ic30, CRC e2aed2d9), or
      * two 256 KiB images A (ic30) + B (ic29) (MAME 'd50o'), or
      * two 512 KiB dumps of the 256 KiB chips read with a 4 Mbit setting
        (each half identical) -- the lower halves are used.

Sample format (same as MT-32, see Nuked-MT32 la32.cpp / Munt Synth.cpp)
    One sample = two bytes, even byte first:
      even: [7]=sign  [6:0]=m[12:6]
      odd : [7]=0 (unused, always 0 in this ROM) [6]=m[13] [5:0]=m[5:0]
    m is a 14-bit log-domain magnitude (larger = louder).  With m15 = m<<1 | odd[7]:
      linear = 2^(13 + (m15 - 32787)/2048)   (Munt's pcmSampleToLogSample+unlog)
    i.e. 2048 steps per octave, max approx +8136.

Wave table (firmware, all known versions D-50 2.22, D-550 1.01/1.02)
    0xfc00  100 x 6 chars   names
    0xff00  128 x u8        length code: bit3 = loop, bits[2:0] = n,
                            length = 2048 << n samples
    0xff80  128 x u8        start, = LA32 PCM address bits [19:12]
                            (ROM is mapped at LA32 byte address 0x40000..0xbffff,
                            so sample index = (start - 0x40) * 2048)
"""
import argparse
import json
import math
import os
import struct
import sys
import wave

PCM_SIZE = 0x80000
BLOCK = 2048            # samples per LA32 address block (4 KiB)
LA32_BASE = 0x40        # start byte of ROM in LA32 address space >> 12
SAMPLE_RATE = 32000     # LA32 output rate: 32.768 MHz / 1024

FW_NAMES, FW_LEN, FW_START, NWAVES = 0xfc00, 0xff00, 0xff80, 100


def load_pcm(paths):
    datas = [open(p, 'rb').read() for p in paths]
    parts = []
    for p, d in zip(paths, datas):
        if len(datas) == 2 and len(d) == PCM_SIZE:
            h = len(d) // 2
            if d[:h] != d[h:]:
                sys.exit(f'{p}: 512 KiB but halves differ; pass it as a single image')
            d = d[:h]
        parts.append(d)
    rom = b''.join(parts)
    if len(rom) != PCM_SIZE:
        sys.exit(f'PCM image must total {PCM_SIZE} bytes, got {len(rom)}')
    return rom


def decode(rom, gain=4.0):
    """Linear int16 samples (gain 4 maps LA32 14-bit range to 16 bit)."""
    lut = [round(2.0 ** (13 + (m - 32787) / 2048.0) * gain) for m in range(32768)]
    out = []
    for i in range(0, len(rom), 2):
        lo, hi = rom[i], rom[i + 1]
        m15 = ((hi >> 6) & 1) << 14 | (lo & 0x7f) << 7 | (hi & 0x3f) << 1 | (hi >> 7)
        v = lut[m15]
        out.append(-v if lo & 0x80 else v)
    return out


def read_wave_table(fw):
    if len(fw) != 0x10000:
        sys.exit('firmware image must be 64 KiB')
    waves = []
    for i in range(NWAVES):
        name = fw[FW_NAMES + 6 * i:FW_NAMES + 6 * i + 6].decode('ascii').rstrip()
        lc, st = fw[FW_LEN + i], fw[FW_START + i]
        if lc & 0xf0 or st < LA32_BASE:
            sys.exit(f'unexpected wave table entry {i}: len=0x{lc:02x} start=0x{st:02x}')
        waves.append(dict(
            num=i + 1, name=name, start_reg=st, len_code=lc,
            loop=bool(lc & 8),
            start=(st - LA32_BASE) * BLOCK,
            length=BLOCK << (lc & 7),
        ))
    return waves


def write_wav(path, samples, rate, loop=None):
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack(f'<{len(samples)}h', *samples))
    if loop is not None:   # append RIFF 'smpl' chunk with one forward loop
        start, end = loop
        smpl = struct.pack('<9I', 0, 0, round(1e9 / rate), 60, 0, 0, 0, 1, 0)
        smpl += struct.pack('<6I', 0, 0, start, end, 0, 0)
        with open(path, 'r+b') as f:
            f.seek(0, 2)
            f.write(b'smpl' + struct.pack('<I', len(smpl)) + smpl)
            size = f.tell()
            f.seek(4)
            f.write(struct.pack('<I', size - 8))


def safe(name):
    return ''.join(c if c.isalnum() or c in '-_' else '_' for c in name).strip('_') or 'wave'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('pcm', nargs='+', help='PCM ROM image(s): one 512K, or A(ic30) B(ic29)')
    ap.add_argument('--fw', help='firmware image (64 KiB) for the wave table')
    ap.add_argument('-o', '--out', default='build/pcm', help='output directory')
    ap.add_argument('--rate', type=int, default=SAMPLE_RATE)
    ap.add_argument('--repeat', type=int, default=1,
                    help='write looped waves N times (loop points still mark one cycle)')
    ap.add_argument('--raw', action='store_true', help='also write descrambled 16-bit LE raw (sign|m15)')
    a = ap.parse_args()

    rom = load_pcm(a.pcm)
    os.makedirs(a.out, exist_ok=True)
    lin = decode(rom)
    write_wav(os.path.join(a.out, 'full_rom.wav'), lin, a.rate)
    if a.raw:
        with open(os.path.join(a.out, 'pcm_sm15.raw'), 'wb') as f:
            for i in range(0, len(rom), 2):
                lo, hi = rom[i], rom[i + 1]
                m15 = ((hi >> 6) & 1) << 14 | (lo & 0x7f) << 7 | (hi & 0x3f) << 1 | (hi >> 7)
                f.write(struct.pack('<H', (lo & 0x80) << 8 | m15))
    print(f'wrote {a.out}/full_rom.wav ({len(lin)} samples)')

    if not a.fw:
        return
    waves = read_wave_table(open(a.fw, 'rb').read())
    for wv in waves:
        seg = lin[wv['start']:wv['start'] + wv['length']]
        if len(seg) != wv['length']:
            print(f"warning: wave {wv['num']} runs past ROM end", file=sys.stderr)
        fn = f"{wv['num']:03d}_{safe(wv['name'])}.wav"
        wv['file'] = fn
        if wv['loop']:
            write_wav(os.path.join(a.out, fn), seg * max(1, a.repeat), a.rate, loop=(0, len(seg) - 1))
        else:
            write_wav(os.path.join(a.out, fn), seg, a.rate)
        peak = max(abs(s) for s in seg)
        print(f"{wv['num']:3d} {wv['name']:6s} start 0x{wv['start']:05x} len {wv['length']:6d}"
              f" {'loop' if wv['loop'] else '    '} peak {peak:5d}  {fn}")
    with open(os.path.join(a.out, 'waves.json'), 'w') as f:
        json.dump(waves, f, indent=1)


if __name__ == '__main__':
    main()
