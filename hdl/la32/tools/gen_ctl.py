#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The LA32 core's generated package (hdl/la32/README.md 4.3 - 4.6): the control ROM from the cycle table of
model/tools/la32/la32sched.h (its TABLE, LA32S_OPS and LA32S_REGS, parsed from the source), the register allocation,
the debug indices, and the exp / log-sine ROM from model/emu/la32/la32_rom.h, with checks of every property the core
relies on (each failure stops the build).

  gen_ctl.py OUT.vhd                    write the package
  gen_ctl.py --report                   print the schedule as built, the allocation and the checks

Checks (README 2.2, 4.3, 4.4):
  1. the retimed table: every resource at most once per clock (all 30 slot types)
  2. no type-dependent operation before clock 4 (the class is known for the ROM read of clock 4); the words of clocks 0-3
     are the same in every class
  3. one code per field, class and clock; the core's rule (ROM word + the qualifier implied by the code: ring, smoothing
     update / load, slot 31) executes exactly the reference's operations in every one of the 30 slot types
  4. data flow: every value an operation reads comes from the same producing operation as in the reference's table
     (memories and the product register with their latency: from the output register while no later read replaced it,
     or from a copy; the list of output-register reads is the one the core uses, LATCH_READS); the last writer of every
     register in a slot is the reference's
  5. the allocation: names sharing a physical register never live at the same time in any slot type; each name is
     written at most once per slot
  6. the PCM port: each request strobe one clock after its address glue; the data's first readers after the deadline
  7. ROM values fit their fields (powrom 12 bits, powdrom 4, log-sine 13)
  9. (in check 4) a late operand side (FA / FB) holds only names the late multiplexer has or that do not change
  8. skipping the clocks whose word is empty in every class (the test generic SKIP) keeps every 'clock k + 1' relation"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
SCHED = os.path.join(ROOT, 'model', 'tools', 'la32', 'la32sched.h')
ROMH = os.path.join(ROOT, 'model', 'emu', 'la32', 'la32_rom.h')
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import headers  # noqa: E402  (the licence header the generated file starts with)

NCLK = 96
# The schedule as built (README 4.1): the reference's table with these operations moved,
# keyed by (operation, the reference's clock). Why: the state RAM and the exp ROM are read through the block RAM's
# output register (data two clocks after the address: STR earlier, EXS = POW + 2), and the operations behind them
# follow; the ring read and write are split (RG_R 87, RG_W 88) so that the back part still ends in clock 95.
RETIME = {
    ('STR_PH', 0): 1, ('STR_V0', 1): 4, ('STR_V1', 2): 5,
    ('EXS_PH', 2): 3, ('ADD_PHASE', 3): 4, ('STW_PH', 4): 5,
    ('EXS_R0', 5): 6, ('EXS_R1', 6): 7, ('ADD_R0', 6): 7, ('ADD_R1', 7): 8, ('RT_R0', 6): 8, ('RT_R1', 7): 9,
    ('STW_R0', 7): 9, ('INT_R0', 7): 9, ('STW_R1', 8): 10, ('INT_R1', 8): 10,
    # synth (adder -> adder two clocks apart: the operand registers are loaded in the clock before)
    ('ADD_T9', 4): 5, ('ADD_T5', 5): 6, ('ADD_T12', 8): 10, ('POW_P1', 9): 11, ('LS_2', 9): 12, ('ADD_T14', 9): 12,
    ('EXS_P1', 10): 13, ('POW_P2', 10): 13, ('ADD_T30', 10): 11, ('EXS_P2', 11): 15, ('ADD_T50', 11): 15,
    ('ADD_L2', 12): 16, ('MUL_M2', 12): 14, ('MUL_M3', 13): 15, ('ADD_T32', 13): 13, ('LS_1', 14): 14,
    ('MUL_M4', 14): 17, ('LS_3', 16): 18, ('MUL_M5', 15): 18, ('ADD_L3', 15): 17, ('ADD_L4', 16): 19,
    ('LS_4', 17): 20, ('GL_FL', 17): 20, ('ADD_T34', 17): 18, ('MUL_T42', 18): 21, ('ADD_T52', 18): 20,
    ('ADD_T53', 19): 22, ('ADD_T56', 20): 23, ('ADD_T46', 21): 24, ('POW_W1S', 21): 24, ('EXS_W1S', 22): 26,
    ('ADD_T49', 22): 26, ('POW_W2S', 23): 27, ('EXS_W2S', 24): 29, ('ADD_PREW', 25): 30,
    # PCM
    ('GL_PCMA', 4): 5, ('PCMQ1', 5): 6, ('ADD_PH2', 5): 6, ('GL_PCMB_I', 6): 7, ('GL_PCMB_2', 6): 7, ('PCMQ2', 7): 8,
    ('ADD_T27', 8): 10, ('ADD_T22', 9): 11, ('INT_E1', 9): 11, ('INT_E2', 10): 12,
    ('EXS_W1P', 83): 84, ('POW_W2P', 83): 83, ('EXS_W2P', 84): 85, ('MUL_O1', 84): 85, ('MUL_O2', 85): 86,
    ('ADD_PREW', 85): 86, ('ADD_PREI', 86): 87,
    # the back part
    ('RG_W', 87): 88, ('MUL_OT5', 88): 88, ('MUL_OT6', 89): 89, ('ADD_OT2', 93): 92, ('ADD_OT2_R', 93): 92,
    ('ACC_A', 92): 93,
    # smoothing: the target read one clock before the update; SM5 two clocks after SM3
    ('RD_TG', 60): 59, ('ADD_SM5', 62): 63, ('WR_SM', 63): 64, ('RD_SM0', 64): 65, ('RD_SM1', 65): 66,
    ('RD_SM2', 66): 67,
}
# latency of a memory read (clocks from the address to the data in the output register): the state RAM and the ROM
# through the block RAM's output register (2), the register file from its latch (1: the commit point's reads in clocks
# 0-4), the multiplier's product register (1). The exp ROM and the log-sine ROM are one single-port block RAM ('ROM',
# 1024 x 16): POW and LS share its port and its output register (UNIT_MERGE), so they never fall in one clock.
LAT = {'RF': 1, 'STR': 2, 'ROM': 2, 'MUL': 1}
UNIT_MERGE = {'LS': 'POW'}
# The adder's operand registers (README 4.6): per operation the names its A, B
# and carry side read. A side is read from its operand register (loaded in the clock before the operation) unless
# the micro-word's bit FA / FB says late (the side's value is made in the clock before: then the core takes it in
# the operation's clock through the short late multiplexer). LATE = the names the late multiplexer has; STABLE = names
# that do not change within a slot (read in either clock). C_LATE: carry sides the core always takes late.
ADDSIDE = {
    'ADD_PHASE': (['PH26'], ['PPH'], []), 'ADD_R0': (['V0'], ['PR0'], []), 'ADD_R1': (['V1'], ['PR1'], []),
    'ADD_T9': (['WAVE'], ['SM1'], []), 'ADD_T5': (['WAVE'], ['SM0'], []), 'ADD_PH2': (['PH'], [], []),
    'ADD_T12': (['T9'], ['NV0'], []), 'ADD_T27': (['NV0'], [], []), 'ADD_T14': (['T5'], ['T12'], []),
    'ADD_T22': (['NV1'], [], []), 'ADD_T30': (['NV1'], ['SM2'], []), 'ADD_T50': ([], ['LS2'], []),
    'ADD_L2': (['PHASE'], ['T21'], []), 'ADD_T32': (['T30'], ['T31'], []), 'ADD_L3': (['M2'], ['M3'], []),
    'ADD_L4': (['M4'], ['M5'], []), 'ADD_T34': (['LS1'], ['T32'], []), 'ADD_T52': (['T50'], ['T34'], []),
    'ADD_T53': (['T52'], ['LS3', 'FL'], []), 'ADD_T56': (['T34'], ['LS3', 'LS4', 'FL'], []),
    'ADD_T46': (['T53'], ['T42'], []), 'ADD_T49': (['T46'], ['LS4', 'FL'], []), 'ADD_PREW': (['W2'], ['W1'], ['W1']),
    'ADD_T23': (['PD1'], ['T27'], []), 'ADD_T25_I': (['PD2'], ['T27'], []), 'ADD_T25_2': (['PD2'], ['T22'], []),
    'ADD_PREI': (['O1'], ['O2'], []), 'ADD_OOR': (['OT5'], ['OT6'], []), 'ACC_A': ([], ['OT1'], ['OT1']),
    'ADD_OT2': (['PRE'], ['OT1'], ['OT1']), 'ADD_OT2_R': (['OOR'], ['OT1'], ['OT1']), 'ACC_B': ([], ['OT2'], []),
    'ADD_SM3': (['SM0', 'SM1', 'SM2'], ['TG'], []), 'ADD_SM5': (['SM0', 'SM1', 'SM2'], ['SMT4'], ['SMC']),
}
LATE = {'PPH', 'PR0', 'PR1', 'T21', 'W2', 'M3', 'M5', 'O2', 'OT6', 'OT1', 'PD1', 'PD2', 'PH'}
STABLE = {'CTRL', 'CR1', 'CR3', 'W46', 'RW0', 'RW1', 'END1', 'END2'}
C_LATE = {'ACC_A', 'ADD_OT2', 'ADD_OT2_R'}

# operations split in two (README 4.1): the ramp adds put the raw 27-bit sum into the ramp's own
# register (RAWn, held in NVn's physical register with a carry flip-flop); the ramp test (the target compare, stop,
# status, snap, hold, the 1C3 level) is glue on it in the next clock (field rt). (reference op: adder part, test part,
# the test's reads, the internal name)
SPLIT = {'ADD_R0': ('RT_R0', ['RW0', 'W46'], 'RAW0'), 'ADD_R1': ('RT_R1', ['RW1', 'W46', 'CR3'], 'RAW1')}
RAW_OF = {'RAW0': 'NV0', 'RAW1': 'NV1'}
LATEBITS = {}

# micro-word fields: name, codes (a tuple = one code for several operations); code 0 = nothing
FIELDS = [
    ('rf', ['RD_PITCH', 'RD_CTRL', 'RD_WAVE', 'RD_RW0', 'RD_RW1', 'RD_TG', 'WR_SM', 'RD_SM0', 'RD_SM1', 'RD_SM2']),
    ('str', ['STR_PH', 'STR_V0', 'STR_V1']),
    ('stw', ['STW_PH', 'STW_R0', 'STW_R1']),
    ('pow', ['POW_PH', 'POW_R0', 'POW_R1', 'POW_P1', 'POW_P2', 'POW_W1S', 'POW_W2S', 'POW_W1P', 'POW_W2P']),
    ('exs', ['EXS_PH', 'EXS_R0', 'EXS_R1', 'EXS_P1', 'EXS_P2', 'EXS_W1S', 'EXS_W2S', 'EXS_W1P', 'EXS_W2P']),
    ('ls', ['LS_1', 'LS_2', 'LS_3', 'LS_4']),
    ('mul', ['MUL_M2', 'MUL_M3', 'MUL_M4', 'MUL_M5', 'MUL_T42', 'MUL_O1', 'MUL_O2', 'MUL_OT5', 'MUL_OT6',
             ('MUL_PAN', 'MUL_PAN_R')]),
    ('add', ['ADD_PHASE', 'ADD_R0', 'ADD_R1', 'ADD_T9', 'ADD_T5', 'ADD_PH2', 'ADD_T12', 'ADD_T27', 'ADD_T14', 'ADD_T22',
             'ADD_T30', 'ADD_T50', 'ADD_L2', 'ADD_T32', 'ADD_L3', 'ADD_L4', 'ADD_T34', 'ADD_T52', 'ADD_T53', 'ADD_T56',
             'ADD_T46', 'ADD_T49', 'ADD_PREW', 'ADD_T23', 'ADD_T25_I', 'ADD_T25_2', 'ADD_PREI', 'ADD_OOR', 'ACC_A',
             ('ADD_OT2', 'ADD_OT2_R'), 'ACC_B', 'ADD_SM3', 'ADD_SM5']),
    ('gl', ['DEC', 'RST', 'GL_PCMA', 'GL_PCMB_I', 'GL_PCMB_2', 'INT_R0', 'INT_R1', 'INT_E1', 'INT_E2', 'GL_FL',
            'RG_R', 'RG_W', 'PCMD1', 'PCMD2', 'OUTL']),
    ('pq', [('PCMQ1', 'PCMQ2')]),
    ('rt', ['RT_R0', 'RT_R1']),
]
# the qualifier each code implies (README 4.3); everything else runs whenever its class's word holds it
QUAL = {'RD_TG': 'smu', 'WR_SM': 'smu', 'ADD_SM3': 'smu', 'ADD_SM5': 'smu',
        'RD_SM0': 'sml', 'RD_SM1': 'sml', 'RD_SM2': 'sml', 'OUTL': 'last',
        'MUL_OT5': 'ring', 'MUL_OT6': 'ring', 'ADD_OOR': 'ring',
        'MUL_PAN': 'noring', 'MUL_PAN_R': 'ring', 'ADD_OT2': 'noring', 'ADD_OT2_R': 'ring'}
# block-RAM names: the memory, and the reads the core takes from the memory's output latch (all other reads of a
# name in COPY come from its copy register, loaded at the end of the clock after the read)
BRAM = {'PITCH': 'RF', 'CTRL': 'RF', 'WAVE': 'RF', 'RW0': 'RF', 'RW1': 'RF', 'TG': 'RF', 'SM0': 'RF', 'SM1': 'RF',
        'SM2': 'RF', 'PH26': 'STR', 'V0': 'STR', 'V1': 'STR', 'LS1': 'ROM', 'LS2': 'ROM', 'LS3': 'ROM', 'LS4': 'ROM',
        'PWO': 'ROM', 'PWD': 'ROM', 'PWLO': 'ROM', 'PWHI': 'ROM',
        'M2': 'MUL', 'M3': 'MUL', 'M4': 'MUL', 'M5': 'MUL', 'T42': 'MUL', 'O1': 'MUL', 'O2': 'MUL', 'OT5': 'MUL',
        'OT6': 'MUL', 'OT1': 'MUL'}
LATCH_READS = {('RST', 'PITCH'), ('POW_PH', 'PITCH'), ('POW_R0', 'RW0'), ('POW_R1', 'RW1'),
               ('ADD_PHASE', 'PH26'), ('ADD_R0', 'V0'), ('ADD_R1', 'V1'), ('ADD_T50', 'LS2'), ('ADD_T56', 'LS4'),
               ('ADD_T49', 'LS4')} | {(e, n) for e in ('EXS_PH', 'EXS_R0', 'EXS_R1', 'EXS_P1', 'EXS_P2', 'EXS_W1S',
                                                         'EXS_W2S', 'EXS_W1P', 'EXS_W2P')
                                    for n in ('PWO', 'PWD', 'PWLO', 'PWHI')} | \
              {('ADD_L3', 'M3'), ('ADD_L4', 'M5'), ('ADD_L4', 'M4'), ('GL_FL', 'M5'), ('ADD_T46', 'T42'),
               ('ADD_PREI', 'O2'), ('ADD_PREI', 'O1'), ('ADD_OOR', 'OT6'), ('ADD_OOR', 'OT5'), ('ACC_A', 'OT1'),
               ('ADD_OT2', 'OT1'), ('ADD_OT2_R', 'OT1'), ('ADD_SM3', 'TG')}
COPY = ['CTRL', 'WAVE', 'RW0', 'RW1', 'LS1', 'LS3', 'M2', 'M3', 'M4']
READOPS = {'RF': {'RD_PITCH', 'RD_CTRL', 'RD_WAVE', 'RD_RW0', 'RD_RW1', 'RD_TG', 'RD_SM0', 'RD_SM1', 'RD_SM2'},
           'STR': {'STR_PH', 'STR_V0', 'STR_V1'},
           'ROM': {'LS_1', 'LS_2', 'LS_3', 'LS_4', 'POW_PH', 'POW_R0', 'POW_R1', 'POW_P1', 'POW_P2', 'POW_W1S', 'POW_W2S',
                   'POW_W1P', 'POW_W2P'},
           'MUL': {'MUL_M2', 'MUL_M3', 'MUL_M4', 'MUL_M5', 'MUL_T42', 'MUL_O1', 'MUL_O2', 'MUL_OT5', 'MUL_OT6', 'MUL_PAN',
                   'MUL_PAN_R'}}
# allocation groups (README 4.4): names on one bus share physical registers when their lifetimes allow
OWN = ['ST0', 'ST1', 'T31', 'T14C', 'L3C', 'L4C', 'ZS', 'Z1', 'Z2', 'SMC']      # the adder's flag outputs: own flip-flops
GROUPS = {
    'A': ['PHASE', 'NV0', 'NV1', 'T9', 'T5', 'PH2', 'T12', 'T27', 'T22', 'T30', 'T50', 'L2', 'T32', 'L3', 'L4', 'T34',
          'T52', 'T53', 'T56', 'T46', 'T49', 'PRE', 'T24', 'T26', 'OOR', 'OT2', 'SMT4', 'SMT5'],
    'M': ['M2', 'M3', 'M4'],                                                     # the product copies
    'E': ['PPH', 'PR0', 'PR1', 'P1', 'T21', 'W1', 'W2'],
    'L': ['LS1', 'LS3'],                                                         # the log-sine copies
}


def fail(msg):
    sys.exit('gen_ctl: ' + msg)


# ---- the reference's source ----------------------------------------------------------------------------------------
def parse():
    t = open(SCHED).read()
    regs_txt = t[t.index('#define LA32S_REGS'):t.index('enum Reg')]
    regs = [(n, int(w), s == '1', p == '1') for n, w, s, p in re.findall(r'X\((\w+), (\d+), (\d), (\d)\)', regs_txt)]
    ops_txt = t[t.index('#define LA32S_OPS'):t.index('enum OpId')]
    ops = {}
    for n, u, s, d in re.findall(r'X\((\w+), ([^,{]+), \{([^}]*)\}, \{([^}]*)\}\)', ops_txt):
        units = set() if u.strip() == '0' else {x.strip()[2:] for x in u.split('|')}
        sp = lambda x: [y.strip() for y in x.split(' _ ') if y.strip()]
        ops[n] = (units, sp(s), sp(d))
    tab_txt = t[t.index('static const Step TABLE[]'):t.index('static const int NCLK')]
    table = []
    for c, op, cond in re.findall(r'\{(\d+), (\w+), ([\w |]+)\}', tab_txt):
        cs = set() if cond.strip() == '0' else {x.strip() for x in cond.split('|')}
        table.append((int(c), op, cs))
    if len(table) != 101 or len(ops) < 90 or len(regs) < 90:
        fail(f'unexpected source: {len(table)} table entries, {len(ops)} operations, {len(regs)} registers')
    for op, (rt, rsrc, raw) in SPLIT.items():
        units, src, dst = ops[op]
        ops[rt] = (set(), rsrc + [raw], dst)
        ops[op] = (units, [r for r in src if r not in rsrc or r.startswith('RW')], [raw])
        table = [e for c, o, cond in table for e in ([(c, o, cond), (c, rt, cond)] if o == op else [(c, o, cond)])]
    return regs, ops, table


def rom_tables():
    t = open(ROMH).read()
    out = {}
    for name in ('powrom', 'powdrom', 'logsin', 'la32_resrom'):
        m = re.search(r'static const uint32_t ' + name + r'\[(\d+)\] = \{([^}]*)\}', t)
        out[name] = [int(x) for x in m.group(2).replace('\n', ' ').split(',') if x.strip()]
        if len(out[name]) != int(m.group(1)):
            fail(f'{name}: {len(out[name])} values for {m.group(1)}')
    return out


# ---- the slot types ------------------------------------------------------------------------------------------------
def combos():
    for ty in range(3):
        for ring in range(2):
            if ty == 1 and ring:
                continue                                        # la32.cpp: an interpolating PCM slot has no ring stage
            for role in range(3):
                for last in range(2):
                    yield ty, ring, role, last


def have(ty, ring, role, last):
    c = {'C_SYN'} if ty == 0 else {'C_PCM', 'C_PI' if ty == 1 else 'C_P2'}
    c.add('C_RING' if ring else 'C_NORING')
    if role == 1: c.add('C_SMU')
    if role == 2: c.add('C_SML')
    if last: c.add('C_LAST')
    return c


def expand(table, combo):
    h = have(*combo)
    v = [(RETIME.get((op, c), c), op) for c, op, cond in table if cond <= h]
    return sorted(v, key=lambda x: x[0])                    # stable: table order inside a clock


def norm(op):
    return 'PCMQ' if op in ('PCMQ1', 'PCMQ2') else op


# ---- checks --------------------------------------------------------------------------------------------------------
def check_table(regs, ops, table):
    """check 1 (resources) on the retimed table, and check 2's first half"""
    pers = {n for n, w, s, p in regs if p}
    bad = []
    for c, op, cond in table:
        cl = RETIME.get((op, c), c)
        if cond & {'C_SYN', 'C_PCM', 'C_PI', 'C_P2', 'C_RING', 'C_NORING'} and cl < 5:
            bad.append(f'{op}: type-dependent in clock {cl} (the ROM is read two clocks ahead: the class is known '
                       f'for the word of clock 5)')
    for cb in combos():
        used = [set() for _ in range(NCLK)]
        wclk = {}
        for c, op in expand(table, cb):
            units, src, dst = ops[op]
            units = {UNIT_MERGE.get(u, u) for u in units}
            if used[c] & units:
                bad.append(f'{cb} clock {c}: {op} uses {used[c] & units} twice')
            used[c] |= units
    return bad


def code_of():
    m = {}
    for f, codes in FIELDS:
        for k, c in enumerate(codes):
            for op in (c if isinstance(c, tuple) else (c,)):
                m[op] = (f, k + 1)
    return m


def build_rom(ops, table):
    """the ROM words per (class, clock) as {field: code}, and check 3"""
    cm = code_of()
    bad = []
    for op in ops:
        if op not in cm:
            bad.append(f'operation {op} has no field code')
    rom = [[{} for _ in range(NCLK)] for _ in range(3)]
    for cb in combos():
        for c, op in expand(table, cb):
            f, k = cm[op]
            w = rom[cb[0]][c]
            if w.get(f, k) != k:
                bad.append(f'class {cb[0]} clock {c}: field {f} needs codes {w[f]} and {k}')
            w[f] = k
    for c in range(5):
        if not (rom[0][c] == rom[1][c] == rom[2][c]):
            bad.append(f'clock {c}: the word differs between the classes (read before the class is known)')
    # the core's rule against the reference in every slot type
    inv = {}
    for f, codes in FIELDS:
        for k, c in enumerate(codes):
            inv[(f, k + 1)] = c if isinstance(c, tuple) else (c,)
    for cb in combos():
        ty, ring, role, last = cb
        q = {'ring': ring == 1, 'noring': ring == 0, 'smu': role == 1, 'sml': role == 2, 'last': last == 1}
        core = []
        for c in range(NCLK):
            for f, _ in FIELDS:
                k = rom[ty][c].get(f)
                if not k:
                    continue
                for op in inv[(f, k)]:
                    if op in ('PCMQ1', 'PCMQ2'):
                        core.append((c, 'PCMQ')); break
                    if q.get(QUAL.get(op), True):
                        core.append((c, op))
        ref = [(c, norm(op)) for c, op in expand(table, cb)]
        if sorted(core) != sorted(ref):
            bad.append(f'slot type {cb}: the core executes {sorted(set(core) - set(ref))} too many, '
                       f'{sorted(set(ref) - set(core))} missing')
    return rom, bad


def avail(r, k):
    """the first clock in which a value written (or read from a memory) by an operation in clock k can be read"""
    if r in BRAM and r not in ('SM0', 'SM1', 'SM2'):
        return k + LAT[BRAM[r]]
    return k + 1


def late_bits(ops, table):
    """FA / FB per (class, clock): set where, in some slot type of the class, a name of the side becomes readable only
    in the operation's clock (it was made in the clock before)"""
    bits = {}
    for cb in combos():
        es = entries(table, cb)
        for c0, c1, k, op in es:
            if op not in ADDSIDE:
                continue
            for s, names in zip(('fa', 'fb'), ADDSIDE[op][:2]):
                for r in names:
                    ws = [avail(r, w[1]) for w in es if r in ops[w[3]][2] and avail(r, w[1]) <= c1]
                    if ws and max(ws) == c1:
                        bits[(cb[0], c1, s)] = 1
    return bits


def entries(table, combo):
    """the slot type's operations as (reference clock, built clock, table index, operation)"""
    h = have(*combo)
    return [(c, RETIME.get((op, c), c), k, op) for k, (c, op, cond) in enumerate(table) if cond <= h]


def check_dataflow(regs, ops, table):
    """check 4: every value an operation reads comes from the same producing operation as in the reference's table.
    The reference: the last earlier operation (by clock, then table order) that wrote the register, writes of the same
    clock not seen. The core as built: an ordinary register the last operation that wrote it in an earlier clock; a name
    of a memory (or the product register) the last read of that memory at least LAT clocks before, still in the output
    register (LATCH_READS: no later read of the memory reached it) or in its copy (COPY: loaded LAT clocks after the
    read, so readable from LAT + 1 on); SM0-2 are loaded one clock after their read. Also the last writer of every
    register in the slot must be the reference's (what the dump shows)."""
    pers = {n for n, w, s, p in regs if p}
    bad = []
    seen = set()
    for cb in combos():
        es = entries(table, cb)
        ref = sorted(es, key=lambda e: (e[0], e[2]))
        mine = sorted(es, key=lambda e: (e[1], e[2]))
        reads = {m: [e[1] for e in es if e[3] in s] for m, s in READOPS.items()}
        at = {e[3]: e[1] for e in es}
        for op, (rt, rsrc, raw) in SPLIT.items():
            if op in at and at[rt] != at[op] + 1:
                bad.append(f'{cb}: {rt} is not one clock after {op}')
        for e in es:
            c0, cop, k, op = e
            side_of = {}
            if op in ADDSIDE:
                for s, names in zip(('fa', 'fb', 'fc'), ADDSIDE[op]):
                    for r in names:
                        side_of[r] = s
            for r in ops[op][1]:
                if r in RAW_OF:
                    continue                                    # the split's internal name (checked above)
                # the clock the core reads it: an adder operand from its operand register in the clock before, a
                # late side (FA / FB) or a late carry in the operation's clock (check 9 below)
                c1 = cop
                s = side_of.get(r)
                if s in ('fa', 'fb'):
                    late = LATEBITS.get((cb[0], cop, s), 0)
                    if late and r not in LATE | STABLE:
                        bad.append(f'{cb}: {op} side {s} is late but {r} has no late path (check 9)')
                    if not late:
                        c1 = cop - 1
                elif s == 'fc' and op not in C_LATE:
                    c1 = cop - 1
                rw = [w for w in ref if r in ops[w[3]][2] and w[0] < c0]
                rsrc = rw[-1][2] if rw else None
                if r in BRAM and r not in ('SM0', 'SM1', 'SM2'):
                    m = BRAM[r]; lat = LAT[m]
                    mw = [w for w in mine if r in ops[w[3]][2] and w[1] <= c1 - lat]
                    msrc = mw[-1][2] if mw else None
                    if mw:
                        kk = mw[-1][1]
                        nxt = min([x for x in reads[m] if x > kk], default=10 ** 6)
                        seen.add((op, r))
                        if (op, r) in LATCH_READS:
                            if c1 > nxt + lat - 1:
                                bad.append(f'{cb}: {op} reads {r} from the output register in {c1}: read in {kk}, '
                                           f'the next read ({nxt}) has replaced it')
                        elif r in COPY:
                            if c1 < kk + lat + 1:
                                bad.append(f'{cb}: {op} reads {r}\'s copy in {c1}, loaded at the end of {kk + lat}')
                            if kk + lat > nxt + lat - 1:                # the copy is taken from the output register in kk + lat
                                bad.append(f'{cb}: {r}\'s copy would take the next read\'s data ({kk} then {nxt})')
                        else:
                            bad.append(f'{cb}: {op} reads {r}: neither an output-register read of the core nor a copy')
                else:
                    mw = [w for w in mine if r in ops[w[3]][2] and w[1] < c1]
                    msrc = mw[-1][2] if mw else None
                    if r in ('SM0', 'SM1', 'SM2') and mw and c1 <= mw[-1][1] + 1:
                        bad.append(f'{cb}: {op} reads {r} in {c1}, loaded at the end of {mw[-1][1] + 1}')
                if rsrc != msrc:
                    bad.append(f'{cb}: {op} (clock {cop}, read in {c1}) reads {r} from entry {msrc}, the reference from {rsrc}')
                if msrc is None and r not in pers:
                    bad.append(f'{cb}: {op} reads {r} before it is written in this slot')
        for r, w, s, p in regs:
            rl = [e[2] for e in ref if r in ops[e[3]][2]]
            ml = [e[2] for e in mine if r in ops[e[3]][2]]
            if (rl[-1] if rl else None) != (ml[-1] if ml else None):
                bad.append(f'{cb}: the last writer of {r} differs ({ml[-1:]} for {rl[-1:]})')
            if len(rl) > 1 and p and rl != ml:
                bad.append(f'{cb}: the writes of {r} come in another order ({ml} for {rl})')
    for x in LATCH_READS - seen:
        bad.append(f'output-register read {x} never happens (the list is stale)')
    return bad


def lifetimes(ops, table, names, copy_delay=0):
    """per slot type: name -> (write clock, last read clock); copy_delay: the copy's write is one clock later"""
    out = []
    for cb in combos():
        v = expand(table, cb)
        lt = {}
        for c, op in v:
            units, src, dst = ops[op]
            for r in src:
                if r in lt:
                    w, rr = lt[r]
                    lt[r] = (w, max(rr, c))
            for r in dst:
                if r in RAW_OF and RAW_OF[r] in names:
                    lt[RAW_OF[r]] = (c, c)                      # the raw sum is held in the ramp's register
                    continue
                if r in names:
                    if r in lt and r not in RAW_OF.values():
                        fail(f'{cb}: {r} written twice in one slot ({lt[r][0]}, {c})')
                    lt[r] = (lt[r][0], c) if r in lt else (c + copy_delay, c + copy_delay)
        out.append((cb, lt))
    return out


def conflict(a, b):
    (wa, ra), (wb, rb) = a, b
    if wa == wb:
        return True
    return not (wb >= ra or wa >= rb)


def allocate(regs, ops, table):
    """check 5: greedy colouring per group, widest names first"""
    width = {n: w for n, w, s, p in regs}
    alloc, nphys, pw = {}, {}, {}
    bad = []
    # every adder destination is in group A or OWN, every multiplier / exp destination in M / E
    for op, (units, src, dst) in ops.items():
        for r in dst:
            if 'ADD' in units and 'ACC' not in units and r not in GROUPS['A'] + OWN + list(RAW_OF):
                bad.append(f'{op} writes {r}: not in group A nor an own flip-flop')
            if 'MUL' in units and r not in BRAM:
                bad.append(f'{op} writes {r}: not a product latch name')
            if 'EXS' in units and r not in GROUPS['E']:
                bad.append(f'{op} writes {r}: not in group E')
    for g, names in GROUPS.items():
        lts = lifetimes(ops, table, set(names), 1 if g in ('L', 'M') else 0)
        order = sorted(names, key=lambda n: -width[n])
        phys = []                                            # list of member lists
        for n in order:
            for k, mem in enumerate(phys):
                ok = all(not (n in lt and m in lt and conflict(lt[n], lt[m])) for cb, lt in lts for m in mem)
                if ok:
                    mem.append(n); alloc[n] = (g, k); break
            else:
                phys.append([n]); alloc[n] = (g, len(phys) - 1)
        nphys[g] = len(phys)
        pw[g] = [max(width[m] for m in mem) for mem in phys]
        # verify (independently of the greedy loop)
        for cb, lt in lts:
            for a in names:
                for b in names:
                    if a < b and alloc[a] == alloc[b] and a in lt and b in lt and conflict(lt[a], lt[b]):
                        bad.append(f'{cb}: {a} and {b} share {alloc[a]} but live at the same time {lt[a]} {lt[b]}')
    return alloc, nphys, pw, bad


def executed(table, rom):
    """the clocks the core runs with the test generic SKIP: every clock whose word is not empty in some class, and the
    clock after an exp ROM read (its output register steps there)"""
    busy = {c for c in range(NCLK) if any(rom[cl][c] for cl in range(3))}
    busy |= {RETIME.get((op, c), c) + 1 for c, op, cond in table if op.startswith('POW_') or op.startswith('LS_')}
    busy |= {RETIME.get((op, c), c) - 1 for c, op, cond in table if op in ADDSIDE}   # the operand registers
    return busy


def r_copy(dst):
    return any(r in COPY for r in dst)


def check_skip(ops, table, rom):
    """check 8: with the empty clocks skipped (the test generic SKIP) every relation of 'the clock after' still holds:
    a copy is loaded in the next executed clock, so a reader of the copy in the same slot needs k + 1 executed"""
    bad = []
    busy = executed(table, rom)
    for cb in combos():
        v = expand(table, cb)
        for c, op in v:
            units, src, dst = ops[op]
            for r in dst:
                if r in COPY or r in ('SM0', 'SM1', 'SM2'):
                    readers = [c2 for c2, op2 in v if c2 > c and r in ops[op2][1]]
                    if readers and r in COPY and c + 1 not in busy:
                        bad.append(f'{cb}: {r} read in {c}, its copy needs clock {c + 1}, which SKIP skips')
            # the output-register stages (state RAM, exp ROM and its low bits) step in every executed clock: between the
            # read and its use there must be an executed clock
            if op.startswith('POW_') and c + 1 not in busy:
                bad.append(f'{cb}: {op} in {c}: clock {c + 1} is skipped (the exp ROM\'s output register)')
            if op.startswith('STR_') or op.startswith('LS_'):
                use = min(c2 for c2, op2 in v if c2 > c and set(dst) & set(ops[op2][1]))
                if not any(x in busy for x in range(c + 1, use)) or (r_copy(dst) and c + 2 not in busy):
                    bad.append(f'{cb}: {op} in {c}, used in {use}: no executed clock between (output register)')
    return bad


def check_pcm(table):
    """check 6"""
    bad = []
    for cb in combos():
        if cb[0] == 0:
            continue
        v = expand(table, cb)
        at = {op: c for c, op in v}
        if at['PCMQ1'] != at['GL_PCMA'] + 1 or at['PCMQ2'] != at['GL_PCMB_I' if cb[0] == 1 else 'GL_PCMB_2'] + 1:
            bad.append(f'{cb}: a request strobe is not one clock after its address glue')
        if at['PCMD1'] != 80 or at['PCMD2'] != 81:
            bad.append(f'{cb}: the data deadlines are not clocks 80 / 81')
        first1 = min(c for c, op in v if op in ('ADD_T23', 'EXS_W1P'))
        first2 = min(c for c, op in v if op in ('ADD_T25_I', 'ADD_T25_2', 'EXS_W2P'))
        if first1 <= 80 or first2 <= 81:
            bad.append(f'{cb}: PD1 / PD2 read before the deadline')
    return bad


# ---- output --------------------------------------------------------------------------------------------------------
def cname(f, op):
    """the VHDL name of a code: FIELD_OP, without a doubled prefix"""
    return op if op.startswith(f.upper() + '_') else f'{f.upper()}_{op}'


def field_layout():
    pos, lay = 0, {}
    for f, codes in FIELDS:
        w = max(1, (len(codes)).bit_length())
        lay[f] = (pos, w)
        pos += w
    for f in ('fa', 'fb'):                       # the late bits (generated from the data flow, not operations)
        lay[f] = (pos, 1)
        pos += 1
    return lay, pos


def vhdl(regs, ops, table, rom, alloc, nphys, pw, roms):
    lay, wbits = field_layout()
    L = []
    a = L.append
    a(headers.text('--', 'nuked').rstrip('\n'))
    a('-- The LA32 core\'s control ROM, register allocation, debug indices and the exp / log-sine ROM (README 4.3 - 4.6).')
    a('-- A source of the design (committed), written by hdl/la32/tools/gen_ctl.py from model/tools/la32/la32sched.h and')
    a('-- model/emu/la32/la32_rom.h; the checks the core relies on ran when it was written (gen_ctl.py --report).')
    a('-- make check-la32-pkg requires this file to be what the generator gives, byte for byte. Do not edit it: change')
    a('-- the sources, then make write-chip-pkgs.')
    a('library ieee;\nuse ieee.std_logic_1164.all;\nuse ieee.numeric_std.all;\n')
    a('package la32_gen_pkg is')
    a(f'  constant UW_BITS : natural := {wbits};')
    for f in list(dict(FIELDS)) + ['fa', 'fb']:
        p, w = lay[f]
        a(f'  constant F_{f.upper()}_LO : natural := {p};  constant F_{f.upper()}_W : natural := {w};')
    for f, codes in FIELDS:
        for k, c in enumerate(codes):
            nm = c[0] if isinstance(c, tuple) else c
            a(f'  constant {cname(f, nm)} : natural := {k + 1};')
    a('  subtype uw_t is std_logic_vector(UW_BITS - 1 downto 0);')
    a('  type urom_t is array (0 to 511) of uw_t;          -- address = class (2 bits) & clock (7 bits)')
    a('  constant UROM : urom_t := (')
    ent = []
    for cl in range(3):
        for c in range(NCLK):
            w = 0
            for f, k in rom[cl][c].items():
                w |= k << lay[f][0]
            for f in ('fa', 'fb'):
                w |= LATEBITS.get((cl, c, f), 0) << lay[f][0]
            if w:
                ent.append(f'    {cl * 128 + c} => "{w:0{wbits}b}"')
    a(',\n'.join(ent) + ',\n    others => (others => \'0\'));')
    # allocation
    for g in GROUPS:
        a(f'  constant N{g} : natural := {nphys[g]};    -- physical registers of group {g}, widths {pw[g]}')
        a(f'  constant W{g} : natural := {max(pw[g])};')
    for n in sorted(alloc, key=lambda n: (alloc[n], n)):
        a(f'  constant {alloc[n][0]}_{n} : natural := {alloc[n][1]};')
    # debug: every temporary of the reference in LA32S_REGS order (the R line's order)
    temps = [(n, w, s) for n, w, s, p in regs if not p]
    a(f'  constant NT : natural := {len(temps)};')
    for k, (n, w, s) in enumerate(temps):
        a(f'  constant D_{n} : natural := {k};')
    a('  type nat_array is array (natural range <>) of natural;')
    a('  constant DW : nat_array(0 to NT - 1) := (' + ', '.join(str(w) for n, w, s in temps) + ');')
    # ROMs
    pr, pd, ls, rr = roms['powrom'], roms['powdrom'], list(roms['logsin']), roms['la32_resrom']
    a('  type trom_t is array (0 to 1023) of std_logic_vector(15 downto 0);')
    a('  -- 0-511: powrom (bits 11-0) and powdrom (bits 15-12) at one address; 512-1023: the log-sine ROM (bits 12-0)')
    a('  constant TROM : trom_t := (')
    vals = [pr[i] | pd[i] << 12 for i in range(512)] + ls
    a(',\n'.join('    ' + ', '.join(f'x"{v:04X}"' for v in vals[k:k + 8]) for k in range(0, 1024, 8)) + ');')
    busy = sorted(executed(table, rom))
    nxt = [min([b for b in busy if b > c], default=0) for c in range(NCLK)]
    a('  -- the next clock whose word is not empty in some class (the core\'s test generic SKIP; README workaround 1)')
    a('  constant NEXTC : nat_array(0 to 95) := (' + ', '.join(str(x) for x in nxt) + ');')
    a('  type res_t is array (0 to 7) of unsigned(7 downto 0);')
    a('  constant RESROM : res_t := (' + ', '.join(f'x"{v:02X}"' for v in rr) + ');')
    a('end package;')
    return '\n'.join(L) + '\n'


def main():
    args = sys.argv[1:]
    report = '--report' in args
    regs, ops, table = parse()
    roms = rom_tables()
    bad = check_table(regs, ops, table)
    rom, b = build_rom(ops, table); bad += b
    global LATEBITS
    LATEBITS = late_bits(ops, table)
    bad += check_dataflow(regs, ops, table)
    alloc, nphys, pw, b = allocate(regs, ops, table); bad += b
    bad += check_pcm(table)
    bad += check_skip(ops, table, rom)
    for n, lim in (('powrom', 4096), ('powdrom', 16), ('logsin', 8192), ('la32_resrom', 256)):
        if max(roms[n]) >= lim or min(roms[n]) < 0:
            bad.append(f'{n} does not fit its field')
    if bad:
        print('\n'.join(bad[:40]), file=sys.stderr)
        fail(f'{len(bad)} check(s) failed')
    lay, wbits = field_layout()
    nwords = sum(1 for cl in range(3) for c in range(NCLK) if rom[cl][c])
    summary = (f'gen_ctl: {len(table)} table entries, 30 slot types: checks 1-8 pass; control ROM 3 x {NCLK} words of '
               f'{wbits} bits ({nwords} not empty); allocation ' +
               ', '.join(f'{g} {nphys[g]} registers ({sum(pw[g])} bits) for {len(GROUPS[g])} names' for g in GROUPS))
    if report:
        print(summary)
        for g in GROUPS:
            for k in range(nphys[g]):
                print(f'  {g}{k} ({pw[g][k]} bits): ' + ', '.join(n for n in GROUPS[g] if alloc[n] == (g, k)))
        names = {0: 'synth', 1: 'pcm-i', 2: 'pcm-2'}
        inv = {}
        for f, codes in FIELDS:
            for k, c in enumerate(codes):
                inv[(f, k + 1)] = '/'.join(c) if isinstance(c, tuple) else c
        for cl in range(3):
            print(f'class {names[cl]}:')
            for c in range(NCLK):
                if rom[cl][c]:
                    print(f'  {c:2d}  ' + '  '.join(inv[(f, k)] for f, k in rom[cl][c].items()))
        return
    if not args:
        fail('usage: gen_ctl.py OUT.vhd | --report')
    open(args[0], 'w').write(vhdl(regs, ops, table, rom, alloc, nphys, pw, roms))
    print(summary)


if __name__ == '__main__':
    main()
