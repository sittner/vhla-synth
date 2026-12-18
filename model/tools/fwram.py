#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The RAM map, the scan of unread blocks and the address check of the documents: three commands of fwsrc.py.
They work on the hand-kept source fw/d550 and its listing, as `interface` does, and are called through fwsrc.py:

  fwsrc.py ram [--check DOC | --update DOC]     every address symbol of d550.inc: who writes and reads it (by routine,
                                                from the operands), what the coverage runs show beyond that (accesses
                                                through pointers: build/fw-cov/*.wsum), the sessions whose ranges hold
                                                the sites (fw/d550/sessions.map), and the symbol's comment in d550.inc.
                                                --check: the table of DOC must be the tool's, and every symbol with a
                                                site in a range marked done must have a comment (make check-fw-ram)
  fwsrc.py scan [--src DIR]                     every block "data, not yet read": byte runs that disassemble to a
                                                routine, and clusters of words that are labels (make fw-scan)
  fwsrc.py docs [DOC ...]                       every VIEW:ADDR of the living documents against the listing
                                                (make check-fw-docs)
"""
import bisect
import collections
import glob
import os
import re
import sys

import fwtrace
from fwtrace import VIEWS

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
COV = os.path.join(ROOT, 'build', 'fw-cov')
AREAS = (('internal RAM FE00-FEFF (CPU; FE80-FEFF are the eight register banks)', 0xfe00, 0xff00),
         ('work RAM C000-DFFF (IC23)', 0xc000, 0xe000),
         ('the window 8000-BFFF: tone RAM (T0 / T1) and memory card (C2 / C3) as the EPROM names them', 0x8000, 0xc000),
         ('devices E000-FDFF', 0xe000, 0xfe00))
RAM_HEAD = ('Symbol', 'Address', 'Written by', 'Read by', 'Address taken by', 'In the runs only [E]', 'Sessions', 'What it is')


def read_sessions(src):
    """fw/d550/sessions.map: [(view, lo, hi, session, done)]. One line per range: `VIEW:LO-HI SESSION [done]`."""
    rows = []
    for ln in open(os.path.join(src, 'sessions.map')):
        p = ln.split('#')[0].split()
        if len(p) >= 2:
            v, r = p[0].split(':')
            lo, hi = (int(x, 16) for x in r.split('-'))
            rows.append((v, lo, hi, p[1], len(p) > 2 and p[2] == 'done'))
    return rows


def session_of(rows, v, ad):
    for rv, lo, hi, name, done in rows:
        if rv == v and lo <= ad <= hi:
            return name, done
    return '?', False


def routine_index(fs, s, src):
    """(view, address) -> the routine it belongs to: the tracer's ownership, as `fwsrc.py routines` has it (the
    nearest entry in front that reaches the instruction; an entry = a call target, a jump-table target, a vector,
    the handler a vector's slot jumps to, a block with a header of its own), named by its label in the source."""
    t = s.t
    sv = fs.source_view(src)
    entries = {v: set() for v in VIEWS}
    for v in VIEWS:
        for x in t.code[v]:
            k = t.labels[v][x]
            if k & {'SUB', 'JTAB'}:
                entries[v].add(x)
            if any(q.startswith('VEC') for q in k):
                # as fwsrc.routines: through fall-through code to the first jump, then through instructions that are
                # nothing but a jump (the slot), to the handler; the slots are entries of their own
                cur, via = (v, x), None
                for _ in range(8):
                    sc = list(t.succ[cur])
                    if len(sc) != 1 or not (sc[0][0] == 'j' or (sc[0][0] == 'f' and via is None)):
                        break
                    if sc[0][0] == 'j':
                        via = cur
                        entries[cur[0]].add(cur[1])
                    cur = (sc[0][1], sc[0][2])
                entries[cur[0]].add(cur[1])
    name = {}
    for fname, v, lo, hi, _ in fs.FILES:
        lines = open(os.path.join(src, fname)).read().split('\n')
        for lb, ad in sv[fname][2].items():
            name.setdefault((v, ad), lb)
        for i, ln in enumerate(lines):                      # a block with a header of its own is a routine (fwsrc.routines)
            m = fs.RE_HEAD.match(ln)
            if m and m.group(2) == v and sv[fname][2].get(m.group(1)) == int(m.group(3), 16):
                entries[v].add(int(m.group(3), 16))
    order = {v: sorted(entries[v]) for v in VIEWS}
    # an instruction belongs to the nearest entry in front of it
    # *that reaches it* without following calls, as in fwsrc.routines; one reached only from an entry behind it or
    # from another view to the first such entry. Only code that nothing reaches (it stands between `; unreached:`
    # marks and its sites carry a star) has no such owner: it is listed with the entry in front of it in the text.
    reach = fs.reach_owner(t, order)

    # in view E the code that nothing reaches behind the last instruction its entry in front reaches is
    # not that routine's tail but the low image's copy of the mask ROM (E:07BD-1A25, behind ctest_la32_int): its
    # sites belong to the nearest label in front of them, the copy's own (E_0BAA = la32_int's copy). Only view E: in
    # the other views such code is a routine's dead tail (voice_loop*, xfer_progress*) and stays with it
    last = {}
    for (rv, ra), (ev, ea) in reach.items():
        if rv == ev and ra > last.get((ev, ea), -1):
            last[(ev, ea)] = ra
    labs = {v: sorted(ad for (lv, ad) in name if lv == v) for v in VIEWS}

    def owner(v, ad):
        if (v, ad) in reach:
            return name.get(reach[(v, ad)], fwtrace.lab(*reach[(v, ad)]))
        k = bisect.bisect_right(order[v], ad) - 1
        if k < 0:
            return '%s:%04X' % (v, ad)
        e = order[v][k]
        j = bisect.bisect_right(labs[v], ad) - 1
        if v == 'E' and (v, e) in last and ad > last[(v, e)] and j >= 0 and labs[v][j] > last[(v, e)]:
            return name[(v, labs[v][j])]
        return name.get((v, e), fwtrace.lab(v, e))
    return owner, sv


def stack_line(runs):
    """The lowest SP of the coverage runs, from their .calls files (emulator --calls)."""
    low = None
    for r in runs:
        p = os.path.join(COV, r + '.calls')
        if not os.path.exists(p):
            return None
        for ln in open(p):
            if ln.startswith('S '):
                sp, at = ln.split()[1:3]
                if low is None or int(sp, 16) < low[0]:
                    low = (int(sp, 16), at, r)
    return low


def ram_rows(fs, s, a):
    """The tables of the RAM map: {area: [row tuples]}, the stack line, and the list of faults (symbols that need a
    comment and have none)."""
    src = a.src
    owner, sv = routine_index(fs, s, src)
    sess = read_sessions(src)
    alias = {}
    val = fs.inc_symbols(src, alias)
    comment, order, size = {}, [], {}
    for ln in open(os.path.join(src, 'd550.inc')):
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)\s+equ\s+([^;]+?)\s*(?:;\s*(.*))?$', ln.rstrip('\n'))
        if m and m.group(1) in val and val[m.group(1)] >= 0x8000:
            order.append(m.group(1))
            c = (m.group(3) or '').strip()
            # the size field: a comment that begins with `{N}`, N bytes in
            # decimal. A symbol with a description and no field is one byte; one without a description has no size
            # yet (its session has not read it)
            ms = re.match(r'^\{(\d+)\}\s*', c)
            if ms:
                size[m.group(1)] = int(ms.group(1))
                c = c[ms.end():]
            elif c:
                size[m.group(1)] = 1
            comment[m.group(1)] = c
    syms = set(order)
    base = lambda n: alias[n] if n in alias and alias[n] in syms else n
    use = collections.defaultdict(lambda: collections.defaultdict(list))   # symbol -> class -> [(routine, view, ad, dead)]
    seen_sess = collections.defaultdict(set)
    own_use = collections.defaultdict(lambda: collections.defaultdict(list))   # the same for the sites that name an alias itself
    own_sess = collections.defaultdict(set)
    for fname, v, lo, hi, _ in fs.FILES:
        for ad, mn, ops, dead, line in sv[fname][1]:
            if mn in ('db', 'dw'):
                continue
            for m in fs.RE_ID.finditer(ops):
                n = m.group(1)
                if n not in syms:
                    continue
                cls = fs.access(mn, ops, m.start())
                b = base(n)
                use[b][cls].append((owner(v, ad), v, ad, dead))
                seen_sess[b].add(session_of(sess, v, ad))
                if b != n:
                    # a symbol defined as another one +- n is counted with that one (the lines above),
                    # and its own row lists the sites that name it: a named part (a setting, a parameter of the
                    # temporary area) must not lose its readers to the block's row
                    own_use[n][cls].append((owner(v, ad), v, ad, dead))
                    own_sess[n].add(session_of(sess, v, ad))
    # what the coverage runs show: accesses to the bytes of each symbol by routine (emulator --watch-sum)
    import fwcov
    runs = [r[0] for r in fwcov.runs()]
    low = stack_line(runs)
    addr_syms = sorted((val[n], n) for n in order if n not in alias or alias[n] not in syms)
    keys = [x[0] for x in addr_syms]
    # extents must nest: a symbol inside another's extent is a named part of it (a word's high byte, a parameter of
    # a block); two extents that cross are a wrong size
    ext = sorted((val[n], val[n] + size[n], n) for _, n in addr_syms if n in size)
    cross = []
    for i, (lo1, hi1, n1) in enumerate(ext):
        for lo2, hi2, n2 in ext[i + 1:]:
            if lo2 >= hi1:
                break
            if hi2 > hi1 and lo2 > lo1:
                cross.append(f'`{n1}` ({lo1:04X}-{hi1 - 1:04X}) and `{n2}` ({lo2:04X}-{hi2 - 1:04X}) cross: a size in d550.inc is wrong')

    def sym_at(ad):
        """The symbol a watched access at `ad` belongs to, and how that is known: 'in' (inside the extent of a
        symbol with a size: the innermost one), 'nosize' (behind a symbol whose size is not given: the old rule,
        marked in the row), or None (behind the end of the last symbol in front: no symbol covers it)."""
        k = bisect.bisect_right(keys, ad) - 1
        j = k
        while j >= 0 and ad - keys[j] < 0x2000:
            n = addr_syms[j][1]
            if n in size and keys[j] <= ad < keys[j] + size[n]:
                return n, 'in'
            if n not in size and keys[j] == ad:
                return n, 'in'
            j -= 1
        if k >= 0 and addr_syms[k][1] not in size:
            return addr_syms[k][1], 'nosize'
        return None, None
    nosize = collections.defaultdict(set)                    # symbol -> addresses behind its first byte counted with it
    uncovered = collections.defaultdict(lambda: [0xffff, 0, set()])   # area start of a gap -> [lowest, highest, routines]
    seen = collections.defaultdict(lambda: {'W': set(), 'R': set()})
    span = collections.defaultdict(lambda: [set(), 0xffff, 0])     # (routine, direction) -> [symbols, lowest, highest address]
    have_sum = True
    for r in runs:
        p = os.path.join(COV, r + '.wsum')
        if not os.path.exists(p):
            have_sum = False
            break
        for ln in open(p):
            d, at, pc, _ = ln.split()
            av, ad = at.split(':')
            ad = int(ad, 16)
            if av not in ('R', 'T0', 'T1', 'C2', 'C3') or pc == 'INT' or (low and ad >= low[0] and ad < 0xe000):
                continue
            if av == 'R' and not (0xc000 <= ad < 0xe000 or 0xfe00 <= ad < 0xfe80):
                continue
            pv, pa = pc.split(':')
            if pv not in VIEWS:
                continue
            rt = owner(pv, int(pa, 16))
            sym, how = sym_at(ad)
            if sym is None:
                k = bisect.bisect_right(keys, ad) - 1
                if k < 0:
                    continue
                g = uncovered[addr_syms[k][1]]               # the gap behind this symbol
                g[0], g[1] = min(g[0], ad), max(g[1], ad)
                g[2].add(rt)
                span[(rt, d)][1] = min(span[(rt, d)][1], ad)
                span[(rt, d)][2] = max(span[(rt, d)][2], ad)
                continue
            if how == 'nosize':
                nosize[sym].add(ad)
            seen[sym][d].add(rt)
            span[(rt, d)][0].add(sym)
            span[(rt, d)][1] = min(span[(rt, d)][1], ad)
            span[(rt, d)][2] = max(span[(rt, d)][2], ad)
    # a routine that writes 30 symbols or more in the runs, or reads 100 or more, sweeps an area (the init's clears,
    # the memory test, block copies): it is named once above the tables with its span, not in every row. (A routine
    # that reads many parameters through a pointer, as voice_start, stays in the rows.)
    sweep = {k: v for k, v in span.items() if len(v[0]) >= (30 if k[1] == 'W' else 100)}
    for n in seen:
        for d in 'WR':
            seen[n][d] -= {rt for rt, dd in sweep if dd == d}

    def who(items):
        cnt = collections.OrderedDict()
        for rt, v, ad, dead in sorted(items, key=lambda x: (x[1] != 'L', x[1], x[2])):
            cnt.setdefault(rt, [0, True])
            cnt[rt][0] += 1
            cnt[rt][1] &= dead
        names = ['`%s`%s%s' % (rt, '*' if c[1] else '', ' ×%d' % c[0] if c[0] > 1 else '') for rt, c in cnt.items()]
        return ', '.join(names[:6]) + (' and %d more' % (len(names) - 6) if len(names) > 6 else '') or '-'

    tabs, faults = collections.OrderedDict((ar[0], []) for ar in AREAS), list(cross)
    adr = lambda n: '%04X' % val[n] if size.get(n, 1) == 1 else '%04X-%04X' % (val[n], val[n] + size[n] - 1)
    for n in sorted(order, key=lambda x: (val[x], x in alias and alias[x] in syms, order.index(x))):
        area = next((ar[0] for ar in AREAS if ar[1] <= val[n] < ar[2]), None)
        if area is None:
            continue
        if n in alias and alias[n] in syms:
            off = val[n] - val[alias[n]]
            u = own_use.get(n, {})
            ss = sorted(own_sess.get(n, ()), key=lambda x: (len(x[0]), x[0]))
            row = ('`%s`' % n, adr(n), who(u.get('W', []) + u.get('RW', [])), who(u.get('R', []) + u.get('RW', [])),
                   who(u.get('A', [])), '-', ', '.join(x + ('' if d else ' (open)') for x, d in ss) or '-',
                   ('= `%s` %s %d: also counted there. ' % (alias[n], '+' if off >= 0 else '−', abs(off))) + comment[n])
            tabs[area].append(row)
            continue
        u = use.get(n, {})
        w = u.get('W', []) + u.get('RW', [])
        r = u.get('R', []) + u.get('RW', [])
        decl_w = {x[0] for x in w}
        decl_r = {x[0] for x in r}
        extra = []
        if have_sum:
            # a routine that sets or clears a bit reads the byte: that is no reader of its own
            ew, er = sorted(seen[n]['W'] - decl_w), sorted(seen[n]['R'] - decl_r - decl_w)
            if ew:
                extra.append('W: ' + ', '.join('`%s`' % x for x in ew[:5]) + (' and %d more' % (len(ew) - 5) if len(ew) > 5 else ''))
            if er:
                extra.append('R: ' + ', '.join('`%s`' % x for x in er[:5]) + (' and %d more' % (len(er) - 5) if len(er) > 5 else ''))
        ss = sorted(seen_sess.get(n, ()), key=lambda x: (len(x[0]), x[0]))
        if any(d for _, d in ss) and not comment[n]:
            faults.append(f'`{n}` ({val[n]:04X}) has sites in a range that is marked done (session '
                          + ', '.join(x for x, d in ss if d) + ') and no comment in d550.inc')
        if n in nosize:
            extra.append('(no size: also counts %04X-%04X)' % (min(nosize[n]), max(nosize[n])))
        tabs[area].append(('`%s`' % n, adr(n), who(w), who(r), who(u.get('A', [])), '; '.join(extra) or '-',
                           ', '.join(x + ('' if d else ' (open)') for x, d in ss) or 'no operand names it',
                           comment[n].replace('|', '/') or '-'))
    stack = ('no .calls files in build/fw-cov: make fw-cov' if low is None else
             'lowest SP of the %d coverage runs: %04XH (run %s, at %s)' % (len(runs), low[0], low[2], low[1]))
    sweeps = '; '.join(('writing: ' if d == 'W' else 'reading: ')
                       + ', '.join('`%s` (%04X-%04X)' % (k[0], v[1], v[2]) for k, v in sorted(sweep.items(), key=lambda kv: kv[1][1]) if k[1] == d)
                       for d in 'WR' if any(k[1] == d for k in sweep)) or 'none'
    sw = {rt for rt, _ in sweep}
    # (a gap that only the area sweeps touch - the memory test, the clears - says nothing about a cell: left out)
    gaps = '; '.join('%04X-%04X behind `%s` (%s)' % (g[0], g[1], n, ', '.join('`%s`' % x for x in sorted(g[2] - sw)[:4])
                                                    + (' and %d more' % (len(g[2] - sw) - 4) if len(g[2] - sw) > 4 else ''))
                     for n, g in sorted(uncovered.items(), key=lambda kv: kv[1][0]) if g[2] - sw) or 'none'
    unsized = collections.Counter()
    for n in nosize:
        for x, d in sorted(seen_sess.get(n, ())) or [('no operand', False)]:
            unsized[x] += 1
    owe = ', '.join('%s: %d' % kv for kv in sorted(unsized.items(), key=lambda kv: (len(kv[0]), kv[0]))) or 'none'
    return tabs, (stack, sweeps, gaps, '%d (by the sessions of their sites: %s)' % (len(nosize), owe)), faults, have_sum


def ram_text(tabs, stack):
    stack, sweeps, gaps, owe = stack
    out = ['Stack: ' + stack + '.', '',
           'Area sweeps in the runs (a routine that writes 30 symbols or more, or reads 100 or more; named here, not in the rows): '
           + sweeps + '.', '',
           'Addresses the runs access that no symbol covers (behind the end of the symbol in front, which has a size; without what only the sweeps touch): '
           + gaps + '.', '',
           'Symbols without a size that the runs access behind their first byte (the row says "no size"; their sessions give it): '
           + owe + '.', '']
    for area, rows in tabs.items():
        out += ['**' + area + '**', '', '| ' + ' | '.join(RAM_HEAD) + ' |', '|' + '---|' * len(RAM_HEAD)]
        out += ['| ' + ' | '.join(r) + ' |' for r in rows]
        out.append('')
    return out


def ram(fs, s, a):
    tabs, stack, faults, have_sum = ram_rows(fs, s, a)
    text = ram_text(tabs, stack)
    doc = a.check or a.update
    errors = list(faults)
    if not have_sum:
        errors.append('build/fw-cov/*.wsum missing for a run: make fw-cov (the column "In the runs only" needs them)')
    if doc:
        lines = open(doc).read().split('\n')
        try:
            i = next(k for k, ln in enumerate(lines) if ln.startswith('<!-- fw-ram:table begin'))
            j = next(k for k, ln in enumerate(lines) if ln.startswith('<!-- fw-ram:table end'))
        except StopIteration:
            sys.exit(f'{doc}: no `<!-- fw-ram:table begin -->` ... `<!-- fw-ram:table end -->`')
        if a.update:
            open(doc, 'w').write('\n'.join(lines[:i + 1] + text + lines[j:]))
            print(f'{doc}: the RAM map rewritten')
        else:
            have = lines[i + 1:j]
            if have != text:
                hs, ts = set(have), set(text)
                for ln in [x for x in text if x not in hs][:12]:
                    errors.append('the tool has, the document does not: ' + ln[:150])
                for ln in [x for x in have if x not in ts][:12]:
                    errors.append('the document has, the tool does not: ' + ln[:150])
                if hs == ts:
                    errors.append('the same rows in another order')
    else:
        print('\n'.join(text))
    for e in errors:
        print('ram: ' + e)
    n = sum(len(r) for r in tabs.values())
    described = sum(1 for rows in tabs.values() for r in rows if r[-1] != '-')
    print(f'ram: {n} symbols, {described} with a description; ' + stack[0] + '; '
          + ('no difference' + (' to ' + doc if a.check else '') if not errors else f'{len(errors)} differences'))
    sys.exit(1 if errors else 0)


# ---- scan: is there code, or a table of addresses, inside a block nobody has read? ---------------------------------
def image_bytes(a):
    ep = open(a.eprom, 'rb').read()
    ir = open(a.irom, 'rb').read()
    return {'irom.asm': lambda x: ir[x], 'main.asm': lambda x: ep[x], 'bank4.asm': lambda x: ep[x],
            'bank6.asm': lambda x: ep[x + 0x4000], 'eprom_low.asm': lambda x: ep[x]}


def open_blocks(fs, src, sv):
    """[(file, view, first address, last address, label)] of the `db` / `dw` blocks whose comment says "data, not yet read"."""
    out = []
    for fname, v, lo, hi, _ in fs.FILES:
        st = sv[fname][1]
        lines = open(os.path.join(src, fname)).read().split('\n')
        by_line = {line: k for k, (ad, mn, ops, dead, line) in enumerate(st)}
        label, whole, blk = None, '', None
        for i, ln in enumerate(lines, 1):
            m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):', ln)
            if m:
                label, whole = m.group(1), ''
            elif ln.startswith(';'):
                if i > 1 and not lines[i - 2].startswith(';'):
                    whole = ''
                whole += ln
            if i not in by_line:
                continue
            k = by_line[i]
            ad, mn = st[k][0], st[k][1]
            end = (st[k + 1][0] if k + 1 < len(st) else hi) - 1
            if mn in ('db', 'dw') and 'not yet read' in whole and end >= ad:
                if blk and blk[4] == label and blk[3] == ad - 1:
                    blk[3] = end
                else:
                    blk = [fname, v, ad, end, label]
                    out.append(blk)
            elif mn not in ('db', 'dw'):
                whole = ''
    return [tuple(b) for b in out]


def scan(fs, s, a):
    """Every block "data, not yet read" of the source: (B) byte runs that disassemble, from some offset, through at
    least three instructions to a RET / RETI / unconditional BR inside the block, with every `!addr16` / `$addr`
    target either an instruction of the traced code, a place inside the run itself, or RAM / I/O; (A) two or more
    words within 16 bytes that are labels of the source. A run of which seven bytes in ten are printable characters
    is taken as text and not reported, and so is one that uses a mnemonic, a register or an SFR the traced code
    uses nowhere (the firmware has no CALLT; tables are full of such bytes). (C) a block that an
    unconditional BR directly in front of it skips exactly and whose bytes disassemble exactly to its end, where
    traced code goes on: a second entry of the code behind it that nothing uses. Reported per block; exit status 0
    (it is a search)."""
    t = s.t
    sv = fs.source_view(a.src)
    rd = image_bytes(a)
    labels = {}                                              # (view, address) -> label, ROM only
    for fname, v, lo, hi, _ in fs.FILES:
        for lb, ad in sv[fname][2].items():
            labels.setdefault((v, ad), lb)
    code_at = {v: set(t.code[v]) for v in VIEWS}
    # what the traced code uses: mnemonics and operand words (register and SFR names). A run that needs a mnemonic or
    # an SFR the firmware uses nowhere (CALLT, PWM0, an unnamed address in FF00-FFFF) is taken as data
    known = set()
    for v in VIEWS:
        for pc in t.code[v]:
            known.update(re.findall(r'[A-Z][A-Z0-9/]*', t.tab[v][pc][2]))
    n_blocks = n_code = n_words = 0
    for fname, v, lo, hi, label in open_blocks(fs, a.src, sv):
        n_blocks += 1
        found = []
        # B: code
        ends = {}
        for start in range(lo, hi + 1):
            pc, insns = start, []
            while lo <= pc <= hi and len(insns) < 200:
                row = t.tab[v].get(pc) if hasattr(t.tab[v], 'get') else t.tab[v][pc]
                if row is None:
                    break
                ln_, flags, txt = row[0], row[1], row[2]
                mnem = txt.split()[0] if txt.split() else '?'
                if ln_ <= 0 or pc + ln_ - 1 > hi or not re.fullmatch(r'[A-Z][A-Z0-9]*', mnem) or '?' in txt or mnem in ('ILLEGAL', 'DB'):
                    insns = None
                    break
                insns.append((pc, txt))
                if mnem in ('RET', 'RETI') or (mnem == 'BR' and not txt.split()[1].startswith('$') or mnem == 'BR'):
                    break
                pc += ln_
            else:
                insns = None
            if not insns or len(insns) < 3 or insns[-1][1].split()[0] not in ('RET', 'RETI', 'BR'):
                continue
            ok = True
            inside = {p for p, _ in insns}
            for p, txt in insns:
                for m in re.finditer(r'([!$])0?([0-9A-F]{4})H', txt):
                    tg = int(m.group(2), 16)
                    mnem = txt.split()[0]
                    is_flow = m.group(1) == '$' or mnem in ('CALL', 'BR')
                    tv = 'L' if tg < 0x8000 else v
                    if tg >= 0xc000 and not is_flow:
                        continue
                    if is_flow and not (tg in inside or (tv in code_at and tg in code_at[tv]) or (tv, tg) in labels and lo <= tg <= hi):
                        ok = False
                    if not is_flow and tg < 0xc000 and (tv, tg) not in labels:
                        ok = False
            for p, txt in insns:
                if any(w not in known for w in re.findall(r'(?<![0-9A-F])[A-Z][A-Z0-9/]*', re.sub(r'\b0?[0-9A-F]+H\b', '', txt))) \
                        or re.search(r'(?<![0-9A-F#])0FF[0-9A-F]{2}H', txt):
                    ok = False
            # a text is no routine although it disassembles (56H, RET, is the letter V): seven bytes of ten printable
            last = insns[-1][0] + t.tab[v][insns[-1][0]][0]
            raw = [rd[fname](x) for x in range(insns[0][0], last)]
            if sum(1 for x in raw if 0x20 <= x <= 0x7e) * 10 >= len(raw) * 7:
                ok = False
            # a run of one repeated instruction is a table of equal bytes, not a routine
            if ok and len({x[1] for x in insns[:-1]}) >= 2:
                end = insns[-1][0]
                if end not in ends or insns[0][0] < ends[end][0][0]:
                    ends[end] = insns
        for end, insns in sorted(ends.items()):
            n_code += 1
            found.append('  code? %s:%04X-%04X, %d instructions: %s' % (v, insns[0][0], end, len(insns),
                                                                     ' ; '.join(' '.join(x[1].split()) for x in insns[:6])
                                                                     + (' ...' if len(insns) > 6 else '')))
        # C: a block that a jump directly in front skips exactly, whose bytes disassemble exactly to
        # its end, with traced code behind it: an entry nothing uses, in front of the code it runs on into (L:2EBA,
        # `mov IR_FE3D,#00H` behind `br $L_2EBD`: one instruction, so rule B, which wants three and an end inside
        # the block, cannot see it)
        front = next((p for p in range(lo - 4, lo) if p in code_at[v] and p + t.tab[v][p][0] == lo), None)
        if front is not None and hi + 1 in code_at[v] and not any(e == hi for e in ends):
            ftxt = t.tab[v][front][2]
            m = re.search(r'[!$]0?([0-9A-F]{4})H', ftxt)
            if ftxt.split()[0] == 'BR' and m and int(m.group(1), 16) == hi + 1:
                pc, insns = lo, []
                while pc <= hi:
                    row = t.tab[v][pc]
                    txt = row[2]
                    mnem = txt.split()[0] if txt.split() else '?'
                    if row[0] <= 0 or pc + row[0] - 1 > hi or not re.fullmatch(r'[A-Z][A-Z0-9]*', mnem) or '?' in txt \
                            or mnem in ('ILLEGAL', 'DB', 'RET', 'RETI', 'BR') \
                            or any(w not in known for w in re.findall(r'(?<![0-9A-F])[A-Z][A-Z0-9/]*', re.sub(r'\b0?[0-9A-F]+H\b', '', txt))):
                        insns = None
                        break
                    insns.append((pc, txt))
                    pc += row[0]
                if insns:
                    n_code += 1
                    found.append('  code? %s:%04X-%04X, %d instruction%s that the jump at %s:%04X skips and that run%s on into %s:%04X: %s'
                                 % (v, lo, hi, len(insns), '' if len(insns) == 1 else 's', v, front, 's' if len(insns) == 1 else '',
                                    v, hi + 1, ' ; '.join(' '.join(x[1].split()) for x in insns[:6])))
        # A: words that are labels, two or more within 16 bytes
        hits = []
        for x in range(lo, hi):
            w = rd[fname](x) | rd[fname](x + 1) << 8
            wv = 'L' if w < 0x8000 else v
            if 0x0080 <= w < 0xc000 and (wv, w) in labels and not (lo <= w <= hi and wv == v):
                hits.append((x, w, labels[(wv, w)]))
        near = [h for k, h in enumerate(hits) if any(o is not h and abs(o[0] - h[0]) <= 16 and (o[0] - h[0]) % 2 == 0 for o in hits)]
        if near:
            n_words += 1
            found.append('  words that are labels (%d, two or more within 16 bytes): ' % len(near)
                         + ', '.join('%04X: %04X = %s' % h for h in near[:8]) + (' ...' if len(near) > 8 else ''))
        if found:
            print('%s %s:%04X-%04X (%s, %d bytes)' % (fname, v, lo, hi, label, hi - lo + 1))
            print('\n'.join(found))
    print(f'scan: {n_blocks} blocks "data, not yet read"; {n_code} byte runs that read as a routine; '
          f'{n_words} blocks with words that are labels')
    sys.exit(0)


# ---- docs: the addresses in the living documents -----------------------------------------------------------------
RE_DATED = re.compile(r'^#{1,6} .*\(?\b20\d\d-\d\d-\d\d\b')


def doc_addresses(fs, sv, path):
    """Every VIEW:ADDR of a document against the listing, as fwsrc.check_addresses does for comments. Exempt by rule:
    a section whose heading carries a date (a record of that day, the date in parentheses at its end; a document whose
    title carries one is such a record as a whole), and text inside ``` fences that is not ours to check is checked
    all the same. Returns (number checked, [messages])."""
    starts, ends = fs.statement_bounds(sv)
    # a document may name a byte inside a table or a fill block (entry 38 of a table; "BF00-BFFF is erased"): an
    # address inside a `db` / `dw` statement is good. Inside an instruction it is wrong, as in a comment.
    data = {}
    for fname, v, lo, hi, _ in fs.FILES:
        st = sv[fname][1]
        for k, (ad, mn, ops, dead, line) in enumerate(st):
            if mn in ('db', 'dw'):
                data.setdefault(v, []).append((ad, (st[k + 1][0] if k + 1 < len(st) else hi) - 1))
    in_data = lambda cv, x: any(a0 <= x <= a1 for a0, a1 in data.get(cv, ()))
    n, bad, dated, level = 0, [], False, 0
    for i, ln in enumerate(open(path).read().split('\n'), 1):
        m = re.match(r'^(#{1,6}) ', ln)
        if m:
            lv = len(m.group(1))
            if RE_DATED.match(ln):
                dated, level = True, lv
            elif dated and lv <= level:
                dated = False
        if dated:
            continue
        for cv, ad, end in fs.comment_addresses(ln):
            n += 1
            if ad not in starts.get(cv, ()) and not in_data(cv, ad):
                near = max((x for x in starts.get(cv, ()) if x < ad), default=None)
                bad.append(f'{path}:{i}: {cv}:{ad:04X} is not the start of a statement'
                           + (f' (the one before it starts at {near:04X})' if near is not None else ''))
            if end is not None:
                n += 1
                if end < ad or (end not in starts.get(cv, ()) and end not in ends.get(cv, ()) and not in_data(cv, end)):
                    bad.append(f'{path}:{i}: {cv}:{ad:04X}-{end:04X}: {end:04X} is neither the start nor the last byte of a statement')
    return n, bad


def docs(fs, a):
    """docs [DOC ...]: without a list every docs/*.md that is not a brief (docs/brief-*.md: written before the work
    they describe). Dated sections are skipped by doc_addresses."""
    sv = fs.source_view(a.src)
    paths = a.names or sorted(p for p in glob.glob(os.path.join(ROOT, 'docs', '*.md'))
                              if not os.path.basename(p).startswith('brief-'))
    total, bad = 0, []
    for p in paths:
        n, b = doc_addresses(fs, sv, p)
        total += n
        bad += b
        if n:
            print('%-40s %5d addresses, %d wrong' % (os.path.relpath(p, ROOT), n, len(b)))
    for m in bad:
        print('  ' + os.path.relpath(m, ROOT) if m.startswith('/') else '  ' + m)
    print(f'docs: {total} addresses in {len(paths)} documents checked against the listing, {len(bad)} wrong')
    sys.exit(1 if bad else 0)
