#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which instruction wrote each LA32 word: build/d550emu's --la32-log with --la32-log-pc, and its --trace for the text.

  la32who.py SCRIPT --from T0 --to T1 [--seconds N] [--partial P ...] [--pitch] [--smooth] [--keep DIR]
             [--watch ADDR[:COND] ...]

SCRIPT is a MIDI script for --midi-in (fw/cov/*.txt, or one of your own). The emulator runs for N seconds (default:
T1 + 0.5); the trace goes through a FIFO, of which only the stores into the LA32 are kept, so a long run costs
time but no disk. Output for the window T0 ... T1 (seconds), in time order:

  time[s]  FILE pNN = WORD  meaning                      VIEW:ADDR  instruction (the one that wrote the high byte)
  time[s]  STATUS xx        meaning                      L:0BB7     the interrupt handler's read of E000 (time of
                                                                     the write that follows it)

PITCH (file 3) and SMOOTH (file 5) words are rewritten all the time by the per-pass update; they are left out
unless --pitch / --smooth is given. --partial limits the list to these LA32 partial numbers (0-31).

--watch ADDR (hex, an address below 8000H; repeatable) adds a line for every execution of the instruction at ADDR
inside the window: the registers the trace shows *after* it (A, X, BC, DE, HL of the bank in force), at the time of
the next LA32 store. For reading a RAM cell at the place the firmware reads it: --watch 0DE5 shows in A what
`MOV A,W_CB90[B]` at L:0DE5 loaded. ADDR:REG=HEX (e.g. 0DE5:BC=0000, compared with the registers *before* the
instruction, as a prefix: BC=00 matches B = 00) keeps only the executions with that register value.

Where each word comes from: the emulator's --la32-log-pc writes the address of the accessing
instruction, VIEW:ADDR, as a fourth column of the LA32 log and logs the reads of the status too. The writer and the
status bytes are taken from there: no guess. The trace (through a FIFO) adds the instruction's text, and the
registers for --watch. Log and trace are joined by sequence and the join is checked at every byte: each store into
E000-E7FF found in the trace (`MOV [HL],A`, `[HL+]`, `[HL-]`, `[HL+nnH]`, `nnnnH[HL]`, the same with DE,
`nnnnH[B]`, `!addr16`) must have the address and the register offset of the next line of the log, and none may be
left over; the tool stops otherwise. A store through `[saddrp]` has no address in its trace line: it is an LA32
store exactly if the log's next line names its instruction (the interrupt handler's pointer la32_int_ptr, FE7C).
The emulator is evidence for which code runs and what it writes, nothing more: the meaning comes from the code.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import la32log                                                       # noqa: E402

EMU = os.path.join(ROOT, 'build', 'd550emu')
EPROM = os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin')
IROM = os.path.join(ROOT, 'roms', 'firmware', 'upd78312-irom.bin')


RE_STORE = re.compile(r'^MOV +(\[(HL|DE)[+-]?\]|\[(HL|DE)\+([0-9A-F]+)H?\]|([0-9A-F]+)H?\[(HL|DE|A|B)\]|!([0-9A-F]+)H|\[0FE[0-9A-F]{2}H\]),A$')


def la32_offset(a):
    return (a & 0x3f) | ((a >> 8) & 7) << 6                         # docs/hardware.md: LA32 A6-8 = CPU A8-10


def read_trace(path, t0, t1, out, watch=None):
    """Every candidate for an LA32 store of the run as (pc, text, P0, register offset, or None for a store through
    [saddrp], whose target the trace line does not show); the watched instructions with the candidate index."""
    stores = out[0]
    watch = watch or {}
    seen = None
    with open(path) as f:
        for ln in f:
            if seen:
                out[2].append((len(stores), seen[0], seen[1], ln[ln.index(' A='):ln.index(' SP=')].strip()))
                seen = None
            if watch:
                wpc = int(ln[11:15], 16)
                if wpc in watch and all((' ' + c) in ln for c in watch[wpc]):
                    seen = (wpc, ' '.join(ln[16:44].split()))
            pc = int(ln[11:15], 16)
            text = ln[16:44]
            if text[0] != 'M' or text[4] == 'W':
                continue
            m = RE_STORE.match(' '.join(text.split()))
            if not m:
                continue
            def reg(r):
                if r == 'A':
                    i = ln.index(' A=') + 3
                    return int(ln[i:i + 2], 16)
                if r == 'B':
                    i = ln.index(' BC=') + 4
                    return int(ln[i:i + 2], 16)
                i = ln.index(' %s=' % r) + 4
                return int(ln[i:i + 4], 16)
            if m.group(2):
                ad = reg(m.group(2))
            elif m.group(3):
                ad = (reg(m.group(3)) + int(m.group(4), 16)) & 0xffff
            elif m.group(6):
                ad = (reg(m.group(6)) + int(m.group(5), 16)) & 0xffff
            elif m.group(7):
                ad = int(m.group(7), 16)
            else:
                ad = None                                            # [saddrp]: decided by the log's column
            if ad is not None and not 0xe000 <= ad <= 0xe7ff:
                continue
            i = ln.index(' P0=') + 4
            stores.append((pc, ' '.join(text.split()), int(ln[i:i + 2], 16), None if ad is None else la32_offset(ad)))


def status_text(v):
    if v & 0x80:
        return 'ramp of file %d, partial %d arrived' % ((v >> 5 & 1) * 2, v & 31)
    return 'PCM partial %d: end of wave (bit 5 = %d)' % ((v - 1) & 31, v >> 5 & 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('script')
    ap.add_argument('--from', dest='t0', type=float, required=True)
    ap.add_argument('--to', dest='t1', type=float, required=True)
    ap.add_argument('--seconds', type=float)
    ap.add_argument('--partial', type=int, action='append')
    ap.add_argument('--pitch', action='store_true')
    ap.add_argument('--smooth', action='store_true')
    ap.add_argument('--keep', help='keep the LA32 log in this directory')
    ap.add_argument('--watch', action='append', default=[], metavar='ADDR[:REG=HEX]',
                    help='also list the registers after every execution of the instruction at ADDR (see above)')
    a = ap.parse_args()
    watch = {}
    for w in a.watch:
        ad, _, cond = w.partition(':')
        watch.setdefault(int(ad, 16), [])
        if cond:
            watch[int(ad, 16)].append(cond)
    with tempfile.TemporaryDirectory() as d:
        fifo, log = os.path.join(d, 'trace'), os.path.join(a.keep or d, 'la32.log')
        os.mkfifo(fifo)
        got = ([], [], [])
        th = threading.Thread(target=read_trace, args=(fifo, a.t0, a.t1, got, watch))
        th.start()
        r = subprocess.run([EMU, '--irom', IROM, '--eprom', EPROM, '--seconds', str(a.seconds or a.t1 + 0.5),
                            '--midi-in', a.script, '--trace', fifo, '--la32-log', log, '--la32-log-pc'],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        th.join()
        if r.returncode:
            sys.exit('d550emu failed: ' + r.stderr[-400:])
        stores, _, watched = got
        lines = [ln.split() for ln in open(log)]
        rows, lo = [], {}
        c, at = 0, {}                                                # next candidate; candidate index -> log line
        for n, (tu, off, v, who) in enumerate(lines):
            t, v = float(tu) / 1e6, int(v, 16)
            if off == 'RD':                                          # a read: the interrupt status
                if a.t0 <= t <= a.t1:
                    rows.append((t, n, 'STATUS %02X' % v, status_text(v), who, 'read'))
                continue
            off, wpc = int(off, 16), int(who.split(':')[1], 16)
            while c < len(stores) and stores[c][3] is None and stores[c][0] != wpc:
                c += 1                                               # a store through [saddrp] to somewhere else
            if c == len(stores) or stores[c][0] != wpc or stores[c][3] not in (None, off):
                sys.exit('line %d of the LA32 log (%s us): %s writes offset %03X; the next store of the trace is %s. '
                         'The join is wrong, see the tool\'s head'
                         % (n + 1, tu, who, off, '%04X %s' % stores[c][:2] if c < len(stores) else 'missing'))
            pc, text, p0, _ = stores[c]
            at[c] = n
            c += 1
            if off < 0x1c0 and off & 1 == 0:
                lo[off] = v
                continue
            if not a.t0 <= t <= a.t1:
                continue
            if off >= 0x1c0:
                rows.append((t, n, 'control %03X = %02X' % (off, v), '', who, text))
                continue
            f, p = off >> 6, off >> 1 & 31
            if (f == 3 and not a.pitch) or (f == 5 and not a.smooth) or (a.partial and p not in a.partial):
                continue
            w = v << 8 | lo.get(off - 1, 0)
            rows.append((t, n, '%-5s p%02d = %04X' % (la32log.FILES.get(f, '?'), p, w), la32log.decode(f, w), who, text))
        left = [st for st in stores[c:] if st[3] is not None]
        if left:
            sys.exit('the trace has %d more stores at E000-E7FF than the LA32 log (first: %04X %s): the join is wrong'
                     % (len(left), left[0][0], left[0][1]))
        nxt, k = {}, None                                            # candidate index -> the log line of the next LA32 store
        for ci in range(len(stores), -1, -1):
            k = at.get(ci, k)
            nxt[ci] = k
        for ci, pc, text, regs in watched:
            n = nxt.get(ci)
            if n is not None and a.t0 <= float(lines[n][0]) / 1e6 <= a.t1:
                rows.append((float(lines[n][0]) / 1e6, n - 0.25, 'after L:%04X' % pc, regs, 'L:%04X' % pc, text))
        for t, _, what, meaning, where, text in sorted(rows):
            print('%10.6f  %-18s %-40s %-8s %s' % (t, what, meaning, where, text))


if __name__ == '__main__':
    main()
