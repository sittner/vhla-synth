#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The board gate of the first-stage design (hdl/stage1/README.md 9; decided: the volume of
the stage-1 checks runs on the board). Run with the TE0890 attached,
the serial adapter on J2, and the configuration flash holding the build's flash_full.mcs (the bitstream and the
good data area); after any flash program or verify Vivado's programming core is in the FPGA: this tool reboots from the
flash itself before it tests (make boot-fpga-reboot).

  board.py gate [--port P] [--soak N]
      1. reboot from the flash, stage1test.py --port P --soak N (default 50): the boot registers, the HyperRAM windows
         in every traffic mode and card state, the whole mask ROM's CRC, the LCD, INTE1
      2. the instruction tests: fw/itest/itest.py run chip:batches.json --serial P, then fw/itest/triage.py gate against
         the chip's results with fw/itest/exceptions.txt
      3. the failure boots: each data image (wrong magic, a mask ROM bit in the flash, the EPROM entry absent, blank)
         written with make boot-flash-data, a reboot, MIDI OUT read for 6 s: F0 7D 42 0n F7 with n = 3, 7, 6, 3; then
         flash_data written back and verified, a reboot, stage1test.py without a soak
      one line per step; PASS when every step passed, exit 1 on any failure
  board.py failboots [--port P]     step 3 alone (each image's verdict)
"""
import argparse
import datetime
import hashlib
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
# Vivado's hardware manager needs about 130 MB of temporary space: VIVADO_TMP (the Makefile's, local.mk), else build/tmp
ENV = dict(os.environ, TMPDIR=os.environ.get('VIVADO_TMP', os.path.join(ROOT, 'build', 'tmp')))
FAILS = [('flash_data_magic', 3, 'the directory\'s magic wrong'), ('flash_data_crc', 7, 'a mask ROM bit in the flash'),
         ('flash_data_noeprom', 6, 'the EPROM\'s entry absent'), ('flash_data_blank', 3, 'the data area blank')]
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))


def sh(cmd, quiet=False):
    p = subprocess.run(cmd, cwd=ROOT, env=ENV, capture_output=True, text=True, shell=isinstance(cmd, str))
    if not quiet:
        sys.stdout.write(p.stdout[-3000:])
    return p.returncode, p.stdout + p.stderr


def sha(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest() if os.path.exists(path) else 'missing'


def wait_hw():
    """no hw_server left from the step before (Vivado's ends after its disconnect)"""
    for _ in range(40):
        if subprocess.run(['pgrep', '-x', 'hw_server'], capture_output=True).returncode:
            return
        time.sleep(1)


def reboot():
    wait_hw()
    rc, out = sh('make boot-fpga-reboot', quiet=True)
    ok = rc == 0 and 'DONE = 1' in out
    print(f'board: reboot from the flash: {"DONE = 1" if ok else "FAILED"}', flush=True)
    if not ok:                                           # the FPGA then holds whatever it held before: no result
        sys.exit('board: FAIL: the reboot from the flash failed; nothing was judged '
                 '(a result would not be attributable to the flash\'s design)')
    time.sleep(1.0)                                      # the boot: 0.46 s to done
    return ok


def listen(port, secs=6.0, stop=None):
    """the serial port's bytes for `secs` seconds, or with `stop` (a threading.Event) until it is set"""
    import serial
    s = serial.Serial(port, 31250, timeout=0.2)
    s.reset_input_buffer()
    t, b = time.time(), b''
    while (not stop.is_set()) if stop is not None else (time.time() - t < secs):
        b += s.read(256)
    s.close()
    return b


def stage1test(port, soak=0, stop=False):
    cmd = [sys.executable, os.path.join(HERE, 'stage1test.py'), '--port', port] + (['--soak', str(soak)] if soak else []) \
        + (['--stop'] if stop else [])
    rc, out = sh(cmd, quiet=True)
    v = [ln for ln in out.splitlines() if ln.startswith('stage1test: ')]
    fails = [ln.strip() for ln in out.splitlines() if ln.strip().startswith('FAIL')]
    return rc, (v[0] if v else 'stage1test: no verdict'), fails


def failboots(port):
    lines, ok = [], True
    for img, n, what in FAILS:
        wait_hw()
        rc, out = sh(f'make FLASH_DATA={img} boot-flash-data', quiet=True)
        if rc:
            lines.append(f'failure boot {img}: the flash write failed'); ok = False
            continue
        reboot()
        b = listen(port)
        want = bytes([0xF0, 0x7D, 0x42, n, 0xF7])
        good = want in b
        ok &= good
        lines.append(f'failure boot {img} ({what}): MIDI OUT {b[:10].hex(" ")} ({len(b)} bytes in 6 s), expected '
                     f'{want.hex(" ")}: {"PASS" if good else "FAIL"}')
        print(lines[-1], flush=True)
    wait_hw()
    rc, _ = sh('make FLASH_DATA=flash_data boot-flash-data', quiet=True)
    wait_hw()
    rc2, out = sh('make FLASH_DATA=flash_data boot-flash-verify', quiet=True)
    good = rc == 0 and rc2 == 0
    ok &= good
    lines.append(f'flash_data written back and verified: {"PASS" if good else "FAIL"}')
    print(lines[-1], flush=True)
    reboot()
    rc, v, fails = stage1test(port)
    ok &= rc == 0
    lines.append(f'after the restore: {v}')
    print(lines[-1], flush=True)
    return ok, lines


def gate(a):
    lines, ok = [], True
    reboot()
    rc, v, fails = stage1test(a.port, a.soak)
    ok &= rc == 0
    lines.append(f'{v} (soak {a.soak})' + ''.join(f'; {f}' for f in fails[:5]))
    print(lines[-1], flush=True)
    import cpuroot
    sys.path.insert(0, cpuroot.cpu('fw', 'itest'))
    import triage
    res = os.path.join(ROOT, 'build', 'itest', 'res_board.json')
    os.makedirs(os.path.dirname(res), exist_ok=True)
    rc, out = sh([sys.executable, cpuroot.cpu('fw', 'itest', 'itest.py'), 'run', triage.chip_path('chip:batches.json'), '--serial', a.port,
                  '-o', res], quiet=True)
    rc2, out2 = sh([sys.executable, cpuroot.cpu('fw', 'itest', 'triage.py'), 'gate', 'chip:batches.json', res, 'chip:res_dev.json'],
                   quiet=True)
    v = [ln for ln in out2.splitlines() if ln.startswith('itest gate: ')]
    ok &= rc == 0 and rc2 == 0
    lines.append(' / '.join(v) if rc == 0 else f'itest run failed: {out[-300:]}')
    print(lines[-1], flush=True)
    good, fl = failboots(a.port)
    ok &= good
    lines += fl
    if not ok:
        print('board: FAIL')
        return 1
    print('board: PASS')
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=('gate', 'failboots'))
    ap.add_argument('--port', default='/dev/ttyUSB0')
    ap.add_argument('--soak', type=int, default=50)
    a = ap.parse_args()
    os.makedirs(ENV['TMPDIR'], exist_ok=True)
    if a.cmd == 'gate':
        return gate(a)
    ok, _ = failboots(a.port)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
