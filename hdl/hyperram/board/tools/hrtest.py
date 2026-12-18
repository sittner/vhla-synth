#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The HyperRAM board test's host side (hdl/hyperram/README.md 4): reads the report lines of board/memtest.vhd from the
UART (31 250 baud 8N1) or from a file (the simulation's log), judges them and prints a summary. Exit status 0 only if
every phase of every pass read was clean.

  hrtest.py --port /dev/ttyUSB0 [--passes 2] [--timeout 120] [--no-restart]
  hrtest.py --file memtest.log [--passes 1]

The port mode sends one byte first: the test starts again at INIT (the controller is not reset). With --no-restart it
listens from the next FILL line on (the passes run on by themselves) and needs no INIT line.
Rules: INIT shows ID0 = 0C83 (13 row bits, 9 column bits, ISSI: data sheet p. 17 - 18), CR0 = 8FFF (the controller's
value read back) and ERR = 0; every NV / CPU / MASK / WALK line ERR = 00000000; PCM and MIX lines ERR = 0 and
MISS = 0 (no PCM answer later than 74 / 73 clocks); every PASS line OK; a simulation log's DEVICE VIOLATIONS 0.
"""
import argparse
import re
import sys
import time


def judge(lines, passes, need_init=True):
    bad, seen, npass = [], set(), 0
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        w = ln.split()
        kv = dict(x.split('=', 1) for x in w if '=' in x)
        head = w[0]
        if ln.startswith('HYPERRAM TEST INIT'):
            seen.add('INIT')
            if kv.get('ID0') != '0C83' or kv.get('CR0') != '8FFF' or kv.get('ERR') != '0':
                bad.append(f'INIT: {ln}')
        elif head in ('NV', 'CPU', 'MASK', 'WALK', 'PCM', 'MIX'):
            seen.add(head)
            if int(kv.get('ERR', 'FFFFFFFF'), 16) != 0:
                bad.append(f'{head}: {ln}')
            if head in ('PCM', 'MIX') and int(kv.get('MISS', 'FFFF'), 16) != 0:
                bad.append(f'{head}: PCM deadline missed: {ln}')
            if head == 'PCM':
                print(f'  PCM: word 1 at most {int(kv["MAX1"], 16)} clocks (74), word 2 {int(kv["MAX2"], 16)} (73)')
            if head == 'MIX':
                print(f'  MIX: PCM word 1 {int(kv["PCM1"], 16)}, word 2 {int(kv["PCM2"], 16)}, CPU read '
                      f'{int(kv["CPU"], 16)}, writer read {int(kv["NV"], 16)} clocks at most')
        elif head == 'FILL':
            seen.add('FILL')
        elif head == 'PASS':
            npass += 1
            if 'OK' not in w:
                bad.append(f'PASS: {ln}')
        elif ln.startswith('DEVICE VIOLATIONS'):
            if int(w[2]) != 0:
                bad.append(ln)
        print(ln)
    missing = {'FILL', 'NV', 'PCM', 'CPU', 'MASK', 'MIX', 'WALK'} | ({'INIT'} if need_init else set())
    missing -= seen
    if missing:
        bad.append('phases missing: ' + ' '.join(sorted(missing)))
    if npass < passes:
        bad.append(f'{npass} PASS lines, {passes} wanted')
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port')
    ap.add_argument('--file')
    ap.add_argument('--passes', type=int, default=1)
    ap.add_argument('--timeout', type=float, default=120.0)
    ap.add_argument('--no-restart', action='store_true')
    a = ap.parse_args()
    if a.file:
        lines = open(a.file).read().splitlines()
    elif a.port:
        import serial
        s = serial.Serial(a.port, 31250, timeout=1.0)
        if not a.no_restart:
            s.reset_input_buffer()
            s.write(b'R')
        lines, buf, npass, t0 = [], b'', 0, time.time()
        started = False
        while npass < a.passes and time.time() - t0 < a.timeout:
            buf += s.read(256)
            while b'\n' in buf:
                ln, buf = buf.split(b'\n', 1)
                t = ln.decode('ascii', 'replace').strip()
                if t.startswith('HYPERRAM TEST INIT') or (a.no_restart and t.startswith('FILL')):
                    started = True
                if started:
                    lines.append(t)
                    if t.startswith('PASS'):
                        npass += 1
        s.close()
        if not started:
            print('hrtest: no report line seen (UART wiring, baud rate, the bitstream loaded?)')
    else:
        ap.error('--port or --file')
    bad = judge(lines, a.passes, need_init=not (a.port and a.no_restart))
    for b in bad:
        print('FAIL', b)
    print('hrtest: ' + ('PASS' if not bad else f'FAIL ({len(bad)})'))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
