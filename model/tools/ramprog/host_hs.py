# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""on the host: Roland handshake bulk transfer (WSD / DAT... / EOD, waiting for ACK) of the DT1 messages in a file"""
import sys, os, time, select
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'model', 'tools'))   # on the bench host: DIR/model/tools beside it (benchhost.py)
import hwcap
m = hwcap.Midi('/dev/snd/midiC1D0')
def msg(cmd, body):
    return bytes([0xf0, 0x41, 0, 0x14, cmd] + body + [-sum(body) & 0x7f, 0xf7])
def wait(timeout=2.0):
    """first complete Roland SysEx message within timeout (active sensing ignored)"""
    buf = b''; end = time.time() + timeout
    while time.time() < end:
        if select.select([m.fd], [], [], 0.05)[0]:
            buf += bytes(c for c in os.read(m.fd, 4096) if c < 0xf8)
            s = buf.find(b'\xf0'); e = buf.find(b'\xf7', s)
            if s >= 0 and e > s:
                g = buf[s:e + 1]
                if len(g) >= 5 and g[1] == 0x41:
                    return [g]
                buf = buf[e + 1:]
    return []
data = [g for g in hwcap.sysex_messages(open(sys.argv[1], 'rb').read())]
first = data[0][5:8]; total = sum(len(g) - 10 for g in data)
size = [total >> 14 & 0x7f, total >> 7 & 0x7f, total & 0x7f]
m.drain_input()
m.send(msg(0x40, list(first) + size))
r = wait()
print('WSD ->', [hex(g[4]) for g in r])
if not r or r[0][4] != 0x43:
    sys.exit('no ACK for WSD')
for i, g in enumerate(data):
    m.send(msg(0x42, list(g[5:-2])))
    r = wait()
    if not r or r[0][4] != 0x43:
        print(f'packet {i}: answer', [g2.hex() for g2 in r]); sys.exit(1)
m.send(bytes([0xf0, 0x41, 0, 0x14, 0x45, 0xf7]))          # EOD has no data and no checksum
r = wait()
print('EOD ->', [hex(g[4]) for g in r], f'{len(data)} packets acknowledged')
