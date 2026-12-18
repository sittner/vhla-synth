#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The key matrix table of docs/firmware.md ("The key matrix") against the firmware and two emulator runs
(make check-fw-keys).

  keycheck.py DOC EPROM RUNDIR

The table has one row per place of the five scan lines the board has:
  | code | S | R | the schematic's name | the firmware's name | handler (L:addr) | ...
Checked, a row at a time:
  1. the code is 8 x S + R, and all 40 places are there;
  2. the name is the four characters the firmware's own panel test prints for the code (L:6AF5 + 4 x code), read from
     the image, and what the panel test of the run uitest showed on the LCD, key after key (RUNDIR/uitest.lcd);
  3. the handler is the word of the firmware's table (L:6B95 + 2 x code) in the image;
  4. in the run uikeys (RUNDIR/uikeys.marks: --mark on L:440F and on every handler, --mark-log) the press of the
     place reached that handler first, a place without a handler reached none, and a place of the scan lines 5-7
     (which the board does not have) reached nothing.
The places are fw/cov/uikeys.chk; the emulator's key model (a pressed key pulls its return line low while its scan
line is low) is the schematic's circuit: service notes PDF 13 / 14, docs/firmware.md.
`keycheck.py --marks DOC` prints the --mark options for the run; `keycheck.py --selftest DOC EPROM RUNDIR` plants
two faults in a copy of the document (two names exchanged, a handler changed) and wants the check to fail on each."""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))


def rows(doc):
    out, on = [], False
    for ln in open(doc, encoding='utf-8'):
        if ln.startswith('### The key matrix'):
            on = True
            continue
        if on and ln.startswith('#'):
            break
        m = re.match(r'^\| ([0-9A-F]{2})H \| S(\d) \| R(\d) \| ([^|]+) \| ([^|]+) \| ([^|]+) \|', ln) if on else None
        if m:
            h = None if 'dropped' in m.group(6) else re.search(r'\(L:([0-9A-F]{4})\)', m.group(6))
            name = re.match(r'^"(.{4})"$', m.group(5).strip())
            out.append(dict(code=int(m.group(1), 16), s=int(m.group(2)), r=int(m.group(3)), sch=m.group(4).strip(),
                            name=name.group(1) if name else None, handler=int(h.group(1), 16) if h else None,
                            dropped='dropped' in m.group(6)))
    return out


def squeeze(xs):
    out = []
    for x in xs:
        if not out or out[-1] != x:
            out.append(x)
    return out


def main():
    if sys.argv[1] == '--marks':
        hs = sorted({r['handler'] for r in rows(sys.argv[2]) if r['handler'] is not None})
        print(' '.join('--mark L:%04X' % h for h in [0x440F] + hs))
        return
    if sys.argv[1] == '--selftest':
        # the check must fail on a document with two names exchanged, and on one with a handler changed
        doc, eprom, rundir = sys.argv[2:5]
        text = open(doc, encoding='utf-8').read()
        f1 = text.replace('| "TUNE" |', '| "XXXX" |').replace('| "MIDI" |', '| "TUNE" |').replace('| "XXXX" |', '| "MIDI" |')
        m = re.search(r'\| "UNDO" \| `\w+` \(L:([0-9A-F]{4})\)', text)
        f2 = text[:m.start(1)] + '4823' + text[m.end(1):] if m else text
        n = 0
        for name, t, want in (('two names exchanged', f1, ['the firmware\'s name is "TUNE"', 'the panel test of the run uitest showed']),
                              ('a handler changed', f2, ['1CH: the firmware\'s table has L:49D8', 'S3 R4: reached'])):
            path = os.path.join(rundir, 'fault.md')
            open(path, 'w', encoding='utf-8').write(t)
            bad = check(path, eprom, rundir)[0]
            if t == text or not all(any(w in b for b in bad) for w in want):
                sys.exit(f'check-fw-keys: selftest FAILED: {name} was not found: {bad}')
            n += 1
        print(f'check-fw-keys: selftest: the check fails on each of {n} planted faults')
        return
    bad, tab, want, n = check(*sys.argv[1:4])
    for b in bad:
        print('check-fw-keys: ' + b)
    print(f'check-fw-keys: {len(tab)} rows ({sum(1 for r in tab if "no switch" not in r["sch"])} keys), '
          f'{len(want) - 1} names in the panel test\'s order, {n} presses on the play page: {len(bad)} differ')
    sys.exit(1 if bad else 0)


def check(doc, eprom, rundir):
    fw = open(eprom, 'rb').read()
    tab = rows(doc)
    bad = []
    by = {(r['s'], r['r']): r for r in tab}
    if len(tab) != 40 or len(by) != 40:
        bad.append(f'the table has {len(tab)} rows for {len(by)} places; 40 are wanted (S0-S4 x R0-R7)')
    for r in tab:
        c = r['code']
        if c != 8 * r['s'] + r['r']:
            bad.append(f'{c:02X}H: not 8 x S{r["s"]} + R{r["r"]}')
        if c < 0x26:
            want = fw[0x6AF5 + 4 * c:0x6AF9 + 4 * c].decode('latin-1')
            if r['name'] != want:
                bad.append(f'{c:02X}H: the firmware\'s name is "{want}", the table has {r["name"]!r}')
            w = fw[0x6B95 + 2 * c] | fw[0x6B96 + 2 * c] << 8
            if r['handler'] != w:
                bad.append(f'{c:02X}H: the firmware\'s table has L:{w:04X}, the table has {r["handler"] and "L:%04X" % r["handler"]}')
            if ('no switch' in r['sch']) != (want == '$$$$'):
                bad.append(f'{c:02X}H: schematic "{r["sch"]}", but the firmware\'s name is "{want}"')
        elif r['name'] is not None or r['handler'] is not None or not r['dropped']:
            bad.append(f'{c:02X}H: a code from 26H on is dropped by keys_service: the row must say so and name no handler')
    # the panel test's display, key after key
    shown = squeeze(re.findall(r'Key = \[(.{4})\]', open(os.path.join(rundir, 'uitest.lcd'), encoding='latin-1').read()))
    want = squeeze(['    '] + [by[(c // 8, c % 8)]['name'] for c in range(0x26) if (c // 8, c % 8) in by])
    if shown[:len(want)] != want:
        n = next((i for i, (a, b) in enumerate(zip(shown, want)) if a != b), min(len(shown), len(want)))
        bad.append(f'the panel test of the run uitest showed {shown[n:n + 1]} where the table has {want[n:n + 1]} (name {n} in order)')
    # the routine reached on the play page
    marks = []
    for ln in open(os.path.join(rundir, 'uikeys.marks')):
        q = ln.split()
        marks.append((float(q[0]) / 1e6, int(q[1].split(':')[1], 16)))
    handlers = {r['handler'] for r in tab if r['handler'] is not None}
    n = 0
    for ln in open(os.path.join(ROOT, 'fw', 'cov', 'uikeys.chk')):
        q = ln.split('#')[0].split()
        if not q:
            continue
        t, s, r = float(q[0]), int(q[1]), int(q[2])
        n += 1
        got = [a for tm, a in marks if t <= tm < t + 0.45]
        down = 0x440F in got
        first = next((a for a in got if a in handlers), None)
        row = by.get((s, r))
        want_h = row['handler'] if row else None
        if (want_h is not None) != down:
            bad.append(f'S{s} R{r}: key_down was {"" if down else "not "}reached, the table says {"a handler" if want_h else "nothing"}')
        elif first != want_h:
            bad.append(f'S{s} R{r}: reached {first and "L:%04X" % first}, the table has {want_h and "L:%04X" % want_h}')
    if n != 64:
        bad.append(f'uikeys.chk has {n} presses, 64 are wanted')
    return bad, tab, want, n


if __name__ == '__main__':
    main()
