# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""A serial port of the board for the full design's tools, on this machine or on another one over ssh.

  open_port(port, baud, timeout=None, read=True)
      port = /dev/ttyUSB0                 pyserial here
      port = ssh:HOST:/dev/...            the port on HOST (ssh HOST python3 with pyserial there): one ssh connection per
                                          open port, the bytes both ways unchanged over its stdin / stdout

Why: the PL2303 adapters passed through to the VM damage the 921 600 baud debug stream (hdl/vhla_synth/README.md 9); on the
bench Pi the captures are whole. The JTAG cable stays here, so only the two serial ports move.
The object has what the tools use of pyserial's: read(n) (at most n bytes; waits up to `timeout` s for the first),
write, flush, reset_input_buffer, close; and read_t(n): the same bytes as pieces [(arrival, bytes)], each stamped with the
host's time.monotonic() at which the reader thread got it from ssh (read_stamped(port, n) gives the same for a pyserial
port, stamped when its read returns: the gate times its session from the arrival of the firmware's START, not from the
moment a consumer got round to it; hdl/vhla_synth/README.md 6.4a). read=False opens the far port for writing only (a second open of a port
whose bytes another open reads: the far side then does not read it, so no byte goes the wrong way).
The far side answers one line "READY" when the port is open and its input thrown away; an error there ends open_port
with the far side's text.
"""
import collections
import subprocess
import sys
import threading
import time

# the far side: python3 -u -c BRIDGE DEV BAUD r|w  (stdin -> the port, the port -> stdout)
BRIDGE = r'''
import os, select, sys, serial
dev, baud, mode = sys.argv[1], int(sys.argv[2]), sys.argv[3]
s = serial.Serial(dev, baud, timeout=0)
s.reset_input_buffer()
o = sys.stdout.buffer
o.write(b"READY\n"); o.flush()
fi, fs = sys.stdin.fileno(), s.fileno()
while True:
    r, _, _ = select.select([fi] + ([fs] if mode == "r" else []), [], [], 1.0)
    if fs in r:
        d = s.read(65536)
        if d:
            o.write(d); o.flush()
    if fi in r:
        d = os.read(fi, 65536)
        if not d:
            break
        s.write(d); s.flush()
s.close()
'''


class RemotePort:
    def __init__(self, host, dev, baud, timeout=None, read=True):
        self.timeout = timeout
        self.name = f'ssh:{host}:{dev}'
        self.p = subprocess.Popen(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=15',
                                   host, 'python3', '-u', '-c', "'" + BRIDGE.replace("'", "'\\''") + "'", dev, str(baud),
                                   'r' if read else 'w'],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        first = self.p.stdout.readline()
        if first != b'READY\n':
            err = self.p.stderr.read().decode(errors='replace').strip()
            self.p.kill()
            raise OSError(f'{self.name}: the far side did not open the port: {err or first!r}')
        self.q = collections.deque()
        self.n = 0
        self.cv = threading.Condition()
        self.closed = False
        threading.Thread(target=self._rx, daemon=True).start()

    def _rx(self):
        while True:
            d = self.p.stdout.read(65536)
            with self.cv:
                if not d:
                    self.closed = True
                    self.cv.notify_all()
                    return
                self.q.append((time.monotonic(), d))       # stamped at arrival, before any consumer sees it
                self.n += len(d)
                self.cv.notify_all()

    def read_t(self, n=65536):
        """at most n bytes as pieces [(arrival, bytes)]; waits up to `timeout` s for the first"""
        with self.cv:
            if not self.n and not self.closed:
                self.cv.wait(self.timeout)
            out, got = [], 0
            while self.q and got < n:
                t, d = self.q.popleft()
                take = n - got
                out.append((t, d[:take]))
                got += len(out[-1][1])
                if len(d) > take:
                    self.q.appendleft((t, d[take:]))
            self.n -= got
            return out

    def read(self, n=1):
        return b''.join(d for t, d in self.read_t(n))

    def write(self, b):
        self.p.stdin.write(b)
        return len(b)

    def flush(self):
        self.p.stdin.flush()

    def reset_input_buffer(self):
        with self.cv:
            self.q.clear()
            self.n = 0

    def close(self):
        try:
            self.p.stdin.close()                         # the far side's end of file: it closes the port and ends
            self.p.wait(timeout=5)
        except Exception:                                # noqa: BLE001
            self.p.kill()


def read_stamped(port, n=65536):
    """[(arrival, bytes)] from an open port: RemotePort's own stamps; a pyserial port read as soon as a byte is there
    (what has come, at least one byte, waiting up to its timeout) and stamped at the read's return"""
    if hasattr(port, 'read_t'):
        return port.read_t(n)
    d = port.read(min(n, port.in_waiting) or 1)
    return [(time.monotonic(), d)] if d else []


def open_port(port, baud, timeout=None, read=True):
    if port.startswith('ssh:'):
        _, host, dev = port.split(':', 2)
        return RemotePort(host, dev, baud, timeout, read)
    import serial
    return serial.Serial(port, baud, timeout=timeout)


if __name__ == '__main__':
    # s5port.py PORT BAUD SECONDS [HEX...]: send the bytes, print what arrives in that time (a hand test of a port)
    s = open_port(sys.argv[1], int(sys.argv[2]), timeout=0.05)
    if sys.argv[4:]:
        s.write(bytes(int(x, 16) for x in sys.argv[4:]))
        s.flush()
    t0, got = time.time(), bytearray()
    while time.time() - t0 < float(sys.argv[3]):
        got += s.read(4096)
    s.close()
    print(f'{len(got)} bytes: {bytes(got[:48]).hex(" ")}')
