#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The records of the full design's debug port (hdl/vhla_synth/rtl/vhla_synth_dbg.vhd's header is the format; hdl/vhla_synth/README.md 6).

  s5dbg.py selftest            the encoder and the decoder against each other (made-up records, a cut stream, noise)
  s5dbg.py dump FILE           print the records of a captured stream (raw bytes as read from the port)
  s5dbg.py fill FILE           the FIFO's fill high-water mark the RTL reported (the last FILL record of each run)

As a module: decode(data) -> (records, errors); Rec has .kind (the type's name), .frame, .clk (both from the time base:
frame 0 = the first frame behind rst), .xtal (the crystal cycle since rst's end: frame * 375 + clk * 125 // 1024), .pos
(its first byte in the stream) and the type's fields; an error is (position, text). split_runs(records) cuts the list
at every START (one run per rst end). damage(data, recs, errs, run) lists what the link lost or changed inside a run:
the decode errors behind its START and every BLK whose byte CRC32 (crc_s: every byte the port put into its FIFO from
the first byte of the START or BLK record before it up to this BLK's first byte) differs from the bytes received there.
"""
import sys
import zlib
from dataclasses import dataclass, field

# type: (name, bytes, fields as (name, width), timed)
TYPES = {
    0: ('START', 8, (('nrst', 8), ('boot', 1), ('settings', 8), ('build', 32)), False),
    1: ('EPOCH', 3, (('epoch', 16),), False),
    2: ('LA32', 6, (('off', 9), ('data', 8)), True),
    3: ('RVW', 9, (('step', 7), ('w1', 14), ('w2', 14)), True),
    4: ('CHO', 5, (('a', 3), ('data', 8)), True),
    5: ('LCD', 5, (('rs', 1), ('data', 8)), True),
    6: ('P0', 6, (('p0', 8), ('oe', 8)), True),
    7: ('NV', 7, (('card', 1), ('a', 15), ('data', 8)), True),
    8: ('MRX', 5, (('data', 8), ('ferr', 1)), True),
    9: ('MTX', 5, (('data', 8), ('ferr', 1)), True),
    10: ('BLK', 30, (('k', 14), ('perr', 1), ('ovf', 1), ('crc_la', 32), ('crc_rv', 32), ('crc_ch', 32),
                     ('crc_i2s', 32), ('n_i2s', 24), ('crc_s', 32)), False),
    11: ('OVF', 3, (('lost', 16),), False),
    12: ('FILL', 3, (('hw', 16),), False),       # the FIFO's fill high-water mark since the configuration
}
FIFO = 4096                                      # the FIFO's bytes (vhla_synth_dbg LOG2N = 12)
LONGEST = 30                                     # the longest record (BLK): one is dropped only above FIFO - LONGEST
BYNAME = {v[0]: k for k, v in TYPES.items()}


@dataclass
class Rec:
    kind: str
    frame: int = 0
    clk: int = 0
    f: dict = field(default_factory=dict)
    pos: int = -1

    @property
    def xtal(self):
        return self.frame * 375 + self.clk * 125 // 1024

    def __getattr__(self, k):
        try:
            return self.__dict__['f'][k]
        except KeyError:
            raise AttributeError(k)


def encode(t, fields, f8=0, c=0):
    """one record's bytes (the RTL's packing: type 4 bits, then the fields MSB first, zeros to the end)"""
    name, nb, spec, timed = TYPES[t]
    bits = t
    width = 4
    if timed:
        bits = bits << 20 | (f8 & 0xFF) << 12 | (c & 0xFFF)
        width += 20
    for k, w in spec:
        bits = bits << w | (fields[k] & ((1 << w) - 1))
        width += w
    total = 7 * nb
    assert width <= total, (name, width, total)
    bits <<= total - width
    out = []
    for i in range(nb):
        b = bits >> (total - 7 * (i + 1)) & 0x7F
        out.append(b | (0x80 if i == 0 else 0))
    return bytes(out)


def decode(data):
    """records and errors (position, text) from a byte stream; a record cut by a new header byte is an error (and
    dropped)"""
    recs, errs = [], []
    epoch = 0
    i, n = 0, len(data)
    while i < n:
        b = data[i]
        if not b & 0x80:
            errs.append((i, f'byte {i}: {b:02X} outside a record'))
            i += 1
            continue
        t = b >> 3 & 15
        if t not in TYPES:
            errs.append((i, f'byte {i}: unknown type {t}'))
            i += 1
            continue
        name, nb, spec, timed = TYPES[t]
        body = data[i + 1:i + nb]
        if len(body) < nb - 1 or any(x & 0x80 for x in body):
            errs.append((i, f'byte {i}: {name} cut short'))
            i += 1 + next((j for j, x in enumerate(body) if x & 0x80), len(body))
            continue
        bits = b & 7
        for x in body:
            bits = bits << 7 | x
        total = 3 + 7 * (nb - 1)
        pos = total
        def take(w):
            nonlocal pos
            pos -= w
            return bits >> pos & ((1 << w) - 1)
        r = Rec(name, pos=i)
        if timed:
            f8 = take(8)
            r.clk = take(12)
            r.frame = epoch * 256 + f8               # every record whose fcnt(23:8) differs from the last EPOCH's
                                                     # gets its own EPOCH in front (also a late one: exact)
        for k, w in spec:
            r.f[k] = take(w)
        if name == 'EPOCH':
            epoch = r.f['epoch']
        if name == 'START':
            epoch = 0
        recs.append(r)
        i += nb
    return recs, errs


class Stream:
    """decode() in pieces, for a reader that must act on the records while the bytes still arrive (s5cutpi.py
    edit_cut_nv): feed(data, n) decodes the complete records in data[self.i:n] and keeps an incomplete record for the
    next call (decode() would call it an error). start > 0: decoding begins in the middle of a stream; the bytes up to
    the next header byte are skipped (not errors), and timed records are dropped until the first EPOCH or START (their
    frame needs the epoch). The same records and errors as decode() over the whole data otherwise (selftest)"""
    def __init__(self, start=0, want=None):
        self.i = start
        self.epoch = 0 if start == 0 else None
        self.mid = start > 0
        self.want = want            # a set of type names: the others give their time only (kind and frame), no fields

    def feed(self, data, n):
        recs, errs = [], []
        i = self.i
        if self.mid:
            while i < n and not data[i] & 0x80:
                i += 1
            if i >= n:
                self.i = i
                return recs, errs
            self.mid = False
        while i < n:
            b = data[i]
            if not b & 0x80:
                errs.append((i, f'byte {i}: {b:02X} outside a record'))
                i += 1
                continue
            t = b >> 3 & 15
            if t not in TYPES:
                errs.append((i, f'byte {i}: unknown type {t}'))
                i += 1
                continue
            name, nb, spec, timed = TYPES[t]
            body = data[i + 1:min(i + nb, n)]
            cut = next((j for j, x in enumerate(body) if x & 0x80), None)
            if cut is None and len(body) < nb - 1:
                break                                   # the rest has not arrived yet
            if cut is not None:
                errs.append((i, f'byte {i}: {name} cut short'))
                i += 1 + cut
                continue
            if self.want is not None and name not in self.want and timed and self.epoch is not None:
                # the time only: the header's 3 bits and 3 bytes hold the frame's 8 and the clock's 12 (the fast path)
                v = (b & 7) << 21 | body[0] << 14 | body[1] << 7 | body[2]
                r = Rec(name, pos=i)
                r.clk, r.frame = v >> 4 & 0xFFF, self.epoch * 256 + (v >> 16 & 0xFF)
                recs.append(r)
                i += nb
                continue
            bits = b & 7
            for x in body:
                bits = bits << 7 | x
            pos = 3 + 7 * (nb - 1)
            r = Rec(name, pos=i)
            f8 = clk = 0
            if timed:
                pos -= 8
                f8 = bits >> pos & 0xFF
                pos -= 12
                clk = bits >> pos & 0xFFF
            for k, w in spec:
                pos -= w
                r.f[k] = bits >> pos & ((1 << w) - 1)
            if name == 'EPOCH':
                self.epoch = r.f['epoch']
            if name == 'START':
                self.epoch = 0
            i += nb
            if timed:
                if self.epoch is None:
                    continue
                r.clk, r.frame = clk, self.epoch * 256 + f8
            recs.append(r)
        self.i = i
        return recs, errs


AIM_WANT = {'NV', 'MRX', 'OVF', 'START', 'EPOCH'}     # the records NvAim reads whole; the rest: their time
XTAL_MS = 12000.0                                # crystal cycles a ms (frame 31.25 us = 375 cycles)


class NvAim:
    """the cut timed on the board's clock: the edit's last NV store's crystal time, mapped into the Pi's
    clock by the lower envelope of (Pi arrival - board time) over the records of the last win_ms, plus x_ms.
    Which NV store is the last: those behind the edit's first MRX record (its MIDI sent from t_start on, Pi clock),
    at least n_min of them (a patch write: the program change's 7F10 about 8 ms in, then the 448 patch bytes about
    200 ms later within 1 ms: a gap alone would take the 7F10; an entry: 1), and no further NV store for gap_ms of
    board time behind the last (the stream's records go on, BLK every 32 ms when idle). A later NV store moves the
    anchor (fires later, never earlier: 'moved'). Fewer than n_min but no store for long_ms: the anchor taken, flagged
    'short'. Feed (record, arrival ns) in arrival order"""
    def __init__(self, t_start, n_min, gap_ms=20.0, win_ms=2000.0, long_ms=400.0):
        self.t_start, self.n_min, self.gap, self.win, self.long = t_start, n_min, gap_ms, win_ms, long_ms
        self.floor = []                          # (board ms, arrival ms - board ms)
        self.mrx0 = None
        self.nv = []
        self.last_ms = None
        self.damaged = []
        self.moved = 0
        self.final_at = None

    def add(self, r, t_arr, err=None):
        if err is not None:
            if self.mrx0 is not None and self.final_at is None:     # damage before the anchor stands
                self.damaged.append(err)
            return
        if r.kind == 'START':                    # a new run: a new time base (the crystal count from rst's end)
            self.floor, self.mrx0, self.nv, self.last_ms = [], None, [], None
            return
        if r.kind == 'OVF' and self.mrx0 is not None and self.final_at is None:
            self.damaged.append('OVF %d lost' % r.f.get('lost', 0))
        if not TYPES[BYNAME[r.kind]][3]:
            return
        ms = r.xtal / XTAL_MS
        self.floor.append((ms, t_arr / 1e6 - ms))
        self.last_ms = ms if self.last_ms is None else max(self.last_ms, ms)
        if r.kind == 'MRX' and self.mrx0 is None and t_arr >= self.t_start:
            self.mrx0 = ms
        elif r.kind == 'NV' and self.mrx0 is not None and ms >= self.mrx0:
            if self.final_at is not None:
                self.moved += 1
            self.nv.append(ms)

    def anchor(self):
        """(board ms of the anchor, 'final' / 'short' / None)"""
        if not self.nv or self.last_ms is None:
            return None, None
        quiet = self.last_ms - self.nv[-1]
        if len(self.nv) >= self.n_min and quiet >= self.gap:
            return self.nv[-1], 'final'
        if quiet >= self.long:
            return self.nv[-1], 'short'
        return self.nv[-1], None

    def offset(self, at_ms):
        """ms: Pi ms - board ms, the lowest over the records of win_ms up to at_ms (None: no record)"""
        ds = [d for x, d in self.floor if at_ms - self.win <= x <= at_ms + self.gap]
        return min(ds) if ds else None

    def fire_ns(self, x_ms):
        a, st = self.anchor()
        if st is None:
            return None
        if getattr(self, '_off_at', None) != a:          # once per anchor: offset() walks the whole list
            self._off_at, self._off = a, self.offset(a)
        off = self._off
        return None if off is None else int((a + off + x_ms) * 1e6)


def replay(data, idx, t_start, n_min, gap_ms=20.0, start=0):
    """an NvAim fed by a stored capture as the Pi would have read it (dbg.idx: per read the bytes so far and the Pi
    ns). Returns the aim at the moment its anchor became final: dict(anchor_ms, offset_ms, final_ns (the Pi time),
    state, n_nv, damaged, moved) and the decode's work (bytes)"""
    st = Stream(start, AIM_WANT)
    aim = NvAim(t_start, n_min, gap_ms)
    out = None
    for n, t in idx:
        recs, errs = st.feed(data, n)
        for e in errs:
            aim.add(None, t, e)
        for r in recs:
            aim.add(r, t)
        a, state = aim.anchor()
        if state and out is None:
            aim.final_at = t
            out = dict(anchor_ms=a, offset_ms=aim.offset(a), final_ns=t, state=state, n_nv=len(aim.nv))
    if out:
        out.update(damaged=list(aim.damaged), moved=aim.moved, last_anchor_ms=aim.nv[-1])
    return out, aim


def split_runs(recs):
    runs, cur = [], None
    for r in recs:
        if r.kind == 'START':
            cur = [r]
            runs.append(cur)
        elif cur is not None:
            cur.append(r)
    return runs


def damage(data, recs, errs, run):
    """what the link lost or changed inside a run (the records of one START, from split_runs): [(position, frame of
    the last good record before it, text)], in stream order. A decode error behind the run's START; a BLK whose crc_s
    is not the CRC32 of the bytes received from the START or BLK record before it up to its own first byte (a lost,
    an inserted or a changed byte, also where the records around it still decode: a cut that falls on a record's
    boundary, a lost EPOCH). The port's FIFO losses are not damage of the link: OVF records say them."""
    if not run:
        return []
    lo = run[0].pos
    hi = run[-1].pos
    out = [(p, None, t) for p, t in errs if lo < p <= hi]
    prev = run[0]
    for r in run:
        if r.kind == 'BLK':
            got = zlib.crc32(data[prev.pos:r.pos])
            if got != r.crc_s:
                out.append((r.pos, None, f'byte {prev.pos}-{r.pos} (block {r.k}): byte CRC32 {got:08x}, the port sent '
                                         f'{r.crc_s:08x}'))
            prev = r
    timed = [r for r in run if TYPES[BYNAME[r.kind]][3]]
    res = []
    for p, _, t in sorted(out):
        before = [r for r in timed if r.pos < p]
        res.append((p, before[-1].frame if before else 0, t))
    return res


def selftest():
    import random
    rng = random.Random(5)
    stream, want = bytearray(), []
    fr = 0
    stream += encode(0, {'nrst': 2, 'boot': 0, 'settings': 0, 'build': 0xDEADBEEF})
    want.append(('START', 0, 0, (2, 0, 0, 0xDEADBEEF)))
    epoch = 0
    for _ in range(3000):
        fr += rng.choice((0, 0, 1, 3, 40, 300))
        c = rng.randrange(3072)
        t = rng.choice((2, 3, 4, 5, 6, 7, 8, 9))
        name, nb, spec, timed = TYPES[t]
        vals = {k: rng.randrange(1 << w) for k, w in spec}
        if fr >> 8 != epoch:
            epoch = fr >> 8
            stream += encode(1, {'epoch': epoch})
            want.append(('EPOCH', 0, 0, (epoch,)))
        stream += encode(t, vals, fr & 0xFF, c)
        want.append((name, fr, c, tuple(vals[k] for k, _ in spec)))
    vals = {k: rng.randrange(1 << w) for k, w in TYPES[10][2]}
    vals['crc_s'] = zlib.crc32(bytes(stream))                 # the bytes from the START up to the BLK
    stream += encode(10, vals)
    want.append(('BLK', 0, 0, tuple(vals[k] for k, _ in TYPES[10][2])))
    stream += encode(12, {'hw': 2643})
    want.append(('FILL', 0, 0, (2643,)))
    recs, errs = decode(bytes(stream))
    got = [(r.kind, r.frame if TYPES[BYNAME[r.kind]][3] else 0, r.clk, tuple(r.f.values())) for r in recs]
    ok = not errs and got == want
    print(f's5dbg selftest: {len(want)} records encoded and decoded: {"equal" if ok else "DIFFER"}')
    # the decode in pieces (Stream: the Pi's live decode) gives the same records, in any cut of the bytes
    ref, _ = decode(bytes(stream))
    pieces = Stream()
    got, k = [], 0
    while k < len(stream):
        k = min(len(stream), k + rng.choice((1, 2, 7, 64, 333)))
        got += pieces.feed(bytes(stream), k)[0]
    okp = [(r.kind, r.xtal, r.f) for r in got] == [(r.kind, r.xtal, r.f) for r in ref]
    mid = Stream(len(stream) // 2 + 3)
    gm = mid.feed(bytes(stream), len(stream))[0]
    tail = [(r.kind, r.xtal, r.f) for r in ref if r.pos >= gm[0].pos] if gm else []
    first_ep = next((i for i, r in enumerate(ref) if r.pos >= (gm[0].pos if gm else 0) and r.kind == 'EPOCH'), None)
    okm = bool(gm) and [(r.kind, r.xtal, r.f) for r in gm if r.pos >= ref[first_ep].pos] == \
        [x for x, r in zip(tail, [r for r in ref if r.pos >= gm[0].pos]) if r.pos >= ref[first_ep].pos]
    print(f's5dbg selftest: the decode in pieces equals the whole ({len(got)} records); begun in the middle, the '
          f'same records behind the first EPOCH: {"right" if okp and okm else "WRONG"}')
    ok = ok and okp and okm
    # a record out of order across an epoch boundary (the serializer's priority: a few clocks late): its own EPOCH
    s2 = encode(0, {'nrst': 1, 'boot': 0, 'settings': 0, 'build': 0}) + encode(1, {'epoch': 1}) + \
        encode(2, {'off': 1, 'data': 2}, 0x00, 5) + encode(1, {'epoch': 0}) + encode(2, {'off': 1, 'data': 3}, 0xFF, 3070)
    r2, e2 = decode(s2)
    ok2 = not e2 and [r.frame for r in r2 if r.kind == 'LA32'] == [256, 255]
    print(f's5dbg selftest: a late record across an epoch: frames {[r.frame for r in r2 if r.kind == "LA32"]}: '
          f'{"right" if ok2 else "WRONG"}')
    # a cut record and a stray byte are errors, the records around them survive
    s3 = encode(2, {'off': 1, 'data': 2}, 1, 1)[:3] + encode(4, {'a': 1, 'data': 9}, 1, 2) + b'\x05' + \
        encode(4, {'a': 2, 'data': 9}, 1, 3)
    r3, e3 = decode(s3)
    ok3 = len(e3) == 2 and [r.kind for r in r3] == ['CHO', 'CHO']
    print(f's5dbg selftest: a cut record and a stray byte: {len(e3)} errors, {[r.kind for r in r3]}: '
          f'{"right" if ok3 else "WRONG"}')
    # the link's damage (the board gate of 2026-12-06: the four kinds seen in its captures): clean, a byte inserted
    # inside a record, a cut that falls on record boundaries (decodes without an error), a lost EPOCH
    clean = bytes(stream)
    run = split_runs(recs)[0]
    d0 = damage(clean, recs, errs, run)
    starts = [r.pos for r in recs]
    mid = starts[len(starts) // 2]
    ep = next(r.pos for r in recs if r.kind == 'EPOCH' and r.pos > mid)
    cases = (('a byte inserted', clean[:mid + 3] + b'\x00' + clean[mid + 3:]),
             ('records cut on their boundaries', clean[:mid] + clean[starts[len(starts) // 2 + 5]:]),
             ('an EPOCH lost', clean[:ep] + clean[ep + 3:]))
    ok4 = not d0
    res = []
    for name, bad in cases:
        rb, eb = decode(bad)
        dmg = damage(bad, rb, eb, split_runs(rb)[0])
        res.append(f'{name}: {len(dmg)}')
        ok4 = ok4 and len(dmg) > 0
    print(f's5dbg selftest: the link\'s damage: clean {len(d0)}, ' + ', '.join(res) + f': {"right" if ok4 else "WRONG"}')
    return ok and ok2 and ok3 and ok4


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'selftest':
        sys.exit(0 if selftest() else 1)
    if len(sys.argv) > 2 and sys.argv[1] == 'dump':
        recs, errs = decode(open(sys.argv[2], 'rb').read())
        for r in recs:
            print(r.kind, r.frame, r.clk, ' '.join(f'{k}={v:X}' for k, v in r.f.items()))
        for p, e in errs:
            print('error:', e)
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] == 'fill':
        recs, errs = decode(open(sys.argv[2], 'rb').read())
        for i, run in enumerate(split_runs(recs)):
            f = [r.hw for r in run if r.kind == 'FILL']
            print(f'run {i} (START nrst {run[0].nrst}, boot {run[0].boot}): ' +
                  (f'the fill mark {f[-1]} bytes of {FIFO} ({len(f)} FILL records); a record is dropped only above '
                   f'{FIFO - LONGEST}' if f else 'no FILL record (a build without it, or no block behind done)'))
        sys.exit(0)
    print(__doc__)
    sys.exit(2)
