#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""What the board tools share (s5board.py, hdl/stage1/tools/board.py): a make target run with Vivado's temporary folder
set, the reboot from the configuration flash, the MIDI OUT listener, and the failure images with the code each boot must
send (the Makefile's boot-flash-images and build/boot/flash_s1_*.bin). Imported only."""
import hashlib
import os
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
# Vivado's hardware manager needs about 130 MB of temporary space: VIVADO_TMP (the Makefile's, local.mk), else build/tmp
ENV = dict(os.environ, TMPDIR=os.environ.get('VIVADO_TMP', os.path.join(ROOT, 'build', 'tmp')))
FAILS = [('flash_data_magic', 3, 'the directory\'s magic wrong'), ('flash_data_crc', 7, 'a mask ROM bit in the flash'),
         ('flash_data_noeprom', 6, 'the EPROM\'s entry absent'), ('flash_data_blank', 3, 'the data area blank')]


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
