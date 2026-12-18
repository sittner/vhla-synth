#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shift test of the D-550 firmware source (make check-fw-shift).

A source in which every address is a symbol still assembles, and still behaves the same, when its code is moved. The
test moves it: N bytes of padding (FF, never executed) are inserted at one place of one source file, the same number
is taken out of that file's last fill block (so the region keeps its size), the result is assembled and run in
build/d550emu (in its fast timing, --fast) on the runs of fw/cov/runs.txt, and the emulator's logs are compared with those of the original images:
LA32 writes, LCD, MIDI out, chorus / reverb writes, each with its time stamps. Padding that is never executed changes
no timing, so the logs must be equal byte for byte.

  fwshift.py places [SRC]                         the possible places of every region, and the ones the test takes
  fwshift.py ref [SRC]                            run the original images -> build/fw-shift/ref (the reference logs),
                                                  and the control of SRC/shift.cfg -> build/fw-shift/ref-pin
  fwshift.py run [SRC] [--set first|default|all] [--place FILE:LABEL ...] [--runs NAME ...] [-n N]
                                                  build, run and compare; exit status 1 if anything differs
  fwshift.py run ... --static                     the same builds with the static check only, no emulator run: the
                                                  check for every session (make check-fw-shift-static); the runs
                                                  are for places whose operands a session newly wrote as ROM labels
  fwshift.py build SRC FILE:LABEL -o DIR [-n N]   one shifted build only (DIR/eprom.bin, DIR/irom.bin)

SRC is the source directory (default fw/d550; build/fw-src for the generated source). It works on the text, so it
needs nothing from the tracer:
  - a place is a label line (NAME: in column 0) behind an instruction that does not fall through (ret, reti, br),
    or behind data where an instruction follows, or behind code that nothing reaches (the first label behind
    `; end unreached`: nothing falls out of instructions that are never executed), or the first label
    of the file, or the first label behind a rigid block; and it lies before the file's last fill block (a line
    `db N dup (0ffh)` with N >= 16)
  - no place between the comment lines `; rigid:` and `; end rigid` (a block whose inner layout must stay: the CPU's
    vector and CALLT tables, code that is copied to RAM as a whole). A block's own label stands before `; rigid:`,
    so the block as a whole can move if nothing else forbids it
  - no other place between two data lines: what the layout of "data, not yet read" is, nothing says yet
  - the file's first place moves everything in the region; the others move what lies behind them
A place that moves an address the mask ROM names (the `fixed` checks of d550.asm) is built with FREE_IROM and marked:
such an EPROM runs only with the mask ROM image of the same build, i.e. in an emulator. For every other place in the
EPROM the mask ROM must come out byte for byte as the original, and the tool checks that.

Code that is read as data (SRC/shift.cfg, lines `pin FILE LABEL MNEMONIC COPYFILE IMAGE:LO-HI`). The firmware takes
random numbers out of its own code: L:16DC `MOVW AX,TM0 ; ADDW AX,#0400H ; ... MOV A,[VP]` reads two bytes at 0400H +
timer + C. The bytes of that range are therefore part of the behaviour, and a build that changes one of them (it moves
the range, or an absolute operand inside it names a label that moved) cannot give the original's logs although every
address in it is right. For such a place the test compares with a control instead: the shifted source and the
unshifted source are both built with that one operand (the first MNEMONIC behind LABEL in FILE) pointed at a copy of
the original bytes LO-HI of IMAGE, put into the first fill block of COPYFILE that has room; the logs of the two must
then be equal. Places that leave the range alone are compared with the original images themselves.

The static check before the runs: with the padding taken out again the shifted images must equal the originals except
for words that are larger by exactly N (the operands, table words and immediates that name moved labels). Anything
else that differs is reported.
"""
import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COV = os.path.join(ROOT, 'fw', 'cov')
OUT = os.path.join(ROOT, 'build', 'fw-shift')
EPROM = os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin')
IROM = os.path.join(ROOT, 'roms', 'firmware', 'upd78312-irom.bin')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cpuroot  # noqa: E402  the CPU tree's place
sys.path.append(cpuroot.cpu('model', 'tools'))         # aslbin.py, the CPU side's
from aslbin import ASL, P2BIN, INC as ASLINC, need as need_asl      # noqa: E402  (the vendored ASL; no fallback)
LOGS = (('la32', '--la32-log', 'LA32 writes'), ('lcd', '--lcd-log', 'LCD'), ('out', '--midi-out', 'MIDI out'),
        ('fx', '--fx-log', 'chorus / reverb writes'))
# region file -> (load offset of the region in its image, image, CPU address of its first byte)
RE_LABEL = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*):')
RE_FILL = re.compile(r'^\tdb\t(\d+) dup \(0ffh\)')
NOFALL = ('ret', 'reti', 'br')
DATA = ('db', 'dw')


def region_files(src):
    """The region files of the top file, in the order of their include lines, with the load address of each."""
    out, org, phase = [], None, None
    for ln in open(os.path.join(src, 'd550.asm')):
        p = ln.split(';')[0].split()
        if len(p) == 2 and p[0] == 'org':
            org = int(p[1].rstrip('h'), 16)
        elif len(p) == 2 and p[0] == 'phase':
            phase = int(p[1].rstrip('h'), 16)
        elif p and p[0] == 'dephase':
            phase = None
        elif len(p) == 2 and p[0] == 'include' and p[1].strip('"').endswith('.asm'):
            out.append((p[1].strip('"'), org, org if phase is None else phase))
    return out


def statements(lines):
    """[(line index, kind, mnemonic or label)] of the lines that are a label, an instruction or data."""
    out = []
    for i, ln in enumerate(lines):
        m = RE_LABEL.match(ln)
        if m:
            out.append((i, 'label', m.group(1)))
            continue
        body = ln.split(';')[0]
        if body.startswith('\t') and body.strip():
            mn = body.split()[0].lower()
            out.append((i, 'data' if mn in DATA else 'code', mn))
    return out


def places(src, name):
    """[(line index, label, why)] of the possible padding places of one region file, and the index of its last fill line."""
    lines = open(os.path.join(src, name)).read().split('\n')
    fills = [i for i, ln in enumerate(lines) if RE_FILL.match(ln) and int(RE_FILL.match(ln).group(1)) >= 16]
    last = fills[-1] if fills else None
    st = statements(lines)
    rigid, inside, behind = set(), False, set()
    dead, in_dead = set(), False                        # statements between `; unreached:` and `; end unreached`
    for i, ln in enumerate(lines):
        if ln.startswith('; unreached:'):
            in_dead = True
        elif ln.startswith('; end unreached'):
            in_dead = False
        elif in_dead:
            dead.add(i)
        if ln.startswith('; rigid:'):
            inside = True
            rigid.add(i)
        elif ln.startswith('; end rigid'):
            inside = False
            rigid.add(i)
            nx = next((j for j, kind, what in st if j > i), None)
            if nx is not None:
                behind.add(nx)                          # the first statement behind the block
        elif inside:
            rigid.add(i)
    # a label whose block starts right behind it (`; rigid:` is the next line) is outside the block
    out = []
    for k, (i, kind, what) in enumerate(st):
        if kind != 'label' or last is None or i > last or i in rigid:
            continue
        prev = next((s for s in reversed(st[:k]) if s[1] != 'label'), None)
        nxt = next((s for s in st[k + 1:] if s[1] != 'label'), None)
        if nxt is None:
            continue
        if prev is None:
            out.append((i, what, 'first label of the region'))
        elif i in behind:
            out.append((i, what, 'behind a rigid block'))
        elif prev[1] == 'code' and prev[2] in NOFALL:
            out.append((i, what, 'behind ' + prev[2]))
        elif prev[1] == 'code' and prev[0] in dead and i not in dead and nxt[1] == 'code':
            out.append((i, what, 'behind code that nothing reaches'))
        elif prev[1] == 'data' and nxt[1] == 'code':
            out.append((i, what, 'code behind data'))
    return out, last, lines


def first_free(src, name, pl):
    """The first place of an EPROM region that assembles without FREE_IROM: behind everything the mask ROM names."""
    for i, label, why in pl:
        d = os.path.join(OUT, 'work', 'probe')
        shifted_source(src, name, label, 3, d)
        ok, err = assemble(d)
        if ok:
            return (i, label, why + '; the first place behind what the mask ROM names')
        if 'mask ROM names has moved' not in err:
            return None
    return None


def chosen(src, which):
    """The places of a set: 'first' = the first place of every region (and, where that one moves what the mask ROM
    names, also the first one that does not); 'default' = these, a middle and the last one; 'all' = every place."""
    out = []
    for name, org, cpu in region_files(src):
        pl, last, lines = places(src, name)
        if not pl:
            continue
        ff = first_free(src, name, pl) if which != 'all' else None
        if ff and ff[1] != pl[0][1]:
            out.append((name, pl[0][1], pl[0][2]))
            pl = pl[[x[1] for x in pl].index(ff[1]):]
            pl[0] = ff
        if which == 'first':
            pick = [pl[0]]
        elif which == 'default':
            pick = [pl[0], pl[len(pl) // 2], pl[-1]] if len(pl) > 2 else pl
        else:
            pick = pl
        seen = set()
        for i, label, why in pick:
            if label not in seen:
                seen.add(label)
                out.append((name, label, why))
    return out


def shifted_source(src, name, label, n, dst):
    """Copy the source to dst with n bytes of padding before `label` in file `name`; returns the n used."""
    pl, last, lines = places(src, name)
    hit = [i for i, lb, why in pl if lb == label]
    if not hit:
        sys.exit(f'{name}: {label} is not a padding place (fwshift.py places)')
    room = int(RE_FILL.match(lines[last]).group(1))
    n = min(n, room - 1)
    if n % 2 == 0:
        n -= 1                                      # odd: word tables lose their alignment
    if n < 1:
        sys.exit(f'{name}: the last fill block has no room')
    lines[last] = RE_FILL.sub('\tdb\t%d dup (0ffh)' % (room - n), lines[last], 1) + f'\t; shift test: {n} bytes taken out'
    lines.insert(hit[0], f'\tdb\t{n} dup (0ffh)\t; shift test: padding\n')
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns('*.lst', '*.p', '*.bin', '*.json', '*.txt'))
    with open(os.path.join(dst, name), 'w') as f:
        f.write('\n'.join(lines))
    return n


def pins(src):
    """[(file, label, mnemonic, copy file, image, lo, hi)] of SRC/shift.cfg."""
    out = []
    path = os.path.join(src, 'shift.cfg')
    if os.path.exists(path):
        for ln in open(path):
            p = ln.split('#')[0].split()
            if p and p[0] == 'pin':
                img, rng = p[5].split(':')
                lo, hi = (int(x, 16) for x in rng.split('-'))
                out.append((p[1], p[2], p[3], p[4], img, lo, hi))
    return out


def pin_changed(src, d):
    """Does the build in d change a byte of a pinned range?"""
    for f, label, mn, cf, img, lo, hi in pins(src):
        orig = open(IROM if img == 'irom' else EPROM, 'rb').read()
        built = open(os.path.join(d, 'irom.bin' if img == 'irom' else 'eprom.bin'), 'rb').read()
        if orig[lo:hi + 1] != built[lo:hi + 1]:
            return True
    return False


def pin_source(src, d):
    """Rewrite the source copy in d: the pinned read takes its bytes from a copy of the original ones."""
    for k, (f, label, mn, cf, img, lo, hi) in enumerate(pins(src)):
        data = open(IROM if img == 'irom' else EPROM, 'rb').read()[lo:hi + 1]
        name = 'SHIFT_PIN%d' % k
        lines = open(os.path.join(d, f)).read().split('\n')
        i = next(j for j, ln in enumerate(lines) if ln.startswith(label + ':'))
        j = next(j for j in range(i + 1, len(lines)) if lines[j].split(';')[0].split()[:1] == [mn])
        if '#' not in lines[j]:
            sys.exit(f'shift.cfg: {f}: the {mn} behind {label} has no immediate')
        lines[j] = lines[j].split('#')[0] + '#' + name + '\t; shift test: pinned'
        with open(os.path.join(d, f), 'w') as fo:
            fo.write('\n'.join(lines))
        lines = open(os.path.join(d, cf)).read().split('\n')
        j = next((j for j, ln in enumerate(lines) if RE_FILL.match(ln) and int(RE_FILL.match(ln).group(1)) >= len(data) + 16
                  and 'shift test' not in ln), None)
        if j is None:
            sys.exit(f'shift.cfg: {cf} has no fill block for {len(data)} bytes')
        room = int(RE_FILL.match(lines[j]).group(1))
        # the copy keeps the low address byte of the original (the firmware adds to the low byte without carry, so
        # which bytes it reads depends on that byte): padded up to it, the rest of the fill block behind
        block = [f'{name}_A:', f'{name}_N\tequ\t(0{lo & 255:02x}h - {name}_A) & 255', f'\tif\t{name}_N > 0',
                 f'\t db\t{name}_N dup (0ffh)', '\tendif',
                 name + ':\t; shift test: copy of the original bytes %04X-%04X' % (lo, hi)]
        block += ['\tdb\t' + ','.join('0%02xh' % c for c in data[c0:c0 + 16]) for c0 in range(0, len(data), 16)]
        block += [f'\tdb\t{room - len(data)} - {name}_N dup (0ffh)']
        lines[j:j + 1] = block
        with open(os.path.join(d, cf), 'w') as fo:
            fo.write('\n'.join(lines))


def assemble(d, free=False):
    """Assemble d/d550.asm -> d/eprom.bin, d/irom.bin. Returns (ok, error text)."""
    need_asl('fwshift')
    cmd = [ASL, '-q', '-L', '-i', ASLINC, '-i', d] + (['-D', 'FREE_IROM'] if free else []) + \
        ['-olist', os.path.join(d, 'd550.lst'), '-o', os.path.join(d, 'd550.p'), os.path.join(d, 'd550.asm')]
    r = subprocess.run(cmd, capture_output=True, text=True, errors='replace')
    if r.returncode or not os.path.exists(os.path.join(d, 'd550.p')):
        return False, (r.stdout + r.stderr).strip()
    for out, rng in (('eprom.bin', '$0-$ffff'), ('irom.bin', '$10000-$11fff')):
        subprocess.run([P2BIN, '-q', os.path.join(d, 'd550.p'), os.path.join(d, out), '-r', rng, '-l', '255'], check=True,
                       capture_output=True)
    return True, ''


def label_address(d, name, label):
    """CPU address of a label, from the listing's symbol table. The assembler does not tell upper from lower case and
    lists every symbol in upper case: a name given by hand (fwsrc.py rename) is looked up that way."""
    txt = open(os.path.join(d, 'd550.lst'), encoding='latin-1').read()
    m = re.search(r'(?<![A-Za-z0-9_])%s :\s+([0-9A-F]+) ' % re.escape(label.upper()), txt)
    if not m:
        sys.exit(f'{name}:{label}: not in the symbol table of {d}/d550.lst')
    return int(m.group(1), 16)


def spanning_branches(u, name, org, cpu, at, n):
    """Relative branches of the region file `name` that reach over the place `at` (CPU address), from the unshifted
    listing in u: {image offset of the displacement byte: its change mod 256}. Padding in front of the target makes
    a forward displacement larger by n, padding in front of the branch makes a backward one smaller by n. (Only
    with a padding small enough to assemble: the one-byte case.)"""
    txt = open(os.path.join(u, 'd550.lst'), encoding='latin-1').read()
    sym = {m.group(1): int(m.group(2), 16) for m in re.finditer(r'(?<![A-Za-z0-9_])(\w+) :\s+([0-9A-F]+) ', txt)}
    base = 0 if org >= 0x10000 else org
    out, inc = {}, False
    for ln in txt.split('\n'):
        m = re.match(r'^\s*\d+/\s*[0-9A-F]+ :\s+include\s+"([^"]+)"', ln)
        if m:
            inc = m.group(1) == name
            continue
        m = re.match(r'^\(1\)\s*\d+/\s*([0-9A-F]+) :((?: [0-9A-F]{2})+)\s+\S+\s+(?:\S+,)?\$(\w+)\s*(?:;.*)?$', ln)
        if not (m and inc) or m.group(3) not in sym:
            continue
        a, ln_bytes, tgt = int(m.group(1), 16), len(m.group(2).split()), sym[m.group(3)]
        if a < at <= tgt:
            out[base + a - cpu + ln_bytes - 1] = n & 0xff
        elif tgt < at <= a:
            out[base + a - cpu + ln_bytes - 1] = -n & 0xff
    return out


def static_check(d, name, org, cpu, at, n, fill_at, u=None, moved=None):
    """With the padding taken out again, the shifted images must be the originals except for words larger by n and
    for the displacements of relative branches that reach over the place. Returns (text, ok). `moved`, a list, gets
    the place of every word that grew: 'E:xxxx' (offset in the EPROM image) or 'I:xxxx' (mask ROM image)."""
    eprom, irom = open(EPROM, 'rb').read(), open(IROM, 'rb').read()
    be, bi = bytearray(open(os.path.join(d, 'eprom.bin'), 'rb').read()), bytearray(open(os.path.join(d, 'irom.bin'), 'rb').read())
    img, base = (bi, 0) if org >= 0x10000 else (be, org)
    lo, hi = base + at - cpu, base + fill_at - cpu          # [lo, hi) of the original moved up by n
    if bytes(img[lo:lo + n]) != b'\xff' * n:
        return 'the padding is not where it was put', False
    img[lo:hi + n] = img[lo + n:hi + n] + b'\xff' * n
    words = other = rels = 0
    bad = []
    span = spanning_branches(u, name, org, cpu, at, n) if u else {}
    for built, orig, nm in ((be, eprom, 'EPROM'), (bi, irom, 'mask ROM')):
        mine = built is img
        i = 0
        while i < len(orig):
            if built[i] == orig[i]:
                i += 1
                continue
            if mine and i in span and (built[i] - orig[i]) & 0xff == span[i]:
                rels += 1
                i += 1
                continue
            j = min(i + 1, len(orig) - 1)
            w0, w1 = orig[i] | orig[j] << 8, built[i] | built[j] << 8
            if i + 1 < len(orig) and (w1 - w0) & 0xffff == n:
                words += 1
                if moved is not None:
                    moved.append('%s:%04X' % ('E' if nm == 'EPROM' else 'I', i))
                i += 2
            elif i > 0 and ((built[i - 1] | built[i] << 8) - (orig[i - 1] | orig[i] << 8)) & 0xffff == n:
                i += 1                                   # the high byte of a word whose low byte wrapped to the same value
            else:
                other += 1
                if len(bad) < 8:
                    bad.append('%s %04X: %02X -> %02X' % (nm, i, orig[i], built[i]))
                i += 1
    return (f'{words} words grew by {n}' + (f', {rels} displacements of branches over the place changed by {n}' if rels else '') + (f'; {other} OTHER bytes differ: ' + ', '.join(bad) if other else '; nothing else differs')), not other


def read_ref(src):
    """SRC/shift.ref: {FILE:LABEL: (padding, set of moved words)}. The words that move when padding is put at a place
    are exactly the operands, table words and immediates written as labels behind it. The file holds that set for the
    source as it was when a pass with emulator runs was last equal (written by run --static --write-ref); a later
    static run that finds another set has found an operand that changed between number and label."""
    out = {}
    path = os.path.join(src, 'shift.ref')
    if os.path.exists(path):
        for ln in open(path):
            p = ln.split('#')[0].split()
            if len(p) >= 2:
                out[p[0]] = (int(p[1]), set(p[2:]))
    return out


def where_is(u, regions, word):
    """'FILE:LINE at ADDR' of a moved word ('E:xxxx' / 'I:xxxx'), from the unshifted listing in u."""
    img, off = word[0], int(word[2:], 16)
    load = off + (0x10000 if img == 'I' else 0)
    best = None
    for name, (org, cpu) in regions.items():
        if org <= load and (best is None or org > regions[best][0]):
            best = name
    target = load - regions[best][0] + regions[best][1]
    inc, hit = False, None
    for ln in open(os.path.join(u, 'd550.lst'), encoding='latin-1'):
        m = re.match(r'^\s*\d+/\s*[0-9A-F]+ :\s+include\s+"([^"]+)"', ln)
        if m:
            inc = m.group(1) == best
            continue
        m = re.match(r'^\(1\)\s*(\d+)/\s*([0-9A-F]+) :', ln)
        if m and inc and int(m.group(2), 16) <= target:
            hit = (int(m.group(1)), ln.split(':', 1)[1].strip()[:70])
    return f'{best}:{hit[0]} at {target:04X}  {hit[1]}' if hit else f'{best} at {target:04X}'


def runs():
    out = []
    for ln in open(os.path.join(COV, 'runs.txt')):
        p = shlex.split(ln, comments=True)
        if p:
            out.append((p[0], p[1], p[2:]))
    return out


def prepare():
    """The patch files the run scripts load (as fwcov.py run writes them)."""
    cov = os.path.join(ROOT, 'build', 'fw-cov')
    if not (os.path.exists(os.path.join(cov, 'bank-dat.syx')) and os.path.exists(os.path.join(cov, 'p0.syx'))):
        sys.exit('build/fw-cov/*.syx missing: make fw-cov once (the run scripts load the patches from there)')


def emulate(eprom, irom, outdir, names):
    """Run the runs with the given images; logs to outdir/NAME.{la32,lcd,out,fx}. Returns {name: return code}."""
    os.makedirs(outdir, exist_ok=True)
    todo = [r for r in runs() if not names or r[0] in names]

    def one(r):
        name, secs, opts = r
        # --fast: the comparison is padded against unpadded under one emulator, so its timing
        # adds nothing to the address question, and the cycle mode's fetches could differ by odd / even alignment. The
        # reference (`ref`) and the runs (`run`) both come through here, so they stay in the same mode
        cmd = [os.path.join(ROOT, 'build', 'd550emu'), '--irom', irom, '--eprom', eprom, '--seconds', secs, '--fast'] + opts
        for ext, opt, _ in LOGS:
            cmd += [opt, os.path.join(outdir, f'{name}.{ext}')]
        for ext, opt in (('.txt', '--midi-in'), ('.keys', '--keys')):
            if os.path.exists(os.path.join(COV, name + ext)):
                cmd += [opt, os.path.join(COV, name + ext)]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, errors='replace')
        with open(os.path.join(outdir, name + '.log'), 'w') as f:
            f.write(' '.join(cmd) + '\n' + r.stdout + r.stderr)
        return name, r.returncode

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as ex:
        return dict(ex.map(one, todo))


def first_difference(a, b):
    """Where two log files part: 'line N: ... / ...' (text) or 'byte N' (binary)."""
    with open(a, 'rb') as fa, open(b, 'rb') as fb:
        n = 0
        while True:
            la, lb = fa.readline(), fb.readline()
            n += 1
            if la != lb:
                return 'line %d: reference %r, shifted %r' % (n, la[:60].decode('latin-1').strip(), lb[:60].decode('latin-1').strip())
            if not la:
                return 'equal'


def compare(ref, d, names):
    """[(run, log, where)] of the logs that differ, and the runs that could not be compared."""
    diff, missing = [], []
    for name, _, _ in runs():
        if names and name not in names:
            continue
        for ext, _, what in LOGS:
            a, b = os.path.join(ref, f'{name}.{ext}'), os.path.join(d, f'{name}.{ext}')
            if not os.path.exists(a) or not os.path.exists(b):
                missing.append((name, what, 'no reference log (fwshift.py ref)' if not os.path.exists(a) else 'the emulator wrote no log'))
                continue
            if os.path.getsize(a) != os.path.getsize(b) or subprocess.run(['cmp', '-s', a, b]).returncode:
                diff.append((name, what, first_difference(a, b)))
    return diff, missing


def cmd_places(a):
    for name, org, cpu in region_files(a.src):
        pl, last, lines = places(a.src, name)
        room = int(RE_FILL.match(lines[last]).group(1)) if last is not None else 0
        print(f'{name}: {len(pl)} places, last fill block {room} bytes (line {last + 1 if last is not None else "-"})')
        if a.verbose:
            for i, label, why in pl:
                print(f'    {label:<12} line {i + 1:5d}  {why}')
    for which in ('first', 'default', 'all'):
        c = chosen(a.src, which)
        print(f'set "{which}": {len(c)} places' + ('' if which == 'all' else ': ' + ' '.join(f'{n}:{lb}' for n, lb, _ in c)))


def cmd_ref(a):
    prepare()
    rc = emulate(EPROM, IROM, os.path.join(OUT, 'ref'), a.runs)
    for name, code in rc.items():
        sizes = ' '.join('%s %d' % (ext, os.path.getsize(os.path.join(OUT, 'ref', f'{name}.{ext}'))) for ext, _, _ in LOGS)
        print(f'{name:<12} {"ok" if code == 0 else "EMULATOR FAILED"}  {sizes}')
    if any(rc.values()):
        sys.exit(1)
    if pins(a.src):
        # the control: the unshifted source with the pinned read on a copy of the original bytes
        c = os.path.join(OUT, 'work', 'control')
        if os.path.exists(c):
            shutil.rmtree(c)
        shutil.copytree(a.src, c, ignore=shutil.ignore_patterns('*.lst', '*.p', '*.bin', '*.json', '*.txt'))
        pin_source(a.src, c)
        ok, err = assemble(c)
        if not ok:
            sys.exit('the control does not assemble:\n' + err)
        rc = emulate(os.path.join(c, 'eprom.bin'), os.path.join(c, 'irom.bin'), os.path.join(OUT, 'ref-pin'), a.runs)
        diff, missing = compare(os.path.join(OUT, 'ref'), os.path.join(OUT, 'ref-pin'), a.runs)
        print(f'control (pinned read, build/fw-shift/ref-pin): {len(rc)} runs; against the original images '
              + ('all logs equal' if not diff else f'{len(diff)} logs differ (the copy is read from another memory: other read time)'))
        for nm, what, where in diff[:6]:
            print(f'    {nm}: {what}: {where}')
        if any(rc.values()):
            sys.exit(1)


def cmd_run(a):
    if not a.static:
        prepare()
    ref = os.path.join(OUT, 'ref')
    # --static: build and static check only, no emulator run; its own work directory, so that it can run beside a pass
    work = os.path.join(OUT, 'work-static' if a.static else 'work')
    todo = [tuple(p.split(':')) + ('given',) for p in a.place] if a.place else chosen(a.src, a.set)
    regions = {name: (org, cpu) for name, org, cpu in region_files(a.src)}
    bad = 0
    report = []
    wref = read_ref(a.src)
    newref = dict(wref)
    if os.path.exists(os.path.join(work, 'unshifted')):
        shutil.rmtree(os.path.join(work, 'unshifted'))        # from the source as it is now
    for name, label, why in todo:
        d = os.path.join(work, f'{name.split(".")[0]}-{label}')
        n = shifted_source(a.src, name, label, a.n, d)
        head = f'{name}:{label} ({why}), {n} bytes'
        # where the label and the fill block are in the unshifted source: from an unshifted listing
        u = os.path.join(work, 'unshifted')
        if not os.path.exists(os.path.join(u, 'd550.lst')):
            if os.path.exists(u):
                shutil.rmtree(u)
            shutil.copytree(a.src, u, ignore=shutil.ignore_patterns('*.lst', '*.p', '*.bin', '*.json', '*.txt'))
            ok, err = assemble(u)
            if not ok:
                sys.exit('the unshifted source does not assemble:\n' + err)
            ue, ui = open(os.path.join(u, 'eprom.bin'), 'rb').read(), open(os.path.join(u, 'irom.bin'), 'rb').read()
            if ue != open(EPROM, 'rb').read() or ui != open(IROM, 'rb').read():
                sys.exit('the unshifted source does not assemble to the original images (make check-fw / check-fw-src)')
        free = False
        ok, err = assemble(d)
        if not ok and 'mask ROM names has moved' in err:
            free = True
            ok, err = assemble(d, free=True)
        if not ok and ('Sprungdistanz' in err or 'jump distance' in err):
            # a relative branch spans the place (BF $x in front, x behind): N bytes do not fit into its reach. One
            # byte moves everything behind the place just the same; a reference that did not move is then one byte
            # off instead of N (weaker only where one byte off reads the same value).
            n = shifted_source(a.src, name, label, 1, d)
            head = f'{name}:{label} ({why}), {n} byte (a relative branch spans the place; {a.n or "the full"} padding does not fit)'
            ok, err = assemble(d, free=free)
            if not ok and 'mask ROM names has moved' in err:
                free = True
                ok, err = assemble(d, free=True)
        if not ok:
            bad += 1
            line = f'{head}: DOES NOT ASSEMBLE: ' + ' | '.join(err.split('\n')[:4])
            print(line)
            report.append(line)
            continue
        at = label_address(u, name, label)
        org, cpu = regions[name]
        pl, last, lines = places(a.src, name)
        # address of the fill block: bytes before it in the unshifted listing = its line's address
        fill_at = None
        inc = False
        for ln in open(os.path.join(u, 'd550.lst'), encoding='latin-1'):
            m = re.match(r'^\s*\d+/\s*[0-9A-F]+ :\s+include\s+"([^"]+)"', ln)
            if m:
                inc = m.group(1) == name
                continue
            m = re.match(r'^\(1\)\s*(\d+)/\s*([0-9A-F]+) :', ln)
            if m and inc and int(m.group(1)) == last + 1:
                fill_at = int(m.group(2), 16)
        room = int(RE_FILL.match(lines[last]).group(1))
        moved = []
        st_text, st_ok = static_check(d, name, org, cpu, at, n, fill_at + room - n, u, moved)
        key = f'{name}:{label}'
        if key in wref and wref[key][0] == n and not a.write_ref:
            gone, new = sorted(wref[key][1] - set(moved)), sorted(set(moved) - wref[key][1])
            if gone or new:
                st_ok = False
                st_text += f'; AGAINST shift.ref: {len(gone)} words no longer move, {len(new)} move that did not'
                for w, what in [(w, 'no longer moves') for w in gone[:12]] + [(w, 'moves now') for w in new[:12]]:
                    st_text += f'\n      {what}: {where_is(u, regions, w)}'
            else:
                st_text += '; the same words as in shift.ref'
        elif not a.write_ref:
            st_text += '; no entry in shift.ref for this place and padding'
        newref[key] = (n, set(moved))
        irom_same = open(os.path.join(d, 'irom.bin'), 'rb').read() == open(IROM, 'rb').read()
        kind = ('moves what the mask ROM names: built with FREE_IROM, runs in an emulator only' if free else
                'mask ROM place' if name == 'irom.asm' else
                'mask ROM image = original' if irom_same else 'MASK ROM IMAGE DIFFERS without FREE_IROM')
        if not st_ok or (not free and not irom_same and name != 'irom.asm'):
            bad += 1
        if a.static:
            line = f'{head} at {at:04X}: {kind}; static: {st_text}; no emulator run (--static)'
            print(line, flush=True)
            report.append(line)
            shutil.rmtree(d)
            continue
        use_ref = ref
        if pin_changed(a.src, d):
            # the build changes bytes that the firmware reads as data: compare with the control (see the head of this file)
            pin_source(a.src, d)
            ok, err = assemble(d, free=free)
            if not ok:
                bad += 1
                line = f'{head}: the pinned build DOES NOT ASSEMBLE: ' + ' | '.join(err.split('\n')[:4])
                print(line)
                report.append(line)
                continue
            use_ref = os.path.join(OUT, 'ref-pin')
            kind += '; changes code that is read as data: compared with the control (the read pinned to a copy of the original bytes)'
        rc = emulate(os.path.join(d, 'eprom.bin'), os.path.join(d, 'irom.bin'), os.path.join(d, 'logs'), a.runs)
        diff, missing = compare(use_ref, os.path.join(d, 'logs'), a.runs)
        failed = [nm for nm, code in rc.items() if code]
        nruns = len(rc)
        line = (f'{head} at {at:04X}: {kind}; static: {st_text}; {nruns} runs: '
                + ('all logs equal' if not diff and not missing and not failed else
                   f'{len(diff)} logs DIFFER' + (f', {len(missing)} not compared' if missing else '') + (f', emulator failed in {failed}' if failed else '')))
        print(line, flush=True)
        report.append(line)
        for nm, what, where in diff:
            report.append(f'    {nm}: {what}: {where}')
            print(report[-1])
        for nm, what, where in missing:
            report.append(f'    {nm}: {what}: {where}')
            print(report[-1])
        if diff or missing or failed:
            bad += 1
        elif not a.keep:
            shutil.rmtree(os.path.join(d, 'logs'))
    os.makedirs(OUT, exist_ok=True)
    if a.write_ref:
        if bad:
            sys.exit('shift.ref not written: a place failed')
        with open(os.path.join(a.src, 'shift.ref'), 'w') as f:
            f.write('# The words that move when padding is put at a place (model/tools/fwshift.py run --static): FILE:LABEL N\n'
                    '# and E:xxxx / I:xxxx = offset of the word in the EPROM / mask ROM image. Written with --write-ref after a\n'
                    '# pass with emulator runs was equal on this source; do not edit by hand.\n')
            for k in sorted(newref):
                f.write('%s %d %s\n' % (k, newref[k][0], ' '.join(sorted(newref[k][1]))))
        print(f'{a.src}/shift.ref written: {len(newref)} places')
    rep = 'static-report.txt' if a.static else 'report.txt'
    with open(os.path.join(OUT, rep), 'a' if a.place else 'w') as f:
        f.write('\n'.join(report) + '\n')
    print(('check-fw-shift-static' if a.static else 'check-fw-shift') + f': {len(todo)} places, '
          + (('all pass the static check' if a.static else 'all equal') if not bad else f'{bad} with differences') + f' (build/fw-shift/{rep})')
    sys.exit(1 if bad else 0)


def cmd_build(a):
    name, label = a.place_arg.split(':')
    n = shifted_source(a.src, name, label, a.n, a.out)
    ok, err = assemble(a.out)
    if not ok and 'mask ROM names has moved' in err:
        ok, err = assemble(a.out, free=True)
        print('built with FREE_IROM (the place moves what the mask ROM names)')
    if not ok:
        sys.exit(err)
    print(f'{a.out}: {n} bytes of padding before {label}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    default_src = os.path.join(ROOT, 'fw', 'd550')
    p = sub.add_parser('places')
    p.add_argument('src', nargs='?', default=default_src)
    p.add_argument('-v', '--verbose', action='store_true', help='list every place')
    p = sub.add_parser('ref')
    p.add_argument('src', nargs='?', default=default_src)
    p.add_argument('--runs', nargs='*', default=[])
    p = sub.add_parser('run')
    p.add_argument('src', nargs='?', default=default_src)
    p.add_argument('--set', default='default', choices=['first', 'default', 'all'],
                   help='first: the first place of every region (everything moves); default: first, middle, last; all')
    p.add_argument('--place', action='append', default=[], metavar='FILE:LABEL', help='only these places')
    p.add_argument('--runs', nargs='*', default=[], help='only these runs of fw/cov/runs.txt')
    p.add_argument('-n', type=int, default=259, help='bytes of padding (made odd; at most the last fill block - 1)')
    p.add_argument('--keep', action='store_true', help='keep the logs of places that are equal')
    p.add_argument('--write-ref', action='store_true',
                   help='with --static: write SRC/shift.ref (the words that move, per place) instead of comparing with it. '
                        'Only for a source on which a pass with emulator runs was equal')
    p.add_argument('--static', action='store_true',
                   help='build each shifted source and check it statically only (with the padding taken out again the images '
                        'must be the originals except for words grown by N): seconds per place, no emulator run')
    p = sub.add_parser('build')
    p.add_argument('src')
    p.add_argument('place_arg', metavar='FILE:LABEL')
    p.add_argument('-o', '--out', required=True)
    p.add_argument('-n', type=int, default=259)
    a = ap.parse_args()
    {'places': cmd_places, 'ref': cmd_ref, 'run': cmd_run, 'build': cmd_build}[a.cmd](a)


if __name__ == '__main__':
    main()
