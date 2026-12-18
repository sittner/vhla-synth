#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The tests of the patched firmware SI1 (the patch in fw/patches, fw/patches/README.md; docs/system.md 7.4.2 "The
patched firmware's design") on build/d550sys: the emulator joined with the flash CPU's real program (model/sys/
d550sys.cpp). Each test is a short run of the whole instrument from power-on (the boot ROM, the flash CPU's load, the
firmware) with keys and MIDI in; it reads the LCD, MIDI out, the channel log (every command written and taken, every
STATUS read, the card register) and the main loop's passes.

  si1_test.py [--jobs N] [--only a,b,...] [--plants] [--j-runs NAME,...]   (make check-fw-si1)

  (a) the panel: step and switch (the index, the label on the LCD, the switch only on CARD's release), CARD alone
      (the stock action, on the release), CARD on another page (as the stock firmware)
  (b) a switch while a card patch sounds: the LA32 writes after the switch as without it, the edit buffer and the
      card patch mark (T1:BF10 bit 6) kept
  (c) the label editor: ENTER saves, EXIT cancels, a read-only card renamed; the patch's name untouched
  (d) SHIFT + ENTER: read-only and back, "[R]", the card register
  (e) every SysEx command with and without the unit id, a wrong unit id, the loader's commands, the malformed
      messages; a Roland exclusive message (41H) answered as by the stock firmware
  (f) a SysEx SELECT_CARD while the panel's switch is BUSY; a SysEx SELECT_CARD while CARD is held (the release
      switches to the index shown, or does nothing when it is the mounted card)
  (g) LOADER from the panel and from SysEx: the boot ROM's loader, "loader requested", a pending change saved
  (h) the stall: the longest pass of the main loop during a switch that waits for a card save (BUSY 0.2 s) and
      during a label save, against the stock firmware's CARD (a patch load); one STATUS read per pass
  (i) the version text (EDIT held at power-on) and HELLO
  (k) the label editor while MIDI comes in, as the stock name editor: program changes (two channels) ignored, a DT1
      to the patch name and to another parameter stored in the patch without a redraw of the label page, a bulk data
      set outside a transfer ignored, an RQ1 answered from the patch, our SELECT_CARD; our SET_CARD_LABEL to the
      editor's card taken into the editor (read back, the cursor kept), to another card not; the editor, its cursor and its
      typing kept, ENTER / EXIT as without the message; unchanged when unused (a program change on the play page, the
      stock patch name editor with MIDI); the card number blank while not known after a SysEx command
  (j) the stock firmware's runs (fw/cov/runs.txt) give the same MIDI out and, register by register, the same LA32
      writes with SI1 as without it; the registers whose values follow the timing are found by the stock firmware
      itself (the same run with the timer phase moved) and named
Plants (--plants): 'press' (a switch on the step key's press: (a) fails), 'busy' (the firmware waits for BUSY in a
loop: (h) fails), 'answercheck' (the answer's check wrong: d550load.py, the host, takes no answer), 'redraw' (H3's mask
in the label editor removed: a DT1 draws the patch over the label, (k) fails), 'h8' (H7 / H8 still on our label buffer
after our editor has closed: the stock patch name editor differs, (k) fails), 'labidx' (our SET_CARD_LABEL taken into
the editor for any card: another card's label in the editor, (k) fails).
"""
import argparse
import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import d550load  # noqa: E402
import need  # noqa: E402  the inputs' places (docs/checks.md)

W = os.path.join(ROOT, 'build', 'si1')
SYS = os.path.join(ROOT, 'build', 'd550sys')
BOOT = os.path.join(ROOT, 'build', 'boot', 'boot.bin')
EPROM = os.path.join(ROOT, need.path('eprom'))
PATCH = os.path.join(ROOT, 'fw', 'patches', 'si1.patch')
T_BOOT = 1.3              # the firmware starts about 1.26 s after power-on in d550sys (the boot ROM, the load)
MAIN_LOOP = 'L:243D'

# key codes (docs/firmware.md, "The key matrix"): the code is scan line x 8 + return line
CARD, SCR_R, SCR_L, CUR_R, CUR_L, VAL_UP, VAL_DN = 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17
TUNE, COPY, EXIT, EDIT, WRITE, ENTER, SHIFT = 0x18, 0x1B, 0x20, 0x21, 0x22, 0x23, 0x24


def irom():
    m = re.search(r'^FW_IROM\s*\??=\s*(\S+)', open(os.path.join(ROOT, 'mk', 'clone.mk')).read(), re.M)
    return os.path.join(ROOT, m.group(1))


# ---------------------------------------------------------------------------------------------------------------- images
def sh(cmd, **kw):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=kw.pop('timeout', 600), **kw)
    if r.returncode:
        raise SystemExit(f'si1_test: {" ".join(cmd)} failed:\n{r.stdout}{r.stderr}')
    return r.stdout


PLANTS = {
    # a switch on the step key's press (SELECT_CARD queued at once): (a) must see it before CARD's release
    'press': ('bank6.asm', '\tmov\tA,X\n\tcall\t!s6_info\n\tbr\t!s6_dirty\n\n; s6_edit:',
              '\tmov\tA,X\n\tmov\t[DE+S_pa0],A\n\tmov\tA,#10H\n\tcall\t!s6_queue\n\tbr\t!s6_dirty\n\n; s6_edit:'),
    # the firmware waits for BUSY in a loop behind every panel command: (h) must see the stall
    'busy': ('bank6.asm', '\tmov\tA,[DE+S_pcur]\n\tmov\t!CH_CMD,A\n\tret\n',
             '\tmov\tA,[DE+S_pcur]\n\tmov\t!CH_CMD,A\nsi_plant_wait:\n\tmov\tA,!CH_STATUS\n\tbt\tA.7,$si_plant_wait\n'
             '\tret\n'),
    # the answer's second sum one off: the host must take no answer
    # the label page drawn again by a DT1 (H3's mask in the label editor removed): (k) must see the patch's name
    'redraw': ('main.asm', '\tand\tIR_FE68,#0CFH\n', '\tand\tIR_FE68,#0DFH\n'),
    # H8 / H7 still pointing at the label buffer once our editor is closed (si_label_on not testing our mode): (k)'s
    # stock patch name editor must differ from the stock firmware's
    'h8': ('main.asm', 'si_label_on:\n\tmov\tA,!si_mode\n', 'si_label_on:\n\tmov\tA,#03H\n'),
    # our SET_CARD_LABEL taken into the editor whatever card it was for (the index compare dropped): (k) must see
    # another card's label in the editor
    'labidx': ('bank6.asm', '\tmov\tA,[DE+S_xarg]\n\tcmp\tA,X\n\tbnz\t$s6_xd2\n',
               '\tmov\tA,[DE+S_xarg]\n'),
    'answercheck': ('bank6.asm', '\tmov\tA,[DE+S_s2]\n\tmov\t[HL+],A\n',
                    '\tmov\tA,[DE+S_s2]\n\tinc\tA\n\tand\tA,#7FH\n\tmov\t[HL+],A\n'),
}


def images(plants):
    """the patched EPROM (generated from fw/ann and the SI1 patch), the plants' EPROMs, the PCM halves the
    emulator takes, the factory card; the flash images: {name: path}"""
    os.makedirs(W, exist_ok=True)
    gen = os.path.join(W, 'gen')
    sh(['python3', 'model/tools/fwann.py', 'generate', '--eprom', EPROM, '--irom', irom(), '--patch', PATCH,
        '-o', gen, '--assemble'])
    eproms = {'stock': EPROM, 'si1': os.path.join(gen + '.asm', 'eprom.bin')}
    if plants:
        import fwann
        prof, _ = fwann.load_ann(os.path.join(ROOT, 'fw', 'ann'))
        for name, (f, old, new) in PLANTS.items():
            tree = os.path.join(W, 'plant-' + name)
            shutil.rmtree(tree, ignore_errors=True)
            shutil.copytree(gen, tree)
            t = open(os.path.join(tree, f)).read()
            if t.count(old) != 1:
                raise SystemExit(f'si1_test: plant {name}: its anchor is found {t.count(old)} times')
            t = t.replace(old, new)
            open(os.path.join(tree, f), 'w').write(t)
            imgs, _ = fwann.assemble(prof, tree, tree + '.asm')
            p = os.path.join(W, f'plant-{name}.eprom')
            open(p, 'wb').write(imgs['eprom'])
            eproms['plant-' + name] = p
    pcm = {}
    for k in ('a', 'b'):
        pcm[k] = os.path.join(W, f'pcm{k}.bin')
        open(pcm[k], 'wb').write(open(os.path.join(ROOT, need.path('pcm_' + k)), 'rb').read()[:0x40000])
    card = os.path.join(W, 'factory.crd')
    sh(['python3', 'model/tools/fwcov.py', 'image', need.path('memcard'), card])
    flashes = {}
    for name, ep in eproms.items():
        f = os.path.join(W, name + '.flash')
        sh(['python3', 'hdl/boot/tools/mkflash.py', f, '--mrom', irom(), '--eprom', ep, '--pcma', pcm['a'],
            '--pcmb', pcm['b'], '--card', card, '--card-writable', '--card-label', 'PN-D50-00'])
        flashes[name] = f
    return flashes


# ---------------------------------------------------------------------------------------------------------------- runs
class Run:
    """one run of build/d550sys and what it left"""

    def __init__(self, d):
        self.dir = d
        self.log = []
        for ln in open(os.path.join(d, 'sys.log')):
            p = ln.split()
            self.log.append((float(p[0]), p[1], p[2:]))
        self.frames = []
        lines = open(os.path.join(d, 'lcd.log')).read().split('\n')
        for i in range(0, len(lines) - 1, 2):
            m1, m2 = re.match(r'^ *\d+ \|(.*)\|$', lines[i]), re.match(r'^ *\|(.*)\|$', lines[i + 1])
            if m1 and m2:
                self.frames.append((m1.group(1), m2.group(1)))
        self.midi = open(os.path.join(d, 'midi.out'), 'rb').read()
        self.marks = defaultdict(list)
        if os.path.exists(os.path.join(d, 'marks.log')):
            for ln in open(os.path.join(d, 'marks.log')):
                t, k = ln.split()
                self.marks[k].append(float(t) / 1e6)
        self.la32 = os.path.join(d, 'la32.log')
        self.hr = open(os.path.join(d, 'hr.bin'), 'rb').read()
        self.out = open(os.path.join(d, 'stdout')).read()

    def ev(self, kind, t0=0.0, t1=1e9):
        return [(t, a) for t, k, a in self.log if k == kind and t0 <= t < t1]

    def writes(self, code=None, t0=0.0, t1=1e9):
        """the commands the main CPU wrote: [(t, code, arg0, arg1)]"""
        return [(t, int(a[0], 16), int(a[1], 16), int(a[2], 16)) for t, a in self.ev('WR', t0, t1)
                if code is None or int(a[0], 16) == code]

    def cards(self, t0=0.0, t1=1e9):
        """the card register's changes: [(t, card, register)]"""
        out = []
        for t, a in self.ev('CARD', t0, t1):
            c = (int(a[0]), int(a[1], 16))
            if not out or out[-1][1:] != c:
                out.append((t,) + c)
        return out

    def sysex(self):
        out, cur = [], None
        for b in self.midi:
            if b == 0xF0:
                cur = bytearray([b])
            elif cur is not None:
                cur.append(b)
                if b == 0xF7:
                    out.append(bytes(cur))
                    cur = None
        return out

    def answers(self):
        return [d550load.parse_answer(m, full=True) for m in self.sysex() if m[:3] == b'\xf0\x7d\x6c']

    def l1(self, prefix):
        return [f for f in self.frames if f[0].startswith(prefix)]

    def passes(self, t0, t1):
        """the main loop's passes that begin in [t0, t1): [(length s, start)]"""
        ts = self.marks[MAIN_LOOP]
        return [(b - a, a) for a, b in zip(ts, ts[1:]) if t0 <= a < t1]

    def status_reads_per_pass(self, t0, t1):
        ts = self.marks[MAIN_LOOP]
        st = [t for t, _ in self.ev('ST', t0, t1)]
        worst, k = 0, 0
        for a, b in zip(ts, ts[1:]):
            if b < t0 or a >= t1:
                continue
            n = 0
            while k < len(st) and st[k] < a:
                k += 1
            j = k
            while j < len(st) and st[j] < b:
                n += 1
                j += 1
            worst = max(worst, n)
        return worst


def keyfile(path, keys):
    with open(path, 'w') as f:
        for t, code, hold in keys:
            f.write(f'{t:.3f} {code >> 3} {code & 7} {hold:.3f}\n')


def midifile(path, msgs):
    with open(path, 'w') as f:
        for t, b in msgs:
            f.write(f'{t:.6f} ' + ' '.join(f'{x:02X}' for x in b) + '\n')


def run(name, flash, seconds, keys=(), midi=(), la32=False, extra=(), keys_file=None, midi_file=None):
    d = os.path.join(W, 'runs', name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    args = [SYS, '--sys-boot', BOOT, '--sys-flash', flash, '--sys-log', os.path.join(d, 'sys.log'),
            '--sys-hr-out', os.path.join(d, 'hr.bin'), '--sys-flash-out', os.path.join(d, 'flash.out'),
            '--irom', irom(), '--eprom', EPROM, '--seconds', f'{seconds}', '--adcr', '0x90',
            '--lcd-log', os.path.join(d, 'lcd.log'), '--midi-out', os.path.join(d, 'midi.out'),
            '--mark', MAIN_LOOP, '--mark-log', os.path.join(d, 'marks.log')]
    if keys or keys_file:
        kf = keys_file or os.path.join(d, 'keys.txt')
        if keys:
            keyfile(kf, keys)
        args += ['--keys', kf]
    if midi or midi_file:
        mf = midi_file or os.path.join(d, 'midi.txt')
        if midi:
            midifile(mf, midi)
        args += ['--midi-in', mf]
    if la32:
        args += ['--la32-log', os.path.join(d, 'la32.log')]
    args += list(extra)
    with open(os.path.join(d, 'stdout'), 'w') as o:
        r = subprocess.run(args, cwd=ROOT, stdout=o, stderr=subprocess.STDOUT, timeout=60 + 4 * seconds)
    if r.returncode:
        raise SystemExit(f'si1_test: run {name} failed ({r.returncode}): {d}/stdout')
    fo = os.path.join(d, 'flash.out')
    with open(fo, 'rb') as f, open(fo + '.data', 'wb') as o:     # the data area from 200000H, as mkflash.py writes
        o.write(f.read()[0x200000:])
    os.remove(fo)
    return Run(d)


def la32_by_reg(path, t0=0.0, t1=1e18):
    """per LA32 register the sequence of the values written, a value written again in a row taken once (how often the
    firmware rewrites a value follows its pass timing alone)"""
    d = defaultdict(list)
    for ln in open(path):
        p = ln.split()
        t = float(p[0]) / 1e6
        if t0 <= t < t1:
            x = d[p[1]]
            if not x or x[-1] != p[2]:
                x.append(p[2])
    return d


def la32_same(x, y):
    """the same values in the same order: one sequence a prefix of the other, the ends within 1 % (a run's end cuts a
    ramp at another step when the timing moved)"""
    n = min(len(x), len(y))
    return x[:n] == y[:n] and abs(len(x) - len(y)) <= max(3, max(len(x), len(y)) // 100)


def la32_compare(ref, phase, test):
    """(registers, the registers that follow the timing in the stock firmware itself (ref against phase), the other
    registers where test differs from ref)"""
    regs = set(ref) | set(test)
    timing = {r for r in set(ref) | set(phase) if not la32_same(ref.get(r, []), phase.get(r, []))}
    bad = sorted(r for r in regs if r not in timing and not la32_same(ref.get(r, []), test.get(r, [])))
    return regs, timing, bad


# ---------------------------------------------------------------------------------------------------------------- tests
class Result:
    def __init__(self):
        self.rows = []

    def check(self, test, what, ok, detail=''):
        self.rows.append((test, what, bool(ok), detail))
        return ok


def card_line(n, label, ro=False):
    return f'Card {n:02d} ' + label.ljust(16)[:16] + (' [R]' if ro else '')


def t_a(F, R, flash='si1', tag='a'):
    """(a) the panel"""
    out = {}
    # a1: CARD held 4.0-5.6; > > >> < : the index 0 + 1 + 1 + 10 - 1 = 11; the switch on the release
    keys = [(4.0, CARD, 1.6), (4.3, CUR_R, 0.1), (4.6, CUR_R, 0.1), (4.9, SCR_R, 0.1), (5.2, CUR_L, 0.1)]
    r = run(f'{tag}1', F[flash], 7.0, keys)
    out['a1'] = r
    rel = 5.6
    sel = r.writes(0x10)
    R.check(tag, 'step: "Card 11 CARD 11" on the LCD while CARD is held', r.l1(card_line(11, 'CARD 11')),
            f'line 1 frames: {[f[0] for f in r.frames if f[0].startswith("Card")][-3:]}')
    R.check(tag, 'step: the labels of the cards stepped over read (CARD_INFO 1, 2, 12, 11)',
            [w[2] for w in r.writes(0x14, 4.0, rel)][-4:] == [1, 2, 12, 11], f'{r.writes(0x14, 4.0, rel)}')
    early = [w for w in sel if w[0] < rel]
    R.check(tag, 'no SELECT_CARD while CARD is held (only on its release)', not early,
            f'SELECT_CARD written at {[round(w[0], 3) for w in early]} s, CARD released at {rel} s')
    R.check(tag, 'the switch on the release: SELECT_CARD 11, card register: card 11 mounted, writable',
            sel and sel[0][0] >= rel and sel[0][2] == 11 and r.cards(rel)[-1:] and r.cards(rel)[-1][1:] == (11, 3),
            f'writes {sel}, cards {r.cards(rel)}')
    R.check(tag, 'the play page back after the switch', r.frames and r.frames[-1][0].startswith('I-11'),
            f'last frame {r.frames[-1] if r.frames else None}')
    # a2: CARD alone on the play page: the stock CARD (the card's patch), on the release
    keys = [(4.0, CARD, 0.4)]
    p = run(f'{tag}2', F[flash], 6.0, keys)
    s = run(f'{tag}2-stock', F['stock'], 6.0, keys)
    out['a2'] = p
    R.check(tag, 'CARD alone: no command but the card read, no switch', not p.writes(0x10) and not p.cards(3.0),
            f'{p.writes()}')
    R.check(tag, 'CARD alone: the same LCD as the stock firmware (the card patch C-11)',
            p.frames[-1] == s.frames[-1] and s.frames[-1][0].startswith('C-11'), f'{p.frames[-1]} / {s.frames[-1]}')
    # a3: CARD on the write page: the stock write_dest_card
    keys = [(4.0, WRITE, 0.2), (4.6, CARD, 0.2), (5.2, EXIT, 0.2)]
    p = run(f'{tag}3', F[flash], 6.0, keys)
    s = run(f'{tag}3-stock', F['stock'], 6.0, keys)
    R.check(tag, 'CARD on another page (Patch Write): the LCD as with the stock firmware, no command of ours',
            p.frames == s.frames and not p.writes(None, 3.0), f'{len(p.frames)} / {len(s.frames)} frames; '
            f'first difference {next((i for i, (x, y) in enumerate(zip(p.frames, s.frames)) if x != y), None)}')
    return out


def t_b(F, R):
    """(b) a switch while a card patch sounds"""
    base = [(4.0, CARD, 0.3)]                                   # CARD alone: the card's patch C-11
    notes = [(5.0, bytes((0x90, 0x3C, 0x64))), (5.0, bytes((0x90, 0x43, 0x64))), (9.5, bytes((0x80, 0x3C, 0x00))),
             (9.5, bytes((0x80, 0x43, 0x00)))]
    sw = [(6.0, CARD, 0.6), (6.2, CUR_R, 0.1)]                  # the switch to card 1 at 6.6 s
    a = run('b-switch', F['si1'], 10.0, base + sw, notes, la32=True, extra=['--dump-ram', os.path.join(W, 'b-a.ram')])
    b = run('b-none', F['si1'], 10.0, base, notes, la32=True, extra=['--dump-ram', os.path.join(W, 'b-b.ram')])
    c = run('b-none-phase', F['si1'], 10.0, base, notes, la32=True, extra=['--clk128-phase', '64'])
    R.check('b', 'the card patch is selected (T1:BF10 bit 6) before the switch', b.hr[0x7F10] & 0x40,
            f'T1:BF10 = {b.hr[0x7F10]:02X}')
    sel = a.writes(0x10)
    R.check('b', 'the switch: SELECT_CARD 1 on the release, card 1 mounted', sel and sel[0][2] == 1 and
            a.cards(6.5)[-1:] and a.cards(6.5)[-1][1:] == (1, 3), f'{sel} {a.cards(6.5)}')
    ra, rb, rc = (la32_by_reg(x.la32, 4.9, 9.4) for x in (a, b, c))
    regs, timing, diff = la32_compare(rb, rc, ra)
    R.check('b', f'the LA32 writes from the note on over the switch to the note off as without the switch, register '
            f'by register ({len(regs) - len(timing)} of {len(regs)} registers; {len(timing)} follow the timing alone: '
            f'{" ".join(sorted(timing))})', not diff, f'differ: {diff[:12]}')
    ram_a, ram_b = open(os.path.join(W, 'b-a.ram'), 'rb').read(), open(os.path.join(W, 'b-b.ram'), 'rb').read()
    R.check('b', 'the edit buffer (tmp_patch) and T1:BF10 as without the switch: nothing reloaded',
            ram_a[0x580:0x5C0] == ram_b[0x580:0x5C0] and a.hr[0x7F10] == b.hr[0x7F10],
            f'BF10 {a.hr[0x7F10]:02X} / {b.hr[0x7F10]:02X}')
    R.check('b', 'the play page as before the switch (C-11 and its name)', a.frames[-1] == b.frames[-1],
            f'{a.frames[-1]} / {b.frames[-1]}')


def t_c(F, R):
    """(c) the label editor"""
    edit = [(4.0, CARD, 0.5), (4.2, EDIT, 0.1), (5.0, CUR_R, 0.1), (5.4, CUR_R, 0.1), (5.8, VAL_DN, 0.1)]
    look = [(7.5, CARD, 0.4)]
    r = run('c-enter', F['si1'], 8.5, edit + [(6.4, ENTER, 0.1)] + look)
    R.check('c', 'EDIT while CARD is held: the switch (to the card shown), its label read, the editor',
            [w[1] for w in r.writes(None, 4.2, 4.6)][:2] == [0x10, 0x14] and r.l1('Card 00 label edit'),
            f'{r.writes(None, 4.2, 4.6)}; {[f[0] for f in r.frames][-6:]}')
    R.check('c', "the editor shows the card's label in the name's place",
            any(f[1][22:40].startswith('PN-D50-00') for f in r.frames), f'{[f[1] for f in r.frames][-6:]}')
    lab = r.writes(0x11)
    R.check('c', 'ENTER saves: SET_CARD_LABEL 0', lab and lab[0][2] == 0 and lab[0][0] > 6.4, f'{lab}')
    R.check('c', 'the new label (the third character one step down: "-" -> "0")',
            r.l1(card_line(0, 'PN0D50-00')), f'{[f[0] for f in r.frames if f[0].startswith("Card")][-2:]}')
    r = run('c-enter-page', F['si1'], 7.4, edit + [(6.4, ENTER, 0.1)])
    R.check('c', "the play page back after the save, the patch's name untouched",
            r.frames[-1][0] == 'I-11 ' + '-' * 18 + '    U: ' + '-' * 10, f'{r.frames[-1:]}')
    r = run('c-exit', F['si1'], 8.5, edit + [(6.4, EXIT, 0.1)] + look)
    R.check('c', 'EXIT cancels: no SET_CARD_LABEL, the label as it was', not r.writes(0x11) and
            r.l1(card_line(0, 'PN-D50-00')), f'{r.writes(0x11)}')
    ro = [(4.0, CARD, 1.5), (4.2, SHIFT, 0.4), (4.4, ENTER, 0.1), (4.9, EDIT, 0.1), (5.8, VAL_DN, 0.1)]
    r = run('c-ro', F['si1'], 8.5, ro + [(6.4, ENTER, 0.1)] + look)
    lab = r.writes(0x11)
    done = r.ev('DONE', lab[0][0] if lab else 0)
    R.check('c', 'a read-only card renamed (the first character one step down): SET_CARD_LABEL done (RESULT 00), "[R]" kept',
            lab and done and done[0][1][0] == '00' and r.l1(card_line(0, 'ON-D50-00', True)),
            f'{lab} {done[:1]} {[f[0] for f in r.frames if f[0].startswith("Card")][-2:]}')


def t_d(F, R):
    """(d) read-only"""
    keys = [(4.0, CARD, 2.0), (4.2, SHIFT, 0.4), (4.4, ENTER, 0.1), (5.0, SHIFT, 0.4), (5.2, ENTER, 0.1),
            (5.6, ENTER, 0.1)]
    r = run('d', F['si1'], 7.0, keys)
    fl = r.writes(0x12)
    R.check('d', 'SHIFT + ENTER: SET_CARD_FLAGS 0 read-only, then writable again; ENTER alone nothing',
            [(w[2], w[3]) for w in fl] == [(0, 0), (0, 1)], f'{fl}')
    R.check('d', '"[R]" while read-only, gone after', r.l1(card_line(0, 'PN-D50-00', True)) and
            r.frames and [f for f in r.frames if f[0].startswith('Card')][-1][0].rstrip() ==
            card_line(0, 'PN-D50-00').rstrip(), f'{[f[0] for f in r.frames if f[0].startswith("Card")][-4:]}')
    R.check('d', 'the card register: mounted read-only (2), then writable (3)',
            [c[2] for c in r.cards(4.3)] == [2, 3], f'{r.cards(4.3)}')
    R.check('d', 'CARD released with the index unchanged: no switch, the play page', not r.writes(0x10) and
            r.frames[-1][0].startswith('I-11'), f'{r.writes(0x10)}')


SEQ = [0]


def req(cmd, args=b'', buf=b'', want=0, unit=None):
    SEQ[0] = (SEQ[0] + 1) & 0x7F
    return SEQ[0], d550load.request(SEQ[0], cmd, args, buf, want, unit)


def t_e(F, R, flash='si1', tag='e'):
    """(e) our SysEx at run time"""
    C = d550load
    plan = []                     # (what, request bytes, expect: None = no answer, else (res, check(data)))

    def add(what, m, expect):
        plan.append((what, m, expect))
    lab = b'SYSEX LABEL'.ljust(16)
    for unit in (None, 0):
        u = '' if unit is None else ' (unit 0)'
        add('HELLO' + u, req(C.C_HELLO, want=2, unit=unit), (0, lambda d: d == b'D-550 V1.02+SI1 '))
        add('SELECT_CARD 5' + u, req(C.C_SELECT, b'\x05', unit=unit), (0, None))
        add('CARD_INFO 5' + u, req(C.C_CARD_INFO, b'\x05', want=3, unit=unit),
            (0, lambda d: d[:16] == b'CARD 05'.ljust(16) and d[16] == 1 and d[17] == 5))
        add('SET_CARD_LABEL 5' + u, req(C.C_LABEL, b'\x05', lab, unit=unit), (0, None))
        add('SET_CARD_FLAGS 5 read-only' + u, req(C.C_FLAGS, b'\x05\x00', unit=unit), (0, None))
        add('CARD_INFO 5: the label and read-only' + u, req(C.C_CARD_INFO, b'\x05', want=3, unit=unit),
            (0, lambda d: d[:16] == lab and d[16] == 0))
        add('RESET_CARD 5' + u, req(C.C_RESET, b'\x05', unit=unit), (0, None))
        add('CARD_INFO 5: reset' + u, req(C.C_CARD_INFO, b'\x05', want=3, unit=unit),
            (0, lambda d: d[:16] == b'CARD 05'.ljust(16) and d[16] == 1))
        add('FLUSH' + u, req(C.C_FLUSH, unit=unit), (0, None))
        add('SELECT_CARD 0' + u, req(C.C_SELECT, b'\x00', unit=unit), (0, None))
    add('a wrong unit id (5): no answer', req(C.C_HELLO, want=2, unit=5), None)
    add('the loader\'s STAGE_WR (01): refused, 01', req(1, b'\x00\x00', bytes(8)), (1, None))
    add('the loader\'s LEAVE (7F): refused, 01', req(C.C_LEAVE), (1, None))
    s, m = req(C.C_SELECT, b'\x05')
    add('a bad check: 40', (s, m[:-2] + bytes(((m[-2] + 1) & 0x7F,)) + m[-1:]), (0x40, None))
    s, m = req(C.C_SELECT, b'\x05')
    add('a byte missing: 41', (s, m[:8] + m[9:]), (0x41, None))
    add('16 buffer bytes more than the run time takes (nbuf 3): 41', req(C.C_LABEL, b'\x05', bytes(24)), (0x41, None))
    add('want 5: 41', req(C.C_CARD_INFO, b'\x05', want=5), (0x41, None))
    add('a command the flash CPU does not know (30H): 05', req(0x30), (5, None))
    add('SELECT_CARD 70: bad argument, 02', req(C.C_SELECT, b'\x46'), (2, None))
    msgs, t = [], 4.0
    for what, (s, m), exp in plan:
        msgs.append((t, m))
        t += 0.25
    r = run(tag, F[flash], t + 0.5, midi=msgs)
    got = {}
    for a in r.answers():
        if a is not None:
            got.setdefault(a[0], a)
    raw = [m for m in r.sysex() if m[:3] == b'\xf0\x7d\x6c']
    if tag != 'e':
        return r, raw
    for what, (s, m), exp in plan:
        a = got.get(s)
        if exp is None:
            R.check('e', what, a is None, f'answer {a}')
            continue
        res, f = exp
        ok = a is not None and a[2] == res and (f is None or f(a[4]))
        if ok:
            ok = a[5] == (0 if '(unit 0)' in what else None)
        R.check('e', what, ok, f'answer {a}')
    R.check('e', 'every answer of ours valid for d550load.py (the check, the length)',
            all(d550load.parse_answer(m) is not None for m in raw), f'{len(raw)} answers')
    # the Roland side: an RQ1 (41H ... 11H) of the patch's common block answered as by the stock firmware
    rq1 = bytes((0xF0, 0x41, 0x00, 0x14, 0x11, 0x00, 0x00, 0x00, 0x00, 0x03, 0x40, 0x3D, 0xF7))   # params' first
    p = run('e-roland', F['si1'], 5.0, midi=[(4.0, rq1)])
    s = run('e-roland-stock', F['stock'], 5.0, midi=[(4.0, rq1)])
    R.check('e', 'a Roland RQ1 answered as by the stock firmware (MIDI out byte for byte)',
            p.midi == s.midi and len(p.midi) > 0, f'{len(p.midi)} / {len(s.midi)} bytes')


def t_f(F, R):
    """(f) SysEx while the panel's switch is BUSY; SysEx SELECT_CARD while CARD is held"""
    # the card made dirty by a patch write (Write, CARD, Enter: the patch into the card), then the switch to card 1
    # within the quiet time: the flash CPU saves card 0 first (about 0.2 s BUSY); our SELECT_CARD 7 comes meanwhile
    keys = [(4.0, WRITE, 0.2), (4.6, CARD, 0.2), (5.2, ENTER, 0.2), (6.8, CARD, 0.3), (6.9, CUR_R, 0.1)]
    s, m = req(d550load.C_SELECT, b'\x07')
    r = run('f-busy', F['si1'], 8.0, keys, [(7.15, m)])
    w = r.writes(0x10)
    dn = r.ev('DONE', 7.0)
    R.check('f', 'the panel\'s SELECT_CARD 1 written on the release, BUSY for a card save (> 50 ms)',
            w and w[0][2] == 1 and dn and dn[0][0] - w[0][0] > 0.05,
            f'{w} DONE at {[round(t, 4) for t, _ in dn]}')
    sx = [x for x in w if x[2] == 7]
    f7 = 7.15 + len(m) * 320e-6
    R.check('f', 'the SysEx request arrived while the panel\'s command was BUSY; its SELECT_CARD 7 written after the '
            'panel\'s DONE', w and dn and w[0][0] < f7 < dn[0][0] and sx and sx[0][0] > dn[0][0],
            f'panel {w[:1]}, F7 at {f7:.4f}, DONE {dn[:1]}, ours {sx}')
    a = [x for x in r.answers() if x and x[0] == s]
    R.check('f', 'both done in order: card 1, then card 7 mounted; the answer RESULT 00',
            [c[1] for c in r.cards(7.0) if c[2] == 3] == [1, 7] and a and a[0][2] == 0, f'{r.cards(7.0)} {a}')
    # note 3: while CARD is held (index 3 shown), SysEx SELECT_CARD 5; the release switches to 3
    keys = [(4.0, CARD, 1.5), (4.2, CUR_R, 0.1), (4.4, CUR_R, 0.1), (4.6, CUR_R, 0.1)]
    s, m = req(d550load.C_SELECT, b'\x05')
    r = run('f-held', F['si1'], 6.5, keys, [(4.9, m)])
    R.check('f', 'CARD held at 3, SysEx SELECT_CARD 5, release: card 5, then card 3 mounted',
            [c[1] for c in r.cards(4.8) if c[2] == 3] == [5, 3], f'{r.cards(4.8)} {r.writes(0x10)}')
    s, m = req(d550load.C_SELECT, b'\x03')
    r = run('f-held-same', F['si1'], 6.5, keys, [(4.9, m)])
    after = [c for c in r.cards(5.5)]
    R.check('f', 'CARD held at 3, SysEx SELECT_CARD 3, release: card 3 stays, nothing switched again',
            [c[1] for c in r.cards(4.8) if c[2] == 3] == [3] and not after, f'{r.cards(4.8)} {r.writes(0x10)}')


def t_g(F, R):
    """(g) LOADER"""
    # a pending change: Tune page, VALUE up (the master tune into T1:BF00), then within the quiet time the loader
    keys = [(4.0, TUNE, 0.2), (4.4, VAL_UP, 0.1), (4.8, EXIT, 0.2), (5.0, CARD, 1.2), (5.2, COPY, 0.1),
            (5.6, ENTER, 0.1)]
    r = run('g-panel', F['si1'], 8.0, keys)
    w = r.writes(0x20)
    R.check('g', 'COPY while CARD is held: "Enter loader ?"; ENTER: LOADER', r.l1('Enter loader ?') and w,
            f'{w}')
    reb = r.ev('REBOOT')
    R.check('g', 'the main CPU restarted into the boot ROM, its loader entered ("loader requested")',
            reb and r.frames[-1][0].startswith('D-550 loader') and 'requested by the firmware' in r.frames[-1][1],
            f'{reb} {r.frames[-2:]}')
    tune = r.hr[0x7F00]
    r2 = run('g-panel-next', os.path.join(r.dir, 'flash.out.data'), 4.0)
    r0 = run('g-base', F['si1'], 4.0)
    R.check('g', 'nothing pending lost: the next power-on has the changed master tune (T1:BF00) from the flash',
            r2.hr[0x7F00] == tune != r0.hr[0x7F00], f'{r0.hr[0x7F00]:02X} -> {tune:02X} / {r2.hr[0x7F00]:02X}')
    s, m = req(d550load.C_LOADER)
    s2, h = req(d550load.C_HELLO, want=1)
    r = run('g-sysex', F['si1'], 7.0, midi=[(4.0, m), (6.0, h)])
    a = [x for x in r.answers() if x and x[0] == s2]
    R.check('g', 'LOADER over SysEx: no answer, the loader\'s HELLO then: reason 3 (requested by the firmware)',
            r.ev('REBOOT') and not [x for x in r.answers() if x and x[0] == s] and a and a[0][4][1] == 3,
            f'{r.ev("REBOOT")} {a}')


def t_h(F, R):
    """(h) the stall"""
    keys = [(4.0, WRITE, 0.2), (4.6, CARD, 0.2), (5.2, ENTER, 0.2), (6.8, CARD, 0.3), (6.9, CUR_R, 0.1)]
    notes = [(7.12 + 0.01 * k, bytes((0x90, 0x3C + k, 0x64))) for k in range(8)]
    res = {}
    for name in ('si1', 'plant-busy') if 'plant-busy' in F else ('si1',):
        r = run(f'h-{name}', F[name], 8.0, keys, notes, la32=True)
        w = r.writes(0x10)
        dn = r.ev('DONE', w[0][0]) if w else []
        t0, t1 = (w[0][0] - 0.02, dn[0][0] + 0.05) if w and dn else (6.8, 8.0)
        ps = r.passes(t0, t1)
        res[name] = (max(ps) if ps else (0, 0), r.status_reads_per_pass(t0, t1), dn[0][0] - w[0][0] if dn else 0)
    # the label save
    lab = run('h-label', F['si1'], 8.0, [(4.0, CARD, 0.5), (4.2, EDIT, 0.1), (5.8, VAL_DN, 0.1), (6.4, ENTER, 0.1)])
    w = lab.writes(0x11)
    dn = lab.ev('DONE', w[0][0]) if w else []
    pl = lab.passes(w[0][0] - 0.02, dn[0][0] + 0.05) if w and dn else []
    # the stock firmware's CARD (the card's patch loaded) and its passes around it
    st = run('h-stock', F['stock'], 6.0, [(4.0, CARD, 0.3)])
    ps = st.passes(3.98, 4.2)
    stock = max(ps) if ps else (0, 0)
    sw = res['si1']
    R.check('h', f'the switch (BUSY {sw[2] * 1e3:.0f} ms for the card save): longest pass {sw[0][0] * 1e3:.2f} ms, '
            f'not longer than the stock CARD\'s pass (a patch load) {stock[0] * 1e3:.2f} ms',
            sw[0][0] <= stock[0] and sw[2] > 0.05, f'at {sw[0][1]:.3f} s')
    # at least one: the switch waits for the save (BUSY over 50 ms), so its passes must read STATUS; 0 means the log
    # lost its ST lines or the passes missed the window, which must not pass as "at most one"
    R.check('h', f'one STATUS read per pass at most, and at least one, during the switch (seen: {sw[1]})', sw[1] == 1)
    lw = max(pl) if pl else (0, 0)
    R.check('h', f'the label save: longest pass {lw[0] * 1e3:.2f} ms, not longer than the stock CARD\'s '
            f'{stock[0] * 1e3:.2f} ms', pl and lw[0] <= stock[0], f'at {lw[1]:.3f} s')
    if 'plant-busy' in res:
        b = res['plant-busy']
        R.rows.append(('h', f'(plant busy: longest pass {b[0][0] * 1e3:.1f} ms, {b[1]} STATUS reads in one pass)',
                       b[0][0] > stock[0] and b[1] > 1, 'plant'))
    return res, stock, lw


def t_i(F, R):
    """(i) the version"""
    r = run('i', F['si1'], 4.5, [(0.0, 0x01, 3.0), (0.0, 0x0D, 3.0), (0.0, EDIT, 3.0)])
    R.check('i', 'PATCH BANK 2 + PATCH NUMBER 6 + EDIT held at power-on: the version display "D-550 V1.02+SI1"',
            any(f[0] == ' ' * 8 + 'D-550 V1.02+SI1' + ' ' * 17 for f in r.frames), f'{r.frames[-3:]}')



def dt1(addr, data):
    """a Roland DT1 (F0 41 dev 14 12 addr data sum F7) on device 0 (the basic channel 1)"""
    body = bytes(addr) + bytes(data)
    return bytes((0xF0, 0x41, 0x00, 0x14, 0x12)) + body + bytes(((-sum(body)) & 0x7F, 0xF7))


def dedup(frames):
    out = []
    for f in frames:
        if not out or out[-1] != f:
            out.append(f)
    return out


TMP_PATCH = 0x580                 # tmp_patch C580H in the RAM dump from C000H
K_OPEN = [(4.0, CARD, 0.5), (4.2, EDIT, 0.1), (5.0, CUR_R, 0.1), (5.4, CUR_R, 0.1), (5.8, VAL_DN, 0.1)]
# after the message (7.0 s): VALUE up (the cursor's character back to "-"), the next character one down ("D" -> "C"),
# ENTER; then CARD held with a step away and back: the card's label read again, the release switches nothing
K_TAIL = [(8.0, VAL_UP, 0.1), (8.6, CUR_R, 0.1), (9.0, VAL_DN, 0.1), (9.6, ENTER, 0.1),
          (10.8, CARD, 0.7), (11.0, CUR_R, 0.1), (11.3, CUR_L, 0.1)]
K_STOCK_OPEN = [(4.0, EDIT, 0.1), (4.5, CUR_R, 0.1), (4.8, CUR_R, 0.1), (5.1, CUR_R, 0.1), (5.5, ENTER, 0.1),
                (6.2, VAL_DN, 0.1)]


def t_k(F, R, flash='si1', tag='k'):
    """(k) the label editor while MIDI comes in: as the stock name editor (docs/system.md 7.4.2, "Decided after the
    build"): a program change is ignored off the play page, a DT1 goes into the patch's temporary area and the label
    page is not drawn again (nothing on it comes from the patch), a bulk data set outside a transfer is ignored, an RQ1
    is answered from the patch; the editor, its cursor and its label buffer stay, ENTER saves what was typed"""
    rq1 = bytes((0xF0, 0x41, 0x00, 0x14, 0x11, 0x00, 0x03, 0x00, 0x00, 0x00, 0x12, (-(0x03 + 0x12)) & 0x7F, 0xF7))
    sel_s, sel = req(d550load.C_SELECT, b'\x05')
    lab_s, lab0 = req(d550load.C_LABEL, b'\x00', b'SYSEX LABEL'.ljust(16))
    lab3_s, lab3 = req(d550load.C_LABEL, b'\x03', b'OTHER LABEL'.ljust(16))
    cases = {
        'none': [],
        'pc': [(7.0, bytes((0xC0, 0x05)))],                     # the receive channel (1)
        'pc2': [(7.0, bytes((0xC1, 0x05)))],                    # channel 2
        'dt1name': [(7.0, dt1((0x00, 0x03, 0x04), (8, 9)))],     # the patch name's characters 5, 6: "HI"
        'dt1param': [(7.0, dt1((0x00, 0x03, 0x20), (50,)))],     # Total Volume 50
        'bulk': [(7.0, dt1((0x02, 0x00, 0x00), list(range(64)) * 2))],   # a one way bulk data set, no transfer
        'rq1': [(7.0, rq1)],
        'sxsel': [(7.0, sel)],                                   # our SELECT_CARD 5 while card 0's label is edited
    }
    todo = {}
    for name, midi in cases.items():
        tail = K_TAIL
        if name == 'sxsel':                                      # the look at card 0 (<<: the index 5 -> 0)
            tail = K_TAIL[:4] + [(10.8, CARD, 0.7), (11.0, SCR_L, 0.1)]
        todo[name] = (f'{tag}-{name}', F[flash], 12.5, K_OPEN + tail, midi)
    todo['exit'] = (f'{tag}-exit', F[flash], 12.5, K_OPEN + K_TAIL[:3] + [(9.6, EXIT, 0.1)] + K_TAIL[4:],
                    cases['dt1name'])
    # our SET_CARD_LABEL: to the editor's card, the editor takes the label as the
    # stock name editor takes a DT1 into its name; to another card, the editor is left alone. The look steps to card
    # 3 and back to 0
    look3 = [(10.8, CARD, 1.4), (11.0, CUR_R, 0.1), (11.2, CUR_R, 0.1), (11.4, CUR_R, 0.1), (11.7, CUR_L, 0.1),
             (11.9, CUR_L, 0.1), (12.1, CUR_L, 0.1)]
    for k, m in (('lab0', lab0), ('lab3', lab3)):
        todo[k] = (f'{tag}-{k}', F[flash], 13.5, K_OPEN + K_TAIL[:4] + look3, [(7.0, m)])
        todo[k + '-exit'] = (f'{tag}-{k}-exit', F[flash], 13.5, K_OPEN + K_TAIL[:3] + [(9.6, EXIT, 0.1)] + look3,
                             [(7.0, m)])
    # unchanged when unused: a program change on the play page; the stock patch name editor with a program change
    # and a DT1 into its name (on SI1 against the stock firmware)
    u_keys = K_STOCK_OPEN + [(8.0, VAL_UP, 0.1), (8.6, CUR_R, 0.1), (9.0, VAL_DN, 0.1), (9.6, EXIT, 0.1)]
    u_midi = [(7.0, bytes((0xC0, 0x05))), (7.5, dt1((0x00, 0x03, 0x04), (8, 9)))]
    for fl in (flash, 'stock'):
        todo[f'play-{fl}'] = (f'{tag}-play-{fl}', F[fl], 6.5, [], [(5.0, bytes((0xC0, 0x05)))])
        todo[f'name-{fl}'] = (f'{tag}-name-{fl}', F[fl], 10.5, u_keys, u_midi)
    # seen (ii): a program change during EDIT's switch (the play page): the patch changes as in the stock firmware,
    # the editor still opens with the card's label
    todo['edge'] = (f'{tag}-edge', F[flash], 6.5, K_OPEN[:2], [(4.215, bytes((0xC0, 0x05)))])

    def go(k):
        n, fl, sec, keys, midi = todo[k]
        ram = os.path.join(W, n + '.ram')
        return run(n, fl, sec, keys, midi, extra=['--dump-ram', ram]), open(ram, 'rb').read()
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        got = dict(zip(todo, ex.map(go, todo)))

    def editor(r):
        """the frames while the label editor is open: from its first frame to ENTER's "saving" or EXIT's play page"""
        out, on = [], False
        for f in r.frames:
            if f[0].startswith('Card 00 label edit'):
                on = True
            elif on:
                break
            if on:
                out.append(f)
        return out

    def look(r):
        return [f[0].rstrip() for f in r.frames if f[0].startswith('Card ')]
    base, bram = got['none']
    allowed = set(editor(base))
    bpatch = bram[TMP_PATCH:TMP_PATCH + 64]
    R.check(tag, 'no message: the editor, ENTER saves "PN-C50-00" (the label typed over 7-9 s)',
            allowed and base.writes(0x11) and card_line(0, 'PN-C50-00').rstrip() in look(base), f'{look(base)[-3:]}')
    want_patch = {'dt1name': bpatch[:4] + bytes((8, 9)) + bpatch[6:],
                  'dt1param': bpatch[:32] + bytes((50,)) + bpatch[33:]}
    what = {'pc': 'a program change on the receive channel', 'pc2': 'a program change on channel 2',
            'dt1name': 'a DT1 to the patch name', 'dt1param': 'a DT1 to Total Volume',
            'bulk': 'a bulk data set (DT1 to 02-00-00) outside a transfer', 'rq1': 'an RQ1 of the patch name',
            'sxsel': 'our SELECT_CARD 5'}
    for k, w in what.items():
        r, ram = got[k]
        ed = editor(r)
        stray = [f for f in ed if f not in allowed]
        R.check(tag, f'{w}: the label editor stays as it is (line 1 "Card 00 label edit", line 2 the label, the cursor '
                f'where it was; no frame that the editor without the message does not show)',
                ed and not stray and len(ed) > 10, f'{len(ed)} frames, not seen without the message: {stray[:2]}')
        lab = r.writes(0x11)
        lk = look(r)
        R.check(tag, f'{w}: the typing goes on; ENTER saves the label typed to card 0 (SET_CARD_LABEL 0, '
                f'"PN-C50-00" read back)', len(lab) == 1 and lab[0][2] == 0 and
                card_line(0, 'PN-C50-00').rstrip() in lk, f'{lab} {lk[-3:]}')
        patch = ram[TMP_PATCH:TMP_PATCH + 64]
        if k != 'sxsel':
            R.check(tag, f'{w}: the patch\'s temporary area as the stock firmware leaves it '
                    f'({"the DT1 stored" if k in want_patch else "unchanged"})', patch == want_patch.get(k, bpatch),
                    f'differs at {[i for i in range(64) if patch[i] != want_patch.get(k, bpatch)[i]]}')
            pl = [f for f in r.frames if f[0].startswith('I-')]
            R.check(tag, f'{w}: the play page after the save: patch I-11' +
                    (' with the name the DT1 wrote' if k == 'dt1name' else ''),
                    pl and pl[-1][0].startswith('I-11 ' + ('----HI' if k == 'dt1name' else '------')),
                    f'{pl[-1:]}')
    r, _ = got['rq1']
    ans = bytes((0xF0, 0x41, 0x00, 0x14, 0x12, 0x00, 0x03, 0x00)) + bpatch[:18]
    ans += bytes(((-sum(ans[5:])) & 0x7F, 0xF7))
    R.check(tag, 'an RQ1 of the patch name: answered from the patch (DT1 00-03-00, its 18 bytes), not from the label',
            r.midi == ans, f'{r.midi.hex()} / {ans.hex()}')
    r, _ = got['bulk']
    R.check(tag, 'a bulk data set outside a transfer: nothing sent (as the stock firmware)', not r.midi, r.midi.hex())
    r, _ = got['sxsel']
    a = [x for x in r.answers() if x and x[0] == sel_s]
    R.check(tag, 'our SELECT_CARD 5: done (RESULT 00, card 5 mounted) while the editor stays on card 0',
            a and a[0][2] == 0 and [c[1] for c in r.cards(6.9) if c[2] == 3][:1] == [5], f'{a} {r.cards(6.9)}')
    bad = [x for x in look(r) if not re.match(r'^Card( \d\d( |$)|$)', x)]
    R.check(tag, 'the card not known after a SysEx command (S_mounted FEH): line 1 shows "Card" with no number '
            'until CARD_INFO answers, never a wrong one', not bad and look(r), f'{bad[:3]}')
    r, ram = got['exit']
    R.check(tag, 'a DT1 to the patch name, then EXIT: no SET_CARD_LABEL, the label as it was, the patch name as '
            'the DT1 wrote it', not r.writes(0x11) and card_line(0, 'PN-D50-00').rstrip() in look(r) and
            ram[TMP_PATCH:TMP_PATCH + 64] == want_patch['dt1name'], f'{r.writes(0x11)} {look(r)[-2:]}')
    # our SET_CARD_LABEL to the editor's card: taken into the editor (line 2, the buffer), the cursor kept
    r, _ = got['lab0']
    a = [x for x in r.answers() if x and x[0] == lab_s]
    ed = editor(r)
    R.check(tag, 'our SET_CARD_LABEL 0 "SYSEX LABEL" while card 0\'s label is edited: done (RESULT 00), read back '
            '(CARD_INFO 0), the editor shows it', a and a[0][2] == 0 and [w[2] for w in r.writes(0x14, 6.9, 7.5)] == [0]
            and any(f[1][22:33] == 'SYSEX LABEL' for f in ed) and all(f[0].startswith('Card 00 label edit') for f in ed),
            f'{a} {r.writes(None, 6.9, 7.5)} {ed[-2:]}')
    lab = r.writes(0x11, 9.0)
    R.check(tag, 'our SET_CARD_LABEL to the editor\'s card, then typing (the cursor where it was: "S" -> "T", the next '
            '"E" -> "D") and ENTER: "SYTDX LABEL" saved to card 0', len(lab) == 1 and lab[0][2] == 0 and
            card_line(0, 'SYTDX LABEL').rstrip() in look(r), f'{lab} {look(r)[-4:]}')
    r, _ = got['lab0-exit']
    R.check(tag, 'our SET_CARD_LABEL to the editor\'s card, typing, EXIT: nothing saved by the panel, the SysEx label '
            'kept', not r.writes(0x11, 9.0) and card_line(0, 'SYSEX LABEL').rstrip() in look(r),
            f'{r.writes(0x11, 9.0)} {look(r)[-4:]}')
    for k, w in (('lab3', 'ENTER'), ('lab3-exit', 'EXIT')):
        r, _ = got[k]
        a = [x for x in r.answers() if x and x[0] == lab3_s]
        ed = editor(r)
        stray = [f for f in ed if f not in allowed]
        R.check(tag, f'our SET_CARD_LABEL 3 while card 0\'s label is edited, then {w}: done (RESULT 00), the editor left '
                f'alone (no frame the editor without the message does not show)', a and a[0][2] == 0 and ed and
                not stray, f'{a} {stray[:2]}')
        want = 'PN-C50-00' if w == 'ENTER' else 'PN-D50-00'
        R.check(tag, f'our SET_CARD_LABEL 3, then {w}: card 3 "OTHER LABEL", card 0 "{want}"',
                card_line(3, 'OTHER LABEL').rstrip() in look(r) and card_line(0, want).rstrip() in look(r) and
                len(r.writes(0x11, 9.0)) == (w == 'ENTER'), f'{look(r)[-6:]} {r.writes(0x11, 9.0)}')
    # unchanged when unused
    p, s = got[f'play-{flash}'][0], got['play-stock'][0]
    R.check(tag, 'unchanged when unused: a program change on the play page (no editor): I-16, the LCD as with the '
            'stock firmware', dedup(p.frames) == dedup(s.frames) and s.frames[-1][0].startswith('I-16'),
            f'{p.frames[-1]} / {s.frames[-1]}')
    (p, pram), (s, sram) = got[f'name-{flash}'], got['name-stock']
    pe = [f for f in dedup(p.frames) if 'Patch Name Edit' in f[0] or 'Edit Menu' in f[0]]
    se = [f for f in dedup(s.frames) if 'Patch Name Edit' in f[0] or 'Edit Menu' in f[0]]
    R.check(tag, 'unchanged when unused: the stock patch name editor with a program change and a DT1 into its name: '
            'the LCD and the patch\'s temporary area as with the stock firmware',
            pe == se and len(se) > 10 and pram[TMP_PATCH:TMP_PATCH + 64] == sram[TMP_PATCH:TMP_PATCH + 64]
            and any('~ -0--HI' in f[1] for f in se),
            f'{len(pe)} / {len(se)} frames, first difference '
            f'{next((i for i, (x, y) in enumerate(zip(pe, se)) if x != y), None)}')
    r, _ = got['edge']
    R.check(tag, 'a program change during EDIT\'s switch (the play page): the patch I-16 as in the stock firmware, '
            'then the editor with the card\'s label',
            any(f[0].startswith('I-16') for f in r.frames) and r.frames[-1][0].startswith('Card 00 label edit') and
            r.frames[-1][1][22:31] in ('PN-D50-00', ' N-D50-00'), f'{r.frames[-2:]}')


J_RUNS = ['pchange', 'params', 'bulkload1', 'play', 'bulkdump']
# the timer phases of the stock firmware's reference runs: the registers whose values differ between the stock
# firmware's own runs at these phases follow the pass timing (a phase moves every timer tick against the passes)
PHASES = (32, 64, 96)


def shift_script(src, dst, dt):
    with open(dst, 'w') as o:
        for ln in open(src):
            s = ln.strip()
            if not s or s[0] == '#':
                o.write(ln)
                continue
            t, *rest = s.split(None, 1)
            o.write(f'{float(t) + dt:.6f} {rest[0] if rest else ""}\n')


def t_j(F, R, names, jobs):
    """(j) the stock runs unchanged"""
    rl = {}
    for ln in open(os.path.join(ROOT, 'fw', 'cov', 'runs.txt')):
        p = ln.split('#')[0].split()
        if p:
            rl[p[0]] = (float(p[1]), p[2:])
    todo = []
    for n in names:
        sec, opts = rl[n]
        opts = [o for o in opts if o not in ('--adcr', '0x90')]
        d = os.path.join(W, 'j')
        os.makedirs(d, exist_ok=True)
        kw = {}
        for ext, key in (('.txt', 'midi_file'), ('.keys', 'keys_file')):
            f = os.path.join(ROOT, 'fw', 'cov', n + ext)
            if os.path.exists(f):
                kw[key] = os.path.join(d, n + ext)
                shift_script(f, kw[key], T_BOOT)
        for v, fl, ex in [('stock', 'stock', []), ('si1', 'si1', [])] + \
                [(f'phase{ph}', 'stock', ['--clk128-phase', str(ph)]) for ph in PHASES]:
            todo.append((f'j-{n}-{v}', F[fl], sec + T_BOOT, dict(kw, la32=True, extra=opts + ex)))
    with concurrent.futures.ThreadPoolExecutor(jobs) as ex:
        futs = {t[0]: ex.submit(run, t[0], t[1], t[2], **t[3]) for t in todo}
        got = {k: f.result() for k, f in futs.items()}
    out = []
    for n in names:
        s, q = got[f'j-{n}-stock'], got[f'j-{n}-si1']
        R.check('j', f'{n}: MIDI out byte for byte as the stock firmware ({len(s.midi)} bytes)', q.midi == s.midi,
                f'{len(q.midi)} / {len(s.midi)}')
        ref = la32_by_reg(s.la32)
        timing = set()
        for ph in PHASES:
            timing |= la32_compare(ref, la32_by_reg(got[f'j-{n}-phase{ph}'].la32), {})[1]
        regs, _, bad = la32_compare(ref, {}, la32_by_reg(q.la32))
        bad = [r for r in bad if r not in timing]
        nreg = len(regs)
        R.check('j', f'{n}: LA32 writes register by register as the stock firmware ({nreg - len(timing)} of {nreg} '
                f'registers; {len(timing)} follow the timing in the stock firmware itself)', not bad,
                f'differ: {bad[:10]}')
        out.append((n, nreg, sorted(timing)))
    # a comparison of nothing with nothing must not pass: at least one run sends MIDI (bulkdump does)
    nmidi = sum(len(got[f'j-{n}-stock'].midi) for n in names)
    R.check('j', f'the runs compared {nmidi} MIDI out bytes in all (at least one run must send)', nmidi > 0,
            'no run of ' + ', '.join(names) + ' sends MIDI: add one that does (bulkdump)')
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--jobs', type=int, default=2)
    ap.add_argument('--only', default='a,b,c,d,e,f,g,h,i,j,k')
    ap.add_argument('--plants', action='store_true')
    ap.add_argument('--j-runs', default=','.join(J_RUNS))
    a = ap.parse_args()
    only = a.only.split(',')
    F = images(a.plants)
    R = Result()
    tests = {'a': t_a, 'b': t_b, 'c': t_c, 'd': t_d, 'e': t_e, 'f': t_f, 'g': t_g, 'h': t_h, 'i': t_i, 'k': t_k}
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as ex:
        futs = [ex.submit(tests[k], F, R) for k in tests if k in only]
        for f in futs:
            f.result()
    if 'j' in only:
        t_j(F, R, a.j_runs.split(','), a.jobs)
    plants_ok = True
    if a.plants:
        P = Result()
        t_a(F, P, 'plant-press', 'pa')
        caught = [x for x in P.rows if x[1].startswith('no SELECT_CARD while CARD is held') and not x[2]]
        R.check('plants', 'press: (a) sees the switch before the release', caught, caught[0][3] if caught else '')
        if 'h' not in only:
            t_h(F, P)
        hb = [x for x in R.rows + P.rows if x[3] == 'plant']
        R.check('plants', 'busy: (h) sees the stall', hb and hb[0][2], hb[0][1] if hb else 'not run')
        r, raw = t_e(F, P, 'plant-answercheck', 'pe')
        R.check('plants', f'answercheck: d550load.py takes none of the {len(raw)} answers (bad check)',
                raw and all(d550load.parse_answer(m) is None for m in raw))
        t_k(F, P, 'plant-redraw', 'pk')
        caught = [x for x in P.rows if x[0] == 'pk' and x[1].startswith('a DT1') and 'stays as it is' in x[1]
                  and not x[2]]
        R.check('plants', 'redraw: (k) sees the patch drawn over the label editor by a DT1', len(caught) == 2,
                caught[0][3] if caught else '')
        t_k(F, P, 'plant-h8', 'pk8')
        caught = [x for x in P.rows if x[0] == 'pk8' and x[1].startswith('unchanged when unused: the stock patch name')
                  and not x[2]]
        R.check('plants', 'h8: (k) sees the stock patch name editor edit our buffer', caught,
                caught[0][3] if caught else '')
        t_k(F, P, 'plant-labidx', 'pkl')
        caught = [x for x in P.rows if x[0] == 'pkl' and x[1].startswith('our SET_CARD_LABEL 3') and
                  'left alone' in x[1] and not x[2]]
        R.check('plants', 'labidx: (k) sees another card\'s label in the editor', len(caught) == 2,
                caught[0][3] if caught else '')
        R.rows = [x for x in R.rows if x[3] != 'plant']
    bad = 0
    for test, what, ok, detail in R.rows:
        bad += not ok
        print(f'si1 ({test}) {what}: {"pass" if ok else "FAIL"}' + (f'  [{detail}]' if detail and not ok else ''))
    print(f'si1_test: {"PASS" if not bad else f"{bad} FAILED"} ({len(R.rows)} checks)')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
