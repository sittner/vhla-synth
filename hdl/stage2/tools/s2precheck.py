#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The preamble routine's writes against the reference's script (hdl/stage2/README.md 7.4): build/hdl/stage2/s2pre.bin
run in the emulator (build/d550emu with the monitor, `write` + `call` through fw/remon/remon.py's emulator link) with its
run-and-wait polls made empty (the emulator has no stage-2 test block: FD04 reads FFH there), its LA32 write log
(--la32-log) compared byte for byte, in order, with stage2test.py's pre_script (the writes the reference takes). The check found
that the routine took `inc r7` for H (78K/3: R7 is in RP3; HL is RP7) and wrote every file to file 0.

  s2precheck.py          exit 0 when the routine writes exactly the script's bytes in its order"""
import os
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import cpuroot  # noqa: E402  the CPU tree's place
sys.path.insert(0, cpuroot.cpu('fw', 'remon'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import remon  # noqa: E402
import stage2test  # noqa: E402

POLL = bytes.fromhex('80F8')                 # bnz $rw (the run-and-wait loop's branch back): made two NOPs


def main():
    img = bytearray(open(stage2test.PRE, 'rb').read().rstrip(b'\0'))
    if img.count(POLL) != 1:
        print(f's2precheck: the poll branch {POLL.hex()} occurs {img.count(POLL)} times in s2pre.bin (must be once)')
        return 1
    i = img.find(POLL)
    img[i:i + 2] = b'\x00\x00'
    with tempfile.TemporaryDirectory() as td:
        log = os.path.join(td, 'la32.log')
        emu = remon.Emulator(extra=['--la32-log', log])
        emu.call_time = 0.2
        mon = remon.Monitor(emu)
        emu.session = os.path.join(td, 'session')
        mon.write(0xC000, bytes(img), block=64)
        mon.call(0xC000)
        got = []
        for ln in open(log):
            f = ln.split()
            if len(f) == 3 and f[0] != 'RD':
                got.append((int(f[1], 16), int(f[2], 16)))
    want = []
    for ln in stage2test.pre_script():
        f = ln.split()
        if f[0] == 'b':
            want.append((int(f[1], 16), int(f[2], 16)))
    bad = [k for k in range(max(len(got), len(want))) if k >= len(got) or k >= len(want) or got[k] != want[k]]
    print(f's2precheck: the routine wrote {len(got)} bytes to the LA32, the script has {len(want)}; '
          + ('equal, in order' if not bad else f'first difference at write {bad[0]}: routine '
             f'{got[bad[0]] if bad[0] < len(got) else None}, script {want[bad[0]] if bad[0] < len(want) else None}'))
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
