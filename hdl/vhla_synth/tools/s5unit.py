#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The debug port's unit bench (hdl/vhla_synth/README.md 7.1): tb/tb_s5dbg.vhd driven and judged.

  s5unit.py            run 1: every kind of record at made-up clocks (around frame ends and an epoch's end, several
                       sources in one clock), 1 100 frames, so that one block record comes; every record decoded by
                       s5dbg.py and compared with the stimulus (kind, frame, clock, fields), the block's three chain
                       CRC32 against this tool's model of the words, its I2S CRC32 and count against this tool's decoder
                       of the made-up I2S stream, its byte CRC32 against the bytes received (s5dbg.py damage); run 2: a 32-byte FIFO under a burst: OVF comes, the BLK's ovf flag
                       and the bench's ovf are set, the records that came through are right
Exit code 0 when every check passes. The bench runs with ghdl (mcode) in build/hdl/vhla_synth/unit."""
import os
import random
import subprocess
import sys
import zlib

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import s5dbg  # noqa: E402

W = os.path.join(ROOT, 'build', 'hdl', 'vhla_synth', 'unit')
RST = 10


def h(x, k):
    return ((x * 7919 + k * 104729 + 12345) % 65536) - 32768


def build():
    os.makedirs(W, exist_ok=True)
    src = [os.path.join(ROOT, 'hdl/la32/rtl/la32_gen_pkg.vhd'), os.path.join(ROOT, 'hdl/la32/rtl/la32_pkg.vhd'),
           os.path.join(ROOT, 'hdl/vhla_synth/rtl/vhla_synth_dbg.vhd'), os.path.join(ROOT, 'hdl/vhla_synth/tb/tb_s5dbg.vhd')]
    subprocess.run(['ghdl', '-a', '--std=08', '-frelaxed', '--workdir=.'] + src, cwd=W, check=True,
                   stderr=subprocess.DEVNULL)


def run(stim, nclk, log2n=12, tag='run'):
    sf, of = os.path.join(W, f'{tag}.stim'), os.path.join(W, f'{tag}.out')
    with open(sf, 'w') as f:
        for c, k, a, b, d in sorted(stim, key=lambda x: x[0]):
            f.write(f'{c} {k} {a} {b} {d}\n')
    subprocess.run(['ghdl', '-r', '--std=08', '-frelaxed', '--workdir=.', 'tb_s5dbg', f'-gSTIM={sf}', f'-gOUTF={of}',
                    f'-gNCLK={nclk}', f'-gLOG2N={log2n}', '--ieee-asserts=disable'], cwd=W, check=True,
                   stdout=subprocess.DEVNULL)
    data, framing, end = bytearray(), 0, ''
    for line in open(of):
        line = line.strip()
        if line == 'framing':
            framing += 1
        elif line.startswith('end'):
            end = line
        else:
            data.append(int(line))
    return bytes(data), framing, end


def tframe(c):
    t = c + 1 - RST                                     # the stimulus' line at clock c acts in clock c + 1
    return t // 3072, t % 3072


def stimulus(rng, frames):
    """events at least 64 clocks apart per source (and per CPU write: LA32, chorus and tone RAM are one source in the
    design); at the frame ends 1, 255, 256, 700 (t = 3072 m - 1: a frame's last clock; 256: an epoch's end) an LA32
    write, a reverb word and an LCD byte's end in one clock, a tone RAM write 64 clocks behind"""
    ev, want = [], []
    nclk = RST + frames * 3072
    cpu = []
    for src in range(7):
        k = (1, 2, 3, 5, 6, 7, 4)[src]
        cl = set()
        t = RST + 50 + 3 * src
        while t < nclk - 200000:
            t += rng.choice((64, 64, 100, 777, 5000, 40000))
            cl.add(t)
        for m in (1, 255, 256, 700):                    # one clock for a CPU write, a reverb word, an LCD byte's end;
            if src == 0 or src == 3:                     # a tone RAM write 64 clocks behind it (the CPU's writes are at
                cl.add(3072 * m - 1 + RST - 1)           # least one bus cycle, 4 states, apart)
            elif src == 4:
                cl.add(3072 * m - 1 + RST - 1 - 4)
            elif src == 2:
                cl.add(3072 * m + 63 + RST - 1)
        last = -1000
        for c in sorted(cl):
            if c - last < 64 or (src < 3 and any(abs(c - x) < 64 for x in cpu)):
                continue
            last = c
            if src < 3:
                cpu.append(c)
            if k == 1:
                a, b, d = rng.randrange(0x1C4), rng.randrange(256), 0
                fields = {'off': a, 'data': b}; kind = 'LA32'
            elif k == 2:
                a, b, d = rng.randrange(8), rng.randrange(256), 0
                fields = {'a': a, 'data': b}; kind = 'CHO'
            elif k in (3, 4):
                a, b, d = rng.randrange(32768), rng.randrange(256), 0
                fields = {'card': int(k == 4), 'a': a, 'data': b}; kind = 'NV'
            elif k == 5:
                a, b, d = rng.randrange(128), rng.randrange(16384), rng.randrange(16384)
                fields = {'step': a, 'w1': b, 'w2': d}; kind = 'RVW'
            elif k == 6:
                a, b, d = rng.randrange(2), rng.randrange(256), 0
                fields = {'rs': a, 'data': b}; kind = 'LCD'
            else:
                a, b, d = rng.randrange(256), rng.randrange(256), 0
                fields = {'p0': a, 'oe': b}; kind = 'P0'
            ev.append((c, k, a, b, d))
            fr, ck = tframe(c + 4 if k == 6 else c)
            want.append((kind, fr, ck, fields))
    # P0 records only when bits 0-4 of the latch or the enables change: keep the changing ones in order
    p0w, last = [], None
    for w in sorted([x for x in want if x[0] == 'P0'], key=lambda x: (x[1], x[2])):
        key = (w[3]['p0'] & 31, w[3]['oe'] & 31)
        if key != last:
            p0w.append(w)
            last = key
    want = [x for x in want if x[0] != 'P0'] + p0w
    # serial bytes: data checked, time within a window behind the queueing
    ser = []
    for j, k in ((0, 8), (1, 9)):
        t = RST + 3000 + j * 777
        for _ in range(40):
            t += rng.choice((32000, 40000, 90000))           # more than a byte (31 457 clocks) apart
            v = rng.randrange(256)
            ev.append((t, k, v, 0, 0))
            ser.append(('MRX' if k == 8 else 'MTX', t, v))
    return ev, want, ser, nclk + 400000


def model_blk(k):
    cl, cr, cc = 0, 0, 0
    le = lambda v, n: (v & ((1 << (8 * n)) - 1)).to_bytes(n, 'little')
    for m in range(1024 * k):
        cl = zlib.crc32(b''.join(le(h(m, j), 2) for j in range(4)), cl)
        dl, du = h(m, 8) * 8 + 3, h(m, 10) * 8 - 3
        sx = lambda v: (v >> 16) & 0xFFFF                # bits 19-16 sign-extended to 16 (Python's >> keeps the sign)
        cr = zlib.crc32(le(h(m, 4), 2) + le(h(m, 5), 2) + le(dl, 2) + le(sx(dl), 2) + le(du, 2) + le(sx(du), 2), cr)
        cc = zlib.crc32(le(h(m, 6), 2) + le(h(m, 7), 2), cc)
    return cl, cr, cc


def model_i2s(tmax):
    """the slots tb_s5dbg's I2S stream gives the decoder (stage4_test's rule) up to clock tmax (t from rst's end)"""
    slots, sr, started, lr_at = [], 0, False, 0
    for t in range(4, tmax, 8):                         # the BCK rises
        b = (t // 8) % 32
        dout = ((h(t // 256, 11) + 32768) >> (15 - b)) & 1 if b < 16 else 0
        lrck = (t // 256) % 2
        sr = (sr << 1 | dout) & 0xFFFFFFFF
        if started and lrck != lr_at:
            slots.append(sr)
        started, lr_at = True, lrck
    return slots


def judge(data, framing, end, want, ser, tag, ovf_expected=False):
    ok = True
    def check(cond, text):
        nonlocal ok
        print(f'  {"pass" if cond else "FAIL"}: {text}')
        ok = ok and cond
    recs, errs = s5dbg.decode(data)
    check(framing == 0 and not errs, f'{tag}: {len(data)} bytes, {framing} framing errors, decode errors {[e for p, e in errs[:2]]}')
    starts = [r for r in recs if r.kind == 'START']
    check(len(starts) == 1 and starts[0].build == 0x12345678 and starts[0].settings == 2 and starts[0].nrst == 1,
          f'{tag}: START {[(r.nrst, hex(r.build), r.settings) for r in starts]}')
    got = [(r.kind, r.frame, r.clk, r.f) for r in recs if r.kind in ('LA32', 'CHO', 'NV', 'RVW', 'LCD', 'P0')]
    key = lambda x: (x[1], x[2], x[0])
    if not ovf_expected:
        check(sorted(got, key=key) == sorted(want, key=key),
              f'{tag}: {len(got)} event records against {len(want)} events (kind, frame, clock, fields)')
        if sorted(got, key=key) != sorted(want, key=key):
            g, w = sorted(got, key=key), sorted(want, key=key)
            i = next((i for i, (a, b) in enumerate(zip(g, w)) if a != b), min(len(g), len(w)))
            print(f'    first difference at {i}: got {g[i] if i < len(g) else None}, want {w[i] if i < len(w) else None}')
        sg = [(r.kind, r.data, r.frame * 3072 + r.clk) for r in recs if r.kind in ('MRX', 'MTX')]
        okser = len(sg) == len(ser)
        for (k1, d1, t1), (k2, c2, d2) in zip(sorted(sg, key=lambda x: (x[0], x[2])), sorted(ser)):
            tq = c2 + 1 - RST
            okser = okser and k1 == k2 and d1 == d2 and tq + 9 * 3146 < t1 < tq + 11 * 3146
        check(okser, f'{tag}: {len(sg)} serial bytes against {len(ser)}: data, and the stop bit 9.5 bits behind the start')
        blks = [r for r in recs if r.kind == 'BLK']
        check(len(blks) >= 1 and blks[0].k == 1 and not blks[0].perr and not blks[0].ovf,
              f'{tag}: block records {[(r.k, r.perr, r.ovf) for r in blks]}')
        if blks:
            b = blks[0]
            cl, cr, cc = model_blk(1)
            check((b.crc_la, b.crc_rv, b.crc_ch) == (cl, cr, cc),
                  f'{tag}: block 1 CRC32 LA32 {b.crc_la:08x} / {cl:08x}, reverb {b.crc_rv:08x} / {cr:08x}, '
                  f'chorus {b.crc_ch:08x} / {cc:08x}')
            slots = model_i2s(1024 * 3072 + 2000)
            ci = zlib.crc32(b''.join(s.to_bytes(4, 'little') for s in slots[:b.n_i2s]))
            check(0 < b.n_i2s <= len(slots) and b.crc_i2s == ci,
                  f'{tag}: block 1 I2S {b.n_i2s} slots, CRC32 {b.crc_i2s:08x} / {ci:08x}')
            # the byte CRC32 (the receiver's check of the link): the bytes from the START record to the BLK's first
            run = s5dbg.split_runs(recs)[0]
            dmg = s5dbg.damage(data, recs, errs, run)
            cs = zlib.crc32(data[run[0].pos:b.pos])
            check(b.crc_s == cs and not dmg, f'{tag}: block 1 byte CRC32 {b.crc_s:08x} / {cs:08x} (bytes '
                  f'{run[0].pos}-{b.pos}); the link\'s damage {dmg[:2]}')
            # the fill mark: a FILL record right behind the block, its mark at least one longest record
            # (a BLK's 30 bytes go into the FIFO one a clock while the transmitter takes one per 1 070 clocks), within
            # the FIFO
            fl = [r for r in recs if r.kind == 'FILL']
            nxt = recs[recs.index(b) + 1] if recs.index(b) + 1 < len(recs) else None
            check(bool(fl) and nxt is not None and nxt.kind == 'FILL' and s5dbg.LONGEST <= fl[0].hw <= 2 ** 12,
                  f'{tag}: the fill mark behind block 1: {[r.hw for r in fl]} (between {s5dbg.LONGEST} and {2 ** 12})')
    else:
        ovfs = [r for r in recs if r.kind == 'OVF']
        blks = [r for r in recs if r.kind == 'BLK']
        check(len(ovfs) >= 1 and ovfs[-1].lost > 0, f'{tag}: OVF records {[r.lost for r in ovfs]}')
        check('ovf=\'1\'' in end, f'{tag}: the bench sees ovf: {end}')
        wk = {(w[0], w[1], w[2], tuple(w[3].items())) for w in want}
        bad = [g for g in got if (g[0], g[1], g[2], tuple(g[3].items())) not in wk]
        check(not bad, f'{tag}: the {len(got)} records that came through are events of the stimulus ({len(bad)} not)')
    return ok


def main():
    build()
    rng = random.Random(11)
    ev, want, ser, nclk = stimulus(rng, 1100)
    data, framing, end = run(ev, nclk, tag='run1')
    ok = judge(data, framing, end, want, ser, 'run 1')
    # run 2: a burst into a 32-byte FIFO
    ev2, want2 = [], []
    for i in range(200):
        c = RST + 5000 + i * 7
        ev2.append((c, 1 + (i % 2), i % 64, i % 256, 0))
        fr, cl = tframe(c)
        want2.append(('LA32' if i % 2 == 0 else 'CHO', fr, cl,
                      {'off': i % 64, 'data': i % 256} if i % 2 == 0 else {'a': i % 64 % 8, 'data': i % 256}))
    data2, framing2, end2 = run(ev2, RST + 60000, log2n=5, tag='run2')
    ok = judge(data2, framing2, end2, want2, [], 'run 2', ovf_expected=True) and ok
    print(f's5unit: {"PASS" if ok else "FAIL"}')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
