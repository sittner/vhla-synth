#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""penvsync.py WATCHLOG: findings B3 from a memory watch of penv_state (CC30-CC3F), see penvsync.txt.
For every note start (the store of 00H by L:06CF): the time to the store of 80H by L:0773 (the window), and whether
the timer 1 handler read the cell in between (penv_voice, L:12A3) and what it then wrote."""
import sys

rows = [ln.split() for ln in open(sys.argv[1])]
notes, cur = [], None
for t, d, at, val, pc in rows:
    t = float(t)
    if d == 'W' and pc == 'L:06CF':
        cur = {'t': t, 'cell': at, 'in': []}
        notes.append(cur)
    elif cur and at == cur['cell']:
        if d == 'W' and pc == 'L:0773':
            cur['end'] = t
            cur = None
        else:
            cur['in'].append((t, d, val, pc))
hit = 0
for k, n in enumerate(notes):
    if 'end' not in n:
        continue
    tick = [x for x in n['in'] if x[3].startswith('L:12') or x[3].startswith('L:13') or x[3].startswith('L:14')]
    hit += bool(tick)
    print('note %2d  %s  00H at %.1f us, 80H %.1f us later%s' % (
        k, n['cell'], n['t'], n['end'] - n['t'],
        ': THE TICK IN BETWEEN: ' + ', '.join('%s %s by %s at +%.1f' % (x[1], x[2], x[3], x[0] - n['t']) for x in tick) if tick else ''))
print('%d note starts, %d with a tick of timer 1 between the two stores' % (len(notes), hit))
