#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The D-550's chips through the CPU repository's monitor (fw/remon/remon.py, its Monitor and transports): replays of the
emulator's chip logs and the test of the monitor's chip handshakes in the emulator. Standard library only.

  remonchips.py --dev DEV fx FX.log                        replay the reverb / chorus writes of a d550emu --fx-log
  remonchips.py --dev DEV la32 LA32.log [--from S --to S]  replay the LA32 writes of a d550emu --la32-log (no timing)
  remonchips.py --emu [--emu-arg=OPT ...] fx | la32 ...    the same against the emulator ($SYS_EMU) running the monitor
  remonchips.py test-emu                                   the poke handshakes on the emulator's chorus, reverb port and
                                                           LA32, as the emulator logs the writes (make check-remon)

On the bench host the file lies beside remon.py (model/tools/ramprog/chsetup.sh copies both)."""
import argparse
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    import cpuroot                                      # noqa: E402  the CPU tree's place (model/tools/cpuroot.py)
    sys.path.insert(0, cpuroot.cpu('fw', 'remon'))
except ImportError:                                     # the bench host: remon.py lies beside this file
    pass
import remon as R                                       # noqa: E402


def fx_pairs(path):
    """the writes of a d550emu --fx-log: 'reverb RR b1 b2 b3 b4' -> F800..F804, 'chorus A=VV' -> F00A"""
    pairs = []
    for line in open(path):
        m = re.match(r'\s*\d+ reverb ((?:[0-9A-F]{2} ?){5})', line)
        if m:
            pairs += [(0xf800 + i, int(b, 16)) for i, b in enumerate(m.group(1).split())]
        m = re.match(r'\s*\d+ chorus (\d)=([0-9A-F]{2})', line)
        if m:
            pairs.append((0xf000 + int(m.group(1)), int(m.group(2), 16)))
    return pairs


def la32_pairs(path, t0=None, t1=None):
    """the writes of a d550emu --la32-log ('<microseconds> <offset> <value>'): CPU address E000 + (off & 3F) + (off >> 6 << 8)"""
    pairs = []
    for line in open(path):
        f = line.split()
        if len(f) != 3:
            continue
        t, off, v = float(f[0]) / 1e6, int(f[1], 16), int(f[2], 16)
        if (t0 is None or t >= t0) and (t1 is None or t < t1):
            pairs.append((0xe000 | (off & 0x3f) | (off >> 6) << 8, v))
    return pairs


def test_emu():
    """the monitor's poke handshakes on the emulator's chips: a chorus register, two reverb words, one LA32 word"""
    fails = 0

    def check(name, ok, info=''):
        nonlocal fails
        fails += not ok
        print(f'{"ok  " if ok else "FAIL"} {name}{" " + info if info else ""}')
    with tempfile.TemporaryDirectory() as d:
        mon = R.Monitor(R.Emulator(extra=['--fx-log', d + '/fx.txt', '--la32-log', d + '/la32.txt']))
        tmo, res, last = mon.poke([(0xf007, 0x90), (0xf000, 0x01), (0xf001, 0x23),
                                   (0xf800, 0x12), (0xf801, 0x34), (0xf802, 0x12), (0xf803, 0x78), (0xf804, 0x56),
                                   (0xf800, 0x13), (0xf801, 0x01), (0xf802, 0x02), (0xf803, 0x03), (0xf804, 0x44),
                                   (0xe100, 0xcd), (0xe101, 0xab)])      # LA32 offset 040/041 (A8-10 = offset bits 6-8)
        fx = open(d + '/fx.txt').read()
        la = open(d + '/la32.txt').read()
        check('chorus writes', all(x in fx for x in ('chorus 7=90', 'chorus 0=01', 'chorus 1=23')))
        check('reverb words', 'reverb 12 34 12 78 56' in fx and 'reverb 13 01 02 03 44' in fx)
        check('reverb handshake', tmo == 0 and res == 0, f'timeouts {tmo}, resends {res}, last F9BF {last:02X}')
        check('LA32 write', ' 040 CD' in la and ' 041 AB' in la)
        pairs = fx_pairs(d + '/fx.txt')
        check('fx-log parser', len(pairs) == 13 and pairs[3] == (0xf800, 0x12))
    print('all passed' if not fails else f'{fails} FAILED')
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dev', help='raw MIDI device')
    ap.add_argument('--emu', action='store_true', help='run against the emulator ($SYS_EMU) with the monitor image')
    ap.add_argument('--emu-arg', action='append', default=[], help='extra emulator option')
    ap.add_argument('--timeout', type=float, default=2.0, help='seconds to wait for a reply')
    ap.add_argument('cmd', choices=['fx', 'la32', 'test-emu'])
    ap.add_argument('args', nargs='*')
    ap.add_argument('--from', dest='t0', type=float)
    ap.add_argument('--to', dest='t1', type=float)
    a = ap.parse_args()
    if a.cmd == 'test-emu':
        return test_emu()
    if not a.emu and not a.dev:
        ap.error('--dev or --emu')
    mon = R.Monitor(R.Emulator(extra=a.emu_arg) if a.emu else R.Device(a.dev, a.timeout))
    pairs = fx_pairs(a.args[0]) if a.cmd == 'fx' else la32_pairs(a.args[0], a.t0, a.t1)
    try:
        tmo, res, last = mon.poke(pairs)
    except R.MonError as e:
        sys.exit(f'error: {e}')
    print(f'{len(pairs)} writes; handshake timeouts {tmo}, reverb resend requests {res}, last F9BF {last:02X}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
