#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bench round for the gate array IC28 and the LA32's CPU side: the test scripts for
the loaded routine fw/remon/prog/gaseq.asm, their try-out in the emulator, the probe layouts with their identity
checks, and the decoders for the captures.

  gabench.py list                      the tests: number, layout, what is run
  gabench.py show TEST                 the script of a test, entry by entry
  gabench.py emu TEST [--ga OPT=US ...] [--fast]
                                       run the test's script in build/d550emu with the monitor image (cycle mode):
                                       the device accesses with their times, the log decoded.  --ga fx-int=40
                                       --ga lcd-byte=400 set the emulator's times (the defaults are measured)
  gabench.py emuall                    every list through the emulator, one line each (make check-gabench)
  gabench.py emuhost [TEST]            every test of the software-only round through the bench path against the
                                       emulator (run --noscope --emu-host bare), its log against emu()'s (make check-gabench)
  gabench.py circuits                  the firmware under each of the port's three candidate circuits (cycle mode)
  gabench.py layout G|L|A              the wiring table of a layout and its identity check
  gabench.py check                     self-test, no bench and no emulator: the script builder and its refusals,
                                       the routine's listing, the decoders and identity checks on synthetic records
  gabench.py run TEST [-o DIR] [--noscope] [--emu-host bare|chsetup]
                                       on the bench (needs a granted slot); --noscope: the list and its log only;
                                       --emu-host: the same commands against build/d550emu instead of the Pi
  gabench.py ident G|L|A [-o DIR]      on the bench: the layout's identity check
  gabench.py decode FILE.npz           decode a stored record again

A record is what capture() stores: v (uint16 per sample, bit n = pod Dn), xi (s per sample), xo (s of sample 0), an
(dict channel -> volts, optional), layout, test."""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
import cpuroot                                          # noqa: E402  the CPU tree's place
sys.path.insert(0, cpuroot.cpu('fw', 'remon'))
sys.path.insert(0, HERE)
sys.path.append(cpuroot.cpu('model', 'tools'))          # benchhost.py, the CPU side's
import need                                             # noqa: E402  the inputs' places (docs/checks.md)
import remon
import remonchips                                       # noqa: E402  the chip log replays (fx / la32 pairs)

PROG = os.path.join(ROOT, 'build', 'remon', 'gaseq.bin')
LST = os.path.join(ROOT, 'build', 'remon', 'gaseq.lst')
CODE, LIST, LOG = 0xc000, 0xc100, 0xd100
LIST_END, LOG_END = 0xd000, 0xdf00
FRAME = 31.248e-6                 # s: the sample frame after the configuration word [D: docs/mb87126.md]
STEP = FRAME / 128
TURN = 2.85e-6                    # s per turn of the routine's wait at 6 MHz [E: cycle mode: test G3c's 10 000 turns take 28.5 ms]
SAMPLE = 6.2e-6                   # s per P2 sample of the routine [E: cycle mode: 6.17 - 6.22 us per turn of s1 (1000 samples between two reads)]


class Refused(Exception):
    pass


def allowed(addr, write):
    """the addresses a script may touch.  No SFR at all (FF00 up: P0-P3, the mode registers, WDM, STBC), not the
    internal RAM, not the banked window (tone RAM, card), not the routine, its list or the monitor's buffer."""
    if not 0 <= addr <= 0xffff:
        raise Refused(f'{addr:X}: not an address')
    if addr >= 0xfe00:
        raise Refused(f'{addr:04X}: internal RAM and special function registers are not touched by a script '
                      '(P0.3 only as chsetup.sh does it: remon.py write 0xFF00 20 / 28)')
    if 0x8000 <= addr <= 0xbfff:
        raise Refused(f'{addr:04X}: the banked window (tone RAM, card)')
    if write and addr < 0x8000:
        raise Refused(f'{addr:04X}: ROM')
    if write and 0xc000 <= addr < 0xd100:
        raise Refused(f'{addr:04X}: the routine, its list, the monitor\'s buffer')
    if write and 0xdf00 <= addr < 0xe000:
        raise Refused(f'{addr:04X}: the stack')


class Seq:
    """a list for gaseq.asm.  .log names what each log byte is: ('r', addr), ('s', i), ('exic1',), ('exic0',), ('f007', addr)"""

    def __init__(self):
        self.b, self.log, self.text, self.time = bytearray(), [], [], 0.0

    def _op(self, code, *args):
        self.b += bytes([code, *args])
        if len(self.b) + 1 > LIST_END - LIST:
            raise Refused('the list does not fit C100-CFFF')
        if len(self.log) > LOG_END - LOG:
            raise Refused('the log does not fit D100-DEFF')
        return self

    def w(self, addr, v):
        allowed(addr, True)
        self.text.append(f'write {addr:04X} = {v:02X}')
        return self._op(1, addr & 255, addr >> 8, v & 255)

    def r(self, addr):
        allowed(addr, False)
        self.log.append(('r', addr))
        self.text.append(f'read  {addr:04X}')
        return self._op(2, addr & 255, addr >> 8)

    def d(self, us):
        """wait about us microseconds (2.85 us per turn)"""
        n = max(1, round(us * 1e-6 / TURN))
        self.text.append(f'wait  {n * TURN * 1e6:.0f} us')
        self.time += n * TURN
        while n >= 512:
            k = min(255, n // 256)
            self._op(7, k)
            n -= k * 256
        while n > 0:
            k = min(256, n)
            self._op(3, k & 255)
            n -= k
        return self

    def s(self, n):
        """n samples of P2"""
        self.text.append(f'P2 x {n}  ({n * SAMPLE * 1e6:.0f} us)')
        self.time += n * SAMPLE
        while n > 0:
            k = min(256, n)
            self.log += [('s', len([x for x in self.log if x[0] == 's']) + i) for i in range(k)]
            self._op(4, k & 255)
            n -= k
        return self

    def x(self):
        self.log += [('exic1',), ('exic0',)]
        self.text.append('EXIC1, EXIC0 to the log')
        return self._op(5)

    def c(self):
        self.text.append('clear EXIF1, EXIF0')
        return self._op(6)

    def w2(self, addr, v1, v2):
        allowed(addr, True)
        self.text.append(f'write {addr:04X} = {v1:02X}, then {v2:02X} at once')
        return self._op(8, addr & 255, addr >> 8, v1 & 255, v2 & 255)

    def wr(self, addr, v):
        allowed(addr, True)
        self.log.append(('f007', addr))
        self.text.append(f'write {addr:04X} = {v:02X}, read F007 at once')
        return self._op(9, addr & 255, addr >> 8, v & 255)

    def ws(self, addr, v, n):
        """write v to addr, then n samples of P2 at once (n <= 256)"""
        allowed(addr, True)
        if not 1 <= n <= 256:
            raise Refused(f'ws: {n} samples (1 ... 256 in one entry)')
        self.text.append(f'write {addr:04X} = {v:02X}, then P2 x {n} at once  ({n * SAMPLE * 1e6:.0f} us)')
        self.time += n * SAMPLE
        self.log += [('s', len([x for x in self.log if x[0] == 's']) + i) for i in range(n)]
        return self._op(10, addr & 255, addr >> 8, v & 255, n & 255)

    def note(self, s):
        self.text.append('-- ' + s)
        return self

    def bytes(self):
        return bytes(self.b) + b'\0'


# ---- the reverb port's word, as the firmware makes it [F: reverb_update B4:AEDC-AEFF, parity_count] -------------------------
def reverb_word(step, w1, w2, parity=True, bit14=True):
    """the five bytes F800 ... F804: step, word 1 low / high (14 bits), word 2 low / high with bit 14 set and bit 15
    such that the five bytes have an odd number of ones; parity=False gives the even word (the chip refuses it [D])"""
    w1 &= 0x3fff
    w2 = (w2 & 0x3fff) | (0x4000 if bit14 else 0)
    b = [step & 0x7f, w1 & 255, w1 >> 8, w2 & 255, w2 >> 8]
    ones = sum(bin(x).count('1') for x in b)
    if (ones % 2 == 1) != parity:
        b[4] ^= 0x80
    return b


def word(q, b, gap=None, last2=None, samples=0):
    """the five writes of a word; gap = microseconds in front of F804; last2 = a second value for F804, written at once;
    samples = P2 samples starting right behind the write of F804 (op 0A)"""
    for i in range(4):
        q.w(0xf800 + i, b[i])
    if gap:
        q.d(gap)
    if samples:
        q.ws(0xf804, b[4], min(256, samples))
        if samples > 256:
            q.s(samples - 256)
    elif last2 is None:
        q.w(0xf804, b[4])
    else:
        q.w2(0xf804, b[4], last2)
    return q


def la32_addr(off):
    return 0xe000 | (off & 0x3f) | (off >> 6) << 8


def la32(q, f, p, v, samples=0):
    """a 16-bit LA32 register: low byte, then the high byte, which commits [D: docs/la32_registers.md]; samples = P2
    samples right behind the commit (op 0A)"""
    off = f * 64 + p * 2
    q.w(la32_addr(off), v & 255)
    if samples:
        return q.ws(la32_addr(off | 1), v >> 8, samples)
    q.w(la32_addr(off | 1), v >> 8)
    return q


# ---- the emulator ----------------------------------------------------------------------------------------------------------------
def emu(q, ga=(), cycle=True, pre=(), extra=()):
    """run a list in the emulator: the monitor image, the routine and the list loaded, the routine called, the log read.
    pre = monitor requests in front (pokes that set a state).  Returns (log bytes, accesses [(us, 'w'|'r', addr, value)])"""
    code = open(PROG, 'rb').read().rstrip(b'\0')
    lst = q.bytes()
    with tempfile.TemporaryDirectory() as d:
        opts = ['--watch', 'E000-F9BF', '--watch-log', d + '/w.txt']
        opts.append('--cycle' if cycle else '--fast')      # (the emulator's default is the cycle mode)
        for o in ga:
            k, v = o.split('=')
            opts += ['--ga-' + k if not k.startswith('chorus') else '--' + k, v]
        e = remon.Emulator(extra=opts + list(extra))
        e.call_time = call_time(q)
        reqs = list(pre)
        for base, data in ((CODE, code), (LIST, lst)):
            for i in range(0, len(data), 64):
                reqs.append(remon.q_write(base + i, data[i:i + 64]))
        ncall = len(reqs)
        reqs.append(remon.q_call(CODE))
        n = len(q.log)
        for i in range(0, n, 64):
            reqs.append(remon.q_read(LOG + i, min(64, n - i)))
        rep = e.xfer(reqs)
        cmd, p = rep[ncall]
        if cmd != 0x44:
            raise RuntimeError(f'call: reply {cmd:02X}')
        end = p[0] << 8 | p[1]
        if end != LOG + n:
            raise RuntimeError(f'the routine wrote {end - LOG} log bytes, the list says {n}')
        log = b''.join(pp[2:] for c, pp in rep[ncall + 1:])
        acc = []
        for line in open(d + '/w.txt'):
            acc.append(line.split())
    return log, acc


def watch_rows(acc):
    """the emulator's --watch-log lines as (us, kind, addr, value, pc); the format is the emulator's (docs/firmware.md)"""
    out = []
    for f in acc:
        try:
            t = float(f[0])
        except (ValueError, IndexError):
            continue
        out.append((t, f))
    return out


# ---- the tests -------------------------------------------------------------------------------------------------------------------
CHDIR = os.environ.get('CHDIR', os.path.join(ROOT, 'build', 'chbench'))


def fxword(step):
    """the five bytes the patch of chsetup.sh has in a step (the last write of CHDIR/chord_fx.txt): a word sent with
    them changes nothing in the chip's program"""
    path = os.path.join(CHDIR, 'chord_fx.txt')
    last = None
    if os.path.exists(path):
        for line in open(path):
            f = line.split()
            if len(f) == 7 and f[1] == 'reverb' and int(f[2], 16) == step:
                last = [int(x, 16) for x in f[2:7]]
    if last is None:
        raise Refused(f'{path}: no word for step {step:02X} (run the offline half of chsetup.sh: docs/tools.md)')
    return last


def flip(b):
    """the same word with the wrong parity"""
    return b[:4] + [b[4] ^ 0x80]


def t_g1(a):
    q = Seq().note('one word (step 11, the value the step has), nothing read or written behind it for 3.4 ms')
    q.c().x()
    word(q, fxword(0x11), samples=200)     # P2 from right behind F804 (op 0A) ...
    q.x().s(350).x()                       # ... and on without a gap to 3.4 ms (the scope's job in the three-layout round)
    q.note('then: status, status, the lone F800, status').r(0xf9bf).s(4).r(0xf9bf).s(4).w(0xf800, 0x00).s(4).r(0xf9bf).x()
    return q


def t_g2(a):
    q = Seq().note('64 words, F804 moved by 2 us from word to word; behind each the firmware\'s pair: status read, F800')
    b = fxword(0x11)
    for k in range(64):
        word(q, b, gap=2 + 2 * k)
        q.d(a.ta + 100).r(0xf9bf).w(0xf800, 0x00).d(40)
    return q


def t_g3a(a):
    q = Seq().note('status read twice in a row, then 5 ms later; no F800').c()
    word(q, fxword(0x11))
    return q.d(a.ta + 100).x().s(2).r(0xf9bf).s(2).r(0xf9bf).s(2).x().d(5000).r(0xf9bf).s(2).w(0xf800, 0)


def t_g3b(a):
    q = Seq().note('the lone F800 in front of the first status read').c()
    word(q, fxword(0x11))
    q.d(a.ta + 100).s(2).w(0xf800, 0x00).s(2).r(0xf9bf).x().r(0xf9bf)
    if getattr(a, "after", False):      # a sample behind the reads as well: does the read release INT2 after F800?
        q.s(4).x()
    return q


def t_g3c(a):
    q = Seq().note('first status read 20 ms after the word').c()
    word(q, fxword(0x11))
    return q.d(20000).s(2).x().r(0xf9bf).s(2).r(0xf9bf).w(0xf800, 0)


def t_g3d(a):
    q = Seq().note('a second word behind an answer that nobody took (no status read, no F800)').c()
    word(q, fxword(0x11))
    q.d(a.ta + 100).x().c()
    word(q, fxword(0x31))
    return q.d(a.ta + 100).x().s(2).r(0xf9bf).r(0xf9bf).w(0xf800, 0)


def t_g4(a):
    q = Seq().note('a word with wrong parity (step 11, its own value), then what takes the refusal back').c()
    word(q, flip(fxword(0x11)))
    q.d(a.ta + 100).s(2).x().r(0xf9bf).s(2).r(0xf9bf).d(200).w(0xf800, 0x00).s(2).r(0xf9bf).d(200)
    q.note('a right word behind it').c()
    word(q, fxword(0x11))
    return q.d(a.ta + 100).x().r(0xf9bf).w(0xf800, 0x00)


def t_g4b(a):
    q = Seq().note('wrong parity, then a right word with no F800 between (does the chip need ERCL to take a word?)').c()
    word(q, flip(fxword(0x11)))
    q.d(a.ta + 100).r(0xf9bf).d(200)
    word(q, fxword(0x11))
    return q.d(a.ta + 100).x().r(0xf9bf).w(0xf800, 0x00)


def t_g5(a, which):
    b = fxword(0x36)
    zero = reverb_word(0x36, b[1] | b[2] << 8, 0)
    q = Seq()
    if which == 'a':
        q.note('step 36 (it scales the whole upper dry sum [D]) = 0 with WRONG parity: stored or dropped?')
        word(q, flip(zero))
    elif which == 'b':
        q.note('control: the same word with the right parity mutes the upper output')
        word(q, zero)
    else:
        q.note('step 36 back to the patch\'s word')
        word(q, b)
    return q.d(a.ta + 100).r(0xf9bf).w(0xf800, 0x00)


def t_g6(a):
    q = Seq().note('the set-up\'s three null words, 834 us apart, unanswered; the status 3.65 ms behind the third').c()
    for i in range(3):
        word(q, [0, 0, 0, 0, 0], samples=12)          # P2 from right behind F804 for 75 us: each null word's answer
        q.d(834 - 150 - 50)
    return q.x().d(3650 - 834).r(0xf9bf).w(0xf800, 0x00).r(0xf9bf).x()


def t_g6b(a):
    b = fxword(0x11)
    q = Seq().note('F804 written twice with nothing between: the right byte, then the byte of the wrong-parity twin').c()
    word(q, b, last2=b[4] ^ 0x80)
    return q.d(a.ta + 100).x().r(0xf9bf).r(0xf9bf).w(0xf800, 0x00).d(a.ta + 100).x().r(0xf9bf)


def t_g7(a):
    q = Seq().note('sixteen lone writes of F800, 55 us apart, as a scan without a marked word does it').c()
    for k in range(1, 17):
        q.w(0xf800, k).d(30)
    return q.s(4).x().r(0xf9bf)


def t_g9(a):
    q = Seq().note('the status at rest (bits 3-7, and bit 2 with an idle LCD), its alias, the panel port').c()
    for i in range(16):
        q.r(0xf9bf)
    q.r(0xf97f).r(0xf9be).r(0xf9ff).x()
    q.note('the key matrix: every row, the columns read (DSCAN is on the spare pod)')
    for row in range(8):
        q.w(0xf93f, ~(1 << row) & 255).r(0xf93f)
    return q.r(0xf9bf).x()


def t_g10(a):
    q = Seq().note('a second event while the first is not taken: a reverb answer, EXIF1 cleared, then an LCD send').c()
    word(q, fxword(0x11))
    q.d(a.ta + 100).x().s(2).c()
    q.w(0xf840, 0xc0).w(0xf841, 0x4f).w(0xf842, 0x4b).w(0xf87f, 0x00)
    q.d(a.tl * 4 + 300).s(2).x()
    if getattr(a, "after", False):      # the bench run of 2026-11-29 read 02 with INT2 still low, the next read 04: a new edge between?
        q.c().r(0xf9bf).s(2).x().r(0xf9bf).s(4).x().w(0xf800, 0x00)
    else:
        q.r(0xf9bf).s(2).r(0xf9bf).w(0xf800, 0x00)
    q.note('the other order, the first event taken: an LCD send, status read, then a word').c()
    q.w(0xf840, 0xc0).w(0xf841, 0x4f).w(0xf842, 0x4b).w(0xf87f, 0x00).d(a.tl * 4 + 300).x().r(0xf9bf).c()
    word(q, fxword(0x11))
    return q.d(a.ta + 100).x().r(0xf9bf).w(0xf800, 0x00)


def lcd(q, addr, text, extra=(), samples=0):
    """an LCD send: the address instruction, the characters, the start (F87F); samples = P2 samples right behind the start"""
    q.w(0xf840, 0x80 | addr)
    for i, ch in enumerate(text):
        q.w(0xf841 + i, ch if isinstance(ch, int) else ord(ch))
    for a_, v in extra:
        q.w(a_, v)
    return q.ws(0xf87f, 0x00, samples) if samples else q.w(0xf87f, 0x00)


def t_l1(a):
    q = Seq().note('LCD: the address instruction and two characters').c().r(0xf9bf)
    return lcd(q, 0x40, 'OK', samples=8).r(0xf9bf).s(100).x().r(0xf9bf).r(0xf9bf).d(2000).r(0xf9bf)


def t_l2(a):
    q = Seq().note('LCD: a full line, the instruction and 40 characters').c().r(0xf9bf)
    n = max(250, int(np.ceil(41 * a.tl * 1.5e-6 / SAMPLE)))      # P2 without a gap to half as long again as 41 bytes at --tl
    return lcd(q, 0x40, 'GATE ARRAY BENCH ROUND 0123456789 ABCDEF', samples=8).r(0xf9bf).s(n).x().r(0xf9bf).r(0xf9bf)


def t_l3(a):
    q = Seq().note('LCD: three bytes, and one more written at F850 (place 16): how many go out?').c()
    n = int(np.ceil(64 * a.tl * 1.5e-6 / SAMPLE))       # to half as long again as 64 bytes: INT2's fall gives the count
    lcd(q, 0x40, 'AB', extra=[(0xf850, 0x5a)], samples=min(256, n))
    return (q.s(n - 256) if n > 256 else q).x().r(0xf9bf)


def t_l4(a):
    q = Seq().note('LCD: a send started while one runs (two F87F one instruction apart), and a buffer write during a send').c()
    q.w(0xf840, 0xc0)
    for i, ch in enumerate('0123456789'):
        q.w(0xf841 + i, ord(ch))
    n = int(np.ceil(2 * 11 * a.tl * 1.5e-6 / SAMPLE))   # two sends of 11 bytes, half as long again
    q.w2(0xf87f, 0, 0).w(0xf841, 0x58).s(max(250, n)).x().r(0xf9bf)
    return q


def t_c2(a):
    q = Seq().note('chorus: F007 read in the instruction behind each write of a register (D4 = 7FF, the value it has)')
    for k in range(32):
        q.wr(0xf007, 0xd4).wr(0xf000, 0x07).wr(0xf001, 0xff).d(2 + 2 * k)
    q.note('a working cell (00-7F) and an address without storage (E0)')
    for reg_ in (0x10, 0xe0):
        q.wr(0xf007, reg_).wr(0xf000, 0x00).wr(0xf001, 0x00)
    q.wr(0xf007, 0xd4).wr(0xf000, 0x07).wr(0xf001, 0xff)
    return q


P = 16           # the partial of the LA32 tests: group 2 (lower partial 1), slot 16 [D: docs/la32_registers.md]


def la32_quiet(q, p=None):
    """every partial held in reset with both ramps on hold (speed 0: a ramp on hold never reports [D: la32_registers.md,
    model]), so that no partial of chsetup.sh's chord holds /INT low; the request flags cleared.  Found when the lists
    were run behind chsetup.sh's prefix (`run --emu-host chsetup`): with only partial P quieted, partials 24 and 2 of
    the chord kept /INT low through all of A1 (E000 = 98, 82)"""
    for x in range(32):
        la32(q, 0, x, 0x0000)
        la32(q, 2, x, 0x0000)
        la32(q, 3, x, 0xffff)
    return q.d(200).c()


def t_a1(a):
    q = Seq().note('LA32: a ramp arrives; the status; a write to another register; does it report again?')
    la32_quiet(q)
    la32(q, 4, P, 0x0147)
    la32(q, 1, P, 0x8000)
    la32(q, 3, P, 0x9134)
    q.note('file 0 of partial 16: up to 40H at speed 7FH').c()
    la32(q, 0, P, 0x407f, samples=250)
    q.x().r(0xe000).s(4).r(0xe000).s(4)
    q.note('a write to another register (the WAVE word of the silent partial 31): the request falls; does it come again?').c()
    la32(q, 1, 31, 0x0000, samples=60)
    q.x().r(0xe000)
    q.note('the hold word for the ramp that reported: no more reports').c()
    la32(q, 0, P, 0x0000, samples=60)
    return q.x().r(0xe000)


def t_a2(a):
    q = Seq().note('LA32: a ramp rewritten mid-way, in the right direction: one report, for the second target')
    la32_quiet(q)
    la32(q, 4, P, 0x0147)
    la32(q, 3, P, 0x9134)
    q.note('file 0: up to C0H at speed 7FH (it needs 3.5 ms); 1.7 ms later: down to 30H at speed 7FH').c()
    la32(q, 0, P, 0xc07f, samples=250)
    q.x()
    la32(q, 0, P, 0x30ff, samples=250)
    q.x().r(0xe000)
    la32(q, 0, P, 0x0000, samples=30)
    return q.x()


def t_a3(a):
    q = Seq().note('LA32: a word in the wrong direction: "down" towards a higher target')
    la32_quiet(q)
    la32(q, 4, P, 0x0147)
    la32(q, 3, P, 0x9134)
    la32(q, 0, P, 0x207f, samples=120)
    q.r(0xe000)
    la32(q, 0, P, 0x0000)
    q.note('level 20H, on hold. Now: down, speed 7FH, target 80H').d(300).c()
    la32(q, 0, P, 0x80ff, samples=120)
    q.x().r(0xe000)
    la32(q, 0, P, 0x0000)
    q.note('and "up" towards a lower target (40H from 80H)').d(300).c()
    la32(q, 0, P, 0x407f, samples=120)
    q.x().r(0xe000)
    la32(q, 0, P, 0x0000, samples=8)
    return q.x()


def t_a4(a, loop):
    q = Seq().note('LA32: a one-shot PCM wave, CTRL b15 = %d' % loop)
    la32_quiet(q)
    la32(q, 1, P, 0x5454)
    la32(q, 4, P, 0x18c7 | (0x8000 if loop else 0))
    la32(q, 0, P, 0xff7f)
    q.d(500).r(0xe000)
    la32(q, 0, P, 0x0000)
    q.note('released at a high pitch: length code 1 is over in a few milliseconds').c()
    la32(q, 3, P, 0xb000, samples=250).x()
    for i in range(7):
        q.s(250).x()
    q.r(0xe000)
    la32(q, 0, P, 0x007f, samples=60)
    q.r(0xe000)
    la32(q, 0, P, 0x0000)
    return la32(q, 3, P, 0xffff)


LONG = 600       # us: the wait behind state B is this much longer, so a record tells the two commits apart


def toggler(q, writes_a, writes_b, n, base, ack=None):
    """n times: state A, a wait, state B, a longer wait.  Only writes: every /WR of the routine in the record is one
    of them.  The waits grow by one turn per round, so the writes move against the frame beyond the clocks' own drift."""
    for k in range(n):
        for wr_ in writes_a:
            q.w(*wr_)
        if ack:
            q.d(ack[0]).w(*ack[1])
        q.d(base + 2.85 * (k % 16))
        for wr_ in writes_b:
            q.w(*wr_)
        if ack:
            q.d(ack[0]).w(*ack[1])
        q.d(base + LONG + 2.85 * (k % 16))
    return q


def t_a6(a, p):
    """CTRL of a square partial toggled between pan 7 and pan 0: the word moves between side A and side B of output 0"""
    q = Seq().note(f'LA32: partial {p}: CTRL toggled 0107H / 0100H (pan 7 / pan 0), 120 times; state A = pan 7 (the word in slot 47)')
    off = 4 * 64 + p * 2
    lo, hi = la32_addr(off), la32_addr(off | 1)
    return toggler(q, [(lo, 0x07), (hi, 0x01)], [(lo, 0x00), (hi, 0x01)], 120, 2000)


def t_a7(a):
    b = fxword(0x10)
    z = reverb_word(0x10, b[1] | b[2] << 8, 0)
    q = Seq().note('reverb: step 10 (the coefficient of the LA32 word of slot 15 [D]) toggled between its word (state A) and 0, '
                   '60 times, each word answered by the lone F800')
    toggler(q, [(0xf800 + i, b[i]) for i in range(5)], [(0xf800 + i, z[i]) for i in range(5)], 60, 2000, ack=(a.ta + 100, (0xf800, 0)))
    for i in range(5):
        q.w(0xf800 + i, b[i])
    return q.d(a.ta + 100).w(0xf800, 0)


def commits(wr, burst, gap_a_longer=True):
    """from the times of the /WR strobes of a toggler record: [(t of the commit strobe, state it puts in force)].
    burst = writes per state (2: an LA32 word; 5: a reverb word, whose lone F800 follows and is skipped).  The wait
    in front of state A's writes is the longer one (LONG)."""
    wr = np.asarray(wr)
    groups, i = [], 0
    while i < len(wr):
        j = i
        while j + 1 < len(wr) and wr[j + 1] - wr[j] < 60e-6:
            j += 1
        if j - i + 1 == burst:
            groups.append((wr[i], wr[j]))
        i = j + 1
    out = []
    for k in range(1, len(groups)):
        gap = groups[k][0] - groups[k - 1][1]
        prev = groups[k - 2][1] if k >= 2 else None
        nxt = groups[k + 1][0] - groups[k][1] if k + 1 < len(groups) else None
        other = (groups[k - 1][0] - prev) if prev is not None else nxt
        if other is None or abs(gap - other) < LONG * 0.4e-6:
            continue                                    # one gap alone does not say which state this is
        out.append((float(groups[k][1]), bool(gap > other)))     # the longer wait is in front of A
    return out


TESTS = {
    # name: (layout, builder, title)
    'G9': ('G', t_g9, 'the status at rest: bit 2 with an idle LCD, bits 3-7, the alias; the panel port and DSCAN'),
    'G1': ('G', t_g1, 'one reverb word, undisturbed: SCK / SXD, the answer, how long it stands'),
    'G2': ('G', t_g2, '64 words at moving phases: which of the three circuits'),
    'G3a': ('G', t_g3a, 'the status read twice'),
    'G3b': ('G', t_g3b, 'the lone F800 in front of the status read'),
    'G3c': ('G', t_g3c, 'the status 20 ms late'),
    'G3d': ('G', t_g3d, 'a word behind an answer nobody took'),
    'G4': ('G', t_g4, 'a word with wrong parity: BUSY, the status, what takes it back'),
    'G4b': ('G', t_g4b, 'a right word behind a refused one, no F800 between'),
    'G5a': ('G', lambda a: t_g5(a, 'a'), 'a refused word: stored or dropped (the upper output\'s level)'),
    'G5b': ('G', lambda a: t_g5(a, 'b'), 'the control: the same word with right parity'),
    'G5c': ('G', lambda a: t_g5(a, 'c'), 'the step restored'),
    'G6': ('G', t_g6, 'the three null words of the set-up'),
    'G6b': ('G', t_g6b, 'F804 written twice at once'),
    'G7': ('G', t_g7, 'lone writes of F800'),
    'G10': ('G', t_g10, 'two events and INT2\'s edge'),
    'C2': ('G', t_c2, 'the chorus chip\'s F007 bit 7 in the instruction behind a write'),
    'L1': ('L', t_l1, 'LCD send: three bytes'),
    'L2': ('L', t_l2, 'LCD send: 41 bytes'),
    'L3': ('L', t_l3, 'LCD send: how the gate array knows the length'),
    'L4': ('L', t_l4, 'LCD send: a start and a buffer write while a send runs'),
    'A1': ('A', t_a1, 'LA32: arrival, status, the report repeated'),
    'A2': ('A', t_a2, 'LA32: a ramp rewritten mid-way'),
    'A3': ('A', t_a3, 'LA32: words in the wrong direction'),
    'A4a': ('A', lambda a: t_a4(a, 0), 'LA32: one-shot PCM wave, CTRL b15 = 0'),
    'A4b': ('A', lambda a: t_a4(a, 1), 'LA32: the same wave, CTRL b15 = 1'),
    'A6': ('A', lambda a: t_a6(a, 16), 'LA32: a write against the frame, partial 16'),
    'A6b': ('A', lambda a: t_a6(a, 23), 'LA32: the same, partial 23 (seven slots later)'),
    'A7': ('A', t_a7, 'reverb: the frame in which a word acts'),
}
# tests that are monitor commands or stock firmware, not a list: G8 (the configuration word, chsetup.sh's own three
# commands), A5 (/INT against the frame: A1's record), A8 (the LA32 before the configuration word), G11 (stock firmware)


def describe(log, q):
    """the log, entry by entry, P2 samples packed"""
    out, i = [], 0
    while i < len(q.log):
        e = q.log[i]
        if e[0] == 's':
            j = i
            while j < len(q.log) and q.log[j][0] == 's':
                j += 1
            runs, k = [], i
            while k < j:
                m = k
                while m < j and log[m] == log[k]:
                    m += 1
                runs.append(f'{log[k]:02X}x{m - k}')
                k = m
            out.append('P2: ' + ' '.join(runs) + '   (bit 1 = LA32 /INT, bit 2 = INT2)')
            i = j
        elif e[0] == 'r':
            out.append(f'{e[1]:04X} = {log[i]:02X}')
            i += 1
        elif e[0] == 'exic1':
            out.append(f'EXIF1 = {log[i] >> 7}, EXIF0 = {log[i + 1] >> 7}   (EXIC1 = {log[i]:02X}, EXIC0 = {log[i + 1]:02X})')
            i += 2
        elif e[0] == 'f007':
            j = i
            while j < len(q.log) and q.log[j][0] == 'f007':
                j += 1
            vals = sorted(set(log[i:j]))
            out.append(f'F007 behind {j - i} writes: ' + ' '.join(f'{v:02X}' for v in vals) + ('   bit 7 SET' if any(v & 0x80 for v in vals) else '   bit 7 never set'))
            i = j
    return out


def cmd_emu(a):
    layout, build, title = TESTS[a.test]
    q = build(a)
    log, acc = emu(q, ga=a.ga, cycle=not a.fast)
    print(f'{a.test}: {title}   [E: {"cycle" if not a.fast else "fast"} mode' + (', ' + ', '.join(a.ga) if a.ga else ', the defaults (guesses)') + ']')
    rows = [(float(f[0]), f[1], f[2], f[3]) for f in acc if len(f) >= 5 and f[4].startswith('R:C0')]
    t0 = rows[0][0] if rows else 0
    if not a.quiet:
        last = None
        for t, k, ad, v in rows[:a.rows]:
            print(f'  {t - t0:9.1f} us  {"write" if k == "W" else "read "} {ad[2:]} {"=" if k == "W" else "->"} {v}' + (f'   (+{t - last:.1f})' if last is not None else ''))
            last = t
        if len(rows) > a.rows:
            print(f'  ... {len(rows) - a.rows} more device accesses, the last at {rows[-1][0] - t0:.1f} us')
    for line in describe(log, q):
        print('  ' + line)
    return log, rows



# ---- the layouts -----------------------------------------------------------------------------------------------------------------
# pod -> (signal, where to clip, chip pin(s), package).  "stays" = the lead of the CPU set w17 is not touched.
LAYOUTS = {
    'G': dict(title='gate array: the reverb serial port, INT2, the CPU\'s strobes', pods={
        0: ('SCK', 'IC9 pin 26 (= IC28 pin 68)', 'flat pack'),
        1: ('SXD', 'IC9 pin 25 (= IC28 pin 69)', 'flat pack'),
        2: ('ERCL', 'IC9 pin 23 (= IC28 pin 71)', 'flat pack'),
        3: ('BUSY', 'IC9 pin 24 (= IC28 pin 70)', 'flat pack'),
        4: ('TMB', 'IC9 pin 18 (= IC28 pin 74)', 'flat pack'),
        5: ('SYNC', 'R55, the end away from IC9 (= IC28 pin 72 LOAD, IC8 pin 22, IC31 pin 42, C59)', 'resistor'),
        6: ('INT2', 'CPU pin 19 (INTE1 = P2.2; = IC28 pin 36)', 'CPU'),
        7: ('INCK', 'CPU pin 4 (P0.3; = IC9 pin 22, RA8)', 'CPU'),
        8: ('/RD', 'CPU pin 53', 'stays'), 9: ('/WR', 'CPU pin 54', 'stays'), 10: ('ALE', 'CPU pin 55', 'stays'),
        11: ('DSCAN', 'R17, the resistor on IC28 pin 37 (the other one is R54\'s)', 'resistor network'),
        12: ('A8', 'CPU pin 43', 'stays'), 13: ('A9', 'CPU pin 44', 'stays'), 14: ('A12', 'CPU pin 47', 'stays'),
        15: ('A13', 'CPU pin 48', 'stays')}),
    'L': dict(title='LCD send: layout G with two leads moved', pods={
        0: ('E', 'CN11 pin 6 (= IC28 pin 41 EC)', 'connector'),
        1: ('RS', 'CN11 pin 4 (= IC28 pin 40)', 'connector')}),
    'A': dict(title='LA32: the DR bus (as rvprobe.py / la32bench.py), three analog channels', pods={
        **{i: (f'DR{8 + i}', 'DQ pins of IC4 ... IC1, as the full-word probe map of the LA32 DRAM captures', 'DIP') for i in range(16)}},
        analog={1: ('SYNC', 'IC9 pin 20 / R55'), 2: ('/WR', 'CPU pin 54'), 3: ('/INT', 'CPU pin 18 (INTE0 = P2.1; = IC31 pin 44)')}),
}
LAYOUTS['L']['pods'] = {**LAYOUTS['G']['pods'], **LAYOUTS['L']['pods']}
BIT = {name: {v[0]: k for k, v in lay['pods'].items()} for name, lay in LAYOUTS.items()}


def cmd_layout(a):
    lay = LAYOUTS[a.test]
    print(f'layout {a.test}: {lay["title"]}')
    for k, (sig, where, pack) in sorted(lay['pods'].items()):
        print(f'  D{k:<2} {sig:6} {where}   [{pack}]')
    for k, (sig, where) in sorted(lay.get('analog', {}).items()):
        print(f'  CH{k} {sig:6} {where}')


# ---- records: edges, bus accesses, the serial port ---------------------------------------------------------------------------
def edges(v, bit):
    """sample indices of the rising and falling edges of a pod"""
    x = (v >> bit) & 1
    d = np.diff(x.astype(np.int8))
    return np.flatnonzero(d == 1) + 1, np.flatnonzero(d == -1) + 1


def accesses(rec, lay='G'):
    """the CPU's device accesses of a record: [(t of the strobe's rising edge, 'w' | 'r', class)], class from A13, A12,
    A9, A8 sampled in the middle of the strobe: 'F8' (F8xx / F0xx / FCxx: A13 = A12 = 1, A9 = A8 = 0), 'F9' (A8 = 1),
    'E0' (A13 = 1, A12 = 0: the LA32), 'ram' (A13 = 0)"""
    v, xi, xo, b = rec['v'], rec['xi'], rec['xo'], BIT[lay]
    out = []
    for kind, name in (('w', '/WR'), ('r', '/RD')):
        up, dn = edges(v, b[name])
        for f in dn:
            r = up[up > f]
            if not len(r):
                break
            m = int((f + r[0]) // 2)
            a13, a12, a9, a8 = ((int(v[m]) >> b[n]) & 1 for n in ('A13', 'A12', 'A9', 'A8'))
            cls = 'ram' if not a13 else 'E0' if not a12 else 'F9' if a8 and not a9 else 'F8' if not a8 and not a9 else 'Fx'
            out.append((xo + r[0] * xi, kind, cls))
    return sorted(out)


def frame_phase(t, sync, period):
    """(frame index, steps after the sync edge) of a time"""
    i = np.searchsorted(sync, t, side='right') - 1
    if i < 0:
        return None, None
    return int(i), (t - sync[i]) / (period / 128)


def port_words(rec, lay='G'):
    """every reverb word of a record: the fifth write to F8xx of a group that is not more than 1 ms long starts it.
    For each: the SCK edges up to the next word (or the record's end), SXD at each rising and at each falling edge,
    INT2's and BUSY's edges, ERCL's pulses, the frame phase of all of them.  Nothing here assumes a circuit."""
    v, xi, xo, b = rec['v'], rec['xi'], rec['xo'], BIT[lay]
    acc = accesses(rec, lay)
    wr = [t for t, k, c in acc if k == 'w' and c == 'F8']
    starts, i = [], 0
    while i + 4 < len(wr):
        if wr[i + 4] - wr[i] < 1e-3:
            starts.append((wr[i], wr[i + 4]))
            i += 5
        else:
            i += 1
    sup, sdn = edges(v, b['SYNC'])
    sync = xo + sdn * xi                                    # /LOAD: the falling edge is the frame's start [D]
    period = float(np.median(np.diff(sync))) if len(sync) > 2 else FRAME
    T = lambda idx: xo + idx * xi
    cu, cd = edges(v, b['SCK'])
    iu, idn = edges(v, b['INT2'])
    bu, bd = edges(v, b['BUSY'])
    eu, ed = edges(v, b['ERCL'])
    out = []
    for n, (t0, t4) in enumerate(starts):
        t_end = starts[n + 1][0] if n + 1 < len(starts) else T(len(v))
        w = dict(t_f800=t0, t_f804=t4)
        ru = cu[(T(cu) > t4) & (T(cu) < t_end)]
        fd = cd[(T(cd) > t4) & (T(cd) < t_end)]
        w['n_rise'], w['n_fall'] = len(ru), len(fd)
        alle = np.sort(np.concatenate([ru, fd]))
        if len(alle):
            w['first'] = T(alle[0]) - t4
            w['last'] = T(alle[-1]) - t4
            w['idle'] = int((int(v[alle[0] - 1]) >> b['SCK']) & 1)
            per = np.diff(ru) * xi if len(ru) > 1 else np.array([])
            w['period'] = float(np.median(per)) if len(per) else None
            w['gaps'] = int(np.sum(per > 1.5 * np.median(per))) if len(per) else 0
            w['bits_rise'] = [int((int(v[k + 1]) >> b['SXD']) & 1) for k in ru]      # SXD just behind the edge ...
            w['bits_rise_before'] = [int((int(v[k - 2]) >> b['SXD']) & 1) for k in ru]   # ... and just in front of it
            w['bits_fall_before'] = [int((int(v[k - 2]) >> b['SXD']) & 1) for k in fd]
            # where SXD changes: behind which kind of SCK edge, and how long behind it (the other edge is the valid one)
            xu, xd = edges(v, b['SXD'])
            ch = np.sort(np.concatenate([xu, xd]))
            ch = ch[(ch >= alle[0] - 2) & (ch <= alle[-1] + 2)]
            dr_, df_ = [], []
            for k in ch:
                pr, pf = ru[ru <= k + 1], fd[fd <= k + 1]
                lr = (k - pr[-1]) if len(pr) else 1 << 30
                lf = (k - pf[-1]) if len(pf) else 1 << 30
                (dr_ if lr < lf else df_).append(min(lr, lf) * xi)
            w['sxd_after_rise'], w['sxd_after_fall'] = len(dr_), len(df_)
            w['sxd_delay'] = float(np.median(dr_ if len(dr_) > len(df_) else df_)) if len(ch) else None
            w['first_step'] = frame_phase(T(alle[0]), sync, period)[1]
            w['last_step'] = frame_phase(T(alle[-1]), sync, period)[1]
        for name, dnn, upp in (('int2', idn, iu), ('busy', None, None)):
            pass
        f = idn[(T(idn) > t4) & (T(idn) < t_end)]
        w['int2_fall'] = T(f[0]) - t4 if len(f) else None
        w['int2_fall_step'] = frame_phase(T(f[0]), sync, period)[1] if len(f) else None
        w['int2_falls'] = len(f)
        r = iu[(T(iu) > (T(f[0]) if len(f) else t4)) & (T(iu) < t_end)]
        w['int2_low'] = T(r[0]) - T(f[0]) if len(f) and len(r) else None
        w['int2_rise_abs'] = T(r[0]) if len(f) and len(r) else None
        r = bu[(T(bu) > t4) & (T(bu) < t_end)]
        w['busy_rise'] = T(r[0]) - t4 if len(r) else None
        f2 = bd[(T(bd) > (T(r[0]) if len(r) else t4)) & (T(bd) < t_end)]
        w['busy_fall_abs'] = T(f2[0]) if len(r) and len(f2) else None
        w['ercl'] = [T(k) - t4 for k in np.sort(np.concatenate([eu, ed])) if t0 - 50e-6 < T(k) < t_end]
        w['f804_step'] = frame_phase(t4, sync, period)[1]
        w['frame'] = period
        out.append(w)
    return out, acc


ORDERS = [(bo, bi, inv) for bo in ('F800 first', 'F804 first') for bi in ('MSB first', 'LSB first') for inv in (False, True)]


def match_word(w, b):
    """in which order the five bytes b are on SXD: every (sampling, byte order, bit order, polarity) whose 40 bits
    are the word.  More than 40 clocks: every window of 40 is tried and its offset given."""
    hits = []
    for samp in ('bits_rise_before', 'bits_rise', 'bits_fall_before'):
        bits = w.get(samp) or []
        for bo, bi, inv in ORDERS:
            seq = b if bo == 'F800 first' else b[::-1]
            want = []
            for x in seq:
                r = [(x >> k) & 1 for k in (range(7, -1, -1) if bi == 'MSB first' else range(8))]
                want += [1 - y for y in r] if inv else r
            for off in range(0, len(bits) - 39):
                if bits[off:off + 40] == want:
                    hits.append(dict(sampled={'bits_rise_before': 'at the rising edge', 'bits_rise': 'behind the rising edge (changes there)',
                                              'bits_fall_before': 'at the falling edge'}[samp], bytes=bo, bits=bi, inverted=inv, offset=off))
    return hits


def classify(words):
    """which of the three candidate circuits (CIRCUITS) a sweep of words shows: from the spread of "F804 -> first SCK edge" and the SCK period.
    Returns (letter or '?', the numbers it was decided on)"""
    ws = [w for w in words if w.get('period')]
    if len(ws) < 8:
        return '?', dict(reason=f'{len(ws)} words with a clock: at least 8 are needed')
    first = np.array([w['first'] for w in ws])
    per = float(np.median([w['period'] for w in ws]))
    frame = float(np.median([w['frame'] for w in ws]))
    spread = float(first.max() - first.min())
    step = np.array([w['first_step'] for w in ws])
    stepspread = float(np.ptp(np.unwrap(step * 2 * np.pi / 128)) * 128 / (2 * np.pi))
    num = dict(period_ns=per * 1e9, first_min_us=first.min() * 1e6, first_spread_us=spread * 1e6, first_step_spread=stepspread,
               clocks=int(np.median([w['n_rise'] for w in ws])), frame_us=frame * 1e6, n=len(ws))
    if per > frame / 4:
        return 'C', num
    if spread < 2.5 * per and stepspread > 32:
        return 'A', num
    if spread > 0.6 * frame and stepspread < 4:
        return 'B', num
    return '?', num


# ---- synthetic records: a gate array built as each candidate circuit, and the CPU's strobes ------------------------------
def synth(circuit='A', xi=10e-9, n=500_000, words=None, period=None, order=('F800 first', 'MSB first', False), sample='rise',
          frame=FRAME, hold='read', seed=1, t_first=200e-6, extra_wr=True):
    """a record of layout G.  words = [(bytes, t of F800)]; the five writes are 25 us apart (as the routine's), a status
    read 250 us behind F804 and a write of F800 60 us later.  hold: INT2 and the status are released by 'read',
    'f800' or 'timed' (1.47 ms)."""
    rng = np.random.default_rng(seed)
    b = BIT['G']
    v = np.zeros(n, np.uint16)
    hi = lambda name: 1 << b[name]
    v |= hi('/RD') | hi('/WR') | hi('INT2') | hi('INCK') | hi('SYNC') | hi('DSCAN') | hi('ERCL')
    ix = lambda t: int(round(t / xi))

    def low(name, t0, t1):
        v[max(0, ix(t0)):max(0, ix(t1))] &= ~np.uint16(hi(name))

    def high(name, t0, t1):
        v[max(0, ix(t0)):max(0, ix(t1))] |= np.uint16(hi(name))

    phase0 = rng.uniform(0, frame)
    syncs = np.arange(phase0, n * xi, frame)
    for t in syncs:
        low('SYNC', t, t + frame / 128)
    k = 0
    while k * frame / 128 < n * xi:                      # TMB: a step clock [G]
        high('TMB', phase0 % (frame / 128) + k * frame / 128, phase0 % (frame / 128) + (k + 0.5) * frame / 128)
        k += 1

    def strobe(name, t, a13, a12, a9, a8):
        low(name, t - 250e-9, t)
        high('ALE', t - 500e-9, t - 400e-9)
        for nm, val in (('A13', a13), ('A12', a12), ('A9', a9), ('A8', a8)):
            (high if val else low)(nm, t - 600e-9, t + 100e-9)

    if words is None:
        words = [(reverb_word(0x11, 0x002c, 0), t_first)]
    truth = []
    for by, t0 in words:
        if extra_wr:
            strobe('/WR', t0 - 40e-6, 0, 1, 1, 1)        # a write to the work RAM (D3xx): not a device write
        for i in range(5):
            strobe('/WR', t0 + i * 25e-6, 1, 1, 0, 0)
        low('ERCL', t0 - 250e-9, t0)                     # the write of F800 as the ERCL pulse [G]
        t4 = t0 + 100e-6
        seq = by if order[0] == 'F800 first' else by[::-1]
        bits = []
        for x in seq:
            r = [(x >> j) & 1 for j in (range(7, -1, -1) if order[1] == 'MSB first' else range(8))]
            bits += [1 - y for y in r] if order[2] else r
        if circuit == 'A':
            p = period or frame / 128
            ts = t4 + 1.3 * p + np.arange(40) * p
        elif circuit == 'B':
            p = period or frame / 128
            nxt = syncs[syncs > t4][0]
            ts = nxt + 8 * frame / 128 + np.arange(40) * p
        else:
            p = period or frame
            nxt = syncs[syncs > t4][0]
            ts = nxt + 20 * frame / 128 + np.arange(40) * p
        for bit, t in zip(bits, ts):                     # data changes at the falling edge, half a period in front
            (high if bit else low)('SXD', t - p / 2, t + p / 2)
            if sample == 'rise':
                high('SCK', t, t + p / 2)
            else:
                high('SCK', t - p / 2, t)
        t_done = ts[-1] + p
        odd = sum(bin(x).count('1') for x in by) % 2 == 1
        t_read = t4 + max(250e-6, (t_done - t4) + 100e-6)
        t_ack = t_read + 60e-6
        strobe('/RD', t_read, 1, 1, 0, 1)
        strobe('/WR', t_ack, 1, 1, 0, 0)
        low('ERCL', t_ack - 250e-9, t_ack)
        t_rel = dict(read=t_read - 250e-9, f800=t_ack - 250e-9, timed=t_done + 1.47e-3)[hold]
        low('INT2', t_done, t_rel)
        if not odd:
            high('BUSY', t_done, t_ack)
        truth.append(dict(t_f804=t4, first=ts[0] - (p / 2 if sample != 'rise' else 0) - t4, period=p, done=t_done - t4, odd=odd))
    return dict(v=v, xi=xi, xo=0.0, layout='G'), truth


def ident(rec, lay='G', log_p2=None):
    """the identity check of a layout on a record that holds at least one word (test G1's): one line per channel,
    'ok' / 'FAIL' / 'not shown by this record'.  It uses only what does not depend on the circuit: the frame's period,
    the CPU's strobes and the classes of its addresses, and the cross-check of every channel against every other."""
    v, xi, b = rec['v'], rec['xi'], BIT[lay]
    out, ok = [], True
    n = len(v)

    def line(name, good, text):
        nonlocal ok
        if good is False:
            ok = False
        out.append(f'  D{b[name]:<2} {name:6} {"ok  " if good else "FAIL" if good is False else "?   "} {text}')

    cols = {name: ((v >> k) & 1).astype(np.int8) for name, k in b.items()}
    ed = {name: np.flatnonzero(np.diff(c)) for name, c in cols.items()}
    same = []
    for x in cols:                                          # two leads on one net: the same edges, at the same samples
        for y in cols:
            if x < y and len(ed[x]) >= 4 and len(ed[x]) == len(ed[y]) and np.max(np.abs(ed[x] - ed[y])) <= 2:
                same.append((x, y))
    sup, sdn = edges(v, b['SYNC'])
    per = np.diff(sdn) * xi
    good = len(per) > 10 and (abs(np.median(per) - FRAME) < 0.3e-6 or abs(np.median(per) - FRAME * 129 / 128) < 0.3e-6)
    line('SYNC', bool(good), f'period {np.median(per) * 1e6:.3f} us over {len(per)} frames' if len(per) else 'no edge' + ' (31.248 after the configuration word, 31.492 before)')
    acc = accesses(rec, lay)
    nw = sum(1 for t, k, c in acc if k == 'w')
    nf8 = sum(1 for t, k, c in acc if k == 'w' and c == 'F8')
    nr9 = sum(1 for t, k, c in acc if k == 'r' and c == 'F9')
    line('/WR', nf8 >= 5, f'{nw} write strobes, {nf8} of them to F8xx (a word is five, and the lone F800)')
    line('/RD', (nr9 >= 1) if any(k == 'r' for t, k, c in acc) else False, f'{sum(1 for t, k, c in acc if k == "r")} read strobes, {nr9} of them of F9xx')
    for name in ('A8', 'A9', 'A12', 'A13'):
        c = cols[name]
        line(name, bool(c.min() != c.max()), f'high in {np.mean(c) * 100:.0f} % of the samples; both levels seen: {bool(c.min() != c.max())}')
    au, ad = edges(v, b['ALE'])
    line('ALE', None if len(au) == 0 else True, f'{len(au)} pulses' + ('' if len(au) else ': none (a record of pods at 10 ns shows ALE; say if the lead is on)'))
    words, _ = port_words(rec, lay)
    w = words[0] if words else None
    if w is None:
        for name in ('SCK', 'SXD', 'INT2', 'BUSY', 'ERCL', 'TMB'):
            line(name, None, 'no word in the record')
    else:
        line('SCK', bool(w['n_rise'] >= 8), f'{w["n_rise"]} rising edges behind the first F804, none in the 200 us in front: '
             + str(not np.any(np.diff(cols['SCK'][max(0, int((w["t_f800"] - 200e-6) / xi)):int(w["t_f800"] / xi)]))))
        sx = cols['SXD']
        line('SXD', bool(sx.min() != sx.max()), 'changes; decoded against the word by the test itself')
        line('INT2', bool(w['int2_falls'] == 1), f'{w["int2_falls"]} falling edge(s) behind the word' + (f', {w["int2_fall"] * 1e6:.2f} us behind F804' if w['int2_fall'] else ''))
        if log_p2 is not None:
            agree = log_p2
            line('INT2', bool(agree), 'P2.2 as the routine sampled it agrees with the pod' if agree else 'P2.2 as the routine sampled it DISAGREES with the pod')
        line('BUSY', None if w['busy_rise'] is None else True, 'no edge (a right word: test G4 shows it)' if w['busy_rise'] is None else f'rises {w["busy_rise"] * 1e6:.2f} us behind F804')
        line('ERCL', None if not w['ercl'] else True, f'{len(w["ercl"])} edges near the word' if w['ercl'] else 'no edge near the word: not shown by this record')
        tu, td = edges(v, b['TMB'])
        if len(tu) > 4:
            ph = ((tu * xi) % np.median(per)) if len(per) else np.array([])
            line('TMB', True, f'{len(tu)} rising edges, period {np.median(np.diff(tu)) * xi * 1e9:.0f} ns')
        else:
            line('TMB', None, f'{len(tu)} rising edges in the record: a longer record, or TMB rests')
    c = cols['INCK']
    line('INCK', bool(c.min() == 1), 'high throughout (it falls only between the two P0 writes of test G8)' if c.min() == 1 else 'LOW in this record: P0.3 is low only in test G8')
    c = cols['DSCAN']
    line('DSCAN', None, f'high in {np.mean(c) * 100:.0f} % of the samples (nothing is known about it: test G9)')
    for x, y in same:
        ok = False
        out.append(f'  FAIL {x} and {y} carry the same signal: two leads on one net')
    return ok, out


# ---- layout A: a write against the frame (the method of chwr.py, on any yes / no indicator per frame) -------------------
def deadline(commits, state_after, sync, ind):
    """commits: the times of the commit strobes' rising edges; state_after[i] = the indicator's value once commit i acts;
    sync: the frames' start times; ind[k] = the indicator read in frame k (True / False / None = not readable).
    For every commit whose effect is seen: u = (commit - start of the first frame that shows the new state) in steps.
    u is uniform over one frame; its upper edge is the deadline: a write up to that step acts in a frame that shows it
    "frames" later.  Returns dict(u=[...], upper, lower, n, bad)."""
    period = float(np.median(np.diff(sync)))
    us, bad = [], 0
    for i, t in enumerate(commits):
        k0 = int(np.searchsorted(sync, t)) - 2
        tn = commits[i + 1] if i + 1 < len(commits) else np.inf
        first = None
        for k in range(max(0, k0), len(sync)):
            if sync[k] > tn + 8 * period:
                break
            if ind[k] is None:
                continue
            if ind[k] == state_after[i]:
                first = k
                break
        if first is None or first == max(0, k0):
            bad += 1
            continue
        us.append((t - sync[first]) / (period / 128))
    us = np.array(us)
    if len(us) < 8:
        return dict(u=us, n=len(us), bad=bad, upper=None, lower=None)
    # n writes spread over 128 steps lie 128 / n apart on average: the edge is known that well, not better
    return dict(u=us, n=len(us), bad=bad, upper=float(us.max()), lower=float(us.min()), span=float(us.max() - us.min()), resolution=128 / len(us))


def synth_deadline(dl_step=37.5, lag_frames=1, n=150, seed=3):
    """commits at random phases; a write up to step dl_step of frame k shows from frame k + lag_frames on"""
    rng = np.random.default_rng(seed)
    sync = np.arange(0, 0.7, FRAME)
    commits = np.sort(0.01 + np.arange(n) * 4.1e-3 + rng.uniform(0, FRAME, n))
    state = [bool(i % 2) for i in range(n)]
    ind = [None] * len(sync)
    cur, j = True, 0
    for k in range(len(sync)):
        limit = sync[k] - lag_frames * FRAME + dl_step * STEP
        while j < n and commits[j] <= limit:
            cur = state[j]
            j += 1
        ind[k] = cur
    return commits, state, sync, ind


# ---- the self-test ---------------------------------------------------------------------------------------------------------------
def cmd_check(a):
    fails = []

    def ok(cond, text):
        print(('ok   ' if cond else 'FAIL ') + text)
        if not cond:
            fails.append(text)

    # 1 the builder's refusals
    for addr, wr_ in ((0xff00, True), (0xff02, False), (0xff42, True), (0xfe20, True), (0x8000, True), (0xbfff, False),
                      (0xc000, True), (0xc100, True), (0xd000, True), (0xdfc0, True), (0x2000, True)):
        try:
            (Seq().w(addr, 0) if wr_ else Seq().r(addr))
            ok(False, f'a script may {"write" if wr_ else "read"} {addr:04X}')
        except Refused:
            ok(True, f'{"write" if wr_ else "read"} of {addr:04X} refused')
    q = Seq().w(0xf800, 1).r(0xf9bf).s(3).x().wr(0xf007, 0x90)
    ok(q.bytes() == bytes([1, 0, 0xf8, 1, 2, 0xbf, 0xf9, 4, 3, 5, 9, 7, 0xf0, 0x90, 0]) and len(q.log) == 7, 'the list\'s bytes and the log\'s length')
    try:
        s2 = Seq()
        for i in range(2000):
            s2.w(0xf800, 0)
        ok(False, 'a list longer than C100-CFFF')
    except Refused:
        ok(True, 'a list longer than C100-CFFF refused')
    # 2 every test builds, fits, and touches only device addresses
    class A: ta, tl = 150, 40
    for t, (layout, build, title) in TESTS.items():
        try:
            qq = build(A)
            ok(len(qq.bytes()) <= LIST_END - LIST and len(qq.log) <= LOG_END - LOG, f'test {t} builds: {len(qq.bytes())} list bytes, {len(qq.log)} log bytes')
        except Refused as e:
            ok(False, f'test {t}: {e}')
    # 3 the word
    for b in ([0x28, 0xa2, 0x3d, 0xf1, 0xdb], [0x02, 0x60, 0x3f, 0x00, 0xe2], [0x32, 0x05, 0x00, 0x00, 0xc0]):   # docs/firmware.md, "A word from the parameter to the port"
        got = reverb_word(b[0], b[1] | b[2] << 8, b[3] | (b[4] & 0x3f) << 8)
        ok(got == b, 'the word as the firmware sends it: ' + ' '.join(f'{x:02X}' for x in b))
    ok(sum(bin(x).count('1') for x in flip([0x28, 0xa2, 0x3d, 0xf1, 0xdb])) % 2 == 0, 'the wrong-parity twin has an even number of ones')
    # 4 the routine: its listing has none of the encodings that must not run on the instrument, and no port access
    if os.path.exists(LST):
        txt = open(LST).read()
        code = re.findall(r'^\s*\d+/\s*([0-9A-F]{4}) : ((?:[0-9A-F]{2} )+)\s+(.*)$', txt, re.M)
        raw = ' '.join(c[1].strip() for c in code)
        ok(len(code) > 40, f'the routine\'s listing: {len(code)} lines of code')
        ok(not re.search(r'\b09 8[23]\b', raw), 'no 09 82 / 09 83 in the routine')
        ok(not any(re.match(r'callt|brk|stop|halt', c[2].strip(), re.I) for c in code), 'no CALLT, BRK, STOP, HALT in the routine')
        ok(not any(re.search(r'\b(P[0-3]|PM[0-3]|PMC[23]|WDM|STBC|MM)\b', c[2].split(';')[0], re.I) and not re.search(r'mov\s+a,P2', c[2], re.I)
                   for c in code), 'no port, mode register, WDM or STBC operand but the read of P2')
        last = max(int(c[0], 16) + len(c[1].split()) for c in code)
        ok(last <= 0xc0c0, f'the routine ends at {last:04X} (the image rule cuts at C0BF)')
    else:
        ok(False, f'{LST} is missing: make build/remon/gaseq.bin')
    # 5 the port decoder on a gate array built as each circuit, in every order
    for circuit, per, expect_first in (('A', None, 1.3 * STEP), ('A', STEP * 2, 2.6 * STEP), ('B', None, None), ('C', None, None)):
        for order in ORDERS[::3]:
            for sample in ('rise', 'fall'):
                by = reverb_word(0x28, 0x3da2, 0x1bf1)
                rec, truth = synth(circuit, order=order, sample=sample, period=per, words=[(by, 300e-6)], n=500_000 if circuit != 'C' else 400_000,
                                   xi=10e-9)
                words, acc = port_words(rec)
                w = words[0]
                hits = match_word(w, by)
                want = 'at the rising edge' if sample == 'rise' else 'at the falling edge'
                good = (len(words) == 1 and w['n_rise'] == 40 and abs(w['period'] - truth[0]['period']) < 12e-9
                        and abs(w['first'] - truth[0]['first']) < 25e-9 and abs(w['int2_fall'] - truth[0]['done']) < 25e-9
                        and any(h['sampled'] == want and h['bytes'] == order[0] and h['bits'] == order[1] and h['inverted'] == order[2] and h['offset'] == 0 for h in hits))
                if not good or (order == ORDERS[0] and sample == 'rise'):
                    ok(good, f'circuit {circuit}{" (SCK / 2)" if per else ""}, {order[0]}, {order[1]}, {"inverted" if order[2] else "true"}, data valid at the {sample} edge: '
                             f'40 clocks, period {w["period"] * 1e9:.0f} ns, first edge {w["first"] * 1e6:.2f} us, INT2 {w["int2_fall"] * 1e6:.2f} us behind F804; order found: {good}')
    ok(True, 'the decoder finds every planted order (2 byte orders x 2 bit orders x 2 polarities x 2 edges, 4 circuits) or a line above says FAIL')
    for sample in ('rise', 'fall'):
        rec, truth = synth('A', sample=sample, words=[(reverb_word(0x28, 0x3da2, 0x1bf1), 300e-6)])
        w = port_words(rec)[0][0]
        got = 'fall' if w['sxd_after_rise'] > w['sxd_after_fall'] else 'rise'
        ok(got == sample, f'SXD planted valid at the {sample} edge is read as valid at the {got} edge ({w["sxd_after_rise"]} / {w["sxd_after_fall"]} changes behind rising / falling)')
        ok(len(w['ercl']) == 4, f'the two planted ERCL pulses (F800 of the word, the lone F800) are found: {len(w["ercl"])} edges')
    # 6 a wrong order is not "found": a word that differs in one bit
    rec, truth = synth('A', words=[(reverb_word(0x28, 0x3da2, 0x1bf1), 300e-6)])
    w = port_words(rec)[0][0]
    ok(match_word(w, reverb_word(0x28, 0x3da3, 0x1bf1)) == [], 'a word that differs in one bit is not found on SXD')
    # 7 the sweep: 64 words classify each circuit, and a mixed case stays "?"
    for circuit in 'ABC':
        ws = []
        for k in range(16):
            n = 400_000 if circuit != 'C' else 300_000
            rec, truth = synth(circuit, seed=10 + k, words=[(reverb_word(0x11, 0x2c, 0), 150e-6 + 2.85e-6 * k)], n=n, xi=10e-9)
            ws += port_words(rec)[0]
        got, num = classify(ws)
        ok(got == circuit, f'a sweep of 16 words on circuit {circuit} is classified {got}: SCK {num["period_ns"]:.0f} ns, first edge {num["first_min_us"]:.2f} us '
                           f'+ spread {num["first_spread_us"]:.2f} us, its step spread {num["first_step_spread"]:.1f}')
    # 8 the status logic: who releases INT2
    for hold in ('read', 'f800', 'timed'):
        rec, truth = synth('A', hold=hold, n=500_000)
        w, acc = port_words(rec)
        w = w[0]
        rd = [t for t, k, c in acc if k == 'r' and c == 'F9']
        f8 = [t for t, k, c in acc if k == 'w' and c == 'F8' and t > w['t_f804']]
        rise = w['int2_rise_abs']
        who = 'read' if rise is not None and rd and abs(rise - (rd[0] - 250e-9)) < 60e-9 else 'f800' if rise is not None and f8 and abs(rise - (f8[0] - 250e-9)) < 60e-9 else 'timed'
        ok(who == hold, f'INT2 released by "{hold}" is read as "{who}" (low for {w["int2_low"] * 1e6:.1f} us)')
    # 9 a wrong-parity word: BUSY
    rec, truth = synth('A', words=[(flip(reverb_word(0x11, 0x2c, 0)), 300e-6)])
    w = port_words(rec)[0][0]
    ok(w['busy_rise'] is not None and abs(w['busy_rise'] - truth[0]['done']) < 25e-9, 'BUSY of a wrong-parity word found at the end of the transfer')
    # 10 the identity check: a right record passes, two swapped leads and two leads on one net fail
    rec, truth = synth('B')
    good, lines = ident(rec)
    ok(good, 'identity check passes on a right record')
    bad = dict(rec)
    v = rec['v'].copy()
    sw = ((v >> BIT['G']['SCK']) & 1) | (((v >> BIT['G']['/WR']) & 1) << 1)
    v &= ~np.uint16(1 << BIT['G']['SCK'] | 1 << BIT['G']['/WR'])
    v |= ((sw >> 1) & 1).astype(np.uint16) << BIT['G']['SCK'] | (sw & 1).astype(np.uint16) << BIT['G']['/WR']
    bad['v'] = v
    ok(not ident(bad)[0], 'identity check fails with the leads of SCK and /WR swapped')
    v = rec['v'].copy()
    v &= ~np.uint16(1 << BIT['G']['INT2'])
    v |= ((rec['v'] >> BIT['G']['SYNC']) & 1).astype(np.uint16) << BIT['G']['INT2']
    bad['v'] = v
    ok(not ident(bad)[0], 'identity check fails with two leads on the sync')
    v = rec['v'].copy()
    v &= ~np.uint16(1 << BIT['G']['INCK'])
    bad['v'] = v
    ok(not ident(bad)[0], 'identity check fails with the INCK lead on a low net')
    # 11 the write against the frame
    for dl, lag in ((37.5, 1), (120.2, 2), (5.0, 1)):
        c, st, sy, ind = synth_deadline(dl, lag)
        r = deadline(c, st, sy, ind)
        want = dl - lag * 128
        ok(r['n'] > 100 and abs(r['upper'] - want) < 3 * 128 / r['n'] and abs(r['span'] - 128) < 6 * 128 / r['n'], f'a planted deadline at step {dl} of the frame {lag} before: upper edge {r["upper"]:.1f} '
           f'(planted {want:.1f}), span {r["span"]:.1f} steps, {r["n"]} writes')
    rng = np.random.default_rng(5)
    for burst in (2, 5):
        t, wr, truth = 1e-3, [], []
        for k in range(12):
            for st in (True, False):
                for i in range(burst):
                    wr.append(t + i * 24.8e-6)
                truth.append((wr[-1], st))
                if burst == 5:
                    wr.append(wr[-1] + 0.45e-3)
                t = wr[-1] + (2.1e-3 if st else 2.1e-3 + LONG * 1e-6) + rng.uniform(0, 30e-6)
        got = commits(wr, burst)
        ok(len(got) >= 20 and all(any(abs(t - tt) < 1e-9 and st == ss for tt, ss in truth) for t, st in got),
           f'the commits of a toggler record with {burst} writes per state: {len(got)} of {len(truth)} named, each with its state')
    # the DR bus word of a slot, and the LCD's E pulses
    v = np.full(4000, 0x8000 ^ 0x8000, np.uint16)
    xi_ = 10e-9
    a0, z0 = int((1e-6 + 47 * STEP) / xi_), int((1e-6 + 48 * STEP) / xi_)
    v[:] = 0xffff
    v[a0:z0] = (1234 & 0xffff) ^ 0x8000
    ok(dr_word(v, xi_, 0.0, 1e-6, 47) == 1234 and dr_word(v, xi_, 0.0, 1e-6, 15) == 0x7fff, 'the DR bus word of slot 47 (1234) and the idle bus in slot 15')
    recl, _ = synth('A', n=300_000)
    vl = recl['v'].copy()
    vl &= ~np.uint16(3)
    for k in range(41):
        t0_ = 1.0e-3 + k * 40e-6
        vl[int(t0_ / 10e-9):int((t0_ + 500e-9) / 10e-9)] |= 1
        if k:
            vl[int((t0_ - 5e-6) / 10e-9):int((t0_ + 20e-6) / 10e-9)] |= 2
    lines, res = report_lcd(dict(v=vl, xi=10e-9, xo=0.0))
    ok(res.get('n') == 41 and abs(res['period'] - 40e-6) < 1e-7 and res['rs'] == [0] + [1] * 40, f'41 planted E pulses, 40 us apart, RS 0 then 1: {res.get("n")} found')
    sy = np.arange(0, 0.01, FRAME)
    r = int_phase(sy, [sy[40] + 16 * 8 * FRAME / 256, sy[90] + 23 * 8 * FRAME / 256], [sy[40] - 3e-6, sy[89] + 5e-6])
    ok(abs(r[0]['step'] - 64) < 0.01 and abs(r[1]['step'] - 92) < 0.01 and abs(r[0]['since_wr'] - (3e-6 + 64 * STEP)) < 1e-9,
       f'/INT edges planted at the slots of partial 16 and 23 are read at steps {r[0]["step"]:.1f} and {r[1]["step"]:.1f}')
    sim = os.path.join(ROOT, 'build', 'la32sim')
    if os.path.exists(sim) and os.path.exists(os.path.join(ROOT, need.path('pcm'))):
        for name, acc_, slot in (('A6', 0, 47), ('A6b', 0, 47), ('A7', 6, 15)):
            regs = la32_setup(name)
            scr = ''.join(f'w {off:x} {v:x}\n' + ('run 4000\n' if i == 13 else '') for i, (off, v) in enumerate(regs)) + 'run 3000\nout 40\n'
            r = subprocess.run([sim], input=scr, capture_output=True, text=True, cwd=ROOT)
            rows = [[int(x) for x in ln.split()] for ln in r.stdout.strip().splitlines()[-40:]]
            only = all(row[acc_] != 0 and not any(row[k] for k in range(8) if k != acc_) for row in rows)
            ok(only, f'the set-up of test {name} in the LA32 model: accumulator {acc_} (the word of slot {slot}) is never 0 in 40 frames, the seven others are 0')
        regs = la32_setup('A6')[:-2] + [(4 * 64 + 16 * 2, 0x0100), (3 * 64 + 16 * 2, 0x9134)]
        scr = ''.join(f'w {off:x} {v:x}\n' + ('run 4000\n' if i == 13 else '') for i, (off, v) in enumerate(regs)) + 'run 3000\nout 40\n'
        rows = [[int(x) for x in ln.split()] for ln in subprocess.run([sim], input=scr, capture_output=True, text=True, cwd=ROOT).stdout.strip().splitlines()[-40:]]
        ok(all(row[0] == 0 and row[4] != 0 for row in rows), 'test A6\'s other state (CTRL 0100H): the word of slot 47 is 0, side B has the square')
    else:
        print(f'     (build/la32sim or {need.path("pcm")} missing: the LA32 set-ups not checked against the model)')
    # 12 a record too coarse for the layout is refused
    try:
        need_interval(dict(xi=80e-9), 10e-9)
        ok(False, 'a record at 80 ns accepted where 10 ns is asked')
    except Refused:
        ok(True, 'a record at 80 ns refused where the layout asks for 10 ns')
    # 13 G5's level analysis on synthetic recordings: a chord-like signal (three detuned tones, a 0.3 s beat of +-3 dB) whose
    # level falls by 4 dB at G5a or at G5b and comes back at G5c; and one whose level drifts
    rate, rng = 8000, np.random.default_rng(5)
    t = np.arange(int(rate * 34)) / rate
    base = sum(np.sin(2 * np.pi * f * t) for f in (220, 277.2, 330.5)) * (1 + 0.35 * np.sin(2 * np.pi * t / 0.3))
    marks = [('G5a', 9.0, 10.5), ('G5b', 18.5, 20.0), ('G5c', 28.0, 29.5)]
    for want, at in (('stored', 'G5a'), ('dropped', 'G5b')):
        g = np.ones_like(t)
        t_mute = {m[0]: m[2] for m in marks}[at] + 0.1
        g[(t > t_mute) & (t < 28.6)] = 10 ** (-4 / 20)
        x = (base * g * 3000 + rng.normal(0, 30, len(t)))[:, None]
        v, why = g5_decide(g5_levels(x, rate, marks))
        ok(v == want, f'G5 analysis, the level falling 4 dB at {at}: {v} ({why})')
    x = (base * 3000 * 10 ** (np.minimum(t, 30) * 0.2 / 20))[:, None]          # 0.2 dB / s up, no step
    v, why = g5_decide(g5_levels(x, rate, marks))
    ok(v == 'undecided', f'G5 analysis, a level that only drifts: {v} ({why})')
    print('all passed' if not fails else f'{len(fails)} FAILED')
    return 1 if fails else 0


def need_interval(rec, most):
    if rec['xi'] > most * 1.01:
        raise Refused(f'the pods sample every {rec["xi"] * 1e9:.0f} ns, this test needs {most * 1e9:.0f} ns or less: an analog channel is on, or the time base is too long')



CIRCUITS = [   # (name, F804 -> answer in us, why)
    ('A, SCK = 4.096 MHz', 10, '40 periods of 244 ns'),
    ('A, SCK = 1.024 MHz', 39, '40 periods of 977 ns'),
    ('B, shortest', 10, 'F804 written just in front of the sync'),
    ('B, longest', 62, 'F804 written just behind the sync, the word at the frame\'s end'),
    ('C, one bit per frame', 1265, '40 frames and half a frame of waiting'),
    ('the emulator\'s default', 67, 'a guess that satisfies the firmware'),
]


def cmd_circuits(a):
    """the stock firmware in cycle mode with the port answering as each circuit would: how long the power-on program
    takes and how long the two passes of a reverb type change hold the main loop.  The status is held until read
    (measured) and --ga-fx-int sets a fixed answer time in place of the frame rule."""
    src = os.path.join(ROOT, 'fw', 'cov', 'extra', 'fxtype.txt')
    syx = os.path.join(CHDIR, 'p11.syx')
    if not os.path.exists(syx):
        raise Refused(f'{syx} is missing (the offline half of chsetup.sh: docs/tools.md)')
    print('the firmware\'s reaction if the port answers after ...   [E: cycle mode, --ga-fx-int]')
    print(f'{"circuit":26} {"answer":>8}  {"power-on program":>18}  {"per word":>9}  {"type change: the two long passes":>32}  {"words 10-10.6 s":>15}')
    with tempfile.TemporaryDirectory() as d:
        script = d + '/fxtype.txt'
        open(script, 'w').write(open(src).read().replace('build/fw-cov/p0.syx', syx))
        for name, us, why in CIRCUITS:
            r = subprocess.run([os.path.join(ROOT, 'build', 'd550emu'), '--irom', os.path.join(ROOT, need.path('irom')),
                                '--eprom', os.path.join(ROOT, need.path('eprom')), '--cycle', '--seconds', '10.7', '--adcr', '0x90',
                                '--midi-in', script, '--ga-fx-int', str(us), '--mark', 'L:243D', '--mark-log', d + '/p.txt',
                                '--watch', 'F804:w', '--watch-log', d + '/w.txt'], cwd=ROOT, capture_output=True, text=True)
            marks = [float(x.split()[0]) for x in open(d + '/p.txt')]
            wr = [(float(x.split()[0]), x.split()[4]) for x in open(d + '/w.txt')]
            boot = [t for t, pc in wr if pc == 'B4:AEFF'][:127]          # reverb_update's 127 words of the set-up
            m = np.array(marks)
            passes = np.diff(m)[(m[:-1] > 10.0e6) & (m[:-1] < 10.65e6)]
            long2 = sorted(passes)[-2:]
            nw = sum(1 for t, pc in wr if 10.0e6 < t < 10.65e6)
            print(f'{name:26} {us:6d} us  {(boot[-1] - boot[0]) / 1e3:15.1f} ms  {(boot[-1] - boot[0]) / (len(boot) - 1):6.0f} us  '
                  f'{long2[0] / 1e3:14.1f} ms {long2[1] / 1e3:8.1f} ms  {nw:15d}   ({why})')



# ---- reading a record of layout G / L ----------------------------------------------------------------------------------------
def report_port(rec, expect=None, lay='G'):
    """what a record says, word by word, in the terms of the candidate circuits; expect = [five bytes] per word, in order, for SXD"""
    words, acc = port_words(rec, lay)
    out = []
    rd = [t for t, k, c in acc if k == 'r' and c == 'F9']
    for n, w in enumerate(words):
        f8 = [t for t, k, c in acc if k == 'w' and c == 'F8' and t > w['t_f804']]
        out.append(f'word {n}: F804 written at step {w["f804_step"]:.1f} of its frame (frame {w["frame"] * 1e6:.3f} us)')
        if w.get('period'):
            out.append(f'  SCK: {w["n_rise"]} rising / {w["n_fall"]} falling edges, rests {"high" if w["idle"] else "low"}, period {w["period"] * 1e9:.0f} ns'
                       f' ({w["gaps"]} gaps), first edge {w["first"] * 1e6:.3f} us behind F804 at step {w["first_step"]:.1f}, last {w["last"] * 1e6:.3f} us at step {w["last_step"]:.1f}')
            if w.get('sxd_delay') is not None:
                out.append(f'  SXD changes behind the {"rising" if w["sxd_after_rise"] > w["sxd_after_fall"] else "falling"} edge of SCK '
                           f'({w["sxd_after_rise"]} changes behind a rising, {w["sxd_after_fall"]} behind a falling edge; median {w["sxd_delay"] * 1e9:.0f} ns): '
                           f'valid at the {"falling" if w["sxd_after_rise"] > w["sxd_after_fall"] else "rising"} edge')
            if expect and n < len(expect):
                hits = match_word(w, expect[n])
                if hits:
                    for h in hits[:4]:
                        out.append(f'  SXD: the word, {h["bytes"]}, {h["bits"]}, {"inverted" if h["inverted"] else "true"}, valid {h["sampled"]}, from clock {h["offset"]}')
                else:
                    out.append('  SXD: the word is NOT on the line in any of the 8 orders at either edge: raw bits at the rising edges: '
                               + ''.join(map(str, w['bits_rise_before'])))
        else:
            out.append(f'  SCK: {w["n_rise"]} edges: no clock behind this word')
        if w['int2_fall'] is not None:
            rel = '?'
            if w['int2_rise_abs'] is not None:
                r_ = w['int2_rise_abs']
                near = lambda ts: any(-0.4e-6 < r_ - t < 0.3e-6 for t in ts)
                rel = 'at the read of F9xx' if near(rd) else 'at a write of F8xx' if near(f8) else 'by itself (no strobe within 0.4 us)'
            out.append(f'  INT2: falls {w["int2_fall"] * 1e6:.3f} us behind F804 at step {w["int2_fall_step"]:.1f}, {w["int2_falls"]} falling edge(s); '
                       + (f'low for {w["int2_low"] * 1e6:.1f} us, released {rel}' if w['int2_low'] is not None else 'still low at the end of the record'))
        else:
            out.append('  INT2: no edge behind this word')
        if w['busy_rise'] is not None:
            b_ = w['busy_fall_abs']
            near = lambda ts: b_ is not None and any(-0.4e-6 < b_ - t < 0.3e-6 for t in ts)
            out.append(f'  BUSY: rises {w["busy_rise"] * 1e6:.3f} us behind F804; ' + ('falls at the read of F9xx' if near(rd) else 'falls at a write of F8xx' if near(f8)
                       else 'falls by itself' if b_ is not None else 'still high at the end of the record'))
        else:
            out.append('  BUSY: no edge')
        out.append(f'  ERCL: {len(w["ercl"])} edges at ' + ' '.join(f'{t * 1e6:.2f}' for t in w['ercl'][:12]) + ' us from F804' if w['ercl'] else '  ERCL: no edge')
    lone = [t for t, k, c in acc if k == 'w' and c == 'F8']
    out.append(f'{len(lone)} writes to F8xx, {len(rd)} reads of F9xx, {len(words)} words in the record')
    return out, words


def report_lcd(rec):
    """the E pulses of a send: how many, how far apart, RS at each, and INT2"""
    v, xi, xo, b = rec['v'], rec['xi'], rec['xo'], BIT['L']
    eu, ed = edges(v, b['E'])
    acc = accesses(rec, 'L')
    wr = [t for t, k, c in acc if k == 'w' and c == 'F8']
    out = []
    if not len(eu) or not wr:
        return ['no E pulse or no write in the record'], {}
    t_start = wr[-1] if len(wr) else 0
    cand = [t for t in wr if t < xo + eu[0] * xi]
    t_start = cand[-1] if cand else wr[0]
    per = np.diff(eu) * xi
    rs = [int((int(v[k + 1]) >> b['RS']) & 1) for k in eu]
    iu, idn = edges(v, b['INT2'])
    f = idn[xo + idn * xi > t_start]
    res = dict(n=len(eu), first=xo + eu[0] * xi - t_start, period=float(np.median(per)) if len(per) else None,
               width=float(np.median((ed[ed > eu[0]][:len(eu)] - eu[:len(ed[ed > eu[0]])]) * xi)) if len(ed[ed > eu[0]]) else None,
               int2=(xo + f[0] * xi - t_start) if len(f) else None, rs=rs)
    out.append(f'{res["n"]} E pulses; the first {res["first"] * 1e6:.2f} us behind the write of F87F; period ' + (f'{res["period"] * 1e6:.2f} us' if res['period'] else '-')
               + (f' (min {per.min() * 1e6:.2f}, max {per.max() * 1e6:.2f})' if len(per) else '') + (f'; E high for {res["width"] * 1e9:.0f} ns' if res['width'] else ''))
    out.append('RS at the pulses: ' + ''.join(map(str, rs)) + '   (0 = instruction, 1 = data)')
    out.append(f'INT2 falls {res["int2"] * 1e6:.2f} us behind F87F = {(res["int2"] - res["first"]) / res["period"]:.2f} periods behind the first pulse' if res['int2'] and res['period']
               else 'INT2: no falling edge behind the send' if res['int2'] is None else f'INT2 falls {res["int2"] * 1e6:.2f} us behind F87F')
    return out, res


def dr_word(v, xi, xo, t_sync, slot, width=0.5):
    """the 16 pods (DR8-DR23) in the middle `width` of a slot of the frame that starts at t_sync: the value seen most
    often there, as a signed word (the top bit is inverted on the bus [D]), or None if the slot is not in the record"""
    a = int(round((t_sync + (slot + 0.5 - width / 2) * STEP - xo) / xi))
    z = int(round((t_sync + (slot + 0.5 + width / 2) * STEP - xo) / xi))
    if a < 0 or z >= len(v) or z <= a:
        return None
    vals, cnt = np.unique(v[a:z + 1], return_counts=True)
    w = int(vals[np.argmax(cnt)]) ^ 0x8000
    return w - 0x10000 if w & 0x8000 else w


# ---- the bench (needs a granted slot; nothing below this line was run in the preparation session) -----------------------
TRIG_F8 = '1100' + 'X' * 12        # D15 ... D0: A13 = A12 = 1, A9 = A8 = 0; the edge is /WR rising: the first write to F8xx
SCALE = {'G1': 5e-4, 'G8': 5e-3, 'G9': 5e-4, 'L2': 5e-4, 'G6': 1e-3, 'G3c': 5e-3, 'G3a': 1e-3}   # s / div; default 2e-4 (pods at 4 ns)
NEED = {'default': 10e-9, 'G8': 100e-9, 'G3c': 100e-9}


def _mso():
    from mso import MSO
    return MSO()


EMU_HOST = None    # run --emu-host: dict(session=FILE, call=S): the bench path against build/d550emu instead of the Pi


def emu_host_start(session, setup):
    """a fresh emulator session for `run --emu-host`: the monitor from reset, and with setup 'chsetup' the monitor
    commands of chsetup.sh's last line queued in front (the LA32's first second, P0.3 low around the configuration
    word, the patch's effect words, the chord): the same strings, so the tests meet a sounding chord as on the bench"""
    global EMU_HOST
    if os.path.exists(session):
        os.remove(session)
    EMU_HOST = dict(session=session, call=None)
    if setup == 'chsetup':
        la, fx = os.path.join(CHDIR, 'chord.la32'), os.path.join(CHDIR, 'chord_fx.txt')
        for c in (f'la32 {la} --from 0 --to 1.0', 'write 0xFF00 20', 'poke F800=00 F801=80 F802=FE F803=FF F804=7F', 'write 0xFF00 28',
                  f'fx {fx}', f'la32 {la} --from 13.0 --to 14.5'):
            _remon(c, queue=True)


def _remon(args, timeout=120, queue=False):
    if EMU_HOST is not None:
        cmd = [sys.executable, cpuroot.cpu('fw', 'remon', 'remon.py'), '--emu', '--emu-session', EMU_HOST['session']]
        if queue:
            cmd.append('--emu-queue')
        if EMU_HOST['call'] is not None:
            cmd += ['--emu-call-time', f'{EMU_HOST["call"]:g}']
        env = dict(os.environ, SYS_EMU_ARGS=(os.environ.get('SYS_EMU_ARGS', '') + ' --cycle').strip())
        r = subprocess.run(cmd + args.split(), capture_output=True, text=True, timeout=3600, env=env)
        if r.returncode:
            raise RuntimeError('monitor (emulator): ' + (r.stdout + r.stderr).strip())
        return r.stdout.strip()
    import benchhost
    r = subprocess.run(benchhost.SSH + [f'python3 remon.py --dev {benchhost.MIDI} ' + args], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError('monitor: ' + (r.stdout + r.stderr).strip() + '\n  -> record where the CPU runs (cpubus.py where -o DIR) before any reload; check the supply and reset leads; '
                           'then load the monitor EPROM again and set the chips up again')
    return r.stdout.strip()


def setup_pods(m, scale, trig='f8', pos=None):
    """pods only (an analog channel on makes the pods eight times slower), the trigger on a pod"""
    import time
    for i in range(16):
        m.w(f':DIGital{i}:DISPlay ON')
    for c in (1, 2, 3, 4):
        m.w(f':CHANnel{c}:DISPlay OFF')
    cmds = [':ACQuire:MODE RTIMe', ':ACQuire:TYPE NORMal', ':POD1:THReshold TTL', ':POD2:THReshold TTL', ':TRIGger:SWEep NORMal']
    if trig == 'f8':
        cmds += [':TRIGger:MODE PATTern', ':TRIGger:PATTern:FORMat ASCii', f':TRIGger:PATTern "XXXX{TRIG_F8}",DIGital{BIT["G"]["/WR"]},POSitive']
    else:                                               # ('edge', pod, 'NEGative' | 'POSitive')
        cmds += [':TRIGger:MODE EDGE', f':TRIGger:EDGE:SOURce DIGital{trig[1]}', f':TRIGger:EDGE:SLOPe {trig[2]}']
    cmds += [f':TIMebase:SCALe {scale}', ':TIMebase:REFerence LEFT', f':TIMebase:POSition {-scale if pos is None else pos}']   # the trigger one division in
    for c in cmds:
        m.w(c)
    time.sleep(0.3)


def grab(m, timeout=20.0):
    import time
    end = time.time() + timeout
    while int(m.q(':OPERegister:CONDition?')) & 8:
        if time.time() > end:
            raise RuntimeError('the scope did not trigger: is the /WR lead on CPU pin 54, A12 / A13 on 47 / 48? (`gabench.py ident G`)')
        time.sleep(0.1)
    p1, xi, xo, _ = m.wave('POD1')
    time.sleep(0.2)
    p2, _, _, _ = m.wave('POD2')
    return dict(v=p1.astype(np.uint16) | (p2.astype(np.uint16) << 8), xi=xi, xo=xo)


def load_list(q):
    code = open(PROG, 'rb').read().rstrip(b'\0')
    _remon('write 0xC000 ' + ' '.join(f'{x:02X}' for x in code))
    lst = q.bytes()
    for i in range(0, len(lst), 256):
        _remon(f'write 0x{LIST + i:04X} ' + ' '.join(f'{x:02X}' for x in lst[i:i + 256]))


def parse_read(txt, addr, n):
    """remon.py read's lines 'ADDR: b0 b1 ... b15' -> n bytes from addr; every line's address is checked"""
    out = b''
    for line in txt.splitlines():
        m = re.fullmatch(r'([0-9A-F]{4}): ((?:[0-9A-F]{2} ?)+)', line.strip())
        if not m:
            raise RuntimeError(f'monitor read: not a data line: {line!r}')
        if int(m.group(1), 16) != addr + len(out):
            raise RuntimeError(f'monitor read: line for {m.group(1)}, {addr + len(out):04X} expected')
        out += bytes.fromhex(m.group(2))
    if len(out) != n:
        raise RuntimeError(f'monitor read: {len(out)} bytes, {n} asked for')
    return out


def read_log(q):
    """the log in one monitor command (the monitor's host splits it into 64-byte requests itself)"""
    n = len(q.log)
    return parse_read(_remon(f'read 0x{LOG:04X} {n}'), LOG, n) if n else b''


def call_time(q):
    """seconds the called list may run, as emu() gives the emulator"""
    return q.time * 1.3 + 0.03 * (1 + len(q.bytes()) // 50) + len(q.log) * 20e-6 + 0.05


def cmd_run(a):
    """one test on the instrument: the scope armed, the list run, the record and the log stored and read"""
    import time
    out = a.out or os.path.join(ROOT, 'assets', 'captures', 'ga-la32')
    os.makedirs(out, exist_ok=True)
    name = a.test
    if a.emu_host and not a.noscope:
        sys.exit('--emu-host runs the list and its log only: give --noscope')
    if name == 'G8':
        return run_g8(a, out)
    if name in LA32_SETUP:
        la32_setup_run(name)
        return run_toggle(a, out)
    if TESTS[name][0] == 'A' and not a.noscope:
        return run_la32(a, out)
    layout, build, title = TESTS[name]
    q = build(a)
    print(f'{name}: {title}')
    if a.emu_host:
        emu_host_start(os.path.join(out, name + '.session'), a.emu_host)
        EMU_HOST['call'] = call_time(q)
    m = None
    if layout in ('G', 'L') and not a.noscope:
        m = _mso()
        setup_pods(m, a.scale or SCALE.get(name, 2e-4))
    load_list(q)
    if m:
        m.w(':SINGle')
        time.sleep(0.5)
    end = _remon('--timeout %d call 0xC000' % max(5, int(q.time * 2 + 5)))
    rec = grab(m) if m else None
    log = read_log(q)
    if len(log) != len(q.log):
        raise RuntimeError(f'{len(log)} log bytes read, {len(q.log)} expected ({end})')
    for line in describe(log, q):
        print('  ' + line)
    if rec is not None:
        need_interval(rec, NEED.get(name, NEED['default']))
        np.savez_compressed(os.path.join(out, name + '.npz'), v=rec['v'], xi=rec['xi'], xo=rec['xo'], log=np.frombuffer(log, np.uint8),
                            lst=np.frombuffer(q.bytes(), np.uint8), layout=layout, test=name)
        for line in (report_lcd(rec)[0] if layout == 'L' else report_port(rec, expect_of(name), layout)[0]):
            print('  ' + line)
    json.dump(dict(test=name, log=log.hex(), text=q.text, ta=a.ta, tl=a.tl), open(os.path.join(out, name + '.json'), 'w'), indent=1)


def expect_of(name):
    """the words a test sends, in order, for the SXD decoder"""
    try:
        b = fxword(0x11)
    except Refused:
        return None
    return {'G1': [b], 'G2': [b] * 64, 'G3a': [b], 'G3b': [b], 'G3c': [b], 'G3d': [b, fxword(0x31)], 'G4': [flip(b), b], 'G4b': [flip(b), b],
            'G6': [[0] * 5] * 3, 'G6b': [b], 'G10': [b, b]}.get(name)


def run_g8(a, out):
    """the configuration word, exactly as chsetup.sh sends it (three monitor commands); the record starts at INCK's fall.
    Run it right after the monitor was loaded (the chip in its 129-step frame)."""
    import time
    m = _mso()
    setup_pods(m, 5e-3, trig=('edge', BIT['G']['INCK'], 'NEGative'), pos=-5e-3)
    m.w(':SINGle')
    time.sleep(0.5)
    print(_remon('write 0xFF00 20'))
    print(_remon('poke F800=00 F801=80 F802=FE F803=FF F804=7F'))
    print(_remon('write 0xFF00 28'))
    rec = grab(m)
    need_interval(rec, NEED['G8'])
    np.savez_compressed(os.path.join(out, 'G8.npz'), v=rec['v'], xi=rec['xi'], xo=rec['xo'], layout='G', test='G8')
    for line in report_g8(rec):
        print('  ' + line)


def report_g8(rec):
    """the frame's period before, during and after INCK low, and where it changes"""
    v, xi, xo, b = rec['v'], rec['xi'], rec['xo'], BIT['G']
    su, sd = edges(v, b['SYNC'])
    iu, idn = edges(v, b['INCK'])
    t = xo + sd * xi
    per = np.diff(t)
    out = []
    if not len(idn) or len(per) < 20:
        return ['no INCK edge or no sync in the record']
    t_fall = xo + idn[0] * xi
    t_rise = xo + iu[iu > idn[0]][0] * xi if len(iu[iu > idn[0]]) else None
    out.append(f'INCK low from {t_fall * 1e3:.3f} ms' + (f' to {t_rise * 1e3:.3f} ms ({(t_rise - t_fall) * 1e3:.2f} ms)' if t_rise else ' to the end of the record'))
    long_ = per > FRAME * (1 + 0.5 / 128)
    out.append(f'frames of 129 steps: {int(long_.sum())} of {len(per)}; the first frame of 128 steps starts at '
               + (f'{t[np.flatnonzero(~long_)[0]] * 1e3:.4f} ms' if (~long_).any() else '- (none)')
               + (f'; the last of 129 at {t[np.flatnonzero(long_)[-1]] * 1e3:.4f} ms' if long_.any() else ''))
    words, acc = port_words(rec)
    for w in words:
        out.append(f'word: F804 at {w["t_f804"] * 1e3:.4f} ms, INT2 ' + (f'{w["int2_fall"] * 1e6:.1f} us behind it' if w['int2_fall'] is not None else 'no edge')
                   + f', {w["n_rise"]} clocks')
    if (~long_).any() and t_rise:
        t128 = t[np.flatnonzero(~long_)[0]]
        out.append('the frame changes ' + (f'{(t128 - words[0]["t_f804"]) * 1e6:.1f} us behind the word\'s F804, with INCK still low' if words and t128 < t_rise
                                           else f'{(t128 - t_rise) * 1e6:.1f} us behind INCK\'s rising edge'))
    return out




def int_phase(sync, ints, wrs, period=None):
    """layout A, tests A1-A4: for every falling edge of the LA32\'s /INT its step in the frame (after the sync\'s
    falling edge) and the time since the last /WR strobe in front of it"""
    sync, wrs = np.asarray(sync), np.asarray(wrs)
    period = period or float(np.median(np.diff(sync)))
    out = []
    for t in ints:
        k = np.searchsorted(sync, t, side='right') - 1
        if k < 0:
            continue
        w = wrs[wrs < t]
        out.append(dict(t=float(t), step=float((t - sync[k]) / (period / 128)), since_wr=float(t - w[-1]) if len(w) else None,
                        wr_step=float(((w[-1] - sync[np.searchsorted(sync, w[-1], side='right') - 1]) / (period / 128))) if len(w) and w[-1] > sync[0] else None))
    return out


def analog_edges(m, ch, thr=1.4):
    """(times of the rising edges, times of the falling edges) of an analog channel"""
    m.w(':WAVeform:UNSigned 1')
    d, axi, axo, pre = m.wave(f'CHANnel{ch}')
    hi = ((d.astype(float) - float(pre[9])) * float(pre[7]) + float(pre[8])) > thr
    e = np.flatnonzero(np.diff(hi.astype(np.int8)))
    t = axo + (e + 1) * axi
    return t[hi[e + 1]], t[~hi[e + 1]]


def run_la32(a, out):
    """tests A1-A4 (layout A): the list and its log, and one record around the first falling edge of /INT (CH3) with
    the sync (CH1) and /WR (CH2): the step of the frame at which /INT falls and rises"""
    import time
    name = a.test
    q = TESTS[name][1](a)
    m = _mso()
    for c in (1, 2, 3):
        for x in ('DISPlay ON', 'COUPling DC', 'BWLimit OFF', 'SCALe 1', 'OFFSet 2.5'):
            m.w(f':CHANnel{c}:{x}')
    for c in (':CHANnel4:DISPlay OFF', ':ACQuire:MODE RTIMe', ':TRIGger:SWEep NORMal', ':TRIGger:MODE EDGE', ':TRIGger:EDGE:SOURce CHANnel3',
              ':TRIGger:EDGE:LEVel 1.5', ':TRIGger:EDGE:SLOPe NEGative', ':TIMebase:SCALe 2e-4', ':TIMebase:REFerence LEFT', ':TIMebase:POSition -4e-4'):
        m.w(c)
    load_list(q)
    m.w(':SINGle')
    time.sleep(0.5)
    _remon('--timeout 30 call 0xC000')
    log = read_log(q)
    for line in describe(log, q):
        print('  ' + line)
    while int(m.q(':OPERegister:CONDition?')) & 8:
        time.sleep(0.1)
    sr, sf = analog_edges(m, 1)
    wr_, wf = analog_edges(m, 2)
    ir, if_ = analog_edges(m, 3)
    res = int_phase(sf, if_, wr_)
    rise = int_phase(sf, ir, wr_)
    json.dump(dict(test=name, log=log.hex(), fall=res, rise=rise, sync=sf.tolist(), wr=wr_.tolist()), open(os.path.join(out, name + '.json'), 'w'))
    for r in res:
        print(f'  /INT falls at step {r["step"]:.1f} of its frame' + (f', {r["since_wr"] * 1e6:.1f} us behind a write at step {r["wr_step"]:.1f}' if r['since_wr'] is not None and r['wr_step'] is not None else ''))
    for r in rise:
        print(f'  /INT rises {r["since_wr"] * 1e9:.0f} ns behind a write strobe\'s end' if r['since_wr'] is not None else '  /INT rises with no write in front')


def run_toggle(a, out):
    """tests A6 / A6b / A7 (layout A): records of 10 ms with the sync on CH1 and /WR on CH2, the pods on DR8-DR23; per
    commit the first frame whose word shows the new state; the deadline as chwr.py found the chorus chip\'s"""
    import time
    name = a.test
    q = TESTS[name][1](a)
    slot, burst = (47, 2) if name.startswith('A6') else (0x13 + 2, 5)
    m = _mso()
    for i in range(16):
        m.w(f':DIGital{i}:DISPlay ON')
    for c in (1, 2):
        for x in ('DISPlay ON', 'COUPling DC', 'BWLimit OFF', 'SCALe 1', 'OFFSet 2.5'):
            m.w(f':CHANnel{c}:{x}')
    for c in (':CHANnel3:DISPlay OFF', ':CHANnel4:DISPlay OFF', ':ACQuire:MODE RTIMe', ':POD1:THReshold TTL', ':POD2:THReshold TTL', ':TRIGger:SWEep NORMal',
              ':TRIGger:MODE EDGE', ':TRIGger:EDGE:SOURce CHANnel2', ':TRIGger:EDGE:LEVel 1.5', ':TRIGger:EDGE:SLOPe NEGative', ':TRIGger:HOLDoff 200e-6',
              ':TIMebase:SCALe 1e-3', ':TIMebase:REFerence LEFT', ':TIMebase:POSition -1e-3'):
        m.w(c)
    load_list(q)
    us, n_bad, wins = [], 0, []
    for rnd in range(a.rounds):
        m.w(':SINGle')
        time.sleep(0.4)
        _remon('--timeout 30 call 0xC000')
        rec = grab(m)
        need_interval(rec, 100e-9)
        an = {}
        for c in (1, 2):
            m.w(':WAVeform:UNSigned 1')
            d, axi, axo, pre = m.wave(f'CHANnel{c}')
            volts = (d.astype(float) - float(pre[9])) * float(pre[7]) + float(pre[8])
            hi = volts > 1.4
            e = np.flatnonzero(np.diff(hi.astype(np.int8)))
            an[c] = (axo + (e + 1) * axi, hi[e + 1])
        sync = an[1][0][~an[1][1]]                       # falling edges of /LOAD
        wr = an[2][0][an[2][1]]                          # rising edges of /WR
        cm = commits(wr, burst)
        ind = [None if (w := dr_word(rec['v'], rec['xi'], rec['xo'], t, slot)) is None else (w != 0) for t in sync]
        if len(cm) >= 2 and len(sync) > 100:
            r = deadline([t for t, st in cm], [st for t, st in cm], sync, ind)
            us += list(r['u'])
            n_bad += r['bad']
        wins.append(dict(sync=sync.tolist(), wr=wr.tolist(), ind=ind))
        print(f'  round {rnd}: {len(cm)} commits, {len(us)} placed so far', flush=True)
    json.dump(dict(test=name, u=us, bad=n_bad, win=wins), open(os.path.join(out, name + '.json'), 'w'))
    if len(us) >= 8:
        u = np.array(us)
        print(f'{name}: {len(u)} commits; u from {u.min():.1f} to {u.max():.1f} steps (span {u.max() - u.min():.1f}); a write up to step '
              f'{u.max() % 128:.1f} of a frame acts {int(np.ceil(-u.max() / 128))} frame(s) later in the word of slot {slot}; known to {128 / len(u):.1f} steps; {n_bad} not placed')


LA32_SETUP = {   # monitor pokes in front of a toggle test: every partial silent, one square partial sounding, as
    # sweep2.py sets its cases up [D]; checked with build/la32sim: CTRL 0107H = output 0 side A (the word of slot 47),
    # 0100H = output 0 side B (slot 111), 0110H = output 2 side B (slot 15: "lower partial 2", the reverb chip\'s c10 input).
    # Partial 24 would follow partial 16\'s reset (1C1 = E1H) and stay silent: the leaders 16 ... 23 are used
    'A6': (16, 0x0107), 'A6b': (23, 0x0107), 'A7': (16, 0x0110)}


def la32_setup(name):
    p, ctrl = LA32_SETUP[name]
    regs = [(0x1c0, 0xe155), (0x1c2, 0x6000)]
    regs += [(5 * 64 + (g + k) * 2, v) for g in (0, 8, 16, 24) for k, v in ((0, 0x8000), (1, 0x8000), (2, 0xf236))]
    for x in range(32):
        regs += [(0 * 64 + x * 2, 0x00ff), (2 * 64 + x * 2, 0x00ff)]
    regs += [(3 * 64 + p * 2, 0xffff), (0 * 64 + p * 2, 0xff7f), (2 * 64 + p * 2, 0xff7f), (1 * 64 + p * 2, 0x8000), (4 * 64 + p * 2, ctrl),
             (3 * 64 + p * 2, 0x9134)]
    return regs


def la32_setup_run(name):
    pairs = []
    for off, v in la32_setup(name):
        pairs += [(la32_addr(off), v & 255), (la32_addr(off | 1), v >> 8)]
    for i in range(0, len(pairs), 48):
        _remon('poke ' + ' '.join(f'{a_:04X}={v:02X}' for a_, v in pairs[i:i + 48]))


def cmd_ident(a):
    """the identity check of a layout, right after it is wired: test G1 (or L1) is run and its record judged"""
    a.test_layout = a.test
    a.test = {'G': 'G1', 'L': 'L1'}.get(a.test)
    if a.test is None:
        sys.exit('layout A: the identity check is `rvprobe.py la32 ident 4` (the four LA32 words against the tone input writes) '
                 'and the three analog channels by `gabench.py run A1`')
    cmd_run(a)
    rec = dict(np.load(os.path.join(a.out or os.path.join(ROOT, 'assets', 'captures', 'ga-la32'), a.test + '.npz')))
    rec = dict(v=rec['v'], xi=float(rec['xi']), xo=float(rec['xo']))
    good, lines = ident(rec, 'G')
    print('\n'.join(lines))
    print('identity check: ' + ('passed' if good else 'FAILED: do not go on'))
    return 0 if good else 1


def cmd_decode(a):
    z = np.load(a.test)
    rec = dict(v=z['v'], xi=float(z['xi']), xo=float(z['xo']))
    name, layout = str(z['test']), str(z['layout'])
    lines = report_g8(rec) if name == 'G8' else report_lcd(rec)[0] if layout == 'L' else report_port(rec, expect_of(name), layout)[0]
    print('\n'.join(lines))



def cmd_emuall(a):
    """every list through the emulator in cycle mode (the log's length is checked by emu()), and test G8's three
    monitor commands; one line per test"""
    bad = 0
    for t, (layout, build, title) in TESTS.items():
        q = build(a)
        try:
            log, acc = emu(q, ga=a.ga)
            rows = [f for f in acc if len(f) >= 5 and f[4].startswith('R:C0')]
            print(f'ok   {t:4} {len(rows):4d} device accesses, {len(log):4d} log bytes   {title}')
        except Exception as e:
            bad += 1
            print(f'FAIL {t:4} {e}')
    with tempfile.TemporaryDirectory() as d:                 # G8: as chsetup.sh: P0 = 20H, the word through poke, P0 = 28H
        pre = [remon.q_write(0xff00, [0x20]), remon.q_poke([(0xf800, 0x00), (0xf801, 0x80), (0xf802, 0xfe), (0xf803, 0xff), (0xf804, 0x7f)]),
               remon.q_write(0xff00, [0x28])]
        log, acc = emu(Seq(), ga=a.ga, pre=pre, extra=['--fx-log', d + '/fx.txt'])
        fx = [x.split()[1:] for x in open(d + '/fx.txt') if ' reverb ' in x]
        good = ['reverb', '00', '80', 'FE', 'FF', '7F'] in fx
        bad += not good
        print(('ok   ' if good else 'FAIL ') + 'G8   the configuration word through the monitor, P0.3 low around it (the emulator\'s effect log has the word: %s)' % good)
    # a refused word reaches no model (bench G5a: dropped); the emulator's --bus-log lists the words taken (F) and the
    # answers armed (X)
    with tempfile.TemporaryDirectory() as d:
        seen = {}
        for t in ('G5a', 'G5b'):
            emu(TESTS[t][1](a), ga=a.ga, extra=['--bus-log', d + '/bus.txt'])
            ev = [x.split() for x in open(d + '/bus.txt')]
            seen[t] = (sum(1 for f in ev if f[0] == 'F' and f[3] == '36'), [f[2] for f in ev if f[0] == 'X'])
        good = seen == {'G5a': (0, ['1']), 'G5b': (1, ['2'])}
        bad += not good
        print(('ok   ' if good else 'FAIL ') + 'G5   the wrong-parity word of G5a is answered 01H and taken by no model, '
              'G5b\'s word 02H and taken (words taken for step 36, answers: %s)' % seen)
    print('all lists run' if not bad else f'{bad} FAILED')
    return 1 if bad else 0


# ---- G5 by audio: the upper output's level through the bench's audio path ------------------------------------------------
G5_RATE, G5_GAP, G5_WIN = 48000, 8.0, 3.0   # Hz; s between the three runs; s of each RMS window (the chord's level swings
#                                             by about +-3 dB per 0.25 s with its chorus and beating [E: the emulator's WAV])
G5_MIN_STEP = 3.0                           # dB: the control (G5b or G5c) must move the level by this much at least


def rms_db(x, rate, t0, t1):
    """RMS in dB full scale of channels x[:, k] (summed power over the channels) between t0 and t1 s"""
    a, b = int(round(t0 * rate)), int(round(t1 * rate))
    if a < 0 or b > len(x) or b <= a:
        raise RuntimeError(f'window {t0:.2f}-{t1:.2f} s outside the recording ({len(x) / rate:.2f} s)')
    seg = x[a:b].astype(np.float64)
    return float(10 * np.log10(np.mean(np.sum(seg ** 2, axis=1)) + 1e-30))


def g5_levels(x, rate, marks):
    """marks = [(test, t_start, t_end)] in s of the recording: the RMS over G5_WIN s before each run (ending 0.2 s in
    front of it) and after it (starting 0.3 s behind it), the step, and the spread inside each window (its 1 s parts:
    the level's own wobble, which a step must exceed)"""
    out = []
    for name, t0, t1 in marks:
        b0, b1 = t0 - 0.2 - G5_WIN, t0 - 0.2
        a0, a1 = t1 + 0.3, t1 + 0.3 + G5_WIN
        before, after = rms_db(x, rate, b0, b1), rms_db(x, rate, a0, a1)
        n = int(G5_WIN)
        wob = max(np.ptp([rms_db(x, rate, w0 + k * G5_WIN / n, w0 + (k + 1) * G5_WIN / n) for k in range(n)]) for w0 in (b0, a0))
        out.append(dict(test=name, before=before, after=after, step=after - before, wobble=float(wob)))
    return out


def g5_decide(lv):
    """the three runs' steps -> 'dropped' (only G5b mutes), 'stored' (G5a mutes already, G5b changes nothing), or
    'undecided' with the reason.  G5c restores the patch's word in both cases: its rise D is the size of the effect
    (at least G5_MIN_STEP).  The level ends where it started, so the two falls a (G5a) and b (G5b) must add up to D
    (within D / 4 or the wobble); then a step counts when it is beyond D / 2, 'no change' when within D / 4 or the wobble"""
    st = {r['test']: r['step'] for r in lv}
    wob = max(r['wobble'] for r in lv)
    D = st['G5c']
    a, b = -st['G5a'], -st['G5b']
    tol = max(D / 4, wob)
    txt = f'G5a {-a:+.1f} dB, G5b {-b:+.1f} dB, G5c {D:+.1f} dB (wobble {wob:.1f} dB)'
    if D < G5_MIN_STEP:
        return 'undecided', txt + f': G5c restores less than {G5_MIN_STEP} dB: the upper output is not seen in the level'
    if abs(a + b - D) > tol:
        return 'undecided', txt + ': the two falls do not add up to the restore (the level drifted: look at the recording)'
    if a > D / 2 and abs(b) < tol:
        return 'stored', txt + ': the refused word is in force'
    if abs(a) < tol and b > D / 2:
        return 'dropped', txt + ': the refused word is not in force'
    return 'undecided', txt + ': neither pattern (look at the recording)'


def g5_report(lv):
    lines = [f'  {r["test"]}: {r["before"]:6.1f} dB before, {r["after"]:6.1f} dB after, step {r["step"]:+5.1f} dB '
             f'(wobble {r["wobble"]:.1f} dB)' for r in lv]
    v, why = g5_decide(lv)
    return lines + [f'G5: {v}: {why}']


def g5_emu(a, out):
    """G5a, G5b, G5c in the emulator behind chsetup.sh's monitor commands (fast mode: the level only), the WAV written
    and judged as the bench's recording is.  The emulator's reverb port drops a word with even parity, as the D-550
    does (model/emu/d550.cpp), so this run must say 'dropped'; it tries the recording's analysis, it predicts nothing.  The marks
    are the emulated seconds of the call requests (the list is in the RAM by then)"""
    pre = []
    la, fx = os.path.join(CHDIR, 'chord.la32'), os.path.join(CHDIR, 'chord_fx.txt')
    m = remon.Monitor(None)

    class Q:                                               # collect the requests Monitor.poke would send
        def xfer(self, reqs):
            pre.extend(reqs)
            return [(remon.POKE + 0x40, bytes(8))] * len(reqs)
    m.t = Q()
    m.poke(remonchips.la32_pairs(la, 0, 1.0))
    pre += [remon.q_write(0xff00, [0x20])]
    m.poke([(0xf800, 0), (0xf801, 0x80), (0xf802, 0xfe), (0xf803, 0xff), (0xf804, 0x7f)])
    pre += [remon.q_write(0xff00, [0x28])]
    m.poke(remonchips.fx_pairs(fx))
    m.poke(remonchips.la32_pairs(la, 13.0, 14.5))
    code = open(PROG, 'rb').read().rstrip(b'\0')
    reqs = [(r, None) for r in pre]
    reqs += [(remon.q_write(CODE + i, code[i:i + 64]), None) for i in range(0, len(code), 64)]
    reqs += [(remon.q_write(LIST, Seq().bytes()), None), (remon.q_call(CODE), G5_GAP)]     # a quiet stretch: the empty list
    calls = []
    for name in ('G5a', 'G5b', 'G5c'):
        lst = TESTS[name][1](a).bytes()
        reqs += [(remon.q_write(LIST + i, lst[i:i + 64]), None) for i in range(0, len(lst), 64)]
        calls.append(len(reqs))
        reqs.append((remon.q_call(CODE), G5_GAP))                     # the next request G5_GAP s behind the call
    wav = os.path.join(out, 'G5_emu.wav')
    e = remon.Emulator(extra=['--fast', '--wav', wav])       # the fast mode, as this run was made (not the default)
    got = e._run(reqs)
    import wave
    with wave.open(wav) as w:
        rate, nch = w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), '<i2').reshape(-1, nch)
    marks = [(n, e.sched[c], e.sched[c] + 0.05) for n, c in zip(('G5a', 'G5b', 'G5c'), calls)]
    return x, rate, marks


def g5_bench(a, out):
    """the recording on the Pi streamed here (arecord as hwcap.py runs it, 4 channels, inputs 1 + 2 = the D-550's L / R),
    G5a, G5b, G5c run G5_GAP s apart; each run's start and end as the number of frames received by then"""
    import benchhost
    import threading
    import time
    rec = subprocess.Popen(benchhost.SSH + [benchhost.NOPULSE + f'arecord -q -t raw -D {benchhost.AUDIO} -c 4 -f S32_LE -r {G5_RATE} '
                                            '--buffer-time=500000 --period-time=10000'], stdout=subprocess.PIPE)
    chunks, frames = [], [0]

    def reader():
        while b := rec.stdout.read1(65536):
            chunks.append(b)
            frames[0] += len(b) // 16
    th = threading.Thread(target=reader, daemon=True)
    th.start()
    marks = []
    try:
        t_end = time.monotonic() + 10
        while frames[0] < G5_RATE * G5_GAP:
            if rec.poll() is not None or time.monotonic() > t_end:
                raise RuntimeError('no audio from the bench host (arecord): `benchhost.py check`')
            time.sleep(0.01)
        for name in ('G5a', 'G5b', 'G5c'):
            f0 = frames[0]
            b = argparse.Namespace(**vars(a))
            b.test, b.noscope, b.out = name, True, out
            cmd_run(b)
            marks.append((name, f0 / G5_RATE, frames[0] / G5_RATE))
            f1 = frames[0]
            while frames[0] < f1 + G5_RATE * G5_GAP:
                time.sleep(0.01)
    finally:
        rec.terminate()
        rec.wait()
        th.join()
    x = np.frombuffer(b''.join(chunks), '<i4')
    x = x[:len(x) // 4 * 4].reshape(-1, 4)[:, :2]
    import wave
    with wave.open(os.path.join(out, 'G5.wav'), 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(4)
        w.setframerate(G5_RATE)
        w.writeframes(x.astype('<i4').tobytes())
    return x, G5_RATE, marks


def cmd_g5(a):
    """G5a, G5b, G5c with the level of the D-550's output before and after each (`chsetup.sh`'s chord sounding):
    on the bench (the recording through the UMC404HD), with --emu-host chsetup in the emulator, or --wav FILE with
    --marks to judge a stored recording again"""
    out = a.out or os.path.join(ROOT, 'assets', 'captures', 'ga-sw')
    os.makedirs(out, exist_ok=True)
    if a.wav:
        import wave
        with wave.open(a.wav) as w:
            rate, nch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
            x = np.frombuffer(w.readframes(w.getnframes()), '<i2' if sw == 2 else '<i4').reshape(-1, nch)
        marks = json.load(open(a.wav + '.json'))['marks']
    elif a.emu_host:
        x, rate, marks = g5_emu(a, out)
        a.wav = os.path.join(out, 'G5_emu.wav')
    else:
        x, rate, marks = g5_bench(a, out)
        a.wav = os.path.join(out, 'G5.wav')
    lv = g5_levels(x, rate, marks)
    json.dump(dict(marks=marks, levels=lv, verdict=g5_decide(lv)), open(a.wav + '.json', 'w'), indent=1)
    print('\n'.join(g5_report(lv)))


# the software-only round, in its order; G5a-c, L3 and L4 need ears or eyes beside the log
ROUND = ['G9', 'G1', 'G3a', 'G3b', 'G3c', 'G3d', 'G10', 'G4', 'G4b', 'G6', 'G7', 'G5a', 'G5b', 'G5c', 'C2', 'L1', 'L2', 'L3', 'L4',
         'A1', 'A2', 'A3', 'A4a', 'A4b']


def cmd_emuhost(a):
    """every test of the round through the bench path (`run --noscope --emu-host bare`: remon.py's command strings, its
    output parsed, the log read in one command) against the same list through emu(): the two send the same requests to
    the same emulator, so the logs must be equal byte for byte (make check-gabench)"""
    bad = 0
    tests = [a.test] if a.test else ROUND
    with tempfile.TemporaryDirectory() as d:
        for t in tests:
            b = argparse.Namespace(**vars(a))
            b.test, b.out, b.noscope, b.emu_host = t, d, True, 'bare'
            try:
                import contextlib
                import io
                with contextlib.redirect_stdout(io.StringIO()):
                    cmd_run(b)
                got = bytes.fromhex(json.load(open(os.path.join(d, t + '.json')))['log'])
                want, _ = emu(TESTS[t][1](a))
                good = got == want
                diff = '' if good else f': first difference at log byte {next((i for i in range(min(len(got), len(want))) if got[i] != want[i]), min(len(got), len(want)))} ({len(got)} / {len(want)} bytes)'
            except Exception as e:
                good, diff = False, f': {e}'
            bad += not good
            print(f'{"ok  " if good else "FAIL"} {t:4} run --noscope --emu-host: {len(got) if good else "?"} log bytes, equal to emu()' + diff)
    print('the bench path runs every test of the round' if not bad else f'{bad} FAILED')
    return 1 if bad else 0


BENCH = os.path.join(ROOT, need.path('captures', '2026-11-29/ga-sw'))   # the software-only round's logs


def edges_of(vals, bit):
    """[(index, new level)] of one P2 bit over a run of samples"""
    out, last = [], None
    for i, v in enumerate(vals):
        b = (v >> bit) & 1
        if last is not None and b != last:
            out.append((i, b))
        last = b
    return out, (vals[0] >> bit) & 1 if vals else None


def cmp_logs(q, bench, emul, tol2=6, tol1=12, int_bit=True):
    """the bench log against the emulator's for list q, entry by entry: F9BF / F97F / F93F / F007 reads and the EXIF
    bits exactly, E000 only while the bench's /INT was low (the chip's idle byte is not modelled), P2 bits 2 and 1 as
    edge lists (same starting level, same edges, each within tol samples).  Returns the differences as text"""
    out, i, last_p2 = [], 0, None
    while i < len(q.log):
        e = q.log[i]
        if e[0] == 's':
            j = i
            while j < len(q.log) and q.log[j][0] == 's':
                j += 1
            for bit, tol, name in ((2, tol2, 'INT2'), (1, tol1, '/INT'))[:2 if int_bit else 1]:
                eb, sb = edges_of(list(bench[i:j]), bit)
                ee, se = edges_of(list(emul[i:j]), bit)
                if sb != se or len(eb) != len(ee) or any(x[1] != y[1] or abs(x[0] - y[0]) > tol for x, y in zip(eb, ee)):
                    out.append(f'log {i}-{j - 1} {name}: bench starts {sb}, edges {eb}; emulator starts {se}, edges {ee}')
            last_p2 = bench[j - 1]
            i = j
        elif e[0] == 'r':
            ad = e[1]
            if ad == 0xe000:
                if last_p2 is not None and not (last_p2 >> 1) & 1 and bench[i] != emul[i]:
                    out.append(f'log {i} E000: bench {bench[i]:02X}, emulator {emul[i]:02X}')
            elif ad in (0xf9bf, 0xf97f, 0xf93f) and bench[i] != emul[i]:
                out.append(f'log {i} {ad:04X}: bench {bench[i]:02X}, emulator {emul[i]:02X}')
            i += 1
        elif e[0] in ('exic1', 'exic0'):
            if (bench[i] ^ emul[i]) & 0x80:
                out.append(f'log {i} EXIF{e[0][-1]}: bench {bench[i] >> 7}, emulator {emul[i] >> 7}')
            i += 1
        else:                                                   # f007
            if bench[i] != emul[i]:
                out.append(f'log {i} F007: bench {bench[i]:02X}, emulator {emul[i]:02X}')
            i += 1
    return out


def cmd_benchcmp(a):
    """every log of the round (BENCH and its sub-directories) against the emulator's log of the same list: the list
    rebuilt from the stored --ta / --tl (and --after for the sub-directories that used it) must have the stored text
    (the list is the one that ran); the emulator starts from the monitor with two reads of F9BF (the pending reports
    taken, as chsetup.sh's pokes took them on the bench).  make check-gabench"""
    if not os.path.isdir(BENCH):
        print(need.line(os.environ.get('NEED_TARGET', 'gabench') + ' (its part: the bench logs)', [BENCH]))
        return 0
    bad = n = 0
    pre = [remon.q_read(0xf9bf, 1), remon.q_read(0xf9bf, 1)]
    for root, dirs, files in sorted(os.walk(BENCH)):
        for fn in sorted(files):
            if not fn.endswith('.json') or fn.startswith('G5.wav') or fn.endswith('.wav.json'):
                continue
            d = json.load(open(os.path.join(root, fn)))
            if 'text' not in d:
                continue
            name = d['test']
            b = argparse.Namespace(**vars(a))
            b.ta, b.tl = d['ta'], d['tl']
            b.after = False
            q = TESTS[name][1](b)
            if q.text != d['text']:
                b.after = True
                q = TESTS[name][1](b)
            rel = os.path.relpath(os.path.join(root, fn), BENCH)
            n += 1
            if q.text != d['text']:
                bad += 1
                print(f'FAIL {rel}: the list does not rebuild to the text stored with the log')
                continue
            emul, _ = emu(q, pre=pre)
            # P2.1 (the LA32's /INT) only in the A tests: in the others the bench had chsetup.sh's chord with its
            # report pending (P2.1 low throughout), the emulator a bare monitor (the chord costs a minute per command)
            diff = cmp_logs(q, bytes.fromhex(d['log']), emul, int_bit=TESTS[name][0] == 'A')
            bad += bool(diff)
            print(f'{"ok  " if not diff else "FAIL"} {rel:22} {len(q.log):4d} log bytes' + ('' if not diff else ''.join('\n       ' + x for x in diff)))
    print(f'{n - bad} / {n} bench logs as the emulator has them' if n else 'no bench log found')
    return 1 if bad else 0


def cmd_list(a):
    for t, (layout, build, title) in TESTS.items():
        q = build(a)
        print(f'{t:4} layout {layout}  {title}   ({len(q.bytes())} list bytes, {len(q.log)} log bytes, {q.time * 1e3:.1f} ms of waits)')


def cmd_show(a):
    q = TESTS[a.test][1](a)
    for line in q.text:
        print(line)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['list', 'show', 'emu', 'emuall', 'emuhost', 'benchcmp', 'g5', 'circuits', 'layout', 'check', 'run', 'ident', 'decode'])
    ap.add_argument('test', nargs='?')
    ap.add_argument('--ga', action='append', default=[], help='emulator option: fx-int=US (a fixed answer time), lcd-byte=US, fx-resend=N[-M], chorus-busy=N[-M]')
    ap.add_argument('--ta', type=float, default=150, help='microseconds from F804 to the answer, as G1 measured it (the lists wait ta + 100; default 150)')
    ap.add_argument('--tl', type=float, default=40, help='microseconds per LCD byte, as L1 measured it (default 40)')
    ap.add_argument('--fast', action='store_true', help='emulator: fast mode instead of cycle mode')
    ap.add_argument('--quiet', action='store_true', help='emu: only the log')
    ap.add_argument('--rows', type=int, default=24, help='emu: device accesses to print')
    ap.add_argument('-o', '--out', default=None)
    ap.add_argument('--scale', type=float, help='run: the time base in s / div (default per test)')
    ap.add_argument('--noscope', action='store_true', help='run: the list and its log only')
    ap.add_argument('--emu-host', choices=['bare', 'chsetup'], help='run --noscope: the bench path (remon.py\'s commands, '
                    'their output parsed) against build/d550emu in cycle mode instead of the Pi; chsetup: chsetup.sh\'s monitor '
                    'commands queued in front')
    ap.add_argument('--after', action='store_true', help='G3b, G10: P2 samples and flag looks behind their reads')
    ap.add_argument('--wav', help='g5: judge this recording again (its marks from FILE.json)')
    ap.add_argument('--partial', type=int, default=16, help='tests A1-A4: the partial (default 16; 23 for the second slot of test A5)')
    ap.add_argument('--rounds', type=int, default=60, help='run A6 / A6b / A7: records to take (each holds two to five commits)')
    a = ap.parse_args()
    global P
    P = a.partial
    fn = globals().get('cmd_' + a.cmd)
    if fn is None:
        sys.exit(a.cmd + ': not there yet')
    try:
        sys.exit(fn(a) if a.cmd in ('check', 'emuall', 'emuhost', 'benchcmp', 'ident') else (fn(a) and 0))
    except Refused as e:
        sys.exit('refused: ' + str(e))


if __name__ == '__main__':
    main()
