#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Live level meter for the A/B bench (runs on the bench host; needs arecord and numpy): the four inputs of the audio
interface (1, 2 = D-550 L, R; 3, 4 = clone L, R) twice a second, RMS and peak in dBFS, and the clone less the D-550
per side: turn the interface's gain knobs until both differences are near 0 and the peaks leave headroom.

  abmeter.py [--dev hw:1,0] [--tone FILE --midi /dev/snd/midiC1D0] [--key 60] [--seconds N]

--tone FILE: a file of MIDI bytes (the calibration patch as DT1 messages, model/tools/abmeter.py mktone) sent first,
one message per 40 ms; then the key is held (velocity 100, channel 1) until the meter ends (Ctrl-C or --seconds), and
released. Without --tone nothing is sent: the meter only listens.

  abmeter.py mktone SCRIPT OUT     (on the development machine, from the repository's root) the DT1 messages of a
                                    script of model/tools/tonecheck.py (the lines in front of its first note) as bytes
"""
import os
import subprocess
import sys
import time

RATE = 48000


def mktone(script, out):
    b = bytearray()
    for ln in open(script):
        f = ln.split('#')[0].split()
        if len(f) < 2:
            continue
        if f[1].startswith('@'):
            b += open(f[1][1:], 'rb').read()
        elif f[1].upper() == 'F0':
            b += bytes(int(x, 16) for x in f[1:])
        else:
            break
    open(out, 'wb').write(b)
    print(f'{out}: {len(b)} bytes, {b.count(0xf7)} messages')


def send(midi, data):
    with open(midi, 'wb', buffering=0) as m:
        m.write(data)


def main():
    a = sys.argv[1:]
    if a[:1] == ['mktone']:
        return mktone(a[1], a[2])
    import numpy as np

    def opt(name, default=None):
        return a[a.index(name) + 1] if name in a else default
    dev, tone, midi = opt('--dev', 'hw:1,0'), opt('--tone'), opt('--midi', '/dev/snd/midiC1D0')
    key, secs = int(opt('--key', '60')), float(opt('--seconds', '0'))
    if tone:
        for msg in open(tone, 'rb').read().split(b'\xf7'):
            if msg:
                send(midi, msg + b'\xf7')
                time.sleep(0.04)
        time.sleep(0.3)
        send(midi, bytes([0x90, key, 100]))
    rec = subprocess.Popen(['arecord', '-q', '-t', 'raw', '-D', dev, '-c', '4', '-f', 'S32_LE', '-r', str(RATE)],
                           stdout=subprocess.PIPE)
    n = RATE // 2
    t0 = time.time()
    print('          D-550 L   D-550 R   clone L   clone R  |  clone - D-550: L        R      (dBFS; rms / peak)')
    try:
        while not secs or time.time() - t0 < secs:
            buf = rec.stdout.read(n * 16)
            if len(buf) < n * 16:
                sys.exit('\narecord does not deliver')
            x = np.frombuffer(buf, dtype='<i4').reshape(-1, 4).astype(np.float64) / 2 ** 31
            x = x - x.mean(axis=0)
            rms = 20 * np.log10(np.maximum(np.sqrt((x ** 2).mean(axis=0)), 1e-9))
            pk = 20 * np.log10(np.maximum(np.abs(x).max(axis=0), 1e-9))
            clip = ' CLIP' if pk.max() > -0.3 else ''
            sys.stdout.write('\rrms/peak ' + '  '.join('%5.1f/%5.1f' % (rms[i], pk[i]) for i in range(4))
                             + '  |  %+6.2f   %+6.2f %s   ' % (rms[2] - rms[0], rms[3] - rms[1], clip))
            sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        rec.terminate()
        if tone:
            send(midi, bytes([0x80, key, 0]))
        print()


if __name__ == '__main__':
    main()
