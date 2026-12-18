#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""d550load.py: the host side of the D-550 clone's loader over MIDI (docs/system.md 7.4.1 "The loader over MIDI",
hdl/boot/README.md 4.1: the message format), and of a patched firmware's run-time commands in the same format
(fw/patches/README.md: SI1). For the loader's commands the unit must be in its loader (no images in flash, CARD + COPY
held at power-on, `loader` below, or requested by a patched firmware); both MIDI cables are needed.

  d550load.py [--port DEV] [--unit N] hello              which side answers: the loader (its version, why it was
                                                          entered) or a patched firmware (its version text)
  d550load.py [--port DEV] [--unit N] loader              a patched firmware: LOADER (the unit restarts into the
                                                          loader with "loader requested"), then HELLO until the loader
                                                          answers
  d550load.py [--port DEV] [--unit N] info N              card N's label, flags and the mounted card (CARD_INFO)
  d550load.py [--port DEV] [--unit N] flush               every pending save written now (FLUSH)
  d550load.py [--port DEV] fixed KIND FILE [KIND FILE ...]   KIND: mrom eprom pcma pcmb (one image or several)
  d550load.py [--port DEV] record tone|N FILE [--label TEXT] [--readonly]
  d550load.py [--port DEV] list
  d550load.py [--port DEV] backup DIR                       every record into DIR (tone.bin, card00.bin ... card63.bin,
                                                            list.txt: id, flags, label)
  d550load.py [--port DEV] restore DIR [ID ...]             DIR's files back as records (with list.txt's labels / flags)
  d550load.py [--port DEV] select N|none                    the mounted card (takes effect at "leave")
  d550load.py [--port DEV] label N TEXT | flags N rw|ro | reset N | settings B
  d550load.py [--port DEV] leave                            the fixed images loaded again and checked, then the
                                                            instrument starts (refused while an image does not load)
  d550load.py selftest                                      against the fake unit (FakeUnit below), no port

DEV: a serial port at 31 250 baud (pyserial; the bench's PL2303, default /dev/ttyUSB0).
--unit N: a patched firmware's unit id byte (its MIDI channel 1-16 as N = 0-15) behind 4CH in every request; only the
unit with that number answers (and echoes it). Without it every unit on the line answers. The loader takes none.
At run time (a patched firmware) select / label / flags / reset / info / flush act at once; the loader's own commands
(fixed, record, list, backup, restore, settings, leave) are refused there (RESULT 01): `loader` first.

The format (one request, one answer; every byte between F0 and F7 is 00-7F):
  request  F0 7D 4C [unit] seq cmd nbuf want <packed: ARG0-ARG4, 8 x nbuf buffer bytes> s1 s2 F7
  answer   F0 7D 6C [unit] seq cmd res st nbuf <packed: 8 x nbuf buffer bytes> s1 s2 F7
  unit     a patched firmware's optional unit id (told by the length; not in the check); the loader takes none
  packed   7 raw bytes in 8 (the MSBs first: bit k = the MSB of the group's byte k, then the 7 low parts); a short
           last group of n bytes takes n + 1
  s1, s2   s1 = the sum of the bytes from seq to the last packed byte mod 128, s2 = the sum of s1 after each byte mod 128
  cmd      a command of the flash CPU's channel (fw/flash/cmd.c), passed through; 7E HELLO, 7F LEAVE the loader's own
  res      the channel's RESULT (00 done, 01 refused in this mode, 02 bad argument, 03 flash failure, 04 CRC,
           05 unknown, 06 the failure state); 40 bad check, 41 bad length or format, 42 receive error (overrun or
           framing): the message was not taken, send it again; LEAVE: the boot's code of the RELOAD (0, 3 ... 8)
Integrity (assurance class 1, "must never happen"): a fixed image is staged page by page and stored by STORE_FIXED with the CRC32 of the
file, which the flash CPU checks over the staged bytes before it erases anything; a record is read back from the
staging area and compared with the file before STORE_RECORD. The block check only asks for a repeat.
"""
import argparse
import os
import struct
import sys
import time
import zlib

ID_TONE = 0xFFFF
FIXED = {'mrom': (0, 0x2000), 'eprom': (1, 0x10000), 'pcma': (2, 0x40000), 'pcmb': (3, 0x40000)}
C_STAGE_WR, C_STAGE_RD, C_STORE_FIXED, C_SET_SETTINGS, C_STORE_RECORD, C_READ_RECORD, C_LIST, C_RELOAD = range(1, 9)
C_SELECT, C_LABEL, C_FLAGS, C_RESET, C_CARD_INFO, C_FLUSH = range(0x10, 0x16)
C_HELLO, C_LEAVE, C_LOADER = 0x7E, 0x7F, 0x20
RESULTS = {0: 'done', 1: 'refused in this mode', 2: 'bad argument', 3: 'flash failure', 4: 'CRC', 5: 'unknown command',
           6: 'the failure state', 0x40: 'bad check', 0x41: 'bad length', 0x42: 'receive error'}
REPEAT = (0x40, 0x41, 0x42)
# the answer's time-out per command (seconds): the command's longest run at the Micron part's maxima with room
# (STORE_FIXED of a PCM image: 4 erases + 1 024 pages + the directory, about 20 s; a record about 1 s, three slots 3 s)
TIMEOUT = {C_STAGE_WR: 2, C_STAGE_RD: 2, C_STORE_FIXED: 60, C_SET_SETTINGS: 15, C_STORE_RECORD: 30, C_READ_RECORD: 5,
           C_LIST: 2, C_RELOAD: 20, C_SELECT: 30, C_LABEL: 30, C_FLAGS: 30, C_RESET: 30, C_CARD_INFO: 2,
           C_FLUSH: 30, C_HELLO: 2, C_LEAVE: 20}
TRIES = 5


class LoaderError(Exception):
    pass


def pack7(raw):
    out = bytearray()
    for i in range(0, len(raw), 7):
        g = raw[i:i + 7]
        out.append(sum(((b >> 7) & 1) << k for k, b in enumerate(g)))
        out += bytes(b & 0x7F for b in g)
    return bytes(out)


def unpack7(p):
    raw = bytearray()
    for i in range(0, len(p), 8):
        g = p[i:i + 8]
        raw += bytes(b | ((g[0] >> k) & 1) << 7 for k, b in enumerate(g[1:]))
    return bytes(raw)


def packed_len(n):
    return n // 7 * 8 + (n % 7 + 1 if n % 7 else 0)


def check(body):
    s1 = s2 = 0
    for b in body:
        s1 = (s1 + b) & 0x7F
        s2 = (s2 + s1) & 0x7F
    return bytes((s1, s2))


def unit_byte(unit):
    return b'' if unit is None else bytes((unit & 0x7F,))


def request(seq, cmd, args=b'', buf=b'', want=0, unit=None):
    args = bytes(args) + bytes(5 - len(args))
    if len(buf) % 8 or len(buf) > 256 or not 0 <= want <= 32:
        raise ValueError('the buffer goes in units of 8 bytes, 256 at most')
    body = bytes((seq & 0x7F, cmd, len(buf) // 8, want)) + pack7(args + bytes(buf))
    return b'\xf0\x7d\x4c' + unit_byte(unit) + body + check(body) + b'\xf7'


def answer(seq, cmd, res, st, buf=b'', unit=None):
    body = bytes((seq & 0x7F, cmd, res, st & 0x7F, len(buf) // 8)) + pack7(bytes(buf))
    return b'\xf0\x7d\x6c' + unit_byte(unit) + body + check(body) + b'\xf7'


def parse_answer(m, full=False):
    """(seq, cmd, res, st, data) of one answer message, or None when it is not a valid one; full: (seq, cmd, res, st,
    data, unit) with unit None when the answer carries none (told by the length, as the unit tells a request's)"""
    if len(m) < 11 or m[:3] != b'\xf0\x7d\x6c' or m[-1] != 0xF7 or any(b > 0x7F for b in m[3:-1]):
        return None
    for unit, body in ((None, m[3:-3]), (m[3], m[4:-3])):
        if len(body) >= 5 and body[4] <= 32 and len(body) == 5 + packed_len(8 * body[4]):
            if check(body) != m[-3:-1]:
                return None
            a = (body[0], body[1], body[2], body[3], unpack7(body[5:]))
            return a + (unit,) if full else a
    return None


FW_HELLO = b'D-550 V'                     # a patched firmware's HELLO answer begins so (16 bytes); the loader's has 8


# ---- transports: write(bytes), read_msg(timeout) -> the bytes up to and with the next F7 (b'' on a time-out),
# clock() -> seconds (the wall clock; a simulation's port gives its simulated time)
class SerialPort:
    clock = staticmethod(time.time)

    def __init__(self, dev):
        import serial
        self.s = serial.Serial(dev, 31250, timeout=0.05)
        self.s.reset_input_buffer()

    def write(self, b):
        self.s.write(b)
        self.s.flush()

    def read_msg(self, timeout):
        t0, got = time.time(), bytearray()
        while time.time() - t0 < timeout:
            c = self.s.read(1)
            if c:
                if c == b'\xf0':
                    got = bytearray()
                got += c
                if c == b'\xf7':
                    return bytes(got)
        return b''


class Loader:
    def __init__(self, port, log=None, tries=TRIES, unit=None):
        self.port, self.seq, self.log, self.tries, self.unit = port, 0, log, tries, unit
        self.repeats = 0

    def say(self, s):
        if self.log:
            self.log(s)

    def cmd(self, cmd, args=b'', buf=b'', want=0, ok=(0,)):
        """one request, its answer; repeats on 40 - 42 and on a time-out (TRIES in all); returns (res, st, data) and
        raises LoaderError when the result is not in ok"""
        last = None
        for t in range(self.tries):
            self.seq = (self.seq + 1) & 0x7F
            self.port.write(request(self.seq, cmd, args, buf, want, self.unit))
            deadline = self.port.clock() + TIMEOUT.get(cmd, 30)
            a = None
            while a is None:
                m = self.port.read_msg(max(0.01, deadline - self.port.clock()))
                if not m:
                    break
                a = parse_answer(m, full=True)
                if a is not None and (a[0] != self.seq or a[1] != cmd or (a[5] is not None and a[5] != self.unit)):
                    a = None                     # an answer to an earlier request, or another unit's: not this one
            if a is None:
                last = None
                self.repeats += 1
                self.say(f'no answer to {cmd:02X} (try {t + 1})')
                continue
            res, st, data = a[2], a[3], a[4]
            if res in REPEAT:
                last = res
                self.repeats += 1
                self.say(f'{cmd:02X}: {RESULTS[res]}, again (try {t + 1})')
                continue
            if res not in ok:
                raise LoaderError(f'command {cmd:02X}: {RESULTS.get(res, hex(res))} (status {st:02X})')
            return res, st, data
        if last == 0x41:                         # the last try was answered: bad length, not a lost message
            raise LoaderError(f'command {cmd:02X}: bad length (41) to the last of {self.tries} tries: the unit '
                              f'refuses this request\'s size (a patched firmware at run time: nbuf <= 2, want <= 4)')
        raise LoaderError(f'command {cmd:02X}: no valid answer after {self.tries} tries')

    def need_loader(self):
        """the loader's own commands (fixed, record, list, backup, restore, settings, leave): refused with a clear
        message when a patched firmware answers HELLO (it would refuse them, or their sizes, one by one)"""
        h = self.hello()
        if h['mode'] == 'firmware':
            raise LoaderError(f"the unit runs the firmware ({h['text']}): this needs the loader; "
                              f"run 'd550load.py loader' first")
        return h

    # ---- the operations
    def hello(self):
        """the loader: {'mode': 'loader', version, reason, boot, settings, card, status}; a patched firmware:
        {'mode': 'firmware', 'text': its version text}"""
        _, st, d = self.cmd(C_HELLO, want=1)
        if d.startswith(FW_HELLO):
            return {'mode': 'firmware', 'text': d.decode('latin-1').rstrip(), 'status': st}
        return {'mode': 'loader', 'version': d[0], 'reason': d[1], 'boot': d[2], 'settings': d[3], 'card': d[4],
                'status': st}

    def card_info(self, n):
        """card n's label, flags and the mounted card (FFH: none), in the loader and at run time"""
        d = self.cmd(C_CARD_INFO, args=bytes((n,)), want=3)[2]
        return d[:16].decode('latin-1'), d[16], d[17]

    def flush(self):
        self.cmd(C_FLUSH)

    def to_loader(self, wait=20.0):
        """a patched firmware: LOADER (no answer comes: the flash CPU saves what is pending and restarts the main CPU
        into the boot ROM with "loader requested"), then HELLO until the loader answers; returns its HELLO"""
        h = self.hello()
        if h['mode'] == 'loader':
            return h
        self.seq = (self.seq + 1) & 0x7F
        self.port.write(request(self.seq, C_LOADER, unit=self.unit))
        tries, unit, self.tries, self.unit = self.tries, self.unit, 1, None     # the loader takes no unit id
        try:
            for _ in range(int(wait / TIMEOUT[C_HELLO]) + 1):    # each HELLO is answered or times out
                try:
                    h = self.hello()
                except LoaderError:
                    continue
                if h['mode'] == 'loader':
                    return h
        finally:
            self.tries, self.unit = tries, unit
        raise LoaderError(f'the loader did not answer within {wait:.0f} s of LOADER')

    def stage(self, data, progress=None):
        for p in range(0, len(data), 256):
            self.cmd(C_STAGE_WR, args=struct.pack('<H', p >> 8), buf=data[p:p + 256])
            if progress:
                progress(p >> 8, len(data) >> 8)

    def unstage(self, n):
        out = bytearray()
        for p in range(n >> 8):
            out += self.cmd(C_STAGE_RD, args=struct.pack('<H', p), want=32)[2]
        return bytes(out)

    def fixed(self, kind, data, progress=None):
        n, size = FIXED[kind]
        if len(data) == 0 or len(data) % 256 or len(data) > size or (n < 2 and len(data) != size):
            raise LoaderError(f'{kind}: {len(data)} bytes (the image must be {size} bytes' +
                              (')' if n < 2 else ' at most, a multiple of 256)'))
        self.stage(data, progress)
        self.cmd(C_STORE_FIXED, args=bytes((n,)), buf=struct.pack('<II', len(data), zlib.crc32(data)))

    def record(self, rid, data, label, flags=1, progress=None):
        if len(data) != 0x8000:
            raise LoaderError(f'a record is 32 768 bytes, not {len(data)}')
        self.stage(data, progress)
        back = self.unstage(0x8000)
        if back != data:
            bad = next(i for i in range(0x8000) if back[i] != data[i])
            raise LoaderError(f'the staged image differs from the file at {bad:04X}H: nothing stored')
        lab = label.encode('ascii')[:16].ljust(16, b' ')
        self.cmd(C_STORE_RECORD, args=struct.pack('<HB', rid, flags & 1), buf=lab)

    def list(self):
        rows = []
        for p in range(9):
            d = self.cmd(C_LIST, args=bytes((p,)), want=32)[2]
            for k in range(8):
                r = d[32 * k:32 * k + 32]
                if r[0] == 0xFE and r[1] == 0xFE:
                    continue
                rid = r[0] | r[1] << 8
                rows.append({'id': rid, 'flags': r[2], 'counted': r[3], 'seq': struct.unpack('<I', r[4:8])[0],
                             'label': r[8:24].decode('latin-1')})
        return rows

    def read_record(self, rid):
        d = self.cmd(C_READ_RECORD, args=struct.pack('<H', rid), want=4)[2]
        return self.unstage(0x8000), d[:16].decode('latin-1'), d[16]

    def select(self, n):
        self.cmd(C_SELECT, args=bytes((n,)))

    def label(self, n, text):
        self.cmd(C_LABEL, args=bytes((n,)), buf=text.encode('ascii')[:16].ljust(16, b' '))

    def flags(self, n, f):
        self.cmd(C_FLAGS, args=bytes((n, f & 1)))

    def reset_card(self, n):
        self.cmd(C_RESET, args=bytes((n,)))

    def settings(self, b):
        self.cmd(C_SET_SETTINGS, args=bytes((b,)))

    def leave(self):
        res, st, _ = self.cmd(C_LEAVE, ok=(0, 3, 4, 5, 6, 7, 8))
        if res:
            raise LoaderError(f'leave refused: the fixed images do not load (boot code {res}); the unit stays in '
                              'the loader')


def fname(rid):
    return 'tone.bin' if rid == ID_TONE else f'card{rid:02d}.bin'


def backup(ld, d, say=print):
    os.makedirs(d, exist_ok=True)
    rows = ld.list()
    with open(os.path.join(d, 'list.txt'), 'w') as f:
        for r in rows:
            img, lab, fl = ld.read_record(r['id'])
            open(os.path.join(d, fname(r['id'])), 'wb').write(img)
            f.write(f"{'tone' if r['id'] == ID_TONE else r['id']} {fl} {lab}\n")
            say(f"{fname(r['id'])}: {lab!r} flags {fl}")
    return rows


def restore(ld, d, ids=None, say=print):
    for ln in open(os.path.join(d, 'list.txt')):
        tag, fl, lab = ln.rstrip('\n').split(' ', 2)
        rid = ID_TONE if tag == 'tone' else int(tag)
        if ids and tag not in ids:
            continue
        ld.record(rid, open(os.path.join(d, fname(rid)), 'rb').read(), lab, int(fl))
        say(f'{fname(rid)} stored')


# ---- the fake unit: the format's other side with a plain model of the channel's commands (for selftest; the
# real boot ROM's side is judged in the co-simulation, hdl/boot/tools/ldtest.py)
class FakeUnit:
    """firmware: a patched firmware at run time (the unit id `unit`, the run-time limits, LOADER switches to the loader
    with reason 3) instead of the loader; faults per request also 'answercheck' (the answer's check wrong)"""
    def __init__(self, faults=(), firmware=False, unit=0):
        self.stage = bytearray(0x40000)
        self.buf = bytearray(256)
        self.fixed = {}
        self.records = {i: (bytes(b'\xff' * 0x8000), f'CARD {i:02d}'.ljust(16), 1) for i in range(64)}
        self.records[ID_TONE] = (bytes(b'\xff' * 0x8000), 'TONE RAM'.ljust(16), 1)
        self.sel, self.set = 0, 0
        self.faults = list(faults)               # per received request: 'drop', 'bad', 'flip' (a staged bit), None
        self.out = bytearray()
        self.left = False
        self.firmware, self.unit, self.reason = firmware, unit, 1

    def clock(self):
        return 0.0

    def write(self, b):
        i = 0
        while i < len(b):
            j = b.index(0xF7, i) + 1
            self.take(bytes(b[i:j]))
            i = j

    def read_msg(self, timeout):
        if not self.out:
            return b''
        j = self.out.index(0xF7) + 1
        m, self.out = bytes(self.out[:j]), self.out[j:]
        return m

    def take(self, m):
        f = self.faults.pop(0) if self.faults else None
        if f == 'drop':
            return
        if len(m) < 12 or m[:3] != b'\xf0\x7d\x4c':
            return
        unit, body = None, m[3:-3]
        if self.firmware and len(body) >= 5 and len(body) == 5 + packed_len(5 + 8 * body[3]):
            unit, body = body[0], body[1:]       # the unit id: told by the length
            if unit != self.unit:
                return
        chk = m[-3:-1]
        seq, cmd, nbuf, want = body[:4]
        out = lambda *a: self.out.__iadd__(self.mangle(answer(*a, unit=unit), f))
        if f == 'bad' or check(body) != chk:
            out(seq, cmd, 0x40, 0)
            return
        if nbuf > (2 if self.firmware else 32) or want > (4 if self.firmware else 32) or \
                len(body) != 4 + packed_len(5 + 8 * nbuf):
            out(seq, cmd, 0x41, 0)
            return
        raw = unpack7(body[4:])
        args, data = raw[:5], raw[5:]
        self.buf[:len(data)] = data
        if self.firmware:
            if cmd == C_HELLO:
                out(seq, cmd, 0, 0, b'D-550 V1.02+SI1 ')
            elif cmd < 0x10 or cmd == C_LEAVE:
                out(seq, cmd, 1, 0)
            elif cmd == C_LOADER:
                self.firmware, self.reason = False, 3      # the unit restarts: no answer
            else:
                res, outb = self.run(cmd, args, f)
                out(seq, cmd, res, 0x01, outb[:8 * want])
            return
        res, outb = self.run(cmd, args, f)
        out(seq, cmd, res, 0x01, outb[:8 * want] if cmd != C_HELLO else outb)

    @staticmethod
    def mangle(m, f):
        if f == 'answercheck':                   # the planted fault: the answer's second sum wrong
            m = m[:-2] + bytes(((m[-2] + 1) & 0x7F,)) + m[-1:]
        return m

    def run(self, cmd, a, f):
        p = a[0] | a[1] << 8
        if cmd == C_HELLO:
            return 0, bytes((1, self.reason, 3 if self.reason == 2 else 0, self.set, 0, 0, 0, 0))
        if cmd == C_LEAVE:
            ok = 0 in self.fixed and 1 in self.fixed
            self.left = ok
            return (0 if ok else 6), b''
        if cmd == C_STAGE_WR:
            if p >= 1024:
                return 2, b''
            self.stage[p * 256:p * 256 + 256] = self.buf
            if f == 'flip':
                self.stage[p * 256 + 3] ^= 0x10
            return 0, b''
        if cmd == C_STAGE_RD:
            if p >= 1024:
                return 2, b''
            return 0, bytes(self.stage[p * 256:p * 256 + 256])
        if cmd == C_STORE_FIXED:
            n = a[0]
            ln, crc = struct.unpack('<II', bytes(self.buf[:8]))
            if n > 3 or ln == 0 or ln % 256 or ln > (0x2000, 0x10000, 0x40000, 0x40000)[n]:
                return 2, b''
            if zlib.crc32(bytes(self.stage[:ln])) != crc:
                return 4, b''
            self.fixed[n] = bytes(self.stage[:ln])
            return 0, b''
        if cmd == C_SET_SETTINGS:
            self.set = a[0]
            return 0, b''
        if cmd == C_STORE_RECORD:
            if p not in self.records:
                return 2, b''
            self.records[p] = (bytes(self.stage[:0x8000]), bytes(self.buf[:16]).decode('latin-1'), a[2] & 1)
            return 0, b''
        if cmd == C_READ_RECORD:
            if p not in self.records:
                return 2, b''
            img, lab, fl = self.records[p]
            self.stage[:0x8000] = img
            return 0, lab.encode('latin-1')[:16].ljust(16, b' ') + bytes((fl,)) + bytes(15)
        if cmd == C_LIST:
            ids = list(range(64)) + [ID_TONE]
            out = bytearray()
            for k in range(8):
                i = a[0] * 8 + k
                if i >= 65:
                    out += b'\xfe\xfe' + bytes(30)
                    continue
                rid = ids[i]
                img, lab, fl = self.records[rid]
                out += struct.pack('<HBBI', rid, fl, 1, i + 1) + lab.encode('latin-1')[:16].ljust(16, b' ') + bytes(8)
            return 0, bytes(out)
        if cmd == C_CARD_INFO:
            if a[0] >= 64:
                return 2, b''
            img, lab, fl = self.records[a[0]]
            return 0, lab.encode('latin-1')[:16].ljust(16, b' ') + bytes((fl, self.sel)) + bytes(14)
        if cmd == C_FLUSH:
            return 0, b''
        if cmd in (C_SELECT, C_LABEL, C_FLAGS, C_RESET):
            n = a[0]
            if n >= 64 and not (cmd == C_SELECT and n == 0xFF):
                return 2, b''
            if cmd == C_SELECT:
                self.sel = n
            elif cmd == C_LABEL:
                img, lab, fl = self.records[n]
                self.records[n] = (img, bytes(self.buf[:16]).decode('latin-1'), fl)
            elif cmd == C_FLAGS:
                img, lab, fl = self.records[n]
                self.records[n] = (img, lab, a[1] & 1)
            else:
                self.records[n] = (b'\xff' * 0x8000, f'CARD {n:02d}'.ljust(16), 1)
            return 0, b''
        if cmd == 0x20:
            return 1, b''
        return 5, b''


def selftest():
    import random
    import tempfile
    r = random.Random(3)
    bad = 0

    def ok(what, cond):
        nonlocal bad
        bad += not cond
        print(f'd550load selftest: {what}: {"pass" if cond else "FAIL"}')

    raw = bytes(r.randrange(256) for _ in range(261))
    ok('pack / unpack 261 bytes, 299 packed', len(pack7(raw)) == 299 == packed_len(261) and unpack7(pack7(raw)) == raw)
    ok('every packed byte below 80H', all(b < 0x80 for b in pack7(raw)))
    m = request(5, C_STAGE_WR, b'\x01\x00', raw[:256])
    ok('a block request is 309 bytes', len(m) == 309)
    mm = bytearray(answer(5, 2, 0, 1, raw[:256]))
    ok('an answer parses', parse_answer(bytes(mm)) == (5, 2, 0, 1, raw[:256]))
    mm[20] ^= 1
    ok('one changed bit fails the check', parse_answer(bytes(mm)) is None)
    ok('a lost byte fails', parse_answer(bytes(answer(5, 2, 0, 1, raw[:256]))[:30] +
                                         bytes(answer(5, 2, 0, 1, raw[:256]))[31:]) is None)
    img = bytes(r.randrange(256) for _ in range(0x2000))
    ep = bytes(r.randrange(256) for _ in range(0x10000))
    u = FakeUnit(faults=[None, 'bad', None, 'drop'])
    ld = Loader(u)
    ld.fixed('mrom', img)
    ok('the mask ROM through a bad check and a lost message (two repeats)', u.fixed.get(0) == img and ld.repeats == 2)
    u.faults = [None] * 5 + ['flip']
    try:
        ld.fixed('eprom', ep)
        ok('a staged bit flipped: STORE_FIXED refused (CRC)', False)
    except LoaderError as e:
        ok(f'a staged bit flipped: STORE_FIXED refused ({e})', 'CRC' in str(e) and 1 not in u.fixed)
    ld.fixed('eprom', ep)
    ok('the EPROM sent again', u.fixed.get(1) == ep)
    tone = bytes(r.randrange(256) for _ in range(0x8000))
    u.faults = [None] * 7 + ['flip']
    try:
        ld.record(ID_TONE, tone, 'MY TONES')
        ok('a record with a staged bit flipped: refused before STORE_RECORD', False)
    except LoaderError as e:
        ok(f'a record with a staged bit flipped: refused ({e})', u.records[ID_TONE][0] != tone)
    ld.record(ID_TONE, tone, 'MY TONES')
    ld.label(5, 'LEAD SOUNDS')
    ld.flags(5, 0)
    ld.select(5)
    ok('record, label, flags, select', u.records[ID_TONE][0] == tone and u.records[5][1] == 'LEAD SOUNDS     ' and
       u.records[5][2] == 0 and u.sel == 5)
    with tempfile.TemporaryDirectory() as d:
        backup(ld, d, say=lambda s: None)
        ok('backup: 65 files and the list', len(os.listdir(d)) == 66 and
           open(os.path.join(d, 'tone.bin'), 'rb').read() == tone)
        u2 = FakeUnit()
        restore(Loader(u2), d, say=lambda s: None)
        ok('restore into another unit', u2.records == u.records)
    with tempfile.TemporaryDirectory() as d:
        fm, fe = os.path.join(d, 'm.bin'), os.path.join(d, 'e.bin')
        open(fm, 'wb').write(img[::-1])
        open(fe, 'wb').write(ep[:100])                  # a wrong length: the second image refused
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            n = fixed_set(ld, [('mrom', fm), ('eprom', fe)])
        ok('a set broken between images: 1 stored, the warning names the old one and the command',
           n == 1 and 'incomplete: mrom new; eprom still the old' in out.getvalue() and
           f'fixed eprom {fe}' in out.getvalue() and u.fixed.get(1) == ep)
    ok('the entry text follows the boot code', entry_text({'reason': 2, 'boot': 6}) ==
       'by itself: boot error 6, image missing' and entry_text({'reason': 2, 'boot': 3}) == 'by itself: no images in flash'
       and entry_text({'reason': 1, 'boot': 0}) == 'CARD + COPY held')
    try:
        ld.cmd(0x20)
        ok('LOADER in boot mode refused', False)
    except LoaderError as e:
        ok(f'LOADER in boot mode refused ({e})', 'refused' in str(e))
    ld.leave()
    ok('leave', u.left)
    # a patched firmware at run time (SI1): the unit id, HELLO tells it from the loader, LOADER, a bad answer
    m = request(9, C_SELECT, b'\x05', unit=3)
    ok('a request with the unit id is one byte longer, the check unchanged',
       m[:4] == b'\xf0\x7d\x4c\x03' and m[4:] == request(9, C_SELECT, b'\x05')[3:])
    a = answer(9, C_SELECT, 0, 1, unit=3)
    ok('an answer with the unit id parses (and names it)', parse_answer(a, full=True) == (9, C_SELECT, 0, 1, b'', 3)
       and parse_answer(answer(9, C_SELECT, 0, 1), full=True)[5] is None)
    fw = FakeUnit(firmware=True, unit=3)
    ld = Loader(fw, unit=3)
    h = ld.hello()
    ok(f'HELLO: the firmware ({h})', h['mode'] == 'firmware' and h['text'] == 'D-550 V1.02+SI1')
    ld.label(7, 'MY CARD')
    ld.select(7)
    ok('run time: label, select, info', ld.card_info(7) == ('MY CARD'.ljust(16), 1, 7))
    other = Loader(fw, unit=4, tries=1)
    try:
        other.hello()
        ok('another unit id: no answer', False)
    except LoaderError as e:
        ok(f'another unit id: no answer ({e})', 'no valid answer' in str(e))
    try:
        ld.cmd(C_LIST, args=b'\x00', want=4)
        ok('a loader command at run time refused', False)
    except LoaderError as e:
        ok(f'a loader command at run time refused ({e})', 'refused' in str(e))
    try:
        ld.list()
        ok('list at run time: bad length named', False)
    except LoaderError as e:
        ok(f'list at run time (want 32): bad length named, not a lost message ({e})', 'bad length' in str(e))
    try:
        ld.need_loader()
        ok('a loader command at run time: the mode check refuses it', False)
    except LoaderError as e:
        ok(f'a loader command at run time: the mode check refuses it ({e})', "'d550load.py loader' first" in str(e))
    fw.faults = ['answercheck'] * TRIES
    try:
        ld.hello()
        ok('the plant: answers with a bad check are not taken', False)
    except LoaderError as e:
        ok(f'the plant: answers with a bad check are not taken ({e})', 'no valid answer' in str(e))
    h = ld.to_loader()
    ok('the mode check passes in the loader', Loader(fw).need_loader()['mode'] == 'loader')
    ok(f'loader: LOADER, then HELLO until the loader answers with reason 3 ({entry_text(h)})',
       h['mode'] == 'loader' and h['reason'] == 3)
    print(f'd550load selftest: {"PASS" if not bad else f"{bad} FAILED"}')
    return 1 if bad else 0


BOOT_ERR = {3: 'no images in flash', 4: 'boot error 4, directory CRC', 5: 'boot error 5, bad directory entry',
            6: 'boot error 6, image missing', 7: 'boot error 7, flash CRC'}


def entry_text(h):
    """why the loader was entered, from HELLO: the reason, and for reason 2 the boot's code (3 - 7)"""
    if h['reason'] == 2:
        return 'by itself: ' + BOOT_ERR.get(h['boot'], f'boot code {h["boot"]}')
    return {1: 'CARD + COPY held', 3: 'requested by the firmware'}.get(h['reason'], f'reason {h["reason"]}')


def fixed_set(ld, pairs, bar=None):
    """store the fixed images (KIND, FILE) in order; returns how many were stored. Each image is whole, old or new, at
    any break (7.4.1); a set broken between images is not one set: a warning names the images still old and the
    command that sends them (the state is per image: the host warns and offers to resend)"""
    for i, (k, f) in enumerate(pairs):
        print(f'{k}: {f}')
        try:
            ld.fixed(k, open(f, 'rb').read(), bar)
        except LoaderError as e:
            print(f'\n{k}: {e}')
            if i:
                print('WARNING: the set is incomplete: ' + ', '.join(x for x, _ in pairs[:i]) + ' new; ' +
                      ', '.join(x for x, _ in pairs[i:]) + ' still the old images (each one whole). Send them with:')
            else:
                print('nothing was changed: every image is the old one. Send them again with:')
            print('  d550load.py fixed ' + ' '.join(f'{x} {y}' for x, y in pairs[i:]))
            return i
        print(f'\n{k}: stored')
    return len(pairs)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--port', default='/dev/ttyUSB0')
    ap.add_argument('--unit', type=int, default=None, help='a patched firmware\'s unit id (0-15)')
    ap.add_argument('what')
    ap.add_argument('rest', nargs='*')
    ap.add_argument('--label', default=None)
    ap.add_argument('--readonly', action='store_true')
    a = ap.parse_args()
    if a.what == 'selftest':
        return selftest()
    ld = Loader(SerialPort(a.port), log=lambda s: print('  ' + s), unit=a.unit)
    w, r = a.what, a.rest
    bar = lambda p, n: print(f'\r  block {p + 1} / {n}', end='', flush=True)
    try:
        if w in ('fixed', 'record', 'list', 'backup', 'restore', 'settings', 'leave'):
            ld.need_loader()
        if w in ('hello', 'loader'):
            h = ld.hello() if w == 'hello' else ld.to_loader()
            if h['mode'] == 'firmware':
                print(f"the firmware answers: {h['text']}")
            else:
                print(f"loader version {h['version']}, entered: {entry_text(h)}, boot code "
                      f"{h['boot']}, settings {h['settings']:02X}, card register {h['card']:X}")
        elif w == 'info':
            lab, fl, mnt = ld.card_info(int(r[0]))
            print(f"card {int(r[0])}: {lab!r} {'rw' if fl & 1 else 'ro'}; mounted: "
                  f"{'none' if mnt == 0xFF else mnt}")
        elif w == 'flush':
            ld.flush()
        elif w == 'fixed':
            if not r or len(r) % 2:
                ap.error('fixed KIND FILE [KIND FILE ...]')
            pairs = list(zip(r[0::2], r[1::2]))
            while pairs:
                done = fixed_set(ld, pairs, bar)
                if done == len(pairs):
                    break
                pairs = pairs[done:]
                if input('resend them now? [y/N] ').strip().lower() != 'y':
                    return 1
        elif w == 'record':
            rid = ID_TONE if r[0] == 'tone' else int(r[0])
            ld.record(rid, open(r[1], 'rb').read(), a.label or ('TONE RAM' if rid == ID_TONE else f'CARD {rid:02d}'),
                      0 if a.readonly else 1, bar)
            print('\nstored')
        elif w == 'list':
            for x in ld.list():
                print(f"{'tone' if x['id'] == ID_TONE else x['id']:>4}  {'rw' if x['flags'] & 1 else 'ro'}  "
                      f"{x['label']}  seq {x['seq']}")
        elif w == 'backup':
            backup(ld, r[0])
        elif w == 'restore':
            restore(ld, r[0], r[1:])
        elif w == 'select':
            ld.select(0xFF if r[0] == 'none' else int(r[0]))
        elif w == 'label':
            ld.label(int(r[0]), ' '.join(r[1:]))
        elif w == 'flags':
            ld.flags(int(r[0]), 1 if r[1] == 'rw' else 0)
        elif w == 'reset':
            ld.reset_card(int(r[0]))
        elif w == 'settings':
            ld.settings(int(r[0], 0))
        elif w == 'leave':
            ld.leave()
        else:
            ap.error(f'unknown: {w}')
    except LoaderError as e:
        print(f'\nd550load: {e}')
        return 1
    print(f'done ({ld.repeats} repeats)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
