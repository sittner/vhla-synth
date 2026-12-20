#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Place the panel parts of d50-clone.kicad_pcb from hw/mech/d550-front.dxf.

DXF (front view, mm, y up, panel lower-left = 0,0) -> board: x = X0 + x, y = Y0 - y.
The component side faces the panel, so the KiCad top view is the front view (no mirror).

Usage (KiCad 9 pcbnew module, board closed in KiCad):
    python3 hw/mech/place_front.py [--outline-only] hw/mech/d550-front.dxf hw/carrier/d50-clone.kicad_pcb

Parts: moves the switches (found by Value = key name), SW1, RV1, RV2, D1, D3 and D4 (skipped with --outline-only).
Outline: REPLACES everything on Edge.Cuts with the DXF layer pcb (outline with the frame notches, frame slots,
phones cutout, LCD rivet holes) and everything on User.Drawings with the panel reference (layers 0, buttons,
lcd-cover, lcd-view, lcd-module). Draw nothing of your own on those two layers: a rerun deletes it.
"""
import math, sys, collections
import pcbnew

args = [a for a in sys.argv[1:] if a != '--outline-only']
OUTLINE_ONLY = '--outline-only' in sys.argv
DXF, PCB = args
X0, Y0 = 0.0, 100.0
MM = pcbnew.FromMM


def read_dxf(path):
    L = [l.strip() for l in open(path, encoding='latin1')]
    pairs = list(zip(L[0::2], L[1::2]))
    i = [k for k, (c, v) in enumerate(pairs) if c == '2' and v == 'ENTITIES'][0]
    ents, cur = [], None
    for c, v in pairs[i + 1:]:
        if c == '0':
            if cur: ents.append(cur)
            if v == 'ENDSEC': break
            cur = [v, {}]
        else:
            cur[1].setdefault(c, v)
    return ents


def P(x, y):
    return pcbnew.VECTOR2I(MM(X0 + x), MM(Y0 - y))


ents = read_dxf(DXF)
EDGE = 'pcb'
REF = ('0', 'buttons', 'lcd-cover', 'lcd-view', 'lcd-module')
buttons = [(float(e['10']), float(e['20'])) for t, e in ents if t == 'CIRCLE' and e['8'] == 'buttons']
assert len(buttons) == 36, len(buttons)

# --- switch names by DXF position (front view) ---
cols_patch = [88.6 + 15 * k for k in range(9)]
names = {}
for k, x in enumerate(cols_patch):
    names[(x, 31.1)] = 'INT' if k == 0 else f'BANK {k}'
    names[(x, 16.1)] = 'CARD' if k == 0 else f'NUMBER {k}'
for x, top, bot in ((231.2, '◁◁', '◁'), (246.2, '▷▷', '▷'), (261.2, 'VALUE △', 'VALUE ▽')):
    names[(x, 31.1)], names[(x, 16.1)] = top, bot
for x, a, b, c, d in ((298.5, 'TUNE', 'COPY', 'EXIT', 'ENTER'), (313.5, 'MIDI', 'UNDO', 'EDIT', 'SHIFT'),
                      (328.5, 'DATA TRANS', 'COMPARE', 'WRITE', 'CHASE')):
    names[(x, 68.1)], names[(x, 53.1)], names[(x, 31.1)], names[(x, 16.1)] = a, b, c, d


def key(p):
    for q in names:
        if abs(q[0] - p[0]) < 0.01 and abs(q[1] - p[1]) < 0.01: return names[q]
    raise KeyError(p)


board = pcbnew.LoadBoard(PCB)
byval = collections.defaultdict(list)
for fp in board.GetFootprints():
    if fp.GetReference().startswith('SW') and fp.GetReference() != 'SW1':
        byval[fp.GetValue()].append(fp)


def place(fp, x, y, local, deg=0.0):
    """Put the footprint's local point `local` (mm, footprint frame) at DXF (x, y)."""
    fp.SetOrientationDegrees(deg)
    a = math.radians(deg)
    lx, ly = local
    # KiCad: positive angle = counter-clockwise on screen (y down)
    rx = lx * math.cos(a) + ly * math.sin(a)
    ry = -lx * math.sin(a) + ly * math.cos(a)
    fp.SetPosition(pcbnew.VECTOR2I(MM(X0 + x - rx), MM(Y0 - y - ry)))


def centre(fp, pads=None):
    ps = [p for p in fp.Pads() if pads is None or p.GetNumber() in pads]
    return (sum(pcbnew.ToMM(p.GetPosition().x) for p in ps) / len(ps) - X0,
            Y0 - sum(pcbnew.ToMM(p.GetPosition().y) for p in ps) / len(ps))


report = []
if not OUTLINE_ONLY:
    for p in buttons:
        n = key(p)
        (fp,) = byval[n]
        place(fp, p[0], p[1], (3.25, 2.25))
        report.append((fp.GetReference(), n, p, centre(fp)))

    # --- other panel parts: (ref, DXF target, local point in the footprint, rotation) ---
    others = [
        ('SW1', (439.5, 16.6), (2.5, 3.0), 0, 'POWER window centre (428.5-450.5 x 8.6-24.6)'),
        ('RV1', (51.1, 60.7), (7.5, 2.5), 0, 'VOLUME, RK09K shaft'),
        ('RV2', (276.0, 60.5), (7.5, -5.0), 270, 'CONT, PT-15 shaft; pins 1/3 above, 2 below'),
        ('D3', (258.6, 60.5), (1.27, 0), 0, 'LED_MONO, window 256.0-261.2 x 59.4-61.6'),
        ('D4', (439.5, 60.5), (1.27, 0), 0, 'LED_MIDI, window 436.9-442.1 x 59.4-61.6'),
        ('D1', (326.1, 22.0), (1.27, 0), 0, 'LED_CHASE, from the original PCB (D37): CHASE + (-2.4, +5.9)'),
    ]
    for ref, (x, y), loc, deg, why in others:
        fp = board.FindFootprintByReference(ref)
        place(fp, x, y, loc, deg)
        report.append((ref, why, (x, y), None))

# --- outline (layer pcb) -> Edge.Cuts, panel reference -> User.Drawings; old shapes removed first ---
for d in list(board.GetDrawings()):
    if isinstance(d, pcbnew.PCB_SHAPE) and d.GetLayer() in (pcbnew.Edge_Cuts, pcbnew.Dwgs_User):
        board.Remove(d)

count = collections.Counter()
for t, e in ents:
    lay = e['8']
    if lay == EDGE:
        layer, width = pcbnew.Edge_Cuts, 0.05
    elif lay in REF:
        layer, width = pcbnew.Dwgs_User, 0.1
    else:
        continue
    g = lambda k: float(e[k])
    if t == 'LINE':
        if abs(g('10') - g('11')) < 1e-6 and abs(g('20') - g('21')) < 1e-6: continue
        s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(P(g('10'), g('20'))); s.SetEnd(P(g('11'), g('21')))
    elif t == 'CIRCLE':
        s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_CIRCLE)
        s.SetCenter(P(g('10'), g('20'))); s.SetEnd(P(g('10') + g('40'), g('20')))
    elif t == 'ARC':
        s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_ARC)
        cx, cy, rr, a0, a1 = g('10'), g('20'), g('40'), g('50'), g('51')
        if a1 < a0: a1 += 360
        pt = lambda a: P(cx + rr * math.cos(math.radians(a)), cy + rr * math.sin(math.radians(a)))
        s.SetArcGeometry(pt(a0), pt((a0 + a1) / 2), pt(a1))
    else:
        raise ValueError(f'{t} on layer {lay}')
    s.SetLayer(layer); s.SetWidth(MM(width))
    board.Add(s); count[(lay, t)] += 1

pcbnew.SaveBoard(PCB, board)
for row in report: print(row)
for k, v in sorted(count.items()): print(k, v)
