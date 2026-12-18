# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The LA32 scheduled reference (model/tools/la32/la32sched.h) against la32.cpp, and both against the stored bench captures
(docs/la32_registers.md, "The scheduled reference").

  checkla32.py scripts     make check-la32: the cycle table's checker, then every check script through la32sim --both (the
                           scheduled machine = la32.cpp word for word: accumulators, slot outputs, status / INTF, state,
                           the /INT pin at every slot start), the access / width check of every operation, the output word's
                           saturation and where it acts (clamp_place), the even ring slots against their rule (ringeven:
                           each model alone)
  checkla32.py plants      make check-la32-plants (once, when the check changes: docs/checks.md rule 3): the three planted
                           faults, each must make --both fail by its own comparison: `rom` and `ring` in the reference,
                           LA32SCHED_FAULT; `int-at-test` in la32.cpp, build/la32sim-plant-int, compiled with
                           LA32_PLANT_INT_AT_TEST: /INT falls at the test, the emulator's earlier rule, which only the pin
                           comparison may catch
  checkla32.py captures    make check-la32-captures: the stored DR-bus captures of 2026-11-15 replayed from their fitted states
                           through la32.cpp and through the scheduled reference, each word against the documented result
  checkla32.py write       only write the check scripts to build/la32check/ (to run them by hand)

The check scripts are generated here (deterministic; the random ones from fixed seeds) and cover: every slot type (synth saw /
square, PCM interpolating and two-level, the ring stage synth x synth and synth x PCM, the ring bit in an interpolating PCM slot,
the ring bit in slot 0 and in an even slot), ramps (rates, both directions, arrivals, the wrong side, hold, rewrites in
mid-frame, interrupts acknowledged by writes between slots), smoothing slew (file-5 targets over their range), both PCM
decodes (1C1 bit 6), one-shot ends, the pairings 55 / E1, 55 / C1, 75 / F1 and others with held and released leaders, pan 0-7
on all four outputs, an overflowing sum, and random register traffic. LA32_FWLOG="FILE ..." adds emulator LA32 logs (d550emu
--la32-log), replayed with every write between the slots its time falls in (logt)."""
import os
import random
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
SIM = os.path.join(ROOT, 'build', 'la32sim')
SIM_PLANT_INT = os.path.join(ROOT, 'build', 'la32sim-plant-int')
OUT = os.path.join(ROOT, 'build', 'la32check')


def reg(f, p):
    return f * 64 + p * 2


class Script:
    def __init__(self):
        self.lines = []

    def w(self, f, p, v):
        self.lines.append(f'w {reg(f, p):X} {v & 0xffff:X}')

    def b(self, off, v):
        self.lines.append(f'b {off:X} {v & 0xff:X}')

    def slotw(self, s, f, p, v):
        self.lines.append(f'slotw {s} {reg(f, p):X} {v & 0xffff:X}')

    def run(self, n):
        self.lines.append(f'run {n}')

    def out(self, n):
        self.lines.append(f'out {n}')

    def ctl(self, c0, c1, c3=0x60):
        self.b(0x1C2, 0); self.b(0x1C1, c1); self.b(0x1C0, c0); self.b(0x1C3, c3)

    def smooth(self, vals=(0x8000, 0x8000, 0xF236)):
        for g in range(4):
            for k, v in enumerate(vals):
                self.w(5, 8 * g + k, v)

    def part(self, p, ctrl, wave, f0, f2, pitch):
        self.w(0, p, f0); self.w(2, p, f2); self.w(1, p, wave); self.w(4, p, ctrl); self.w(3, p, pitch)

    def ack(self, frames, every=5, rng=None):
        """run frames, with a write between two slots every `every` frames (it acknowledges a pending interrupt): file 5 entry
        3 of a group (an entry the machine neither reads nor writes)"""
        rng = rng or random.Random(1)
        for k in range(0, frames, every):
            self.slotw(rng.randrange(32), 5, 3 + 8 * rng.randrange(4), rng.randrange(65536))
            self.out(min(every, frames - k))

    def text(self):
        return '\n'.join(self.lines) + '\n'


def ctrl(pcm=0, mode=1, ring=0, out=0, pan=7, hi=0x01):
    return hi << 8 | pcm << 7 | mode << 6 | ring << 5 | out << 3 | pan


def s_synth():
    s = Script(); s.ctl(0x55, 0xE1); s.smooth()
    rng = random.Random(11)
    for p in range(32):
        s.part(p, ctrl(0, p & 1, 0, p & 3, rng.randrange(8), hi=rng.randrange(256)), rng.randrange(65536),
               rng.randrange(256) << 8 | 0x7F, rng.randrange(256) << 8 | 0x7F, 0x6000 + rng.randrange(0x7000))
    for k in range(12):
        s.ack(250, 7, rng)
        for p in rng.sample(range(32), 8):
            s.w(rng.choice((0, 1, 2, 4)), p, rng.randrange(65536) & ~0x80 if rng.random() < .5 else rng.randrange(65536))
            s.w(3, p, 0x5000 + rng.randrange(0x9000))
        # CTRL with the synth bit kept, every value of b15-8
        for p in range(32):
            s.w(4, p, (k * 32 + p) % 256 << 8 | (rng.randrange(128) & 0x7F))
    return s


def s_pcm():
    s = Script(); s.ctl(0x55, 0xE1); s.smooth()
    rng = random.Random(12)
    waves = [0x40, 0x54, 0x5A, 0x9C, 0xB1, 0x60, 0x80, 0xBF]
    for p in range(32):
        lc = rng.randrange(256)
        s.part(p, lc << 8 | 0x80 | (p & 1) << 6 | (p & 3) << 3 | rng.randrange(8),
               rng.choice(waves) << 8 | rng.choice(waves), 0xFF7F, rng.randrange(256) << 8 | 0x7F, 0x8000 + rng.randrange(0x3000))
    for k in range(10):
        s.ack(300, 3, rng)
        if k == 4:
            s.b(0x1C1, 0xA1)      # 1C1 bit 6 off: the coarse decode
        if k == 7:
            s.b(0x1C1, 0xE1)
        for p in rng.sample(range(32), 10):
            lc = rng.randrange(256)
            s.w(4, p, lc << 8 | 0x80 | rng.randrange(2) << 6 | rng.randrange(4) << 3 | rng.randrange(8))
            s.w(1, p, rng.choice(waves) << 8 | rng.choice(waves))
            s.w(3, p, 0x7000 + rng.randrange(0x5000))
    return s


def s_ring():
    s = Script(); s.ctl(0x55, 0xC1); s.smooth()
    rng = random.Random(13)
    for p in range(32):
        r = p & 1 or p in (0, 2)                                    # odd slots, slot 0 (partner 31) and an even slot
        pcm = p in (5, 9, 13, 31, 2)
        mode = 0 if p in (5, 9, 31) else 1                          # 5 / 9 / 31: two-level PCM; 13 and 2: interpolating
        c = (rng.randrange(256) << 8 if not pcm else 0x88 << 8) | pcm << 7 | (mode if pcm else p >> 1 & 1) << 6 | r << 5 | \
            (p & 3) << 3 | rng.randrange(8)
        s.part(p, c, (0xB1B1 if pcm else rng.randrange(65536)), 0xFF7F, rng.randrange(0x60, 0x100) << 8 | 0x7F,
               0x8000 + rng.randrange(0x2800))
    for k in range(8):
        s.ack(300, 11, rng)
        for p in rng.sample(range(32), 6):
            s.w(3, p, 0x7800 + rng.randrange(0x3000))
            s.w(1, p, rng.randrange(65536))
    return s


# the ring bit on an even slot (docs/la32_registers.md, CTRL b5): such a slot adds nothing to the accumulators (Nuked-MT32
# 5dc6688, not measured by us); its output before the ring stage still feeds the odd slot after it. Each slot on its own
# accumulator (side A: pan 7, side B: pan 0): (slot, pcm, mode, ring, out, pan, accumulator, must be zero)
RINGEVEN = [(15, 0, 1, 0, 0, 7, 0, False),   # the even ring slot's partner, audible: the even slot's own product is not 0
            (16, 0, 1, 1, 1, 7, 1, True),    # synth, ring bit, even slot: silent
            (17, 0, 0, 1, 2, 7, 2, False),   # synth, ring bit, odd slot beside it: the product with slot 16
            (18, 0, 1, 0, 3, 7, 3, False),   # synth, even, no ring bit
            (3, 0, 0, 0, 0, 0, 4, False),    # partner of slot 4
            (4, 1, 0, 1, 1, 0, 5, True),     # two-level PCM, ring bit, even slot: silent
            (6, 1, 1, 1, 2, 0, 6, True),     # interpolating PCM, ring bit (no ring stage), even slot: silent
            (5, 1, 0, 1, 3, 0, 7, False)]    # two-level PCM, ring bit, odd slot beside slot 4


def s_ringeven(frames=240):
    s = Script(); s.ctl(0x55, 0xC1); s.smooth()
    rng = random.Random(18)
    for p, pcm, mode, ring, out, pan, _, _ in RINGEVEN:
        c = (0x88 << 8 if pcm else 0x01 << 8) | pcm << 7 | mode << 6 | ring << 5 | out << 3 | pan
        s.part(p, c, 0xB1B1 if pcm else rng.randrange(65536), 0xFF7F, 0xE07F, 0x8000 + rng.randrange(0x2800))
    s.out(frames // 2)
    for p, *_ in RINGEVEN:
        s.w(3, p, 0x7800 + rng.randrange(0x3000))
    s.out(frames - frames // 2)
    return s


def ringeven(sim=SIM):
    """the even ring slots' accumulators are 0 in every frame and every other one is not always 0, in la32.cpp and in the
    scheduled reference (each run alone: --both compares the two with each other, this compares each with the rule)"""
    os.makedirs(OUT, exist_ok=True)
    p = os.path.join(OUT, 'ringeven.txt')
    open(p, 'w').write(s_ringeven().text())
    bad = 0
    for args, nm in (([], 'la32.cpp'), (['--sched'], 'reference')):
        r = subprocess.run([sim] + args, stdin=open(p), capture_output=True, text=True, cwd=ROOT)
        rows = [[int(x) for x in l.split()] for l in r.stdout.splitlines() if len(l.split()) == 8]
        nz = [sum(1 for x in rows if x[k]) for k in range(8)]
        ok = r.returncode == 0 and len(rows) == 240 and all(
            (nz[acc] == 0) if zero else (nz[acc] > len(rows) // 2) for _, _, _, _, _, _, acc, zero in RINGEVEN)
        print(f'ring bit on an even slot ({nm}): {len(rows)} frames, frames with a non-zero sum per accumulator ' +
              ' '.join(f'{k}:{n}' for k, n in enumerate(nz)) + ' (the even ring slots: accumulators 1, 5, 6 must be 0)' +
              ('' if ok else '   FAIL'))
        bad += not ok
    return bad


def s_ramps():
    s = Script(); s.ctl(0x55, 0xE1, 0xF0); s.smooth()
    rng = random.Random(14)
    for p in range(32):
        s.part(p, ctrl(0, 1, 0, p & 3, 7 if p & 2 else 0), 0x8000, rng.randrange(256) << 8 | rng.randrange(256),
               rng.randrange(256) << 8 | rng.randrange(256), 0xF000 | rng.randrange(0x1000))
    s.run(50)
    for p in range(32):
        s.w(3, p, 0x8000 + rng.randrange(0x2000))
    for k in range(40):
        s.ack(60, rng.choice((1, 2, 4)), rng)
        for _ in range(12):
            p = rng.randrange(32)
            f = rng.choice((0, 2))
            v = rng.randrange(256) << 8 | rng.choice((0, 0x7F, 0xFF, 0x80, 0x01, 0x81)) if rng.random() < .3 else rng.randrange(65536)
            (s.slotw(rng.randrange(32), f, p, v) if rng.random() < .5 else s.w(f, p, v))
        if k % 10 == 9:
            p = rng.randrange(32)
            s.w(3, p, 0xF000 | rng.randrange(0x1000))      # hold and release again
            s.b(0x1C3, rng.choice((0x00, 0x60, 0xF0, 0xFF)))
            s.run(20)
            s.w(3, p, 0x9000)
    return s


def s_pairs():
    s = Script(); s.smooth()
    rng = random.Random(15)
    for p in range(32):
        s.part(p, ctrl(0, 1, (p & 1) and rng.random() < .5, p & 3, rng.randrange(8)), rng.randrange(65536), 0xFF7F,
               rng.randrange(0x80, 0x100) << 8 | 0x7F, 0xFFFF)
    for c0, c1 in ((0x55, 0xE1), (0x55, 0xC1), (0x75, 0xF1), (0x55, 0xD1), (0x00, 0xE1), (0xFF, 0xC1), (0xAA, 0xF5),
                   (0x55, 0x81), (0x33, 0x99), (0xCC, 0xED)):
        s.ctl(c0, c1)
        for p in range(32):
            s.w(3, p, 0xFFFF)
        s.run(30)
        order = list(range(32)); rng.shuffle(order)
        for p in order[:20]:
            s.slotw(rng.randrange(32), 3, p, 0x8000 + rng.randrange(0x2000))
            s.out(rng.randrange(1, 6))
        s.ack(200, 9, rng)
        for p in rng.sample(range(32), 6):
            s.w(3, p, 0xF000 | rng.randrange(0x1000))      # a leader held again: its followers with it
        s.ack(100, 9, rng)
    return s


def s_pan():
    s = Script(); s.ctl(0x55, 0xE1); s.smooth()
    for p in range(32):
        s.part(p, ctrl(0, p & 1, 0, p >> 3, p & 7), 0x9E00 + p * 3, 0xFF7F, 0xE07F + (p << 8) % 0x1F00, 0x8000 + 0x111 * p)
    s.out(600)
    for p in range(32):
        s.w(4, p, ctrl(0, p & 1, 0, p & 3, (p >> 2) & 7))
    s.out(600)
    return s


def s_overflow():
    s = Script(); s.ctl(0x55, 0xE1); s.smooth((0x8000, 0x8000, 0xFFFF))
    for p in range(32):
        loud_pcm = p % 4 == 3
        c = (0x88 << 8 | 0x80 | 1 << 6 if loud_pcm else 0x0140) | (0 if p & 1 else 2) << 3 | (7 if p & 1 else 0)
        s.part(p, c, 0xB1B1 if loud_pcm else 0xFF00, 0xFF7F, 0xFF7F, 0x7000 + 0x40 * p)
    s.out(1500)
    return s


def s_smooth():
    s = Script(); s.ctl(0x55, 0xE1); s.smooth()
    rng = random.Random(17)
    for p in range(32):
        s.part(p, ctrl(0, p & 1, 0, p & 3, 7), rng.randrange(65536), rng.randrange(0x40, 0x100) << 8 | 0x7F,
               rng.randrange(0x80, 0x100) << 8 | 0x7F, 0x8800 + rng.randrange(0x1000))
    vals = [0x0000, 0xFFFF, 0x8000, 0x7FFF, 0x2000, 0xE000, 0x6000, 0xA000, 0xF5FF, 0x0001, 0xC000, 0x4000]
    for k in range(24):
        for g in range(4):
            for e in range(3):
                if rng.random() < .6:
                    (s.slotw(rng.randrange(32), 5, 8 * g + e, rng.choice(vals)) if rng.random() < .5 else
                     s.w(5, 8 * g + e, rng.choice(vals + [rng.randrange(65536)])))
        s.ack(rng.choice((40, 150, 600)), 13, rng)
    return s


def s_fuzz(seed):
    s = Script()
    rng = random.Random(seed)
    s.ctl(rng.randrange(256), rng.randrange(256), rng.randrange(256))
    for f in range(6):
        for p in range(32):
            s.w(f, p, rng.randrange(65536))
    for k in range(60):
        n = rng.randrange(1, 40)
        for _ in range(n):
            f, p, v = rng.randrange(6), rng.randrange(32), rng.randrange(65536)
            if f in (0, 2) and rng.random() < .5:
                v = v & 0xFF00 | rng.choice((0, 0x7F, 0xFF, 0x7E, 0x80, 0x81))
            if f == 3 and rng.random() < .3:
                v |= 0xF000
            (s.slotw(rng.randrange(32), f, p, v) if rng.random() < .5 else s.w(f, p, v))
            if rng.random() < .1:
                s.out(1)
        if rng.random() < .15:
            s.b(0x1C0 + rng.choice((0, 1, 3)), rng.randrange(256))
        s.ack(rng.randrange(5, 120), rng.randrange(1, 9), rng)
    return s


SCRIPTS = dict(synth=s_synth, pcm=s_pcm, ring=s_ring, ramps=s_ramps, pairs=s_pairs, pan=s_pan, overflow=s_overflow,
               smooth=s_smooth, **{f'fuzz{k}': (lambda k=k: s_fuzz(100 + k)) for k in range(8)})


def write_scripts():
    os.makedirs(OUT, exist_ok=True)
    paths = {}
    for n, f in SCRIPTS.items():
        p = os.path.join(OUT, n + '.txt')
        open(p, 'w').write(f().text())
        paths[n] = p
    return paths


def both(path, env=None, sim=SIM):
    """[frames, acc, acc differ, slot outputs, differ, status / INTF, differ, state words, differ, /INT pin, differ]"""
    r = subprocess.run([sim, '--both'], stdin=open(path), capture_output=True, text=True, cwd=ROOT,
                       env={**os.environ, **(env or {})})
    m = re.search(r'both: (\d+) frames; accumulator words (\d+), differ (\d+); slot outputs (\d+), differ (\d+); '
                  r'status / INTF (\d+), differ (\d+); state words (\d+), differ (\d+); /INT pin (\d+), differ (\d+)', r.stdout)
    if not m:
        raise RuntimeError(f'{path}: no summary\n{r.stderr}')
    v = [int(x) for x in m.groups()]
    # la32sim --both exits 1 exactly when a comparison differs: any other status, or a run of no frames, is no verdict
    if r.returncode != (1 if ndiff(v) else 0) or v[0] == 0:
        raise RuntimeError(f'{path}: la32sim --both exit {r.returncode} with {ndiff(v)} differences in {v[0]} frames\n{r.stderr}')
    return v


def ndiff(v):
    return v[2] + v[4] + v[6] + v[8] + v[10]


def scripts():
    fails = 0
    r = subprocess.run([SIM, '--table-check'], capture_output=True, text=True, cwd=ROOT)
    print(r.stdout.strip().split('\n')[-1])
    if r.returncode:
        print(r.stdout); fails += 1
    paths = write_scripts()
    tot = [0] * 11
    for n, p in paths.items():
        v = both(p)
        tot = [a + b for a, b in zip(tot, v)]
        d = ndiff(v)
        print(f'{n:9s} {v[0]:6d} frames: accumulator words {v[1]} (differ {v[2]}), slot outputs {v[3]} ({v[4]}), status / INTF '
              f'{v[5]} ({v[6]}), state words {v[7]} ({v[8]}), /INT pin {v[9]} ({v[10]})' + ('' if d == 0 else '   FAIL'))
        fails += d != 0
    print(f'gate 1: {tot[0]} frames, {tot[1]} accumulator words (of them {tot[0] * 4} DR-bus words), {tot[3]} slot outputs, '
          f'{tot[5]} status / INTF samples, {tot[7]} state words, {tot[9]} /INT pin samples: differ {ndiff(tot)}')
    # the access / width check of every operation (exits 3 on a violation), with what the scripts reached
    cov = {}
    for n, p in paths.items():
        r = subprocess.run([SIM, '--sched'], stdin=open(p), capture_output=True, text=True, cwd=ROOT,
                           env={**os.environ, 'LA32SCHED_CHECK': '1', 'LA32SCHED_COVER': '1'})
        if r.returncode:
            print(f'access / width check {n}: {r.stderr.strip()}'); fails += 1
        for k, v in re.findall(r'(\w+)=(\d+)', r.stderr):
            cov[k] = cov.get(k, 0) + int(v)
    print('reached: ' + ', '.join(f'{k} {v}' for k, v in cov.items()))
    missing = [k for k, v in cov.items() if v == 0]
    if missing or not cov:
        print('NOT reached: ' + ', '.join(missing)); fails += 1
    print(f'access / width check: {len(paths)} scripts' + (' FAIL' if fails else ', every access declared, every value within its register'))
    # the output word saturates at 16 bits: the dump's words against the accumulators, on the overflowing sum
    dump = os.path.join(OUT, 'overflow.dump')
    if os.path.exists(dump):
        os.remove(dump)                                # never judge an earlier run's dump
    r = subprocess.run([SIM, '--sched'], stdin=open(paths['overflow']), capture_output=True, cwd=ROOT,
                       env={**os.environ, 'LA32_DUMP': dump})
    if r.returncode:
        raise RuntimeError(f'la32sim --sched (overflow) exit {r.returncode}\n{r.stderr}')
    nf = nsat = bad = 0
    sat = lambda x: max(-32768, min(32767, x))
    for l in open(dump):
        if l.startswith('F '):
            x = [int(t) for t in l.split()[2:]]
            acc, wd = x[:8], x[8:]
            nf += 1
            want = [sat(acc[6]), sat(acc[0]), sat(acc[2]), sat(acc[4])]
            bad += want != wd
            nsat += any(abs(acc[k]) > 32767 for k in (0, 2, 4, 6))
    print(f'saturation: {nf} frames, {nsat} with a sum beyond 16 bits, words = saturated sums in {nf - bad} / {nf}')
    fails += bad != 0 or nsat == 0
    fails += clamp_place(paths['overflow'], dump)
    # the ring bit on an even slot: its accumulators stay 0 (each model against the rule, not only against the other)
    fails += ringeven()
    # optional: emulator LA32 logs (d550emu --la32-log), every write between the slots its time falls in
    for log in os.environ.get('LA32_FWLOG', '').split():
        v = both_text(f'logt {log} 0 100000\nrun 100\n')
        d = ndiff(v)
        print(f'firmware log {os.path.basename(log)}: {v[0]} frames, {v[1]} accumulator words, {v[3]} slot outputs, {v[5]} status / '
              f'INTF, {v[7]} state words, {v[9]} /INT pin: differ {d}')
        fails += d != 0
    print('check-la32: ' + ('PASS' if not fails else f'FAIL ({fails})'))
    return fails


def plants():
    """the three planted faults (make check-la32-plants; run once when the check or its checker changes: docs/checks.md
    rule 3): each must make --both fail by its own comparison"""
    fails = 0
    paths = write_scripts()
    # planted faults: each must make the comparison fail
    for fault in ('rom', 'ring'):
        d = 0
        for n, p in paths.items():
            v = both(p, {'LA32SCHED_FAULT': fault})
            d += ndiff(v)
        print(f'fault {fault}: {d} differences' + (' (caught)' if d else '   NOT CAUGHT'))
        fails += d == 0
    # the /INT plant (la32.cpp with the old rule): caught only by its expected diagnostic, the pin comparison; every
    # other comparison (INTF, the status byte, the words) must stay equal, since the rule changes the pin alone
    dp = do = 0
    for n, p in paths.items():
        v = both(p, sim=SIM_PLANT_INT)
        dp += v[10]
        do += ndiff(v) - v[10]
    ok = dp > 0 and do == 0
    print(f'fault int-at-test: /INT pin differs in {dp} slot starts, other comparisons {do}' +
          (' (caught by the pin comparison)' if ok else '   NOT CAUGHT BY ITS DIAGNOSTIC'))
    fails += not ok
    print('check-la32-plants: ' + ('PASS' if not fails else f'FAIL ({fails})'))
    return fails


def clamp_place(script, dump):
    """where the clamp acts (Nuked-MT32 8998a09: the 8 sums clamped after all 32 slots, the running sum is not limited):
    the running sums rebuilt from the dump's slot outputs and the script's CTRL words (the overflow script writes CTRL
    once), checked against the F lines' sums; then the frames in which a running sum leaves 16 bits and the frame's sum
    comes back inside must carry that sum as the word (a running clamp would not)"""
    ctrl = {}
    for l in open(script):
        p = l.split()
        if p[0] == 'w' and int(p[1], 16) // 64 == 4:
            ctrl[int(p[1], 16) % 64 // 2] = int(p[2], 16)
    def mul(a, b):
        a = ((a << 2) & 0xFFFF); a = (a - 0x10000 if a & 0x8000 else a) >> 2
        b &= 0xFF; b = b - 0x100 if b & 0x80 else b
        return a * b
    acc, peak, nf, rebuilt, back, back_ok = [0] * 8, [0] * 8, 0, 0, 0, 0
    sat = lambda x: max(-32768, min(32767, x))
    for l in open(dump):
        p = l.split()
        if p[0] == 'S':
            i, oo, c = int(p[2]), int(p[12]), ctrl.get(int(p[2]), 0)
            if (c & 32) and not i & 1:
                continue
            pan = (0x49 if c & 4 else 0) | (0x24 if c & 2 else 0) | (0x12 if c & 1 else 0)
            ch = (c >> 3) & 3
            ot1 = mul(oo, pan)
            acc[ch] += (ot1 >> 7) + ((ot1 >> 6) & 1)
            if c & 7 != 7:
                acc[ch | 4] += oo + (~ot1 >> 7) + ((~ot1 >> 6) & 1)
            peak = [max(a, abs(x)) for a, x in zip(peak, acc)]
        elif p[0] == 'F':
            x = [int(t) for t in p[2:]]
            nf += 1
            rebuilt += acc == x[:8]
            for k, w in zip((6, 0, 2, 4), x[8:]):
                if peak[k] > 32767 and abs(acc[k]) <= 32767:
                    back += 1; back_ok += w == acc[k]
            acc, peak = [0] * 8, [0] * 8
    ok = nf > 0 and rebuilt == nf and back > 0 and back_ok == back
    print(f'clamp place: running sums rebuilt in {rebuilt} / {nf} frames; {back} words whose running sum left 16 bits and '
          f'came back: word = the frame\'s sum in {back_ok} / {back} (the clamp acts on the sum after slot 31)' +
          ('' if ok else '   FAIL'))
    return not ok


def both_text(script):
    p = os.path.join(OUT, 'fwlog.txt')
    open(p, 'w').write(script)
    return both(p)


# ---- the stored captures (the capture set 2026-11-15/la32), replayed from their fitted states ----
def captures(search=False):
    sys.path.insert(0, HERE)
    import numpy as np
    import exp
    import la32bench as B
    import sweep as S1
    import sweep2 as S2
    import json
    fails = 0
    j1 = json.load(open(os.path.join(B.OUT, 'sweep.json')))
    j2 = json.load(open(os.path.join(B.OUT, 'sweep2.json')))
    fits = json.load(open(os.path.join(HERE, 'capfits.json')))
    head = exp.INIT + B.script_writes(exp.SMOOTH) + B.script_writes(exp.RESET)

    def simrun(script, sched):
        r = subprocess.run([SIM] + (['--sched'] if sched else []), input=script, capture_output=True, text=True, cwd=ROOT)
        if r.returncode:
            raise RuntimeError(r.stderr)
        return np.array([[int(x) for x in l.split()] for l in r.stdout.splitlines() if l.strip()])

    rows = []
    # phase fits: sweep.py (no frame skipped) and sweep2.py (frame 0 not compared: the phase is set in mid-pipeline)
    for js, mod, skip in ((j1, S1, 0), (j2, S2, 1)):
        for name, e in js.items():
            c = mod.CASES[name]
            regs, rel = mod.setup_of(c)
            for w, res in e['result'].items():
                h = B.load(name)[w]
                fit = fits['phase'].get(f'{name}/{w}')
                if fit is None:
                    continue
                extra = ''.join(f'ram 2 {q} {ph:X}\n' for q, ph in fit.items())
                sc = head + 'run 4000\n' + B.script_writes(regs + rel) + 'run 10000\n' + extra + f'out {len(h)}\n'
                for sched in (0, 1):
                    m = simrun(sc, sched)[:, B.WORD_ACC[w]]
                    eq = m[skip:] == h[skip:]
                    run = int(np.argmin(eq)) if not eq.all() else len(eq)
                    rows.append((name, w, sched, int(eq.sum()) + skip, run + skip, len(h), res['exact']))
    # release fits (PCM) and ramp fits
    for name in ('pcm3', 'pcm4', 'ramp3', 'ramp4'):
        c = S2.CASES[name]
        regs, rel = S2.setup_of(c)
        pre = head + 'run 4000\n' + B.script_writes(regs + rel)
        for w, res in j2[name]['result'].items():
            d = B.load(name)
            h, fr = d[w], d['frame']
            for sched in (0, 1):
                if 'offset' in res:
                    m = simrun(pre + f'run {res["offset"]}\nout {fr[-1] + 1}\n', sched)[:, B.WORD_ACC[w]][fr]
                else:
                    p = [x for x in c['fits'] if x[1] == w][0][2]
                    out = subprocess.run([SIM] + (['--sched'] if sched else []), input=pre + f'run {res["k"]}\nget 0 {p}\nget 1 {p}\n',
                                         capture_output=True, text=True, cwd=ROOT).stdout.split()
                    stv = [int(x, 16) for x in out]
                    extra = ''.join(f'ram {f} {p} {(stv[int(f)] + dv) & 0x3ffffff:X}\n' for f, dv in res['ramps'].items())
                    m = simrun(pre + f'run {res["k"]}\n' + extra + f'out {len(h)}\n', sched)[:, B.WORD_ACC[w]]
                eq = m == h
                run = int(np.argmin(eq)) if not eq.all() else len(eq)
                rows.append((name, w, sched, int(eq.sum()), run, len(h), res['exact']))
    # the smoothing slew captures (slew.py's fit: the switch frame, the old target, the phase)
    import slew
    for name, f in fits['slew'].items():
        h = B.load(name)['lower1']
        old, new = int(f['old'], 16), int(f['new'], 16)
        so = slew.setup(16, old)
        sc = head + 'run 4000\n' + B.script_writes(so[0] + so[1]) + 'run 10000\n'
        wr = f'w {B.reg(5, 16):X} {new:X}\n'
        sw, ph = f['switch'], f['phase']
        if sw is None:
            sc += f'ram 2 16 {ph:X}\nout {len(h)}\n'
        elif sw < 0:
            sc += wr + f'run {-sw}\nram 2 16 {ph:X}\nout {len(h)}\n'
        else:
            sc += f'ram 2 16 {ph:X}\nout {sw}\n' + wr + f'out {len(h) - sw}\n'
        for sched in (0, 1):
            m = simrun(sc, sched)[:, 0]
            eq = m == h
            run = int(np.argmin(eq)) if not eq.all() else len(eq)
            rows.append((name, 'lower1', sched, int(eq.sum()), run, len(h), f['documented']))
    words = {}
    for name, w, sched, ex, run, n, doc in rows:
        words.setdefault((name, w), {})[sched] = (ex, run, n, doc)
    tot = [0, 0]
    for (name, w), v in sorted(words.items()):
        a, b = v[0], v[1]
        ok = a[:3] == b[:3] and a[1] == a[3]
        for s in (0, 1):
            tot[s] += v[s][0] == v[s][2]
        if not ok or a[0] != a[2]:
            print(f'{name:12s} {w:7s} la32.cpp {a[0]} / {a[2]} frames exact (run {a[1]}, documented {a[3]}); '
                  f'scheduled {b[0]} / {b[2]} (run {b[1]})' + ('' if ok else '   FAIL'))
        fails += not ok
    n = len(words)
    print(f'gate 2: {n} captured words of 500 frames; exact in every frame: la32.cpp {tot[0]} / {n}, scheduled {tot[1]} / {n}; '
          f'every word equal to its documented run and the same through both models: ' + ('yes' if not fails else 'NO'))
    if search:
        fails += searches(j1, j2, fits, S1, S2, B, exp)
    print('check-la32-captures: ' + ('PASS' if not fails else f'FAIL ({fails})'))
    return fails


def searches(j1, j2, fits, S1, S2, B, exp):
    """the original phase searches (exp.phasefit over all 2^19 phases of the synth path, every candidate kept) through
    la32.cpp and through the scheduled reference: the same candidates and the same best run for every word (the PCM
    word of r_sp, a 2^26 search, is left out)"""
    import time
    fails = n = 0
    t0 = time.time()
    jobs = []
    for name, e in j1.items():
        regs, rel = S1.setup_of(S1.CASES[name])
        for w, p, acc in (('lower1', 16, 0), ('lower2', 17, 6)):
            if w in e['result']:
                jobs.append((name, w, regs + rel, str(p), B.WORD_ACC[w], '', 0))
    for name, e in j2.items():
        regs, rel = S2.setup_of(S2.CASES[name])
        for f in S2.CASES[name]['fits']:
            if f[0] != 'phase':
                continue
            w, p, fixed = f[1], str(f[2]), f[3]
            st = fits['phase'].get(f'{name}/{w}', {})
            extra = ''.join(f'ram 2 {q} {st[str(q)]:X}\n' for q in fixed if str(q) in st)
            jobs.append((name, w, regs + rel, p, B.WORD_ACC[w], extra, 1))
    for name, w, setup, p, acc, extra, skip in jobs:
        h = B.load(name)[w]
        os.environ['LA32SIM_SKIP'] = str(skip)
        res = []
        for args in ([], ['--sched']):
            B.SIMCMD[:] = [B.SIM] + args
            res.append(exp.phasefit(setup, h, p, acc, tol=0, n=len(h), extra=extra, maxhits=0))
        B.SIMCMD[:] = [B.SIM]
        same = res[0][0] == res[1][0] and res[0][1:] == res[1][1:]
        n += 1
        fails += not same
        print(f'search {name:8s} {w}: la32.cpp {len(res[0][0])} candidates, best run {res[0][2]}; scheduled {len(res[1][0])}, '
              f'best run {res[1][2]}' + ('' if same else '   DIFFERENT'), flush=True)
    print(f'searches: {n} words, all 2^19 phases each, the same candidates through both models in {n - fails} / {n} '
          f'({time.time() - t0:.0f} s)')
    return fails


def fits():
    """model/tools/la32/capfits.json: the states the captures were fitted to, as la32sim (la32.cpp) found them: the phase fits
    from the stored results (the capture set's sweep.json, sweep2.json: the first phase found, with the partners' phases the fit held),
    r_ss2's ring word from ringframe.py (no exact phase: the best run, 466 frames), and slew.py's fits of the nine smoothing
    captures (computed here: about 20 minutes, one process)"""
    sys.path.insert(0, HERE)
    import json
    import la32bench as B
    import sweep2 as S2
    import ringframe
    import slew
    out = dict(phase={}, slew={})
    j1 = json.load(open(os.path.join(B.OUT, 'sweep.json')))
    for name, e in j1.items():
        for w, res in e['result'].items():
            if res['phases']:
                out['phase'][f'{name}/{w}'] = {('16' if w == 'lower1' else '17'): res['phases'][0]}
    j2 = json.load(open(os.path.join(B.OUT, 'sweep2.json')))
    for name, e in j2.items():
        found = {}
        for f in S2.CASES[name]['fits']:
            if f[0] not in ('phase', 'phase26'):
                continue
            w, p, fixed = f[1], str(f[2]), f[3]
            ph = e['result'][w].get('phases') or []
            if not ph and name in ringframe.PHASES:
                ph = [ringframe.PHASES[name][1]]          # r_ss2 lower2: the best run's phase (ringframe.py)
            if not ph:
                continue
            st = {q: found[q] for q in fixed if q in found}
            for q in p.split(','):
                st[int(q)] = ph[0]
            out['phase'][f'{name}/{w}'] = {str(q): v for q, v in st.items()}
            found[f[2]] = ph[0]
    doc = {}
    for i in range(9):
        name = f'slew2_pw_{i}'
        h = B.load(name)['lower1']
        old, sw, ph, bad, first = slew.fit(h, 16, 0xA000, 0x6000)
        new = 0x6000 if old == 0xA000 else 0xA000
        out['slew'][name] = dict(old=f'{old:04X}', new=f'{new:04X}', switch=sw, phase=ph, documented=len(h) - bad)
        print(name, out['slew'][name], flush=True)
    json.dump(out, open(os.path.join(HERE, 'capfits.json'), 'w'), indent=1, sort_keys=True)


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'scripts'
    if cmd == 'fits':
        fits()
        sys.exit(0)
    if cmd == 'write':
        for n, p in write_scripts().items():
            print(p)
        sys.exit(0)
    sys.exit(1 if ({'scripts': scripts, 'plants': plants}[cmd]() if cmd in ('scripts', 'plants') else captures('--search' in sys.argv)) else 0)
