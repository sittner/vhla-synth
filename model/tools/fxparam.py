#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The effect parameters of the D-550 firmware as words of the two effect chips' work areas.

What bank 4's parameter code B4:B0F9-BABA and the main
area's L:60D6-66DC store into rev_word1 (DC00), rev_word2 (DD00) and cho_word (DE00) for a given set of
parameters, written out from the code routine by routine. Each function names the routine it restates; the
tables are read from the EPROM image at the addresses the code uses. It states the result when every state
machine (EQ, chorus, the reverb type's change) has come to rest, not the order or the passes.

  fxparam.py words  EPROM.bin WATCHLOG [CHECKPOINTS] [--nvram IMAGE] [--card IMAGE]
                                           the parameters and the work areas as an emulator run left them
                                           (d550emu --watch C480-C5C1:w --watch CD74-CDB3:w --watch FE02:w
                                           --watch DC00-DEAF:w --watch-log WATCHLOG), the words this model makes
                                           of the parameters, and every word that differs. With CHECKPOINTS (a
                                           file of times in seconds): the same at each of those times
                                           --nvram / --card: the tone RAM's and the
                                           card's image as the run had them (d550emu --nvram-in / --card); a reverb
                                           type 17-32 is then the record at B100H + 188 x (type - 17) of the memory
                                           the patch came from (IR_FE10 bit 6: the watch needs --watch FE10:w),
                                           as patch_bank_select (L:280D) selects it. Without them such a type's
                                           94 words are not compared
  fxparam.py selftest EPROM.bin WATCHLOG CHECKPOINTS [--nvram IMAGE] [--card IMAGE]
                                           the comparison must fail with each of seven formulas made wrong; with
                                           images instead with the record taken one type off and (with --card)
                                           from the other memory
  fxparam.py table  EPROM.bin              the level tables and the chorus types' records, decoded

The check `make check-fw-fxparam` runs the first form on scripts that change every effect parameter.
"""
import sys

# --- the tables, by the address the code names ---------------------------------------------------------------
EQ_HI = 0x8000          # B4:B12A: + 240 * frequency + 20 * Q, ten words
EQ_LO = 0x94A0          # B4:B28A: + 16 * frequency, eight words
EQ_HI_GAIN = 0x95A0     # B4:B17E: + 4 * gain, two words
EQ_LO_GAIN = 0x9604     # B4:B2CF: + 4 * gain, two words
REV_TYPES = 0x9668      # L:60D6: + 188 * type, 39 first words, 55 second words; record 16 is the silent one
LIN_100 = 0xA2E4        # B4:B5E3: [2 * i], i = 0-100
PARTIAL_LEVEL = 0xA3AE  # B4:B397: [2 * i]
LIN_265 = 0xA642        # B4:B605, B4:B67F: [2 * i]
CHO_TYPES = 0xA542      # B4:B73C: + 32 * type

FAULT = None            # selftest: one of FAULTS, a formula made wrong on purpose
FAULTS = ('knee', 'tremolo', 'gain', 'setting', 'q', 'whole', 'mute')
FAULTS_RAM = ('record',)     # with --nvram: the record of the next type
FAULTS_CARD = ('memory',)    # with --card: the record of the other memory
IMAGES = {}                  # 'nvram' / 'card' -> the 32 KiB image

EQ_HI_UPPER = [0x28, 0x25, 0x24, 0x27, 0x26, 0x29, 0x2A, 0x2B, 0x2C, 0x2E, 0x32, 0x33]
EQ_HI_LOWER = [0x67, 0x6A, 0x6B, 0x6C, 0x6D, 0x6E, 0x6F, 0x72, 0x73, 0x78, 0x7B, 0x7C]
EQ_LO_UPPER = [0x18, 0x17, 0x15, 0x14, 0x1A, 0x1B, 0x1C, 0x1E, 0x23, 0x22]
EQ_LO_LOWER = [0x59, 0x5C, 0x5D, 0x62, 0x63, 0x64, 0x65, 0x66, 0x68, 0x69]
REV_STEPS1 = [0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x09, 0x0A, 0x0B, 0x0C, 0x0E, 0x10, 0x15, 0x17, 0x1B,
              0x26, 0x28, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x3B, 0x3D, 0x41, 0x42, 0x44, 0x48, 0x4A, 0x4B, 0x4E,
              0x51, 0x52, 0x54, 0x59, 0x60, 0x77, 0x78]
REV_STEPS2 = [0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x12, 0x13,
              0x16, 0x19, 0x1D, 0x2D, 0x2F, 0x38, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x42, 0x43, 0x44,
              0x45, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x4B, 0x4C, 0x4D, 0x4E, 0x4F, 0x52, 0x53, 0x54, 0x55, 0x56,
              0x57, 0x58, 0x5A, 0x5B, 0x5E, 0x7A, 0x7D]
# cho_word indexes (register = 80H + i for i < 40H, D0H + i - 40H behind): B4:B6EB (upper), B4:B6C9 (lower)
CHO_UPPER = [0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x1A, 0x1B, 0x19, 0x1C, 0x1D, 0x1E, 0x1F,
             0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x3A, 0x3B, 0x39, 0x3C, 0x3D, 0x3E, 0x3F,
             0x46, 0x4A, 0x4D, 0x4F]
CHO_LOWER = [0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F,
             0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x29, 0x2B, 0x2C, 0x2D, 0x2E, 0x2F,
             0x44, 0x48, 0x4C, 0x4E]


def cho_reg(i):
    """the chorus register of cho_word[2 * i] (chorus_update's four loops)"""
    if i < 0x40:
        return 0x80 + i
    if i < 0x50:
        return 0xD0 + i - 0x40
    return (0xC0, 0xC1, 0xC4, 0xC5)[i - 0x50]


class Rom:
    def __init__(self, path):
        self.d = open(path, 'rb').read()

    def b(self, a):
        return self.d[a]

    def w(self, a):
        return self.d[a] | self.d[a + 1] << 8

    def check_lists(self):
        """the step lists above against the image (bank 4's copy for the EQ, the main area's for a type)"""
        d = self.d
        want = [(0xB06D, EQ_HI_UPPER), (0xB079, EQ_HI_LOWER), (0xB085, EQ_LO_UPPER), (0xB08F, EQ_LO_LOWER),
                (0x6078, REV_STEPS1), (0x609F, REV_STEPS2)]
        for a, steps in want:
            assert list(d[a:a + len(steps)]) == [2 * s for s in steps], '%04X' % a
        assert list(d[0xB6EB:0xB6EB + 34]) == [2 * i for i in CHO_UPPER]
        assert list(d[0xB6C9:0xB6C9 + 34]) == [2 * i for i in CHO_LOWER]


def pair(bal, knee):
    """B4:B5AF (knee in B) and B4:B450 (knee 80): a balance 0-100 as two factors 0-100.
    Returns (falling, rising) = (R7, R6): rising is bal * knee / 50 up to 50 and knee + (bal - 50) * (100 - knee) / 50
    above; falling is the same of 100 - bal."""
    def f(x):
        return x * knee // 50 if x < 50 else knee + (x - 50) * (100 - knee) // 50
    # the code makes the small one from min(bal, 100 - bal) and the big one from the other; at 50 both are `small`
    lo, hi = min(bal, 100 - bal), max(bal, 100 - bal)
    small = (lo * knee // 50) & 0xFF
    big = (knee + (hi - 50) * (100 - knee) // 50) & 0xFF
    return (small, big) if bal >= 50 else (big, small)


class Params:
    """the cells L_6277 compares (the temporary area and the settings), by name"""
    def __init__(self):
        self.key_mode = 0
        self.out_mode = 0      # patch 29, C59D
        self.rev_type = 0      # patch 30, C59E
        self.rev_bal = 0       # patch 31, C59F
        self.total_vol = 100   # patch 32, C5A0
        self.tone_bal = 50     # patch 33, C5A1
        self.rev_level = 3     # the setting "Reverb" OFF, 1, 2, 3: C5C1
        self.volume = 127      # volume_upper, FE02
        # per tone: Lf, Lg, Hf, HQ, Hg, chorus type, rate, depth, balance, partial mute, partial balance
        self.upper = [0, 12, 0, 0, 12, 0, 50, 50, 50, 3, 50]
        self.lower = [0, 12, 0, 0, 12, 0, 50, 50, 50, 3, 50]
        self.from_card = False  # IR_FE10 bit 6: the patch in the temporary area came from the card

    @property
    def whole(self):
        return self.key_mode & 0xFB == 0


def words(rom, p):
    """-> (rev1, rev2, cho): dicts step -> word of rev_word1 / rev_word2 (14 bits) and index -> word of cho_word,
    for every word the parameter code stores"""
    rev1, rev2, cho = {}, {}, {}
    whole = p.whole
    up = p.upper
    lo = p.upper if whole and FAULT != 'whole' else p.lower   # L:63B6: in Whole and Whole-S the lower voices get the upper tone's values
    mode = p.out_mode                    # W_CD99 at rest (L:62CC stores the patch's value in every key mode)
    lvl_mode = 0 if whole else mode      # B4:B629, B4:B662: the tables' row is 0 in Whole

    # --- EQ: B4:B0F9 / B4:B1AB (high), B4:B259 / B4:B2F8 (low) ---
    for t, hi_steps, lo_steps in ((up, EQ_HI_UPPER, EQ_LO_UPPER), (lo, EQ_HI_LOWER, EQ_LO_LOWER)):
        lf, lg, hf, hq, hg = t[0:5]
        a = EQ_HI + 240 * hf + 20 * (hq + (FAULT == 'q'))
        for i in range(10):
            rev2[hi_steps[i]] = rom.w(a + 2 * i)
        a = EQ_HI_GAIN + 4 * hg
        rev2[hi_steps[10]] = rom.w(a)
        rev2[hi_steps[11]] = rom.w(a if FAULT == 'gain' else a + 2)
        a = EQ_LO + 16 * lf
        for i in range(8):
            rev2[lo_steps[i]] = rom.w(a + 2 * i)
        a = EQ_LO_GAIN + 4 * lg
        rev2[lo_steps[8]] = rom.w(a)
        rev2[lo_steps[9]] = rom.w(a + 2)

    # --- partial levels: B4:B397 ---
    if whole:
        f_up = f_lo = 200
        mutes = (up[9] | up[9] << 4) & 0xFF            # L:64DE
        pb_up = pb_lo = up[10]
    else:
        f_up = min(255, 4 * p.tone_bal)
        f_lo = min(255, 4 * (100 - p.tone_bal))
        mutes = (up[9] & 3) | (p.lower[9] & 3) << 4    # L:647F
        pb_up, pb_lo = up[10], p.lower[10]
    for pb, f, sh, s1, s2 in ((pb_up, f_up, 0, 0x70, 0x50), (pb_lo, f_lo, 4, 0x30, 0x10)):
        p1, p2 = pair(pb, 80)
        a1 = p1 if mutes >> sh & (2 if FAULT == 'mute' else 1) else 0
        a2 = p2 if mutes >> sh & (1 if FAULT == 'mute' else 2) else 0
        rev2[s1] = rom.w(PARTIAL_LEVEL + 2 * (a1 * f >> 8))
        rev2[s2] = rom.w(PARTIAL_LEVEL + 2 * (a2 * f >> 8))

    # --- volume: L:6205 ---
    v = p.volume * (p.total_vol * 255 // 100 & 0xFF)
    rev2[0x01] = rev2[0x41] = 0x1000 | v >> 4
    if v >= 0x2000:
        f = 0x3000 | v >> 4
    elif v >= 0x0800:
        f = 0x2000 | v >> 2
    else:
        f = 0x1000 | v
    rev2[0x79] = rev2[0x39] = f

    # --- reverb input: B4:B627 ---
    row = rom.d[0xB4C5 + 6 * lvl_mode:0xB4C5 + 6 * lvl_mode + 6]
    rev2[0x7E] = rom.w(LIN_100 + 2 * (row[0] * 100 >> 8))
    rev2[0x7F] = rom.w(LIN_100 + 2 * (row[1] * 100 >> 8))

    # --- reverb balance: B4:B64C; the setting's shift: L:6533 / L:665D ---
    rb = (0, p.rev_bal >> (1 if FAULT == 'setting' else 2), p.rev_bal >> 1, p.rev_bal)[p.rev_level] if p.rev_level < 4 else p.rev_bal
    dry = 100 if rb < 50 else 100 - 2 * (rb - 50)
    wet = 0xFF * rb >> 8
    row = rom.d[0xB4C7 + 6 * lvl_mode:0xB4C7 + 6 * lvl_mode + 4]
    for s, f in zip((0x75, 0x34, 0x35, 0x74), row):
        rev2[s] = rom.w(LIN_265 + 2 * (f * wet >> 8))
    rev2[0x76] = rev2[0x36] = rom.w(LIN_265 + 2 * dry)

    # --- dry levels behind the chorus, the chorus return: B4:B4EF ---
    dry_u, wet_u = pair(up[8], 74 if FAULT == 'knee' else 75)
    dry_l, wet_l = pair(lo[8], 75)
    if whole or mode != 0:
        fac = (0xFF, 0x80, 0x80, 0xFF, 0x80, 0x80) if whole else (0xFF, 0x00, 0xFF, 0xFF, 0xFF, 0x00)
        for (d, w), (sr, sa, sb), f3 in (((dry_u, wet_u), (0x61, 0x60, 0x5F), fac[0:3]),
                                           ((dry_l, wet_l), (0x21, 0x20, 0x1F), fac[3:6])):
            r = 0xDA * w >> 8
            rev2[sr] = rom.w(LIN_100 + 2 * (f3[0] * r >> 8))
            rev2[sa] = rom.w(LIN_265 + 2 * (f3[1] * d >> 8))
            rev2[sb] = rom.w(LIN_265 + 2 * (f3[2] * d >> 8))
    else:
        rev2[0x21] = rev2[0x61] = rom.w(LIN_100 + 2 * (0xA4 * 100 >> 8))
        rev2[0x1F] = rev2[0x5F] = rom.w(LIN_265 + 2 * (0x80 * dry_u >> 8))
        rev2[0x20] = rev2[0x60] = rom.w(LIN_265 + 2 * (0x80 * dry_l >> 8))

    # --- a reverb type's record: L:60D6 ---
    if p.rev_type < 16:
        rec = rom.d[REV_TYPES + 188 * p.rev_type:REV_TYPES + 188 * p.rev_type + 188]
    else:
        # L:60D6 reverb_type_load: L_280D selects the high half of the tone RAM (40H) or of the card (C0H) by IR_FE10
        # bit 6, the record is at B100H + 188 x (type - 16) there; the image's offset of T1:B100 / C3:B100 is 7100H
        card = p.from_card != (FAULT == 'memory')
        img = IMAGES.get('card' if card else 'nvram')
        o = 0x7100 + 188 * (p.rev_type - 16 + (FAULT == 'record'))
        rec = img[o:o + 188] if img is not None else None
    if rec is not None:
        for i, s in enumerate(REV_STEPS1):
            rev1[s] = rec[2 * i] | rec[2 * i + 1] << 8
        for i, s in enumerate(REV_STEPS2):
            rev2[s] = rec[78 + 2 * i] | rec[79 + 2 * i] << 8

    # --- chorus: B4:B73C (upper) / B4:B822 (lower), the gains again by B4:B8D9 / B4:B941 ---
    for t, lst, upper in ((up, CHO_UPPER, True), (lo, CHO_LOWER, False)):
        ctype, rate, depth, bal = t[5:9]
        rec = rom.d[CHO_TYPES + 32 * ctype:CHO_TYPES + 32 * ctype + 32]
        _, wet = pair(bal, 75)
        hl = (wet << 8) // 100
        k = 0
        for blk in range(2):
            r = rec[12 * blk:12 * blk + 12]

            def rate_word(b):
                return max(1, min(200, b + rate - 50))

            def depth_word(b):
                if b == 0:
                    return 0
                return max(0, min(0x7F, b + depth - 50)) << 4

            def fixed_gain(b):                           # B4:BA9D
                if b & 0x80:
                    x = (b ^ 0xFF) * 0xC0
                    if x:
                        x ^= 0xFFFF
                    return x >> 4
                return b * 0xC0 >> 4

            def bal_gain(b):                             # B4:BA7B
                if b & 0x80:
                    x = (b ^ 0xFF) * hl & 0xFFFF
                    if x:
                        x ^= 0xFFFF
                    return x >> 4
                return (b * hl & 0xFFFF) >> 4

            if whole:
                g = (fixed_gain(r[6]), 0, fixed_gain(r[7]))
            elif mode == 0:
                g = (bal_gain(r[6]), 0, bal_gain(r[7]))
            elif ctype == 5:
                g = (0x7FF if blk == 0 or FAULT == 'tremolo' else 0, 0, 0)     # B4:B8F7: Tremolo with separate outputs
            else:
                g = (fixed_gain(r[6]), fixed_gain(r[7]), 0)
            vals = [rate_word(r[0])] * 2 + [rate_word(r[1]), rate_word(r[2])] + [depth_word(r[3])] * 2 + \
                   [depth_word(r[4]), depth_word(r[5])] + list(g) + [b << 4 for b in r[8:12]]
            for v in vals:
                cho[lst[k]] = v
                k += 1
        for b in rec[24:28]:
            cho[lst[k]] = b << 4
            k += 1
    return rev1, rev2, cho


# --- the emulator's watch log ---------------------------------------------------------------------------------
def read_watch(path):
    """-> [(time in s, address, byte)] of every write of the log"""
    ev = []
    for line in open(path):
        f = line.split()
        if len(f) < 4 or f[1] != 'W':
            continue
        try:
            ev.append((float(f[0]) / 1e6, int(f[2].split(':')[-1], 16), int(f[3], 16)))
        except ValueError:
            continue
    return ev


def params_from(mem):
    p = Params()
    g = lambda a, d=0: mem.get(a, d)
    p.key_mode = g(0xC592)
    p.out_mode, p.rev_type, p.rev_bal, p.total_vol, p.tone_bal = (g(0xC59D + i) for i in range(5))
    p.rev_level = g(0xC5C1, 3)
    p.volume = g(0xFE02, 127)
    p.from_card = bool(g(0xFE10) & 0x40)
    for t, base in ((p.upper, 0xC480), (p.lower, 0xC540)):
        t[:] = [g(base + o) for o in (37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47)]
    return p


def compare(rom, mem, when, verbose):
    """the work areas in `mem` against the model's words for the parameters in `mem` -> (words compared, differing)"""
    p = params_from(mem)
    rev1, rev2, cho = words(rom, p)
    bad = n = 0
    out = []
    for name, base, d in (('rev_word1', 0xDC00, rev1), ('rev_word2', 0xDD00, rev2), ('cho_word', 0xDE00, cho)):
        for i in sorted(d):
            a = base + 2 * i
            if a not in mem or a + 1 not in mem:
                out.append('%s[%02X]: not written in the run' % (name, i))
                bad += 1
                continue
            got = (mem[a] | mem[a + 1] << 8) & 0x7FFF
            n += 1
            if got != d[i] & 0x7FFF:
                what = 'step %02X' % i if base != 0xDE00 else 'register %02X' % cho_reg(i)
                out.append('%s %s: the run left %04X, the model makes %04X' % (name, what, got, d[i]))
                bad += 1
    if bad or verbose:
        print('%s: key mode %d, output mode %d, reverb type %d balance %d (setting %d), total volume %d, volume %d, '
              'tone balance %d' % (when, p.key_mode, p.out_mode, p.rev_type, p.rev_bal, p.rev_level, p.total_vol,
                                   p.volume, p.tone_bal))
        print('  upper Lf Lg Hf HQ Hg / chorus type rate depth balance / mute, partial balance: %s' % p.upper)
        print('  lower: %s' % p.lower)
        for o in out:
            print('  ' + o)
    return n, bad, (len(rev1), len(rev2), len(cho))


def cmd_selftest(rom, log, chk):
    """the check must fail on each planted fault, and pass without one"""
    global FAULT
    import io, contextlib
    ok = True
    # with images the run is one of reverb types (fxram): its planted faults are those of the records; the formulas'
    # faults are the run fxparam's selftest
    ram = (FAULTS_RAM if 'nvram' in IMAGES else ()) + (FAULTS_CARD if 'card' in IMAGES else ())
    for f in (None,) + (ram or FAULTS):
        FAULT = f
        with contextlib.redirect_stdout(io.StringIO()) as s:
            rc = cmd_words(rom, log, chk)
        last = s.getvalue().strip().split('\n')[-1]
        good = (rc == 0) if f is None else (rc != 0)
        ok &= good
        print('%-8s %s%s' % (f or 'no fault', last.split(': ')[-1], '' if good else '   <-- the check did not see it'))
    FAULT = None
    nf = len(ram or FAULTS)
    print('selftest: the comparison %s' % ('passes as it is and fails on each of %d planted faults' % nf
                                           if ok else 'FAILED'))
    return 0 if ok else 1


def cmd_words(rom, log, chk=None):
    ev = read_watch(log)
    times = [None]
    if chk:
        times = [float(l.split()[0]) for l in open(chk) if l.strip() and not l.startswith('#')]
    mem = {}
    k = 0
    total = bad = 0
    states = set()
    for t in times:
        while k < len(ev) and (t is None or ev[k][0] <= t):
            mem[ev[k][1]] = ev[k][2]
            k += 1
        n, b, sizes = compare(rom, mem, 'the end of the run' if t is None else 'at %.3f s' % t, t is None)
        total += n
        bad += b
        states.add(tuple(sorted((a, v) for a, v in mem.items() if 0xC480 <= a <= 0xC5C1 or a == 0xFE02)))
    if chk:
        print('%d check points (%d different sets of parameters), %d words compared: %d differ'
              % (len(times), len(states), total, bad))
    else:
        print('%d words compared (%d reverb first words, %d second words, %d chorus registers): %d differ'
              % ((total,) + sizes + (bad,)))
    return 1 if bad else 0


def cmd_table(rom):
    def val(x):
        e, m = x >> 12 & 3, x & 0xFFF
        if m & 0x800:
            m -= 0x1000
        return m * 4.0 ** (e - 1) / 2048 if e else m / 2 ** 21
    for name, a in (('LIN_100 B4:A2E4', LIN_100), ('PARTIAL_LEVEL B4:A3AE', PARTIAL_LEVEL), ('LIN_265 B4:A642', LIN_265)):
        ws = [rom.w(a + 2 * i) for i in range(101)]
        print('%s: %s' % (name, ' '.join('%.4f' % val(w) for w in ws[::10])))
        step = val(ws[100]) / 100 if name.startswith('LIN_100') else val(ws[99]) / 99
        worst = max(abs(val(w) - i * step) for i, w in enumerate(ws[:100]))
        print('   as i * %.5f: largest error of entries 0-99 %.5f' % (step, worst))
    for t in range(8):
        print('chorus type %d: %s' % (t, rom.d[CHO_TYPES + 32 * t:CHO_TYPES + 32 * t + 32].hex(' ')))
    return 0


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    args = sys.argv[1:]
    for opt in ('--nvram', '--card'):
        if opt in args:
            i = args.index(opt)
            if i + 1 >= len(args):
                sys.exit(__doc__)
            IMAGES[opt[2:]] = open(args[i + 1], 'rb').read()
            if len(IMAGES[opt[2:]]) != 0x8000:
                sys.exit('%s %s: the image must be 32768 bytes' % (opt, args[i + 1]))
            del args[i:i + 2]
    rom = Rom(args[1])
    rom.check_lists()
    if args[0] == 'words' and len(args) in (3, 4):
        sys.exit(cmd_words(rom, *args[2:]))
    if args[0] == 'selftest' and len(args) == 4:
        sys.exit(cmd_selftest(rom, args[2], args[3]))
    if args[0] == 'table':
        sys.exit(cmd_table(rom))
    sys.exit(__doc__)


if __name__ == '__main__':
    main()
