#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Recursive-descent code tracer for D-50/D-550 uPD78312 firmware.

Uses build/dasm78k3 (MAME uPD78312 disassembler) for decoding and follows
control flow from the CPU's vector table to separate code from data.

Memory views (CPU address space):
  L   0x0000-0x7fff  mask ROM (--irom) or the EPROM's own low 8 KiB, then EPROM 0x2000-0x7fff
  B4  0x8000-0xbfff  EPROM 0x8000-0xbfff   (window with P0[7:5] = 001 / 011)
  B6  0x8000-0xbfff  EPROM 0xc000-0xffff   (window with P0[7:5] = 101 / 111)
  E   0x0000-0x1fff  EPROM 0x0000-0x1fff: what the CPU reads there while /EA is low. /EA and P0.4 are one net (service
                     notes p. 13: CPU pin 5 to pin 51, R40 to +5 V), so this view is entered where P0.4 is driven low.

Usage:
  fwtrace.py firmware.bin [--irom mask.bin] [-o out_dir] [--entries file] [--entry VIEW:ADDR ...] [--sigs file]
Outputs <out>/<view>.lst listings and <out>/report.txt.

What is followed besides the instructions:
  - the port state (P0.7-P0.4, PM0.4): bank of the window and /EA; behind a call what the subroutine's RETs leave; the
    value of A through a RAM cell; kept apart for UF = 0 / 1 where the code branches on UF
  - jump tables: their length from the index range (a compare before the index cell's only store; byte tables read
    with the same index), else one word per round until something else begins
  - text: pointer and length at the print primitives of --sigs (fw/d550-v102.sig), back over all paths

What the trace starts from:
  - the vector table 0000-003F as the manual defines it (Table 3-1); nothing else is an entry by itself
  - --entries: addresses the emulator executed that the trace does not reach, and transfers it cannot read from the
    code (model/tools/fwcov.py writes the file from the coverage runs); every line names the run that showed it
How flow is followed: FLOW below is the manual's list of instructions that can leave the straight path (10.4 and the
opcode table p. 10-56 to 10-60); a mnemonic the disassembler marks as flow that is not in the list is an error.
"""
import argparse
import collections
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DASM = os.path.join(HERE, '..', '..', 'build', 'dasm78k3')

VIEWS = {'L': (0x0000, 0x0000, 0x8000), 'B4': (0x8000, 0x8000, 0x4000), 'B6': (0xc000, 0x8000, 0x4000),
         'E': (0x0000, 0x0000, 0x2000)}
# view -> (eprom offset, cpu base, size)
# the window 8000-BFFF: bank = P0.5*4 + P0.7*2 + P0.6 (docs/hardware.md); 0/1 tone RAM, 2/3 card, 4/5 EPROM 8000, 6/7 EPROM C000
BANK_BITS = 0xe0
BANK_BY_P0 = {0x20: 'B4', 0x60: 'B4', 0xa0: 'B6', 0xe0: 'B6',
              0x00: 'RAM (tone RAM)', 0x40: 'RAM (tone RAM)', 0x80: 'RAM (card)', 0xc0: 'RAM (card)'}

# uPD78312A user's manual, Table 3-1 (p. 3-1 / 3-2): vector address -> interrupt request source
VECTORS = {0x00: 'RESET', 0x02: 'NMI', 0x04: 'INTE0 (EXIF0)', 0x06: 'INTE1 (EXIF1)', 0x08: 'INTE2 (EXIF2)',
           0x0a: 'watchdog timer', 0x0c: 'time base counter (TBF)', 0x0e: 'timer unit (TMF0)', 0x10: 'timer unit (TMF1)',
           0x12: 'timer unit (TMF2)', 0x1a: 'count unit (CRF00)', 0x1c: 'count unit (CRF01)', 0x1e: 'count unit (CRF10)',
           0x20: 'count unit (CRF11)', 0x22: 'serial reception error (SEF)', 0x24: 'serial reception completion (SRF)',
           0x26: 'serial transmission completion (STF)', 0x28: 'A/D converter (ADF)', 0x3e: 'break instruction (BRK)'}
VEC_AREA = (0x0000, 0x0040)       # p. 3-1: "the 64-byte area of 0000H to 003FH"
CALLT_AREA = (0x0040, 0x0080)     # p. 3-2: "the 64-byte area of 0040H to 007FH"; entry = (TPF, 0000000, 01, ta, 0), p. 10-65

# the manual's instructions that can leave the straight path: mnemonic -> does the path continue behind it?
COND = set('BC BL BNC BNL BZ BE BNZ BNE BV BPE BNV BPO BN BP BGT BGE BLT BLE BH BNH BT BF BTCLR BFSET DBNZ'.split())
FLOW = dict({m: True for m in COND}, BR=False, CALL=True, CALLF=True, CALLT=True, BRK=True, RET=False, RETI=False,
            BRKCS=True, RETCS=False)
CALLS = ('CALL', 'CALLF', 'CALLT', 'BRK', 'BRKCS')
# interrupt control / macro service control registers (bit 5 = ISM: macro service, bit 4 = CSE: context switching)
RE_ICREG = re.compile(r'^(MOV|OR|SET1)\s+((?:CR|TM|EX|SE|SR|ST|AD|TB)\w*IC\w*)(?:,#0?([0-9A-F]+)H|\.([0-7]))$')

RE_ABS = re.compile(r'!0?([0-9A-F]{4})H')
RE_REL = re.compile(r'\$0?([0-9A-F]{4})H')
RE_MEM = re.compile(r'(?<![!$#0-9A-F])0?([0-9A-F]{4})H')   # saddr/sfr/abs data operands
RE_CALLT = re.compile(r'CALLT\s+\[([0-9A-F]+)H\]')
RE_P0 = re.compile(r'(?<![A-Z0-9])P0(?![0-9A-Z])')
RE_PM0 = re.compile(r'(?<![A-Z0-9])PM0(?![0-9A-Z])')
RE_IMM16 = re.compile(r'^MOVW\s+(\w+),#0?([0-9A-F]{4})H$')

# ---- the port state the trace follows ------------------------------------------------------------------------------
# Tracked bits: P0.7-P0.5 (bank of the window), P0.4 (the /EA net) and, as bit 12, PM0.4 (P0.4 drives the net only as an
# output). A value is BOT (no path reaches here / nothing stored yet: the neutral element of the meet) or
# (mask of known bits, their values, mask of bits that still have the value they had when the subroutine was entered).
P0_BITS = 0x00f0
PM_BIT = 0x1000
TRACK = P0_BITS | PM_BIT
BOT = None
TOPV = (0, 0, 0)
IDV = (0, 0, TRACK)


def meetv(a, b):
    if a is BOT:
        return b
    if b is BOT:
        return a
    km = a[0] & b[0] & ~(a[1] ^ b[1])
    return (km, a[1] & km, a[2] & b[2])


def setv(a, mask, val):
    """The bits of mask become known with the values in val."""
    if a is BOT:
        return BOT
    return (a[0] | mask, (a[1] & ~mask) | (val & mask), a[2] & ~mask)


def clrv(a, mask):
    """The bits of mask become unknown."""
    if a is BOT:
        return BOT
    return (a[0] & ~mask, a[1] & ~mask, a[2] & ~mask)


def orv(a, b, mask):
    """Bitwise OR of two values, within mask."""
    if a is BOT or b is BOT:
        return BOT
    one = (a[0] & a[1]) | (b[0] & b[1])
    za, zb = a[0] & ~a[1], b[0] & ~b[1]
    km = (one | (za & zb)) & mask
    return (km, one & mask, ((za & b[2]) | (zb & a[2])) & mask & ~km)


def putv(a, src, mask):
    """The bits of mask taken from src."""
    if a is BOT or src is BOT:
        return BOT
    return ((a[0] & ~mask) | (src[0] & mask), (a[1] & ~mask) | (src[1] & mask), (a[2] & ~mask) | (src[2] & mask))


def applyv(s, x):
    """The value behind a subroutine that leaves s (in terms of its entry value) when it is entered with x."""
    if s is BOT or x is BOT:
        return BOT
    km = s[0] | (s[2] & x[0])
    return (km, (s[1] | (s[2] & x[1])) & km, s[2] & x[2])


# A state is (ports if UF = 0, ports if UF = 1, what is known about A, "UF was just copied from CY").
# The two port values are the same except between `MOV1 UF,CY ; BC / BNC` and the `BT / BF UF` that asks again.
def S_of(av):
    return (av, av, TOPV, False)


TOPS = S_of(TOPV)


def ports(S):
    return meetv(S[0], S[1])


def meetS(x, y):
    return (meetv(x[0], y[0]), meetv(x[1], y[1]), meetv(x[2], y[2]), x[3] and y[3])


def writes_uf(mnem, ops):
    """Can the instruction change the user flag UF (PSWL.3)?"""
    p = ops.split(',')
    if 'UF' in p:
        return not (mnem in ('BT', 'BF') or (mnem in ('MOV1', 'AND1', 'OR1', 'XOR1') and p[0] != 'UF'))
    if re.search(r'(?<![A-Z0-9])PSW[LH]?(?![A-Z0-9])', ops):
        return mnem not in ('PUSH', 'CMP', 'BT', 'BF')
    return mnem in ('BRK', 'BRKCS', 'RETCS')


def ea_of(av):
    """'L' (/EA low: PM0.4 = 0 and P0.4 = 0), 'H', or None if the state does not say."""
    if av is BOT:
        return None
    pm, p4 = PM_BIT, 0x10
    if av[0] & pm and av[0] & p4 and not av[1] & (pm | p4):
        return 'L'
    if (av[0] & pm and av[1] & pm) or (av[0] & p4 and av[1] & p4):
        return 'H'
    return None


EA_HIGH = setv(TOPV, PM_BIT, PM_BIT)       # entered through the mask ROM's vector table: /EA is not pulled low
EA_LOW = setv(TOPV, PM_BIT | 0x10, 0)      # entered through the EPROM's own vector table


def disasm(img, base):
    path = os.path.join(os.environ.get('TMPDIR', '/tmp'), f'fwtrace_{os.getpid()}.bin')
    with open(path, 'wb') as f:
        f.write(img)
    try:
        out = subprocess.run([DASM, path, '%x' % base], capture_output=True, text=True, check=True).stdout
    finally:
        os.unlink(path)
    tab = {}
    for line in out.splitlines():
        a, n, fl, txt = line.split('\t', 3)
        tab[int(a, 16)] = (int(n), int(fl, 16), txt.strip())
    return tab


def rom_view(v, a):
    """The view a ROM address named by code or a table of view v lies in."""
    if a < 0x2000 and v == 'E':
        return 'E'
    return 'L' if a < 0x8000 else v


def lab(v, a):
    return '%s_%04X' % (v, a)


def va(v, a):
    return '%s:%04X' % (v, a)


class Table:
    """A table of code addresses (words, low byte first) that an indirect branch or call goes through."""

    def __init__(self, v, addr, kind, count, site, ev):
        self.v, self.addr, self.kind, self.count = v, addr, kind, count
        self.sites = [site]      # (view, pc) of the instructions that use it
        self.ev = ev             # how the table's address is known
        self.words = []          # entries read so far (0 = an empty entry)
        self.end = None          # why it ends where it ends
        self.keys = None         # keyed tables: address of the key bytes
        self.callers = []        # (view, pc) of the calls that pass the table's address to a dispatch helper
        self.count_ev = None     # how the count is known

    def span(self):
        return self.addr, self.addr + 2 * len(self.words)


class Tracer:
    def __init__(self, fw, low, prev=None, cells=None, sigs=()):
        self.fw = fw
        self.tab, self.img = {}, {}
        for v, (off, base, size) in VIEWS.items():
            self.img[v] = low[:size] if v == 'E' else fw[off:off + size]
            self.tab[v] = disasm(self.img[v], base)
        self.prev = prev                            # the trace of the round before: its graph gives what a call leaves
        self.eff, self.memb = {}, {}                # (subroutine, ports at entry) -> (ports at its RETs, may change UF)
        self.eff_work, self.eff_cur = [], None      # to be worked out (again); the one being worked out
        self.eff_deps = collections.defaultdict(set)   # (subroutine, ports) -> the ones that asked for it
        self.cells = cells                          # RAM cell -> the port bits stored in it (None: first round)
        self.stores = {}                            # RAM cell -> value of A at `MOV !cell,A`, met over all of them
        self.sigs = sigs                            # print primitives of this firmware (fw/*.sig)
        self.ramcopy = []                           # (ram addr, length, view, rom addr, evidence): MOVBK from ROM to RAM
        self.ea_open = {}                           # (view, pc) -> target: /EA not known at a branch below 2000
        self.arrays = {}                            # (view, addr) -> (element length, count or None, evidence)
        self.ptrtabs = {}                           # (view, addr) -> [words]: tables of data addresses (text records)
        self.ptab_ev, self.ptab_end = {}, {}
        self.texthdr = {}                           # (view, addr) -> header bytes before a text (a record)
        self.rsubs = {}
        self.vec_ram = {}                           # vector of view E -> (RAM base, view, ROM base, ROM address): a slot copied to RAM
        self.imm_ev = {}                            # (view, pc) of an immediate -> (view, address, evidence): a jump table or target
        self.code = {v: {} for v in VIEWS}          # addr -> length
        self.state = {v: {} for v in VIEWS}         # addr -> P0 bank bits known before the instruction
        self.root = {v: {} for v in VIEWS}          # addr -> the entry the instruction was first reached from
        self.own = {v: bytearray(VIEWS[v][2]) for v in VIEWS}   # 0 free, 1 instruction start, 2 inside one, 3 table
        self.labels = {v: collections.defaultdict(set) for v in VIEWS}  # addr -> {kinds}
        self.xref = {v: collections.defaultdict(set) for v in VIEWS}
        self.mem = collections.defaultdict(collections.Counter)  # data addr -> Counter(mnemonic)
        self.mem_users = collections.defaultdict(set)
        self.flow = collections.defaultdict(list)   # (view, pc) -> [(target view, target)] of the operand of a branch / call
        self.succ = collections.defaultdict(set)    # (view, pc) -> {(kind, view, addr)}: f fall through, j jump, c call
        self.sites = {}                             # (view, pc) -> text of every BR / CALL with a register operand
        self.site_targets = collections.defaultdict(dict)   # (view, pc) -> {(view, addr): evidence}
        self.site_how = collections.defaultdict(list)       # (view, pc) -> how it is resolved
        self.tables = {}                            # (view, addr) -> Table
        self.cpu_words = {'L': {}, 'E': {}}         # view -> addr -> (word, label target or None, comment)
        self.text = {}                              # (view, addr) -> (length, evidence)
        self.calltab = collections.Counter()
        self.bank_calls = {}                        # (view, pc) -> (target view, target, evidence)
        self.bank_open = {}                         # (view, pc) -> (target, P0 state)
        self.slots = {}                             # (view, addr) -> vector: erased 3-byte slots of the EPROM's vector jump table
        self.rejected = {}                          # (view, addr) -> (reason, from): targets that are not code
        self.issues = []                            # (key, text): things the open list must explain
        self.entries_ev = {}                        # (view, addr) -> evidence of an entry from the entries file
        self.edges_ev = collections.defaultdict(dict)   # (view, pc) -> {(view, addr): run}
        self.todo = []

    # ---- helpers ------------------------------------------------------------------------------------------------
    def word(self, addr, v='L'):
        img = self.img['E'] if v == 'E' else self.fw
        return img[addr] | img[addr + 1] << 8

    def vword(self, v, a):
        base = VIEWS[v][1]
        return self.img[v][a - base] | self.img[v][a - base + 1] << 8

    def rom_view(self, v, a):
        return rom_view(v, a)

    def in_view(self, v, a, n=1):
        base, size = VIEWS[v][1], VIEWS[v][2]
        return base <= a and a + n <= base + size

    def issue(self, key, text):
        if (key, text) not in self.issues:
            self.issues.append((key, text))

    def window_banks(self, av):
        """The banks (0-7) the window can show with the port state av (hardware.md: bank = P0.5 * 4 + P0.7 * 2 + P0.6)."""
        if av is BOT:
            return set()
        out = set()
        for val in range(0, 0x100, 0x20):
            if (val ^ av[1]) & av[0] & BANK_BITS == 0:
                out.add((val >> 5 & 1) * 4 + (val >> 7 & 1) * 2 + (val >> 6 & 1))
        return out

    def data_space(self, v, pc, a, av):
        """Where a data address named or used by the instruction (v, pc) lies: (kind, view or bank set, note).
        kind: 'rom' (view), 'winram' (window with tone RAM or card selected: banks), 'ram', 'la32', 'io', 'iram', 'sfr',
        '?' (window, and the port state does not say whether ROM or RAM, or which ROM bank)."""
        if a >= 0xff00:
            return 'sfr', None, None
        if a >= 0xfe00:
            return 'iram', None, None
        if a >= 0xe800:
            return 'io', None, None
        if a >= 0xe000:
            return 'la32', None, None
        if a >= 0xc000:
            return 'ram', None, None
        if a >= 0x8000:
            banks = self.window_banks(av)
            if banks and banks <= {4, 5}:
                return 'rom', 'B4', None
            if banks and banks <= {6, 7}:
                return 'rom', 'B6', None
            if banks and banks <= {0, 1, 2, 3}:
                return 'winram', banks, None
            return '?', banks, 'the port state leaves the banks %s' % (','.join(map(str, sorted(banks))) or 'unknown')
        if a >= 0x2000:
            return 'rom', 'L', None
        if v == 'E' or (v == 'L' and pc < 0x2000):
            return 'rom', v, None                       # code below 2000 reads the ROM it runs in
        ea = ea_of(av)
        if ea == 'L':
            return 'rom', 'E', None
        if ea == 'H':
            return 'rom', 'L', None
        return 'rom', 'L', '/EA not known from the port state: taken as the mask ROM [O]'

    def target_view(self, v, pc, t, S):
        """The view a branch from (v, pc) to address t lands in: (view or None, why not)."""
        av = ports(S)
        if t >= 0xc000:
            return None, 'target in RAM / SFR area'
        if t >= 0x8000:
            if v in ('B4', 'B6'):
                return v, None                       # code in the window stays in its bank
            if av is BOT:
                return None, 'bank'
            free = [b for b in (0x80, 0x40, 0x20) if not av[0] & b]
            seen = set()
            for n in range(1 << len(free)):          # every value the unknown bits can have
                val = av[1] & BANK_BITS
                for i, b in enumerate(free):
                    if n >> i & 1:
                        val |= b
                seen.add(BANK_BY_P0[val])
            if len(seen) > 1:
                return None, 'bank'
            b = seen.pop()
            return (b, None) if b in VIEWS else (None, 'window holds ' + b)
        if t >= 0x2000:
            return 'L', None
        # below 2000: the mask ROM, or the EPROM's own low 8 KiB while /EA is low
        if v == 'E' or (v == 'L' and pc < 0x2000):
            return v, None                           # code that runs below 2000 stays in the ROM it runs in
        ea = ea_of(av)
        if ea == 'L':
            return 'E', None
        if ea is None and av is not BOT:
            self.ea_open[(v, pc)] = t
        return 'L', None

    def port_after(self, mnem, ops, av, a):
        """The port state after an instruction that names P0 or PM0 (a = what is known about A)."""
        if av is BOT:
            return BOT
        parts = ops.split(',')
        for rx, name, bits, sh in ((RE_P0, 'P0', P0_BITS, 0), (RE_PM0, 'PM0', PM_BIT, 8)):
            if not rx.search(ops):
                continue
            m = re.match(r'^%s,#0?([0-9A-F]+)H$' % name, ops)
            if m and mnem in ('AND', 'OR', 'MOV'):
                n = int(m.group(1), 16) << sh
                if mnem == 'MOV':
                    av = setv(av, bits, n)
                elif mnem == 'AND':                  # a 0 in the mask makes the bit known
                    av = setv(av, ~n & bits, 0)
                else:                                # OR: a 1 in the mask makes the bit known
                    av = setv(av, n & bits, n)
                continue
            m = re.match(r'^%s\.([0-7])$' % name, parts[0])
            if m and len(parts) == 1 and mnem in ('SET1', 'CLR1', 'NOT1'):
                bit = (1 << int(m.group(1))) << sh & bits
                if mnem == 'NOT1':
                    av = setv(av, bit, ~av[1]) if av[0] & bit else clrv(av, bit)
                else:
                    av = setv(av, bit, bit if mnem == 'SET1' else 0)
                continue
            if m and mnem in ('MOV1', 'AND1', 'OR1', 'XOR1', 'BTCLR', 'BFSET', 'SET1', 'CLR1', 'NOT1'):
                av = clrv(av, (1 << int(m.group(1))) << sh & bits)
                continue
            if name == 'P0' and mnem == 'MOV' and ops == 'P0,A':
                av = putv(av, a, P0_BITS)
                if av is BOT:
                    return BOT
                continue
            if rx.match(parts[0]) or mnem in ('XCH', 'XCHW'):
                av = clrv(av, bits)                  # written with a value the trace does not know
        return av

    def xfer(self, mnem, ops, S, store=None):
        """(state behind the instruction, state at its branch target). For a call the first is the state the
        subroutine is entered with; what it leaves is applied by the caller of xfer."""
        b0, b1, a, m = S
        p = ops.split(',')
        if mnem in COND:
            if m and mnem in ('BC', 'BL', 'BNC', 'BNL'):          # UF = CY, and this branch tests CY
                b = meetv(b0, b1)
                one, zero = (BOT, b, a, False), (b, BOT, a, False)
                return (zero, one) if mnem in ('BC', 'BL') else (one, zero)
            if p[0] == 'UF' and mnem in ('BT', 'BF'):
                one, zero = (BOT, b1, a, False), (b0, BOT, a, False)
                return (zero, one) if mnem == 'BT' else (one, zero)
            if p[0] == 'UF':                                      # BTCLR / BFSET UF
                b0 = b1 = meetv(b0, b1)
            if RE_P0.search(p[0]) or RE_PM0.search(p[0]):
                b0, b1 = self.port_after(mnem, ops, b0, a), self.port_after(mnem, ops, b1, a)
            S2 = (b0, b1, a, False)
            return S2, S2
        if mnem == 'MOV1' and ops == 'UF,CY':
            b = meetv(b0, b1)
            return ((b, b, a, True),) * 2
        if mnem in ('SET1', 'CLR1', 'NOT1') and ops == 'UF':
            b = meetv(b0, b1)
            b0, b1 = {'SET1': (BOT, b), 'CLR1': (b, BOT), 'NOT1': (b1, b0)}[mnem]
        elif writes_uf(mnem, ops):
            b0 = b1 = meetv(b0, b1)
        if mnem in FLOW:                                          # BR, CALL ..., RET
            S2 = (b0, b1, a, False)
            return S2, S2
        port = RE_P0.search(ops) or RE_PM0.search(ops)
        if port:
            b0, b1 = self.port_after(mnem, ops, b0, a), self.port_after(mnem, ops, b1, a)
        # what is known about A: only through the instructions listed here, anything else makes it unknown
        ma = re.match(r'^(A,)?!0?([0-9A-F]{4})H(,A)?$', ops) if mnem == 'MOV' else None
        if mnem == 'MOV' and ops == 'A,P0':
            a = putv(TOPV, meetv(b0, b1), P0_BITS)
        elif mnem == 'AND' and re.match(r'^A,#0?[0-9A-F]+H$', ops):
            a = setv(a, ~int(p[1][1:-1], 16) & P0_BITS, 0)
        elif mnem == 'OR' and ops == 'A,P0':
            a = orv(a, meetv(b0, b1), P0_BITS)
        elif ma and ma.group(1) and not ma.group(3):              # MOV A,!cell
            addr = int(ma.group(2), 16)
            a = BOT if self.cells is None else self.cells.get(addr, TOPV)
        elif ma and ma.group(3) and not ma.group(1):              # MOV !cell,A
            if store is not None:
                addr = int(ma.group(2), 16)
                store[addr] = meetv(store.get(addr, BOT), TOPV if a is BOT and self.cells is not None else a)
        elif mnem in ('DI', 'EI', 'NOP') or (port and not RE_P0.match(p[-1]) and p[0] != 'A'):
            pass
        else:
            a = TOPV
        S2 = (b0, b1, a, False)
        return S2, S2

    def call_effect(self, g, here, S):
        """The state behind the call at `here` entered with S: what the subroutines it can reach leave at their RETs.
        g is the trace whose graph is used: the round before (None in the first round: the ports are left alone)."""
        if g is None or here[1] not in g.code[here[0]]:
            return (S[0], S[1], TOPV, False), False
        callees = [(tv, t) for k, tv, t in g.succ.get(here, ()) if k == 'c']
        if not callees:
            return TOPS, True
        out, wuf = [], False
        for b in S[:2]:
            r = BOT                                               # a subroutine that does not return says nothing
            for c in callees:
                ex, w = g.effect(c, b)
                r = meetv(r, ex)
                wuf = wuf or w
            out.append(r)
        if wuf:
            out[0] = out[1] = meetv(out[0], out[1])
        return (out[0], out[1], TOPV, False), wuf

    def effect(self, sub, av):
        """(ports at the RETs, may change UF) of the subroutine `sub` entered with the ports av: its instructions
        (without the calls, whose effect is taken the same way) run through xfer. Kept per (sub, av).
        A fixed point over all (subroutine, entry ports) that depend on each other: every one starts as "does not
        return" and is worked out again whenever one it calls changed, until nothing changes (recursion through the
        dispatch helpers included)."""
        if av is BOT:
            return BOT, False
        key = (sub, av)
        if key not in self.eff:
            self.eff[key] = (BOT, False)
            self.eff_work.append(key)
        if self.eff_cur is not None:
            self.eff_deps[key].add(self.eff_cur)                  # asked for while another one is worked out
            return self.eff[key]
        n = 0
        while self.eff_work:
            k = self.eff_work.pop()
            self.eff_cur = k
            ex, wuf = self.effect_once(*k)
            self.eff_cur = None
            new = (meetv(self.eff[k][0], ex), self.eff[k][1] or wuf)     # only downwards, so that it ends
            if new != self.eff[k]:
                self.eff[k] = new
                self.eff_work += [d for d in self.eff_deps.get(k, ()) if d not in self.eff_work]
            n += 1
            if n > 2000000:
                self.issue(('effect',), 'what the subroutines leave in the ports did not settle')
                break
        return self.eff[key]

    def effect_once(self, sub, av):
        mem = self.memb.get(sub)
        if mem is None:
            mem = self.memb[sub] = self.members(*sub)
        st, todo = {sub: (av, av, TOPV, False)}, [sub]
        ex, wuf = BOT, False
        while todo:
            y = todo.pop()
            S = st[y]
            n, mnem, ops, txt = self.decode(*y)
            fall, taken = self.xfer(mnem, ops, S)
            wuf = wuf or writes_uf(mnem, ops)
            if mnem in ('RET', 'RETI'):
                ex = meetv(ex, ports(S))
                continue
            if mnem in CALLS:
                fall, w = self.call_effect(self, y, taken)
                wuf = wuf or w
            for k, tv, tg in self.succ.get(y, ()):
                if k == 'c' or (tv, tg) not in mem:
                    continue
                ns = fall if k == 'f' else taken
                old = st.get((tv, tg))
                new = ns if old is None else meetS(old, ns)
                if new != old:
                    st[(tv, tg)] = new
                    todo.append((tv, tg))
        return ex, wuf

    def decode(self, v, pc):
        """(n, mnem, ops, targets, falls) of the instruction at pc, or None if it is not one."""
        if not self.in_view(v, pc):
            return None
        n, fl, txt = self.tab[v][pc]
        if n == 0 or txt.startswith('DB ') or not self.in_view(v, pc, n):
            return None
        mnem = txt.split()[0]
        ops = txt[len(mnem):].strip()
        if fl in (0x9, 0xa, 0xc) and mnem not in FLOW:
            sys.exit(f'{va(v, pc)} {txt}: the disassembler marks a flow instruction that is not in FLOW')
        return n, mnem, ops, txt

    def add_entry(self, v, a, kind, st, root):
        self.labels[v][a].add(kind)
        self.todo.append((v, a, st, root))

    # ---- consistency probe --------------------------------------------------------------------------------------
    def probe(self, v, a, limit=300):
        """Would tracing from (v, a) give instructions only? None if so, else the reason (first contradiction)."""
        seen, todo, n_ins = set(), [(v, a)], 0
        while todo and n_ins < limit:
            v, pc = todo.pop()
            while n_ins < limit:
                if (v, pc) in seen:
                    break
                seen.add((v, pc))
                if not self.in_view(v, pc):
                    return f'runs out of {v} at {pc:04X}'
                o = self.own[v][pc - VIEWS[v][1]]
                if o == 1:
                    break                                    # joins traced code
                if o == 2:
                    return f'{pc:04X} lies inside a traced instruction'
                if o == 3:
                    return f'{pc:04X} lies inside a table'
                d = self.decode(v, pc)
                if d is None:
                    return f'no instruction at {pc:04X}'
                n, mnem, ops, txt = d
                if any(self.own[v][pc - VIEWS[v][1] + i] for i in range(1, n)):
                    return f'{pc:04X} {txt} overlaps traced code or a table'
                n_ins += 1
                if mnem == 'CALLT':
                    t = int(RE_CALLT.search(txt).group(1), 16)
                    if self.word(t, v) in (0x0000, 0xffff) or v == 'E':
                        return f'{pc:04X} {txt}: the CALLT table entry is empty'
                if mnem in FLOW:
                    for x in RE_ABS.findall(ops) + RE_REL.findall(ops):
                        t = int(x, 16)
                        tv = (v if v == 'E' or (v == 'L' and pc < 0x2000) else None) if t < 0x2000 else \
                            'L' if t < 0x8000 else v if v in ('B4', 'B6') and t < 0xc000 else None
                        if t >= 0xc000:
                            return f'{pc:04X} {txt}: target outside the ROM'
                        # behind an unconditional BR the code before stands on its own: that target is probed when it
                        # is followed. A conditional branch or a call comes back, so its target belongs to this code.
                        if tv and mnem != 'BR':
                            todo.append((tv, t))
                    if not FLOW[mnem]:
                        break
                pc += n
        return None

    # ---- the trace ----------------------------------------------------------------------------------------------
    def run(self):
        while self.todo:
            v, pc, st, root = self.todo.pop()
            if pc not in self.code[v]:
                why = self.probe(v, pc) if (v, pc) not in self.rejected else self.rejected[(v, pc)][0]
                if why:
                    self.rejected[(v, pc)] = (why, root)
                    self.labels[v][pc].add('NOCODE')
                    continue
            base = VIEWS[v][1]
            while True:
                if not self.in_view(v, pc):
                    self.issue(('runs out', v, pc), f'the path from {root} runs out of {v} at {pc:04X}')
                    break
                if pc in self.code[v]:
                    new = meetS(self.state[v][pc], st)
                    if new == self.state[v][pc]:
                        break
                    self.state[v][pc] = st = new
                else:
                    d = self.decode(v, pc)
                    o = self.own[v][pc - base]
                    if d is None or o or any(self.own[v][pc - base + i] for i in range(1, d[0])):
                        self.issue(('bad', v, pc), f'{va(v, pc)}: the path from {root} reaches '
                                   + ('no instruction' if d is None else 'bytes that are already part of an instruction or a table'))
                        self.labels[v][pc].add('BADCODE')
                        break
                    self.code[v][pc] = d[0]
                    self.state[v][pc] = st
                    self.root[v][pc] = root
                    self.own[v][pc - base] = 1
                    for i in range(1, d[0]):
                        self.own[v][pc - base + i] = 2
                n, mnem, ops, txt = self.decode(v, pc)
                st2, stt = self.xfer(mnem, ops, st, self.stores)     # behind the instruction, at its branch target
                here = (v, pc)
                m = RE_ICREG.match(txt)
                if m:
                    bad = int(m.group(3), 16) & 0x30 if m.group(3) else (1 << int(m.group(4))) & 0x30
                    if bad:
                        self.issue(('ic', v, pc), f'{va(v, pc)} {txt}: sets ISM (macro service) or CSE (context switching)')
                if re.search(r'\bCCW\b', ops) and mnem not in ('CMP', 'BT', 'BF'):
                    self.issue(('ccw', v, pc), f'{va(v, pc)} {txt}: writes CCW (TPF moves the vector and CALLT tables)')
                falls = FLOW.get(mnem, True)
                if mnem in FLOW:
                    targets = [int(x, 16) for x in RE_ABS.findall(ops) + RE_REL.findall(ops)]
                    kind = 'c' if mnem in CALLS else 'j'
                    if mnem == 'CALLT':
                        t = int(RE_CALLT.search(txt).group(1), 16)
                        self.calltab[t] += 1
                        if self.word(t, v) in (0x0000, 0xffff):
                            self.issue(('callt', v, pc), f'{va(v, pc)} {txt}: the CALLT table entry is empty')
                        else:
                            targets = [self.word(t, v)]
                    elif mnem == 'BRK':
                        targets = [self.word(0x3e, v)]
                    elif mnem == 'BRKCS':
                        self.issue(('brkcs', v, pc), f'{va(v, pc)} {txt}: branch through a register bank (R5:R4), not followed')
                    elif mnem == 'RETCS':
                        self.issue(('retcs', v, pc), f'{va(v, pc)} {txt}: the operand is the bank\'s next entry')
                    elif mnem in ('BR', 'CALL') and not targets:
                        self.sites[here] = txt
                        for (tv, t), ev in self.edges_ev.get(here, {}).items():
                            self.site_targets[here].setdefault((tv, t), '[E] ' + ev)
                    for t in targets:
                        tv, why = self.target_view(v, pc, t, stt)
                        if tv is None and why == 'bank':
                            seen = self.edges_ev.get(here, {})
                            for (ev_v, ev_t), run in seen.items():
                                if ev_t == t:
                                    self.bank_calls[here] = (ev_v, t, '[E] ' + run)
                                    self.follow(here, kind, ev_v, t, TOPS, root, mnem)
                            if not any(ev_t == t for (_, ev_t) in seen):
                                self.bank_open[here] = (t, ports(stt))
                            continue
                        if tv is None:
                            self.issue(('target', v, pc), f'{va(v, pc)} {txt}: {why}')
                            continue
                        self.bank_open.pop(here, None)
                        if v not in ('B4', 'B6') and t >= 0x8000:
                            av = ports(stt)
                            self.bank_calls[here] = (tv, t, '[F] P0 = %02XH (known bits %02XH) on every path' % (av[1] & BANK_BITS, av[0] & BANK_BITS))
                        if tv == 'E' and v != 'E':
                            self.bank_calls[here] = (tv, t, '[F] /EA low on every path (P0.4 = 0 as an output; P0.4 and /EA are one net [S])')
                        self.follow(here, kind, tv, t, stt, root, mnem)
                    for (tv, t), ev in list(self.site_targets.get(here, {}).items()):
                        self.follow(here, kind, tv, t, stt if tv == v or tv == 'L' else TOPS, root, mnem, operand=False)
                    if mnem in CALLS:
                        # behind a call the ports are what the subroutines it can reach leave at their RETs
                        st2, _ = self.call_effect(self.prev, here, stt)
                else:
                    for x in RE_MEM.findall(ops) + RE_ABS.findall(ops):
                        a = int(x, 16)
                        self.mem[a][mnem] += 1
                        self.mem_users[a].add(here)
                if not falls:
                    break
                nv = v
                if v == 'E' and ea_of(ports(st2)) == 'H' or v == 'L' and pc < 0x2000 and ea_of(ports(st2)) == 'L':
                    # the instruction switched /EA: the next one is fetched from the other ROM
                    nv = 'L' if v == 'E' else 'E'
                    self.issue(('ea-switch', v, pc), f'{va(v, pc)} {txt}: switches /EA below 2000; the path goes on at {va(nv, pc + n)}')
                    self.succ[here].add(('j', nv, pc + n))
                    self.add_entry(nv, pc + n, 'L', st2, root)
                    break
                self.succ[here].add(('f', v, pc + n))
                pc += n
                st = st2

    def follow(self, here, kind, tv, t, st, root, mnem, operand=True):
        v, pc = here
        if (tv, t) in self.rejected:
            return
        if t not in self.code[tv]:
            why = self.probe(tv, t)
            if why:
                self.rejected[(tv, t)] = (why, va(v, pc))
                self.labels[tv][t].add('NOCODE')
                self.xref[tv][t].add(here)
                if operand:
                    self.flow[here].append((tv, t))
                return
        self.xref[tv][t].add(here)
        if operand and (tv, t) not in self.flow[here]:
            self.flow[here].append((tv, t))
        self.succ[here].add((kind, tv, t))
        self.add_entry(tv, t, 'SUB' if kind == 'c' else 'L', st, root)

    # ---- indirect flow: where do the register's values come from? ---------------------------------------------
    def prev_map(self):
        prev = {}
        for v in VIEWS:
            addrs = sorted(self.code[v])
            prev[v] = {b: a for a, b in zip(addrs, addrs[1:]) if a + self.code[v][a] == b}
        return prev

    def back(self, prev, v, pc, n=10):
        for _ in range(n):
            pc = prev[v].get(pc)
            if pc is None or FLOW.get(self.tab[v][pc][2].split()[0], True) is False:
                return                                   # the run of code ends behind a BR / RET
            yield pc, self.tab[v][pc][2]

    def sub_of(self, v, pc):
        subs = [a for a, k in self.labels[v].items() if 'SUB' in k and a <= pc and a in self.code[v]]
        return max(subs) if subs else None

    def members(self, v, a):
        """Instructions of the subroutine entered at (v, a): reached without following calls."""
        seen, todo = set(), [(v, a)]
        while todo:
            x = todo.pop()
            if x in seen or x[1] not in self.code[x[0]]:
                continue
            seen.add(x)
            for k, tv, t in self.succ[x]:
                if k != 'c':
                    todo.append((tv, t))
        return seen

    def add_table(self, v, addr, kind, count, site, ev):
        tv = self.rom_view(v, addr)
        if addr >= 0xc000 or not self.in_view(tv, addr, 2):
            return None
        key = (tv, addr)
        if key in self.tables:
            if site not in self.tables[key].sites:
                self.tables[key].sites.append(site)
        else:
            self.tables[key] = Table(tv, addr, kind, count, site, ev)
            self.labels[tv][addr].add('TBL')
        how = f'table {va(tv, addr)} ({kind}; {ev})'
        if how not in self.site_how[site]:
            self.site_how[site].append(how)
        return self.tables[key]

    def direct(self, site, key, ev):
        if key not in self.site_targets[site]:
            self.site_targets[site][key] = ev
            return True
        return False

    def resolve_sites(self):
        """Tables and immediate addresses behind every BR / CALL with a register operand. True if something is new."""
        prev = self.prev_map()
        new = False
        n_tab = len(self.tables)
        self.issues = [x for x in self.issues if x[0][0] != 'helper']
        for site, txt in sorted(self.sites.items()):
            v, pc = site
            op = txt.split()[1]
            ind = op.startswith('[')
            reg = op.strip('[]')
            found = False
            if ind and reg == 'RP0':
                # ADDW AX,#table ; BR / CALL [RP0]
                for p, ptxt in self.back(prev, v, pc, 2):
                    m = re.match(r'ADDW\s+AX,#0?([0-9A-F]{4})H', ptxt)
                    if m:
                        ta = int(m.group(1), 16)
                        found = True
                        tb = self.add_table(v, ta, 'inline' if ta == pc + self.code[v][pc] else 'indexed', None, site,
                                            f'ADDW AX,#{ta:04X}H at {va(v, p)}')
                        if tb:
                            self.imm_ev[(v, p)] = (tb.v, ta, f'base of the jump table of {va(*site)} {txt}')
            # the register is loaded with an immediate in the run of code before the instruction
            loads = None if found else self.imm_loads(prev, v, pc, reg)
            if loads is not None:
                found = True
                new |= self.use_load(site, ind, v, pc, loads, 'same routine')
            # the register is loaded by the subroutine called just before: its immediates and its byte-indexed word table
            p = prev[v].get(pc)
            m = re.match(r'CALL\s+!0?([0-9A-F]{4})H', self.tab[v][p][2]) if p is not None and not ind and not found else None
            if m:
                sub = ('L' if int(m.group(1), 16) < 0x8000 else v, int(m.group(1), 16))
                lo, hi = {}, {}
                for (bv, b) in sorted(self.members(*sub)):
                    btxt = self.tab[bv][b][2]
                    mi = RE_IMM16.match(btxt)
                    if mi and mi.group(1) == reg and int(mi.group(2), 16) < 0xc000:
                        t = int(mi.group(2), 16)
                        found = True
                        new |= self.direct(site, ('L' if t < 0x8000 else bv, t), f'[F] MOVW {reg},#{t:04X}H at {va(bv, b)}')
                        self.imm_ev[(bv, b)] = ('L' if t < 0x8000 else bv, t, f'target of {va(*site)} {txt}')
                    # MOV A,table[B] ; MOV L,R1  and  MOV A,table+1[B] ; MOV H,R1
                    mt = re.match(r'MOV\s+A,0?([0-9A-F]{4})H\[B\]', btxt)
                    nx = b + self.code[bv][b]
                    if mt and nx in self.code[bv] and reg == 'HL':
                        if re.match(r'MOV\s+L,R1$', self.tab[bv][nx][2]):
                            lo[int(mt.group(1), 16)] = (bv, b)
                        if re.match(r'MOV\s+H,R1$', self.tab[bv][nx][2]):
                            hi[int(mt.group(1), 16)] = (bv, b)
                for ta in lo:
                    if ta + 1 in hi:
                        found = True
                        self.add_table(lo[ta][0], ta, 'indexed', None, site,
                                       f'MOV A,{ta:04X}H[B] / {ta + 1:04X}H[B] into L / H at {va(*lo[ta])}')
            if found:
                continue
            # a helper: the register is loaded by the callers of this subroutine (or, one level up, by theirs)
            sub = self.sub_of(v, pc)
            if sub is None:
                continue
            keyed = any('CMPM' in self.tab[bv][b][2] and '[DE' in self.tab[bv][b][2] for bv, b in self.members(v, sub))
            for cv, caller in sorted(x for x in self.xref[v][sub] if ('c', v, sub) in self.succ[x]):
                cl = self.imm_loads(prev, cv, caller, reg, with_de=keyed)
                if cl is not None:
                    new |= self.use_load(site, ind, cv, caller, cl, f'caller {va(cv, caller)}')
                    continue
                sub2 = self.sub_of(cv, caller)
                got = False
                for uv, up in sorted(x for x in self.xref[cv][sub2] if ('c', cv, sub2) in self.succ[x]) if sub2 is not None else []:
                    ul = self.imm_loads(prev, uv, up, reg, with_de=keyed)
                    if ul is not None:
                        got = True
                        new |= self.use_load(site, ind, uv, up, ul, f'caller {va(uv, up)} of {va(cv, sub2)}')
                if not got:
                    self.issue(('helper', site, cv, caller),
                               f'{va(*site)} {txt}: caller {va(cv, caller)} of {va(v, sub)} does not load {reg} with an immediate')
        return new or len(self.tables) != n_tab

    def imm_loads(self, prev, v, pc, reg, with_de=False):
        """The immediate loaded into reg (and DE) in the run of code before pc: {'HL': addr, ...} or None."""
        out = {}
        for p, ptxt in self.back(prev, v, pc):
            m = RE_IMM16.match(ptxt)
            if m and m.group(1) == reg and reg not in out:
                out[reg] = (int(m.group(2), 16), p)
            if m and with_de and m.group(1) == 'DE' and 'DE' not in out:
                out['DE'] = (int(m.group(2), 16), p)
        return out if reg in out else None

    def use_load(self, site, ind, cv, at, loads, who):
        # the site's own register, or DE when the site is `BR / CALL [DE]` and DE alone was loaded (the D-50 v2.22 image:
        # L:30AB `CALL [DE]` behind `MOVW DE,#30AEH`; it never occurs in the D-550 images)
        reg = next((k for k in loads if k != 'DE'), 'DE')
        addr, p = loads[reg]
        if not ind:        # BR / CALL rp: the immediate is the target itself
            if addr >= 0xc000:
                return False
            self.imm_ev[(cv, p)] = ('L' if addr < 0x8000 else cv, addr, f'target of {va(*site)} {self.sites[site]}')
            return self.direct(site, ('L' if addr < 0x8000 else cv, addr), f'[F] MOVW {reg},#{addr:04X}H at {va(cv, p)} ({who})')
        n = len(self.tables)
        if 'DE' in loads and 0 < addr - loads['DE'][0] <= 64:
            # keyed: the helper (3F8E) searches the HL - DE key bytes at DE with CMPMNE and takes the word with the same
            # index at HL; when no key matches its index is the key count, so one more word follows: the default
            t = self.add_table(cv, addr, 'keyed', addr - loads['DE'][0] + 1, site,
                               f'MOVW {reg},#{addr:04X}H ; MOVW DE,#{loads["DE"][0]:04X}H before {va(cv, at)} ({who})')
            if t:
                self.imm_ev[(cv, p)] = (t.v, addr, f'jump table of {va(*site)} {self.sites[site]}')
                self.imm_ev[(cv, loads['DE'][1])] = (t.v, loads['DE'][0], f'key bytes of the jump table {va(t.v, addr)}')
                t.keys = loads['DE'][0]
                t.count_ev = 'one per key byte and the default'
                self.labels[t.v][t.keys].add('KEYS')
        else:
            t = self.add_table(cv, addr, 'indexed', None, site, f'MOVW {reg},#{addr:04X}H before {va(cv, at)} ({who})')
            if t:
                self.imm_ev[(cv, p)] = (t.v, addr, f'jump table of {va(*site)} {self.sites[site]}')
            if t and (cv, at) not in t.callers:
                t.callers.append((cv, at))
        return len(self.tables) != n

    # ---- how far can a table's index go? -----------------------------------------------------------------------
    A_SAFE = ('CMP', 'CMPW', 'OR', 'AND', 'ADD', 'SUB', 'XOR', 'MOV', 'INC', 'DEC', 'SET1', 'CLR1', 'DI', 'EI', 'NOP')

    def keeps_a(self, txt):
        """Does the instruction leave A alone? (a conditional branch, or one of A_SAFE whose destination is not A)"""
        mnem = txt.split()[0]
        ops = txt[len(mnem):].strip()
        if mnem in COND and mnem != 'DBNZ':
            return True
        d = ops.split(',')[0]
        return mnem in self.A_SAFE and d not in ('A', 'R1', 'AX', 'RP0') and '[' not in d

    def index_of(self, prev, v, pc):
        """The index a dispatch call at pc passes in A: (cell, k) for `MOV A,cell [; SUB A,#k]` just before it."""
        k = 0
        for q, qtxt in self.back(prev, v, pc, 4):
            m = re.match(r'^SUB\s+A,#0?([0-9A-F]+)H$', qtxt)
            if m:
                k = int(m.group(1), 16)
                continue
            m = re.match(r'^MOV\s+A,!?0?([0-9A-F]{4})H$', qtxt)
            if m:
                return int(m.group(1), 16), k
            if not self.keeps_a(qtxt):
                return None
        return None

    def users(self, cell):
        """(stores `MOV cell,A`, other writes, is the address taken) over all traced code."""
        stores, other, taken = [], [], False
        pat = re.compile(r'(?<![0-9A-F])0?%04XH' % cell)
        for v in VIEWS:
            for pc in self.code[v]:
                txt = self.tab[v][pc][2]
                if not pat.search(txt):
                    continue
                mnem = txt.split()[0]
                ops = txt[len(mnem):].strip().split(',')
                if any(o.startswith('#') and pat.search(o) for o in ops):
                    taken = True
                elif pat.search(ops[0]) and mnem not in ('CMP', 'CMPW', 'BT', 'BF', 'PUSH') + tuple(COND):
                    (stores if mnem == 'MOV' and ops[1:] == ['A'] else other).append((v, pc))
        return stores, other, taken

    def compare_bound(self, prev, cell):
        """n if every value the cell gets is below n: its only writes are `MOV cell,A`, and on the way to each of them A
        was compared (`CMP A,#n ; BNC out`) with nothing in between that changes A or joins another path."""
        stores, other, taken = self.users(cell)
        if not stores or other or taken:
            return None
        best, how = None, []
        for v, pc in stores:
            n = None
            q, hops, last = pc, 0, None
            while hops < 24:
                kinds = self.labels[v].get(q, set())
                if q != pc or kinds:
                    if 'SUB' in kinds or 'JTAB' in kinds:
                        calls = [x for x in self.xref[v][q] if ('c', v, q) in self.succ.get(x, ())]
                        if kinds - {'SUB'} or len(self.xref[v][q]) != 1 or len(calls) != 1 or calls[0][0] != v:
                            break
                        q, last = calls[0][1], None          # go on before the only call of this subroutine
                    elif kinds:
                        break                                # another path joins here
                p_ = prev[v].get(q)
                if p_ is None:
                    break
                ptxt = self.tab[v][p_][2]
                m = re.match(r'^CMP\s+A,#0?([0-9A-F]+)H$', ptxt)
                if m and last in ('BNC', 'BNL'):
                    n = int(m.group(1), 16)
                    how.append(f'CMP A,#{n:02X}H ; {last} at {va(v, p_)} before the store {va(v, pc)}')
                    break
                if not self.keeps_a(ptxt):
                    break
                last = ptxt.split()[0]
                q = p_
                hops += 1
            if n is None:
                return None
            best = n if best is None else max(best, n)
        return best, '; '.join(how)

    # ---- the values of the index register at an operand `base[reg]` (fwsrc.py interface) ---------------------------
    RE_INDEXED = re.compile(r'(?<![#!$\w])-?[0-9A-F]+H\[(A|B|C|X|R[0-7]|HL|DE)\]')
    IDX_NAMES = {'A': ('A', 'R1', 'AX', 'RP0'), 'X': ('X', 'R0', 'AX', 'RP0'), 'C': ('C', 'R2', 'BC', 'RP1'),
                 'B': ('B', 'R3', 'BC', 'RP1'), 'R4': ('R4', 'RP2'), 'R5': ('R5', 'RP2'), 'R6': ('R6', 'RP3'), 'R7': ('R7', 'RP3'),
                 'HL': ('HL', 'H', 'L'), 'DE': ('DE', 'D', 'E')}
    IDX_CANON = {'R1': 'A', 'R0': 'X', 'R2': 'C', 'R3': 'B'}
    IDX_READS = ('CMP', 'CMPW', 'BT', 'BF', 'PUSH', 'DI', 'EI', 'NOP', 'SEL')
    IDX_BITS = ('SET1', 'CLR1', 'NOT1', 'MOV1', 'AND1', 'OR1', 'XOR1')        # change their first operand's byte: `MOV1 A.1,CY`
    IDX_STRINGS = ('MOVM', 'XCHM', 'MOVBK', 'XCHBK', 'CMPME', 'CMPMNE', 'CMPMC', 'CMPMNC', 'CMPBKE', 'CMPBKNE', 'CMPBKC', 'CMPBKNC')

    def may_change(self, txt, reg):
        """Can the instruction change the index register reg (canonical name)? Read from the text, on the safe side:
        a call, a string instruction, a multiplication or division count as a change of what they can touch."""
        mnem = txt.split()[0]
        ops = [o.strip() for o in txt[len(mnem):].strip().split(',')] if txt[len(mnem):].strip() else []
        names = self.IDX_NAMES[reg]
        if mnem in COND and mnem != 'DBNZ' or mnem in self.IDX_READS:
            return False
        if mnem in ('CALL', 'CALLF', 'CALLT', 'BRK', 'RETI', 'RET'):
            return True
        if mnem in self.IDX_BITS:
            return bool(ops) and ops[0].split('.')[0] in names
        if mnem in self.IDX_STRINGS:
            return reg in ('C', 'DE', 'HL', 'A')
        if mnem.startswith(('MULU', 'DIVU')):
            return reg in ('A', 'X') or any(o in names for o in ops)
        if mnem in ('XCH', 'XCHW', 'POP', 'DBNZ'):
            return any(o in names for o in ops)
        return bool(ops) and ops[0] in names

    def index_range(self, v, pc):
        """What the code in front of an operand `base[reg]` at (v, pc) says about reg: (lo, hi, how) with numbers, or
        (None, None, why not). Three plain forms and nothing else:
          constant   `MOV reg,#n` on the straight way to the operand, nothing between that can change reg, no path joining
          loop       the operand lies in a loop closed by `DBNZ reg,$top` (or `DEC reg ; BNZ $top`) that nothing else
                     enters, with `MOV reg,#n` in front of top: n ... 1. A `SHL reg,k` in the body in front of the
                     operand that a `SHR reg,k` undoes behind it multiplies the values by 2^k
          cell       `MOV A,cell` with every store to the cell behind `CMP A,#n ; BNC` (compare_bound): 0 ... n - 1
        The walk goes back in address order through instructions that fall through; it stops at a label that other
        code reaches, at a call, and at anything that can change the register."""
        norm = lambda a: ' '.join(self.tab[v][a][2].split())
        canon = lambda r: self.IDX_CANON.get(r, r)
        m = self.RE_INDEXED.search(norm(pc))
        if not m:
            return None, None, 'no indexed operand'
        reg = canon(m.group(1))
        prev = self.prev_map()
        addrs = sorted(self.code[v])
        k0 = addrs.index(pc)
        # the loop around the operand: the first `DBNZ reg,$top` / `DEC reg ; BNZ $top` behind it whose top is not behind it
        loop, shift = None, 0
        for k in range(k0, min(k0 + 64, len(addrs))):
            a = addrs[k]
            md = re.fullmatch(r'DBNZ (\w+),\$?0?([0-9A-F]{4})H?', norm(a))
            mb = re.fullmatch(r'BNZ \$?0?([0-9A-F]{4})H?', norm(a))
            top = None
            if md and canon(md.group(1)) == reg:
                top = int(md.group(2), 16)
            elif mb and k > k0 and re.fullmatch(r'DEC (\w+)', norm(addrs[k - 1])) and canon(norm(addrs[k - 1]).split()[1]) == reg:
                top = int(mb.group(1), 16)
            if top is not None:
                if top <= pc:
                    loop = (top, a)
                break
            if FLOW.get(norm(a).split()[0], True) is False:
                break
        if loop:
            top, end = loop
            body = [a for a in addrs if top <= a <= end]
            for a in body:
                outside = [x for x in self.xref[v].get(a, ()) if not (x[0] == v and top <= x[1] <= end) and not (a == top and x == (v, prev[v].get(top)))]
                if outside:
                    return None, None, f'in a loop that other code enters at {va(v, a)}'
            total = 0
            for a in body[:-1]:
                bt = norm(a)
                ms = re.fullmatch(r'(SHL|SHR) (\w+),(\d)', bt)
                if ms and canon(ms.group(2)) == reg:
                    d = int(ms.group(3)) * (1 if ms.group(1) == 'SHL' else -1)
                    total += d
                    if a < pc:
                        shift += d
                elif re.fullmatch(r'DEC (\w+)', bt) and a == body[-2] and norm(end).startswith('BNZ'):
                    pass                                 # the loop's own decrement
                elif self.may_change(bt, reg):
                    return None, None, f'in a loop whose body changes the register at {va(v, a)} ({bt})'
            if total != 0 or shift < 0:
                return None, None, 'in a loop that shifts the register and does not shift it back'
        q = loop[0] if loop else pc
        for _ in range(60):
            if not (loop and q == loop[0]):
                src = [x for x in self.xref[v].get(q, ()) if x != (v, prev[v].get(q))]
                if src:
                    kinds = self.labels[v].get(q, set())
                    return None, None, ('set by the callers of ' + va(v, q) if 'SUB' in kinds or 'JTAB' in kinds else 'paths join at ' + va(v, q))
            p_ = prev[v].get(q)
            if p_ is None:
                kinds = self.labels[v].get(q, set())
                return None, None, ('set by the callers of ' + va(v, q) if 'SUB' in kinds or 'JTAB' in kinds or any(x.startswith('VEC') for x in kinds)
                                    else 'no straight way in front of ' + va(v, q))
            ptxt = norm(p_)
            mi = re.fullmatch(r'MOV (\w+),#0?([0-9A-F]+)H', ptxt)
            if mi and canon(mi.group(1)) == reg:
                n = int(mi.group(2), 16)
                if loop:
                    return (1 << shift), n << shift, (f'{n} ... 1' + (f', times {1 << shift}' if shift else '')
                                                      + f' (loop {va(v, loop[0])}-{loop[1]:04X}, loaded at {va(v, p_)})')
                return n, n, f'{n} (loaded at {va(v, p_)})'
            mc = re.fullmatch(r'MOV A,!?0?([0-9A-F]{4})H', ptxt)
            if mc and reg == 'A' and not loop:
                cell = int(mc.group(1), 16)
                cb = self.compare_bound(prev, cell)
                if cb:
                    return 0, cb[0] - 1, f'0 ... {cb[0] - 1} (the cell {cell:04X}: {cb[1]})'
                return None, None, f'the cell {cell:04X}, loaded at {va(v, p_)}; no compare bounds its stores'
            if self.may_change(ptxt, reg):
                return None, None, f'computed at {va(v, p_)} ({ptxt})'
            q = p_
        return None, None, 'no load found within 60 instructions'

    def same_index_tables(self, prev, cell, k):
        """Byte tables read with the index (cell) - k: `MOV A,cell ; SUB A,#k ; [a call that leaves A alone] ; MOV
        A,table[A]` or `MOV A,[HL+A]` with HL loaded by the callers. {(view, address): evidence}"""
        out = {}
        head = re.compile(r'^MOV\s+A,!?0?%04XH$' % cell)
        for v in VIEWS:
            for pc in sorted(self.code[v]):
                if not head.match(self.tab[v][pc][2]):
                    continue
                q = pc + self.code[v][pc]
                kk = 0
                for _ in range(4):
                    if q not in self.code[v] or self.labels[v].get(q):
                        break
                    txt = self.tab[v][q][2]
                    m = re.match(r'^SUB\s+A,#0?([0-9A-F]+)H$', txt)
                    mc = re.match(r'^CALL\s+!0?([0-9A-F]{4})H$', txt)
                    mt = re.match(r'^MOV\s+A,0?([0-9A-F]{4})H\[A\]$', txt)
                    if m:
                        kk = int(m.group(1), 16)
                    elif mc:
                        sub = (self.rom_view(v, int(mc.group(1), 16)), int(mc.group(1), 16))
                        body = [self.tab[bv][b][2] for bv, b in self.members(*sub)] if sub[1] in self.code[sub[0]] else ['?']
                        if not all(self.keeps_a(t_) or t_ == 'RET' for t_ in body):
                            break
                    elif kk == k and (mt or txt == 'MOV     A,[HL+A]'):
                        st = self.state[v][q]
                        if mt:
                            bases = [(int(mt.group(1), 16), va(v, q))]
                        else:
                            sub = self.sub_of(v, q)
                            bases = []
                            for cv, c in sorted(x for x in self.xref[v][sub] if ('c', v, sub) in self.succ.get(x, ())) if sub else []:
                                ld = self.imm_loads(prev, cv, c, 'HL')
                                if ld:
                                    bases.append((ld['HL'][0], f'{va(v, q)} with HL from {va(cv, ld["HL"][1])}'))
                        for b, ev in bases:
                            tv = self.target_view(v, q, b, st)[0]
                            if tv:
                                out[(tv, b)] = ev
                        break
                    elif not self.keeps_a(txt):
                        break
                    q += self.code[v][q]
        return out

    def bound_tables(self):
        """The count of an indexed jump table from the range of its index:
        an index compared against n before the only store of its cell; or byte tables read with the same index, whose
        distance is the most the index can be."""
        prev = self.prev_map()
        new = False
        for key, tb in sorted(self.tables.items()):
            again = tb.count is not None and getattr(tb, 'rule', None) == 'P'     # said again once everything is traced
            if (tb.count is not None and not again) or tb.kind != 'indexed' or not tb.callers:
                continue
            idx = {self.index_of(prev, cv, at) for cv, at in tb.callers}
            if len(idx) != 1 or None in idx:
                continue
            cell, k = idx.pop()
            cb = None if again else self.compare_bound(prev, cell)
            if cb and cb[0] > k:
                tb.count, tb.count_ev = cb[0] - k, f'[F] index ({cell:04X})' + (f' - {k:02X}H' if k else '') + f' is below {cb[0] - k:02X}H: {cb[1]}'
                new = True
                continue
            same = self.same_index_tables(prev, cell, k)
            byv = collections.defaultdict(list)
            for (tv, b), ev in same.items():
                byv[tv].append(b)
            gaps = [(b2 - b1, tv, b1, b2) for tv, bs in byv.items() for b1, b2 in zip(sorted(bs), sorted(bs)[1:])]
            if gaps:
                g, tv, b1, b2 = min(gaps)
                if again and g != tb.count:
                    self.issue(('tblgap',) + key, f'table {va(*key)}: taken as {tb.count} words, the tables with the same index now say {g}')
                    continue
                new = new or not again
                tb.count, tb.rule = g, 'P'
                tb.count_ev = (f'[F] at most {g:02X}H: the index ({cell:04X}) - {k:02X}H also reads the byte tables '
                               + ', '.join(f'{va(*x)} ({ev})' for x, ev in sorted(same.items()))
                               + f'; {va(tv, b1)} and {va(tv, b2)} are {g:02X}H apart. The index is not compared against a bound '
                               'anywhere; that all words are code addresses is checked')
                if again and tb.end:
                    tb.end = f'{tb.count} words: {tb.count_ev}'
        return new

    def grow_tables(self):
        """Give every table of unknown length one more word if nothing speaks against it (the others: all at once)."""
        grew = False
        for key in sorted(self.tables):
            t = self.tables[key]
            if t.end:
                continue
            v, base = t.v, VIEWS[t.v][1]
            want = t.count if t.count is not None else len(t.words) + 1
            while len(t.words) < want and not t.end:
                a = t.addr + 2 * len(t.words)
                why = self.word_free(t, a)
                if why:
                    t.end = why
                    break
                w = self.vword(v, a)
                k = 1
                if w == 0 and t.count is None:
                    # empty entries inside a table: only if a real entry follows before anything else begins
                    while self.word_free(t, a + 2 * k) is None and self.vword(v, a + 2 * k) == 0:
                        k += 1
                    if self.word_free(t, a + 2 * k) is not None or self.entry_ok(t, self.vword(v, a + 2 * k)):
                        t.end = f'{a:04X}: 0000 with no entry behind it'
                        break
                elif w != 0 or t.count is None:
                    why = self.entry_ok(t, w)
                    if why:
                        if t.count is not None:
                            self.issue(('tblword', v, a), f'table {va(v, t.addr)}: word {w:04X} at {a:04X} is no code address ({why})')
                        else:
                            t.end = f'{a:04X}: {w:04X} is no code address ({why})'
                            break
                for i in range(k):
                    self.take_word(t)
                grew = True
            if t.count is not None and len(t.words) == t.count and not t.end:
                t.end = f'{t.count} words: {t.count_ev}'
        return grew

    def word_free(self, t, a):
        v, base = t.v, VIEWS[t.v][1]
        if not self.in_view(v, a, 2):
            return f'{a:04X}: end of {v}'
        for x in (a, a + 1):
            if self.own[v][x - base] in (1, 2):
                return f'{x:04X}: traced code begins'
            if self.own[v][x - base] == 3 and not (t.addr <= x < t.addr + 2 * len(t.words)):
                return f'{x:04X}: another table begins'
            if x != t.addr and self.labels[v].get(x):
                return f'{x:04X}: {",".join(sorted(self.labels[v][x]))} begins'
            if any(ta <= x < ta + n for (tv, ta), (n, _) in self.text.items() if tv == v):
                return f'{x:04X}: text begins'
        return None

    def entry_ok(self, t, w):
        tv = self.rom_view(t.v, w) if w < 0x8000 or (t.v in ('B4', 'B6') and w < 0xc000) else None
        if tv is None:
            return 'not in the ROM as this table sees it'
        if w in self.code[tv]:
            return None
        if (tv, w) in self.rejected:
            return self.rejected[(tv, w)][0]
        return self.probe(tv, w)

    def take_word(self, t):
        v, base = t.v, VIEWS[t.v][1]
        a = t.addr + 2 * len(t.words)
        w = self.vword(v, a)
        t.words.append(w)
        self.own[v][a - base] = self.own[v][a + 1 - base] = 3
        if w == 0:
            return
        tv = self.rom_view(v, w)
        for site in t.sites:
            sv, spc = site
            mnem = self.sites[site].split()[0] if site in self.sites else 'CALL'
            self.xref[tv][w].add((v, a))
            self.succ[site].add(('c' if mnem == 'CALL' else 'j', tv, w))
            self.site_targets[site].setdefault((tv, w), f'[F] table {va(v, t.addr)}')
            self.add_entry(tv, w, 'JTAB', self.state[sv].get(spc, TOPS), self.root[sv].get(spc, '?'))

    # ---- text: where do the pointer and the length at a print primitive come from? ------------------------------
    HL_NAMES = ('HL', 'L', 'H', '0FEFEH', '0FEFFH')           # HL is FEFE / FEFF in register bank 0

    def writes(self, txt, what):
        """Does the instruction write `what` ('HL', 'R2' or a cell address as int)?"""
        mnem = txt.split()[0]
        ops = txt[len(mnem):].strip()
        p = ops.split(',')
        if mnem in COND and mnem != 'DBNZ' or mnem in ('CMP', 'CMPW', 'PUSH', 'BR', 'CALL', 'CALLF', 'RET', 'RETI'):
            return False
        if what == 'HL':
            return p[0] in self.HL_NAMES or '[HL+]' in ops or '[HL-]' in ops or (mnem in ('XCH', 'XCHW', 'POP') and 'HL' in p) \
                or mnem == 'SEL'
        if what == 'R2':
            return p[0] in ('R2', 'C', 'BC', 'RP1', '0FEF2H') or (mnem in ('XCH', 'XCHW', 'POP') and ('BC' in p or 'RP1' in p or 'R2' in p)) \
                or mnem in ('SEL', 'MOVBK', 'MOVM', 'CMPBK', 'CMPM', 'XCHBK', 'XCHM', 'CMPBKE', 'CMPBKNE', 'CMPME', 'CMPMNE')
        return bool(re.match(r'^!?0?%04XH$' % what, p[0]))

    def preds(self):
        pr = collections.defaultdict(list)
        for x, edges in self.succ.items():
            for k, tv, t in edges:
                pr[(tv, t)].append((k, x))
        return pr

    def reach_len(self, pr, prev, site, what, limit=600):
        """Byte values (a length in R2 or in a cell): definitions of `what` that reach the instruction `site`, over all paths backwards (into the callers when a
        subroutine entry is reached): [(kind, value, (view, pc), indexed, bytes read through [HL+])]. kinds:
        imm (MOVW HL,#n / MOV cell,#n / ADDW HL,#n), cell (HL loaded from a 16-bit cell), wtab (HL from a word table),
        mem (the cell loaded from [HL+]: a record), ? (anything else)."""
        out, seen = [], set()
        todo = [(site, False, 0)]
        while todo:
            y, idx, hdr = todo.pop()
            if (y, idx, hdr) in seen:
                continue
            seen.add((y, idx, hdr))
            if len(seen) > limit:
                return [('?', None, site, False, 0)]
            ps = pr.get(y, [])
            if not ps:
                out.append(('?', None, y, idx, hdr))
            for k, x in ps:
                v, pc = x
                txt = self.tab[v][pc][2]
                mnem = txt.split()[0]
                ops = txt[len(mnem):].strip()
                if k == 'c':                                   # y is a subroutine's entry: the value at the call
                    todo.append((x, idx, hdr))
                    continue
                if mnem in CALLS:                              # came back from a call: does what it reaches write it?
                    cs = [(tv, t) for kk, tv, t in self.succ[x] if kk == 'c']
                    if not cs or any(self.writes(self.tab[bv][b][2], what) for c in cs for bv, b in self.reach_subs(c)):
                        out.append(('?', None, x, idx, hdr))
                    else:
                        todo.append((x, idx, hdr))
                    continue
                if not self.writes(txt, what):
                    todo.append((x, idx, hdr))
                    continue
                m = re.match(r'^(MOVW?|ADDW)\s+(\S+),#0?([0-9A-F]+)H$', txt)
                if what == 'HL':
                    if m and m.group(2) in ('HL', '0FEFEH') and m.group(1) in ('MOVW', 'ADDW'):
                        out.append(('imm', int(m.group(3), 16), x, idx or m.group(1) == 'ADDW', hdr))
                    elif re.match(r'^MOVW\s+(HL|0FEFEH),!?0?[0-9A-F]{4}H$', txt):
                        out.append(('cell', int(re.search(r'0?([0-9A-F]{4})H$', txt).group(1), 16), x, idx, hdr))
                    elif txt in ('MOV     L,R1', 'MOV     H,R1'):
                        q = prev[v].get(pc)
                        mt = re.match(r'^MOV\s+A,0?([0-9A-F]{4})H\[B\]$', self.tab[v][q][2]) if q is not None else None
                        if mt:
                            out.append(('wtab', int(mt.group(1), 16) - (txt[8] == 'H'), x, idx, hdr))
                        else:
                            todo.append((x, True, hdr))        # part of an index computation
                    elif '[HL+]' in ops and mnem == 'MOV' and ops.startswith('A,'):
                        todo.append((x, idx, hdr + 1))          # a header byte read through the pointer
                    elif mnem in ('ADD', 'ADDC', 'ADDW', 'SHLW', 'SHL', 'SUB', 'SUBC', 'SUBW', 'MOVW', 'MOV') and mnem != 'SEL' \
                            and not ('[HL' in ops) and not (mnem in ('MOVW', 'MOV') and ops.split(',')[0] in ('HL', '0FEFEH')):
                        todo.append((x, True, hdr))            # HL changed by arithmetic: an index
                    else:
                        out.append(('?', None, x, idx, hdr))
                else:
                    if m and m.group(1) == 'MOV':
                        out.append(('imm', int(m.group(3), 16), x, idx, hdr))
                    elif mnem == 'MOV' and ops.endswith(',A') and what != 'R2':
                        q = prev[v].get(pc)
                        out.append(('mem' if q is not None and self.tab[v][q][2] == 'MOV     A,[HL+]' else '?', None, x, idx, hdr))
                    else:
                        out.append(('?', None, x, idx, hdr))
        return out

    def reach_subs(self, c):
        """All instructions a call of subroutine c can execute (c and what it calls)."""
        if c not in self.rsubs:
            seen, todo, ins = set(), [c], set()
            while todo:
                x = todo.pop()
                if x in seen or x[1] not in self.code[x[0]]:
                    continue
                seen.add(x)
                mc = getattr(self, 'mcache', None)
                if mc is None:
                    ms = self.members(*x)
                else:
                    if x not in mc:
                        mc[x] = self.members(*x)
                    ms = mc[x]
                for y in ms:
                    ins.add(y)
                    todo += [(tv, t) for k, tv, t in self.succ[y] if k == 'c']
            self.rsubs[c] = ins
        return self.rsubs[c]

    # ---- pointers: which values are used as addresses? ----------------------------------------------------------
    # A tracked location is ('reg', pair) in the register bank of the instruction looked at, or ('mem', address) for a
    # word of internal RAM (a saddrp cell, or a register of another bank). Manual 3.2.2: bank b lies at FE80 + (7 - b) * 16.
    PAIRS = ('RP0', 'RP1', 'RP2', 'RP3', 'VP', 'UP', 'DE', 'HL')
    PAIR_OF = {'AX': 'RP0', 'RP0': 'RP0', 'BC': 'RP1', 'RP1': 'RP1', 'RP2': 'RP2', 'RP3': 'RP3', 'VP': 'VP', 'RP4': 'VP',
               'UP': 'UP', 'RP5': 'UP', 'DE': 'DE', 'RP6': 'DE', 'HL': 'HL', 'RP7': 'HL'}
    BYTE_OF = {'X': ('RP0', 0), 'R0': ('RP0', 0), 'A': ('RP0', 1), 'R1': ('RP0', 1), 'C': ('RP1', 0), 'R2': ('RP1', 0),
               'B': ('RP1', 1), 'R3': ('RP1', 1), 'R4': ('RP2', 0), 'R5': ('RP2', 1), 'R6': ('RP3', 0), 'R7': ('RP3', 1),
               'VPL': ('VP', 0), 'R8': ('VP', 0), 'VPH': ('VP', 1), 'R9': ('VP', 1), 'UPL': ('UP', 0), 'R10': ('UP', 0),
               'UPH': ('UP', 1), 'R11': ('UP', 1), 'E': ('DE', 0), 'R12': ('DE', 0), 'D': ('DE', 1), 'R13': ('DE', 1),
               'L': ('HL', 0), 'R14': ('HL', 0), 'H': ('HL', 1), 'R15': ('HL', 1)}
    WORD_MNEM = ('MOVW', 'ADDW', 'SUBW', 'CMPW', 'INCW', 'DECW', 'XCHW', 'SHLW', 'SHRW', 'MULUW', 'DIVUX', 'PUSH', 'POP')
    NO_WRITE = ('CMP', 'CMPW', 'PUSH', 'BT', 'BF', 'DI', 'EI', 'NOP', 'RET', 'RETI', 'BR', 'CALL', 'CALLF', 'CALLT')
    ADDITIVE = ('ADD', 'ADDC', 'SUB', 'SUBC', 'INC', 'DEC', 'INCW', 'DECW')
    # a word these produce is a computed number (a product, a quotient, a shifted or masked value), not an address
    SCALING = ('SHL', 'SHR', 'SHLW', 'SHRW', 'ROL', 'ROR', 'ROLC', 'RORC', 'AND', 'OR', 'XOR')
    RE_SADDR_OP = re.compile(r'^0?(F[EF][0-9A-F]{2})H$')
    RE_BRACKET = re.compile(r'\[(\w+)([+-])?(?:[+-]?\w+)?\]')

    def bank_states(self):
        """The register bank (RBS) before every instruction: 0 from the reset vector (PSW = 0000H after reset), unknown
        ('T') at every other vector (the bank of the code that was interrupted), n behind SEL RBn; met over all paths.
        Behind a call: the bank before it if nothing the subroutine can execute is a SEL; else the bank at the
        subroutine's RETs (met over them)."""
        # instructions from which a SEL can be reached without returning: a subroutine entered there may change the bank
        pr = collections.defaultdict(list)
        for x, edges in self.succ.items():
            for k, tv, t in edges:
                pr[(tv, t)].append(x)
        can, todo = set(), [(v, pc) for v in VIEWS for pc in self.code[v] if self.tab[v][pc][2].startswith('SEL')]
        while todo:
            x = todo.pop()
            if x not in can:
                can.add(x)
                todo += pr.get(x, [])
        mem = {}

        def has_sel(c):
            if c in can and c not in mem:
                mem[c] = self.members(*c)
            return c in can

        def meet(old, nb):
            return nb if old is None or old == nb else 'T'
        exits = {}                                       # subroutine with a SEL -> bank at its RETs
        for _ in range(20):
            st, todo = {}, []
            for v in VIEWS:
                for a, kinds in self.labels[v].items():
                    if a not in self.code[v]:
                        continue
                    if 'VEC00' in kinds and v == 'L':
                        st[(v, a)] = 0
                        todo.append((v, a))
                    elif any(k.startswith('VEC') or k in ('RAMVEC', 'ENTRY') for k in kinds):
                        st[(v, a)] = meet(st.get((v, a)), 'T')
                        todo.append((v, a))
            while todo:
                x = todo.pop()
                b = st[x]
                txt = self.tab[x[0]][x[1]][2]
                mnem = txt.split()[0]
                out = int(txt.split()[1][2:]) if mnem == 'SEL' else b
                cs = [(cv, c) for kk, cv, c in self.succ.get(x, ()) if kk == 'c'] if mnem in CALLS else []
                for k, tv, t in self.succ.get(x, ()):
                    y = (tv, t)
                    nb = b if k == 'c' else out
                    if k == 'f' and cs:
                        nb = None
                        for c in cs:
                            e = exits.get(c) if has_sel(c) else b
                            if e is None:
                                nb = None
                                break                    # the subroutine's exit bank is not known yet (next round)
                            nb = meet(nb, e)
                        if nb is None:
                            continue
                    new = meet(st.get(y), nb)
                    if new != st.get(y):
                        st[y] = new
                        todo.append(y)
            ex2 = {}
            for c, ms in mem.items():
                r = None
                for y in ms:
                    if self.tab[y[0]][y[1]][2].split()[0] == 'RET' and y in st:
                        r = meet(r, st[y])
                if r is not None:
                    ex2[c] = r
            if ex2 == exits:
                break
            exits = ex2
        return st

    def loc(self, op, word, b):
        """The storage an operand names: ('reg', pair), ('regb', pair, half), ('mem', addr) for a saddrp word, ('memb',
        addr) for a saddr byte; None for anything else. b = the register bank at the instruction, or 'T'."""
        if op in self.PAIR_OF:
            return ('reg', self.PAIR_OF[op])
        if op in self.BYTE_OF:
            return ('regb',) + self.BYTE_OF[op]
        m = self.RE_SADDR_OP.match(op)
        if not m:
            return None
        a = int(m.group(1), 16)
        if a >= 0xff00:
            return None
        if 0xfe80 <= a and b != 'T':
            lo = 0xfe80 + (7 - b) * 16
            if lo <= a < lo + 16:
                k = (a - lo) >> 1
                return ('reg', self.PAIRS[k]) if word else ('regb', self.PAIRS[k], (a - lo) & 1)
        return ('mem', a & ~1) if word else ('memb', a)

    def same_store(self, what, l, b):
        """Does the operand location l lie in the tracked word `what`? True / False / None (cannot be told: a register
        named by its saddr address where the bank is not known)."""
        if l is None:
            return False
        if what[0] == 'reg':
            if l[0] in ('reg', 'regb'):
                return l[1] == what[1]
            return None if b == 'T' and l[1] >= 0xfe80 else False
        if l[0] in ('mem', 'memb'):
            return (l[1] & ~1) == what[1]
        return None if b == 'T' and what[1] >= 0xfe80 else False

    def ptr_effect(self, x, what, b, prev):
        key = (x, what, b)
        if key not in self.pe_cache:
            self.pe_cache[key] = self.ptr_effect0(x, what, b, prev)
        return self.pe_cache[key]

    def ptr_effect0(self, x, what, b, prev):
        """What the instruction x does to the tracked word: None (nothing), or (kind, value):
        imm n: loaded with an immediate; copy l: loaded from the word l; add n: an immediate added; sum l: the word l
        added; idx: stepped or changed by byte arithmetic (still base + something); hdr: stepped by a read into A
        through it; wtab a: a byte loaded from the word table a; pop: restored from the stack; ? : anything else."""
        v, pc = x
        txt = self.tab[v][pc][2]
        mnem = txt.split()[0]
        ops = txt[len(mnem):].strip()
        p = ops.split(',') if ops else []
        word = mnem in self.WORD_MNEM
        # stepped through a bracket operand ([HL+], [DE-]) or by a string instruction
        for m in self.RE_BRACKET.finditer(ops):
            if m.group(2) and m.group(1) in self.PAIR_OF and what == ('reg', self.PAIR_OF[m.group(1)]):
                return ('hdr', None) if mnem == 'MOV' and p[0] == 'A' and m.group(2) == '+' else ('idx', None)
        string = mnem.startswith(('MOVBK', 'MOVM', 'CMPBK', 'CMPM', 'XCHBK', 'XCHM'))
        if string and what == ('reg', 'RP1'):
            return ('?', None)                              # C counts
        if mnem in COND and mnem != 'DBNZ' or mnem in self.NO_WRITE:
            return None
        if mnem == 'DBNZ':
            return ('?', None) if self.same_store(what, self.loc(p[0], False, b), b) is not False else None
        if mnem == 'POP':
            return ('pop', None) if any(self.same_store(what, self.loc(o, True, b), b) is not False for o in p) else None
        if mnem in ('MULU', 'MULUW', 'DIVUW', 'DIVUX'):
            hit = [('reg', 'RP0'), self.loc(p[0], mnem in ('MULUW', 'DIVUX'), b)] + ([('reg', 'DE')] if mnem == 'DIVUX' else [])
            return ('num', None) if any(self.same_store(what, l, b) is not False for l in hit) else None
        if mnem == 'SEL' or string or not p:
            return None
        if mnem in ('MOV1', 'AND1', 'OR1', 'XOR1', 'SET1', 'CLR1', 'NOT1', 'BTCLR', 'BFSET'):
            d = p[0].rsplit('.', 1)[0]
            if p[0] in ('CY', 'UF') or '.' not in p[0]:
                return None
            same = self.same_store(what, self.loc(d, False, b), b)
            return None if same is False else ('idx', None) if same else ('?', None)
        if mnem in ('XCH', 'XCHW'):
            l0, l1 = self.loc(p[0], word, b), self.loc(p[1], word, b)
            s0, s1 = self.same_store(what, l0, b), self.same_store(what, l1, b)
            if s0 is False and s1 is False:
                return None
            if word and s0 and l1 and l1[0] in ('reg', 'mem'):
                return ('copy', l1)
            if word and s1 and l0 and l0[0] in ('reg', 'mem'):
                return ('copy', l0)
            if not word and s0 and s1:
                return ('swap', None)                       # XCH A,R0: the two bytes of the tracked word change places
            return ('?', None)
        d = self.loc(p[0], word, b)
        if d is None:
            # a write through `!addr16` to a tracked cell
            m = re.match(r'^!0?([0-9A-F]{4})H$', p[0])
            if m and what[0] == 'mem' and (int(m.group(1), 16) & ~1) == what[1]:
                return ('?', None)
            return None
        same = self.same_store(what, d, b)
        if same is False:
            return None
        if same is None:
            return ('?', None)
        imm = re.match(r'^#0?([0-9A-F]+)H$', p[1]) if len(p) > 1 else None
        if d[0] in ('reg', 'mem'):                          # a word operation on the tracked word
            if mnem == 'MOVW':
                if imm:
                    return ('imm', int(imm.group(1), 16))
                src = self.loc(p[1], True, b)
                if src and src[0] in ('reg', 'mem'):
                    return ('copy', src)
                # a word read from a peripheral register (a timer, a counter, a capture register) is a number
                return ('num', None) if re.match(r'^[A-Z][A-Z0-9]*$', p[1]) and p[1] != 'SP' else ('?', None)
            if mnem in ('ADDW', 'SUBW'):
                if imm:
                    return ('add' if mnem == 'ADDW' else 'idx', int(imm.group(1), 16))
                src = self.loc(p[1], True, b)
                if mnem == 'ADDW' and src and src[0] in ('reg', 'mem'):
                    return ('sum', src)
                return ('idx', None)
            if mnem in ('INCW', 'DECW'):
                return ('idx', None)
            return ('num', None) if mnem in self.SCALING else ('?', None)
        # a byte operation on one half of the tracked word
        if mnem in self.ADDITIVE:
            return ('idx', None)
        half = d[2] if d[0] == 'regb' else d[1] & 1
        if mnem in self.SCALING:
            return ('num', None)
        if mnem == 'MOV' and imm and half == 1:
            n = int(imm.group(1), 16)
            return ('num', None) if n == 0 else ('hi', n)       # high byte 00: a byte value; else the page of a pointer
        wc = self.word_cell(x, d, half, prev)
        if wc is not None:
            return ('wcell', wc)
        if mnem == 'MOV' and p[1] in ('R1', 'A'):
            q = prev[v].get(pc)
            mt = re.match(r'^MOV\s+A,0?([0-9A-F]{4})H\[B\]$', self.tab[v][q][2]) if q is not None else None
            if mt:
                return ('wtab', int(mt.group(1), 16) - (d[2] if d[0] == 'regb' else d[1] & 1))
        return ('?', None)

    RE_BYTE_LOAD = re.compile(r'^MOV\s+A,(?:!0?([0-9A-F]{4})H|0?([0-9A-F]{4})H\[B\])$')

    def word_cell(self, x, d, half, prev):
        """The instruction x writes the high half of a pair (d) and completes a word that is loaded byte by byte from
        two adjacent memory cells: (address of the low byte, indexed by B) or None. Two forms are recognised, the cells
        absolute (c, c+1) or indexed by B (c[B], c+1[B]): the byte of c taken into X (an exchange or a move from A) and
        x loading the byte of c+1 into A, which completes AX; or each byte loaded into A and moved from A into its half
        of the pair, the low half first, x being the move into the high half."""
        v, pc = x
        if half != 1 or d[0] != 'regb':
            return None
        seq = [pc]
        for _ in range(4):
            q = prev[v].get(seq[-1])
            if q is None or self.labels[v].get(seq[-1]):
                break
            seq.append(q)
        txt = [' '.join(self.tab[v][q][2].split()) for q in seq]
        m0 = self.RE_BYTE_LOAD.match(self.tab[v][pc][2])
        if d[1] == 'RP0' and m0 and len(txt) >= 3 and txt[1] in ('XCH A,R0', 'MOV R0,R1'):
            m1 = self.RE_BYTE_LOAD.match(self.tab[v][seq[2]][2])
            if m1 and bool(m0.group(1)) == bool(m1.group(1)):
                hi, lo = int(m0.group(1) or m0.group(2), 16), int(m1.group(1) or m1.group(2), 16)
                if hi == lo + 1:
                    return (lo, not m0.group(1))
        names = {h: [n for n, (pp, hh) in self.BYTE_OF.items() if pp == d[1] and hh == h] for h in (0, 1)}
        if len(txt) >= 4 and txt[0].split()[0] == 'MOV' and txt[0].split()[1].split(',')[1] in ('R1', 'A') \
                and txt[2].split()[0] == 'MOV' and txt[2].split()[1].split(',') in [[n, s_] for n in names[0] for s_ in ('R1', 'A')]:
            m_hi, m_lo = self.RE_BYTE_LOAD.match(self.tab[v][seq[1]][2]), self.RE_BYTE_LOAD.match(self.tab[v][seq[3]][2])
            if m_hi and m_lo and bool(m_hi.group(1)) == bool(m_lo.group(1)):
                hi, lo = int(m_hi.group(1) or m_hi.group(2), 16), int(m_lo.group(1) or m_lo.group(2), 16)
                if hi == lo + 1:
                    return (lo, not m_hi.group(1))
        return None

    def in_frame(self, what, b):
        """The tracked word as it is named in register bank b: a cell that is a register of that bank becomes the register."""
        if what[0] == 'mem' and b != 'T' and 0 <= what[1] - (0xfe80 + (7 - b) * 16) < 16:
            return ('reg', self.PAIRS[(what[1] - (0xfe80 + (7 - b) * 16)) >> 1])
        return what

    def sub_writes(self, c, what):
        """Can a call of subroutine c change the tracked word (any instruction it or its callees can execute)?"""
        key = (c, what)
        if key not in self.subw:
            self.subw[key] = any(self.ptr_effect(y, self.in_frame(what, self.rbs.get(y, 'T')), self.rbs.get(y, 'T'), self.prev_cache)
                                 is not None for y in self.reach_subs(c))
        return self.subw[key]

    def ptr_reset(self, prev):
        """Before a series of reach() calls: the caches hold as long as the traced graph is the same."""
        gen = (sum(len(c) for c in self.code.values()), sum(len(e) for e in self.succ.values()))
        if getattr(self, 'ptr_gen', None) != gen:
            self.ptr_gen = gen
            self.rsubs = {}
            self.rbs = self.bank_states()
            self.subw, self.rets, self.pe_cache, self.ci_cache, self.mcache = {}, {}, {}, {}, {}
        self.prev_cache = prev

    def reach(self, pr, prev, site, what, limit=4000):
        """Definitions of the word `what` (('reg', pair) or ('mem', saddrp)) that reach the instruction `site`, over all
        paths backwards: into the callers at a subroutine entry, over a call that leaves it alone, through register
        copies, PUSH / POP pairs and cells. Returns [(kind, value, (view, pc), indexed, header bytes, path)]:
          imm    loaded with the immediate `value`
          add    the immediate `value` added (ADDW); the search goes on, so the same path may also give an imm
          wtab   a byte loaded from the word table `value` (MOV A,table[B] ; MOV L,R1)
          num    a computed number: a product, quotient, shifted or masked value, a byte with the high byte set to 00,
                 or a word read from a peripheral register (MOVW AX,TM0)
          hi     the high byte loaded with the immediate `value` (the page of a pointer built from bytes)
          wcell  loaded byte by byte from the two memory cells at `value` = (address, indexed by B): a pointer variable
          ?      anything else (loaded from memory, an entry without a predecessor)
        indexed: arithmetic lies between the definition and the use (the value is a base, not the address itself).
        path: the add instructions and the sides of register sums passed on the way."""
        out, seen = [], set()
        cells = []                                      # cells whose flow-sensitive search ended without a definition
        todo = [(site, what, False, 0, None, frozenset(), ())]

        def unknown(x, w, idx, hdr, path):
            out.append(('?', None, x, idx, hdr, path))
            if w[0] == 'mem':
                cells.append((w[1], idx, hdr, path))
        while todo:
            st = todo.pop()
            if st in seen:
                continue
            seen.add(st)
            if len(seen) > limit:
                out.append(('?', None, site, False, 0, frozenset()))
                break
            y, what, idx, hdr, skip, path, ctx = st
            ps = pr.get(y, [])
            if not ps:
                unknown(y, what, idx, hdr, path)
            for k, x in ps:
                v, pc = x
                txt = self.tab[v][pc][2]
                mnem = txt.split()[0]
                b = self.rbs.get(x, 'T')
                w = what
                if k == 'c':                               # y is a subroutine's entry: the value at the call
                    if skip is not None or w[0] == 'regsw':
                        unknown(x, w, idx, hdr, path)
                    elif not ctx:
                        todo.append((x, w, idx, hdr, None, path, ()))
                    elif ctx[-1] == x:                     # entered from behind this call: back to it only
                        todo.append((x, w, idx, hdr, None, path, ctx[:-1]))
                    continue
                if w[0] == 'regsw' and (mnem == 'SEL' or mnem in CALLS or skip is not None):
                    unknown(x, ('reg', w[1]), idx, hdr, path)
                    continue
                if mnem == 'SEL':                          # before it the tracked register belongs to another bank
                    n = int(txt.split()[1][2:])
                    if w[0] == 'reg':
                        w = ('mem', 0xfe80 + (7 - n) * 16 + 2 * self.PAIRS.index(w[1]))
                w = self.in_frame(w, b)
                if skip is not None:                       # looking for the PUSH that a POP on the way took the value from
                    regs = [self.loc(o, True, b) for o in txt[len(mnem):].strip().split(',')] if mnem in ('PUSH', 'POP') else []
                    if mnem == 'POP':
                        todo.append((x, w, idx, hdr, skip + len(regs), path, ctx))
                    elif mnem == 'PUSH':
                        if skip >= len(regs):
                            todo.append((x, w, idx, hdr, skip - len(regs), path, ctx))
                        elif skip == 0 and w in regs:
                            todo.append((x, w, idx, hdr, None, path, ctx))
                        else:
                            unknown(x, w, idx, hdr, path)
                    elif re.search(r'\bSP\b', txt) or mnem in ('RET', 'RETI'):
                        unknown(x, w, idx, hdr, path)
                    else:
                        todo.append((x, w, idx, hdr, skip, path, ctx))
                    continue
                if mnem in CALLS:                          # came back from a call: can what it reaches change the word?
                    cs = [(tv, t) for kk, tv, t in self.succ[x] if kk == 'c']
                    if not cs:
                        unknown(x, w, idx, hdr, path)
                    elif not any(self.sub_writes(c, w) for c in cs):
                        todo.append((x, w, idx, hdr, None, path, ctx))
                    elif len(ctx) >= 4:
                        unknown(x, w, idx, hdr, path)
                    else:                                  # into the subroutine, backwards from its RETs
                        for c in cs:
                            if c not in self.rets:
                                self.rets[c] = [r for r in self.members(*c) if self.tab[r[0]][r[1]][2].split()[0] == 'RET']
                            for r in self.rets[c]:
                                todo.append((r, w, idx, hdr, None, path, ctx + (x,)))
                    continue
                sw = w[0] == 'regsw'                       # the tracked pair with its two bytes exchanged (XCH A,R0)
                e = self.ptr_effect(x, ('reg', w[1]) if sw else w, b, prev)
                if e is None:
                    todo.append((x, w, idx, hdr, None, path, ctx))
                    continue
                kind, val = e
                if kind == 'swap':
                    todo.append((x, ('reg', w[1]) if sw else ('regsw', w[1]), idx, hdr, None, path, ctx))
                    continue
                if sw:
                    unknown(x, ('reg', w[1]), idx, hdr, path)
                    continue
                if kind == 'imm':
                    out.append(('imm', val, x, idx, hdr, path))
                elif kind == 'copy':
                    if val[0] == 'mem':                    # a cell that is only ever loaded with immediates holds one of them
                        if val[1] not in self.ci_cache:
                            self.ci_cache[val[1]] = self.cell_imms(val[1])
                        stores, other, taken = self.ci_cache[val[1]]
                        if stores and not other and not taken:
                            out += [('imm', n, sx, idx, hdr, path) for n, sx in stores]
                            continue
                    todo.append((x, val, idx, hdr, None, path, ctx))
                elif kind == 'add':
                    out.append(('add', val, x, True, hdr, path))
                    todo.append((x, w, True, hdr, None, path | {('add', x)}, ctx))
                elif kind == 'sum':
                    todo.append((x, w, True, hdr, None, path | {('sum', x, 0)}, ctx))
                    todo.append((x, val, True, hdr, None, path | {('sum', x, 1)}, ctx))
                elif kind == 'idx':
                    todo.append((x, w, True, hdr, None, path, ctx))
                elif kind == 'hdr':                        # in a loop this is stepping, not a record's header
                    todo.append((x, w, idx, hdr + 1, None, path, ctx) if hdr < 4 else (x, w, True, hdr, None, path, ctx))
                elif kind == 'wtab':
                    out.append(('wtab', val, x, idx, hdr, path))
                elif kind == 'pop':
                    todo.append((x, w, idx, hdr, 0, path, ctx))
                elif kind in ('num', 'hi', 'wcell'):
                    out.append((kind, val, x, idx, hdr, path))
                else:
                    unknown(x, w, idx, hdr, path)
        # a cell no path defines (set in one place, used from another, e.g. by an interrupt or the main loop): if
        # every write to it in the traced code is `MOVW cell,#n`, it holds one of those immediates
        self.reach_nodes = {st[0] for st in seen}
        for cell, idx, hdr, path in sorted(set(cells), key=str):
            if cell not in self.ci_cache:
                self.ci_cache[cell] = self.cell_imms(cell)
            stores, other, taken = self.ci_cache[cell]
            if stores and not other and not taken:
                out += [('imm', val, x, idx, hdr, path) for val, x in stores]
        return out

    def bases(self, defs, low_ok=False, write=False):
        """Which immediates of a reach() result are the address. A pointer is one base plus numbers, so on every path
        back from the use exactly one of the immediates that add up can be the base. The candidates of a path are the
        full load it ends in (imm), the ADDW immediates on it (and the word of an index operand), and the same for
        the other side wherever two registers are added (ADDW rp,rp). Of several candidates:
        - one below 0080H is not the base: 0000-007F are the CPU's vector and CALLT tables (manual 3.1), which no
          instruction reads as data (not applied in view E, where 0040 holds the slots: low_ok);
        - at a use that writes, one in the fixed ROM (0080-7FFF) is not the base: a pointer that is written through
          does not point into ROM.
        Both hold whether or not another candidate competes (a path the code never takes can leave such a value
        alone). If one candidate is left and everything else on the path is a number (num, or a candidate that was
        ruled out), it is the address; else nothing is decided for this path.
        Returns ([(value, (view, pc), indexed, header bytes)] addresses, [(value, (view, pc))] not decided,
        [(value, (view, pc))] ruled out (numbers), a rule was needed)."""
        info = {}
        for kind, val, x, idx, hdr, path in defs:
            if kind in ('imm', 'add'):
                info.setdefault(x, (val, idx or kind == 'add', hdr))
        terms = [d for d in defs if d[0] != 'add']
        side = collections.defaultdict(list)                # (sum instruction, side) -> terminals behind it
        for d in terms:
            for m in d[5]:
                if m[0] == 'sum':
                    side[(m[1], m[2])].append(d)

        def own(d):
            """(candidates of this path's own register chain, is its end a number or a candidate)"""
            adds = [m[1] for m in d[5] if m[0] == 'add']
            return adds + ([d[2]] if d[0] == 'imm' else []), d[0] in ('imm', 'num')
        good, bad, off, rule = set(), set(), set(), False
        for d in terms:
            # the other side of every register sum on the path ends in one of its terminals: each combination is a value
            combos = [own(d)]
            for m in d[5]:
                if m[0] == 'sum':
                    others = {(tuple(sorted(c2)), n2) for c2, n2 in (own(o) for o in side.get((m[1], 1 - m[2]), []))}
                    combos = [(c1 + list(c2), n1 and n2) for c1, n1 in combos for c2, n2 in others][:256] or combos
            for cand, numeric in combos:
                cand = sorted(set(cand))
                keep = [c for c in cand if (low_ok or info[c][0] >= 0x80) and not (write and 0x80 <= info[c][0] < 0x8000)]
                if len(keep) < len(cand):
                    rule = rule or len(cand) > 1
                    off.update(c for c in cand if c not in keep)
                    cand = keep
                if len(cand) == 1 and numeric:
                    good.add(cand[0])
                else:
                    bad.update(cand)
        good -= bad
        off -= good | bad
        return (sorted((info[c][0], c, info[c][1], info[c][2]) for c in good), sorted((info[c][0], c) for c in bad),
                sorted((info[c][0], c) for c in off), rule)

    RE_IDXOP = re.compile(r'(?<![#!$\w])(-?[0-9A-F]+)H?\[(HL|DE)\]')

    def index_floor(self, v, pc, reg):
        """The least value the index register reg (A or B) has at (v, pc), where the code right in front says so:
        (floor, (view, pc) of the test) or None. Only the plainest form: the instruction is entered from one place,
        the `BF reg.n,$x` directly in front of it falling through (BF branches when the bit is 0), so bit n is 1 and
        the register is at least 2**n."""
        p = self.prev_cache[v].get(pc)
        ps = self.pr_cache.get((v, pc), [])
        if p is None or len(ps) != 1 or ps[0][1] != (v, p):
            return None
        m = re.fullmatch(r'BF\s+(\w+)\.([0-7]),\S+', ' '.join(self.tab[v][p][2].split()))
        if not m:
            return None
        l = self.loc(m.group(1), False, self.rbs.get((v, p), 'T'))
        if l != ('regb',) + self.BYTE_OF[reg]:
            return None
        return 1 << int(m.group(2)), (v, p)

    def address_uses(self):
        """Every place where traced code uses a register or a saddrp cell as an address:
        [((view, pc), tracked word, index-mode word or None, the use writes)]. Manual 10.4 / 10.5: register indirect, base, base index
        and index operands, memory indirect [saddrp], the string instructions (their operands are written [DE+],[HL+]),
        BR / CALL through a register."""
        uses = []
        for v in VIEWS:
            for pc in sorted(self.code[v]):
                txt = self.tab[v][pc][2]
                mnem = txt.split()[0]
                ops = txt[len(mnem):].strip()
                b = self.rbs.get((v, pc), 'T')
                first = ops.split(',')[0]
                rd = mnem.startswith(('CMP', 'BT', 'BF')) or mnem in ('BR', 'CALL')      # the operand is only read
                for m in self.RE_BRACKET.finditer(ops):
                    l = self.loc(m.group(1), True, b)
                    if l and l[0] in ('reg', 'mem'):
                        wr = not rd and (m.group(0) in first or mnem.startswith('XCH'))
                        uses.append(((v, pc), l, None, wr))
                m = self.RE_IDXOP.search(ops)
                if m:
                    uses.append(((v, pc), ('reg', m.group(2)), int(m.group(1), 16), not rd and (m.group(0) in first or mnem.startswith('XCH'))))
                if mnem in ('BR', 'CALL') and ops in self.PAIR_OF:
                    uses.append(((v, pc), ('reg', self.PAIR_OF[ops]), None, False))
        return uses

    def find_addresses(self):
        """Which immediates are addresses: reach() from every address use.
          addr       (view, pc) -> (value, [(use, is a base)]): the immediate of this instruction (or the word of its
                     index operand) is an address [F]
          addr_open  (view, pc) -> (value, [uses]): one of several immediates that add up to an address; not decided
          addr_off   (view, pc) -> (value, [uses]): an offset added to a pointer (a number, with the use as evidence)
          addr_rule  instructions where the 0080H rule decided
          hi_bytes   (view, pc) -> (byte, [uses]): MOV r,#byte that loads the high byte of a pointer
          wtab_use   word table address -> [(use, instruction)]: tables whose words are loaded into a pointer
          ptr_unres  [(use, word)]: uses whose pointer comes from nothing the code spells out (RAM, computed)"""
        pr, prev = self.preds(), self.prev_map()
        self.ptr_reset(prev)
        self.pr_cache = pr
        self.addr, self.addr_open, self.addr_off, self.addr_rule = {}, {}, {}, set()
        self.hi_bytes, self.wtab_use, self.ptr_unres = {}, collections.defaultdict(list), []
        good_all, bad_all, off_all = collections.defaultdict(list), collections.defaultdict(list), collections.defaultdict(list)
        vals = {}
        cell_uses = collections.defaultdict(list)       # (cell, indexed) -> uses of the pointer loaded from it
        self.cell_ev = {}                               # immediate -> (cell, store): an address because it is stored there
        self.use_nodes = collections.defaultdict(set)   # use -> the instructions a value passes on its way to it
        for site, what, word, write in self.address_uses():
            defs = self.reach(pr, prev, site, what)
            self.use_nodes[site] |= self.reach_nodes
            if word is not None:        # word[HL]: the word is one more summand, as if added just before the use
                defs = [(k, val, x, True, h, pth | {('add', site)}) for k, val, x, i, h, pth in defs] \
                    + [('add', word & 0xffff, site, True, 0, frozenset())]
            good, bad, off, rule = self.bases(defs, low_ok=site[0] == 'E', write=write)
            for val, x, idx, hdr in good:
                good_all[x].append((site, idx))
                vals[x] = val
                if rule:
                    self.addr_rule.add(x)
            for val, x in bad:
                bad_all[x].append(site)
                vals[x] = val
            for val, x in off:
                off_all[x].append(site)
                vals[x] = val
            for d in defs:
                if d[0] == 'wcell' and d[1][0] < 0xc000:   # the two bytes come out of ROM: a table of addresses
                    self.wtab_use[d[1][0]].append((site, d[2]))
                elif d[0] == 'wcell':
                    cell_uses[d[1]].append(site)
                if d[0] == 'wtab':
                    self.wtab_use[d[1]].append((site, d[2]))
                elif d[0] == 'hi':
                    self.hi_bytes.setdefault(d[2], (d[1], []))[1].append(site)
            if not good and not bad:
                self.ptr_unres.append((site, what))
        # pointer variables: cells whose two bytes are loaded into a pointer that is used as an address. What is stored
        # into them is an address too: at the store of the high byte (MOV !c+1,A with the low byte stored next to it,
        # one XCH A,R0 or MOV A,R0 between the two) AX is the word.
        self.ptr_cells = dict(cell_uses)

        def store_text(a, ixd):
            num = ('0' if a >= 0xa000 else '') + '%04XH' % a
            return 'MOV %s[B],A' % num if ixd else 'MOV !%s,A' % num
        for (cell, ixd), uses in sorted(cell_uses.items()):
            for v in VIEWS:
                for pc in sorted(self.code[v]):
                    txt = ' '.join(self.tab[v][pc][2].split())
                    if txt != store_text(cell + 1, ixd):
                        continue
                    lo = store_text(cell, ixd)
                    ok = False
                    for step in (prev[v], {a: b_ for b_, a in prev[v].items()}):
                        q, between = step.get(pc), []
                        for _ in range(3):
                            if q is None:
                                break
                            t2 = ' '.join(self.tab[v][q][2].split())
                            if t2 == lo:
                                ok = ok or between in (['XCH A,R0'], ['MOV A,R0'])
                                break
                            between.append(t2)
                            q = step.get(q)
                    if not ok:
                        continue
                    defs = self.reach(pr, prev, (v, pc), ('reg', 'RP0'))
                    good, bad, off, rule = self.bases(defs, low_ok=v == 'E')
                    for val, x, idx, hdr in good:
                        good_all[x] += [(u, idx) for u in uses]
                        vals[x] = val
                        self.cell_ev[x] = (cell, (v, pc))
                    for val, x in bad:
                        bad_all[x] += uses
                        vals[x] = val
        self.word_tables()
        for x, uses in good_all.items():
            self.addr[x] = (vals[x], uses)
        for x, uses in bad_all.items():
            if x not in self.addr:
                self.addr_open[x] = (vals[x], uses)
        for x, uses in off_all.items():
            if x not in self.addr and x not in self.addr_open:
                self.addr_off[x] = (vals[x], uses)

    def word_tables(self):
        """Tables whose words are loaded into a pointer that is then used as an address (wtab_use): the words are ROM
        addresses. wtabs: (view, address) -> ([words], evidence, why it ends). A table ends where a label stands - in
        particular where the lowest thing one of its own words points at begins - or where code or another table
        begins; a word that is no address of this ROM ends it too and is reported."""
        self.wtabs = {}
        for addr, us in sorted(self.wtab_use.items()):
            site, x = us[0]
            v = self.rom_view(x[0], addr)
            if (v, addr) in self.tables or (v, addr) in self.ptrtabs or not self.in_view(v, addr, 2):
                continue
            base = VIEWS[v][1]
            words, end = [], None
            while end is None:
                a = addr + 2 * len(words)
                for y in (a, a + 1):
                    if not self.in_view(v, y) or self.own[v][y - base]:
                        end = f'{y:04X}: code or another table begins'
                    elif y != addr and self.labels[v].get(y):
                        end = f'{y:04X}: a label ({",".join(sorted(self.labels[v][y]))}), the lowest address a word of the table points at or another reference'
                    if end:
                        break
                if end:
                    break
                w = self.vword(v, a)
                tv = self.rom_view(v, w)
                if w and not (0x80 <= w < 0xc000 and self.in_view(tv, w)):
                    end = f'{a:04X}: {w:04X} is no ROM address'
                    self.issue(('wtab', v, addr), f'word table {va(v, addr)}: ends at {end} [O]')
                    break
                words.append(w)
                if w:
                    self.labels[tv][w].add('DATA')
                    self.xref[tv][w].add((v, a))
            self.labels[v][addr].add('WTAB')
            for i in range(2 * len(words)):
                self.own[v][addr - base + i] = 3
            ev = (f'[F] words loaded into a pointer at {va(*x)} (MOV A,{addr:04X}H[B] ; MOV L,R1 / H), used as an address at '
                  + ', '.join(sorted({va(*s_) for s_, _ in us})[:3]))
            self.wtabs[(v, addr)] = (words, ev, end)

    def ports_between(self, x, u, limit=40000):
        """The port state at the use u for a value loaded at x: the state at x carried forward along the paths on which
        the value travels from x to u (the instructions reach() passed going back from u: through the subroutines
        entered on the way, over the calls that leave the value alone, back to the callers where the subroutine of x
        returns before the use). Needed where the merged state at u says nothing because the use sits in a shared
        subroutine, or where the bank is selected between the load and the use."""
        pr = self.pr_cache
        back = self.use_nodes.get(u, set()) | {x, u}
        if x not in self.use_nodes.get(u, ()) and not any(x == p for y in back for k, p in pr.get(y, ())):
            return BOT
        # Besides the ports the walk carries the byte registers and saddr bytes that hold an immediate (MOV r,#n), so
        # that `OR P0,r` / `MOV P0,r` with such a byte counts like the immediate (bank from a register: 39E1).
        st = {x: (self.state[x[0]][x[1]], frozenset())}
        entered = collections.defaultdict(set)          # subroutine entry -> the calls it was entered from on this walk
        owner = {}
        todo = [x]
        n = 0

        def halves(l):
            if l is None:
                return []
            if l[0] == 'reg':
                return [('regb', l[1], 0), ('regb', l[1], 1)]
            if l[0] == 'mem':
                return [('memb', l[1]), ('memb', l[1] + 1)]
            return [l]
        while todo and n < 4 * limit:
            y = todo.pop()
            n += 1
            S, K = st[y]
            if y == u:
                continue
            d = self.decode(*y)
            mnem, ops = d[1], d[2]
            p = ops.split(',') if ops else []
            b = self.rbs.get(y, 'T')
            consts = dict(K)
            xops = ops
            if mnem in ('OR', 'AND', 'MOV') and len(p) == 2 and p[0] == 'P0' and not p[1].startswith('#'):
                l = self.loc(p[1], False, b)
                if l in consts:
                    xops = 'P0,#0%02XH' % consts[l]
            fall, taken = self.xfer(mnem, xops, S)
            # the byte constants behind the instruction
            word = mnem in self.WORD_MNEM
            imm = re.match(r'^#0?([0-9A-F]{1,2})H$', p[1]) if len(p) == 2 else None
            dest = self.loc(p[0], word, b) if p else None
            if mnem in CALLS or mnem == 'SEL' or (b == 'T' and consts):
                consts = {}
            elif mnem == 'MOV' and imm and dest and dest[0] in ('regb', 'memb'):
                consts[dest] = int(imm.group(1), 16)
            elif mnem not in self.NO_WRITE and not (mnem in COND and mnem != 'DBNZ'):
                kill = halves(dest)
                if mnem in ('XCH', 'XCHW', 'POP') or mnem.startswith(('MOVBK', 'MOVM', 'CMPBK', 'CMPM', 'XCHBK', 'XCHM')):
                    kill += [h for o in p for h in halves(self.loc(o, word, b))] + halves(('reg', 'RP1')) + halves(('reg', 'DE')) + halves(('reg', 'HL'))
                if mnem in ('MULU', 'MULUW', 'DIVUW', 'DIVUX'):
                    kill += halves(('reg', 'RP0')) + halves(('reg', 'DE'))
                for m in self.RE_BRACKET.finditer(ops):
                    if m.group(2):
                        kill += halves(self.loc(m.group(1), True, b))
                for h in kill:
                    consts.pop(h, None)
            K2 = frozenset(consts.items())
            nxt = []
            if mnem in ('RET', 'RETI'):
                sub = owner.get(y)
                if sub is not None:
                    calls = entered[sub]
                else:                                   # the walk began inside this subroutine: back to every caller
                    a = self.sub_of(*y)
                    calls = [c for k, c in pr.get((y[0], a), ()) if k == 'c'] if a is not None else []
                for c in calls:
                    for k, tv, tg in self.succ.get(c, ()):
                        if k == 'f':
                            nxt.append(((tv, tg), S, owner.get(c), K))
            else:
                if mnem in CALLS:
                    over, _ = self.call_effect(self, y, taken)
                for k, tv, tg in self.succ.get(y, ()):
                    if k == 'c':
                        if (tv, tg) in back:
                            entered[(tv, tg)].add(y)
                            nxt.append(((tv, tg), taken, (tv, tg), K))
                    elif k == 'f':
                        nxt.append(((tv, tg), over if mnem in CALLS else fall, owner.get(y), K2))
                    else:
                        nxt.append(((tv, tg), taken, owner.get(y), K2))
            for z, ns, ow, kz in nxt:
                if z not in back:
                    continue
                if ow is not None:
                    owner.setdefault(z, ow)
                old = st.get(z)
                new = (ns, kz) if old is None else (meetS(old[0], ns), old[1] & kz)
                if new != old:
                    st[z] = new
                    todo.append(z)
        return ports(st[u][0]) if u in st else BOT

    def add_text(self, v, a, n, ev, hdr=0):
        """A text of n bytes (after hdr header bytes) at (v, a), if the bytes are free. True if it is new."""
        base = VIEWS[v][1]
        n += hdr
        if not self.in_view(v, a, n) or n <= hdr:
            return False
        if any(self.own[v][a - base + i] for i in range(n)):
            self.issue(('text', v, a), f'text {va(v, a)}+{n} overlaps code or a table ({ev})')
            return False
        for (tv, ta), (tn, _) in self.text.items():        # no two texts over the same bytes: keep the earlier one
            if tv == v and (ta, tn) != (a, n) and ta < a + n and a < ta + tn:
                if not (ta <= a and a + n <= ta + tn):
                    self.issue(('text2', v, a), f'text {va(v, a)}+{n} overlaps the text {va(tv, ta)}+{tn} ({ev})')
                return False
        if (v, a) in self.text and self.text[(v, a)][0] >= n:
            return False
        self.text[(v, a)] = (n, ev)
        self.texthdr[(v, a)] = hdr
        self.labels[v][a].add('TEXT')
        return True

    def find_text(self):
        """Text [F]: bytes a print primitive (self.sigs) takes out of the ROM. The pointer and the length at each call
        are followed back over all paths: to immediates (a text), through a pointer cell to its stores, through
        [HL+] reads to a record (header bytes, then the text), through a word table to its words, through index
        arithmetic to the base of an array."""
        if not self.sigs:
            return False
        pr, prev = self.preds(), self.prev_map()
        new = False
        self.ptr_reset(prev)
        if getattr(self, 'text_gen', None) == self.ptr_gen:
            return False                                    # the graph is the one of the last search, which found nothing new
        for pv, pa, ptr, ln in self.sigs:
            lnw = int(ln.strip('()'), 16) if ln.startswith('(') else ln
            for site in sorted(x for k, x in pr.get((pv, pa), []) if k == 'c'):
                v, pc = site
                st = self.state[v][pc]
                lens = self.reach_len(pr, prev, site, lnw)
                defs = self.reach(pr, prev, site, ('reg', self.PAIR_OF[ptr]))
                good = self.bases(defs)[0]
                flat = [('imm', val, x, idx, hdr) for val, x, idx, hdr in good] \
                    + [('wtab', d[1], d[2], d[3], d[4]) for d in defs if d[0] == 'wtab']
                lv = {d[1] for d in lens if d[0] == 'imm'}
                rec = any(d[0] == 'mem' for d in lens)
                if len(lv) != 1 and not rec:
                    continue                                   # the length is not one immediate (computed, or from RAM)
                n = lv.pop() if len(lv) == 1 and not rec else None
                for kind, val, x, idx, hdr in flat:
                    where = f'printed by {self.tab[v][pc][2].split()[0]} !{pa:04X}H at {va(v, pc)}'
                    if kind == 'wtab' and rec:
                        new |= self.ptr_table(x, val, hdr, where)
                        continue
                    if kind != 'imm' or val >= 0xc000:
                        continue
                    tv = self.target_view(x[0], x[1], val, st)[0] if val >= 0x8000 else self.rom_view(x[0], val)
                    if tv is None:
                        self.issue(('text', v, pc, val), f'{va(v, pc)}: text at {val:04X} in the window, bank unknown')
                        continue
                    if rec and hdr:
                        new |= self.add_record(tv, val, hdr, f'[F] record (header {hdr} bytes: position, length; then the text) {where}, HL = {val:04X}H at {va(*x)}')
                    elif n and idx:
                        new |= self.add_array(prev, tv, val, n, x, site, where)
                    elif n:
                        new |= self.add_text(tv, val, n, f'[F] {where}: HL = {val:04X}H at {va(*x)}, length {n}')
        if not new:
            self.text_gen = self.ptr_gen
        return new

    def cell_imms(self, cell):
        """Writes of a 16-bit cell over all traced code: ([(immediate, (view, pc))], other writes, address taken)."""
        stores, other, taken = [], [], False
        pat = re.compile(r'(?<![0-9A-F])0?%04XH' % cell)
        for v in VIEWS:
            for pc in self.code[v]:
                txt = self.tab[v][pc][2]
                if not pat.search(txt):
                    continue
                mnem = txt.split()[0]
                ops = txt[len(mnem):].strip().split(',')
                m = re.match(r'^MOVW?\s+!?0?%04XH,#0?([0-9A-F]+)H$' % cell, txt)
                if m:
                    stores.append((int(m.group(1), 16), (v, pc)))
                elif any(o.startswith('#') and pat.search(o) for o in ops):
                    taken = True
                elif pat.search(ops[0]) and mnem not in ('CMP', 'CMPW', 'BT', 'BF', 'PUSH') + tuple(COND):
                    other.append((v, pc))
        return stores, other, taken

    def add_record(self, v, a, hdr, ev):
        if not self.in_view(v, a, hdr + 1):
            return False
        n = self.img[v][a - VIEWS[v][1] + hdr - 1]              # the length is the last header byte
        pos = self.img[v][a - VIEWS[v][1]]
        if not 0 < n <= 80 or pos + n > 80:
            self.issue(('rec', v, a), f'{va(v, a)}: no text record (position {pos}, length {n}); {ev}')
            return False
        return self.add_text(v, a, n, ev, hdr)

    def ptr_table(self, x, addr, hdr, where):
        """A table of words that point at text records: read into HL by `MOV A,table[B] ; MOV L,R1` / `table+1`."""
        v = self.rom_view(x[0], addr)
        base = VIEWS[v][1]
        key = (v, addr)
        words = self.ptrtabs.setdefault(key, [])
        self.labels[v][addr].add('PTAB')
        ev0 = f'[F] words read into HL at {va(*x)} (MOV A,{addr:04X}H[B] / {addr + 1:04X}H[B]), each the address of a text record {where}'
        self.ptab_ev[key] = ev0
        new = False
        while True:
            a = addr + 2 * len(words)
            why = None
            for y in (a, a + 1):
                if not self.in_view(v, y) or self.own[v][y - base] in (1, 2) or (self.own[v][y - base] == 3 and y >= addr + 2 * len(words)):
                    why = f'{y:04X}: code or another table begins'
                elif y != addr and (self.labels[v].get(y) or (y in self.mem and y != addr + 1)):
                    why = f'{y:04X}: ' + (','.join(sorted(self.labels[v].get(y, []))) or 'an address the code reads') + ' begins'
                if why:
                    break
            if why:
                self.ptab_end[key] = why
                break
            w = self.vword(v, a)
            words.append(w)
            self.own[v][a - base] = self.own[v][a + 1 - base] = 3
            new = True
            if w not in (0x0000, 0xffff) and w < 0x8000:
                self.add_record(self.rom_view(v, w), w, hdr, f'[F] record (position, length, text) {where}; its address is word {len(words) - 1} of the table {va(v, addr)}')
                self.xref[self.rom_view(v, w)][w].add((v, a))
        return new

    def add_array(self, prev, v, base, n, x, site, where):
        """Texts of n bytes at base + n * index. The count comes from the index: the first `MOV A,cell` between the
        base's load and the print call, if that cell is bounded (a compare before its only store, or immediates only)."""
        key = (v, base)
        if key in self.arrays and self.arrays[key][1] is not None:
            return False
        cell = None
        q = x[1]
        for _ in range(12):                                     # the straight run from the base's load to the call
            q += self.code[x[0]].get(q, 0)
            if q not in self.code[x[0]] or q >= site[1] or x[0] != site[0]:
                break
            m = re.match(r'^MOV\s+A,!?0?([0-9A-F]{4})H$', self.tab[x[0]][q][2])
            if m:
                cell = int(m.group(1), 16)
                break
        count, how = None, 'the index is computed; its range is not read from the code'
        if cell is not None:
            cb = self.compare_bound(prev, cell)
            st, other, taken = self.users(cell)
            imms = [int(m.group(1), 16) for vv in VIEWS for pc in self.code[vv]
                    for m in [re.match(r'^MOV\s+!?0?%04XH,#0?([0-9A-F]+)H$' % cell, self.tab[vv][pc][2])] if m]
            if cb:
                count, how = cb[0], f'index ({cell:04X}) below {cb[0]:02X}H: {cb[1]}'
            elif imms and not st and not taken and len(other) == len(imms):
                count, how = max(imms) + 1, f'index ({cell:04X}) is only set to immediates, 0 to {max(imms):02X}H'
            else:
                how = f'index ({cell:04X}): no bound read from the code'
        b0 = VIEWS[v][1]
        fit = 0
        while (count is None and fit < 1) or (count is not None and fit < count):
            a = base + fit * n
            if not self.in_view(v, a, n) or any(self.own[v][a - b0 + i] for i in range(n)) or \
                    any(self.labels[v].get(a + i) for i in range(1 if a == base else 0, n)):
                break
            fit += 1
        if fit == 0:
            return False
        full = count is not None and fit == count
        ev = f'[F] array of {n}-byte texts, HL = {base:04X}H (at {va(*x)}) + {n} x index, {where}; '
        ev += (f'{fit} texts: {how}' if full else
               f'{fit} of them: {how}; traced code or a label follows' if count is not None else f'the first one only [O for the rest]: {how}')
        self.arrays[key] = (n, fit if count is not None else None, ev)
        if count is None:
            self.issue(('array',) + key, f'text array {va(v, base)} ({n} bytes each, {where}): {how}; only its first text is classed')
        new = False
        for i in range(fit):
            new |= self.add_text(v, base + i * n, n, ev if i == 0 else f'[F] text {i} of the array {va(v, base)}')
        return new

    def cpu_tables(self):
        """Vector table and CALLT table as the manual defines them; the defined vectors are the trace's entries."""
        base = VIEWS['L'][1]
        cw = self.cpu_words['L']
        for a in range(VEC_AREA[0], CALLT_AREA[1], 2):
            w = self.word(a)
            self.own['L'][a - base] = self.own['L'][a + 1 - base] = 3
            if a < VEC_AREA[1]:
                src = VECTORS.get(a)
                if src is None:
                    cw[a] = (w, None, 'vector %04X: no source in the manual' % a)
                else:
                    cw[a] = (w, w, 'vector %04X: %s' % (a, src))
            else:
                cw[a] = (w, None, 'CALLT [%02XH]' % a)
        self.labels['L'][VEC_AREA[0]].add('VECTORS')
        self.labels['L'][CALLT_AREA[0]].add('CALLT')
        for a, src in sorted(VECTORS.items()):
            w = self.word(a)
            if w >= 0x8000:
                self.issue(('vector', a), f'vector {a:04X} ({src}) = {w:04X}: not in the fixed ROM')
                continue
            self.labels['L'][w].add('VEC%02X' % a)
            self.xref['L'][w].add(('L', a))
            # RESET: PM0 = FFH (manual, SFR table), P0.4 is an input and R40 holds /EA high. The other vectors: the
            # table was read from the mask ROM, so /EA is high.
            self.todo.append(('L', w, S_of(EA_HIGH), 'vector %04X (%s)' % (a, src)))

    def ram_copies(self):
        """A `MOVBK [DE+],[HL+]` whose HL (in ROM), DE (in RAM, C000H and above) and R2 (the count n, 0 = 256) are set
        by immediates in the six instructions in front of it: n bytes of ROM that run or are read in RAM."""
        prev = self.prev_map()
        for v in VIEWS:
            for pc in sorted(self.code[v]):
                if self.tab[v][pc][2] != 'MOVBK   [DE+],[HL+]':
                    continue
                got = {}
                for q, qtxt in self.back(prev, v, pc, 6):
                    m = re.match(r'^MOVW?\s+(HL|DE|R2),#0?([0-9A-F]+)H$', qtxt)
                    if m and m.group(1) not in got:
                        got[m.group(1)] = int(m.group(2), 16)
                if len(got) == 3 and got['HL'] < 0xc000 <= got['DE']:
                    got['R2'] = got['R2'] or 256             # the count register 0 means 256
                    sv = self.target_view(v, pc, got['HL'], self.state[v][pc])[0]
                    rc = (got['DE'], got['R2'], sv, got['HL'], f'MOVBK at {va(v, pc)}: {got["R2"]} bytes from {got["HL"]:04X} to {got["DE"]:04X}')
                    if sv and rc not in self.ramcopy:
                        self.ramcopy.append(rc)

    def low_vectors(self):
        """The EPROM's own vector table, once the trace has entered that view: a vector into RAM is followed into the
        ROM bytes a traced MOVBK copies there. True if an entry is new."""
        if not self.code['E']:
            return False
        new = False
        cw = self.cpu_words['E']
        for a in range(VEC_AREA[0], VEC_AREA[1], 2):
            w = self.word(a, 'E')
            src = VECTORS.get(a)
            self.own['E'][a] = self.own['E'][a + 1] = 3
            c = 'vector %04X: %s' % (a, src or 'no source in the manual')
            tg = None
            if a == 0:
                c += '; not used: a reset makes P0.4 an input (PM0 = FFH), /EA is high and the mask ROM\'s vector is read'
            elif src is not None:
                for dst, n, sv, rom, ev in self.ramcopy:
                    if dst <= w < dst + n:
                        t = rom + w - dst
                        self.vec_ram[a] = (dst, sv, rom, t)
                        c += f'; {w:04X} in RAM holds the copy of {va(sv, t)} ({ev})'
                        root = 'vector %04X of the EPROM\'s own table (%s), through RAM %04X' % (a, src, w)
                        if t not in self.code[sv] and (sv, t) not in self.rejected and 'RAMVEC' not in self.labels[sv][t]:
                            self.labels[sv][t].add('RAMVEC')
                            self.xref[sv][t].add(('E', a))
                            self.todo.append((sv, t, S_of(EA_LOW), root))
                            new = True
                        break
                else:
                    if w not in (0x0000, 0xffff):
                        self.issue(('lowvec', a), f'E: vector {a:04X} ({src}) = {w:04X}: no traced copy to that RAM address')
            cw[a] = (w, tg, c)
        self.labels['E'][VEC_AREA[0]].add('VECTORS')
        return new

    def callt_used(self):
        for t, n in self.calltab.items():
            w = self.word(t)
            if w not in (0, 0xffff):
                self.cpu_words['L'][t] = (w, w, 'CALLT [%02XH], used %d x' % (t, n))

    def listing(self, v, path):
        base, size = VIEWS[v][1], VIEWS[v][2]
        img = self.img[v]
        words = {}
        for (tv, ta), t in self.tables.items():
            if tv == v:
                for i, w in enumerate(t.words):
                    words[ta + 2 * i] = (w, t.kind)
        for a, (w, tg, c) in self.cpu_words.get(v, {}).items():
            words[a] = (w, c)
        with open(path, 'w') as f:
            pc = base
            while pc < base + size:
                if pc in self.labels[v]:
                    kinds = ','.join(sorted(self.labels[v][pc]))
                    xr = ' '.join('%s:%04X' % x for x in sorted(self.xref[v][pc])[:6])
                    f.write(f'\n{lab(v, pc)}:\t\t; {kinds}  xref {xr}\n')
                if pc in self.code[v]:
                    n, fl, txt = self.tab[v][pc]
                    raw = img[pc - base:pc - base + n].hex()
                    f.write(f'  {pc:04X}  {raw:<12} {txt}\n')
                    pc += n
                elif pc in words:
                    w, kind = words[pc]
                    f.write(f'  {pc:04X}  {img[pc - base]:02x}{img[pc - base + 1]:02x}         DW  {w:04X}H   ; {kind}\n')
                    pc += 2
                else:
                    end = pc + 1
                    while end < base + size and end not in self.code[v] and end not in self.labels[v] and end not in words \
                            and end - pc < 16:
                        end += 1
                    chunk = img[pc - base:end - base]
                    asc = ''.join(chr(c) if 32 <= c < 127 else '.' for c in chunk)
                    f.write(f'  {pc:04X}  {chunk.hex():<32} DB  ; {asc}\n')
                    pc = end


def read_sigs(path):
    """Print primitives of a firmware (fw/*.sig): lines 'text VIEW:ADDR ptr=REG len=REG|(CELL)'; '#' starts a comment."""
    out = []
    if path and os.path.exists(path):
        for ln in open(path):
            p = ln.split('#')[0].split()
            if not p:
                continue
            if p[0] != 'text' or len(p) != 4:
                sys.exit(f'{path}: {ln.strip()}')
            v, a = p[1].split(':')
            out.append((v, int(a, 16), p[2].split('=')[1], p[3].split('=')[1]))
    return out


def load_low(fw_path):
    """The EPROM's own 0000-1FFF (view E)."""
    return open(fw_path, 'rb').read()[:0x2000]


def load(fw_path, irom_path=None):
    """The 64 KiB image the tracer works on: the EPROM, with the mask ROM in the low 8 KiB if given (as the CPU sees it)."""
    fw = open(fw_path, 'rb').read()
    if len(fw) != 0x10000:
        sys.exit('need 64 KiB image')
    if irom_path:
        irom = open(irom_path, 'rb').read()
        if len(irom) != 0x2000:
            sys.exit('need 8 KiB mask ROM image')
        fw = irom + fw[0x2000:]
    return fw


def read_entries(path):
    """Entries file: 'X VIEW:ADDR run' (executed, an entry of its own) and 'J VIEW:ADDR VIEW:ADDR run' (a transfer)."""
    xs, js = [], []
    if not path or not os.path.exists(path):
        return xs, js
    for ln in open(path):
        p = ln.split('#')[0].split()
        if not p:
            continue
        def pa(s):
            v, a = s.split(':')
            return v, int(a, 16)
        if p[0] == 'X':
            xs.append((pa(p[1]), ' '.join(p[2:])))
        elif p[0] == 'J':
            js.append((pa(p[1]), pa(p[2]), ' '.join(p[3:])))
        else:
            sys.exit(f'{path}: {ln.strip()}')
    return xs, js


def trace_once(fw, low, prev, cells, sigs, xs, js, user_entries):
    t = Tracer(fw, low, prev, cells, sigs)
    for frm, to, run in js:
        if to[0] in VIEWS:
            t.edges_ev[frm].setdefault(to, run)
    t.cpu_tables()
    t.run()
    for (v, a), run in xs:
        if v in VIEWS:
            t.entries_ev[(v, a)] = run
    for e in user_entries:
        v, ad = e.split(':')
        t.entries_ev[(v, int(ad, 16))] = 'given on the command line'
    for it in range(2000):
        # first everything the code itself gives, one table word per round; an executed entry only when that is exhausted
        new = t.resolve_sites()
        for site in list(t.sites):
            v, pc = site
            for (tv, tg), ev in list(t.site_targets[site].items()):
                kind = 'c' if t.sites[site].startswith('CALL') else 'j'
                if (kind, tv, tg) not in t.succ[site] and (tv, tg) not in t.rejected:
                    t.xref[tv][tg].add(site)
                    t.succ[site].add((kind, tv, tg))
                    t.add_entry(tv, tg, 'SUB' if kind == 'c' else 'L', t.state[v].get(pc, TOPS) if tv in (v, 'L') else TOPS,
                                t.root[v].get(pc, '?'))
                    new = True
        t.ram_copies()
        new |= t.low_vectors()
        if not new and not t.todo:
            new |= t.find_text()                    # text and index ranges need the code around them traced
            new |= t.bound_tables()
        new |= t.grow_tables()
        if not new and not t.todo:
            pend = [(k, run) for k, run in sorted(t.entries_ev.items()) if k[1] not in t.code[k[0]] and k not in t.rejected]
            if not pend:
                break
            for (v, a), run in pend:
                t.add_entry(v, a, 'ENTRY', TOPS, '[E] entry %s (%s)' % (va(v, a), run))
        t.run()
    t.callt_used()
    t.find_text()
    t.bound_tables()
    for key, (why, frm) in sorted(t.rejected.items()):
        v, a = key
        if frm.startswith('vector') and t.img[v][a - VIEWS[v][1]:a - VIEWS[v][1] + 3] == b'\xff\xff\xff':
            t.labels[v][a].add('SLOT')          # a vector's slot in the EPROM that is erased: no handler
            t.slots[key] = frm
            continue
        t.issue(('rejected',) + key, f'{va(*key)} is a target of {frm} but not code: {why}')
    for site, (tg, st) in sorted(t.bank_open.items()):
        if site not in t.bank_calls:
            t.issue(('bank',) + site, f'{va(*site)} {t.tab[site[0]][site[1]][2]}: bank of the window unknown '
                    + ('(no path with a known state reaches it)' if st is BOT else
                       f'(P0 bits known: mask {st[0] & BANK_BITS:02X} value {st[1] & BANK_BITS:02X})'))
    for site, tg in sorted(t.ea_open.items()):
        if ea_of(ports(t.state[site[0]][site[1]])) is None:
            t.issue(('ea',) + site, f'{va(*site)} {t.tab[site[0]][site[1]][2]}: /EA not known from the port state; '
                    'the target is taken in the mask ROM [O]')
    for site, txt in sorted(t.sites.items()):
        tg = t.site_targets.get(site, {})
        if not tg:
            t.issue(('site',) + site, f'{va(*site)} {txt}: no target known')
        elif not t.site_how.get(site) and all(ev.startswith('[E]') for ev in tg.values()):
            t.issue(('site',) + site, f'{va(*site)} {txt}: {len(tg)} targets seen in the emulator only, their source is not read')
    for key, tb in sorted(t.tables.items()):
        if tb.count is None:
            why = t.word_free(tb, tb.addr + 2 * len(tb.words))      # what is known to begin there now
            if why:
                tb.end = why
        if tb.count is None and tb.end and 'no code address' in tb.end or tb.end and 'no entry behind' in tb.end:
            t.issue(('tblend',) + key, f'table {va(*key)}: length {len(tb.words)} assumed [O], it ends at {tb.end}')
    return t


def cells_of(t):
    """RAM cells that hold port bits: every instruction that names the cell is `MOV !cell,A` or `MOV A,!cell`; the
    cell then holds what the stores put there (met over all stores). Writes through a pointer or an index are not seen."""
    out = {}
    for addr, av in t.stores.items():
        ok = all(re.match(r'^MOV\s+(A,!0?%04XH|!0?%04XH,A)$' % (addr, addr), t.tab[v][pc][2]) for v, pc in t.mem_users[addr])
        out[addr] = av if ok else TOPV
    return out


def trace(fw, user_entries=(), entries=None, low=None, sigs=()):
    """Rounds: each one traces from the vectors again; what a call leaves in the ports and what a RAM cell holds come
    from the round before (first round: a call leaves the ports alone, a cell holds what fits). Ends when a round
    finds the same code, banks and cells as the one before."""
    xs, js = read_entries(entries)
    if low is None:
        low = fw[:0x2000]
    prev = cells = sig = None
    for it in range(16):
        if prev is not None:
            prev.cells, prev.prev, prev.eff = cells, None, {}
            prev.eff_work, prev.eff_cur, prev.eff_deps = [], None, collections.defaultdict(set)
        t = trace_once(fw, low, prev, cells, sigs, xs, js, user_entries)
        c2 = cells_of(t)
        if cells is not None:                       # only downwards, so that the rounds end
            c2 = {a: meetv(cells.get(a, BOT), c2.get(a, BOT)) for a in set(cells) | set(c2)}
        sig2 = ({v: sorted(t.code[v]) for v in VIEWS}, sorted(t.bank_calls.items()), sorted(c2.items()), sorted(t.issues, key=str))
        if sig2 == sig:
            break
        prev, cells, sig = t, c2, sig2
    else:
        t.issue(('rounds',), 'the port data flow did not settle in 16 rounds')
    t.rounds = it + 1
    t.cells_found = {a: v for a, v in c2.items() if v is not BOT and v[0]}
    t.find_addresses()
    return t


def report(t, f):
    for v in VIEWS:
        f.write(f'{v}: {sum(t.code[v].values())} code bytes, {len(t.code[v])} instructions, '
                f'{sum(1 for a, k in t.labels[v].items() if "SUB" in k and a in t.code[v])} subroutines\n')
    f.write('\nVector table (manual Table 3-1):\n')
    for a in range(0, 0x40, 2):
        w, tg, c = t.cpu_words['L'][a]
        slot = ''
        if tg is not None and 0x2000 <= w < 0x8000:
            n, fl, txt = t.tab['L'][w]
            slot = txt if w in t.code['L'] else 'empty slot (%s)' % t.img['L'][w:w + 3].hex()
        f.write(f'  {a:04X} = {w:04X}  {c:<50} {slot}\n')
    f.write('\nCALLT table 0040-007F: ' + (', '.join('[%02X] -> %04X x%d' % (k, t.word(k), n) for k, n in sorted(t.calltab.items()))
                                             or 'no CALLT in traced code') + '\n')
    f.write('\nCalls / branches from the fixed area into the window, and how the bank is known:\n')
    for site, (tv, tg, ev) in sorted(t.bank_calls.items()):
        f.write(f'  {va(*site)} -> {va(tv, tg)}  {ev}\n')
    f.write('\nBR / CALL with a register operand (register and register indirect addressing):\n')
    for site, txt in sorted(t.sites.items()):
        tg = t.site_targets.get(site, {})
        f.write(f'  {va(*site)}  {txt:<16} {len(tg):3d} targets; ' + ('; '.join(t.site_how.get(site, [])) or
                ', '.join(sorted({ev for ev in tg.values()}))[:160] or 'unresolved') + '\n')
    f.write('\nJump tables:\n')
    for (tv, ta), tb in sorted(t.tables.items()):
        f.write(f'  {tv}:{ta:04X} {tb.kind:8s} {len(tb.words):3d} words, ends at {tb.end}; used by '
                + ' '.join(va(*s) for s in tb.sites) + f'; {tb.ev}\n')
    f.write('\nPort data flow: %d rounds. RAM cells that P0 is loaded from (every instruction that names the cell is MOV !cell,A or '
            'MOV A,!cell; writes through an index or a pointer are not seen [O]):\n' % getattr(t, 'rounds', 1))
    for a, av in sorted(getattr(t, 'cells_found', {}).items()):
        to_p0 = False
        for v, pc in t.mem_users[a]:                 # a load of the cell that ends in MOV P0,A within the next instructions
            q = pc
            for _ in range(5):
                q += t.code[v].get(q, 0)
                to_p0 = to_p0 or (q in t.code[v] and t.tab[v][q][2] == 'MOV     P0,A')
        if av[0] & BANK_BITS and to_p0:
            us = ' '.join(va(*u) + ' ' + t.tab[u[0]][u[1]][2].replace('     ', ' ') for u in sorted(t.mem_users[a]))
            f.write(f'  {a:04X} = P0 bits {av[1] & BANK_BITS:02X}H (known {av[0] & BANK_BITS:02X}H): {us}\n')
    f.write('RAM that holds copies of ROM code or data:\n')
    for dst, n, sv, rom, ev in t.ramcopy:
        f.write(f'  {dst:04X}-{dst + n - 1:04X} = {va(sv, rom)}  {ev}\n')
    f.write('\nPrint primitives (fw/*.sig): ' + ', '.join(f'{va(v, a)} ({ptr}, {ln})' for v, a, ptr, ln in t.sigs) + '\n')
    f.write('Tables of pointers to text records:\n')
    for (tv, ta), ws in sorted(t.ptrtabs.items()):
        used = sum(1 for w in ws if w not in (0, 0xffff))
        f.write(f'  {tv}:{ta:04X} {len(ws)} words ({used} in use), ends at {t.ptab_end.get((tv, ta))}; {t.ptab_ev[(tv, ta)]}\n')
    f.write('Tables of pointers to data (the words are loaded into a pointer register):\n')
    for (tv, ta), (ws, ev, end) in sorted(getattr(t, 'wtabs', {}).items()):
        f.write(f'  {tv}:{ta:04X} {len(ws)} words ({sum(1 for w in ws if w)} in use), ends at {end}; {ev}\n')
    f.write('\nText (referenced by code):\n')
    for (tv, ta), (n, ev) in sorted(t.text.items()):
        s = ''.join(chr(c) if 32 <= c < 127 else '.' for c in t.img[tv][ta - VIEWS[tv][1]:ta - VIEWS[tv][1] + n])
        f.write(f'  {tv}:{ta:04X} {n:3d} "{s}"  {ev}\n')
    f.write('\nOpen (what the trace could not decide):\n')
    for key, text in t.issues:
        f.write(f'  {text}\n')
    f.write('\nI/O references (0xE000-0xFDFF) in traced code:\n')
    for v in VIEWS:
        for pc in sorted(t.code[v]):
            txt = t.tab[v][pc][2]
            for x in re.findall(r'[#!]?0?([EF][0-9A-F]{3})H', txt):
                io = int(x, 16)
                if 0xe000 <= io < 0xfe00 and not txt.startswith(('BR', 'CALL')):
                    note = ''
                    if io < 0xe800:
                        la = (io & 0x3f) | ((io >> 8) & 7) << 6
                        note = f'LA32 reg 0x{la:03X}' + (f' (file {la >> 6}, partial {(la >> 1) & 31}, {"hi" if la & 1 else "lo"})' if la < 0x180 else ' (ctrl)' if la >= 0x1c0 else '')
                    f.write(f'  {v}:{pc:04X}  {txt:<32} {note}\n')
    f.write('\nData addresses (absolute operands) by region:\n')
    for a_ in sorted(t.mem):
        c = t.mem[a_]
        users = sorted(t.mem_users[a_])
        f.write('  %04X  n=%-4d %-40s %s\n' % (a_, sum(c.values()), ' '.join(f'{k}:{n}' for k, n in c.most_common(5)),
                                          ' '.join('%s:%04X' % u for u in users[:4])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('fw')
    ap.add_argument('--irom', help='mask ROM image: traced as the low 8 KiB instead of the EPROM copy')
    ap.add_argument('-o', '--out', default='build/fw')
    ap.add_argument('--entries', help='entries and transfers seen in the emulator (written by fwcov.py)')
    ap.add_argument('--entry', action='append', default=[], help='VIEW:HEXADDR')
    ap.add_argument('--sigs', default=os.path.join(HERE, '..', '..', 'fw', 'd550-v102.sig'),
                    help='print primitives of this firmware (default fw/d550-v102.sig)')
    a = ap.parse_args()
    fw = load(a.fw, a.irom)
    t = trace(fw, a.entry, a.entries, load_low(a.fw), read_sigs(a.sigs))

    os.makedirs(a.out, exist_ok=True)
    for v in VIEWS:
        t.listing(v, os.path.join(a.out, f'{v}.lst'))
    with open(os.path.join(a.out, 'report.txt'), 'w') as f:
        report(t, f)
    for v in VIEWS:
        print(f'{v}: {sum(t.code[v].values())} code bytes')
    print(f'report: {a.out}/report.txt ({len(t.issues)} open)')


if __name__ == '__main__':
    main()
