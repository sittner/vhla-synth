#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The quick check of stage2_test (hdl/stage2/README.md 7.4): tb/tb_s2test.vhd (the test block alone with a stand-in of
the LA32's words and the CPU's bus cycles) compiled and run with GHDL (mcode, seconds), its register reads judged
against what the registers must hold: the LA32's ce in free run and stepped mode, the run counts (exactly N frames,
FD04 bit 3 while pending or running), the CRC32 (zlib over the four words of every frame run, word 0 low byte first)
and the frame count, the buffer's words, the build identity, the /INT count. With --stale the planted fault of the
board plant 2 (the words taken one clock early) must show as the buffer one frame late and the CRC32 differing.

  s2unit.py [--stale]        exit 0 when every check holds (with --stale: when the fault shows as expected)"""
import os
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
SRC = [os.path.join(ROOT, 'hdl', 'la32', 'rtl', 'la32_gen_pkg.vhd'), os.path.join(ROOT, 'hdl', 'la32', 'rtl', 'la32_pkg.vhd'),
       os.path.join(ROOT, 'hdl', 'stage2', 'rtl', 'stage2_test.vhd'), os.path.join(ROOT, 'hdl', 'stage2', 'tb', 'tb_s2test.vhd')]


def words(n):
    """the stand-in's words of its frame n (tb_s2test.vhd)"""
    return (3 * n + 1, -5 * n, 7 * n - 100, 1000 - n) if n > 0 else (0, 0, 0, 0)


def run(stale):
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(['ghdl', '-a', '--std=08', '-frelaxed', f'--workdir={td}', *SRC], check=True, cwd=td, capture_output=True)
        subprocess.run(['ghdl', '-e', '--std=08', '-frelaxed', f'--workdir={td}', 'tb_s2test'], check=True, cwd=td,
                       capture_output=True)
        r = subprocess.run(['ghdl', '-r', '--std=08', '-frelaxed', f'--workdir={td}', 'tb_s2test',
                            f'-gSTALE={"true" if stale else "false"}', '--ieee-asserts=disable-at-0'],
                           cwd=td, capture_output=True, text=True)
    rd, ran = {}, []
    for ln in r.stdout.splitlines():
        f = ln.split()
        if f and f[0] == 'R':
            rd[f[1]] = [int(x, 16) for x in f[2:]]
        elif f and f[0] == 'M':
            ran.append(int(f[2]))
    return rd, ran, r.stdout


def main(stale):
    rd, ran, out = run(stale)
    n = bad = 0

    def check(ok, what):
        nonlocal n, bad
        n += 1
        if not ok:
            bad += 1
            print(f'  FAIL {what}')
        return ok
    if not check('id' in rd and len(ran) == 3, f'the bench did not run to its end: {out[-300:]}'):
        print(f's2unit: 0 / 1 checks'); return False

    def cap(name):
        d = rd[name]
        return d[0] | d[1] << 8 | d[2] << 16 | d[3] << 24, d[4] | d[5] << 8 | d[6] << 16, d[7] | d[8] << 8
    r0 = ran[0]
    right5 = [words(k) for k in range(r0 + 1, r0 + 6)]
    right8 = [words(k) for k in range(r0 + 1, r0 + 9)]
    late5 = [words(k - 1) for k in range(r0 + 1, r0 + 6)]   # the plant: the words of the frame before
    late8 = [words(k - 1) for k in range(r0 + 1, r0 + 9)]

    def crc(ws):
        return zlib.crc32(b''.join(struct.pack('<4h', *w) for w in ws))
    check(rd['free'][0] & 0x4B == 0x43, f'free run after reset: FD04 {rd["free"][0]:02X} (ce high, no run pending)')
    check(rd['stepped_reset'][0] & 0x48 == 0x00, f'stepped, the LA32 in reset: FD04 {rd["stepped_reset"][0]:02X} (ce low)')
    check(rd['idle'][0] & 0x48 == 0x00, f'stepped, no count: FD04 {rd["idle"][0]:02X}')
    check(cap('before') == (0, 0, 0) and ran[0] == r0, f'nothing captured before a count: {cap("before")}')
    check(rd['pending'][0] & 0x08 == 0x08, f'a count written: FD04 {rd["pending"][0]:02X} (bit 3: pending)')
    c5, f5, l5 = cap('after5')
    check(ran[1] - r0 == 5, f'a count of 5: the LA32 ran {ran[1] - r0} frames')
    check(f5 == 5 and l5 == 0, f'5 frames captured ({f5}), none left ({l5})')
    check(c5 == crc(late5 if stale else right5) and (c5 != crc(right5)) == stale,
          f'CRC32 after 5 frames {c5:08x}, the words\' {crc(right5):08x}, one frame late {crc(late5):08x}')
    c8, f8, l8 = cap('after8')
    check(ran[2] - r0 == 8 and f8 == 8 and l8 == 0, f'a second count of 3: ran {ran[2] - r0}, captured {f8}, left {l8}')
    check(c8 == crc(late8 if stale else right8) and (c8 != crc(right8)) == stale,
          f'CRC32 after 8 frames {c8:08x}, the words\' {crc(right8):08x}, one frame late {crc(late8):08x}')
    b = rd['buf']
    got = [b[2 * i] | b[2 * i + 1] << 8 for i in range(32)]
    got = [g - 0x10000 if g & 0x8000 else g for g in got]
    right = [x for w in [words(k) for k in range(r0 + 1, r0 + 9)] for x in w]
    late = [x for w in [words(k - 1) for k in range(r0 + 1, r0 + 9)] for x in w]
    if stale:
        check(got == late and got != right, f'the buffer one frame late (the plant): {got[:8]}')
    else:
        check(got == right, f'the buffer\'s 8 frames: {got[:8]} ..., expected {right[:8]} ...')
    check(rd['id'] == [0xD4, 0xC3, 0xB2, 0xA1], f'the build identity {rd["id"]}')
    check(rd['ints'] == [2], f'/INT falls {rd["ints"]} (2)')
    check(rd['freerun'][0] & 0x48 == 0x40, f'free run again: FD04 {rd["freerun"][0]:02X}')
    print(f's2unit{" --stale" if stale else ""}: {n - bad} / {n} checks' + (': the plant shows as expected' if stale and not bad
                                                                            else ''))
    return bad == 0


if __name__ == '__main__':
    sys.exit(0 if main('--stale' in sys.argv) else 1)
