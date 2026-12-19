#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Table data: the board's power-cut campaign on the flash CPU's final program (bitstream 2d3464fd), cut by cut as
hdl/vhla_synth/tools/s5cut.py judged it (docs/system.md 7.4.2 "The power-cut campaign on the board").

  fig_nvram_cuts.py OUTFILE CUTDIR
      CUTDIR: the campaign's readbacks (outside the public tree: they hold the flash's content; paper/tools/README.md);
      the six series sun-cal-record, sun-cal-sign, sun-cal-cancel, sun-cal-entry, sun-aim-record, sun-aim-entry are
      read, each cut's cut.json: its raw class (what the raw readback held, the boot's writes held off by the
      power-fail line) and its recovered state (after a normal power-on: old, new, or anything else = a mix)

Writes OUTFILE: a LaTeX tabular, one row per kind of residue in the order of the save's flow, with the cuts of the
calibration and of the aimed series, the next power-on's outcome (old / new), and the residue class of the host
judge's flash model (fw/flash/host/residues.c) that stands for it. The model column is our reading of the two class
lists, kept here as a table (MODEL) beside the pattern that sorts the board's classes. Only counts and class names
are written: no byte of the flash (the records hold Roland's patch data).

The script stops on a raw class it cannot sort, an UNPREDICTED class, or a recovered state other than old / new; a
cut folder without cut.json (a readback broken off) is counted apart and named in the last row.
"""
import glob
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
SERIES = [('sun-cal-record', 'cal'), ('sun-cal-sign', 'cal'), ('sun-cal-cancel', 'cal'), ('sun-cal-entry', 'cal'),
          ('sun-aim-record', 'aim'), ('sun-aim-entry', 'aim')]

# (key, pattern on the raw class, the table's text, the model's class (fw/flash/host/residues.c))
RECORD = [
    ('r-none', r'^nothing$', 'nothing written yet', '--'),
    ('r-cancel', r'^record: cancel cut', 'the signature\'s cancel cut', 'program: part'),
    ('r-opened', r'^record: cut behind the cancel', 'signature cancelled, no data page yet', 'program: done / none'),
    ('r-pages', r'^record: pages cut \((\d+) data pages', 'data pages cut ({lo}--{hi} of 128 programmed)',
     'program: done, then none / part'),
    ('r-header', r'^record: header', 'header cut, or written with the old slot untouched', 'program: part / done'),
    ('r-preprog', r'^record: the old slot\'s erase cut (at the start of its |while )pre-programming',
     'old slot\'s erase cut in its pre-programming to 00H', 'erase: preprog'),
    ('r-erase', r'^record: the old slot\'s erase cut in its erase proper \((\d+) bytes',
     'old slot\'s erase cut in the erase proper ({lo}--{hi} bytes not FFH)', 'erase: fewbits / pages / random'),
    ('r-unsigned', r'^record: the old slot erased, not yet signed', 'old slot erased, not yet signed', 'erase: erased'),
    ('r-signing', r'^record: signing cut', 'the old slot\'s signing cut', 'program: part'),
    ('r-complete', r'^record complete', 'record complete, old slot signed', '--'),
]
ENTRY = [
    ('e-none', r'^nothing$', 'nothing written yet', '--'),
    ('e-markcut', r'^entry: the mark cut', 'the taken mark cut', 'program: part'),
    ('e-mark', r'^entry: mark only', 'mark set, the body not begun', 'program: done / none'),
    ('e-body', r'^entry: marked, the body cut', 'mark set, the body cut', 'program: part'),
    ('e-complete', r'^entry complete', 'entry complete', '--'),
]
TOTAL = 315          # the campaign's count (docs/system.md 9.3, the flash CPU's row), every cut made, read back whole or not


def sort(cls, rows):
    for key, pat, text, model in rows:
        m = re.search(pat, cls)
        if m:
            return key, (int(m.group(m.lastindex)) if m.lastindex and m.group(m.lastindex).isdigit() else None)
    return None, None


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    out, cutdir = sys.argv[1:]
    tally = {}             # key -> {'cal': n, 'aim': n, 'old': n, 'new': n, 'vals': [..]}
    made = judged = 0
    unread = []
    for series, kind in SERIES:
        rows = ENTRY if 'entry' in series else RECORD
        for d in sorted(glob.glob(os.path.join(cutdir, series, 'cut[0-9]*'))):
            made += 1
            f = os.path.join(d, 'cut.json')
            if not os.path.exists(f):
                unread.append(series + '/' + os.path.basename(d))
                continue
            j = json.load(open(f))
            cls, rec = j.get('raw_class') or '', j.get('recovered') or ''
            if 'UNPREDICTED' in cls:
                sys.exit('%s: UNPREDICTED raw class: %s' % (d, cls))
            key, val = sort(cls, rows)
            if key is None:
                sys.exit('%s: raw class not sorted: %s' % (d, cls))
            outcome = 'old' if rec == 'old' else 'new' if rec.startswith('new') else None
            if outcome is None:
                sys.exit('%s: recovered state neither old nor new: %s' % (d, rec))
            t = tally.setdefault(key, {'cal': 0, 'aim': 0, 'old': 0, 'new': 0, 'vals': []})
            t[kind] += 1
            t[outcome] += 1
            if val is not None:
                t['vals'].append(val)
            judged += 1
    if made != TOTAL:
        sys.exit('%d cuts found, the record has %d' % (made, TOTAL))

    lines = ['% generated by paper/tools/fig_nvram_cuts.py from the power-cut campaign\'s readbacks, sun-*/cut*/cut.json',
             '\\begin{tabular}{@{}l>{\\raggedright\\arraybackslash}p{0.36\\linewidth}rrrr>{\\raggedright\\arraybackslash}p{0.2\\linewidth}@{}}', '    \\toprule',
             '    & residue in the raw readback & cal. & aimed & old & new & model\'s class \\\\', '    \\midrule']
    sums = {'cal': 0, 'aim': 0, 'old': 0, 'new': 0}
    for name, rows in (('record', RECORD), ('entry', ENTRY)):
        first = True
        for key, pat, text, model in rows:
            t = tally.get(key)
            if not t:
                continue
            if t['vals']:
                text = text.format(lo='\\num{%d}' % min(t['vals']), hi='\\num{%d}' % max(t['vals']))
            lines.append('    %s & %s & %d & %d & %d & %d & %s \\\\' % (
                name if first else '', text, t['cal'], t['aim'], t['old'], t['new'], model))
            first = False
            for k in sums:
                sums[k] += t[k]
        lines.append('    \\midrule')
    lines.append('    & all cuts read back & %d & %d & %d & %d & \\\\' % (sums['cal'], sums['aim'], sums['old'],
                                                                           sums['new']))
    lines += ['    \\bottomrule', '\\end{tabular}']
    with open(out, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    print('fig_nvram_cuts: %d cuts made, %d judged (all old or new), not read back: %s' % (
        made, judged, ', '.join(unread) or 'none'))


if __name__ == '__main__':
    main()
