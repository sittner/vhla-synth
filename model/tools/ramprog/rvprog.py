# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The reverb chip (MB87126) as a step machine: one product and one add per step, run from a control table of 128 rows.

The chip's own control (which operand each step multiplies, where the product goes) is in the chip's mask and not readable on
the D-550 (no data path back from IC9; docs/mb87126.md, "Machine"). The table here is compiled from the bit-exact write formulas
(FORMULAS below: the memory writes of model/emu/mb87126_core.h, the output stage of "DAC output", the tone inputs of "Steps
13 / 53") under timing rules that the formulas themselves show:
  - one product per step: coefficient c is multiplied at step c (every coefficient is used once; c3F's product, the sum
    c7E x R79 + c7F x R7B and the two output sums are formed once and used several times);
  - the product of step c is added at step c + 1; a store at step w takes the sum as it stands at the start of w, i.e. through
    the product of step w - 2 (true for every store: the last product of every sum is at w - 2);
  - the data bus word of the slot of step r (a memory read, or in a refresh step a word an outside chip drives: the LA32, the
    chorus chip, or nobody) is usable from step r + 2 (its slot on the DRAM bus is r + 2), a written value from w + 1;
  - a sum may start from 0, from a held value (a read or a held sum: the "plain" terms), or continue the value just stored
    (W20 after W1A, W68 after W64); a store saturates the accumulator in place (measured 2026-11-15: W64 forced into
    saturation, W68 = the saturated word's result, not the raw sum's). Every read-out of an accumulator (a store, a held sum
    as an operand or a plain term) passes the saturator, except the two nibble stores 3B / 7B (bench: unsaturated) [O for
    the held sums: never reached by data].
Accumulators and operand registers are allocated by their live ranges. The compiled result is ROWS: one row per step, and the
machine (Machine, Chip) runs from the rows alone; the C++ step machine (model/emu/mb87126_step.h) runs the same rows, emitted
into model/emu/mb87126_step_table.h by `rvprog.py emit`.

  python3 rvprog.py table             the control table (one row per step) and the register counts
  python3 rvprog.py check             the machine against the formulas on random values (incl. saturation); no assets needed
  python3 rvprog.py captures          needs the stored captures: the DRAM captures (every write, frames in sequence) and the DAC words of
                                      the Dimension captures, both from the same table (docs/mb87126.md, gate 1)
  python3 rvprog.py emit [--check]    write (or compare) model/emu/mb87126_step_table.h
  python3 rvprog.py dump PROG FILE    run the Chip on a script (see run_script) and write the per-step dump
Planted faults for the fault test (env RVPROG_FAULT): 'row' = c74 takes R72 (an output-stage row wrong), 'round' = products
without the +1 of negative products."""
import os, random, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import headers  # noqa: E402  (the licence header the generated file starts with)
FAULT = os.environ.get('RVPROG_FAULT', '')

# memory op per step (captured with the logic analyser 2026-11-11, the same for every program): R read, W write, - /RAS-only refresh
OPS = "-RRRRWRR-WRRW-R-WRRWRWRRW-WWRRR-WRRWRWR-R-R-R-R-WRRW-WRRRRRRRRRR-RRRRWRWWRWRW-R-WWRWWRWRRWWRRWR-WRRWWR-RW-RW--R--RRWRRRRRRWRW-W-"
# outside words on the DRAM data bus, each in the slot of a refresh step (docs/mb87126.md, "Reference as a step machine": the bus slots); read like a
# memory word: 256 x s + 255 for a 16-bit word s on DR23..DR8 (offset binary, bit 23 inverted like a stored word; DR7..DR0
# undriven, pulled up), all ones (7FFFFF after the inversion) where nobody drives [O]
BUS_IN = {0x0D: 'LA32 lower partial 2 (slot 15)', 0x0F: 'undriven (c11)', 0x1F: 'chorus output L (/DOE)',
          0x2D: 'LA32 lower partial 1 (slot 47)', 0x2F: 'undriven (c31)', 0x4D: 'LA32 upper partial 2 (slot 79)',
          0x4F: 'undriven (c51)', 0x5F: 'chorus output R (/DOE)', 0x6D: 'LA32 upper partial 1 (slot 111)', 0x6F: 'undriven (c71)'}
MEM = ''.join('X' if s in BUS_IN else OPS[s] for s in range(128))       # X = a refresh step whose slot carries an outside word
UNDRIVEN = 0x7FFFFF
EXTERNAL = {0x13, 0x23, 0x33, 0x53, 0x63, 0x73}   # memory writes whose sum takes an outside word (not comparable without it)
LA32_STEPS = (0x0D, 0x2D, 0x4D, 0x6D)          # the order of the la32 tuple: lower 2, lower 1, upper 2, upper 1
CHORUS_STEPS = (0x1F, 0x5F)                     # chorus output L, R


def bus_word(s):
    """the data bus value of a slot driven with the 16-bit word s (signed)"""
    return s * 256 + 255


# store or held sum = terms. Keys: two hex digits = a memory write at that step; D + two hex digits = a store to the DAC bus at
# that step; a name = a held sum. Terms: cc*Rss = coefficient of step cc x the value read at ss, Xss = the outside word of the
# slot of step ss, Wss = the value stored at ss, a name = a held sum; a term without '*' is a plain term (added unmultiplied)
FORMULAS = """
S   = 7E*R79 + 7F*R7B
05  = 02*S + 03*R01
09  = 04*S + 05*R02 + 07*R03
0C  = R03 + 08*R06 + 0A*W09
10  = R06 + 0D*W0C + 0E*R0A
15  = R0A + 12*W10 + 13*R0E
18  = R0E + 16*W15
T   = R01 + 06*W05
1B  = 09*T + 19*W18
1A  = R12 + 14*R11 + 15*R11 + 17*R14 + 18*R14
20  = W1A + 1A*R14 + 1B*R14 + 1C*R16 + 1E*R16
25  = 22*W20 + 23*R12
30  = 24*R1E + 25*R1E + 26*W25 + 27*W25 + 28*R21 + 29*R21 + 2A*R22 + 2B*R22 + 2C*R24 + 2E*R24
35  = 32*W30 + 33*W25
U   = 3F*R3C
45  = 42*R3D + 43*R3E
47  = 44*R3F + 45*R41
48  = U + 46*W45
4A  = U + 48*W47
4C  = 49*R42 + 4A*R43
50  = 4D*R44 + 4E*R46
51  = U + 4F*W4C
54  = U + 52*W50
56  = 53*R49 + 54*R4B
59  = U + 57*W56
5D  = 5A*R4E + 5B*R57
60  = U + 5E*W5D
5A  = 7D*R78 + 0C*R07 + 1D*R17 + 2F*R28 + 3A*R37 + 3B*R38 + 3C*R39 + 40*R3D + 4B*R42 + 55*R4B + 58*R52
7C  = 0B*R04 + 0F*R0B + 2D*R26 + 38*R36 + 3D*R3A + 3E*R3B + 47*R41 + 4C*R44 + 56*R4E + 7A*R77
64  = R58 + 59*R55 + 5C*R55 + 5D*R5B + 62*R5B
68  = W64 + 63*R55 + 64*R55 + 65*R61 + 66*R61
6B  = 68*R58 + 69*W68
7A  = 67*R62 + 6E*R62 + 6A*R65 + 6B*R65 + 6C*W6B + 6D*W6B + 6F*R67 + 72*R67 + 73*R6A + 78*R6A
7E  = 7B*W7A + 7C*W6B
23  = 1F*R1C + 20*R1D + 21*X1F
63  = 5F*R5C + 60*R5E + 61*X5F
13  = 10*X0D + 11*X0F
33  = R2E + 30*X2D + 31*X2F
53  = 50*X4D + 51*X4F
73  = R6E + 70*X6D + 71*X6F
OU  = 34*R2A + 35*R2C + 36*R31
D3B = 39*OU
D43 = 41*OU
OL  = 74*R71 + 75*R72 + 76*R74
D7B = 79*OL
D03 = 01*OL
D39 = 37*R32
D79 = 77*R75
"""
if FAULT == 'row':
    FORMULAS = FORMULAS.replace('74*R71 + 75*R72', '74*R72 + 75*R72')
NOSAT = {0x3B, 0x7B}             # the nibble stores: no saturation (measured 2026-11-15, "DAC output")

# what each sum is and where it was shown (docs/mb87126.md sections; counts as documented there)
WHY = {
    'S': 'reverb input c7E dry L + c7F dry R, across the frame boundary ("Arithmetic", verify.py W05)',
    0x05: 'first section ("Arithmetic", verify.py)', 0x09: 'allpass 1 + delay-type input ("Arithmetic", verify.py)',
    0x0C: 'allpass 2 (verify.py)', 0x10: 'allpass 3 (verify.py)', 0x15: 'allpass 4 (verify.py)', 0x18: 'diffused signal (verify.py)',
    'T': 'first-section output y = c06 w + w[n-M] ("Arithmetic", gate type)', 0x1B: 'input line + echo c19 x R18 (measured 2026-11-29)',
    0x1A: 'upper low EQ section 1, fine parts (heqcheck.py)', 0x20: 'upper low EQ section 2, continues W1A (heqcheck.py)',
    0x25: 'upper low EQ output (verify.py)', 0x30: 'upper high EQ, fine parts (heqcheck.py)', 0x35: 'upper EQ output (verify.py)',
    'U': 'comb input c3F x R3C, used by six writes (verify.py)',
    0x45: 'comb 1 damping (verify.py)', 0x47: 'comb 2 damping', 0x48: 'comb 1 write', 0x4A: 'comb 2 write', 0x4C: 'comb 3 damping',
    0x50: 'comb 4 damping', 0x51: 'comb 3 write', 0x54: 'comb 4 write', 0x56: 'comb 5 damping', 0x59: 'comb 5 write',
    0x5D: 'comb 6 damping', 0x60: 'comb 6 write',
    0x5A: 'wet sum side 0, R78 of the frame before (verify.py)', 0x7C: 'wet sum side 1 (verify.py)',
    0x64: 'lower low EQ section 1 (verify.py)', 0x68: 'lower low EQ section 2, continues W64 (bench: saturated word)',
    0x6B: 'lower low EQ output (verify.py)', 0x7A: 'lower high EQ (verify.py)', 0x7E: 'lower EQ output (verify.py)',
    0x23: 'dry sum L + chorus return c21 x (256 out + 255) (core_check)', 0x63: 'dry sum R + chorus return c61 (core_check)',
    0x13: 'lower partial 2 alone ("Steps 13 / 53", tonesteps.py)', 0x33: 'lower tone input = R2E + partial 1 (tonesteps.py)',
    0x53: 'upper partial 2 alone (tonesteps.py)', 0x73: 'upper tone input = R6E + partial 1 (tonesteps.py)',
    'OU': 'UPPER (R) output sum ("DAC output"; R31 = W63 of the frame before: "Reference as a step machine")',
    ('D', 0x3B): 'UPPER nibble word, 16 x volume, unsaturated (dacround.py)', ('D', 0x43): 'UPPER DAC word (dacround.py)',
    'OL': 'LOWER (L) output sum ("DAC output")',
    ('D', 0x7B): 'LOWER nibble word, on the bus at slots 0-5 of the next frame (dacround.py)',
    ('D', 0x03): 'LOWER DAC word, the frame after its sum (dacround.py)',
    ('D', 0x39): 'Y3a, the chorus input of the lower tone (bench: c37 halves Y3a only)',
    ('D', 0x79): 'Y3b, the chorus input of the upper tone (bench: c77 halves Y3b only)'}
HELD = ('S', 'T', 'U', 'OU', 'OL')


def parse():
    sums = {}
    for line in FORMULAS.strip().splitlines():
        name, rhs = (x.strip() for x in line.split('='))
        terms = []
        for t in rhs.split('+'):
            t = t.strip()
            if '*' in t:
                c, x = t.split('*'); terms.append(('p', int(c, 16), x))
            else: terms.append(('plain', None, t))
        key = name if name in HELD else ('D', int(name[1:], 16)) if name[0] == 'D' else int(name, 16)
        sums[key] = terms
    return sums


SUMS = parse()


def store_step(k):
    return k if isinstance(k, int) else k[1] if isinstance(k, tuple) else None


def coef(w, x):
    """product rule of the chip (mb87126_core.h prod()): coefficient word w (14 bits) x value, floor to the LSB, +1 if negative"""
    e, m = w >> 12 & 3, w & 0xfff
    m = m - 4096 if m & 0x800 else m
    q = x * m * (4 ** e if e else 1)
    return (q >> (13 if e else 21)) + (q < 0 and FAULT != 'round')


def clamp(x):
    return max(-(1 << 23), min((1 << 23) - 1, x))


def before(c, ref):
    """the time of step c as its latest occurrence strictly before ref (circular frame, unrolled)"""
    return ref - 1 - (ref - 1 - c) % 128


def name(k):
    return k if isinstance(k, str) else f'W{k:02X}' if isinstance(k, int) else f'D{k[1]:02X}'


class Row:
    """one step of the control table (the step ROM word). Fields:
      mem   R read, W write, X refresh step whose slot carries an outside word, - refresh
      ld    operand register that receives this slot's data: for R / X the bus word at step s + 2, for W the stored value at s + 1
      src   product operand: ('o', i) operand register i, ('a', i) accumulator i (a held sum, read through the saturator), None
      dst   accumulator the product is added to at step s + 1
      mode  how: 'add' (acc += P), 'set' (acc = P), ('o', i) (acc = operand i + P), ('a', j) (acc = sat(acc j) + P)
      st    accumulator stored at this step (saturated and written back, unless sat is False), or None
      sat   the store saturates (all but the nibble stores 3B / 7B)
      dc    the store goes to the DAC bus (else to memory: mem = W)"""
    __slots__ = ('s', 'mem', 'ld', 'src', 'dst', 'mode', 'st', 'sat', 'dc', 'why')

    def __init__(self, s):
        self.s, self.mem, self.ld, self.src, self.dst, self.mode = s, MEM[s], None, None, None, None
        self.st, self.sat, self.dc, self.why = None, True, False, []


class Compiled:
    """control table: per step the product (operand), the add (destination, base), the store; register allocation"""
    def __init__(self):
        self.err = []
        uses = {}                                        # held sum -> [(user, kind, coefficient)]
        for k, terms in SUMS.items():
            for typ, c, x in terms:
                if x in HELD: uses.setdefault(x, []).append((k, typ, c))
        self.sum_iv = {}                                 # sum -> (first add time, end time), unrolled
        self.prod = {}                                   # step c -> (sum, operand)
        self.plain = {}                                  # sum -> plain operand
        self.first = {}                                  # sum -> step of its first product
        for k, terms in SUMS.items():
            ref = self.end_of(k, uses)
            pts = [before(c, ref) for typ, c, x in terms if typ == 'p']
            for typ, c, x in terms:
                if typ == 'p':
                    if c in self.prod: self.err.append(f'coefficient {c:02X} used twice')
                    self.prod[c] = (k, x)
                else: self.plain[k] = x
            self.sum_iv[k] = (min(pts) + 1, ref)
            self.first[k] = min(pts) % 128
            if store_step(k) is not None and max(pts) != ref - 2:
                self.err.append(f'{name(k)}: last product not at w - 2')
        # a plain Wss that is a sum stored at the step of the first product or the step after: the accumulator goes on
        self.chain = {}
        for k, x in self.plain.items():
            if x[0] == 'W' and int(x[1:], 16) in SUMS and (int(x[1:], 16) - self.first[k]) % 128 in (0, 1):
                self.chain[k] = int(x[1:], 16)
        self.alloc_acc()
        self.alloc_opr()
        self.check_avail()
        self.rows = self.make_rows()

    @staticmethod
    def end_of(k, uses):
        w = store_step(k)
        if w is not None: return w if w > 4 else w + 128           # W05 / W09 / D03 follow a sum that ends the frame before
        last = []
        for user, typ, c in uses[k]:
            uw = store_step(user)
            ref = uw if uw > 4 else uw + 128
            if typ == 'p': last.append(before(c, ref))
            else:                                                   # plain: added with the user's first product
                pts = [before(c2, ref) for t2, c2, x2 in SUMS[user] if t2 == 'p']
                last.append(min(pts) + 1)
        return max(last)

    def alloc_acc(self):
        groups, done = [], set()                             # chains share an accumulator
        for k in self.sum_iv:
            if k in done: continue
            g = [k]
            for a, b in self.chain.items():
                if b == k: g.append(a)
                if a == k: g.insert(0, b)
            done |= set(g)
            groups.append(g)
        ivs = [(min(self.sum_iv[k][0] for k in g), max(self.sum_iv[k][1] for k in g), g) for g in groups]
        self.acc_of, self.nacc = self.color(ivs)

    def alloc_opr(self):
        """operand values (reads, outside words, stored values) live from availability to their last use"""
        last = {}
        for c, (k, x) in self.prod.items():
            if x[0] in 'RWX': last.setdefault(x, []).append(before(c, self.sum_iv[k][1]))
        for k, x in self.plain.items():
            if x[0] in 'RWX' and k not in self.chain: last.setdefault(x, []).append(self.sum_iv[k][0])
        ivs = []
        self.avail = {}
        for x, ts in last.items():
            r = int(x[1:], 16); a = r + (1 if x[0] == 'W' else 2)
            u = max(ts)
            while u < a: u += 128
            while u - a >= 128: u -= 128
            self.avail[x] = (a, u)
            ivs.append((a, u + 1, [x]))
        self.opr_of, self.nopr = self.color(ivs)

    @staticmethod
    def color(ivs):
        """greedy circular interval colouring; ivs = (start, end exclusive, members)"""
        busy, out = [], {}
        def clash(a, b, c, d):
            return any(a < d + s and c + s < b for s in (-256, -128, 0, 128, 256))
        for s, e, g in sorted(ivs, key=lambda x: (x[1] - x[0] < 0, x[0])):
            for i, lst in enumerate(busy):
                if not any(clash(s, e, a, b) for a, b in lst): lst.append((s, e)); break
            else:
                busy.append([(s, e)]); i = len(busy) - 1
            for m in g: out[m] = i
        return out, len(busy)

    def check_avail(self):
        for c, (k, x) in self.prod.items():
            if x[0] in 'RWX':
                d = (c - int(x[1:], 16)) % 128
                if d < (1 if x[0] == 'W' else 2): self.err.append(f'{c:02X} x {x}: operand not yet available')
        for x in self.opr_of:
            r = int(x[1:], 16)
            want = 'W' if x[0] == 'W' else 'X' if x[0] == 'X' else 'R'
            if MEM[r] != want: self.err.append(f'{x}: step {r:02X} is {MEM[r]}, not {want}')

    def make_rows(self):
        rows = [Row(s) for s in range(128)]
        for x, i in self.opr_of.items():
            rows[int(x[1:], 16)].ld = i
        for c, (k, x) in self.prod.items():
            r = rows[c]
            r.src = ('a', self.acc_of[x]) if x in HELD else ('o', self.opr_of[x])
            r.dst = self.acc_of[k]
            if c == self.first[k]:
                b = self.plain.get(k)
                r.mode = 'add' if k in self.chain else 'set' if b is None else ('a', self.acc_of[b]) if b in HELD \
                    else ('o', self.opr_of[b])
            else: r.mode = 'add'
            r.why.append(f'c{c:02X} x {x} -> {name(k)}')
        for k in SUMS:
            w = store_step(k)
            if w is None: continue
            r = rows[w]
            if r.st is not None: self.err.append(f'step {w:02X} stores twice')
            r.st, r.sat, r.dc = self.acc_of[k], w not in NOSAT or not isinstance(k, tuple), isinstance(k, tuple)
            if not r.dc and r.mem != 'W': self.err.append(f'{name(k)}: step {w:02X} is not a write step')
            if r.dc and r.mem == 'W': self.err.append(f'{name(k)}: a DAC-bus store on a memory write step')
        for r in rows:
            if r.mem == 'W' and r.st is None: self.err.append(f'step {r.s:02X} writes memory without a store')
        return rows

    def table(self):
        lines = [f' {"st":2s}  {"m":1s}  {"ld":2s}  {"product":30s}  {"add (at s + 1)":17s}  {"store":26s}  why']
        def reg(t): return f'{"opr" if t[0] == "o" else "acc"}{t[1]}'
        for r in self.rows:
            ld = f'o{r.ld}' if r.ld is not None else '  '
            mem = r.mem
            if r.src:
                prod = f'c{r.s:02X} x {self.prod[r.s][1]:4s}({reg(r.src)})'
                mode = 'acc{} += P'.format(r.dst) if r.mode == 'add' else f'acc{r.dst} = P' if r.mode == 'set' \
                    else f'acc{r.dst} = {reg(r.mode)} + P'
            else: prod, mode = '', ''
            st = ''
            if r.st is not None:
                st = f'acc{r.st} -> {"DAC bus" if r.dc else "memory"}' + ('' if r.sat else ' (no sat)')
            k = self.prod[r.s][0] if r.s in self.prod else None
            why = WHY.get(k, '') if k is not None else ''
            if r.s in BUS_IN: why = (why + '; ' if why else '') + 'bus: ' + BUS_IN[r.s]
            if r.st is not None:
                ks = [k2 for k2 in SUMS if store_step(k2) == r.s][0]
                why = (why + '; ' if why else '') + f'stores {name(ks)}'
            lines.append(f' {r.s:02X}  {mem}  {ld}  {prod:30s}  {mode:17s}  {st:26s}  {why}')
        return '\n'.join(lines)


def sat_out(v, sat):
    return clamp(v) if sat else v


class Machine:
    """runs the control table (ROWS) alone; values only through registers. The data bus value of each step's slot (a read or an
    outside word) is given by the caller; step() returns the stored value (None if the row stores nothing). Pipeline registers:
    the bus word of step r reaches its operand register at r + 2 (two-deep read pipeline), a stored value at w + 1, a product
    formed at step c is added at c + 1."""
    def __init__(self, cp, words):
        self.rows, self.w = cp.rows, words
        self.acc = [0] * cp.nacc; self.opr = [0] * cp.nopr
        self.rp = [None, None]                               # read pipeline: (register, value) due in 1 / 2 steps
        self.wf = None                                       # stored value due next step
        self.P = None                                        # (destination, mode, product) formed in the step before
        self.Pv = 0                                          # the product formed in this step (for the dump)
        self.t = 0

    def step(self, bus=None):
        r = self.rows[self.t % 128]
        for ld in (self.rp[0], self.wf):                     # loads due now
            if ld is not None: self.opr[ld[0]] = ld[1]
        self.rp = [self.rp[1], None]; self.wf = None
        out = None
        if r.st is not None:                                 # store: through the saturator, written back in place
            v = self.acc[r.st]
            if r.sat: v = clamp(v); self.acc[r.st] = v
            out = v
            if r.mem == 'W' and r.ld is not None: self.wf = (r.ld, v)
        newP = None; self.Pv = 0
        if r.src is not None:                                # product of this step
            v = self.opr[r.src[1]] if r.src[0] == 'o' else clamp(self.acc[r.src[1]])
            self.Pv = coef(self.w[r.s], v)
            newP = (r.dst, r.mode, self.Pv)
        if self.P is not None:                               # add of the product of the step before
            d, mode, p = self.P
            if mode == 'add': self.acc[d] += p
            elif mode == 'set': self.acc[d] = p
            elif mode[0] == 'o': self.acc[d] = self.opr[mode[1]] + p
            else: self.acc[d] = clamp(self.acc[mode[1]]) + p
        self.P = newP
        if r.mem in 'RX' and r.ld is not None and bus is not None: self.rp[1] = (r.ld, bus)
        self.t += 1
        return out


def word16(v, sat):
    """the DAC bus word of a store: bits 23..8 of the saturated value; unsaturated (nibble stores): the sign and bits 22..8"""
    return v >> 8 if sat else ((v >> 8) & 0x7FFF) - (0x8000 if v < 0 else 0)


def hx(v, digits):
    return f'{v & ((1 << (4 * digits)) - 1):0{digits}X}'


class Chip:
    """the machine with its 16 K-word memory (address a at frame n = cell (a + n) mod 16384), the outside words in their slots,
    the DAC bus output register and the board's DAC latches (IC11 nibble, word): the whole chip from the rows"""
    def __init__(self, cp, words, addrs, dump=None):
        self.cp, self.m, self.addr, self.mem, self.n = cp, Machine(cp, words), addrs, [0] * 16384, 0
        self.dc = 0; self.bus = {}; self.nib = {0x3B: 0, 0x7B: 0}
        self.dac_l = self.dac_u = 0; self.dump = dump

    def frame(self, la32=(0, 0, 0, 0), chorus=(0, 0), feed=None):
        """one frame. la32 = 16-bit words (lower 2, lower 1, upper 2, upper 1), chorus = output (L, R). feed(s) -> a value
        replaces the memory read / outside word of step s (captures), or None to keep the chip's own"""
        drive = dict(zip(LA32_STEPS, la32)); drive.update(zip(CHORUS_STEPS, chorus))
        out = {}
        for s in range(128):
            r = self.m.rows[s]; cell = (self.addr[s] + self.n) & 0x3fff
            v = None
            if r.mem == 'R': v = self.mem[cell]
            elif r.mem == 'X': v = bus_word(drive[s]) if s in drive else UNDRIVEN
            if feed is not None and r.mem in 'RX':
                f = feed(s)
                if f is not None: v = f
            st = self.m.step(v)
            if st is not None: out[s] = st
            if r.mem == 'W': self.mem[cell] = st
            if r.dc:
                self.dc = word16(st, r.sat); self.bus[s] = self.dc
                if s in self.nib: self.nib[s] = self.dc & 15
                elif s == 0x43: self.dac_u = (self.dc << 4) | self.nib[0x3B]
                elif s == 0x03: self.dac_l = (self.dc << 4) | self.nib[0x7B]
            if self.dump is not None: self.dump_line(s, r, cell, v, st)
        self.n += 1
        return out

    def dump_line(self, s, r, cell, v, st):
        m = self.m
        mop = {'R': 1, 'W': 2, 'X': 3}.get(r.mem, 0)
        data = st if r.mem == 'W' else v if r.mem in 'RX' else 0
        f = [hx(self.n, 8), f'{s:02X}'] + [hx(a, 8) for a in m.acc] + [hx(o, 6) for o in m.opr] + \
            [hx(m.Pv, 8), str(mop), hx(cell if mop else 0, 4), hx(data or 0, 6), hx(self.dc, 4), hx(self.dac_l, 5), hx(self.dac_u, 5)]
        self.dump.write(' '.join(f) + '\n')


# ---------------------------------------------------------------------------------------------------------------- checks
def formula(k, cur, prev, stv, words, held):
    """direct evaluation of a sum (for the random check): cur / prev = slot values (reads, outside words) of this / the previous
    frame, stv = this frame's stored values, held = the held sums (read through the saturator)"""
    tot = 0
    for typ, c, x in SUMS[k]:
        if x in HELD: v = clamp(held[x])
        elif x[0] == 'W': v = stv[int(x[1:], 16)]
        else:
            r = int(x[1:], 16)
            v = (prev if k == 0x5A and r == 0x78 else cur)[r]        # W5A takes R78 of the frame before (78 is read after 5A)
        tot += v if typ == 'plain' else coef(words[c], v)
    return tot


def check_random(cp, frames=400, seed=1):
    """the machine (fed with random slot values) against the formulas evaluated directly: every store, incl. saturation"""
    rnd = random.Random(seed)
    words = [rnd.choice((rnd.randrange(1 << 14), 0x1000 | rnd.randrange(4096), rnd.randrange(4096))) for _ in range(128)]
    m = Machine(cp, words)
    prev = [0] * 128; bad = n = 0; olp = 0
    for f in range(frames):
        cur = [0] * 128; stv = {}
        for s in range(128):
            if MEM[s] in 'RX': cur[s] = rnd.randrange(-(1 << 23), 1 << 23) if rnd.random() < .5 else rnd.randrange(-5000, 5000)
        held = {'S': formula('S', prev, prev, {}, words, {}) if f else 0, 'OL': olp}
        for s in range(128):
            if s == 0x06 + 1: held['T'] = formula('T', cur, prev, stv, words, held)
            if s == 0x3F + 1: held['U'] = formula('U', cur, prev, stv, words, held)
            if s == 0x36 + 1: held['OU'] = formula('OU', cur, prev, stv, words, held)
            if s == 0x76 + 1: held['OL'] = formula('OL', cur, prev, stv, words, held)
            k = s if s in SUMS else ('D', s) if ('D', s) in SUMS else None
            if k is not None:
                hs = dict(held, OL=olp) if k == ('D', 0x03) else held           # the LOWER word: the sum of the frame before
                stv[s] = sat_out(formula(k, cur, prev, stv, words, hs), not (isinstance(k, tuple) and s in NOSAT))
        olp = held['OL']
        for s in range(128):
            got = m.step(cur[s] if MEM[s] in 'RX' else None)
            if f >= 2 and got is not None:
                n += 1; bad += got != stv[s]
        prev = cur
    return n - bad, n


def recover(v, w):
    """the 16-bit word s with P(w, 256 s + 255) == v, or None"""
    e, m = w >> 12 & 3, w & 0xfff
    m = m - 4096 if m & 0x800 else m
    if m == 0: return 0 if v == 0 else None
    g = v * (8192 if e else 2097152) / (m * (4 ** e if e else 1))
    s0 = int(round((g - 255) / 256))
    for s in (s0, s0 - 1, s0 + 1, s0 - 2, s0 + 2):
        if -32768 <= s < 32768 and coef(w, bus_word(s)) == v: return s
    return None


def check_captures(cp, verbose=True):
    """the DRAM captures of 2026-11-12: the slot values from the capture (reads, and the outside words recovered from the
    captured tone inputs; the chorus output is 0 in these sets), every store compared. Returns {class: [ok, n]}:
    'formula' = the writes of the old count (105 896), 'bus' = the tone inputs and dry sums (13 23 33 53 63 73)"""
    import numpy as np, json
    import arith
    sets = {'flat': ('t5_program.json', 'fs_*.pkl'), 'boost': ('t5eqb_program.json', 'fq_eqb_*.pkl'),
            'cut': ('t5eqc_program.json', 'fq_eqc_*.pkl'), 'gate15': ('t5type15_program.json', 'fr_type15_*.pkl'),
            'delay11': ('t5type11_program.json', 'fr_type11_*.pkl')}
    BUSW = {0x13, 0x23, 0x33, 0x53, 0x63, 0x73}
    tot = {'formula': [0, 0], 'bus': [0, 0]}
    for nm, (tf, pat) in sets.items():
        T = {int(k, 16): v for k, v in json.load(open(os.path.join(HERE, tf))).items()}
        words = [T[s][1] & 0x3fff for s in range(128)]
        res = {'formula': [0, 0], 'bus': [0, 0]}
        for a in arith.load(pat).values():
            m = Machine(cp, words)
            for f in range(len(a)):
                row = a[f]
                def known(s): return not np.isnan(row[s])
                # outside words: the LA32 words from the captured tone writes, the chorus output 0, undriven slots all ones
                xw = {0x0D: (0x13, 0x10, None), 0x2D: (0x33, 0x30, 0x2E), 0x4D: (0x53, 0x50, None), 0x6D: (0x73, 0x70, 0x6E)}
                feedx = {0x1F: bus_word(0), 0x5F: bus_word(0)}
                for xs, (wst, c, base) in xw.items():
                    s = None
                    if known(wst) and (base is None or known(base)):
                        s = recover(int(row[wst]) - (int(row[base]) if base else 0) - coef(words[c + 1], UNDRIVEN), words[c])
                    feedx[xs] = bus_word(s) if s is not None else None
                for s in range(128):
                    if MEM[s] == 'R': v = int(row[s]) if known(s) else 0
                    elif MEM[s] == 'X': v = feedx.get(s, UNDRIVEN)
                    else: v = None
                    got = m.step(v if v is not None or MEM[s] not in 'RX' else 0)
                    if f >= 2 and MEM[s] == 'W' and known(s):
                        cls = 'bus' if s in BUSW else 'formula'
                        if cls == 'bus':                     # only frames whose outside words were recovered
                            src = {0x13: 0x0D, 0x33: 0x2D, 0x53: 0x4D, 0x73: 0x6D}.get(s)
                            if src is not None and feedx.get(src) is None: continue
                        res[cls][1] += 1; res[cls][0] += got == int(row[s])
        if verbose: print(f'  {nm:8s} formula writes {res["formula"][0]} / {res["formula"][1]}, '
                          f'tone inputs and dry sums {res["bus"][0]} / {res["bus"][1]}')
        for k in tot: tot[k][0] += res[k][0]; tot[k][1] += res[k][1]
    return tot


def check_dac(cp, verbose=True):
    """the DAC words of the factory Dimension captures (U_dimU_*, captured 2026-11-12, dacround.py's data): the Chip with its own memory
    runs the program of the capture with the chorus output (known exactly there) in the slots of steps 1F / 5F; lower tone off
    and dry levels 0, so the outputs carry the chorus return alone. Compared: UPPER[k + 1] with the captured U20[k], LOWER[k + 1]
    with L20[k + 1] - the same frames as dacround.py (those where the chorus output is right)."""
    import numpy as np, json
    import dacbus, dacround
    from chorusfb import tap, P, post
    T = {int(k, 16): v for k, v in json.load(open(os.path.join(HERE, 'dac_dimU_program.json'))).items()}
    words = [T[s][1] & 0x3fff for s in range(128)]; addrs = [T[s][0] & 0x3fff for s in range(128)]
    res = {'UPPER': [0, 0], 'LOWER': [0, 0]}
    for a in dacbus.load('U_dimU_*.pkl').values():
        Ld, Ud, x = a[:, 0].astype(np.int64), a[:, 1].astype(np.int64), a[:, 3].astype(np.int64)
        w = np.zeros(len(x), np.int64)
        for i in range(len(x)): w[i] = x[i] + P(128, tap(w[i - 16] if i >= 16 else 0))
        oR = np.zeros(len(x), np.int64); oL = np.zeros(len(x), np.int64)
        k = np.arange(115, len(x)); t = tap(w[k - 115])
        oR[k] = post((2032 * t) >> 11); oL[k] = post((-2033 * t) >> 11)
        # dacround's frame selection: frames whose chorus output is right (its rule within 8 DAC LSB of the capture)
        def pred(o, c21, c76, cn, cv):
            W = dacround.prod(c21, 256 * o + 255); S = dacround.prod(c76, W)
            return ((dacround.prod(cv, S) >> 8) << 4) | ((dacround.prod(cn, S) >> 8) & 15)
        chip = Chip(cp, words, addrs)
        du = []; dl = []
        for i in range(len(x) + 2):
            chip.frame(chorus=(int(oL[i]) if i < len(x) else 0, int(oR[i]) if i < len(x) else 0))
            du.append(chip.dac_u); dl.append(chip.dac_l)
        for i in range(200, len(x) - 1):
            if abs(pred(oR[i], 0x61, 0x36, 0x39, 0x41) - Ud[i]) < 8:
                res['UPPER'][1] += 1; res['UPPER'][0] += du[i + 1] == Ud[i]
            if abs(pred(oL[i], 0x21, 0x76, 0x79, 0x01) - Ld[i + 1]) < 8:
                res['LOWER'][1] += 1; res['LOWER'][0] += dl[i + 2] == Ld[i + 1]
    if verbose:
        for k, (ok, n) in res.items(): print(f'  DAC {k:5s} {ok} / {n} frames')
    return res


# ---------------------------------------------------------------------------------------------------------------- C++ table
TABLE_H = os.path.join(ROOT, 'model', 'emu', 'mb87126_step_table.h')


def emit(cp):
    def src(r):
        return '0, 0' if r.src is None else f'{1 if r.src[0] == "o" else 2}, {r.src[1]}'
    def mode(r):
        if r.mode is None: return '0, 0'
        if r.mode == 'add': return '0, 0'
        if r.mode == 'set': return '1, 0'
        return f'{2 if r.mode[0] == "o" else 3}, {r.mode[1]}'
    out = headers.text('/*').rstrip('\n').split('\n') + [
           '// Generated by model/tools/ramprog/rvprog.py emit from its control table: do not edit (make check-reverb compares).',
           '// One row per step of the MB87126 frame (docs/mb87126.md, "Reference as a step machine"); fields as rvprog.Row:',
           "//   mem 'R' read, 'W' write, 'X' refresh slot with an outside word, '-' refresh; ld = operand register loaded from this",
           '//   slot (R / X at s + 2, W at s + 1; -1 none); src kind 0 none, 1 operand register, 2 accumulator; dst = accumulator;',
           '//   mode kind 0 add, 1 set, 2 operand + P, 3 accumulator + P; st = accumulator stored (-1 none); sat; dc = to the DAC bus.',
           '#pragma once', 'namespace mb87126 {',
           f'constexpr int NACC = {cp.nacc}, NOPR = {cp.nopr};',
           'struct Row { char mem; signed char ld, src_kind, src, dst, mode_kind, mode, st, sat, dc; };',
           'constexpr Row ROWS[128] = {']
    for r in cp.rows:
        out.append(f"\t{{'{r.mem}', {-1 if r.ld is None else r.ld}, {src(r)}, {-1 if r.dst is None else r.dst}, {mode(r)}, "
                   f"{-1 if r.st is None else r.st}, {int(r.sat)}, {int(r.dc)}}},   // {r.s:02X}")
    out += ['};', '}', '']
    return '\n'.join(out)


def run_script(cp, script, dump):
    """script lines: 'p S ADDR COEF' (hex) sets step S's words, 'f L2 L1 U2 U1 CL CR' (decimal) runs one frame. Returns the
    Chip (its dump written to the file object dump)"""
    words = [0] * 128; addrs = [0] * 128
    chip = Chip(cp, words, addrs, dump)
    for line in script:
        p = line.split()
        if not p: continue
        if p[0] == 'p': s = int(p[1], 16) & 0x7f; addrs[s] = int(p[2], 16) & 0x3fff; words[s] = int(p[3], 16) & 0x3fff
        elif p[0] == 'f':
            v = [int(x) for x in p[1:7]]
            chip.frame(la32=tuple(v[:4]), chorus=tuple(v[4:6]))
    return chip


if __name__ == '__main__':
    cp = Compiled()
    for e in cp.err: print('ERROR', e)
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'table':
        print(cp.table())
    print(f'accumulators {cp.nacc}, operand registers {cp.nopr}')
    ok = not cp.err
    if cmd == 'check':
        a, n = check_random(cp)
        print(f'random values against the formulas: {a} / {n} stores')
        ok &= a == n
    elif cmd == 'captures':
        t = check_captures(cp)
        print(f'DRAM captures: formula writes {t["formula"][0]} / {t["formula"][1]}, '
              f'tone inputs and dry sums {t["bus"][0]} / {t["bus"][1]}')
        d = check_dac(cp)
        ok &= all(x[0] == x[1] for x in list(t.values()) + list(d.values()))
    elif cmd == 'emit':
        txt = emit(cp)
        if '--check' in sys.argv:
            cur = open(TABLE_H).read() if os.path.exists(TABLE_H) else ''
            same = cur == txt
            print(f'{os.path.relpath(TABLE_H, ROOT)} {"is the table" if same else "DIFFERS from the table: run rvprog.py emit"}')
            ok &= same
        else:
            open(TABLE_H, 'w').write(txt); print('wrote', os.path.relpath(TABLE_H, ROOT))
    elif cmd == 'dump':
        with open(sys.argv[3], 'w') as f: run_script(cp, open(sys.argv[2]), f)
    sys.exit(0 if ok else 1)
