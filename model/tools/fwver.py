#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Two versions of the D-550 EPROM aligned statement by statement (docs/firmware-versions.md).

  fwver.py align [--old IMG]                 the alignment of the old image against the hand-kept v1.02 source
  fwver.py align --check DOC                 make check-fw-versions: the document's table equals the tool's
  fwver.py selftest                          planted faults the check must find

How (no address of this firmware in the tool). The v1.02 side is the source: every statement of main.asm (L:2000-7FFF)
with its address, its bytes (build/fw/eprom.bin) and its operand text (build/fw/d550.lst through fwsrc.source_view). A
statement of v1.02 *corresponds* to the bytes of the old image at its address minus an offset when the bytes are equal,
or equal after every ROM address the operand names by a label is replaced by the old address of the same place: a word
`!label` / `#label` / `label[..]` / `dw label` (also label+n) by the old address of the statement the label stands on
(plus the same distance into it), the displacement of a `$label` branch by the old distance between the two places.
An operand written as a number is compared as it stands (a number that moved is a change, not a shift).
The walk goes through the statements in order with the current offset; at a statement that does not correspond it
looks for the first later statement from which K statements (at least B bytes) correspond at some offset, the nearest
to the current one, with the old side not going back: the statements between are a *change block* (a v1.02 range
against an old range, either may be empty). The old addresses of labels come from the offsets of the walk, so the walk
is repeated until the offsets do not change. What corresponds after relocation is *shift only* and is counted.
The other regions (E:0000-1FFF, B4, B6 = EPROM 8000-FFFF) are compared byte by byte at the same address.
"""
import argparse, bisect, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..')
sys.path.insert(0, HERE)
import fwsrc  # noqa: E402

OLD = os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.01.bin')
NEW = os.path.join(ROOT, 'build', 'fw', 'eprom.bin')
K, B, SEARCH, SPAN = 4, 12, 600, 400
TOKEN = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
BEGIN, END = '<!-- fwver: begin -->', '<!-- fwver: end -->'


def load(src):
    sv = fwsrc.source_view(src)
    lab = {}
    for name, v, lo, hi, _ in fwsrc.FILES:
        for k, a in sv[name][2].items():
            lab[k] = (v, a)
    st = [s for s in sv['main.asm'][1] if 0x2000 <= s[0] < 0x8000]
    names = sorted((a, k) for k, (v, a) in lab.items() if v == 'L' and 0x2000 <= a < 0x8000)
    return st, lab, names


class Walk:
    def __init__(self, st, lab, new, old):
        self.st, self.lab, self.new, self.old = st, lab, new, old
        self.addr = [s[0] for s in st]
        self.len = [(self.addr[i + 1] if i + 1 < len(st) else 0x8000) - self.addr[i] for i in range(len(st))]
        self.off = [0] * len(st)            # old = new - off, for statements that correspond
        self.chg = [False] * len(st)
        self.blocks = []                    # (first, last+1 statement, old lo, old hi)

    def old_of(self, a):
        """The old address of the v1.02 ROM address a (main area): the place in the same statement, or None."""
        if not 0x2000 <= a < 0x8000:
            return a
        i = bisect.bisect_right(self.addr, a) - 1
        if i < 0:
            return None
        if self.chg[i]:
            for f, l, olo, ohi in self.blocks:      # a label at the start of a change block: the old block's start
                if f <= i < l and a == self.addr[f]:
                    return olo
            return None
        return a - self.off[i]

    def corresponds(self, i, o):
        ad, mn, ops, _, _ = self.st[i]
        n = self.len[i]
        a1 = ad - o
        if a1 < 0x2000 or a1 + n > 0x8000:
            return False
        b2, b1 = self.new[ad:ad + n], self.old[a1:a1 + n]
        if b2 == b1:
            return True
        toks = [t for t in TOKEN.findall(ops.split(';')[0]) if t in self.lab and self.lab[t][0] == 'L'
                and 0x2000 <= self.lab[t][1] < 0x8000]
        if not toks:
            return False
        e = bytearray(b2)
        if '$' in ops:
            d = b2[-1] - 256 if b2[-1] > 127 else b2[-1]
            t, nx = self.old_of(ad + n + d), ad + n
            if t is None:
                return False
            e[-1] = (t - (nx - o)) & 0xff
        else:
            vals = {self.lab[t][1] for t in toks} | {self.lab[t][1] + fwsrc.offsets(ops) for t in toks}
            k = 0 if mn in ('dw', 'db') else 1
            while k + 1 < n:
                w = b2[k] | b2[k + 1] << 8
                if w in vals:
                    w1 = self.old_of(w)
                    if w1 is None:
                        return False
                    e[k], e[k + 1] = w1 & 0xff, w1 >> 8
                    k += 2 if mn == 'dw' else 1
                else:
                    k += 1
        return bytes(e) == b1

    def run_from(self, i, o):
        """Statements i... correspond at offset o: K of them and at least B bytes."""
        got, by = 0, 0
        while i < len(self.st) and (got < K or by < B):
            if not self.corresponds(i, o):
                return False
            got, by, i = got + 1, by + self.len[i], i + 1
        return True

    def once(self):
        st, o, i = self.st, 0, 0
        off, chg, blocks = [0] * len(st), [False] * len(st), []
        while i < len(st):
            if self.corresponds(i, o):
                off[i] = o
                i += 1
                continue
            old_lo = self.addr[i] - o
            found = None
            for j in range(i, min(len(st), i + SEARCH)):
                for d in sorted(range(-SPAN, SPAN + 1), key=abs):
                    o2 = o + d
                    if self.addr[j] - o2 < old_lo:
                        continue
                    if self.run_from(j, o2):
                        found = (j, o2)
                        break
                if found:
                    break
            if not found:                       # nothing corresponds to the end: one block to the end
                found = (len(st), o + (0x8000 - self.addr[-1] - self.len[-1]))
            j, o2 = found
            hi = (self.addr[j] - o2) if j < len(st) else 0x8000
            blocks.append((i, j, old_lo, hi))
            for k in range(i, j):
                chg[k] = True
            i, o = j, o2
        return off, chg, blocks

    def solve(self, init):
        self.off = init
        for _ in range(8):
            off, chg, blocks = self.once()
            same = off == self.off and chg == self.chg and blocks == self.blocks
            self.off, self.chg, self.blocks = off, chg, blocks
            if same:
                return True
        return False


def initial(st, new, old):
    """A first guess of the offsets: the most common distance of equal 16-byte runs in front of each statement."""
    pos = {}
    for a in range(0x2000, 0x8000 - 16):
        pos.setdefault(old[a:a + 16], a)
    out, o = [], 0
    for s in st:
        a = s[0]
        if a + 16 <= 0x8000:
            p = pos.get(new[a:a + 16])
            if p is not None and abs(a - p) < SPAN:
                o = a - p
        out.append(o)
    return out


def owner(names, a):
    k = bisect.bisect_right([x[0] for x in names], a) - 1
    while k >= 0 and re.match(r'^L_[0-9A-F]{4}$', names[k][1]):
        k -= 1
    return names[k][1] if k >= 0 else '-'


def align(src, old_path):
    new = open(NEW, 'rb').read()
    old = open(old_path, 'rb').read()
    st, lab, names = load(src)
    w = Walk(st, lab, new, old)
    stable = w.solve(initial(st, new, old))
    rows = []
    for f, l, olo, ohi in w.blocks:
        nlo = w.addr[f] if f < len(st) else 0x8000
        nhi = w.addr[l] if l < len(st) else 0x8000
        who = owner(names, nlo)
        if f == l and f > 0 and w.st[f - 1][1] == 'db' and 'dup' in w.st[f - 1][2]:
            # nothing of v1.02 in the block, and the statement in front is a fill: the bytes are the fill's
            who = 'the fill %04X-%04X' % (w.addr[f - 1], nlo - 1)
        rows.append((nlo, nhi, olo, ohi, who))
    shifted = sum(1 for i in range(len(st)) if not w.chg[i] and new[st[i][0]:st[i][0] + w.len[i]] !=
                  old[st[i][0] - w.off[i]:st[i][0] - w.off[i] + w.len[i]])
    equal = sum(1 for i in range(len(st)) if not w.chg[i]) - shifted
    segs = []
    for i in range(len(st)):
        if w.chg[i]:
            continue
        if segs and segs[-1][3] == w.off[i] and segs[-1][1] == i:
            segs[-1][1] = i + 1
        else:
            segs.append([i, i + 1, None, w.off[i]])
    other = []
    for lo, hi, nm in ((0x0000, 0x2000, 'E'), (0x8000, 0xc000, 'B4'), (0xc000, 0x10000, 'B6')):
        for a in range(lo, hi):
            if new[a] != old[a]:
                other.append('%s:%04X %02X -> %02X' % (nm, a - (0x4000 if nm == 'B6' else 0), old[a], new[a]))
    return dict(stable=stable, rows=rows, equal=equal, shifted=shifted, n=len(st), other=other,
                segs=[(w.addr[s[0]], (w.addr[s[1]] if s[1] < len(st) else 0x8000), s[3], s[1] - s[0]) for s in segs])


def table(r):
    out = ['| v1.02 (L:) | v1.01 (L:) | bytes v1.02 / v1.01 | in (v1.02 name) |', '|---|---|---|---|']
    for nlo, nhi, olo, ohi, nm in r['rows']:
        def rg(lo, hi):
            return '%04X-%04X' % (lo, hi - 1) if hi > lo else 'none (at %04X)' % lo
        out.append('| %s | %s | %d / %d | %s |' % (rg(nlo, nhi), rg(olo, ohi), nhi - nlo, ohi - olo, nm if nm.startswith('the fill') else '`%s`' % nm))
    out.append('')
    out.append('Statements of main.asm: %d; equal: %d; shift only: %d; in change blocks: %d. Other regions: %s.' % (
        r['n'], r['equal'], r['shifted'], r['n'] - r['equal'] - r['shifted'],
        ', '.join(r['other']) if r['other'] else 'equal'))
    return out


def report(r):
    print('alignment %s after the walk' % ('stable' if r['stable'] else 'NOT stable'))
    print('segments (v1.02 range, offset new - old, statements):')
    for lo, hi, o, n in r['segs']:
        print('  L:%04X-%04X  %+d  %d' % (lo, hi - 1, o, n))
    print('\n'.join(table(r)))


def check(r, doc):
    text = open(doc).read()
    if BEGIN not in text or END not in text:
        sys.exit('%s: no table between %s and %s' % (doc, BEGIN, END))
    have = [ln for ln in text.split(BEGIN)[1].split(END)[0].strip().split('\n')]
    want = table(r)
    if not r['stable']:
        print('check-fw-versions: the walk did not settle')
        return 1
    if have != want:
        import difflib
        print('\n'.join(difflib.unified_diff(have, want, 'document', 'tool', lineterm='')))
        print('check-fw-versions: %s differs from the tool' % doc)
        return 1
    print('check-fw-versions: %d change blocks, %d statements shift only, %d equal; the document has the same table'
          % (len(r['rows']), r['shifted'], r['equal']))
    return 0


def selftest(src):
    """Planted faults: a byte of an opcode, an operand word one off, a relative displacement one off, all in places the
    real alignment calls shift only or equal: each must appear as a new change block; and the document with its count
    of shift-only statements one off: the check must fail."""
    import tempfile
    base = align(src, OLD)
    new = open(NEW, 'rb').read()
    st, lab, names = load(src)
    old = bytearray(open(OLD, 'rb').read())
    w = Walk(st, lab, new, bytes(old))
    w.solve(initial(st, new, bytes(old)))
    kinds = {'opcode': None, 'word': None, 'disp': None}
    for i in range(len(st) // 2, len(st)):
        if w.chg[i]:
            continue
        ad, mn, ops, _, _ = st[i]
        o1 = ad - w.off[i]
        toks = [t for t in TOKEN.findall(ops) if t in lab and lab[t][0] == 'L' and 0x2000 <= lab[t][1] < 0x8000]
        if mn in ('call', 'br') and '!' in ops and toks and kinds['word'] is None:
            kinds['word'] = (o1 + 1, 'call/br word at v1.01 L:%04X' % o1)
        elif '$' in ops and kinds['disp'] is None:
            kinds['disp'] = (o1 + w.len[i] - 1, 'displacement at v1.01 L:%04X' % o1)
        elif mn in ('mov', 'and', 'or') and not toks and kinds['opcode'] is None:
            kinds['opcode'] = (o1, 'opcode at v1.01 L:%04X' % o1)
    bad = 0
    for k, (pos, what) in kinds.items():
        old2 = bytearray(old)
        old2[pos] ^= 0x01
        fd, p = tempfile.mkstemp(suffix='.bin')
        os.write(fd, bytes(old2))
        os.close(fd)
        r = align(src, p)
        os.unlink(p)
        found = len(r['rows']) > len(base['rows'])
        print('  planted %-8s (%s): %s' % (k, what, 'found' if found else 'NOT FOUND'))
        bad += not found
    # the document check: the table of docs/firmware-versions.md with the count of shift-only statements one off
    doc = os.path.join(ROOT, 'docs', 'firmware-versions.md')
    text = open(doc).read()
    m = re.search(r'shift only: (\d+);', text)
    if m is None:
        print('  planted doc      (the count of shift-only statements): the document has no count')
        bad += 1
    else:
        fd, p = tempfile.mkstemp(suffix='.md')
        os.write(fd, (text[:m.start(1)] + str(int(m.group(1)) + 1) + text[m.end(1):]).encode())
        os.close(fd)
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            rc = check(base, p)
        os.unlink(p)
        print('  planted doc      (the count of shift-only statements one more): %s' % ('found' if rc else 'NOT FOUND'))
        bad += not rc
    print('fwver selftest: %s' % ('every planted fault found' if not bad else '%d planted faults not found' % bad))
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=('align', 'selftest'))
    ap.add_argument('--old', default=OLD)
    ap.add_argument('--src', default=os.path.join(ROOT, 'fw', 'd550'))
    ap.add_argument('--check')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        sys.exit(selftest(a.src))
    r = align(a.src, a.old)
    if a.check:
        sys.exit(check(r, a.check))
    report(r)


if __name__ == '__main__':
    main()
