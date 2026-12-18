#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The emulator-measured figures of the firmware's comments and documents, generated from the coverage runs.

  fwetimes.py update     rewrite fw/cov/etimes.txt from build/fw-cov/*.calls and every keyed figure of the documents
                         from it (make fw-etimes-update)
  fwetimes.py check      the documents' keyed figures against fw/cov/etimes.txt, that file against the runs, the runs
                         against their inputs (make check-fw-etimes); exit status 1 on any difference
  fwetimes.py list       every key the documents quote, with the value and the text (information)

A keyed figure is a number with its unit, followed by its key in braces: "11.2 ms {e:message_show.mean}". The key is
  NAME.QUANTITY          over the run set `cov`: every run of fw/cov/runs.txt (make fw-cov; the cycle mode, the
                         emulator's default: runs.txt gives no --fast)
  NAME.QUANTITY@RUN      over the one run RUN of runs.txt (the same mode)
NAME is a label of fw/d550 (resolved to its VIEW:ADDR by the listing of make check-fw). QUANTITY, from the emulator's
--calls statistics of the entry NAME (a C line: reached by CALL; else its I line: an interrupt handler):
  calls                  the number of calls (summed over the runs)
  stack / stack_int      the deepest stack below the caller's SP in bytes, the return address included, without /
                         with the interrupts served inside (the most of the runs)
  min mean max           the time from the call to the end of the return, the interrupts served inside included, in
                         us (the least / the mean weighted by calls / the most of the runs)
  min_x mean_x max_x     the same without those interrupts
and of a --mark NAME (fwcov.py marks L:243D main_loop, L:2015, L:2018 in every run):
  passes                 the executions of the marked instruction
  dist_min dist_mean dist_max   the time between two executions in us (the mean weighted by the distances' count)
  rate                   executions per second, 1e6 / dist_mean
and one key of the run set itself:
  runs.stack_used        the stack the runs use: DFFFH (power_on's SP) minus the lowest SP of the runs (their S lines)
The figure's unit says how the value is shown: us / µs, ms, s for the times; a count or bytes have no scale (a word
behind the figure such as "calls" or "bytes" may stand between the figure and the key). The text's rounding is the
rule: the value shown with the figure's own number of decimals (and its thousands groups, "35 000", if it has them)
must be the figure's text. No tolerance beyond that.

fw/cov/etimes.txt holds exactly the keys the documents quote, with their values, and the input hash of the run set it
was made from (build/fw-cov/inputs.sha256, fwcov.py stamp_inputs: the emulator's sources, the images, the run list
and its scripts). check refuses when the run set's stamp is missing or does not match today's inputs (an emulator
change: rerun make fw-cov, then make fw-etimes-update), when etimes.txt was made from another run set, when it
differs from what the runs give, when a document's figure differs from it, when a key has no measurement and when a
marker has no figure in front of it. Documents: fw/d550/*.asm and docs/firmware*.md.
"""
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwcov  # noqa: E402

ROOT = fwcov.ROOT
GEN = os.path.join(ROOT, 'fw', 'cov', 'etimes.txt')
DOCS = ('fw/d550/*.asm', 'docs/firmware*.md')
CALLQ = ('calls', 'stack', 'stack_int', 'min', 'mean', 'max', 'min_x', 'mean_x', 'max_x')
MARKQ = ('passes', 'dist_min', 'dist_mean', 'dist_max', 'rate')
TIMEQ = {'min', 'mean', 'max', 'min_x', 'mean_x', 'max_x', 'dist_min', 'dist_mean', 'dist_max'}
SCALE = {'us': 1.0, 'µs': 1.0, 'ms': 1e3, 's': 1e6}
WORDS = r'(?:times|calls|bytes|passes|x|a second)'
# a figure, its unit or word, the key: "11.2 ms {e:message_show.mean}", "2831 calls {e:note_basic.calls}"
RE_FIG = re.compile(r'(?<![\w.])(\d{1,3}(?:[  ]\d{3})+|\d+)(?:\.(\d+))?(?:[  ]?(µs|us|ms|s)(?![\w])|[  ]' + WORDS
                    + r')?[  ]?\{e:([^}]*)\}')
RE_MARK = re.compile(r'\{e:([^}]*)\}')
RE_KEY = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*)\.([a-z_]+)(?:@([A-Za-z0-9_-]+))?$')


def labels():
    """{label: ['VIEW:ADDR', ...]} of fw/d550 from the listing (make check-fw): the label's own address first, then every
    instruction `br !LABEL` (a vector's slot, B6:8000 in front of engine_init): the emulator counts an interrupt
    handler under its slot (the PC at the entry) and a call through such a jump under the jump"""
    import fwsrc
    sv = fwsrc.source_view(os.path.join(ROOT, 'fw', 'd550'))
    out, jumps = {}, {}
    for fname, x in sv.items():
        if fname == '.src':
            continue
        v, st, labs = x
        for lb, ad in labs.items():
            out.setdefault(lb, []).insert(0, '%s:%04X' % (v, ad))
        for ad, mn, ops, *_ in st:
            if mn == 'br' and ops.startswith('!') and re.match(r'^![A-Za-z_][A-Za-z0-9_]*$', ops):
                jumps.setdefault(ops[1:], []).append('%s:%04X' % (v, ad))
    for lb, js in jumps.items():
        if lb in out:
            out[lb] += js
    return out


def read_calls(run):
    """{('C'|'I'|'M', 'VIEW:ADDR'): fields} of build/fw-cov/RUN.calls"""
    p = os.path.join(fwcov.OUT, run + '.calls')
    if not os.path.exists(p):
        sys.exit(f'{p} missing: make fw-cov')
    out = {}
    for ln in open(p):
        q = ln.split()
        if q and q[0] in ('C', 'I') and len(q) == 11:
            out[(q[0], q[1])] = (int(q[2]), int(q[3]), int(q[4])) + tuple(float(x) for x in q[5:11])
        elif q and q[0] == 'S' and len(q) == 3:
            out[('S',)] = int(q[1], 16)
        elif q and q[0] == 'M' and len(q) == 6 and q[3] != '-':
            out[('M', q[1])] = (int(q[2]), float(q[3]), float(q[4]), float(q[5]))
    return out


def measure(key, lab, calls, runnames):
    """the value of KEY (a number) or a string: why there is none"""
    m = RE_KEY.match(key)
    if not m:
        return 'not a key (NAME.QUANTITY or NAME.QUANTITY@RUN)'
    name, q, run = m.groups()
    if name == 'runs' and q == 'stack_used':
        sel = [run] if run else runnames
        if run is not None and run not in runnames:
            return f'no run {run} in fw/cov/runs.txt'
        lows = [calls[r][('S',)] for r in sel if ('S',) in calls[r]]
        return 0xdfff - min(lows) if lows else 'no S line in the runs\' .calls'
    if name not in lab:
        return f'no label {name} in fw/d550'
    if q not in CALLQ + MARKQ:
        return f'no quantity {q} ({" ".join(CALLQ + MARKQ)})'
    if run is not None and run not in runnames:
        return f'no run {run} in fw/cov/runs.txt'
    vas = lab[name]
    sel = [run] if run else runnames
    if q in MARKQ:
        for va in vas:
            rows = [calls[r][('M', va)] for r in sel if ('M', va) in calls[r]]
            if rows:
                break
        else:
            return f'no mark at {vas[0]} ({name}) in the runs: fwcov.py marks L:243D, L:2015, L:2018'
        n = sum(r[0] for r in rows)
        w = sum(r[0] - 1 for r in rows)
        val = {'passes': n, 'dist_min': min(r[1] for r in rows), 'dist_max': max(r[3] for r in rows),
               'dist_mean': sum(r[2] * (r[0] - 1) for r in rows) / w}
        val['rate'] = 1e6 / val['dist_mean']
        return val[q]
    rows = []
    for va in vas:
        for kind in ('C', 'I'):
            rows = [calls[r][(kind, va)] for r in sel if (kind, va) in calls[r]]
            if rows:
                break
        if rows:
            break
    else:
        return f'{name} ({vas[0]}) is never entered in ' + (f'the run {run}' if run else 'the runs')
    n = sum(r[0] for r in rows)
    val = {'calls': n, 'stack': max(r[1] for r in rows), 'stack_int': max(r[2] for r in rows),
           'min': min(r[3] for r in rows), 'mean': sum(r[4] * r[0] for r in rows) / n, 'max': max(r[5] for r in rows),
           'min_x': min(r[6] for r in rows), 'mean_x': sum(r[7] * r[0] for r in rows) / n,
           'max_x': max(r[8] for r in rows)}
    return val[q]


def doc_files():
    out = []
    for g in DOCS:
        out += sorted(glob.glob(os.path.join(ROOT, g)))
    return out


def figures(text):
    """[(start, end, digits, decimals, unit, key)] of every keyed figure; [(position, marker)] of markers without one"""
    figs, bad = [], []
    got = set()
    for m in RE_FIG.finditer(text):
        figs.append((m.start(), m.end(), m.group(1), m.group(2), m.group(3), m.group(4)))
        got.add(m.end())
    for m in RE_MARK.finditer(text):
        if m.end() not in got:
            bad.append((m.start(), m.group(0)))
    return figs, bad


def shown(value, digits, decimals, unit, key):
    """the value as the figure's text shows it: its unit, its decimals, its thousands groups"""
    q = RE_KEY.match(key).group(2)
    if q in TIMEQ:
        if not unit:
            return None
        value = value / SCALE[unit]
    elif unit:
        return None
    nd = len(decimals) if decimals else 0
    s = '%.*f' % (nd, value + 0.0)
    if nd == 0 and s == '-0':
        s = '0'
    sep = next((c for c in digits if c in '  '), None)
    if sep:
        ip, _, fp = s.partition('.')
        g = []
        while len(ip) > 3:
            g.insert(0, ip[-3:])
            ip = ip[:-3]
        s = sep.join([ip] + g) + ('.' + fp if fp else '')
    return s


def figure_text(digits, decimals):
    return digits + ('.' + decimals if decimals else '')


def scan_docs():
    """{file: (text, figures, markers without a figure)}"""
    out = {}
    for f in doc_files():
        t = open(f, encoding='utf-8').read()
        figs, bad = figures(t)
        if figs or bad:
            out[f] = (t, figs, bad)
    return out


def line_of(text, pos):
    return text.count('\n', 0, pos) + 1


def compute(keys):
    """{key: value or why-not} from build/fw-cov"""
    lab = labels()
    names = [r[0] for r in fwcov.runs()]
    calls = {r: read_calls(r) for r in names}
    return {k: measure(k, lab, calls, names) for k in sorted(keys)}


def fmt(v):
    return ('%d' % v) if isinstance(v, int) else ('%.4f' % v).rstrip('0').rstrip('.')


def write_gen(vals, h):
    runs = fwcov.runs()
    with open(GEN, 'w') as f:
        f.write('# The emulator-measured figures the firmware\'s documents quote by key (fw/d550/*.asm, docs/firmware*.md).\n'
                '# Generated by model/tools/fwetimes.py update (make fw-etimes-update) from build/fw-cov/*.calls; checked by\n'
                '# make check-fw-etimes. Times in us. Run sets: cov = the %d runs of fw/cov/runs.txt; @RUN = that run alone;\n'
                '# all in the cycle mode (the emulator\'s default: runs.txt gives no --fast).\n' % len(runs))
        f.write(f'inputs {h}\n')
        for k, v in sorted(vals.items()):
            f.write(f'{k} {fmt(v)}\n')


def read_gen():
    if not os.path.exists(GEN):
        return None, {}
    h, vals = None, {}
    for ln in open(GEN):
        q = ln.split('#')[0].split()
        if len(q) == 2 and q[0] == 'inputs':
            h = q[1]
        elif len(q) == 2:
            vals[q[0]] = float(q[1]) if '.' in q[1] else int(q[1])
    return h, vals


def stamp_refusal(what, override=None):
    """None if build/fw-cov's stamp matches today's inputs, else the message of the refusal"""
    st, rec, now = fwcov.stamp_state(override)
    if st == 'current':
        return None
    why = {'NONE': 'build/fw-cov has no stamp (inputs.sha256): the set is of unknown inputs',
           'STALE': f'build/fw-cov was run from other inputs (stamp {rec[:12] if rec else "-"}, today '
                    f'{now[:12] if now else "an input missing"})'}[st]
    return f'{what}: REFUSED: {why}. An emulator, image or run change: make fw-cov, then make fw-etimes-update'


def stamp_or_exit(what):
    msg = stamp_refusal(what)
    if msg:
        print(msg)
        sys.exit(1)
    return fwcov.stamp_state()[1]


def update():
    h = stamp_or_exit('fw-etimes-update')
    docs = scan_docs()
    keys = {k for _, figs, _ in docs.values() for *_, k in figs}
    vals = compute(keys)
    bad = {k: v for k, v in vals.items() if isinstance(v, str)}
    nb = 0
    for f, (t, figs, miss) in docs.items():
        for pos, mk in miss:
            print(f'{os.path.relpath(f, ROOT)}:{line_of(t, pos)}: {mk} has no figure in front of it')
            nb += 1
        for s, e, d, dec, u, k in figs:
            if k in bad:
                print(f'{os.path.relpath(f, ROOT)}:{line_of(t, s)}: {{e:{k}}}: {bad[k]}')
                nb += 1
    if nb:
        sys.exit(f'fw-etimes-update: {nb} markers without a measurement: nothing written')
    write_gen(vals, h)
    nchg = 0
    for f, (t, figs, _) in docs.items():
        out, last = [], 0
        for s, e, d, dec, u, k in figs:
            new = shown(vals[k], d, dec, u, k)
            if new is None:
                sys.exit(f'{os.path.relpath(f, ROOT)}:{line_of(t, s)}: {{e:{k}}}: the figure\'s unit does not fit the quantity')
            old = figure_text(d, dec)
            if new != old:
                print(f'{os.path.relpath(f, ROOT)}:{line_of(t, s)}: {{e:{k}}} {old} -> {new}')
                nchg += 1
            out.append(t[last:s] + new)
            last = s + len(old)
        out.append(t[last:])
        nt = ''.join(out)
        if nt != t:
            open(f, 'w', encoding='utf-8').write(nt)
    print(f'fw-etimes-update: {len(vals)} keys in {os.path.relpath(GEN, ROOT)}, '
          f'{sum(len(x[1]) for x in docs.values())} keyed figures in {len(docs)} files, {nchg} rewritten')


def verify(docs, gen, rec):
    """the differences of the documents (scan_docs' form) and etimes.txt ((hash, values)) against the runs"""
    bad = []
    gh, gvals = gen
    rel_gen = os.path.relpath(GEN, ROOT)
    if gh is None:
        bad.append(f'{rel_gen} missing or without its inputs line: make fw-etimes-update')
    elif gh != rec:
        bad.append(f'{rel_gen} was made from another run set ({gh[:12]}, the runs are {rec[:12]}): make fw-etimes-update')
    keys = {k for _, figs, _ in docs.values() for *_, k in figs}
    vals = compute(keys | set(gvals))
    for k in sorted(set(gvals) - keys):
        bad.append(f'{rel_gen}: {k} is quoted nowhere: make fw-etimes-update')
    for k in sorted(keys & set(gvals)):
        v = vals[k]
        if not isinstance(v, str) and fmt(v) != fmt(gvals[k]):
            bad.append(f'{rel_gen}: {k} = {fmt(gvals[k])}, the runs give {fmt(v)}')
    nfig = 0
    for f, (t, figs, miss) in docs.items():
        rel = os.path.relpath(f, ROOT)
        for pos, mk in miss:
            bad.append(f'{rel}:{line_of(t, pos)}: {mk} has no figure in front of it')
        for s, e, d, dec, u, k in figs:
            nfig += 1
            where = f'{rel}:{line_of(t, s)}: {{e:{k}}}'
            v = vals[k]
            if isinstance(v, str):
                bad.append(f'{where}: no measurement: {v}')
                continue
            if k not in gvals:
                bad.append(f'{where}: not in {rel_gen}: make fw-etimes-update')
                continue
            new = shown(gvals[k], d, dec, u, k)
            if new is None:
                bad.append(f'{where}: the figure\'s unit "{u or ""}" does not fit the quantity')
            elif new != figure_text(d, dec):
                bad.append(f'{where}: the text says {figure_text(d, dec)}{" " + u if u else ""}, the runs {new}')
    return bad, nfig, len(keys)


def plants(docs, gen, rec):
    """the planted faults, in memory (nothing in the tree changes): [(name, caught, what the check said)]"""
    out = []
    # 1. a figure changed in a comment: the first keyed figure of main.asm with its last digit moved by one
    f = os.path.join(ROOT, 'fw', 'd550', 'main.asm')
    t, figs, miss = docs[f]
    s, e, d, dec, u, k = figs[0]
    old = figure_text(d, dec)
    new = old[:-1] + str((int(old[-1]) + 1) % 10)
    t2 = t[:s] + new + t[s + len(old):]
    f2, m2 = figures(t2)
    d2 = dict(docs)
    d2[f] = (t2, f2, m2)
    bad, _, _ = verify(d2, gen, rec)
    want = f'main.asm:{line_of(t, s)}: {{e:{k}}}'
    out.append((f'a figure changed in a comment (main.asm:{line_of(t, s)}, {old} -> {new})',
                any(want in b for b in bad), next((b for b in bad if want in b), 'no difference')))
    # 2. a stale run set: an input of the runs (the emulator's d550.cpp) changed after the runs
    emu = 'model/emu/d550.cpp'
    msg = stamp_refusal('check-fw-etimes', {emu: open(os.path.join(ROOT, emu), 'rb').read() + b'\n// plant\n'})
    out.append((f'a stale run set ({emu} changed after the runs)', msg is not None and 'REFUSED' in msg, msg or 'accepted'))
    # 3. etimes.txt not the runs': one value of the generated file moved
    gh, gv = gen
    if gv:
        k = sorted(gv)[0]
        gv2 = dict(gv)
        gv2[k] = gv2[k] + 1
        bad, _, _ = verify(docs, (gh, gv2), rec)
        out.append((f'a value of etimes.txt moved ({k})', any(k in b and 'the runs give' in b for b in bad),
                    next((b for b in bad if 'the runs give' in b), 'no difference')))
    return out


def check():
    rec = stamp_or_exit('check-fw-etimes')
    docs = scan_docs()
    gen = read_gen()
    bad, nfig, nkeys = verify(docs, gen, rec)
    for b in bad:
        print('  ' + b)
    print(f'check-fw-etimes: {nfig} keyed figures in {len(docs)} files, {nkeys} keys, run set {rec[:12]}: '
          + (f'FAILED, {len(bad)} differences' if bad else 'every figure is the runs\''))
    if bad:
        sys.exit(1)
    pl = plants(docs, gen, rec)
    for name, caught, said in pl:
        print(f'  plant {name}: {"caught" if caught else "NOT CAUGHT"}: {said}')
    if not all(c for _, c, _ in pl):
        print('check-fw-etimes: FAILED, a planted fault was not caught')
        sys.exit(1)
    print(f'check-fw-etimes: the {len(pl)} planted faults are caught')


def listing():
    docs = scan_docs()
    _, gvals = read_gen()
    for f, (t, figs, _) in docs.items():
        for s, e, d, dec, u, k in figs:
            print(f'{os.path.relpath(f, ROOT)}:{line_of(t, s)}: {k} = {fmt(gvals[k]) if k in gvals else "?"}: '
                  f'{t[s:e]}')


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'update':
        update()
    elif cmd == 'check':
        check()
    elif cmd == 'list':
        listing()
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
