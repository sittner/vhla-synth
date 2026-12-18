#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Assembler source of the D-550 firmware (mask ROM + EPROM) from the tracer's result, for ASL (cpu 78310).

  fwsrc.py EPROM.bin --irom IROM.bin -o DIR                the whole source from the trace (make check-fw-src: the tool's
                                                           own round trip into build/fw-src)
  fwsrc.py stats EPROM.bin --irom IROM.bin                 bytes per class and region, evidence, open list (make fw-stats)
  fwsrc.py callgraph EPROM.bin --irom IROM.bin [--cut ...] subroutines, callers, what they touch (make fw-callgraph)
  fwsrc.py fragment VIEW:LO-HI [--entry VIEW:ADDR] [--text VIEW:ADDR:LEN] [--table VIEW:ADDR:WORDS]
                                                           a range re-read as code / text / table, printed for pasting
                                                           (it traces the images first: about a minute)
  fwsrc.py rename OLD NEW [--src DIR]                      a symbol renamed in the hand-kept source (fw/d550)
  fwsrc.py runfields VIEW:LO-HI [--src DIR]                write the run lists of the range's Runs fields from the coverage
  fwsrc.py routines VIEW:LO-HI [--src DIR]                 the routine list of a range: entries of the trace, callers, runs,
                                                           header yes / no in the hand-kept source; every VIEW:ADDR of a
                                                           comment against the listing, every statement about runs against
                                                           the coverage files (make fw-routines)
  fwsrc.py interface [--check DOC | --update DOC]          what mask ROM and EPROM name of each other: ROM addresses (source
                                                           against trace), RAM cells, SFRs, register banks, interrupt control;
                                                           against the tables of docs/firmware.md (make check-fw-interface)
  fwsrc.py names [DOC ...] [--src DIR]                     no stale symbol in names.map, in comments, in the documents
                                                           (make check-fw-names)
  fwsrc.py ram [--check DOC | --update DOC]                the RAM map: every address symbol of d550.inc with its writers
                                                           and readers by routine, against docs/firmware-ram.md
                                                           (make check-fw-ram; model/tools/fwram.py)
  fwsrc.py scan [--src DIR]                                every block "data, not yet read": bytes that read as a routine,
                                                           words that are labels (make fw-scan)
  fwsrc.py docs [DOC ...]                                  every VIEW:ADDR of the living documents against the listing
                                                           (make check-fw-docs)

Since the freeze (when the generated source became the kept one) the source is fw/d550, kept by hand; this tool does not write
it. What it still does: its own round trip (generated source -> images), the numbers, a fragment, a rename.

writes
  DIR/d550.asm        top file: the address space as the CPU sees it (mask ROM 0000-1FFF, EPROM 2000-7FFF, the two banks)
  DIR/irom.asm        mask ROM, 0000-1FFF
  DIR/main.asm        EPROM 2000-7FFF
  DIR/bank4.asm       EPROM 8000-BFFF (window 8000-BFFF with P0 = 2xH)
  DIR/bank6.asm       EPROM C000-FFFF (the same window with P0 = AxH; assembled with PHASE 8000H)
  DIR/eprom_low.asm   EPROM 0000-1FFF, an image of its own: what the CPU reads there while /EA is low (P0.4 driven low at
                      21A5, the L.A. chip test); traced like the others (view E), assembled on its own
  DIR/d550_ext.inc    the labels of eprom_low.asm that d550.asm branches to, as equ (eprom_low.asm has the reverse at its head)

Every byte of the three images comes out of the source, in one class: instruction, vector / CALLT table word, jump table
word or key byte, text (as a string), fill, or "data, not yet read" (also DIR/stats.txt and DIR/report.txt, the tracer's
report with the open list). `make check-fw-src` assembles the source and compares the result with the images (fwsrc.py --compare).
"""
import argparse
import json
import os
import re
import sys
import textwrap

import fwtrace
from fwtrace import VIEWS, lab

FILES = [('irom.asm', 'L', 0x0000, 0x2000, 'mask ROM uPD78312G-022, 0000-1FFF'),
         ('main.asm', 'L', 0x2000, 0x8000, 'EPROM 2000-7FFF'),
         ('bank4.asm', 'B4', 0x8000, 0xc000, 'EPROM 8000-BFFF: bank at 8000-BFFF with P0 = 2xH'),
         ('bank6.asm', 'B6', 0x8000, 0xc000, 'EPROM C000-FFFF: bank at 8000-BFFF with P0 = AxH'),
         ('eprom_low.asm', 'E', 0x0000, 0x2000, 'EPROM 0000-1FFF: what the CPU reads at 0000-1FFF while /EA is low (P0.4 '
          'driven low at 21A5: the L.A. chip test); an image of its own, assembled on its own')]

RE_ADDR = re.compile(r'([!$])0?([0-9A-F]{4})H')
# PSW bits MAME names (upd78312_disassembler::s_psw_bits) and the assembler does not (CY is built in, UF is in reg78310.inc)
PSW_BITS = {'SUB': 'PSWL.1', 'P/V': 'PSWL.2', 'AC': 'PSWL.4', 'RSS': 'PSWL.5', 'Z': 'PSWL.6', 'S': 'PSWL.7',
            'IE': 'PSWH.1', 'RBS0': 'PSWH.4', 'RBS1': 'PSWH.5', 'RBS2': 'PSWH.6'}
BIT_INSNS = {'MOV1', 'AND1', 'OR1', 'XOR1', 'SET1', 'CLR1', 'NOT1', 'BT', 'BF', 'BTCLR'}


FILL_MIN = 16     # a run of FF of at least this length with nothing known inside is 'fill' (the erased EPROM's value)
CLASSES = ('code', 'vector', 'jtab', 'text', 'fill', 'data')
CLASS_NAME = {'code': 'instructions', 'vector': 'vector / CALLT table', 'jtab': 'jump / pointer table', 'text': 'text',
              'fill': 'fill', 'data': 'data, not yet read'}
# characters of a text that are written as a string (the rest of the text as numbers)
STR_OK = set(' !#$%&()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[]^_abcdefghijklmnopqrstuvwxyz|~')


def items(t, v, lo, hi):
    """Cut [lo, hi) of view v into (addr, kind, n, info):
    'code' one instruction; 'vword' a word of the vector / CALLT table; 'slot' an erased slot of the EPROM's vector jump
    table; 'word' a jump table entry; 'keys' the key bytes of a keyed jump table; 'text'; 'fill'; 'data'."""
    code, labels = t.code[v], t.labels[v]
    base = fwtrace.VIEWS[v][1]
    img = t.img[v]
    fixed = {}                                   # addr -> (kind, n, info) of everything the trace classified
    for (tv, ta), tb in t.tables.items():
        if tv != v:
            continue
        ev = f'{tb.kind} jump table of ' + ' '.join(fwtrace.va(*x) for x in tb.sites) + f' [F] {tb.ev}; {len(tb.words)} words: {tb.end}'
        for i, w in enumerate(tb.words):
            fixed[ta + 2 * i] = ('word', 2, (w, ev if i == 0 else None))
        if tb.keys is not None:
            fixed[tb.keys] = ('keys', ta - tb.keys, f'key bytes of the jump table {lab(v, ta)} [F]')
    for a, (w, tg, c) in t.cpu_words.get(v, {}).items():
        fixed[a] = ('vword', 2, (w, tg, c))
    for (tv, ta), frm in t.slots.items():
        if tv == v:
            fixed[ta] = ('slot', 3, f'slot of {frm} in the EPROM: erased, no handler [F]')
    for (tv, ta), (n, ev) in t.text.items():
        if tv == v:
            fixed[ta] = ('text', n, (ev, t.texthdr.get((tv, ta), 0)))
    for (tv, ta), ws in t.ptrtabs.items():
        if tv == v:
            ev = f'table of pointers to text records, {len(ws)} words: {t.ptab_ev[(tv, ta)]}; ends at {t.ptab_end.get((tv, ta))}'
            for i, w in enumerate(ws):
                fixed[ta + 2 * i] = ('pword', 2, (w, ev if i == 0 else None))
    for (tv, ta), (ws, ev, end) in getattr(t, 'wtabs', {}).items():
        if tv == v:
            ev = f'table of pointers to data, {len(ws)} words: {ev}; ends at {end}'
            for i, w in enumerate(ws):
                fixed[ta + 2 * i] = ('pword', 2, (w, ev if i == 0 else None))
    cuts = {rom + cnt for dst, cnt, sv, rom, ev in t.ramcopy if sv == v}     # a block copied to RAM ends here
    out = []
    pc = lo
    while pc < hi:
        if pc in code:
            out.append((pc, 'code', code[pc], None))
            pc += code[pc]
            continue
        if pc in fixed:
            kind, n, info = fixed[pc]
            out.append((pc, kind, n, info))
            pc += n
            continue
        end = pc + 1
        while end < hi and end not in code and end not in fixed and not labels.get(end) and end not in cuts:
            end += 1
        # [pc, end): nothing is known about these bytes. FF runs are fill, the rest stays data.
        a = pc
        while a < end:
            b = a
            while b < end and img[b - base] == 0xff:
                b += 1
            if b - a >= FILL_MIN:
                out.append((a, 'fill', b - a, None))
                a = b
                continue
            b = max(b, a + 1)
            while b < end and not (img[b - base] == 0xff and img[b - base:min(b + FILL_MIN, end) - base] == b'\xff' * FILL_MIN):
                b += 1
            for c in range(a, b, 16):
                out.append((c, 'data', min(16, b - c), None))
            a = b
        pc = end
    return out


def class_of(kind):
    return {'code': 'code', 'vword': 'vector', 'slot': 'vector', 'word': 'jtab', 'keys': 'jtab', 'pword': 'jtab',
            'text': 'text', 'fill': 'fill', 'data': 'data'}[kind]


# ---- symbols ---------------------------------------------------------------------------------------------------------
# Operand form -> address space -> class (CLASS_TEXT below). Names are generated from class and address;
# a later reading renames them (fwsrc.py rename) when it knows what a cell is for.
REG8 = ('X', 'A', 'C', 'B', 'R4', 'R5', 'R6', 'R7', 'VPL', 'VPH', 'UPL', 'UPH', 'E', 'D', 'L', 'H')
REG16 = ('AX', 'BC', 'RP2', 'RP3', 'VP', 'UP', 'DE', 'HL')
WORD_MNEM = fwtrace.Tracer.WORD_MNEM
IO_DEV = [(0xf000, 0xf008, 'CHO', 'chorus MB87137'), (0xf800, 0xf805, 'REV', 'reverb port (gate array IC28)'),
          (0xf840, 0xf880, 'LCD', 'LCD buffer (gate array)'), (0xf93f, 0xf940, 'KEY', 'panel key matrix'),
          (0xf9bf, 0xf9c0, 'GA', 'gate array status')]
CLASS_TEXT = {'RB': 'general registers through their short direct addresses (manual 3.2.2: bank b at FE80H + (7 - b) * 16)',
              'IR': 'internal RAM FE00H-FEFFH (short direct from FE20H); FE80H and up: the register banks the code never selects', 'W': 'work RAM C000H-DFFFH (IC23)',
              'LA32': 'LA32 (IC31), E000H-E7FFH: register offset = (A and 3FH) or ((A >> 8) and 7) << 6',
              'CHO': 'chorus MB87137 (IC8)', 'REV': 'reverb port, gate array IC28', 'LCD': 'LCD buffer, gate array',
              'KEY': 'panel key matrix', 'GA': 'gate array status', 'IO': 'other I/O',
              'T': 'tone RAM in the window 8000H-BFFFH (bank 0 / 1, IC24)', 'C': 'memory card in the window (bank 2 / 3)',
              'WR': 'RAM in the window, tone RAM or card (the code runs with either selected)'}


BANKS_USED = {0}     # register banks the code selects (bank 0 after reset, and every SEL RBn): set by Source


def fixed_name(a, word=False):
    """(class, name) of an address that is not ROM and not in the window: internal RAM, work RAM, I/O.
    FE80-FEFF is a register only in a bank the code selects; the other banks' bytes are plain internal RAM."""
    if 0xfe80 <= a < 0xff00 and 7 - ((a - 0xfe80) >> 4) in BANKS_USED:
        r = (a - 0xfe80) & 15
        return 'RB', 'RB%d_%s' % (7 - ((a - 0xfe80) >> 4), REG16[r >> 1] if word and not r & 1 else REG8[r])
    if 0xfe00 <= a < 0xff00:
        return 'IR', 'IR_%04X' % a
    if 0xe800 <= a < 0xfe00:
        for lo, hi, pre, _ in IO_DEV:
            if lo <= a < hi:
                return pre, '%s_%04X' % (pre, a)
        return 'IO', 'IO_%04X' % a
    if 0xe000 <= a < 0xe800:
        return 'LA32', 'LA32_%04X' % a
    if 0xc000 <= a < 0xe000:
        return 'W', 'W_%04X' % a
    return None, None


RE_PLACE = re.compile(r'\{(\w+):([0-9A-F]{4})\}')


class Source:
    def __init__(self, t):
        self.t = t
        self.unlabelled = []        # flow targets that are not the start of an item: left as numbers
        self.sym = {}               # name -> (address, class): everything d550.inc defines
        self.ops = {}               # (view, pc) -> operands with the symbols in; ROM addresses as {view:addr}
        self.evid = []              # (view, pc, text, symbol, evidence): immediates and index words that became symbols
        self.numbers = []           # (view, pc, text, value, reason): address-like operands left as numbers
        self.fixed = {}             # label -> (view, address, who names it): what the mask ROM names in the EPROM
        self.counts = {}            # class -> operands symbolised
        BANKS_USED.update(int(t.tab[v][pc][2].split()[1][2:]) for v in VIEWS for pc in t.code[v] if t.tab[v][pc][2].startswith('SEL'))
        self.decide()
        self.items, self.starts = {}, {}
        for name, v, lo, hi, _ in FILES:
            self.items[name] = items(t, v, lo, hi)
            self.starts.setdefault(v, set()).update(a for a, _, _, _ in self.items[name])

    # ---- pass 1: what every operand is ---------------------------------------------------------------------------
    def count(self, cls):
        self.counts[cls] = self.counts.get(cls, 0) + 1

    def anchor(self, v, a):
        """(start, offset) of what the ROM address a of view v lies in: an instruction, a table, a text; else (a, 0)."""
        t = self.t
        base = VIEWS[v][1]
        if not t.in_view(v, a):
            return a, 0
        o = t.own[v][a - base]
        if o == 2:
            s = a
            while t.own[v][s - base] == 2:
                s -= 1
            return s, a - s
        for (tv, ta), tb in t.tables.items():
            if tv == v and ta <= a < ta + 2 * len(tb.words):
                return ta + ((a - ta) & ~1), (a - ta) & 1
            if tv == v and tb.keys is not None and tb.keys <= a < ta:
                return tb.keys, a - tb.keys
        for (tv, ta), ws in list(t.ptrtabs.items()) + [(k, w[0]) for k, w in getattr(t, 'wtabs', {}).items()]:
            if tv == v and ta <= a < ta + 2 * len(ws):
                return ta + ((a - ta) & ~1), (a - ta) & 1
        for (tv, ta), (n, _) in t.text.items():
            if tv == v and ta <= a < ta + n:
                return ta, a - ta
        for ta in t.cpu_words.get(v, {}):
            if ta <= a < ta + 2:
                return ta, a - ta
        return a, 0

    def rom(self, v, a, who=None):
        """Placeholder for the ROM address a of view v; a label is put where it points (or on what it lies in)."""
        s, off = self.anchor(v, a)
        self.t.labels[v][s].add('DATA')
        if who is not None and who[0] == 'L' and who[1] < 0x2000 and (v != 'L' or a >= 0x2000):
            self.fixed.setdefault(lab(v, s), (v, s, set()))[2].add(who)
        return '{%s:%04X}' % (v, a)

    def space(self, v, pc, a, uses=None, word=False, index=None):
        """The symbol of the data address a as the instruction (v, pc) names it: (text, class) or (None, reason).
        uses: the instructions that use the value as an address (an immediate); else the instruction itself."""
        t = self.t
        got = set()
        for u in (uses or [(v, pc)]):
            av = fwtrace.ports(t.state[u[0]][u[1]])
            kind, where, note = t.data_space(u[0], u[1], a, av)
            if kind == '?' and uses:
                av2 = t.ports_between((v, pc), u)
                if av2 is not fwtrace.BOT:
                    kind, where, note = t.data_space(u[0], u[1], a, av2)
            got.add((kind, where if not isinstance(where, set) else frozenset(where), note))
        kinds = {(k, w) for k, w, n in got}
        if len(kinds) > 1 and all(k == 'winram' for k, w in kinds):       # RAM in the window with either bank group
            got = {('winram', frozenset().union(*[w for k, w in kinds]), None)}
            kinds = {(k, w) for k, w, n in got}
        if len(kinds) != 1:
            return None, 'used with different memory behind it: ' + ', '.join(sorted(
                '%s %s' % (k, '/'.join(map(str, sorted(w))) if isinstance(w, frozenset) else w or '') for k, w in kinds))
        kind, where, note = sorted(got, key=str)[0]
        if kind == '?':
            return None, 'window address, ' + note
        if kind == 'rom':
            if note:
                self.note_ea.append((v, pc, a, note))
            if index and t.in_view(where, a) and t.own[where][a - VIEWS[where][1]] == 2:
                # the word of an index operand lies inside an instruction: the table is not there, the index does
                # not start at 0. Never a label on that instruction (it would move with the wrong thing).
                fl = t.index_floor(v, pc, index)
                b = a + fl[0] if fl else None
                if fl and t.in_view(where, b) and t.own[where][b - VIEWS[where][1]] not in (1, 2) \
                        and self.anchor(where, b) == (b, 0):
                    self.evid.append((v, pc, t.tab[v][pc][2], '%s-%d' % (lab(where, b), fl[0]),
                                      '[F] %s is at least %d here (%s %s falls through), so the first byte read is %s'
                                      % (index, fl[0], fwtrace.va(*fl[1]), ' '.join(t.tab[fl[1][0]][fl[1][1]][2].split()),
                                         fwtrace.va(where, b))))
                    return '%s-%d' % (self.rom(where, b, (v, pc)), fl[0]), 'ROM'
                return None, 'the word lies inside the instruction at %s, so the table starts behind it; ' \
                             'the least value of the index is not known' % fwtrace.va(where, self.anchor(where, a)[0])
            return self.rom(where, a, (v, pc)), 'ROM'
        if kind == 'winram':
            banks = sorted(where)
            if len(banks) == 1:
                cls = 'T' if banks[0] < 2 else 'C'
                name = '%s%d_%04X' % (cls, banks[0], a)
            else:
                cls, name = 'WR', 'WR_%04X' % a
            self.sym[name] = (a, cls)
            return name, cls
        if kind == 'sfr':
            return None, 'value in the SFR area'
        cls, name = fixed_name(a, word)
        self.sym[name] = (a, cls)
        return name, cls

    def operand(self, v, pc, mnem, i, o, parts):
        """One operand with its address as a symbol, where it has one."""
        t = self.t
        x = (v, pc)
        txt = t.tab[v][pc][2]
        word = mnem in WORD_MNEM
        m = re.fullmatch(r'#0?([0-9A-F]{4})H', o)
        if m:
            val = int(m.group(1), 16)
            if x in t.imm_ev:
                tv, a, ev = t.imm_ev[x]
                self.count('ROM')
                self.evid.append((v, pc, txt, lab(*((tv,) + (self.anchor(tv, a)[0],))), '[F] ' + ev))
                return '#' + self.rom(tv, a, x)
            if x in t.addr and t.addr[x][0] == val:
                uses = [u for u, _ in t.addr[x][1]]
                name, cls = self.space(v, pc, val, uses)
                ev = '[F] used as an address at ' + ', '.join('%s %s' % (fwtrace.va(*u), ' '.join(t.tab[u[0]][u[1]][2].split()))
                                                                  for u in sorted(set(uses))[:3]) \
                    + (' (+%d more)' % (len(set(uses)) - 3) if len(set(uses)) > 3 else '') \
                    + ('; base, an index is added' if any(ix for _, ix in t.addr[x][1]) else '') \
                    + ('; through the pointer variable %04XH, into which it is stored at %s' % (t.cell_ev[x][0], fwtrace.va(*t.cell_ev[x][1]))
                       if x in getattr(t, 'cell_ev', {}) else '') \
                    + ('; the other immediate that is added cannot be the base (below 0080H, or ROM at a write)' if x in t.addr_rule else '')
                if name:
                    self.count(cls)
                    self.evid.append((v, pc, txt, name, ev))
                    return '#' + name
                self.numbers.append((v, pc, txt, val, 'an address (%s), but %s' % (ev, cls)))
                return o
            if mnem == 'MOVW' and parts[0] == 'SP':
                cls, name = fixed_name(val)
                if name:
                    self.sym[name] = (val, cls)
                    self.count(cls)
                    self.evid.append((v, pc, txt, name, '[F] loaded into the stack pointer'))
                    return '#' + name
            if x in t.addr_open:
                why = 'one of several immediates that add up to an address (used at %s); which one is the base is not decided' % \
                    ', '.join(fwtrace.va(*u) for u in sorted(set(t.addr_open[x][1]))[:3])
            elif x in t.addr_off:
                why = 'added to a pointer (used at %s) and ruled out as its base (below 0080H, or ROM at a write): an offset' % \
                    ', '.join(fwtrace.va(*u) for u in sorted(set(t.addr_off[x][1]))[:3])
            else:
                why = 'no address use: the value reaches no bracket operand, string instruction or register branch'
            self.numbers.append((v, pc, txt, val, why))
            return o
        m = re.fullmatch(r'#0?([0-9A-F]{1,2})H', o)
        if m:
            if x in t.hi_bytes and t.hi_bytes[x][0] == int(m.group(1), 16):
                val = t.hi_bytes[x][0] << 8
                cls, name = fixed_name(val)
                if name:
                    self.sym[name] = (val, cls)
                    self.count(cls)
                    self.evid.append((v, pc, txt, name + '>>8', '[F] the high byte of a pointer used at ' +
                                      ', '.join(fwtrace.va(*u) for u in sorted(set(t.hi_bytes[x][1]))[:3])))
                    return '#%s>>8' % name
                self.numbers.append((v, pc, txt, val, 'the high byte of a pointer into ROM or the window; left as a number'))
            return o
        m = re.fullmatch(r'!0?([0-9A-F]{4})H', o)
        if m and mnem not in fwtrace.FLOW:
            a = int(m.group(1), 16)
            name, cls = self.space(v, pc, a)
            if name:
                self.count(cls)
                return '!' + name
            self.numbers.append((v, pc, txt, a, cls))
            return o
        m = re.fullmatch(r'(\[?)0?(F[EF][0-9A-F]{2})H(\]?)((?:\.[0-7])?)', o)
        if m and int(m.group(2), 16) < 0xff20:
            a = int(m.group(2), 16)
            cls, name = fixed_name(a, word or bool(m.group(1)))
            if name:
                self.sym[name] = (a, cls)
                self.count(cls)
                return m.group(1) + name + m.group(3) + m.group(4)
            return o
        m = re.fullmatch(r'0?([0-9A-F]{3,4})H\[([AB])\]', o)
        if m:
            a = int(m.group(1), 16)
            name, cls = self.space(v, pc, a, index=m.group(2))
            if name:
                self.count(cls)
                return '%s[%s]' % (name, m.group(2))
            self.numbers.append((v, pc, txt, a, cls))
            return o
        m = re.fullmatch(r'(-?[0-9A-F]+)H?\[(HL|DE)\]', o)
        if m:
            val = int(m.group(1), 16) & 0xffff
            if x in t.addr and t.addr[x][0] == val:
                name, cls = self.space(v, pc, val)
                if name:
                    self.count(cls)
                    self.evid.append((v, pc, txt, name, '[F] the word of the index operand is the base: %s holds a number' % m.group(2)))
                    return '%s[%s]' % (name, m.group(2))
                self.numbers.append((v, pc, txt, val, cls))
            elif x in t.addr_open:
                self.numbers.append((v, pc, txt, val, 'index operand: whether the word or %s is the base is not decided' % m.group(2)))
            return o
        return o

    def decide(self):
        t = self.t
        self.note_ea = []
        for v in VIEWS:
            for pc in sorted(t.code[v]):
                txt = t.tab[v][pc][2]
                mnem = txt.split()[0]
                ops = txt[len(mnem):].strip()
                if not ops:
                    continue
                parts = ops.split(',')
                self.ops[(v, pc)] = ','.join(self.operand(v, pc, mnem, i, o, parts) for i, o in enumerate(parts))
        # the vector table of the EPROM's own low 8 KiB: a vector into RAM is the copy of a slot
        for a, (dst, sv, rom, tg) in t.vec_ram.items():
            cls, name = fixed_name(dst)
            self.sym[name] = (dst, cls)
            self.rom(sv, rom)
            self.rom(sv, tg)
        w0 = t.word(0, 'E')
        if t.code['E'] and w0 < 0x2000:
            self.rom('E', w0)                       # the reset vector of that table (never taken)
        t.labels['L'][fwtrace.CALLT_AREA[1]].add('DATA')    # the first byte behind the CPU's tables: where the ROM's own layout begins

    # ---- pass 2: writing ---------------------------------------------------------------------------------------------
    def name(self, v, a):
        """The label of address a in view v, or None if no label can stand there."""
        if v in self.starts and a in self.starts[v] and self.t.labels[v].get(a):
            return lab(v, a)
        return None

    ref = name

    def place(self, text):
        """The {view:addr} placeholders of pass 1 as labels (label+offset inside an instruction, a table or a text)."""
        def sub(m):
            v, a = m.group(1), int(m.group(2), 16)
            s, off = self.anchor(v, a)
            nm = self.name(v, s)
            if nm is None:
                sys.exit(f'no label can stand at {v}:{s:04X} (for {a:04X})')
            return nm + ('+%d' % off if off else '')
        return RE_PLACE.sub(sub, text)

    def insn(self, v, pc):
        n, fl, txt = self.t.tab[v][pc]
        mnem = txt.split()[0]
        ops = self.place(self.ops.get((v, pc), ''))
        flow = {}
        for tv, a in self.t.flow.get((v, pc), []):
            flow.setdefault(a, set()).add(tv)

        def sub(m):
            a = int(m.group(2), 16)
            if a in flow:
                nm = self.ref(min(flow[a]), a) if len(flow[a]) == 1 else None    # two banks at one call: no single label
                if nm:
                    if v == 'L' and pc < 0x2000 and (min(flow[a]) != 'L' or a >= 0x2000):
                        self.fixed.setdefault(nm, (min(flow[a]), a, set()))[2].add((v, pc))
                    return m.group(1) + nm
                self.unlabelled.append((v, pc, a))
            return m.group(0)
        if mnem in fwtrace.FLOW:
            ops = RE_ADDR.sub(sub, ops)
            for a in (self.t.bank_open.get((v, pc), (None,))[0],):
                if a is not None and (v, pc) not in self.t.bank_calls:
                    self.unlabelled.append((v, pc, a))
            if (v, pc) in self.t.ea_open and (v, pc) in [k[1:] for k, _ in self.t.issues if k[0] == 'ea']:
                self.unlabelled.append((v, pc, self.t.ea_open[(v, pc)]))
        if mnem in BIT_INSNS:
            ops = ','.join(('/' if o.startswith('/') and o[1:] in PSW_BITS else '') + PSW_BITS.get(o.lstrip('/'), o)
                           if o.lstrip('/') in PSW_BITS else o for o in ops.split(','))
        return mnem.lower(), ops

    def write(self, out, name, v, lo, hi, title):
        """Write one file; returns {source line: (address, kind, length, text)} of the lines that produce bytes."""
        t = self.t
        base = VIEWS[v][1]
        img = t.img[v]
        lines = [f'; {title}']
        where = {}
        prev_kind = 'code'
        # blocks whose inner layout must stay (fwshift.py puts no padding between `; rigid:` and `; end rigid`)
        # a block the CPU fixes begins before its label (it cannot move); one that is only copied as a whole behind it
        rigid, rigid_end, cpu_rigid = {}, [], {}
        its = self.items[name]
        vw = [pc for pc, kind, n, info in its if kind == 'vword']
        if vw:
            cpu_rigid[min(vw)] = 'the CPU reads its vector' + (' and CALLT tables' if v == 'L' else ' table') + ' at these addresses (manual 3.1)'
            rigid_end.append(max(vw) + 2)
        for dst, cnt, sv, rom, ev in t.ramcopy:
            if sv == v and lo <= rom < hi:
                rigid[rom] = f'{cnt} bytes that are copied to RAM as one block ({ev})'
                rigid_end.append(rom + cnt)
        for pc, kind, n, info in its:
            note = None
            for e in [e for e in rigid_end if e <= pc]:        # (at the first item at or behind the block's end)
                rigid_end.remove(e)
                lines += ['; end rigid', '']
            if pc in cpu_rigid:
                lines += ['', '; rigid: ' + cpu_rigid[pc]]
            if (v, pc) in t.rejected and kind not in ('code', 'slot'):
                note = 'target of %s, but not code here: %s' % (t.rejected[(v, pc)][1], t.rejected[(v, pc)][0])
            elif kind in ('keys', 'slot'):
                note = info
            elif kind == 'text':
                note = info[0]
            elif kind in ('word', 'pword') and info[1]:
                note = info[1]
            elif kind == 'vword' and pc in (0x0000, 0x0040):
                note = ('vector table, manual Table 3-1 [F]' if pc == 0 else 'CALLT table 0040-007F [F]: no entry is used')
                if v == 'E':
                    note = 'vector table of the EPROM\'s own low 8 KiB, read while /EA is low [F]'
            elif kind == 'fill' and prev_kind != 'fill':
                note = 'fill: FF, not referenced by traced code [O]'
            elif kind == 'data' and (prev_kind != 'data' or t.labels[v].get(pc)):
                note = 'data, not yet read'
            if t.labels[v].get(pc) or (note and kind != prev_kind):
                lines.append('')
            if t.labels[v].get(pc):
                lines.append(f'{lab(v, pc)}:')
            if pc in rigid:
                lines.append('; rigid: ' + rigid[pc])
            if note:
                lines.append('; ' + note)
            if kind == 'code':
                mn, ops = self.insn(v, pc)
                lines.append(f'\t{mn}\t{ops}' if ops else f'\t{mn}')
            elif kind == 'pword':
                w = info[0]
                nm = None
                if w not in (0, 0xffff) and (w < 0x8000 or v in ('B4', 'B6')):
                    s_, off = self.anchor(t.rom_view(v, w), w)
                    nm = self.ref(t.rom_view(v, w), s_)
                    nm = nm and nm + ('+%d' % off if off else '')
                lines.append('\tdw\t%s' % (nm or '0%04xh' % w) + ('' if nm else '\t; no entry'))
            elif kind == 'word':
                w = info[0]
                nm = self.ref(t.rom_view(v, w), w) if w else None
                lines.append('\tdw\t%s' % (nm or '0%04xh' % w) + ('' if w else '\t; no entry'))
            elif kind == 'vword':
                w, tg, c = info
                nm = self.ref(v, tg) if tg is not None else None
                if v == 'E' and pc in t.vec_ram:
                    dst, sv, rom, tg2 = t.vec_ram[pc]
                    nm = '%s+(%s-%s)' % (fixed_name(dst)[1], lab(sv, tg2), lab(sv, rom))
                elif v == 'E' and pc == 0 and w < 0x2000:
                    nm = self.name('E', self.anchor('E', w)[0])
                elif v == 'L' and nm and tg >= 0x2000:
                    self.fixed.setdefault(nm, ('L', tg, set()))[2].add((v, pc))
                lines.append('\tdw\t%s\t; %s' % (nm or '0%04xh' % w, c))
            elif kind == 'text':
                chunk = img[pc - base:pc - base + n]
                parts, cur = ['0%02xh' % ch for ch in chunk[:info[1]]], ''      # a record's header bytes
                for ch in chunk[info[1]:]:
                    if chr(ch) in STR_OK:
                        cur += chr(ch)
                    else:
                        if cur:
                            parts.append('"%s"' % cur)
                        cur = ''
                        parts.append('0%02xh' % ch)
                if cur:
                    parts.append('"%s"' % cur)
                lines.append('\tdb\t' + ','.join(parts))
            elif kind == 'fill':
                lines.append('\tdb\t%d dup (0ffh)' % n)
            else:
                chunk = img[pc - base:pc - base + n]
                lines.append('\tdb\t' + ','.join('0%02xh' % c for c in chunk))
            where[len(lines)] = (pc, kind, n, lines[-1].strip())
            prev_kind = kind
        lines += ['; end rigid'] * len(rigid_end)
        with open(os.path.join(out, name), 'w') as f:
            f.write('\n'.join(lines) + '\n')
        return where

    def write_inc(self, out):
        """d550.inc: every symbol that is not a ROM label and not one of NEC's SFR names."""
        order = ['RB', 'IR', 'W', 'T', 'C', 'WR', 'LA32', 'CHO', 'REV', 'LCD', 'KEY', 'GA', 'IO']
        lines = ['; Roland D-550 firmware v1.02: RAM and I/O symbols. Generated names: class and address.',
                 '; SFRs have NEC\'s names (reg78310.inc); ROM addresses are labels in the source files.', '']
        for cls in order:
            names = sorted((a, n) for n, (a, c) in self.sym.items() if c == cls)
            if not names:
                continue
            lines.append('; ' + CLASS_TEXT[cls])
            lines += ['%s\tequ\t0%04xh' % (n, a) for a, n in names]
            lines.append('')
        with open(os.path.join(out, 'd550.inc'), 'w') as f:
            f.write('\n'.join(lines))

    def symbol_report(self, f):
        t = self.t
        f.write('\nSymbols\n')
        f.write('operands written with a symbol, by class: ' + ', '.join('%s %d' % kv for kv in sorted(self.counts.items())) + '\n')
        f.write('symbols in d550.inc by class: ' + ', '.join(
            '%s %d' % (c, sum(1 for n, (a, cc) in self.sym.items() if cc == c)) for c in sorted({c for a, c in self.sym.values()})) + '\n')
        f.write('\nImmediates and index words that are addresses, with the evidence (%d):\n' % len(self.evid))
        for v, pc, txt, name, ev in sorted(self.evid):
            f.write('  %s  %-28s -> %-12s %s\n' % (fwtrace.va(v, pc), ' '.join(txt.split()), self.place(name) if '{' in name else name, ev))
        rom = [x for x in self.numbers if 0x80 <= x[3] < 0xc000]
        f.write('\nAddress-like operands left as numbers: %d, of them %d with a value in the ROM\'s range 0080-BFFF.\n'
                % (len(self.numbers), len(rom)))
        by = {}
        for x in self.numbers:
            by.setdefault(re.sub(r'\(used at [^)]*\)', '(used at ...)', x[4]).split(': [F]')[0], []).append(x)
        for why, l in sorted(by.items(), key=lambda kv: -len(kv[1])):
            f.write('  %4d x  %s\n' % (len(l), why))
        f.write('\nEach one with a value in 0080-BFFF (a ROM address if it were one):\n')
        for v, pc, txt, val, why in sorted(rom):
            f.write('  %s  %-28s %s\n' % (fwtrace.va(v, pc), ' '.join(txt.split()), why))
        f.write('\nThe others (value below 0080H, or C000H and up: RAM, I/O, or a plain number):\n')
        for v, pc, txt, val, why in sorted(x for x in self.numbers if not 0x80 <= x[3] < 0xc000):
            f.write('  %s  %-28s %s\n' % (fwtrace.va(v, pc), ' '.join(txt.split()), why))
        f.write('\nWhat the mask ROM names in the EPROM (fixed on the real machine; asserted in d550.asm unless FREE_IROM):\n')
        for nm, (v, a, who) in sorted(self.fixed.items(), key=lambda kv: (kv[1][0], kv[1][1])):
            f.write('  %-8s %s\n' % (nm, ' '.join(fwtrace.va(*w) for w in sorted(who)[:6])))
        f.write('\nPointers the code does not spell out (loaded from RAM, computed): %d address uses\n' % len(t.ptr_unres))
        f.write('Word tables read into a pointer: ' + ', '.join('%04X' % a for a in sorted(t.wtab_use)) + '\n')


def executed():
    """{(view, addr)} executed in the coverage runs, if they are there (build/fw-cov/*.cov; make fw-cov)."""
    import glob
    out = set()
    for path in glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'build', 'fw-cov', '*.cov')):
        for ln in open(path):
            if ln.startswith('X'):
                p = ln.split()
                out.add((p[1], int(p[2], 16)))
    return out


def stats(s, f=sys.stdout):
    """Bytes per class and region, the evidence of each class, and the open list."""
    t = s.t
    import fwcov
    ex = {fwcov.rom_of(t, *k) for k in executed()}
    cols = ['code [E]', 'code [F]', 'vector', 'jtab', 'text', 'fill', 'data']
    rows = {}
    for name, v, lo, hi, title in FILES:
        r = dict.fromkeys(cols, 0)
        r['insns'] = r['data FF'] = 0
        for pc, kind, n, info in s.items[name]:
            c = class_of(kind)
            if c == 'code':
                c = 'code [E]' if (v, pc) in ex else 'code [F]'
                r['insns'] += 1
            if c == 'data':
                r['data FF'] += sum(1 for b in t.img[v][pc - VIEWS[v][1]:pc - VIEWS[v][1] + n] if b == 0xff)
            r[c] += n
        rows[name] = r
    f.write('bytes per class and region\n')
    f.write(f'{"region":<22}' + ''.join(f'{c:>10}' for c in cols) + f'{"total":>8}{"insns":>8}\n')
    tot = dict.fromkeys(cols + ['insns'], 0)
    for name, v, lo, hi, title in FILES:
        r = rows[name]
        f.write(f'{name + " " + "%04X-%04X" % (lo, hi - 1):<22}' + ''.join(f'{r[c]:>10}' for c in cols)
                + f'{sum(r[c] for c in cols):>8}{r["insns"]:>8}\n')
        for c in tot:
            tot[c] += r[c]
    f.write(f'{"all":<22}' + ''.join(f'{tot[c]:>10}' for c in cols) + f'{sum(tot[c] for c in cols):>8}{tot["insns"]:>8}\n')
    f.write('\nclasses and their evidence\n'
            '  code [E]  instruction executed in an emulator run (build/fw-cov, make fw-cov)' + ('' if ex else ' - NO RUNS FOUND') + '\n'
            '  code [F]  instruction reached by the trace from the vector table (manual Table 3-1), not executed in a run\n'
            '  vector    vector table 0000-003F and CALLT table 0040-007F [F: manual]; erased slots of the EPROM jump table at 2000\n'
            '  jtab      words of a jump table and the key bytes of a keyed one [F: the instruction that goes through it];\n'
            '            words of a table of pointers to text records [F: the instructions that read them into HL]\n'
            '  text      bytes a print primitive (fw/d550-v102.sig) takes out of the ROM: its pointer and length followed back\n'
            '            over all paths to immediates, through wrappers, pointer cells, word tables; arrays by their index range [F]\n'
            f'  fill      runs of at least {FILL_MIN} FF that no traced instruction refers to [O]\n'
            '  data      data, not yet read: neither executed nor reached (may hold code no run and no path showed)\n')
    f.write(f'\njump tables: {len(t.tables)}, {sum(len(x.words) for x in t.tables.values())} words; pointer tables: {len(t.ptrtabs)}, '
            f'{sum(len(x) for x in t.ptrtabs.values())} words; '
            f'texts: {len(t.text)}; subroutines: '
            f'{sum(1 for v in VIEWS for a, k in t.labels[v].items() if "SUB" in k and a in t.code[v])}\n')
    by_root = {}
    for v in VIEWS:
        for a, r in t.root[v].items():
            by_root[r] = by_root.get(r, 0) + t.code[v][a]
    f.write('\ncode bytes by the entry they were first reached from\n')
    for r, n in sorted(by_root.items(), key=lambda x: -x[1]):
        f.write(f'  {n:6d}  {r}\n')
    f.write(f'\nopen ({len(t.issues)} + {len(s.unlabelled)} targets without a label)\n')
    for key, text in t.issues:
        f.write(f'  {text}\n')
    for v, pc, tg in s.unlabelled:
        f.write(f'  {fwtrace.va(v, pc)} -> {tg:04X}: no label\n')
    source_stats(s, f)
    return rows


SRC_CLASSES = ('instructions', 'instructions nothing reaches', 'tables and data explained', 'fill', 'data, not yet read')
# `; end rigid` / `; end unreached` close the block in front of them. A `db` block behind such a line with no comment of
# its own is not explained by it (else the second half of B4:AB24 would count as explained)
END_MARKS = ('; end rigid', '; end unreached')


def source_stats(s, f, src_dir=None):
    """The hand-kept source (fw/d550) by class, from its comments and the listing of make check-fw: what the sessions
    have explained, beside the trace's own classes above. A `db` / `dw` block counts as "not yet read" while the
    comment in front of it says so (or it has none), as fill if that comment begins `; fill`, else as explained."""
    src_dir = src_dir or FROZEN
    lst = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'build', 'fw', 'd550.lst')
    if not os.path.exists(lst) or not os.path.exists(os.path.join(src_dir, 'irom.asm')):
        f.write('\nthe hand-kept source by class: build/fw/d550.lst missing (make check-fw)\n')
        return
    rows = listing_lines(lst)
    f.write(f'\nthe hand-kept source ({os.path.relpath(src_dir)}) by class: bytes\n{"region":<22}' + ''.join(f'{c:>30}' for c in SRC_CLASSES) + f'{"total":>8}\n')
    for name, v, lo, hi, _ in FILES:
        addr = dict(rows.get(name, []))
        src = open(os.path.join(src_dir, name)).read().split('\n')
        st, whole = [], ''
        for i, ln in enumerate(src):
            if re.match(r'^[A-Za-z_][A-Za-z0-9_]*:', ln):
                whole = ''
            elif ln.startswith(END_MARKS):
                whole = ''
            elif ln.startswith(';'):
                if i and not src[i - 1].startswith(';'):
                    whole = ''
                whole += ln
            body = ln if re.match(r'^\tdb\s', ln) else ln.split(';')[0]
            if body.startswith('\t') and body.strip() and (i + 1) in addr:
                mn = body.split()[0].lower()
                if mn in ('db', 'dw'):
                    c = ('data, not yet read' if 'not yet read' in whole or not whole else 'fill' if whole.startswith('; fill')
                         else 'tables and data explained')
                else:
                    c = 'instructions' if addr[i + 1] in s.t.code[v] else 'instructions nothing reaches'
                st.append((addr[i + 1], c))
        n = dict.fromkeys(SRC_CLASSES, 0)
        for k, (ad, c) in enumerate(st):
            n[c] += (st[k + 1][0] if k + 1 < len(st) else hi) - ad
        f.write(f'{name + " " + "%04X-%04X" % (lo, hi - 1):<22}' + ''.join(f'{n[c]:>30}' for c in SRC_CLASSES) + f'{sum(n.values()):>8}\n')


# ---- call graph ---------------------------------------------------------------------------------------------------
# what an instruction touches, from its operands: (name, test on a 16-bit address) and SFR names
AREAS = [('LA32', lambda a: 0xe000 <= a < 0xe800), ('chorus', lambda a: 0xf000 <= a < 0xf008),
         ('reverb port', lambda a: 0xf800 <= a < 0xf805), ('LCD', lambda a: 0xf840 <= a < 0xf880),
         ('keys', lambda a: a == 0xf93f), ('status F9BF', lambda a: a == 0xf9bf),
         ('window data', lambda a: 0x8000 <= a < 0xc000)]
SFRS = [('serial', re.compile(r'\b(RXB|TXS|SCM|SCC|BRG|SEIC|SRIC|STIC)\b')), ('A/D', re.compile(r'\b(ADM|ADCR|ADIC)\b')),
        ('timers', re.compile(r'\b(TM[01]|MD[01]|TMC[01]|TMIC[01]|CR[01][01]|CRC|CRIC\w*|UDC\w*|PWM\w*|CPT\w*)\b')),
        ('bank P0', re.compile(r'(?<![A-Z0-9])P0(?![0-9A-Z])')), ('ports', re.compile(r'\b(P[1-5]|PM[0-5]|PMC[0-5])\b')),
        ('standby', re.compile(r'\b(STBC|WDM|MM)\b'))]
RE_A16 = re.compile(r'(?<![$!A-Z0-9])[#!]?0?([0-9A-F]{4})H')


def touches(t, v, pc):
    txt = t.tab[v][pc][2]
    mnem = txt.split()[0]
    out = set()
    if mnem in fwtrace.FLOW:
        return out
    for x in RE_A16.findall(txt):
        a = int(x, 16)
        for name, test in AREAS:
            if test(a):
                out.add(name)
        if 0xc000 <= a < 0xe000:
            out.add('RAM %02Xxx' % (a >> 8))
    for name, rx in SFRS:
        if rx.search(txt[len(mnem):]):
            out.add(name)
    return out


def callgraph(s, out):
    """Subroutines, who calls whom, what they touch; grouped under the routines the reset path and the interrupts enter.
    Writes OUT/callgraph.txt (every subroutine) and prints the group table."""
    t = s.t
    import fwcov
    ex = {fwcov.rom_of(t, *k) for k in executed()}
    subs = sorted((v, a) for v in VIEWS for a, k in t.labels[v].items()
                  if a in t.code[v] and (k & {'SUB', 'JTAB'} or any(x.startswith('VEC') for x in k)))
    mem = {x: t.members(*x) for x in subs}
    owner = {}                                   # instruction -> the subroutine with the nearest entry before it
    for x in subs:
        for ins in mem[x]:
            if ins not in owner or (owner[ins][0] != ins[0]) or not (owner[ins][1] <= ins[1]) or (x[0] == ins[0] and owner[ins][1] < x[1] <= ins[1]):
                if x[0] == ins[0] and x[1] <= ins[1] or ins not in owner:
                    owner[ins] = x
    size = {x: 0 for x in subs}
    exe = {x: 0 for x in subs}
    touch = {x: set() for x in subs}
    calls = {x: set() for x in subs}
    for ins, x in owner.items():
        n = t.code[ins[0]][ins[1]]
        size[x] += n
        exe[x] += n if ins in ex else 0
    for x in subs:
        for ins in mem[x]:
            touch[x] |= touches(t, *ins)
            for k, tv, tg in t.succ[ins]:
                if k == 'c' and (tv, tg) in mem:
                    calls[x].add((tv, tg))
    callers = {x: set() for x in subs}
    for x in subs:
        for c in calls[x]:
            callers[c].add(x)

    def reach(x, stop=()):
        seen, todo = set(), [x]
        while todo:
            y = todo.pop()
            if y in seen or y in stop:
                continue
            seen.add(y)
            todo += list(calls[y])
        return seen

    # which runs executed a subroutine's entry: the signature that tells idle code from note, exclusive, panel code
    import fwcov
    try:
        cov = fwcov.load()
    except SystemExit:
        cov = {}
    keyruns = {n for n in cov if os.path.exists(os.path.join(fwcov.COV, n + '.keys'))}

    def domain(x):
        r = {n for n, (xs, js) in cov.items() if x in xs}
        if not r:
            return '-'                               # in no run
        if 'boot' in r:
            return 'idle'                            # runs without any input: init, main loop, interrupts
        if r <= keyruns:
            return 'keys'                            # only in runs with panel keys
        if r <= {'params'} | keyruns and 'params' in r:
            return 'excl'                            # needs exclusive messages
        if not r & keyruns or r <= {'play', 'pchange', 'params', 'bulkload'}:
            return 'note'                            # needs channel messages
        return 'mixed'
    dom = {x: domain(x) for x in subs}
    with open(os.path.join(out, 'callgraph.txt'), 'w') as f:
        f.write('# subroutine  bytes  executed bytes  runs (idle / note / excl / keys / mixed / -)  callers  calls | touches\n')
        for x in subs:
            f.write('%-9s %5d %5d %-5s callers %-3d calls: %s | touches: %s\n' % (
                lab(*x), size[x], exe[x], dom[x], len(callers[x]), ' '.join(lab(*c) for c in sorted(calls[x])) or '-',
                ', '.join(sorted(touch[x])) or '-'))
    # interrupt handlers: what only they reach
    cnt = {}
    tops = []
    for a, src in sorted(fwtrace.VECTORS.items()):
        w = t.word(a)
        if a and w in t.code['L']:
            tops.append((('L', w), '%04X %s' % (a, src)))
    print('interrupt handlers (vector, slot, subroutines reached, their bytes, executed, touches)')
    for h, n in tops:
        r = reach(h) if h in mem else set()
        io = sorted(set().union(*[touch[y] for y in r]) if r else [])
        print('  %-42s %-7s %3d subs %5d bytes %5d executed | %s' % (n, lab(*h), len(r), sum(size[y] for y in r), sum(exe[y] for y in r),
                                                                   ', '.join(x for x in io if not x.startswith('RAM'))))

    def summary(v, lo, hi):
        xs = [x for x in subs if x[0] == v and lo <= x[1] < hi]
        c = {}
        for x in xs:
            c[dom[x]] = c.get(dom[x], 0) + 1
        io = sorted(set().union(*[touch[x] for x in xs]) if xs else [])
        code = sum(n for a, n in t.code[v].items() if lo <= a < hi)
        ecode = sum(n for a, n in t.code[v].items() if lo <= a < hi and (v, a) in ex)
        outc = {}
        for x in xs:                                 # where the range's calls go, by 4 KiB
            for cv, ca in calls[x]:
                if not (cv == v and lo <= ca < hi):
                    k = '%s:%Xxxx' % (cv, ca >> 12)
                    outc[k] = outc.get(k, 0) + 1
        return (len(xs), code, ecode, ' '.join('%s:%d' % kv for kv in sorted(c.items(), key=lambda kv: -kv[1])),
                ', '.join(x for x in io if not x.startswith('RAM')), ' '.join('%s:%d' % kv for kv in sorted(outc.items(), key=lambda kv: -kv[1])[:5]))
    cut = getattr(s, 'cut', None)
    if cut:
        ranges = []
        for part in cut.split(','):
            v, r = part.split(':') if ':' in part else ('L', part)
            lo, hi = (int(x, 16) for x in r.split('-'))
            ranges.append((v, lo, hi + 1))
    else:
        ranges = [(v, a, a + 0x200) for v in VIEWS for a in range(VIEWS[v][1], VIEWS[v][1] + VIEWS[v][2], 0x200)
                  if any(a <= c < a + 0x200 for c in t.code[v])]
    print('range          subs  code bytes  executed  entries by run signature             touches | calls leaving the range')
    for v, lo, hi in ranges:
        n, code, ecode, sig, io, outc = summary(v, lo, hi)
        print('%-3s %04X-%04X %4d %8d %8d    %-36s %s | %s' % (v, lo, hi - 1, n, code, ecode, sig, io, outc))


TOP = '''; Roland D-550 firmware v1.02: mask ROM (uPD78312G-022, IC25) and program EPROM (IC22) in one assembly.
; Written by model/tools/fwsrc.py from the trace of the images, then kept by hand. make check-fw: it assembles to
; the original images.
;
; Conventions (keep them when editing)
;   Labels    L_xxxx mask ROM and EPROM 2000-7FFF, E_xxxx the EPROM's own 0000-1FFF, B4_xxxx / B6_xxxx the two banks.
;             xxxx is the address in the original v1.02 images and stays when code moves: a label is a name, not an
;             address. `L_03FE+2` names a byte inside an instruction or a table. A routine or a variable gets a real
;             name when its job is understood (model/tools/fwsrc.py rename OLD NEW), not before.
;   Symbols   d550.inc: IR_ internal RAM, RBn_ a register of bank n through its short direct address, W_ work RAM,
;             T0_ / T1_ tone RAM and C2_ / C3_ card in the window (WR_: either), LA32_, CHO_, REV_, LCD_, KEY_, GA_
;             the devices. SFRs have NEC's names (reg78310.inc).
;   Numbers   an operand written as a number is meant as one, or is not decided. A number that means something
;             gets a comment with the meaning and the unit.
;   Forms     `!sym` is the 16-bit direct form, a bare symbol the short direct form (saddr, FE20-FF1F): keep what
;             is there, the original has `!` forms on internal RAM. `R1` and `A` are different encodings.
;   Evidence  a comment says what the code does and how that is known: [F] read from the code, [E] seen in the
;             emulator, [D] seen on the chip, [S] schematic or service notes, [O] open (a guess; listed).
;   Fill      `db N dup (0ffh)` is unused space [O]. The last fill block of each file is the region's free space:
;             code that grows takes its bytes from there (the `size` check below fails until it fits).
;   Rigid     between `; rigid:` and `; end rigid` the layout must stay: the CPU's tables, code that is copied
;             to RAM as one block. The shift test puts no padding there.
;   Checks    make check-fw; make check-fw-shift (the code can be moved: model/tools/fwshift.py, shift.cfg).
;
; Load addresses: 00000-0FFFF the EPROM as it is programmed, 10000-11FFF the mask ROM. The CPU sees
;   0000-1FFF  the mask ROM (irom.asm); the EPROM's own 0000-1FFF (eprom_low.asm) only while /EA is low
;   2000-7FFF  main.asm
;   8000-BFFF  bank4.asm with P0 = 2xH, bank6.asm (EPROM C000-FFFF) with P0 = AxH
; so both low images and bank 6 are assembled with PHASE. (The vendored ASL allows load addresses above FFFFH for
; that; the address the CPU sees stays checked against 64 KiB.)

\tcpu\t78310
\tpage\t0
\tinclude\t"reg78310.inc"
\tinclude\t"d550.inc"

size\tmacro\tlimit
\tif\tPC <> limit
\t error\t"the region does not end at its last address + 1: take the difference out of (or add it to) its last fill block"
\tendif
\tendm

\torg\t0000h
\tinclude\t"eprom_low.asm"
\tsize\t2000h
\torg\t2000h
\tinclude\t"main.asm"
\tsize\t8000h
\torg\t8000h
\tinclude\t"bank4.asm"
\tsize\t0c000h
\torg\t0c000h
\tphase\t8000h
\tinclude\t"bank6.asm"
\tsize\t0c000h
\tdephase
\torg\t10000h
\tphase\t0000h
\tinclude\t"irom.asm"
\tsize\t2000h
\tdephase

; What the mask ROM names in the EPROM. The mask ROM is a chip: on the real machine these addresses are fixed, and an
; EPROM built from a source in which one of them moved does not run. FREE_IROM (asl -D FREE_IROM) drops the check
; for builds that only an emulator runs, with the mask ROM image from this assembly (make check-fw-shift).
fixed\tmacro\tlbl,adr
\tif\tlbl <> adr
\t error\t"an address the mask ROM names has moved"
\tendif
\tendm
\tifndef\tFREE_IROM
%s\tendif
\tend
'''


SHIFT_CFG = '''# What the shift test (model/tools/fwshift.py, make check-fw-shift) has to know about this firmware.
#
# pin FILE LABEL MNEMONIC COPYFILE IMAGE:LO-HI
#   Code that the firmware reads as data. L:16DC-16EB (irom.asm) takes two random bytes out of the mask ROM's own code,
#   at 0400H + timer 0's count (0 ... MD0 = 01D3H) with C added to the low byte without carry, so the bytes 0400-0601
#   are part of the behaviour [F]. A build that changes one of them is
#   compared with a control in which the first MNEMONIC behind LABEL in FILE takes a copy of the original bytes (put into
#   a fill block of COPYFILE) instead.
pin irom.asm L_16DC addw main.asm irom:0400-0601
'''


def make(a):
    """The trace of the images. It takes about 90 s and depends on nothing but the tracer, the images, the entries
    and the signature file, so it is kept in build/fw-src/trace.pickle under a key made of those files' contents
    (FW_NO_TRACE_CACHE=1 in the environment: trace anew)."""
    import hashlib
    import pickle
    h = hashlib.sha256()
    for f in (fwtrace.__file__, a.fw, a.irom, a.entries, a.sigs):
        h.update(open(f, 'rb').read())
    h.update(repr(sorted(a.entry)).encode())
    cache = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'build', 'fw-src', 'trace.pickle')
    if not os.environ.get('FW_NO_TRACE_CACHE') and os.path.exists(cache):
        try:
            key, t = pickle.load(open(cache, 'rb'))
            if key == h.hexdigest():
                return Source(t)
        except Exception:
            pass
    fw = fwtrace.load(a.fw, a.irom)
    t = fwtrace.trace(fw, a.entry, a.entries, fwtrace.load_low(a.fw), fwtrace.read_sigs(a.sigs))
    try:
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        pickle.dump((h.hexdigest(), t), open(cache, 'wb'))
    except Exception:
        pass
    return Source(t)


def generate(a):
    s = make(a)
    os.makedirs(a.out, exist_ok=True)
    where = {name: s.write(a.out, name, v, lo, hi, title) for name, v, lo, hi, title in FILES}
    with open(os.path.join(a.out, 'lines.json'), 'w') as f:
        json.dump(where, f)
    with open(os.path.join(a.out, 'd550.asm'), 'w') as f:
        f.write(TOP % ''.join('\t fixed\t%s,0%04xh\t; %s\n' % (nm, ad, ', '.join(fwtrace.va(*w) for w in sorted(who)[:4]))
                              for nm, (v, ad, who) in sorted(s.fixed.items(), key=lambda kv: (kv[1][0], kv[1][1]))))
    s.write_inc(a.out)
    with open(os.path.join(a.out, 'shift.cfg'), 'w') as f:
        f.write(SHIFT_CFG)
    for old in ('d550_ext.inc', 'eprom_low.lst', 'eprom_low.p', 'eprom_low.bin', 'd550.bin'):
        if os.path.exists(os.path.join(a.out, old)):
            os.remove(os.path.join(a.out, old))
    with open(os.path.join(a.out, 'stats.txt'), 'w') as f:
        stats(s, f)
    with open(os.path.join(a.out, 'report.txt'), 'w') as f:
        fwtrace.report(s.t, f)
        s.symbol_report(f)
    kinds = [kind for its in s.items.values() for _, kind, _, _ in its]
    nb = {}
    for its in s.items.values():
        for _, kind, n, _ in its:
            nb[class_of(kind)] = nb.get(class_of(kind), 0) + n
    print(f'source: {kinds.count("code")} instructions; bytes: ' + ', '.join(f'{CLASS_NAME[c]} {nb.get(c, 0)}' for c in CLASSES))
    print(f'{len(s.unlabelled)} branch / call targets without a label, {len(s.t.issues)} open (build/fw-src/stats.txt)')
    for v, pc, tg in s.unlabelled:
        print(f'  {v}:{pc:04X} -> {tg:04X}')
    if s.unlabelled:
        sys.exit('a branch or call target has no label')


# ---- after the freeze: fragments and renaming (the hand-kept source is fw/d550; this tool never writes it, except rename) ----
FROZEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'fw', 'd550')
# documents that name things as they are now (the others are logs: a section there names things as of its date)
LIVING_DOCS = ('docs/firmware.md', 'docs/firmware-findings.md')
RE_NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def name_map(src):
    """SRC/names.map: generated name -> the name it was given by hand ('OLD NEW' per line, written by rename)."""
    out = {}
    path = os.path.join(src, 'names.map')
    if os.path.exists(path):
        for ln in open(path):
            p = ln.split('#')[0].split()
            if len(p) == 2:
                out[p[0]] = p[1]
    return out


def former_names(src):
    """SRC/names.map: every name a symbol had before -> the name it has now: the generated name, and the names given
    by hand before the present one (`GEN NEW # was OLD1 OLD2`, kept by rename). interface --update
    finds the hand-written column of a row under any of them."""
    out = {}
    path = os.path.join(src, 'names.map')
    if os.path.exists(path):
        for ln in open(path):
            p = ln.split('#')[0].split()
            if len(p) == 2:
                out[p[0]] = p[1]
                m = re.search(r'#\s*was\s+(.*)$', ln)
                for old in (m.group(1).split() if m else []):
                    out[old] = p[1]
    return out


def name_history(src):
    """{generated name: [names given by hand before the present one]} from the `# was` comments of names.map."""
    out = {}
    path = os.path.join(src, 'names.map')
    if os.path.exists(path):
        for ln in open(path):
            p = ln.split('#')[0].split()
            m = re.search(r'#\s*was\s+(.*)$', ln)
            if len(p) == 2 and m:
                out[p[0]] = m.group(1).split()
    return out


def rename(a):
    """rename OLD NEW: every whole-word occurrence in the hand-kept source; recorded in names.map so that a fragment
    comes out with the names the source uses."""
    old, new = a.fw2, a.names[0] if a.names else None
    if not old or not new or not RE_NAME.match(old) or not RE_NAME.match(new):
        sys.exit('rename OLD NEW')
    files = sorted(f for f in os.listdir(a.src) if f.endswith(('.asm', '.inc', '.cfg', '.ref')))
    rx_old = re.compile(r'(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])' % re.escape(old))
    rx_new = re.compile(r'(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])' % re.escape(new), re.I)
    text = {f: open(os.path.join(a.src, f)).read() for f in files}
    if any(rx_new.search(tx.split(';')[0]) for t_ in text.values() for tx in t_.split('\n')):
        sys.exit(f'{new} is already used in {a.src} (the assembler does not tell upper from lower case)')
    n = sum(len(rx_old.findall(t_)) for t_ in text.values())
    if not n:
        sys.exit(f'{old} does not occur in {a.src}')
    for f in files:
        if rx_old.search(text[f]):
            with open(os.path.join(a.src, f), 'w') as fo:
                fo.write(rx_old.sub(new, text[f]))
    m = name_map(a.src)
    hist = name_history(a.src)
    gen = next((g for g, h in m.items() if h == old), old)      # the generated name behind a name that was given before
    if gen != old:
        hist.setdefault(gen, []).append(old)                    # a name given by hand before: kept, for interface --update
    m[gen] = new
    with open(os.path.join(a.src, 'names.map'), 'w') as fo:
        fo.write('# generated name -> name given by hand (model/tools/fwsrc.py rename); read by fwsrc.py fragment\n')
        fo.write('# `# was A B`: names it had by hand before (interface --update follows them)\n')
        fo.write(''.join('%s %s%s\n' % (g, h, ' # was ' + ' '.join(hist[g]) if hist.get(g) else '') for g, h in sorted(m.items())))
    print(f'{old} -> {new}: {n} places in {a.src}; now: make check-fw')
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
    for doc in LIVING_DOCS:                             # documents are not rewritten: say where the old name is quoted
        path = os.path.join(root, doc)
        if os.path.exists(path):
            for k, ln in enumerate(open(path), 1):
                if rx_old.search(ln):
                    print(f'  {doc}:{k} quotes {old}: write {new} or the address (make check-fw-names)')


def fragment(a):
    """fragment VIEW:LO-HI: the source text of a range, from a fresh trace of the images, for pasting into the hand-kept
    source. --entry VIEW:ADDR makes the tracer read from there as code; --text VIEW:ADDR:LEN and --table VIEW:ADDR:WORDS
    (hex address, decimal count) class bytes as a text or as a table of addresses, on your evidence (say so in the comment)."""
    v, r = a.fw2.split(':')
    lo, hi = (int(x, 16) for x in r.split('-'))
    fw = fwtrace.load(a.fw, a.irom)
    t = fwtrace.trace(fw, a.entry, a.entries, fwtrace.load_low(a.fw), fwtrace.read_sigs(a.sigs))
    for spec in a.text:
        tv, ad, n = spec.split(':')
        t.text[(tv, int(ad, 16))] = (int(n), '[O] given by hand (fwsrc.py fragment --text): say what prints it')
        t.texthdr[(tv, int(ad, 16))] = 0
        t.labels[tv][int(ad, 16)].add('TEXT')
    for spec in a.table:
        tv, ad, n = spec.split(':')
        ad = int(ad, 16)
        ws = [t.vword(tv, ad + 2 * i) for i in range(int(n))]
        t.wtabs[(tv, ad)] = (ws, '[O] given by hand (fwsrc.py fragment --table): say what reads it', 'the count given')
        t.labels[tv][ad].add('WTAB')
        for w in ws:
            if w and t.in_view(t.rom_view(tv, w), w):
                t.labels[t.rom_view(tv, w)][w].add('DATA')
    s = Source(t)
    names = name_map(a.src)
    rx = re.compile(r'(?<![A-Za-z0-9_])(%s)(?![A-Za-z0-9_])' % '|'.join(map(re.escape, sorted(names, key=len, reverse=True)))) if names else None
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        for name, fv, flo, fhi, title in FILES:
            if fv != v or not (flo <= lo < fhi):
                continue
            where = s.write(d, name, fv, flo, fhi, title)
            lines = open(os.path.join(d, name)).read().split('\n')
            hit = sorted(n for n, (pc, kind, ln, txt) in where.items() if lo <= pc <= hi)
            if not hit:
                sys.exit('nothing in that range')
            first = hit[0] - 1
            while first > 0 and lines[first - 1] and not lines[first - 1].startswith('\t'):
                first -= 1                              # the label and comment lines of the first item
            out = '\n'.join(lines[first:hit[-1]])
            print(rx.sub(lambda m: names[m.group(1)], out) if rx else out)
    for name, (ad, cls) in sorted(s.sym.items(), key=lambda kv: kv[1][0]):
        if not os.path.exists(os.path.join(a.src, 'd550.inc')) or not re.search(
                r'(?<![A-Za-z0-9_])%s\s+equ' % re.escape(names.get(name, name)), open(os.path.join(a.src, 'd550.inc')).read()):
            if any(name in ln for ln in out.split('\n')):
                print(f'; new in d550.inc:\t{name}\tequ\t0{ad:04x}h', file=sys.stderr)


# ---- the routine list of a range: the trace's entries against the headers of the hand-kept source ----
HEADER_FIELDS = ('In', 'Out', 'Changes', 'Callers')
RE_HEAD = re.compile(r'^; ([A-Za-z_][A-Za-z0-9_]*)\s+\((\w+):([0-9A-F]{4})\)')
RE_CONT = re.compile(r'^; continues ([A-Za-z_][A-Za-z0-9_]*)\s+\((\w+):([0-9A-F]{4})\)')


def listing_lines(lst):
    """{file: [(source line number, CPU address)]} from the assembler's listing (include depth 1)."""
    rows, cur = {}, None
    for ln in open(lst, encoding='latin-1'):
        m = re.match(r'^\s*\d+/\s*[0-9A-F]+ :\s+include\s+"([^"]+)"', ln)
        if m:
            cur = rows.setdefault(m.group(1), [])
            continue
        m = re.match(r'^\(1\)\s*(\d+)/\s*([0-9A-F]+) :', ln)
        if m and cur is not None:
            cur.append((int(m.group(1)), int(m.group(2), 16)))
    return rows


def header_of(lines, i):
    """The comment block directly above line index i (a label line), top first."""
    j = i
    while j > 0 and lines[j - 1].startswith(';'):
        j -= 1
    return lines[j:i]

# ---- two checks of the comments: addresses against the listing, run statements against the coverage ----
RE_VADDR = re.compile(r'(?<![A-Za-z0-9_])(L|E|B4|B6):([0-9A-F]{4})(?![0-9A-Za-z_])((?:\s*(?:,|/|-|–|and)\s*[0-9A-F]{4}(?![0-9A-Za-z_:]))*)')
RE_MORE = re.compile(r'\s*(,|/|-|–|and)\s*([0-9A-F]{4})')


def comment_addresses(text):
    """The addresses a comment names: [(view, address, end of the range or None)]. `L:28CF, 2924`, `L:05E6 / 0617`,
    `L:0D83-0D84, 0D89`: a four-digit hexadecimal number behind `,`, `/`, `and` goes on with the same view, one behind
    `-` ends a range."""
    out = []
    for m in RE_VADDR.finditer(text):
        out.append([m.group(1), int(m.group(2), 16), None])
        for sep, x in RE_MORE.findall(m.group(3)):
            if sep in '-–':
                out[-1][2] = int(x, 16)
            else:
                out.append([m.group(1), int(x, 16), None])
    return [tuple(x) for x in out]


def statement_bounds(sv):
    """From the listing: view -> (starts of statements, last bytes of statements). A `dw` line counts word by word."""
    starts, ends = {}, {}
    for name, v, lo, hi, _ in FILES:
        st = sv[name][1]
        for k, (ad, mn, ops, _, _) in enumerate(st):
            nxt = st[k + 1][0] if k + 1 < len(st) else hi
            if nxt <= ad:
                continue
            for x in (range(ad, nxt, 2) if mn == 'dw' else (ad,)):
                starts.setdefault(v, set()).add(x)
            for x in (range(ad + 1, nxt, 2) if mn == 'dw' else (nxt - 1,)):
                ends.setdefault(v, set()).add(x)
    return starts, ends


def check_addresses(sv, fname, lo, hi):
    """Every VIEW:ADDR in a comment that belongs to the range (the comment lines above and on the statements at
    lo ... hi) must be the start of a statement of that view in the listing; the end of a range may also be the last
    byte of a statement and must not lie below its start. Returns (number checked, [messages])."""
    starts, ends = statement_bounds(sv)
    v, st, _ = sv[fname]
    line_addr = sorted((line, ad) for ad, _, _, _, line in st)
    import bisect
    keys = [x[0] for x in line_addr]
    n, bad = 0, []
    for i, ln in enumerate(open(os.path.join(sv['.src'], fname)).read().split('\n'), 1):
        tail = ln.split('"')[-1] if re.match(r'^\tdb\s', ln) else ln      # a `;` inside a text is not a comment
        if ';' not in tail:
            continue
        k = bisect.bisect_left(keys, i)
        if k == len(keys) or not (lo <= line_addr[k][1] <= hi):
            continue
        text = tail.split(';', 1)[1]
        for cv, ad, end in comment_addresses(text):
            n += 1
            if ad not in starts.get(cv, ()):
                near = max((x for x in starts.get(cv, ()) if x < ad), default=None)
                bad.append(f'{fname}:{i}: {cv}:{ad:04X} is not the start of a statement'
                           + (f' (the one before it starts at {near:04X})' if near is not None else ''))
            if end is not None:
                n += 1
                if end < ad or (end not in starts.get(cv, ()) and end not in ends.get(cv, ())):
                    bad.append(f'{fname}:{i}: {cv}:{ad:04X}-{end:04X}: {end:04X} is neither the start nor the last byte of a statement')
    return n, bad


RE_ONLY = re.compile(r'\bin (?:the run )?([a-z][a-z0-9-]*) only\b')


def runs_field(hd):
    """The text of a header's Runs field (its line and the continuation lines), or None."""
    out = None
    for h in hd:
        if re.match(r'^;   Runs\b', h):
            out = h[len(';   Runs'):]
        elif out is not None and re.match(r'^;   [A-Z][a-z]+\b', h):
            break
        elif out is not None:
            out += ' ' + h[1:].strip()
    return out


def no_run_part(text):
    """The sentence of a comment that begins with "In no run": up to the next sentence."""
    m = re.search(r'\b[Ii]n no run\b', text)
    if not m:
        return ''
    e = re.search(r'\.\s+[A-Z]', text[m.end():])
    return text[m.end():m.end() + e.start()] if e else text[m.end():]


def covered(addrs, insns, v):
    """The instructions of `insns` that a list of comment addresses names: a single address itself, a range every
    instruction that starts in it."""
    out = set()
    for cv, ad, end in addrs:
        if cv == v:
            out |= {x for x in insns if ad <= x <= (ad if end is None else end)}
    return out


def check_runs(name, v, e, insns, ex, cov, hd, extra, inline):
    """A routine's statements about runs against the coverage files. insns: its instructions (its `; continues`
    blocks included); ex: (view, address) -> runs; hd: its header lines; extra: the comment blocks above its
    `; continues` labels; inline: instruction address -> its line's comment. Returns [messages]."""
    bad = []
    order = list(cov)
    runs = lambda x: ex.get((v, x), set())
    gaps = {x for x in insns if not runs(x)}
    text = runs_field(hd)
    if text is None:
        return [f'{name}: the header has no Runs field']
    head = re.split(r'\[E\]|\. |\(|;', text, maxsplit=1)[0]
    every = 'every instruction' in head
    said = [w.strip() for w in head.replace('every instruction', '').split(',') if w.strip()]
    m = re.fullmatch(r'all (\d+)', said[0]) if len(said) == 1 else None
    rr = runs(e)
    want = 'all %d' % len(order) if len(rr) == len(order) else ', '.join(n for n in order if n in rr) or 'none'
    if (m and (int(m.group(1)) != len(order) or len(rr) != len(order))) or (not m and set(said) != (rr or {'none'})):
        bad.append(f'{name}: the Runs field says "{", ".join(said)}", the entry is executed in: {want}')
    named = covered(comment_addresses(no_run_part(text)), insns, v)
    for t2 in extra:
        named |= covered(comment_addresses(no_run_part(t2)), insns, v)
    marked = {x for x, c in inline.items() if x in insns and re.search(r'\bin no run\b', c)}
    for x in sorted((named | marked) - gaps):
        bad.append(f'{name}: {v}:{x:04X} is marked as in no run, but is executed in ' + ', '.join(n for n in order if n in runs(x)))
    for x in sorted(gaps - named - marked):
        bad.append(f'{name}: {v}:{x:04X} is executed in no run and is not named after "In no run" nor marked on its line')
    if every and gaps:
        bad.append(f'{name}: the Runs field says "every instruction", {len(gaps)} instructions are executed in no run')
    pos = 0
    for m in RE_ONLY.finditer(text):                    # "(L:1000-1002 ..., in the run envelopes only)"
        seg = text[pos:m.start()]
        seg = seg[max(seg.rfind('. '), seg.rfind('[E]'), seg.rfind(';')) + 1:]
        pos = m.end()
        if m.group(1) not in cov:
            bad.append(f'{name}: "in {m.group(1)} only": no such run')
            continue
        for x in sorted(covered(comment_addresses(seg), insns, v)):
            if runs(x) != {m.group(1)}:
                bad.append(f'{name}: {v}:{x:04X} is said to run in {m.group(1)} only; it is executed in: '
                           + (', '.join(n for n in order if n in runs(x)) or 'no run'))
    for x, c in sorted(inline.items()):
        for r in re.findall(r'\[E: run ([a-z][a-z0-9-]*)\]', c):
            if x in insns and r not in runs(x):
                bad.append(f'{name}: {v}:{x:04X} is marked [E: run {r}], but that run does not execute it')
    return bad



def runfields(s, a):
    """runfields VIEW:LO-HI: write the run list of every header's Runs field in the range from the coverage files
    (a new coverage run changes the lists of all headers it reaches). Only the list in front of the
    field's first `[E]`, `. `, `(` or `;` is written ("all N" or the runs in the order of runs.txt, with ", every
    instruction" kept if it stands there); a field that is just `@RUNS@` becomes the list with ", every instruction
    [E]" or, if instructions are executed in no run, the list with "[E]" (the check of `routines` then asks for
    the "In no run" sentence). What else a field says is the writer's and is checked by `routines`."""
    t = s.t
    v, r = a.fw2.split(':')
    lo, hi = (int(x, 16) for x in r.split('-'))
    fname = next(n for n, fv, flo, fhi, _ in FILES if fv == v and flo <= lo < fhi)
    import fwcov
    cov = fwcov.load()
    ex = {}
    for n, (xs, js) in cov.items():
        for k in xs:
            ex.setdefault(fwcov.rom_of(t, *k), set()).add(n)
    path = os.path.join(a.src, fname)
    src = open(path).read().split('\n')
    out, i, changed = [], 0, 0
    entry = None
    while i < len(src):
        ln = src[i]
        m = RE_HEAD.match(ln)
        if m and not RE_CONT.match(ln):
            entry = int(m.group(3), 16) if m.group(2) == v and lo <= int(m.group(3), 16) <= hi else None
        if entry is None or not re.match(r'^;   Runs\b', ln):
            out.append(ln)
            i += 1
            continue
        j = i + 1
        while j < len(src) and src[j].startswith(';            ') and not re.match(r'^;   [A-Z][a-z]+\b', src[j]):
            j += 1
        text = ln[len(';   Runs'):] + ''.join(' ' + h[1:].strip() for h in src[i + 1:j])
        head = re.split(r'\[E\]|\. |\(|;', text, maxsplit=1)[0]
        rest = text[len(head):]
        rr = ex.get((v, entry), set())
        want = 'all %d' % len(cov) if len(rr) == len(cov) else ', '.join(n for n in cov if n in rr) or 'none'
        if head.strip() == '@RUNS@':
            gaps = any((v, x) not in ex for (mv, x) in t.members(v, entry) if mv == v)
            new = want + (' [E]' if gaps else ', every instruction [E]') + rest
        else:
            new = want + (', every instruction' if 'every instruction' in head else '') + (' ' if rest[:1] in ('[', '(') else '') + rest
        if new.strip() != text.strip():
            changed += 1
            ls = textwrap.wrap(new.strip(), 118 - 13, break_long_words=False, break_on_hyphens=False)
            out += [';   Runs     ' + ls[0]] + [';            ' + x for x in ls[1:]]
        else:
            out += src[i:j]
        entry = None
        i = j
    if changed:
        open(path, 'w').write('\n'.join(out))
    print(f'runfields {v}:{lo:04X}-{hi:04X} ({fname}): {changed} Runs fields rewritten from {len(cov)} runs')


def reach_owner(t, entries):
    """{(view, address) of an instruction: (view, entry)} for entries = {view: sorted entry addresses}: an
    instruction belongs to the nearest entry in front of it, in its view, that reaches it without following calls;
    one reached only from an entry behind it or from another view belongs to the first such entry. The one rule of
    `routines` and of the RAM map (fwram.py)."""
    mem = {(v, e): t.members(v, e) for v in entries for e in entries[v]}
    owner = {}
    for (v, e), ms in mem.items():
        for ins in ms:
            if ins[0] == v and e <= ins[1] and (ins not in owner or owner[ins][1] < e):
                owner[ins] = (v, e)
    for (v, e), ms in mem.items():
        for ins in ms:
            owner.setdefault(ins, (v, e))
    return owner


def routines(s, a):
    """routines VIEW:LO-HI: every entry of the range the trace knows (call targets, jump-table targets, vectors, and
    the handler a vector's slot jumps to) with bytes, callers, runs and whether the hand-kept source has a header for
    it; what in the range belongs to no routine. A block the source marks `; continues NAME  (VIEW:ADDR)` above its
    label (a routine that goes on elsewhere: the mask's patches at 1949 / 1971) is listed with the jumps into it,
    which the comment above its label must name; it needs no header, NAME must have one.
    Exit status 1 if a routine has no complete header, a call site is missing in a header's Callers, an instruction
    of the range is in no routine, the source holds instructions there that nothing reaches outside an
    `; unreached:` ... `; end unreached` block, an address in a comment of the range is not one of the listing
    (check_addresses), or a statement about runs disagrees with the coverage files (check_runs).
    Needs the listing of make check-fw (build/fw/d550.lst)."""
    t = s.t
    v, r = a.fw2.split(':')
    lo, hi = (int(x, 16) for x in r.split('-'))
    fname = next(n for n, fv, flo, fhi, _ in FILES if fv == v and flo <= lo < fhi)
    names = name_map(a.src)
    import fwcov
    cov = fwcov.load()
    ex = {}
    for n, (xs, js) in cov.items():
        for k in xs:
            ex.setdefault(fwcov.rom_of(t, *k), set()).add(n)
    entries = set(x for x in t.code[v] if lo <= x <= hi and
                  (t.labels[v][x] & {'SUB', 'JTAB'} or any(k.startswith('VEC') for k in t.labels[v][x])))
    # an interrupt handler is entered through its slot: the vector names the slot, the slot is `br !handler`. The
    # RESET vector names the mask ROM's reset_entry, which runs straight into a `br` to the slot L:2000, and that one
    # to the EPROM's init: the chain is followed through fall-through code up to the first jump, then
    # through instructions that are nothing but a jump. A slot itself (three bytes of `br`) is listed, and needs no
    # header: it is described at the vector table and in its handler's Callers.
    # The EPROM's own low image has its slots in ROM and its vectors pointing at their copy in RAM
    # (E:0080 copies E:0040-0078 to DEC0): the tracer marks such a slot RAMVEC (fwtrace.low_vectors), and it is a slot
    # of the same kind.
    slot, slots = {}, set()
    for sv in VIEWS:
        for sa in t.code[sv]:
            vec = sorted([k for k in t.labels[sv][sa] if k.startswith('VEC')] +
                         ['VEC%02X' % a for a, r in t.vec_ram.items() if 'RAMVEC' in t.labels[sv][sa] and (r[1], r[3]) == (sv, sa)])
            if not vec:
                continue
            cur, via, landed = (sv, sa), None, True      # landed: reached by the vector or by a jump, not by falling in
            for _ in range(8):
                sc = list(t.succ[cur])
                if len(sc) != 1 or not (sc[0][0] == 'j' or (sc[0][0] == 'f' and via is None)):
                    break
                if sc[0][0] == 'j':
                    via = cur
                    if landed and cur[0] == v and lo <= cur[1] <= hi:
                        slots.add(cur[1])
                landed = sc[0][0] == 'j'
                cur = (sc[0][1], sc[0][2])
            if via and cur[0] == v and lo <= cur[1] <= hi:
                slot.setdefault(cur[1], []).append((via[0], via[1], vec))
                entries.add(cur[1])
    entries |= slots
    # a block the source declares as the continuation of a routine (`; continues NAME  (VIEW:ADDR)` above its label)
    src = open(os.path.join(a.src, fname)).read().split('\n')
    lst = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'build', 'fw', 'd550.lst')
    if not os.path.exists(lst):
        sys.exit('build/fw/d550.lst missing: make check-fw')
    addr = dict(listing_lines(lst).get(fname, []))          # source line number (1-based) -> address
    label_line = {}
    for i, ln in enumerate(src):
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):', ln)
        if m:
            label_line[m.group(1)] = i
    cont = {}
    for lb, i in label_line.items():
        for h in header_of(src, i):
            m = RE_CONT.match(h)
            if m and m.group(2) == v and lo <= int(m.group(3), 16) <= hi:
                c = int(m.group(3), 16)
                j = next((k for k in range(i + 1, min(i + 40, len(src)) + 1) if k in addr), None)
                if c not in t.code[v] or j is None or addr[j] != c:
                    sys.exit(f'{fname}:{i + 1}: `; continues` names {v}:{c:04X}, but the label below it is not traced code at that address')
                cont[c] = (m.group(1), lb)
                entries.add(c)
    # a block the source gives a header of its own (`; NAME  (VIEW:ADDR)` above the label NAME) is a routine although
    # nothing calls it: the main loop, entered by a jump and never left; an init a call target jumps on to.
    # The jumps into it from outside are its call sites, and its header's Callers must name them.
    declared = set()
    for lb, i in label_line.items():
        for h in header_of(src, i):
            m = RE_HEAD.match(h)
            if m and m.group(1) == lb and m.group(2) == v and lo <= int(m.group(3), 16) <= hi:
                c = int(m.group(3), 16)
                if c in t.code[v] and c not in entries:
                    declared.add(c)
                    entries.add(c)
    entries = sorted(entries)
    mem = {e: t.members(v, e) for e in entries}
    owner = {ins: e[1] for ins, e in reach_owner(t, {v: entries}).items() if ins[0] == v and lo <= ins[1] <= hi}
    sites = {e: [] for e in entries}
    for cv in VIEWS:
        for pc in t.code[cv]:
            for k, tv, tg in t.succ[(cv, pc)]:
                if k == 'c' and tv == v and tg in sites:
                    sites[tg].append((cv, pc))
    for e in list(slot) + list(cont) + list(declared):    # entered by a jump: every jump from outside the block is a site
        for cv in VIEWS:
            for pc in t.code[cv]:
                if ('j', v, e) in t.succ[(cv, pc)] and owner.get((cv, pc)) != e and (cv, pc) not in sites[e]:
                    sites[e].append((cv, pc))
    bad = 0
    nruns = len(cov)
    exv = {k: n for k, n in ex.items()}
    inline = {}                                         # instruction address -> the comment on its line
    for i, ln in enumerate(src):
        if (i + 1) in addr and ln.startswith('\t') and ';' in ln and not re.match(r'^\td[bw]\s', ln):
            inline[addr[i + 1]] = ln.split(';', 1)[1]
    run_msgs = []
    # stack and time per entry from the coverage runs' .calls files (emulator --calls): the deepest stack
    # below the caller's SP without / with the interrupts served inside, the longest time without them, over all runs
    calls = {}
    for n in cov:
        pth = os.path.join(fwcov.OUT, n + '.calls')
        if os.path.exists(pth):
            for ln in open(pth):
                q = ln.split()
                if q and q[0] in 'CI' and len(q) == 11:
                    c = calls.setdefault((q[0], q[1]), [0, 0, 0, 0.0, 0.0])
                    c[0] += int(q[2]); c[1] = max(c[1], int(q[3])); c[2] = max(c[2], int(q[4]))
                    c[3] += float(q[9]) * int(q[2]); c[4] = max(c[4], float(q[10]))

    def measured(e):
        keys = [('C', fwtrace.va(v, e))] + [('I', fwtrace.va(sv_[0], sv_[1])) for sv_ in slot.get(e, [])]
        out = []
        for k in keys:
            if k in calls:
                c = calls[k]
                out.append('%s%d x, stack %d / %d, %.0f us (max %.0f)' % ('as interrupt: ' if k[0] == 'I' else '', c[0], c[1], c[2], c[3] / c[0], c[4]))
        return '; '.join(out)
    print(f'routines of {v}:{lo:04X}-{hi:04X} ({fname}); runs: {nruns} (build/fw-cov)')
    print('entry    name now                 bytes  executed  call sites                         entry executed in      header')
    for e in entries:
        gen = lab(v, e)
        now = names.get(gen, gen)
        if e in cont:                                   # counted with the routine it continues; no header of its own
            now = cont[e][1]
            own = sorted(ins[1] for ins, o in owner.items() if o == e)
            ok = cont[e][0] in label_line and any(
                (RE_HEAD.match(h) or [None, None])[1] == cont[e][0] for h in header_of(src, label_line[cont[e][0]]))
            text = '\n'.join(header_of(src, label_line[now]))
            nosite = [fwtrace.va(*c) for c in sorted(sites[e]) if fwtrace.va(*c) not in text]
            why = '' if ok and not nosite else ('the routine it continues has no header' if not ok else
                                                'jumps into it not named above it: ' + ' '.join(nosite))
            bad += bool(why)
            print('%-8s %-24s %5d  %8d  %-34s %-22s %s%s' % (
                fwtrace.va(v, e), now, sum(t.code[v][x] for x in own), sum(t.code[v][x] for x in own if (v, x) in ex),
                ' '.join(fwtrace.va(*c) for c in sorted(sites[e])) or '-', '', 'continues ' + cont[e][0], ' (%s)' % why if why else ''))
            gaps = [x for x in own if (v, x) not in ex]
            if gaps:
                print('           in no run [F only]: ' + ' '.join('%04X' % x for x in gaps))
            continue
        own = sorted(ins[1] for ins, o in owner.items() if o == e)
        size = sum(t.code[v][x] for x in own)
        exe = sum(t.code[v][x] for x in own if (v, x) in ex)
        if e in slots:                                  # a slot: listed, no header asked for
            print('%-8s %-24s %5d  %8d  %-34s %-22s %s' % (fwtrace.va(v, e), now, size, exe, 'a slot of the vector table', '', 'slot'))
            continue
        vec = sorted(k for k in t.labels[v][e] if k.startswith('VEC'))
        who = [fwtrace.va(*c) for c in sorted(sites[e])] + ['vector ' + k[3:].strip(' :') if len(k) > 3 else 'vector' for k in vec]
        who += ['(slot of vector %s)' % ' '.join(k[3:] for k in sv[2]) for sv in slot.get(e, [])]
        rr = ex.get((v, e), set())
        runs = 'all' if len(rr) == nruns else 'none' if not rr else ' '.join(n for n in cov if n in rr)
        head, why = 'no', ''
        if now in label_line:
            hd = header_of(src, label_line[now])
            m = next((RE_HEAD.match(h) for h in hd if RE_HEAD.match(h)), None)
            if m and m.group(1) == now and m.group(2) == v and int(m.group(3), 16) == e:
                miss = [f for f in HEADER_FIELDS if not any(re.match(r'^;\s+%s\b' % f, h) for h in hd)]
                text = '\n'.join(hd)
                nosite = [fwtrace.va(*c) for c in sorted(sites[e]) if fwtrace.va(*c) not in text]
                if miss:
                    why = 'fields missing: ' + ', '.join(miss)
                elif nosite:
                    why = 'call sites not in the header: ' + ' '.join(nosite)
                else:
                    head = 'yes'
            elif hd:
                why = 'a comment, but no header line `; NAME  (%s:%04X)`' % (v, e)
        else:
            why = f'label {now} not found in {fname}'
        if head != 'yes':
            bad += 1
        else:
            conts = [c for c in cont if cont[c][0] == now]
            insns = set(own) | {ins[1] for ins, o in owner.items() if o in conts}
            run_msgs += check_runs(now, v, e, insns, exv, cov, hd,
                                   ['\n'.join(h[1:] for h in header_of(src, label_line[cont[c][1]])) for c in conts], inline)
        print('%-8s %-24s %5d  %8d  %-34s %-22s %s%s' % (fwtrace.va(v, e), now + ('' if now == gen else ' (was %s)' % gen), size, exe,
                                                    ' '.join(who) or '-', runs, head, ' (%s)' % why if why else ''))
        if measured(e):
            print('           ' + measured(e))
        gaps = [x for x in own if (v, x) not in ex]
        if gaps:
            runs_ = []
            for x in gaps:                              # runs of consecutive unexecuted instructions
                if runs_ and runs_[-1][1] == x:
                    runs_[-1][1] = x + t.code[v][x]
                else:
                    runs_.append([x, x + t.code[v][x]])
            print('           in no run [F only]: ' + ' '.join('%04X-%04X' % (p, q - 1) for p, q in runs_))
    # traced instructions of the range in no routine of the list
    stray = sorted(x for x in t.code[v] if lo <= x <= hi and (v, x) not in owner)
    # a range of sessions.map can begin inside a routine whose entry
    # lies in front of it (L:4C00-51F8: midi_status, entry L:4BE8 in the range in front): those instructions are that
    # routine's, by the same rule (reach_owner), and are named as its tail instead of "in no routine"
    if stray:
        before = [x for x in t.code[v] if x < lo and
                  (t.labels[v][x] & {'SUB', 'JTAB'} or any(k.startswith('VEC') for k in t.labels[v][x]))]
        if before:
            pe = max(before)
            own = reach_owner(t, {v: sorted(set(entries) | {pe})})
            tail = [x for x in stray if own.get((v, x)) == (v, pe)]
            if tail:
                print('instructions of the routine at %s:%04X (in front of the range) that run on into it: %s'
                      % (v, pe, ' '.join('%04X' % x for x in tail)))
                stray = [x for x in stray if x not in tail]
    if stray:
        bad += 1
        print('instructions in no routine of the list: ' + ' '.join('%04X' % x for x in stray))
    else:
        print('every traced instruction of the range lies in a routine of the list')
    # the source's own view of the range: instructions the trace does not have, and the data blocks
    unreached, inside, label, comment, blocks, whole = [], False, None, None, [], ''
    for i, ln in enumerate(src):
        if ln.startswith('; unreached:'):
            inside = True
        elif ln.startswith('; end unreached'):
            inside = False
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):', ln)
        if m:
            label, comment, whole = m.group(1), None, ''
        elif ln.startswith(END_MARKS):
            comment, whole = None, ''       # the end mark of the block in front explains nothing of what follows it
        elif ln.startswith(';'):
            if comment is None or (i and not src[i - 1].startswith(';')):
                comment, whole = ln, ''
            whole += ln
        body = ln.split(';')[0]
        if not (body.startswith('\t') and body.strip()) or (i + 1) not in addr or not (lo <= addr[i + 1] <= hi):
            continue
        ad = addr[i + 1]
        mn = body.split()[0].lower()
        if mn in ('db', 'dw'):
            if blocks and blocks[-1][3] == i - 1 and blocks[-1][1] == label:
                blocks[-1][3] = i
            else:
                blocks.append([ad, label, comment, i, 'not yet read' in whole or comment is None])
        elif ad not in t.code[v]:
            unreached.append((ad, i + 1, inside))
    out = [x for x in unreached if not x[2]]
    if unreached:
        print(f'instructions in the source that the trace does not reach: {len(unreached)} '
              f'({unreached[0][0]:04X} ... {unreached[-1][0]:04X}); outside an `; unreached:` block: {len(out)}')
    if out:
        bad += 1
        for ad, n, _ in out[:8]:
            print(f'    {fname}:{n} at {ad:04X}')
    open_ = 0
    print('data blocks of the range (address, label, first comment line)')
    for ad, lb, cm, _, nyr in blocks:
        open_ += nyr
        print('  %04X  %-10s %s%s' % (ad, lb or '-', (cm or '; (no comment)')[:110], '   <-- open' if nyr else ''))
    # bytes of the range by class, from the listing: a statement's length is the distance to the next statement
    stm = sorted((addr[i + 1], i) for i, ln in enumerate(src)
                 if ln.split(';')[0].startswith('\t') and ln.split(';')[0].strip() and (i + 1) in addr and lo <= addr[i + 1] <= hi)
    nyr_line = {}
    for ad, lb, cm, last, nyr in blocks:
        nyr_line[last] = nyr
    cls, cur = {}, None
    for k, (ad, i) in enumerate(stm):
        n = (stm[k + 1][0] if k + 1 < len(stm) else hi + 1) - ad
        mn = src[i].split(';')[0].split()[0].lower()
        if mn in ('db', 'dw'):
            blk = next(b for b in blocks if b[0] <= ad and i <= b[3])
            c = 'tables still "not yet read"' if blk[4] else 'tables and data explained'
        else:
            c = 'instructions in routines' if ad in t.code[v] else 'instructions nothing reaches'
        cls[c] = cls.get(c, 0) + n
    print('bytes of the range by class: ' + '; '.join('%s %d' % kv for kv in sorted(cls.items())) + '; total %d' % sum(cls.values()))
    marks = {}
    for i, ln in enumerate(src):                        # evidence marks in the comments of the range's lines
        if ';' in ln:
            j = next((k for k in range(i + 1, min(i + 400, len(src)) + 1) if k in addr), None)
            if j is not None and lo <= addr[j] <= hi:
                for mk in re.findall(r'\[([FEDSMO])\b[^\]]*\]', ln.split(';', 1)[1]):
                    marks[mk] = marks.get(mk, 0) + 1
    print('evidence marks in the comments of the range: ' + ', '.join('[%s] %d' % (k, marks[k]) for k in 'FEDSMO' if k in marks))
    # the two checks of the comments
    n_addr, addr_msgs = check_addresses(source_view(a.src), fname, lo, hi)
    for msg in addr_msgs + run_msgs:
        print('  ' + msg)
    print(f'addresses in the comments of the range: {n_addr} checked against the listing, {len(addr_msgs)} wrong; '
          f'statements about runs (Runs fields, "in no run", "in ... only", [E: run ...]) against the coverage: '
          f'{len(run_msgs)} wrong')
    print(f'{len(entries) - len(slots)} routines' + (f' and {len(slots)} slots' if slots else '') + f'; without a complete header or otherwise failing: {bad}; '
          f'data blocks still "not yet read": {open_}')
    sys.exit(1 if bad or addr_msgs or run_msgs else 0)


# ---- the interface between mask ROM and EPROM: from the source and the trace, against the document ----
MASK_FILE, EPROM_FILES = 'irom.asm', ('main.asm', 'bank4.asm', 'bank6.asm')
RE_ID = re.compile(r'(?<![A-Za-z0-9_$])([A-Za-z_][A-Za-z0-9_]*)((?:[+-](?:0[0-9A-Fa-f]*[Hh]|[0-9]+))*)')
BRANCHES = {'br', 'bc', 'bnc', 'bz', 'bnz', 'be', 'bne', 'bl', 'bnl', 'bv', 'bnv', 'bpe', 'bpo', 'bn', 'bp', 'bgt', 'bge',
            'blt', 'ble', 'bh', 'bnh', 'bt', 'bf', 'btclr', 'bfset', 'dbnz'}
READS = {'cmp', 'cmpw', 'bt', 'bf', 'push', 'mulu', 'muluw', 'divuw', 'divux', 'call', 'br'}      # the first operand is only read
WRITES = {'mov', 'movw', 'set1', 'clr1', 'pop'}                                                # ... only written
IF_TABLES = ('eprom-names-mask', 'mask-names-eprom', 'cells', 'reach', 'sfr', 'bank', 'intc')
IF_HEAD = {
    'eprom-names-mask': ('Mask ROM address', 'As', 'Sites in the EPROM', 'Named only by code nothing reaches', 'What an EPROM change must respect'),
    'mask-names-eprom': ('EPROM address', 'As', 'Sites in the mask ROM', 'What an EPROM change must respect'),
    'cells': ('Cell', 'Address', 'Mask ROM', 'EPROM', 'What it is; what an EPROM change must respect'),
    'reach': ('Indexed operand', 'Sites', 'Nearest cell of the other side beyond it', 'Index from the code in front (tracer)',
              'Index range at the sites; does it reach'),
    'sfr': ('Register', 'Mask ROM', 'EPROM', 'What an EPROM change must respect'),
    'bank': ('Instruction', 'Mask ROM', 'EPROM', 'What an EPROM change must respect'),
    'intc': ('Site', 'Instruction', 'What it sets'),
}


def num(tok):
    tok = tok.lower()
    return int(tok[:-1], 16) if tok.endswith('h') else int(tok)


def offsets(text):
    return sum(num(m.group(2)) * (1 if m.group(1) == '+' else -1) for m in re.finditer(r'([+-])(0[0-9A-Fa-f]*[Hh]|[0-9]+)', text))


def source_view(src_dir):
    """The hand-kept source as statements with their addresses, from the listing of make check-fw:
    {file: (view, [(address, mnemonic, operands, inside an `; unreached:` block, line number)], {label: address})}."""
    lst = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'build', 'fw', 'd550.lst')
    if not os.path.exists(lst):
        sys.exit('build/fw/d550.lst missing: make check-fw')
    rows = listing_lines(lst)
    out = {}
    for name, v, lo, hi, _ in FILES:
        addr = dict(rows.get(name, []))
        st, labels, pending, inside = [], {}, [], False
        for i, ln in enumerate(open(os.path.join(src_dir, name)).read().split('\n')):
            if ln.startswith('; unreached:'):
                inside = True
            elif ln.startswith('; end unreached'):
                inside = False
            m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):', ln)
            if m:
                pending.append(m.group(1))
            body = ln if re.match(r'^\tdb\s', ln) else ln.split(';')[0]
            if body.startswith('\t') and body.strip() and (i + 1) in addr:
                parts = body.split(None, 1)
                for lb in pending:
                    labels[lb] = addr[i + 1]
                pending = []
                st.append((addr[i + 1], parts[0].lower(), parts[1].strip() if len(parts) > 1 else '', inside, i + 1))
        out[name] = (v, st, labels)
    out['.src'] = src_dir
    return out


def inc_symbols(src_dir, alias=None):
    """d550.inc: {name: value} (hex and decimal numbers, sums and differences of products of them and of symbols). alias (a dict, filled if given): a symbol
    defined as another symbol plus or minus a plain number (`W_CCFF equ voice_busy-1`: the base of an index that
    starts at 1) -> that symbol; one defined with a named offset (`tmp_upper_common+CP_STRUCTURE`) is a cell of its own."""
    val, todo = {}, []
    for ln in open(os.path.join(src_dir, 'd550.inc')):
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)\s+equ\s+([^;]+)', ln)
        if m:
            todo.append((m.group(1), m.group(2).strip()))
    def term(tx):
        # a product of numbers and symbols (`rev_word2+2*10h` is rev_word2 + 20H, as the assembler reads it, not
        # rev_word2 + 2 + 10H)
        v = 1
        for tk in tx.split('*'):
            tk = tk.strip()
            v *= num(tk) if re.match(r'^[0-9]', tk) else val[tk]
        return v
    for name, ex in todo:
        # anything this reader does not evaluate is an error, not a wrong value: the assembler would take it
        if not re.fullmatch(r'\s*[A-Za-z0-9_]+(\s*[-+*]\s*[A-Za-z0-9_]+)*\s*', ex):
            sys.exit('d550.inc: %s equ %s: an expression fwsrc.py does not evaluate (it knows sums and differences '
                     'of products of numbers and symbols); write it so, or teach inc_symbols' % (name, ex))
    for _ in range(4):
        for name, ex in todo:
            try:
                val[name] = sum((1 if sg != '-' else -1) * term(tx)
                                for sg, tx in re.findall(r'([+-]?)\s*([A-Za-z0-9_]+(?:\s*\*\s*[A-Za-z0-9_]+)*)', ex))
            except KeyError:
                pass
            # a symbol plus or minus plain numbers, which may be products of numbers (`rev_word2+2*10h+1`)
            m = re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*)(\s*[-+*]\s*([0-9][0-9A-Fa-f]*[Hh]|[0-9]+))+', ex)
            if m and alias is not None:
                alias[name] = m.group(1)
    return val


def sfr_names():
    import cpuroot
    inc = cpuroot.cpu('asm', 'asl-current', 'include', 'reg78310.inc')
    out = {}
    for ln in open(inc):
        m = re.match(r'^([A-Z][A-Z0-9]*)\s+equ\s+0(ff[0-9a-f]{2})h', ln)
        if m:
            out[m.group(1)] = int(m.group(2), 16)
        m = re.match(r'^([A-Z][A-Z0-9]*)\s+bit\s+PSW', ln)
        if m:
            out[m.group(1)] = 0xfffe                         # a flag of the PSW (UF)
    out.update(PSWL=0xfffe, PSWH=0xffff)                    # built into the assembler
    return out


def access(mn, ops, start):
    """How a statement uses the operand that begins at `start` of its operand text: R, W, RW, or A (its address is
    taken: `#sym`; what is done through the pointer is not seen here)."""
    if start and ops[start - 1] == '#':
        return 'A'
    depth, first = 0, True
    for ch in ops[:start]:
        depth += ch == '[' or -(ch == ']')
        if ch == ',' and depth == 0:
            first = False
    if mn == 'mov1':
        return 'W' if first else 'R'
    if not first or mn in READS or mn in ('and1', 'or1', 'xor1'):
        return 'R'
    return 'W' if mn in WRITES else 'RW'


def side_of(v, a):
    return 'mask' if v == 'L' and a < 0x2000 else None if v == 'E' else 'EPROM'


def sites_text(sites, limit=8, dead=()):
    """dead: sites in code that nothing reaches (between `; unreached:` marks), marked with a star."""
    sites = sorted(set(sites))
    return ', '.join(fwtrace.va(*x) + ('*' if x in dead else '') for x in sites[:limit]) + (
        ' and %d more' % (len(sites) - limit) if len(sites) > limit else '')


def interface_tables(s, a):
    """The tables of the interface, each row a tuple of the tool's columns (the hand-written last column is not here),
    and the list of differences between the source's references and the trace's (must be empty)."""
    t = s.t
    sv = source_view(a.src)
    files = {'mask': (MASK_FILE,), 'EPROM': EPROM_FILES}
    labels = {sd: {lb: (sv[f][0], ad) for f in fs for lb, ad in sv[f][2].items()} for sd, fs in files.items()}
    alias = {}
    cells = {n: x for n, x in inc_symbols(a.src, alias).items() if 0xc000 <= x < 0xff00}
    sfrs = sfr_names()
    errors = []
    # 1. ROM addresses one side names in the other: by symbol from the source, by number from the trace; both must agree
    refs = {'mask': {}, 'EPROM': {}}        # naming side -> (target label text, view, address) -> [(kind, site, unreached)]
    seen = {'mask': set(), 'EPROM': set()}  # (site, target address) of statements the trace reaches
    for sd, other in (('EPROM', 'mask'), ('mask', 'EPROM')):
        for f in files[sd]:
            v, st, _ = sv[f]
            for ad, mn, ops, unreached, line in st:
                if mn == 'db':
                    continue
                toks = list(RE_ID.finditer(ops))
                for k, m in enumerate(toks):
                    if m.group(1) not in labels[other]:
                        continue
                    tv, ta = labels[other][m.group(1)]
                    ta += offsets(m.group(2))
                    kind = ('call' if mn == 'call' else 'jump' if mn in BRANCHES and k == len(toks) - 1 else
                            'table word' if mn == 'dw' else 'address (immediate)' if m.start() and ops[m.start() - 1] == '#'
                            else 'data read')
                    site = (v, ad + 2 * (ops[:m.start()].count(',')) if mn == 'dw' else ad)
                    refs[sd].setdefault((m.group(1) + m.group(2), tv, ta), []).append((kind, site, unreached))
                    if not unreached:
                        seen[sd].add((site, ta))
    traced = {'mask': set(), 'EPROM': set()}
    rom = {'mask': lambda x: 0x80 <= x < 0x2000, 'EPROM': lambda x: 0x2000 <= x < 0xc000}
    for v in VIEWS:
        for pc in t.code[v]:
            sd = side_of(v, pc)
            if sd is None:
                continue
            other = 'mask' if sd == 'EPROM' else 'EPROM'
            for k, tv, tg in t.succ[(v, pc)]:
                if k in ('c', 'j') and side_of(tv, tg) == other:
                    traced[sd].add(((v, pc), tg))
            txt = t.tab[v][pc][2]
            mnem = txt.split()[0]
            if mnem not in ('CALL', 'BR'):
                for m in re.finditer(r'(?<![#$\w])!?0?([0-9A-F]{4})H', txt[len(mnem):]):
                    if rom[other](int(m.group(1), 16)):
                        traced[sd].add(((v, pc), int(m.group(1), 16)))
            if (v, pc) in t.addr and rom[other](t.addr[(v, pc)][0]):
                traced[sd].add(((v, pc), t.addr[(v, pc)][0]))
    for w in range(0, 0x40, 2):                             # the vector table's words
        if rom['EPROM'](t.vword('L', w)):
            traced['mask'].add((('L', w), t.vword('L', w)))
    for sd in ('EPROM', 'mask'):
        for site, ta in sorted(traced[sd] - seen[sd]):
            errors.append(f'the trace has {fwtrace.va(*site)} naming {ta:04X}; the source has no symbol of the other ROM there')
        for site, ta in sorted(seen[sd] - traced[sd]):
            errors.append(f'the source has {fwtrace.va(*site)} naming {ta:04X} by a label; the trace has no such reference')
    tabs = {}
    for sd, key in (('EPROM', 'eprom-names-mask'), ('mask', 'mask-names-eprom')):
        rows = []
        for (name, tv, ta), us in sorted(refs[sd].items(), key=lambda kv: (kv[0][2], kv[0][0])):
            kinds = ', '.join(sorted({k for k, _, _ in us}))
            live = sites_text([x for _, x, u in us if not u])
            dead = sites_text([x for _, x, u in us if u])
            row = ('`%s` (%s)' % (name, fwtrace.va(tv, ta)), kinds, live or '-')
            rows.append(row + ((dead or '-',) if sd == 'EPROM' else ()))
            if sd == 'mask' and dead:
                errors.append(f'mask ROM code that nothing reaches names {name}: not in a table column')
        tabs[key] = rows
    # 2. RAM cells and SFRs by side
    use = {}                                                # symbol -> side -> class -> [sites]
    sel, intc, via, dead, indexed = {}, [], {}, set(), {}
    for sd, fs in files.items():
        for f in fs:
            v, st, _ = sv[f]
            for ad, mn, ops, unreached, line in st:
                if mn in ('db', 'dw'):
                    continue
                if mn in ('sel', 'di', 'ei', 'reti'):
                    sel.setdefault((mn + ' ' + ops).strip().replace('sel ', 'sel '), {}).setdefault(sd, []).append((v, ad))
                for m in RE_ID.finditer(ops):
                    n = m.group(1)
                    if n in cells or n in sfrs:
                        cls = access(mn, ops, m.start())
                        if n in alias and alias[n] in cells:            # `W_CCFF[B]` is voice_busy with an index from 1
                            via.setdefault((alias[n], sd), set()).add(n)
                            n = alias[n]
                        use.setdefault(n, {}).setdefault(sd, {}).setdefault(cls, []).append((v, ad))
                        if unreached:
                            dead.add((v, ad))
                        if ops[m.end():m.end() + 1] == '[' and n in cells:
                            indexed.setdefault((n, sd), []).append((v, ad))
                        if n in sfrs and re.search(r'IC\d*$', n) and cls != 'R':
                            intc.append(((v, ad), '%s %s' % (mn, ops)))

    def how(d, n=None, sd=None):
        txt = '; '.join('%s: %s' % (c, sites_text(d[c], 4, dead)) for c in ('W', 'RW', 'R', 'A') if c in d) or '-'
        return txt + (' (as %s)' % ', '.join('`%s`' % x for x in sorted(via[(n, sd)])) if (n, sd) in via else '')
    tabs['cells'] = [('`%s`' % n, '%04X' % cells[n], how(u['mask'], n, 'mask'), how(u['EPROM'], n, 'EPROM'))
                     for n, u in sorted(use.items(), key=lambda kv: (cells.get(kv[0], 0), kv[0])) if n in cells and len(u) == 2]
    # an indexed operand reaches up to 255 bytes beyond its symbol: the nearest cell there that only the other side names
    only = {sd: sorted((cells[n], n) for n, u in use.items() if n in cells and set(u) == {sd}) for sd in files}
    rows = []
    for (n, sd), sites in sorted(indexed.items(), key=lambda kv: (cells[kv[0][0]], kv[0][1])):
        other = 'mask' if sd == 'EPROM' else 'EPROM'
        base = min([cells[n]] + [cells[x] for x in via.get((n, sd), ())])
        near = next(((x, c) for x, c in only[other] if base < x <= base + 255), None)
        if near:
            # what the tracer reads of the index register in front of each site (fwtrace.index_range): a
            # constant, a loop counter, a compared cell; else the reason why it says nothing
            how_ = {}
            for x in sorted(set(sites)):
                ir = t.index_range(*x) if x[1] in t.code[x[0]] else (None, None, 'code nothing reaches')
                how_.setdefault(ir[2] if ir[0] is not None else 'not bounded: ' + ir[2], []).append(x)
            idx = '; '.join((fwtrace.va(*xs[0]) + (' and %d more' % (len(xs) - 1) if len(xs) > 1 else '') + ': ' if len(how_) > 1 else '') + k
                            for k, xs in sorted(how_.items(), key=lambda kv: kv[1]))
            rows.append(('`%s`[index], %s' % (n, 'mask ROM' if sd == 'mask' else 'EPROM'), sites_text(sites, 6, dead),
                         '`%s` (%s alone), %d bytes on' % (near[1], 'mask ROM' if other == 'mask' else 'EPROM', near[0] - cells[n]),
                         idx))
    tabs['reach'] = rows
    tabs['sfr'] = [('`%s`' % n, how(u['mask']), how(u.get('EPROM', {})))
                   for n, u in sorted(use.items(), key=lambda kv: (sfrs.get(kv[0], 0), kv[0])) if n in sfrs and 'mask' in u]
    tabs['bank'] = [('`%s`' % k, sites_text(d.get('mask', []), 4) or '-', sites_text(d.get('EPROM', []), 4) or '-')
                    for k, d in sorted(sel.items())]
    tabs['intc'] = [(fwtrace.va(*x), '`%s`' % txt) for x, txt in sorted(intc)]
    own = sorted((cells[n], n) for n, u in use.items() if n in cells and set(u) == {'mask'})
    return tabs, own, errors


def doc_tables(path):
    """The interface tables of the document: {name: [cells of each row]}, and the block of the mask ROM's own cells."""
    out, cur, own = {}, None, None
    for ln in open(path).read().split('\n'):
        m = re.match(r'^<!-- fw-interface:([a-z-]+) (begin|end)', ln)
        if m:
            cur = m.group(1) if m.group(2) == 'begin' else None
            if cur:
                out[cur] = []
            continue
        if cur and ln.startswith('|') and not re.match(r'^\|[-| ]+\|$', ln):
            out[cur].append([c.strip() for c in ln.strip().strip('|').split('|')])
        elif cur == 'mask-cells' and ln.strip() and not ln.startswith('```'):
            out[cur].append(ln.strip())
    return out


def own_lines(own):
    return ['%04X  %s' % x for x in own]


def interface(s, a):
    """interface [--check DOC | --update DOC]: what mask ROM and EPROM name of each other (ROM addresses, RAM cells,
    SFRs, register banks, interrupt control registers), from the hand-kept source, with the ROM addresses checked
    against the trace. Without an option the tables are printed. --check: the tables of DOC (between the lines
    `<!-- fw-interface:NAME begin -->` and `... end -->`) must have the same rows in the tool's columns, and a
    hand-written last column that is not empty; any difference is an error (exit status 1). --update rewrites the
    tool's columns in DOC and keeps the last column of every row whose first column is still there."""
    tabs, own, errors = interface_tables(s, a)
    doc = doc_tables(a.check or a.update) if (a.check or a.update) else {}
    if a.update:
        text, out, skip = open(a.update).read().split('\n'), [], None
        for ln in text:
            m = re.match(r'^<!-- fw-interface:([a-z-]+) (begin|end)', ln)
            if m and m.group(2) == 'begin':
                skip = m.group(1)
                out.append(ln)
                if skip == 'mask-cells':
                    out += ['```'] + own_lines(own) + ['```']
                else:
                    # a table that gained a tool column since the document was written keeps its hand column
                    # the document's row may still carry a name the symbol had before
                    # a rename; its key is read with every quoted symbol taken to its present name (names.map)
                    was = former_names(a.src)
                    now = lambda key: re.sub(r'`([A-Za-z_][A-Za-z0-9_]*)', lambda q: '`' + was.get(q.group(1), q.group(1)), key)
                    notes = {now(r[0]): r[-1] for r in doc.get(skip, []) if len(r) in (len(IF_HEAD[skip]), len(IF_HEAD[skip]) - 1)}
                    out.append('| ' + ' | '.join(IF_HEAD[skip]) + ' |')
                    out.append('|' + '---|' * len(IF_HEAD[skip]))
                    out += ['| ' + ' | '.join(r + (notes.get(r[0], ''),)) + ' |' for r in tabs[skip]]
                continue
            if m:
                skip = None
            if skip is None:
                out.append(ln)
        open(a.update, 'w').write('\n'.join(out))
        print(f'{a.update}: the tool\'s columns of {len(tabs)} tables and the list of the mask ROM\'s own cells rewritten')
    elif a.check:
        for key in IF_TABLES:
            if key not in doc:
                errors.append(f'{a.check}: no table fw-interface:{key}')
                continue
            rows = [r for r in doc[key] if r != list(IF_HEAD[key])]
            have = {r[0]: r for r in rows}
            for r in tabs[key]:
                if r[0] not in have:
                    errors.append(f'{key}: the document has no row {r[0]}')
                elif tuple(have[r[0]][:len(r)]) != r:
                    errors.append(f'{key}: row {r[0]} differs: tool {" | ".join(r[1:])} / document {" | ".join(have[r[0]][1:len(r)])}')
                elif len(have[r[0]]) != len(r) + 1 or not have[r[0]][-1]:
                    errors.append(f'{key}: row {r[0]} has no hand-written last column')
            for k in have:
                if k not in {r[0] for r in tabs[key]}:
                    errors.append(f'{key}: the document has the row {k}, the tool does not')
        if doc.get('mask-cells') != own_lines(own):
            errors.append('mask-cells: the list of the cells only the mask ROM names differs from the tool\'s')
    else:
        for key in IF_TABLES:
            print(f'\n{key}\n| ' + ' | '.join(IF_HEAD[key]) + ' |')
            for r in tabs[key]:
                print('| ' + ' | '.join(r) + ' | |')
        print('\ncells only the mask ROM names\n' + '\n'.join(own_lines(own)))
    for e in errors:
        print('interface: ' + e)
    print('interface: ' + ', '.join('%s %d rows' % (k, len(tabs[k])) for k in IF_TABLES) + f', {len(own)} cells of the mask ROM alone; '
          + ('source and trace agree' + (', the document has the same rows' if a.check else '') if not errors else f'{len(errors)} differences'))
    sys.exit(1 if errors else 0)


# ---- names in the documents: a renamed symbol must not live on in a living document or in a comment ----
RE_SYM = re.compile(r'(?<![A-Za-z0-9_:])((?:L|E|B4|B6)_[0-9A-F]{4}|(?:IR|W|T0|T1|C2|C3|WR|LA32|CHO|REV|LCD|KEY|GA)_[0-9A-F]{4}|RB[0-7]_[A-Z0-9]+)(?![A-Za-z0-9_])')


def check_names(a):
    """names [DOC ...]: (1) every name of names.map is defined in the source and its generated name is gone from it;
    (2) every generated-form symbol (L_xxxx, W_xxxx ...) that a comment of the source or one of the documents quotes is
    defined in the source. A document names a renamed thing by its new name or by its address (L:045E), never by the
    old label. Exit status 1 otherwise."""
    files = sorted(f for f in os.listdir(a.src) if f.endswith(('.asm', '.inc', '.cfg')))
    text = {f: open(os.path.join(a.src, f)).read() for f in files}
    defined = set()
    for f, tx in text.items():
        for ln in tx.split('\n'):
            m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)(:|\s+equ\b)', ln)
            if m:
                defined.add(m.group(1).upper())
    names = name_map(a.src)
    bad = []
    for old, new in sorted(names.items()):
        if new.upper() not in defined:
            bad.append(f'names.map: {new} (was {old}) is not defined in {a.src}')
        if old.upper() in defined:
            bad.append(f'names.map: {old} is still defined in {a.src} although renamed to {new}')
    where = [(os.path.join(a.src, f), tx) for f, tx in text.items()] + [(d, open(d).read()) for d in ([a.fw2] if a.fw2 else []) + a.names]
    n = 0
    for path, tx in where:
        for k, ln in enumerate(tx.split('\n'), 1):
            for sym in RE_SYM.findall(ln):
                n += 1
                if sym.upper() not in defined:
                    hint = f' (renamed to {names[sym]})' if sym in names else ''
                    bad.append(f'{os.path.relpath(path)}:{k}: {sym} is not a symbol of the source{hint}')
    for b in bad[:60]:
        print(b)
    print(f'check-fw-names: {len(names)} names given by hand; {n} quoted symbols in {len(where)} files; ' + ('all defined' if not bad else f'{len(bad)} stale'))
    sys.exit(1 if bad else 0)


def lengths(listing, linemap):
    """Lines of the listing whose length differs from the original's: (file, line, address, kind, length, text, length got)."""
    where = json.load(open(linemap))
    rows, cur = {}, None
    for ln in open(listing, encoding='latin-1'):
        m = re.match(r'^\s*\d+/\s*[0-9A-F]+ :\s+include\s+"([^"]+)"', ln)
        if m:
            cur = rows.setdefault(m.group(1), [])
            continue
        m = re.match(r'^\(1\)\s*(\d+)/\s*([0-9A-F]+) :', ln)
        if m and cur is not None:
            cur.append((int(m.group(1)), int(m.group(2), 16)))
    out = []
    for name, w in where.items():
        r = rows.get(name, [])
        for (n, addr), (n2, addr2) in zip(r, r[1:]):
            if str(n) in w:
                pc, kind, size, txt = w[str(n)]
                if addr2 - addr != size:
                    out.append((name, n, pc, kind, size, txt, addr2 - addr))
    return out


def compare(a):
    """--compare: the assembled images against the originals; differences by source item."""
    eprom = open(a.fw, 'rb').read()
    irom = open(a.irom, 'rb').read()
    built = open(a.compare[0], 'rb').read()
    birom = open(a.compare[1], 'rb').read()
    if len(built) != 0x10000 or len(birom) != 0x2000:
        sys.exit(f'image sizes: {len(built):#x} (want 0x10000), {len(birom):#x} (want 0x2000)')
    de = [i for i in range(0x10000) if built[i] != eprom[i]]
    di = [i for i in range(0x2000) if birom[i] != irom[i]]
    d = os.path.dirname(a.compare[0])
    shifts = lengths(os.path.join(d, 'd550.lst'), os.path.join(d, 'lines.json')) if de or di else []
    if shifts:
        seen = {}
        for name, ln, pc, kind, n, txt, got in shifts:
            shape = re.sub(r'\b0[0-9a-fA-F]+[hH]\b|[A-Z][A-Z0-9]*_[0-9A-Z]{2,4}', 'N', txt) if kind == 'code' else kind
            seen.setdefault(shape, []).append((name, ln, pc, txt, n, got))
        print('lines the assembler gives another length:')
        for shape, l in sorted(seen.items(), key=lambda x: -len(x[1])):
            name, ln, pc, txt, n, got = l[0]
            print(f'  {len(l):5d} x  {shape:<28} e.g. {name}:{ln} at {pc:04X}: {txt:<28} original {n} bytes, assembled {got}')
    elif de or di:
        s = make(a)
        t = s.t
        seen = {}
        for name, v, lo, hi, _ in FILES:
            off = VIEWS[v][0] - VIEWS[v][1]
            want, got = (irom, birom) if name == 'irom.asm' else (eprom, built)
            for pc, kind, n, _info in s.items[name]:
                if any(got[pc + off + i] != want[pc + off + i] for i in range(n)):
                    txt = ' '.join(t.tab[v][pc][2].split()) if kind == 'code' else kind
                    shape = re.sub(r'[0-9A-F]+H', 'N', txt)
                    seen.setdefault(shape, []).append((v, pc, txt, want[pc + off:pc + off + n].hex(), got[pc + off:pc + off + n].hex(),
                                                       s.insn(v, pc)[1] if kind == 'code' else ''))
        for shape, l in sorted(seen.items(), key=lambda x: -len(x[1])):
            v, pc, txt, want, got, src = l[0]
            print(f'  {len(l):5d} x  {shape:<28} e.g. {v}:{pc:04X} {txt:<28} ({src}) original {want}, assembled {got}')
    print(f'mask ROM 0000-1FFF: {len(di)} bytes differ; EPROM 2000-FFFF: {sum(1 for i in de if i >= 0x2000)} bytes differ; '
          f'EPROM 0000-1FFF: {sum(1 for i in de if i < 0x2000)} bytes differ')
    sys.exit(1 if de or di else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('fw', help='EPROM image, 64 KiB, or a command: "stats" / "callgraph" followed by the image; '
                    '"fragment VIEW:LO-HI" and "rename OLD NEW" (see the head of this file)')
    ap.add_argument('fw2', nargs='?', help=argparse.SUPPRESS)
    ap.add_argument('names', nargs='*', help=argparse.SUPPRESS)
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
    ap.add_argument('--irom', default=os.path.join(root, 'roms', 'firmware', 'upd78312-irom.bin'), help='mask ROM image, 8 KiB')
    ap.add_argument('--eprom', default=os.path.join(root, 'roms', 'firmware', 'D550-V1.02.bin'), help='fragment: the EPROM image')
    ap.add_argument('--src', default=FROZEN, help='rename / fragment: the hand-kept source (default fw/d550)')
    ap.add_argument('--text', action='append', default=[], metavar='VIEW:ADDR:LEN', help='fragment: these bytes are a text')
    ap.add_argument('--table', action='append', default=[], metavar='VIEW:ADDR:WORDS', help='fragment: these words are addresses')
    ap.add_argument('-o', '--out', default='build/fw-src')
    ap.add_argument('--entries', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'fw', 'cov', 'd550-v102.entries'),
                    help='entries and transfers seen in the emulator (fwcov.py entries); default fw/cov/d550-v102.entries')
    ap.add_argument('--sigs', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'fw', 'd550-v102.sig'),
                    help='print primitives of this firmware; default fw/d550-v102.sig')
    ap.add_argument('--entry', action='append', default=[], help='extra entry point for the tracer, VIEW:HEXADDR')
    ap.add_argument('--check', metavar='DOC', help='interface: compare the tables of this document with the tool\'s')
    ap.add_argument('--update', metavar='DOC', help='interface: rewrite the tool\'s columns of the tables in this document')
    ap.add_argument('--cut', help='callgraph: ranges to summarise instead of 512-byte blocks, e.g. 2000-27FF,B4:AA00-BABA')
    ap.add_argument('--compare', nargs=2, metavar=('EPROM.BIN', 'IROM.BIN'),
                    help='compare the assembled images (EPROM 64 KiB, mask ROM 8 KiB) with the originals instead of writing the source')
    a = ap.parse_args()
    cmd = None
    if a.fw == 'rename':
        return rename(a)
    if a.fw == 'fragment':
        a.fw = a.eprom
        return fragment(a)
    if a.fw == 'names':
        return check_names(a)
    if a.fw == 'routines':
        a.fw = a.eprom
        return routines(make(a), a)
    if a.fw == 'runfields':
        a.fw = a.eprom
        return runfields(make(a), a)
    if a.fw == 'interface':
        a.fw = a.eprom
        return interface(make(a), a)
    if a.fw in ('ram', 'scan', 'docs'):                  # model/tools/fwram.py
        import fwram
        cmd, a.fw = a.fw, a.eprom
        if a.fw2:
            a.names = [a.fw2] + a.names
        fs = sys.modules[__name__]
        return fwram.docs(fs, a) if cmd == 'docs' else fwram.ram(fs, make(a), a) if cmd == 'ram' else fwram.scan(fs, make(a), a)
    if a.fw in ('stats', 'callgraph'):
        cmd, a.fw = a.fw, a.fw2
    if cmd == 'stats':
        stats(make(a))
    elif cmd == 'callgraph':
        src = make(a)
        src.cut = a.cut
        os.makedirs(a.out, exist_ok=True)
        callgraph(src, a.out)
    elif a.compare:
        compare(a)
    else:
        generate(a)


if __name__ == '__main__':
    main()
