#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tone parameter -> LA32 word: the mask ROM's tone code restated in Python and checked word by word in the emulator.

Every function below restates one
routine of irom.asm (the mask ROM's source, generated from fw/ann) (or of the EPROM where the tone code reads an EPROM cell) and names it with its
addresses; the tables are read from the two images at the addresses the code uses. The emulator is the judge of the
code only where its LA32 path is the image's own code: the mask ROM and the EPROM run in it, so a word that differs is
either a wrong reading of the code here, or (much less likely) an emulator fault: the code is read again first.

  tonecheck.py scripts              write the MIDI scripts fw/cov/extra/tone_*.txt (factory patch 1-1, DT1 edits, notes)
  tonecheck.py run [NAME ...]       run build/d550emu on each script (one at a time, --fast) into build/tonecheck/
  tonecheck.py check [NAME ...]     compare every LA32 word and every watched cell with the restatement: per group the
                                    words compared, equal, the first differences, and the branches reached
  tonecheck.py selftest [NAME ...]  plant one fault per group into the restatement; each must be found

What is compared, by the instruction that wrote the word (the emulator's --la32-log-pc names it):
  the LA32 words: CTRL, WAVE, the first ramp words (tvf_env_start, tva_env_start), the segment words (la32_int),
  the release words, the end-of-wave words, PITCH (voice_start, voice_pitch_write), SMOOTH (smooth_write), the
  control registers 1C0 / 1C1 (structure_setup);
  the cells (--watch-log): what tone_values_derive stores every pass, pitch_base, cur_key, the P-ENV level 0 of
  voice_start, the bend words (bend_word_set), and the whole state of the timer 1 tick (portamento_tick, penv_tick,
  lfo_tick and the EPROM's +1 loop): the cells at the tick's end against the restatement applied to the cells at its
  start (the emulator's --mark at L:27AD and L:27CD).
The inputs a formula takes from a cell that moves on its own clock (key_pitch, penv_pitch, pmod_*, the bend words,
lfo_out, the aftertouch) are taken as the reading instruction read them (watched reads by the routine's PCs).
"""
import collections
import heapq
import os
import subprocess
import sys
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
EMU = os.environ.get('SYS_EMU', os.path.join(ROOT, 'build', 'd550emu'))
IROM_FN = os.path.join(ROOT, 'roms', 'firmware', 'upd78312-irom.bin')
EPROM_FN = os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin')
OUT = os.path.join(ROOT, 'build', 'tonecheck')
EXTRA = os.path.join(ROOT, 'fw', 'cov', 'extra')
P0 = 'build/fw-cov/p0.syx'

IROM = open(IROM_FN, 'rb').read()
EPROM = open(EPROM_FN, 'rb').read()

# --- the tables, by the address the code names (checked against the images) ----------------------------------------
DIST = 0x008C           # dist_speed_tab: tva_env_start L:0A5A, la32_int L:0D1B, tvf_env_segment L:0D6C, L_1971 L:19F0
VOICE_PARTIALS = 0x00F1  # voice_partials, 4 rows of 32
PARTIAL_VOICE = 0x0171  # partial_voice, 4 rows of 32 (la32_int L:0C3D)
KEYFOLLOW = 0x01F1      # keyfollow_tab, 17 words
LFO_RATE = 0x0213       # lfo_rate_tab, 101 words
STRUCTURE_BITS = 0x02E5  # structure_bits, 7 bytes
PCT = 0x02EC            # pct_to_byte, 101 bytes
TVF_BIAS = 0x08EC       # tvf_bias_gain, 15 bytes
TVA_BIAS = 0x0AB2       # tva_bias_gain, 13 bytes
PENV_TIME = 0x14A2      # penv_time_tab, 51 bytes
PENV_LEVEL = 0x14D5     # penv_level_tab, 51 bytes
PMOD_DEPTH = 0x17F4     # pmod_depth_tab, 101 bytes
LFO_FADE = 0x1859       # lfo_fade_tab, 13 bytes
PORTA_RATE = 0x18E3     # porta_rate_tab, 101 bytes
E_L2049 = 0x2049        # EPROM L_2049: bend_index = [16 * key mode + voice]
E_PAIR = 0xAB18         # EPROM B4:AB18 la32_pair_tab (1C0 / 1C1 by row)
E_SWAP = 0xAB20         # EPROM B4:AB20 smooth_swap_tab
E_PCM_LEN = 0xFF00      # EPROM B6:BF00 pcm_length_tab
E_PCM_START = 0xFF80    # EPROM B6:BF80 pcm_start_tab


def pct(n): return IROM[PCT + n]
def dist(n): return IROM[DIST + n]
def kfw(i): return IROM[KEYFOLLOW + 2 * i] | IROM[KEYFOLLOW + 2 * i + 1] << 8
def kfh(i): return IROM[KEYFOLLOW + 2 * i + 1]
def lfo_rate(n): return IROM[LFO_RATE + 2 * n] | IROM[LFO_RATE + 2 * n + 1] << 8
def s8(v): v &= 0xff; return v - 256 if v & 0x80 else v
def s16(v): v &= 0xffff; return v - 65536 if v & 0x8000 else v
def u16(v): return v & 0xffff
def inv16(v): return ~v & 0xffff


# --- RAM cells (d550.inc) ------------------------------------------------------------------------------------------
TMP = 0xC400            # tmp_upper_p1; + 0C0H the lower tone, + 40H partial 2, + 80H the common block
PATCH = 0xC580
SETTINGS = 0xC5C0
PANEL_KEYS = 0xC310
VOICE_VELOCITY = 0xC320
KEY_PITCH_TARGET = 0xCB00
KEY_PITCH = 0xCB20
VOICE_KEY = 0xCB40
LA32_CTRL = 0xCB50
PENV_PITCH = 0xCB90
PENV_STEP = 0xCBB0
PENV_TARGET = 0xCBD0
PENV_VALUE = 0xCBF0
PENV_TIME_OFS = 0xCC10
PENV_VELO = 0xCC20
PENV_STATE = 0xCC30
RAMP0_SEG = 0xCC40
LFO_PHASE = 0xCD10
LFO_OUT = 0xCD1C
LFO_DELAY = 0xCD28
LFO_RND = 0xCD34
LFO1_RAW = 0xCD40
PMOD_CTRL = 0xCD48
PMOD_LFO = 0xCD4C
PARTIAL_CTRL = 0xCD5C
PCM_WAVE = 0xCD64
PITCH_OFS_LO = 0xCD6C
PITCH_OFS_HI = 0xCD70
STRUCT_UPPER_NOW = 0xCD74
STRUCT_LOWER_NOW = 0xCD84
KEY_MODE_NOW = 0xCD94
PARTIAL_TVA_LEVEL = 0xCDA8
START_PITCH_HI = 0xCDAC
SMOOTH_SWAP = 0xCDB0
PARTIAL_VOICE_PTR = 0xCDA6
TONE_RING = 0xCDB1
BEND_WORD_LO = 0xD3C0
BEND_WORD_HI = 0xD3C9
BENDER_VALUE_LO = 0xD3D2
BENDER_VALUE_HI = 0xD3DB
CTL_UPPER = 0xFE00      # modulation, porta time, volume, aftertouch, bender range; + 8 the lower tone
HOLD_PORTA = 0xFE33
KEY_MODE_FLAGS = 0xFE3A
PITCH_BASE = 0xFE74
CUR_VELOCITY = 0xFE78
CUR_KEY = 0xFE79
CUR_PARTIAL = 0xFE7F

# PP_ offsets (d550.inc)
COARSE, FINE, PKF, LFO_MODE, PENV_MODE, BEND_MODE, WAVEFORM, PCM_W, PW, PWVR, PW_SEL, PW_DEPTH, PW_AR = range(13)
CUTOFF, RES, TVF_KF, TVF_BPT, TVF_BLVL, TVF_DEPTH, TVF_VR, TVF_DKF, TVF_TKF = range(13, 22)
TVF_T1, TVF_L1, TVF_SUS, TVF_END, TVF_SEL, TVF_MDEPTH, TVF_AR = 22, 27, 30, 31, 32, 33, 34
TVA_LEVEL, TVA_VR, TVA_BPT, TVA_BLVL, TVA_T1, TVA_L1, TVA_SUS, TVA_END, TVA_VF, TVA_TKF = 35, 36, 37, 38, 39, 44, 47, 48, 49, 50
TVA_SEL, TVA_MDEPTH, TVA_AR = 51, 52, 53
# CP_ offsets
CP_STRUCT, CP_PENV_VR, CP_PENV_TKF, CP_PENV_T1, CP_PENV_L0 = 10, 11, 12, 13, 17
CP_PMOD_DEPTH, CP_PMOD_LEVER, CP_PMOD_AFTER, CP_LFO1 = 22, 23, 24, 25
# PT_ offsets
PT_KEY_MODE, PT_UKS, PT_LKS, PT_UFT, PT_LFT, PT_ABR = 18, 22, 23, 24, 25, 27

FAULT = None            # selftest: the group whose restatement is made wrong on purpose


class Ram:
    """The cells as the watched writes leave them; the last value each reading routine read."""
    def __init__(self):
        self.m = {}
        self.rd = {}

    def __getitem__(self, a):
        return self.m.get(a, 0)

    def w16(self, a):
        return self[a] | self[a + 1] << 8


def blk(ram, tone, part, off):
    return ram[TMP + 0xC0 * tone + 0x40 * part + off]


def com(ram, tone, off):
    return ram[TMP + 0xC0 * tone + 0x80 + off]


def whole(ram):
    return ram[KEY_MODE_NOW] & 0xFB == 0


def voice_tone(ram, v):
    return 0 if v < 8 or whole(ram) else 1


def identify(ram, p):
    """partial number -> (voice, partial of the voice, tone), as la32_int L:0C2D-0C65 and voice_loop choose it."""
    i = IROM[ram.w16(PARTIAL_VOICE_PTR) + p]                  # partial_voice_ptr: the row in force (B4:AA8E)
    v = i >> 1
    return v, i & 1, voice_tone(ram, v)


# --- tone_values_derive (L:0357-045D) and partial_ctrl_set (L:045E-04F0) ---------------------------------------------
def pitch_ofs(ram, tone, part):
    """L:0357-03E6: 256 * coarse + pct(fine) - 2480H + pct(tone fine tune) - 80H."""
    tune = pct(ram[PATCH + (PT_LFT if tone else PT_UFT)]) - 0x80
    o = 256 * blk(ram, tone, part, COARSE) + pct(blk(ram, tone, part, FINE)) - 0x2480
    if FAULT == 'tvd':
        o += 1
    return u16(o + tune)


def partial_ctrl(ram, tone, part, br=None):
    """partial_ctrl_set: (CTRL low, CTRL high, PCM WAVE or None)."""
    s = ram[STRUCT_LOWER_NOW if tone else STRUCT_UPPER_NOW]
    bits = IROM[STRUCTURE_BITS + s] >> (2 * part) & 3          # L:0464-0485
    pcm, ring = bits & 2, bits & 1
    lo = (0x80 if pcm else 0) | (0x20 if ring else 0) | (0 if ring else 0x40)   # L:0487-0495
    if not pcm:
        lo = lo & ~0x40 | (0x40 if blk(ram, tone, part, WAVEFORM) & 1 else 0)  # L:0499-049C
    if part:
        lo ^= 0x17                                              # L:04A1
    if pcm:
        w = blk(ram, tone, part, PCM_W)
        hi = (EPROM[E_PCM_LEN + w] << 4 | 8) & 0xff             # L:04B3-04BA
        wave = EPROM[E_PCM_START + w]                           # L:04C7-04CF
        if br is not None:
            br.add('pcm loop' if hi & 0x80 else 'pcm one-shot')
            br.add('ring' if ring else 'no ring')
        if FAULT == 'ctrl':
            hi ^= 0x08
        return lo, hi, wave
    r1 = blk(ram, tone, part, RES) + 1                          # L:04D4-04E7
    hi = r1 | (r1 << 3 & 0xE0)
    if br is not None:
        br.add('synth ring' if ring else 'synth')
        br.add('saw' if lo & 0x40 else 'square')
    if FAULT == 'ctrl':
        hi ^= 0x01
    return lo, hi, None


def tva_level(ram, tone, part, pcm):
    """L:0411-045D: level + 31 - 1.5 * |range - 50| - (synth: resonance / 2), not below 0."""
    r = abs(blk(ram, tone, part, TVA_VR) - 50)
    x = r + (r >> 1)
    if not pcm:
        x += blk(ram, tone, part, RES) >> 1
    v = blk(ram, tone, part, TVA_LEVEL) + 31 - x
    if FAULT == 'tvd':
        v += 1
    return max(0, v)


# --- partial_wave_word (L:07B6-08EA) -------------------------------------------------------------------------------
def kf_signed_hi(i):
    """keyfollow_tab+1[2 * i] with the sign: values 0-2 are negative (L:084C `cmp A,#06H`)."""
    return -kfh(i) if i < 3 else kfh(i)


def wave_word(ram, tone, part, vel, key, pitch_hi, br):
    b = lambda o: blk(ram, tone, part, o)
    pw = pct(b(PW)) + (vel - 64) * (b(PWVR) - 7)                 # L:07B6-07F0
    br.add('pw term %s%s' % ('-' if b(PWVR) < 7 else '+', '-' if vel < 64 else '+'))
    if pw < 0:
        pw = 0; br.add('pw clamp 0')
    elif pw > 255:
        pw = 255; br.add('pw clamp 255')
    c = 0
    bp = b(TVF_BPT)
    point = (bp & 0x3F) - 27
    d = (key - point) if bp & 0x40 else (point - key)          # L:080A-0819, L_0832
    if d >= 0:
        lvl = b(TVF_BLVL)
        g = IROM[TVF_BIAS + lvl] * (d & 0xff)
        c = -g if lvl < 7 else g                               # L_081B-L_082C
        br.add('bias %s %s' % ('>' if bp & 0x40 else '<', '-' if lvl < 7 else '+' if lvl > 7 else '0'))
    else:
        br.add('bias %s outside' % ('>' if bp & 0x40 else '<'))
    c += 128 * (b(CUTOFF) + 27)                                # L_083C-0846
    tk, pk = b(TVF_KF), b(PKF)
    dd = kf_signed_hi(tk) - kf_signed_hi(pk)                   # L:0849-088B, four cases by the two signs
    br.add('kf %s%s' % ('-' if tk < 3 else '+', '-' if pk < 3 else '+'))
    c += key * dd                                             # L_088C-08B7
    br.add('key*kf %s%s' % ('-' if key < 0 else '+', '-' if dd < 0 else '+'))
    if FAULT == 'wave':
        c += 64
    c = s16(c)
    if c >= 0x4000:
        c = 0x3FC0; br.add('cutoff clamp top')
    elif c < 0:
        c = 0; br.add('cutoff clamp 0')
    hi = (c << 2) >> 8 & 0xff                                 # L:08CD
    s = pitch_hi + hi
    if s >= 0x158:                                            # L:08D2-08DF
        hi = (hi - (s - 0x158)) & 0xff
        br.add('pitch limit applied')
    elif s == 0x157:
        br.add('pitch limit 157H kept')
    if s == 0x158:
        br.add('pitch limit sum 158H')
    return hi << 8 | pw


# --- the envelopes ---------------------------------------------------------------------------------------------------
def ashr(v, n):
    return v >> n                                             # Python's >> is arithmetic


def x_limit(x):
    """speed = 128 - x with x limited to 1 ... 127, the low byte of an up word."""
    return 0x80 - x


def tvf_start(ram, tone, part, vel, key, br):
    """L_1971-1A20 (tvf_env_start's patch): (scale, time offset, word)."""
    b = lambda o: blk(ram, tone, part, o)
    vr = b(TVF_VR)
    f = (109 - vr + ((vr * vel) << 2 >> 8)) & 0xff
    dkf = b(TVF_DKF)
    if dkf == 0:
        kt, neg = 0, False; br.add('dkf 0')
    elif dkf == 4:
        kt, neg = key, False; br.add('dkf 4 key %s' % ('<0' if key < 0 else '>=0'))               # X = 0: taken as not negative (L:1995)
    else:
        kt = ashr(key, 4 - dkf); neg = kt < 0; br.add('dkf 1-3')
    a = f - (kt & 0xff)
    if FAULT == 'tvf_start':
        a += 1
    borrow = a < 0
    a &= 0xff
    if neg and not borrow:                                    # L:19A7-19AC
        a = 0; br.add('dkf limit')
    if not neg and borrow:
        br.add('dkf wrap (B1)')
    p = b(TVF_DEPTH) * a
    if p >> 8 >= 0x40:
        scale = 255; br.add('scale 255')
    else:
        scale = (p << 2) >> 8 & 0xff
    target = scale * b(TVF_L1) >> 8
    tkf = b(TVF_TKF)
    tofs = ashr(key, 5 - tkf) if tkf else 0                   # L:19C6-19E2
    t1 = b(TVF_T1)
    if t1 == 0:
        lo = 0xFF; br.add('t1 0')
    else:
        x = s8(t1 - (tofs & 0xff)) + dist(target)             # `sub R1,R4 ; add R1,R0 ; bv` (L:19F3-19F7)
        if x > 127:
            x = 127; br.add('x 127')
        elif x < 1:
            x = 1; br.add('x 1')
        lo = x_limit(x)
    return scale, tofs & 0xff, target << 8 | lo


def tva_start(ram, tone, part, vel, key, pcm, br):
    """tva_env_start L:09AE-0AAF: (base, time offset, word)."""
    b = lambda o: blk(ram, tone, part, o)
    bp = b(TVA_BPT)
    point = (bp & 0x3F) - 27
    d = (key - point) if bp & 0x40 else (point - key)
    big = False
    bias = 0
    if d >= 0:
        prod = IROM[TVA_BIAS + b(TVA_BLVL)] * (d & 0xff)
        if prod >> 8 >= 0x10:
            big = True; br.add('tva bias >= 1000H')
        else:
            bias = prod >> 5
            br.add('tva bias %s' % ('>' if bp & 0x40 else '<'))
    else:
        br.add('tva bias outside')
    r = b(TVA_VR) - 50
    if r < 0:
        vt = (4 * -r * (128 - vel)) >> 8; br.add('tva vr -')
    else:
        vt = (4 * r * vel) >> 8; br.add('tva vr +')
    base = tva_level(ram, tone, part, pcm) + vt - bias
    if big or base < 0:
        base = 0; br.add('tva base 0')
    if FAULT == 'tva_start':
        base += 1
    base &= 0xff
    target = (base + b(TVA_L1)) & 0xff
    vf = b(TVA_VF)
    vt2 = ashr(vel - 64, 6 - vf) & 0xff
    br.add('vf %d vel %s' % (vf, '<64' if vel < 64 else '>=64'))
    tkf = b(TVA_TKF)
    if tkf == 0:
        x_k, tofs = 0, 0
    elif tkf == 4:
        x_k, tofs = 4, key; br.add('tva tkf 4 (B2)')       # L:0A43: X still holds the parameter
    else:
        x_k = tofs = ashr(key, 4 - tkf) & 0xff
    r4 = (vt2 + x_k) & 0xff
    l1, t1 = b(TVA_L1), b(TVA_T1)
    if t1 == 0:
        lo = 0xFF; br.add('tva t1 0')
    else:
        x = s8(t1 - r4) + dist(l1)                            # `sub R1,R4 ; add R1,R0 ; bv` (L:0A66-0A6A)
        if x > 127:
            lo = x_limit(127); br.add('tva x overflow 127')
        elif x < 1:
            lo = x_limit(1); br.add('tva x 1')
        else:
            lo = x_limit(x)
    if l1 == 0:
        lo = 0xFF; br.add('tva l1 0')
    return base, tofs & 0xff, target << 8 | lo


def seg_time(t, tofs):
    """la32_int L:0D23-0D3A / tvf_env_segment L:0D72-0D84: max(1, t - ofs) * 1.25, the sum limited to 127."""
    a = (t - tofs) & 0xff
    if not t > s8(tofs):                                      # `bgt`: the signed compare, overflow included
        a = 1
    a = (a + (a >> 2)) & 0xff
    return 0x7F if a & 0x80 else a


def seg_word(target, dlevels, t, tofs, down):
    x = dist(dlevels) + seg_time(t, tofs)
    if x & 0x80:
        x = 0x7F
    if x == 0:
        x = 1
    return target << 8 | (-x & 0x7F) | (0x80 if down else 0)


def tvf_segment(ram, tone, part, s, scale, tofs, br):
    """la32_int L:0CA5-0CDC with tvf_env_segment L:0D56-0D98."""
    b = lambda o: blk(ram, tone, part, o)
    lv = [b(TVF_L1), b(TVF_L1 + 1), b(TVF_L1 + 2), b(TVF_SUS)]
    cur, nxt, t = lv[s], lv[s + 1], b(TVF_T1 + s + 1)
    target = scale * nxt >> 8
    d = scale * abs(nxt - cur) >> 8
    br.add('tvf seg %d %s' % (s, 'down' if cur >= nxt else 'up'))
    if FAULT == 'seg':
        t += 1
    return seg_word(target, d, t, tofs, cur >= nxt)


def tva_segment(ram, tone, part, s, base, tofs, br):
    """la32_int L_0CDD-0D55."""
    b = lambda o: blk(ram, tone, part, o)
    lv = [b(TVA_L1), b(TVA_L1 + 1), b(TVA_L1 + 2), b(TVA_SUS)]
    cur, nxt, t = lv[s], lv[s + 1], b(TVA_T1 + s + 1)
    target = (base + nxt) & 0xff
    if s + 1 == 3 and nxt == 0:
        target = 0; br.add('tva sustain 0')
    br.add('tva seg %d %s' % (s, 'down' if cur >= nxt else 'up'))
    if FAULT == 'seg':
        t += 1
    return seg_word(target, abs(nxt - cur), t, tofs, cur >= nxt)


def release_x(t5, tofs):
    a = (t5 - tofs) & 0xff                                    # `sub A,ofs ; bp` (L:0AF1 / 0B5C): bit 7 of the byte
    if s8(a) < 0:
        a = 0
    x = (a + (a >> 2)) & 0xff
    if x == 0:
        x = 1
    if x & 0x80:
        x = 0x7F
    return x


def tvf_release(ram, tone, part, scale, tofs, br):
    """tvf_env_release L:0ABF-0B29."""
    b = lambda o: blk(ram, tone, part, o)
    end = b(TVF_END)
    target = scale * 100 >> 8 if end else 0
    x = release_x(b(TVF_T1 + 4), tofs)
    if FAULT == 'release':
        x = max(1, x - 1)
    br.add('tvf release end %d' % end)
    return target << 8 | (0x80 - x) | (0 if end else 0x80)


def tva_release(ram, tone, part, base, tofs, pcm, ctrl_hi, br):
    """tva_env_release L:0B2A-0BA9."""
    b = lambda o: blk(ram, tone, part, o)
    end = b(TVA_END)
    if end and pcm and not ctrl_hi & 0x80:
        end = 0; br.add('tva release one-shot -> 0')
    target = (base + 100) & 0xff if end else 0
    x = release_x(b(TVA_T1 + 4), tofs)
    if FAULT == 'release':
        x = max(1, x - 1)
    br.add('tva release end %d' % end)
    return target << 8 | (0x80 - x) | (0 if end else 0x80)


# --- partial_pitch (L:0D99-0FBA) --------------------------------------------------------------------------------------
def conv(m, w=0x5555):
    """|value| * w >> 16, the high word limited to 1FFFH, times 4 (L:0DB1-0DC0)."""
    h = (m * w) >> 16
    if h >> 8 >= 0x20:
        h = 0x1FFF
    return h << 2 & 0xffff


def partial_pitch(ram, tone, part, v, rd, br):
    b = lambda o: blk(ram, tone, part, o)
    i = part + 2 * tone                                       # the cells tone_values_derive left (checked: group tvd)
    o = s16(ram[PITCH_OFS_HI + i] << 8 | ram[PITCH_OFS_LO + i])
    up = -conv(-o) if o < 0 else conv(o)
    pm = b(PENV_MODE)
    if pm:
        pp = s16(rd(PENV_PITCH + 2 * v) | rd(PENV_PITCH + 2 * v + 1) << 8)
        up += pp if pm == 1 else -pp
        br.add('penv %s' % ('+' if pm == 1 else '-'))
    lm = b(LFO_MODE)
    if lm:
        if lm == 3:
            up += s16(rd(PMOD_CTRL + 2 * tone) | rd(PMOD_CTRL + 2 * tone + 1) << 8); br.add('lfo A&L')
        else:
            pl = s16(rd(PMOD_LFO + 2 * tone) | rd(PMOD_LFO + 2 * tone + 1) << 8)
            up += pl if lm == 1 else -pl
            br.add('lfo %s' % ('+' if lm == 1 else '-'))
    bm = b(BEND_MODE) & 3
    kf = b(PKF)
    if bm:
        bi = EPROM[E_L2049 + 16 * ram[KEY_MODE_NOW] + v]
        bw = s16(rd(BEND_WORD_LO + bi) | rd(BEND_WORD_HI + bi) << 8)
        if bm & 1:                                             # KEY (L_0E92)
            t = conv(abs(bw), kfw(kf))
            pos = (bw >= 0) == (kf >= 3)
            up += t if pos else -t
            br.add('bend KEY b%s kf%s' % ('-' if bw < 0 else '+', '-' if kf < 3 else '+'))
        else:                                                  # NOM
            up += -conv(-bw) if bw < 0 else conv(bw)
            br.add('bend NOM %s' % ('-' if bw < 0 else '+'))
    up = s16(up)
    kp = s16(rd(KEY_PITCH + 2 * v) | rd(KEY_PITCH + 2 * v + 1) << 8)
    m = abs(kp)
    prod = m * kfw(kf)
    h = prod >> 16
    if h >> 8 >= 0x20:
        h = 0x1FFF
    t = (h << 2 & 0xffff) | (prod >> 14 & 3)                   # L:0F21-0F2C: two more bits from the low word
    t = s16(t) if (kp >= 0) == (kf >= 3) else -s16(t)
    if FAULT == 'pitch':
        t += 4
    br.add('key %s kf %s' % ('-' if kp < 0 else '+', '-' if kf < 3 else '0' if kf == 3 else 's' if kf > 14 else '+'))
    pb = ram.w16(PITCH_BASE)
    p = s16(t) + pb
    if not -32768 <= p <= 32767:
        p = 0x7FFF; br.add('base overflow')
    pcm = ram[PARTIAL_CTRL + 2 * part + 4 * tone] & 0x80        # pitch_ctrl = partial_ctrl_lo (L:0519)
    if pcm:
        p -= 0x4000; br.add('pcm -4000H')
        if p < -32768:
            p = -32768; br.add('pcm overflow')
    q = p + up
    if q > 32767:
        q = 0x6800; br.add('clamp 6800H (overflow)')
    elif q < -32768:
        q = -32768; br.add('clamp 8000H')
    elif q > 0x6800:
        q = 0x6800; br.add('clamp 6800H')
    return (q & 0xffff) ^ 0x8000


def pitch_base(ram):
    """voice_update L:2884-2896: 1064H + (pct(master tune) * 256 * 155H) >> 16."""
    v = 0x1064 + ((pct(ram[SETTINGS]) << 8) * 0x155 >> 16)
    return v + (1 if FAULT == 'pitch_base' else 0)


def fold_key(raw, shift):
    """voice_start L:0581-0591 and L_1949-196E: key - C4 + shift - 24, folded into -48 ... +48 by octaves."""
    k = s8(raw - 0x3C + shift - 0x18)
    while k > 48:
        k -= 12
    while k < -48:
        k += 12
    return k + (1 if FAULT == 'key' else 0)


def penv_level0(ram, tone, vel):
    """voice_start L:05DE-065F: (penv_velo_factor, penv_value)."""
    l0 = com(ram, tone, CP_PENV_L0) - 50
    vr = com(ram, tone, CP_PENV_VR)
    f = 65 if vr == 0 else (vel + 65) >> 1 if vr == 1 else (vel + 2) & 0xff
    v = IROM[PENV_LEVEL + abs(l0)] * f
    if FAULT == 'penv':
        v += 1
    return f, u16(-v if l0 < 0 else v)


# --- smooth_write and its three words (L:0FF8-127C) -----------------------------------------------------------------
def pw_mod(ram, tone, part, lfo, at, br):
    b = lambda o: blk(ram, tone, part, o)
    sel = b(PW_SEL)
    v = s16(lfo)
    if sel & 1:
        v = -v
    u = u16(v + 0x4000)
    d = b(PW_DEPTH)
    a = (2 * d & 0xff) + (d >> 1) & 0xff
    t = u * (a * 257) >> 16
    ar = b(PW_AR) - 7
    k = abs(ar)
    k15 = k + (k >> 1)
    p = (k15 * at) << 5 & 0xffff
    if ar < 0:
        if p & 0x8000:
            p = 0x7FFF; br.add('pw at clamp')
        r = u16(t - p); br.add('pw ar -')
    else:
        r = u16(p + t)
        if r & 0x8000:
            r = 0x7FFF; br.add('pw at clamp')
        br.add('pw ar +')
    if FAULT == 'smooth':
        r += 1
    return u16(r + 0x8000)


def tvf_mod(ram, tone, part, lfo, at, br):
    b = lambda o: blk(ram, tone, part, o)
    v = s16(lfo)
    if b(TVF_SEL) & 1:
        v = -v
    d = b(TVF_MDEPTH)
    t = -((-v) * (d * 256) >> 16) if v < 0 else v * (d * 256) >> 16
    ar = b(TVF_AR) - 7
    k = abs(ar)
    p = ((k + (k >> 1)) * at) << 4 & 0xffff
    r = t - p if ar < 0 else t + p
    br.add('tvf mod ar %s' % ('-' if ar < 0 else '+'))
    return u16(r + 0x8000)


def tva_mod(ram, tone, part, lfo, at, br):
    b = lambda o: blk(ram, tone, part, o)
    v = s16(lfo)
    u = u16(0x4000 + v) if b(TVA_SEL) & 1 else u16(0x4000 - v)
    t = u * (b(TVA_MDEPTH) * 256) >> 16
    ar = b(TVA_AR) - 7
    q = (2 * abs(ar)) ** 2 & 0xff
    a = (127 - at) & 0xff if ar >= 0 else at
    br.add('tva mod ar %s' % ('-' if ar < 0 else '+'))
    return u16(0xF5FF - (a * q + t))


def smooth_owner(ram, e):
    """entry -> (tone, partial) whose words smooth_write puts there (L:1003-10CD, L_1206)."""
    g = e >> 3
    ring = ram[TONE_RING]
    if whole(ram):
        part = g & 1
        if part and ring & 1:
            part = 0
        return 0, part
    swap = ram[SMOOTH_SWAP] >> 4 & 2                          # 20H: the upper tone in groups 2, 3
    tone = 0 if (g & 2) == swap else 1
    part = g & 1
    if part and ring >> tone & 1:
        part = 0
    return tone, part


# --- the timer 1 tick (portamento_tick, penv_tick, lfo_tick, L:27B6-27CC) --------------------------------------------
class Cells:
    def __init__(self, m):
        self.m = dict(m)

    def __getitem__(self, a): return self.m.get(a, 0)
    def __setitem__(self, a, v): self.m[a] = v & 0xff
    def w(self, a): return self[a] | self[a + 1] << 8
    def setw(self, a, v): self[a] = v; self[a + 1] = v >> 8


def tick_porta(c, br):
    hp = c[HOLD_PORTA]
    for v in range(16):
        tg = s16(c.w(KEY_PITCH_TARGET + 2 * v))
        kp = s16(c.w(KEY_PITCH + 2 * v))
        on = hp >> (0 if v < 8 else 1) & 1
        tm = c[CTL_UPPER + 1 + (8 if v >= 8 else 0)]
        if not on or tm == 0:
            kp = tg
        else:
            st = IROM[PORTA_RATE + tm] * 4
            if FAULT == 'tick_porta':
                st += 1
            if tg < kp:
                kp -= st
                if not tg < kp:
                    kp = tg
                br.add('porta down')
            else:
                kp += st
                if tg <= kp:
                    kp = tg
                br.add('porta up')
        c.setw(KEY_PITCH + 2 * v, kp)


def penv_voice(c, v, tone, br):
    st = c[PENV_STATE + v]
    if st & 0x40 or st & 0x20:
        return
    cm = lambda o: c[TMP + 0xC0 * tone + 0x80 + o]
    val = s16(c.w(PENV_VALUE + 2 * v))
    step = s16(c.w(PENV_STEP + 2 * v))
    tgt = s16(c.w(PENV_TARGET + 2 * v))

    def arrive(n, value):
        n = (n + 1) & 0xff
        if n in (3, 4):
            n |= 0x40
        c[PENV_STATE + v] = n | 0x80
        return value

    def level(n):
        l = cm(CP_PENV_L0 + 1 + n) - 50
        x = IROM[PENV_LEVEL + abs(l)] * c[PENV_VELO + v]
        if FAULT == 'tick_penv':
            x += 1
        return s16(-x if l < 0 else x)

    if st & 0x80:
        n = st & 0x7F
        if n >= 4:
            c[PENV_STATE + v] = n | 0x40
            return
        if n == 0:                                            # penv_note_setup L:1444-14A1
            vr = cm(CP_PENV_VR)
            vel = c[VOICE_VELOCITY + v]
            c[PENV_VELO + v] = 65 if vr == 0 else (vel + 65) >> 1 if vr == 1 else vel + 2
            tkf = cm(CP_PENV_TKF)
            c[PENV_TIME_OFS + v] = ashr(s8(-c[VOICE_KEY + v]), 5 - tkf) if tkf else 0
            br.add('penv setup vr %d' % vr)
        t = cm(CP_PENV_T1 + n)
        if t != 0:
            target = level(n)
            c.setw(PENV_TARGET + 2 * v, target)
            tt = s8(t + c[PENV_TIME_OFS + v])
            if tt > 50:
                tt = 50; br.add('penv t 50')
            if tt < 0:
                tt = 0; br.add('penv t 0 (limit)')
            if tt != 0:
                d = IROM[PENV_TIME + tt]
                q = (abs(target - val) & 0xffff) // d
                if tt >= 32:
                    q >>= 2; br.add('penv t>=32')
                q += 1
                if q & 0x8000:
                    q = 0x7FFF
                stp = -q if target < val else q
                br.add('penv seg %s' % ('down' if target < val else 'up'))
                c.setw(PENV_STEP + 2 * v, stp)
                c[PENV_STATE + v] = n
                store(c, v, val)
                return
        val = arrive(n, level(n))                              # time 0 (L_1410): no target stored
        br.add('penv time 0')
        store(c, v, val)
        return
    nv = val + step
    if not -32768 <= nv <= 32767:
        nv = tgt; val = arrive(st, nv); br.add('penv overflow')
    elif (step < 0 and nv >= tgt) or (step >= 0 and nv < tgt):
        val = nv
    else:
        val = arrive(st, tgt); br.add('penv arrive')
    store(c, v, val)


def store(c, v, val):
    c.setw(PENV_VALUE + 2 * v, val)
    c.setw(PENV_PITCH + 2 * v, s16(val) >> 2)


def ones_mul(v, m):
    """|v| * m >> 16 with the sign by ones' complement (ax_invert L:17ED around MULUW)."""
    neg = v & 0x8000
    x = inv16(v) if neg else v
    r = x * m >> 16
    return inv16(r) if neg else r


def wave65(h):
    """the 65 * h of L:155E-1563: (h << 8 | (4h & FFH)) >> 2."""
    return ((h << 8) | (h << 2 & 0xff)) >> 2


def tick_lfo(c, tm0, br):
    de = LFO1_RAW
    for i in range(6):
        cnt = 6 - i
        tone = 0 if i < 3 else 1
        prm = TMP + 0xC0 * tone + 0x80 + CP_LFO1 + 4 * (i % 3)
        hl = LFO_PHASE + 2 * i
        p0 = c.w(hl)
        p1 = u16(p0 - lfo_rate(c[prm + 1]))
        c.setw(hl, p1)
        wf = c[prm]
        if wf == 0:
            v = u16((p0 - 0xC000) << 1) if p0 & 0x8000 else u16((0x7FFF - p0 - 0x4000) << 1)
        elif wf == 1:
            v = u16(p0 - 0x8000)
        elif wf == 2:
            v = 0x7FFF if p0 & 0x8000 else 0
        else:
            if (p0 ^ p1) & 0x8000:
                t = tm0.pop(0) if tm0 else None
                if t is None:
                    v = c.w(hl + 0x24); br.add('rnd without TM0 read')
                else:
                    a = u16(t + 0x0400)
                    a = a & 0xff00 | (a + cnt) & 0xff
                    v = IROM[a] | IROM[a + 1] << 8
                    c.setw(hl + 0x24, v)
                    br.add('rnd new')
            else:
                v = c.w(hl + 0x24)
        br.add('lfo wave %d' % wf)
        if FAULT == 'tick_lfo':
            v = u16(v + 1)
        c.setw(hl + 0x0C, v)
        if i in (0, 3):
            c.setw(de, v)
            ctl = CTL_UPPER + 8 * tone
            cm = TMP + 0xC0 * tone + 0x80
            h1 = IROM[PMOD_DEPTH + c[cm + CP_PMOD_LEVER]] * c[ctl] >> 8
            h2 = IROM[PMOD_DEPTH + c[cm + CP_PMOD_AFTER]] * c[ctl + 3] >> 8
            s = wave65(h1) + wave65(h2)
            if s >= 0x1000:
                s = 0xFFF; br.add('pmod ctrl limit')
            c.setw(de + 4, s)
            c.setw(de + 8, ones_mul(v, s))
        w = c.w(hl + 0x18)
        delay = c[prm + 2]
        if w & 0x8000:
            amt = w & 0xff
        else:
            if not w & 0x4000:
                w = u16(w + lfo_rate(100 - delay))
                if w >> 8 < 0x3F:
                    c.setw(hl + 0x18, w); amt = 0; br.add('lfo delay')
                    w = None
                else:
                    w = 0x4000; br.add('lfo delay end')
            if w is not None:
                lo = (w & 0xff) + IROM[LFO_FADE + (delay >> 3)]
                if lo > 0xff:
                    w = 0xC0FF; br.add('lfo fade done')
                else:
                    w = w & 0xff00 | lo; br.add('lfo fading')
                amt = w & 0xff
                c.setw(hl + 0x18, w)
        c.setw(hl + 0x0C, ones_mul(c.w(hl + 0x0C), ((amt << 8) | amt) >> 1))
        if i in (0, 3):
            cm = TMP + 0xC0 * tone + 0x80
            h = IROM[PMOD_DEPTH + c[cm + CP_PMOD_DEPTH]] * amt >> 8
            d50 = ((h >> 1) << 8 | (h << 1 & 0xff)) >> 2
            c.setw(de + 0x10, d50)
            s = c.w(de + 4) + d50
            if s >= 0x1000:
                s = 0xFFF; br.add('pmod depth limit')
            c.setw(de + 0x0C, ones_mul(c.w(de), s))
            de += 2
    for a in (PMOD_CTRL, PMOD_CTRL + 2, PMOD_LFO, PMOD_LFO + 2):  # the EPROM's + 1, L:27B6-27CC
        if c[a + 1] & 0x80:
            c.setw(a, c.w(a) + 1)


TICK_CELLS = (list(range(KEY_PITCH, KEY_PITCH + 32)) + list(range(PENV_PITCH, PENV_STATE + 16)) +
              list(range(LFO_PHASE, 0xCD54)))


def tick_group(a):
    if KEY_PITCH <= a < KEY_PITCH + 32:
        return 'tick_porta'
    if a < LFO_PHASE:
        return 'tick_penv'
    return 'tick_lfo'


# --- the log readers --------------------------------------------------------------------------------------------------
def addr_of(s):
    return int(s.split(':')[1], 16), s.split(':')[0]


def read_la32(fn):
    """(time in 0.1 us, 0, offset or -1 for a status read, byte, pc, view)"""
    with open(fn) as f:
        for ln in f:
            t, a, v, who = ln.split()
            pc, view = addr_of(who)
            yield int(round(float(t) * 10)), 0, (-1 if a == 'RD' else int(a, 16)), int(v, 16), pc, view


def read_watch(fn):
    """(time, 1, 'W' / 'R', address, byte, pc, view)"""
    with open(fn) as f:
        for ln in f:
            t, d, a, v, who = ln.split()
            if who == 'INT':
                pc, view = -1, 'INT'
            else:
                pc, view = addr_of(who)
            yield int(round(float(t) * 10)), 1, d, addr_of(a)[0], int(v, 16), pc, view


def read_marks(fn):
    with open(fn) as f:
        for ln in f:
            t, k = ln.split()
            yield int(round(float(t) * 10)), 2, k


def L(pc, view, lo, hi):
    return view == 'L' and lo <= pc <= hi


GROUPS = ('tvd', 'pair', 'ctrl', 'wave', 'tvf_start', 'tva_start', 'seg', 'release', 'eow', 'pitch', 'pitch_base',
          'key', 'penv', 'tick_porta', 'tick_penv', 'tick_lfo', 'smooth', 'bend')


class Checker:
    def __init__(self):
        self.n = {g: [0, 0] for g in GROUPS}
        self.diff = {g: [] for g in GROUPS}
        self.br = {g: set() for g in GROUPS}
        self.ram = Ram()
        self.part = {}          # p -> per note: tone, part, voice, scale, tvf tofs, base, tva tofs, pcm
        self.lo = {}            # LA32 low-byte latch per offset
        self.tick0 = None
        self.tm0 = []
        self.tm0_part = {}
        self.pitch_now = {}
        self.in_setup = False
        self.o7 = collections.Counter()

    def reset(self):
        """a new run: the machine starts from reset"""
        self.ram = Ram()
        self.part, self.lo, self.pitch_now, self.tm0, self.tm0_part = {}, {}, {}, [], {}
        self.tick0, self.in_setup = None, False

    def cmp(self, g, t, what, got, want):
        self.n[g][0] += 1
        if got == want:
            self.n[g][1] += 1
        elif len(self.diff[g]) < 8:
            self.diff[g].append('%.6f %s: %04X, restated %04X' % (t / 1e7, what, got, want))

    def rd(self, a):
        return self.ram.rd.get(a, self.ram[a])

    # ---------------- watched cells
    def watch(self, t, d, a, v, pc, view):
        ram = self.ram
        if d == 'R':
            if L(pc, view, 0x0D99, 0x0FBA) or L(pc, view, 0x0FF8, 0x127C):   # partial_pitch, smooth_write
                ram.rd[a] = v
            if a & 1 and KEY_PITCH < a < KEY_PITCH + 32 and L(pc, view, 0x0F10, 0x0F10):
                v_ = (a - KEY_PITCH) >> 1                       # partial_pitch's last read: restate now (B = the voice)
                part = ram[CUR_PARTIAL]
                self.pitch_now[v_, part] = partial_pitch(ram, voice_tone(ram, v_), part, v_, self.rd, self.br['pitch'])
            if a in (0xFF88, 0xFF89) and L(pc, view, 0x16C1, 0x1728):
                self.tm0_part[a] = v
                if len(self.tm0_part) == 2:
                    self.tm0.append(self.tm0_part[0xFF88] | self.tm0_part[0xFF89] << 8)
                    self.tm0_part = {}
            return
        ram.m[a] = v
        if L(pc, view, 0x0357, 0x04F0):                       # tone_values_derive / partial_ctrl_set, bank 6
            if PITCH_OFS_LO <= a < PITCH_OFS_LO + 8:
                self.in_setup = False                          # tone_values_derive begins with pitch_ofs
            if self.in_setup:                                  # partial_ctrl_set called by structure_setup, bank 4
                if PARTIAL_CTRL <= a < PCM_WAVE + 8:
                    self.o7['%s %02X' % ('ctrl' if a < PCM_WAVE else 'wave', v)] += 1
            else:
                self.watch_tvd(t, a, v)
        elif a == PITCH_BASE + 1 and L(pc, view, 0x2884, 0x2896):
            self.cmp('pitch_base', t, 'pitch_base', ram.w16(PITCH_BASE), pitch_base(ram))
        elif a == CUR_KEY and L(pc, view, 0x0592, 0x0592):
            v_ = ram[0xFE7E]
            tone = voice_tone(ram, v_)
            want = fold_key(ram[PANEL_KEYS + v_] & 0x7F, ram[PATCH + (PT_LKS if tone else PT_UKS)])
            self.cmp('key', t, 'cur_key v%d' % v_, s8(v), want)
            self.br['key'].add('fold' if abs(s8(ram[PANEL_KEYS + v_] & 0x7F) - 60 + ram[PATCH + (PT_LKS if tone else PT_UKS)] - 24) > 48 else 'no fold')
        elif PENV_VALUE <= a < PENV_VALUE + 32 and a & 1 == 0 and L(pc, view, 0x0641, 0x0660):
            v_ = (a - PENV_VALUE) >> 1
            f, want = penv_level0(ram, voice_tone(ram, v_), ram[CUR_VELOCITY])
            self.cmp('penv', t, 'level 0 v%d' % v_, ram.w16(a), want)
            self.cmp('penv', t, 'velo factor v%d' % v_, ram[PENV_VELO + v_], f)
            self.br['penv'].add('level0 vr %d %s' % (com(ram, voice_tone(ram, v_), CP_PENV_VR),
                                                     '-' if com(ram, voice_tone(ram, v_), CP_PENV_L0) < 50 else '+'))
        elif BEND_WORD_LO <= a < BEND_WORD_LO + 9 and L(pc, view, 0x30DE, 0x3108):
            self.watch_bend(t, a - BEND_WORD_LO)

    def watch_tvd(self, t, a, v):
        ram = self.ram
        if PITCH_OFS_LO <= a < PITCH_OFS_LO + 4:              # the low byte is stored last
            i = a - PITCH_OFS_LO
            self.cmp('tvd', t, 'pitch_ofs[%d]' % i, ram[PITCH_OFS_HI + i] << 8 | v, pitch_ofs(ram, i >> 1, i & 1))
        elif PARTIAL_CTRL <= a < PARTIAL_CTRL + 8 and a & 1 == 0:
            i = (a - PARTIAL_CTRL) >> 1
            lo, hi, wv = partial_ctrl(ram, i >> 1, i & 1, self.br['tvd'])
            # the order: PCM stores hi then lo, synth lo then hi; compare at the PCM wave / the hi byte
            if wv is not None:
                self.cmp('tvd', t, 'ctrl lo[%d]' % i, v, lo)
        elif PARTIAL_CTRL + 1 <= a < PARTIAL_CTRL + 8 and a & 1:
            i = (a - PARTIAL_CTRL) >> 1
            lo, hi, wv = partial_ctrl(ram, i >> 1, i & 1)
            if wv is None:
                self.cmp('tvd', t, 'ctrl[%d]' % i, ram[a - 1] | v << 8, lo | hi << 8)
            else:
                self.cmp('tvd', t, 'ctrl hi[%d]' % i, v, hi)
        elif PCM_WAVE + 1 <= a < PCM_WAVE + 8 and a & 1:
            i = (a - PCM_WAVE) >> 1
            wv = partial_ctrl(ram, i >> 1, i & 1)[2]
            self.cmp('tvd', t, 'pcm wave[%d]' % i, ram[a - 1] | v << 8, wv * 0x101)
        elif PARTIAL_TVA_LEVEL <= a < PARTIAL_TVA_LEVEL + 4:
            i = a - PARTIAL_TVA_LEVEL
            tone, part = i >> 1, i & 1
            pcm = partial_ctrl(ram, tone, part)[0] & 0x80
            self.cmp('tvd', t, 'partial_tva_level[%d]' % i, v, tva_level(ram, tone, part, pcm))
            self.br['tvd'].add('tva level %s' % ('pcm' if pcm else 'synth'))

    def watch_bend(self, t, g):
        """bend_word_set L:30DE: bender term of group g + aftertouch term of its tone, limited."""
        ram = self.ram
        eight_lower = ram[KEY_MODE_FLAGS] & 1
        tone = (eight_lower if g < 8 else 1 - eight_lower)
        val = ram[BENDER_VALUE_LO + g] | ram[BENDER_VALUE_HI + g] << 8
        rng = ram[CTL_UPPER + 4 + 8 * tone]
        bt = ((val << 1 & 0xffff) >> 8) * rng - (0 if val & 0x8000 else 256 * rng)
        abr = ram[PATCH + PT_ABR] - 12
        at = 2 * ram[CTL_UPPER + 3 + 8 * tone] * abr
        s = u16(bt + at)
        if FAULT == 'bend':
            s = u16(s + 1)
        if s & 0x8000:
            if s < 0xF400:
                s = 0xF400; self.br['bend'].add('limit -12')
        elif s >= 0x0C00:
            s = 0x0BFF; self.br['bend'].add('limit +12')
        self.br['bend'].add('bend %s at %s' % ('-' if val < 0x8000 else '+', '-' if abr < 0 else '+' if abr else '0'))
        self.cmp('bend', t, 'bend word %d' % g, ram[BEND_WORD_LO + g] | ram[BEND_WORD_HI + g] << 8, s)

    # ---------------- the timer 1 tick
    def mark(self, t, k):
        if k == 'L:27AD':
            self.tick0 = {a: self.ram[a] for a in range(0xC300, 0xC5D3)}
            self.tick0.update({a: self.ram[a] for a in range(0xCB00, 0xCDC0)})
            self.tick0.update({a: self.ram[a] for a in range(0xFE00, 0xFE80)})
            self.tm0 = []
        elif k == 'L:27CD' and self.tick0 is not None:
            c = Cells(self.tick0)
            tick_porta(c, self.br['tick_porta'])
            tone_hi = 0 if c[KEY_MODE_NOW] & 0xFB == 0 else 1
            for v in range(16):
                penv_voice(c, v, 0 if v < 8 else tone_hi, self.br['tick_penv'])
            tick_lfo(c, list(self.tm0), self.br['tick_lfo'])
            for g in ('tick_porta', 'tick_penv', 'tick_lfo'):
                cells = [a for a in TICK_CELLS if tick_group(a) == g]
                got = [self.ram[a] for a in cells]
                want = [c[a] for a in cells]
                self.n[g][0] += 1
                if got == want:
                    self.n[g][1] += 1
                elif len(self.diff[g]) < 8:
                    bad = [(a, x, y) for a, x, y in zip(cells, got, want) if x != y][:4]
                    self.diff[g].append('%.6f tick: ' % (t / 1e7) + ', '.join('%04X=%02X want %02X' % b for b in bad))
            self.tick0 = None

    # ---------------- LA32 words
    def la32(self, t, off, v, pc, view):
        if off < 0:
            return
        if off >= 0x1C0:
            if off == 0x1C1 and view == 'B4':
                ram = self.ram
                us = ram[PATCH - 0x100 + 0x80 + CP_STRUCT] if False else ram[TMP + 0x80 + CP_STRUCT]
                ls = us if ram[PATCH + PT_KEY_MODE] & 0xFB == 0 else ram[TMP + 0xC0 + 0x80 + CP_STRUCT]
                row = (IROM[STRUCTURE_BITS + us] >> 2 & 1) | (IROM[STRUCTURE_BITS + ls] >> 2 & 1) << 1
                want = EPROM[E_PAIR + 2 * row] | EPROM[E_PAIR + 2 * row + 1] << 8
                if FAULT == 'pair':
                    want ^= 1
                self.br['pair'].add('row %d' % row)
                self.cmp('pair', t, '1C0/1C1', self.lo.get(0x1C0, 0) | v << 8, want)
                self.in_setup = True
            self.lo[off] = v
            return
        if off & 1 == 0:
            self.lo[off] = v
            return
        w = self.lo.get(off - 1, 0) | v << 8
        f, p = off >> 6, (off >> 1) & 31
        ram = self.ram
        if f == 4:
            if L(pc, view, 0x0545, 0x077C):
                vv, part, tone = identify(ram, p)
                lo, hi, wv = partial_ctrl(ram, tone, part, self.br['ctrl'])
                if vv & 8:
                    lo ^= 7
                    self.br['ctrl'].add('voice 8-15')
                self.cmp('ctrl', t, 'CTRL p%d' % p, w, lo | hi << 8)
                pcm = bool(lo & 0x80)
                self.part[p] = dict(tone=tone, part=part, voice=vv, pcm=pcm, hi=hi)
                self.br['pair'].add('whole' if whole(ram) else 'two tones')
            elif L(pc, view, 0x0BD3, 0x0C1E):
                want = ram[LA32_CTRL + 2 * p] | (ram[LA32_CTRL + 2 * p + 1] | 0x80) << 8
                self.cmp('eow', t, 'CTRL p%d at the end of the wave' % p, w, want)
        elif f == 1 and L(pc, view, 0x0545, 0x077C):
            st = self.part.get(p)
            if st is None:
                return
            if st['pcm']:
                wv = partial_ctrl(ram, st['tone'], st['part'])[2]
                self.cmp('wave', t, 'WAVE p%d (PCM)' % p, w, wv * 0x101)
                self.br['wave'].add('pcm')
            else:
                want = wave_word(ram, st['tone'], st['part'], ram[CUR_VELOCITY], s8(ram[CUR_KEY]),
                                 ram[START_PITCH_HI + st['part']], self.br['wave'])
                self.cmp('wave', t, 'WAVE p%d' % p, w, want)
        elif f in (0, 2):
            self.ramp(t, f, p, w, pc, view)
        elif f == 3:
            if L(pc, view, 0x06C0, 0x06EE):
                self.cmp('pitch', t, 'PITCH p%d reset hold' % p, w, 0xFFFF)
            elif L(pc, view, 0x04F1, 0x0544) or L(pc, view, 0x0758, 0x077C):
                vv, part, tone = identify(ram, p)
                want = self.pitch_now.pop((vv, part), None)
                if want is None:
                    self.cmp('pitch', t, 'PITCH p%d without a partial_pitch call' % p, w, -1)
                else:
                    self.cmp('pitch', t, 'PITCH p%d' % p, w, want)
        elif f == 5 and L(pc, view, 0x0FF8, 0x127C):
            e = p
            if e & 7 > 2:
                return
            tone, part = smooth_owner(ram, e)
            sel = blk(ram, tone, part, (PW_SEL, TVF_SEL, TVA_SEL)[e & 7])
            lfo = self.rd(LFO_OUT + (sel & 0x0E) + 6 * tone) | self.rd(LFO_OUT + (sel & 0x0E) + 6 * tone + 1) << 8
            at = self.rd(CTL_UPPER + 3 + 8 * tone)
            fn = (pw_mod, tvf_mod, tva_mod)[e & 7]
            want = fn(ram, tone, part, lfo, at, self.br['smooth'])
            self.br['smooth'].add('sel %d' % sel)
            if ram[TONE_RING] & 3:
                self.br['smooth'].add('ring')
            if ram[SMOOTH_SWAP]:
                self.br['smooth'].add('swap')
            if whole(ram):
                self.br['smooth'].add('whole')
            self.cmp('smooth', t, 'SMOOTH %d' % e, w, want)

    def ramp(self, t, f, p, w, pc, view):
        ram = self.ram
        st = self.part.get(p)
        if L(pc, view, 0x0FBB, 0x0FF7) or st is None:
            return                                             # voice_silence (not a tone parameter)
        tone, part, pcm = st['tone'], st['part'], st['pcm']
        vel, key = ram[CUR_VELOCITY], s8(ram[CUR_KEY])
        if L(pc, view, 0x1971, 0x1A24):
            sc, to, want = tvf_start(ram, tone, part, vel, key, self.br['tvf_start'])
            st['scale'], st['tvf_ofs'] = sc, to
            self.cmp('tvf_start', t, 'TVF start p%d' % p, w, want)
        elif L(pc, view, 0x09AE, 0x0AB1):
            base, to, want = tva_start(ram, tone, part, vel, key, pcm, self.br['tva_start'])
            st['base'], st['tva_ofs'] = base, to
            self.br['tva_start'].add('file %d' % f)
            self.cmp('tva_start', t, 'TVA start p%d' % p, w, want)
        elif L(pc, view, 0x0CC0, 0x0CDC):
            s = ram[RAMP0_SEG + p] - 1
            if 'scale' in st and 0 <= s <= 2:
                self.cmp('seg', t, 'TVF seg %d p%d' % (s, p), w,
                         tvf_segment(ram, tone, part, s, st['scale'], st['tvf_ofs'], self.br['seg']))
        elif L(pc, view, 0x0CDD, 0x0D55):
            s = ram[RAMP0_SEG + p + (32 if f == 2 else 0)] - 1
            if 'base' in st and 0 <= s <= 2:
                self.cmp('seg', t, 'TVA seg %d p%d' % (s, p), w,
                         tva_segment(ram, tone, part, s, st['base'], st['tva_ofs'], self.br['seg']))
        elif L(pc, view, 0x0C81, 0x0C94):
            self.cmp('seg', t, 'hold p%d' % p, w, 0)
            self.br['seg'].add('hold')
        elif L(pc, view, 0x0ABF, 0x0B29):
            if 'scale' in st:
                self.cmp('release', t, 'TVF release p%d' % p, w,
                         tvf_release(ram, tone, part, st['scale'], st['tvf_ofs'], self.br['release']))
        elif L(pc, view, 0x0B2A, 0x0BA9):
            if 'base' in st:
                self.cmp('release', t, 'TVA release p%d' % p, w,
                         tva_release(ram, tone, part, st['base'], st['tva_ofs'], pcm, ram[LA32_CTRL + 2 * p + 1],
                                     self.br['release']))
        elif L(pc, view, 0x0BD3, 0x0C1E):
            self.cmp('eow', t, 'file 0 at the end of the wave p%d' % p, w, 0x007F)
            self.br['eow'].add('end of wave')

    def run(self, name):
        d = os.path.join(OUT, name)
        ev = heapq.merge(read_la32(d + '.la32'), read_watch(d + '.watch'), read_marks(d + '.marks'))
        for e in ev:
            if e[1] == 0:
                self.la32(e[0], e[2], e[3], e[4], e[5])
            elif e[1] == 1:
                self.watch(e[0], e[2], e[3], e[4], e[5], e[6])
            else:
                self.mark(e[0], e[2])


# --- the scripts ------------------------------------------------------------------------------------------------------
def dt1(o, *vals):
    a = [0, o >> 7 & 0x7F, o & 0x7F]
    body = a + list(vals)
    return ' '.join('%02X' % x for x in [0xF0, 0x41, 0x00, 0x14, 0x12] + body + [-sum(body) & 0x7F, 0xF7])


UP1, UP2, UCOM, LO1, LO2, LCOM, PAT = 0, 64, 128, 192, 256, 320, 384


class Script:
    def __init__(self, head):
        self.lines = ['# ' + l for l in head] + ['# written by model/tools/tonecheck.py scripts', '8.000 @%s 50' % P0]
        self.t = 9.0

    def at(self, what, dt=0.03):
        self.lines.append('%.3f %s' % (self.t, what))
        self.t += dt

    def set(self, o, *vals, note=None):
        if note:
            self.lines.append('# ' + note)
        self.at(dt1(o, *vals), 0.05)

    def note(self, key, vel=100, hold=0.4, after=0.35):
        self.at('90 %02X %02X' % (key, vel), hold)
        self.at('80 %02X 00' % key, after)

    def text(self):
        return '\n'.join(self.lines) + '\n'


def scripts():
    out = {}
    # R1: CTRL, structures, pairing rows, PCM waves, resonance, waveform, key mode Whole
    s = Script(['tone_ctrl: CTRL / WAVE of PCM / 1C0-1C1: every structure in both tones (rows 0-3), PCM waves one-shot and',
                'looped, resonance and waveform of a synth partial, key mode Whole (voices 8-15 of the upper tone).'])
    s.note(60)
    for u, l in ((1, 0), (2, 3), (3, 4), (4, 6), (5, 1), (6, 2), (0, 5)):
        s.set(UCOM + CP_STRUCT, u, note='structures %d / %d' % (u + 1, l + 1))
        s.set(LCOM + CP_STRUCT, l)
        s.t += 0.1
        s.note(60, 100, 0.3, 0.2)
        s.note(64, 90, 0.3, 0.2)
    s.set(UCOM + CP_STRUCT, 5, note='upper P + P: PCM waves 47 / 48 (index 46 one-shot, 47 looped), 1, 100')
    for w1, w2 in ((46, 47), (0, 99), (12, 68)):
        s.set(UP1 + PCM_W, w1)
        s.set(UP2 + PCM_W, w2)
        s.note(60, 100, 0.3, 0.2)
    s.set(UCOM + CP_STRUCT, 0, note='upper S + S: resonance and waveform')
    for res, wf in ((0, 0), (2, 1), (3, 0), (20, 1), (30, 0), (19, 1)):
        s.set(UP1 + RES, res)
        s.set(UP1 + WAVEFORM, wf)
        s.set(UP2 + RES, 30 - res)
        s.note(60, 100, 0.3, 0.2)
    s.set(PAT + PT_KEY_MODE, 0, note='key mode Whole: 16 voices of the upper tone')
    s.t += 0.1
    for k in (60, 62, 64, 65, 67, 69, 71, 72, 74):
        s.at('90 %02X 64' % k, 0.05)
    s.t += 0.3
    for k in (60, 62, 64, 65, 67, 69, 71, 72, 74):
        s.at('80 %02X 00' % k, 0.02)
    s.set(UCOM + CP_STRUCT, 1, note='Whole with a ring structure')
    s.note(60, 100, 0.3, 0.2)
    s.set(PAT + PT_KEY_MODE, 1)
    s.t += 0.3
    out['tone_ctrl'] = s

    # R2: the WAVE word of a synth partial
    s = Script(['tone_wave: partial_wave_word on upper partial 1: pulse width with velocity (four signs, both clamps),',
                'cutoff key follow (the four sign cases of TVF - pitch key follow, keys below and above C4), bias on both',
                'sides, both cutoff clamps, the limit against the pitch (sums 157H, 158H, 15AH).'])
    for pw, vr, vel in ((50, 14, 127), (50, 0, 127), (50, 0, 30), (50, 14, 30), (50, 10, 100), (50, 4, 40),
                        (0, 7, 100), (100, 7, 100)):
        s.set(UP1 + PW, pw, vr, note='pulse width %d, velocity range %d, velocity %d' % (pw, vr - 7, vel))
        s.note(60, vel, 0.2, 0.15)
    s.set(UP1 + PW, 50, 7)
    for tk, pk in ((11, 11), (14, 0), (0, 14), (0, 2), (11, 1), (2, 16)):
        s.set(UP1 + TVF_KF, tk, note='TVF key follow %d, pitch key follow %d' % (tk, pk))
        s.set(UP1 + PKF, pk)
        for k in (36, 84):
            s.note(k, 100, 0.2, 0.15)
    s.set(UP1 + TVF_KF, 11)
    s.set(UP1 + PKF, 11)
    for bp, bl in ((27, 14), (27, 0), (27, 7), (91, 14), (91, 0), (40, 3)):
        s.set(UP1 + TVF_BPT, bp, bl, note='TVF bias point %d level %d' % (bp, bl - 7))
        for k in (36, 84):
            s.note(k, 100, 0.2, 0.15)
    s.set(UP1 + CUTOFF, 100, note='cutoff 100, bias >A1 +7 at C7: the top clamp')
    s.set(UP1 + TVF_BPT, 64, 14)
    s.note(96, 100, 0.2, 0.15)
    s.set(UP1 + CUTOFF, 0, note='cutoff 0, bias >A1 -7 at C7: the clamp at 0')
    s.set(UP1 + TVF_BPT, 64, 0)
    s.note(96, 100, 0.2, 0.15)
    s.set(UP1 + TVF_BPT, 27, 7)
    s.set(UP1 + COARSE, 72, note='coarse 72, C8: PITCH E800; cutoff 28 / 29 / 30 / 100 -> sums 157H, 158H, 15AH, 1E6H')
    for cut in (28, 29, 30, 100):
        s.set(UP1 + CUTOFF, cut)
        s.note(108, 100, 0.2, 0.15)
    s.set(UP1 + COARSE, 24)
    out['tone_wave'] = s

    # R3: the envelopes
    s = Script(['tone_env: TVF and TVA envelopes of upper partial 1 (start, segments, release) and the PCM partials',
                'of the lower tone (one-shot end of wave, a looped release to level 100).'])
    s.set(UP1 + TVF_DEPTH, 100, 0, 0, 0, 30, 20, 25, 20, 30, 80, 40, 60, 50, 1, note='TVF: depth 100, times, levels')
    s.set(UP1 + TVA_T1, 20, 25, 30, 20, 30, 90, 60, 80, 70, 1, note='TVA: times, levels, end 100')
    s.set(LO2 + TVA_END, 1, note='lower partial 2 (looped PCM): end level 100')
    s.note(60, 100, 0.6, 0.4)
    for vr, vel in ((100, 1), (100, 64), (100, 127), (50, 30)):
        s.set(UP1 + TVF_VR, vr, note='TVF velocity range %d, velocity %d' % (vr, vel))
        s.note(60, vel, 0.4, 0.3)
    s.set(UP1 + TVF_VR, 0)
    for dkf in (1, 4, 3):
        s.set(UP1 + TVF_DKF, dkf, note='depth key follow %d' % dkf)
        for k in (36, 84):
            s.note(k, 100, 0.4, 0.3)
    s.set(UP1 + TVF_VR, 100, 3, note='B1: depth key follow 3, velocity range 100, C8 velocity 5')
    s.note(108, 5, 0.4, 0.3)
    s.set(UP1 + TVF_VR, 0, 0)
    for tkf in (1, 4):
        s.set(UP1 + TVF_TKF, tkf, note='TVF time key follow %d' % tkf)
        for k in (36, 84):
            s.note(k, 100, 0.4, 0.3)
    s.set(UP1 + TVF_T1, 0, note='TVF time 1 = 0')
    s.note(60, 100, 0.4, 0.3)
    s.set(UP1 + TVF_T1, 100, note='time 1 100, level 1 2, time key follow 4, C0: x above 127')
    s.set(UP1 + TVF_L1, 2)
    s.note(12, 100, 0.3, 0.3)
    s.set(UP1 + TVF_VR, 100, note='time 1 1, scale 255, level 1 100, C8: x below 1')
    s.set(UP1 + TVF_T1, 1)
    s.set(UP1 + TVF_L1, 100, 100, 30, 30, 0)
    s.note(108, 127, 0.4, 0.3)
    s.set(UP1 + TVF_VR, 0, 0, 0, 30, 20, 25, 20, 0, 80, 40, 60, 50, 0, note='TVF back; time 5 = 0, end level 0')
    s.note(60, 100, 0.4, 0.3)
    for vr, vel in ((0, 1), (0, 127), (100, 1), (100, 127), (50, 64)):
        s.set(UP1 + TVA_VR, vr, note='TVA velocity range %d, velocity %d' % (vr - 50, vel))
        s.note(60, vel, 0.4, 0.3)
    s.set(UP1 + TVA_VR, 50)
    for bp, bl, k in ((27, 0, 36), (27, 6, 36), (27, 6, 84), (91, 0, 96), (91, 9, 72)):
        s.set(UP1 + TVA_BPT, bp, bl, note='TVA bias point %d level %d, key %d' % (bp, bl - 12, k))
        s.note(k, 100, 0.4, 0.3)
    s.set(UP1 + TVA_BPT, 27, 12)
    for vf, vel in ((0, 30), (0, 100), (2, 30), (4, 127)):
        s.set(UP1 + TVA_VF, vf, note='velocity follow %d, velocity %d' % (vf, vel))
        s.note(60, vel, 0.4, 0.3)
    s.set(UP1 + TVA_VF, 0)
    for tkf in (2, 4):
        s.set(UP1 + TVA_TKF, tkf, note='TVA time key follow %d' % tkf)
        for k in (36, 84):
            s.note(k, 100, 0.4, 0.3)
    s.set(UP1 + TVA_TKF, 4, note='TVA time key follow 4, time 5 = 100, keys C0 / F#1: time 5 - key above 127')
    s.set(UP1 + TVA_T1 + 4, 100)
    for k in (12, 30, 60):
        s.note(k, 100, 0.4, 0.3)
    s.set(UP1 + TVA_T1 + 4, 30)
    s.set(UP1 + TVA_TKF, 0)
    s.set(UP1 + TVA_T1, 0, note='TVA time 1 = 0')
    s.note(60, 100, 0.4, 0.3)
    s.set(UP1 + TVA_T1, 20)
    s.set(UP1 + TVA_L1, 0, note='TVA level 1 = 0')
    s.note(60, 100, 0.4, 0.3)
    s.set(UP1 + TVA_T1, 100, note='level 1 = 1, time 1 = 100, velocity follow 4, velocity 1: x overflows')
    s.set(UP1 + TVA_L1, 1)
    s.set(UP1 + TVA_VF, 4)
    s.note(60, 1, 0.4, 0.3)
    s.set(UP1 + TVA_T1, 20, 25, 30, 20, 30, 90, 60, 80, 0, 0, 0, note='sustain level 0, end 0')
    s.set(UP1 + RES, 30, note='resonance 30')
    s.note(60, 100, 0.6, 0.4)
    s.set(UP1 + RES, 0)
    s.set(UCOM + CP_STRUCT, 0)
    s.note(48, 100, 1.2, 0.5)
    s.set(LO1 + TVA_END, 1, note='lower partial 1 (one-shot PCM): end level 100, released before and after its end')
    s.note(60, 100, 0.1, 0.4)
    s.note(60, 100, 3.0, 0.4)
    out['tone_env'] = s

    # R4: the PITCH word
    s = Script(['tone_pitch: partial_pitch: offset (coarse, fine, tone fine tune), key shift and the fold, pitch key',
                'follow incl. s1 / s2 and the negative ones, the bender in its three modes, after bend, master tune,',
                'both clamps, portamento.'])
    for co, fi in ((0, 0), (36, 50), (72, 100), (24, 13)):
        s.set(UP1 + COARSE, co, fi, note='coarse %d fine %d' % (co, fi))
        s.note(60, 100, 0.2, 0.15)
    s.set(UP1 + COARSE, 24, 55)
    for ft in (0, 100):
        s.set(PAT + PT_UFT, ft, 100 - ft, note='fine tune %d / %d' % (ft, 100 - ft))
        s.note(60, 100, 0.2, 0.15)
    s.set(PAT + PT_UFT, 50, 50)
    s.set(PAT + PT_UKS, 48, 0, note='key shift +24 / -24, notes 108 and 12: the fold by octaves')
    s.note(108, 100, 0.2, 0.15)
    s.note(12, 100, 0.2, 0.15)
    s.note(90, 100, 0.2, 0.15)
    s.set(PAT + PT_UKS, 24, 24)
    for kf in (0, 1, 2, 3, 11, 14, 15, 16):
        s.set(UP1 + PKF, kf, note='pitch key follow %d' % kf)
        for k in (36, 84):
            s.note(k, 100, 0.15, 0.1)
    s.set(UP1 + PKF, 11)
    s.set(PAT + 26, 12, note='bender range 12')
    for bm in (2, 1, 0):
        s.set(UP1 + BEND_MODE, bm, note='bend mode %d, bender up / down' % bm)
        s.at('90 3C 64', 0.05)
        for val in (0x3FFF, 0x0000, 0x2000, 0x3000):
            s.at('E0 %02X %02X' % (val & 0x7F, val >> 7), 0.08)
        s.at('80 3C 00', 0.1)
    s.set(UP1 + BEND_MODE, 1, note='KEY with a negative key follow, bender up')
    s.set(UP1 + PKF, 0)
    s.at('90 3C 64', 0.05)
    s.at('E0 7F 7F', 0.1)
    s.at('E0 00 00', 0.1)
    s.at('E0 00 40', 0.05)
    s.at('80 3C 00', 0.1)
    s.set(UP1 + PKF, 11)
    for abr in (0, 24):
        s.set(PAT + PT_ABR, abr, note='after bend range %d with aftertouch' % (abr - 12))
        s.at('90 3C 64', 0.05)
        s.at('D0 7F', 0.1)
        s.at('D0 40', 0.1)
        s.at('D0 00', 0.05)
        s.at('80 3C 00', 0.1)
    s.set(PAT + PT_ABR, 12)
    for mt, lsb in ((0x00, 0x00), (0x7F, 0x7F), (0x50, 0x40), (0x40, 0x00)):
        s.lines.append('# master tune (RPN 1): data entry %02X %02X' % (mt, lsb))
        s.at('B0 65 00', 0.01)
        s.at('B0 64 01', 0.01)
        s.at('B0 26 %02X' % lsb, 0.01)
        s.at('B0 06 %02X' % mt, 0.05)
        s.note(60, 100, 0.2, 0.15)
    s.set(UP1 + COARSE, 72, note='clamp 6800H: coarse 72, key follow 2, note 108')
    s.set(UP1 + PKF, 14)
    s.note(108, 100, 0.2, 0.15)
    s.set(LO1 + COARSE, 0, note='clamp 8000H: lower PCM partial, coarse 0, key follow 2, note 12')
    s.set(LO1 + PKF, 14)
    s.note(12, 100, 0.2, 0.15)
    s.set(UP1 + COARSE, 24)
    s.set(UP1 + PKF, 11)
    s.set(LO1 + COARSE, 54)
    s.set(LO1 + PKF, 11)
    s.at('B0 41 7F', 0.05)
    s.set(PAT + 20, 2, note='portamento: mode UL, switch on, times 1 / 50 / 100 / 0')
    for tm in (1, 50, 100, 0):
        s.set(PAT + 28, tm)
        s.at('B0 05 %02X' % (tm * 127 // 100), 0.05)
        for k in (48, 72, 48):
            s.note(k, 100, 0.6, 0.05)
    s.at('B0 41 00', 0.05)
    out['tone_pitch'] = s

    # R5: P-ENV, LFOs, SMOOTH
    s = Script(['tone_mod: the pitch envelope (velocity ranges, levels +-50, times 0 / 1 / 31 / 32 / 50, time key follow),',
                'the six LFOs (four waveforms, delays, sync, the vibrato depths), the SMOOTH words (every LFO select,',
                'aftertouch ranges), ring modulation, the lower-only ring (swap), key mode Whole.'])
    s.set(UP1 + PENV_MODE, 1, note='P-ENV (+) on upper partial 1, (-) on partial 2')
    s.set(UP2 + PENV_MODE, 2)
    for vr, tkf, times, levels, vel, keys in (
            (1, 0, (20, 20, 20, 20), (20, 80, 60, 50, 40), 30, (60,)),
            (2, 0, (1, 31, 32, 50), (0, 100, 0, 50, 100), 127, (60,)),
            (0, 4, (0, 20, 40, 10), (100, 0, 70, 30, 60), 100, (24, 96)),
            (2, 1, (35, 5, 0, 33), (30, 90, 10, 60, 0), 64, (36,)),
            (0, 4, (0, 0, 45, 0), (100, 0, 70, 30, 60), 100, (24,))):
        s.set(UCOM + CP_PENV_VR, vr, tkf, *times, *levels, note='P-ENV range %d tkf %d' % (vr, tkf))
        for k in keys:
            s.note(k, vel, 1.0, 0.8)
    s.set(UP1 + PENV_MODE, 0)
    s.set(UP2 + PENV_MODE, 0)
    s.set(UCOM + CP_PMOD_DEPTH, 60, 100, 80, note='pitch modulation depth / lever / aftertouch')
    s.set(UCOM + CP_LFO1, 3, 100, 0, 1, 1, 80, 50, 0, 2, 70, 100, 1, note='LFO-1 RND, LFO-2 SAW, LFO-3 SQU')
    s.set(LCOM + CP_LFO1, 0, 90, 30, 2, 1, 60, 0, 1, 2, 50, 20, 0)
    for lm in (1, 2, 3):
        s.set(UP1 + LFO_MODE, lm, note='LFO mode %d with modulation and aftertouch' % lm)
        s.at('90 3C 64', 0.3)
        s.at('B0 01 7F', 0.2)
        s.at('D0 7F', 0.2)
        s.at('90 40 64', 0.3)
        s.at('B0 01 20', 0.1)
        s.at('D0 30', 0.2)
        s.at('80 3C 00', 0.02)
        s.at('80 40 00', 0.3)
        s.at('B0 01 00', 0.02)
        s.at('D0 00', 0.05)
    s.set(UCOM + CP_LFO1, 0, 72, 50, 2, note='LFO-1 TRI, sync KEY')
    for sel in range(6):
        s.set(UP1 + PW_SEL, sel, 60 + 8 * sel, (0, 4, 14, 7, 10, 2)[sel], note='LFO select %d' % sel)
        s.set(UP1 + TVF_SEL, (sel + 1) % 6, 100 - 10 * sel, (14, 0, 7, 3, 11, 9)[sel])
        s.set(UP1 + TVA_SEL, (sel + 2) % 6, 20 + 15 * sel, (7, 14, 0, 9, 2, 12)[sel])
        s.set(UP2 + PW_SEL, (sel + 3) % 6, 100, (sel * 3) % 15)
        s.at('90 3C 64', 0.3)
        s.at('D0 7F', 0.2)
        s.at('D0 40', 0.2)
        s.at('D0 00', 0.1)
        s.at('80 3C 00', 0.2)
    s.set(UCOM + CP_STRUCT, 1, note='upper ring (S + S ring); then lower ring only (row 2, swap); then Whole')
    s.note(60, 100, 0.4, 0.2)
    s.set(UCOM + CP_STRUCT, 0)
    s.set(LCOM + CP_STRUCT, 3)
    s.note(60, 100, 0.4, 0.2)
    s.set(PAT + PT_KEY_MODE, 0)
    s.note(60, 100, 0.4, 0.2)
    s.set(PAT + PT_KEY_MODE, 1)
    s.t += 0.2
    out['tone_mod'] = s
    return out


WATCH = ['C300-C32F:w', 'C400-C5D2:w', 'CB00-CDBF:w', 'D300-D3E3:w', 'FE00-FE7F:w', 'CB20-CB3F:r', 'CB90-CBAF:r',
         'CD1C-CD27:r', 'CD48-CD4F:r', 'D3C0-D3D1:r', 'FE03:r', 'FE0B:r', 'FF88-FF89:r']


def emu_cmd(name, seconds):
    d = os.path.join(OUT, name)
    c = [EMU, '--irom', IROM_FN, '--eprom', EPROM_FN, '--fast', '--seconds', '%.1f' % seconds,
         '--midi-in', os.path.join(EXTRA, name + '.txt'), '--la32-log', d + '.la32', '--la32-log-pc',
         '--watch-log', d + '.watch', '--mark', 'L:27AD', '--mark', 'L:27CD', '--mark-log', d + '.marks']
    for w in WATCH:
        c += ['--watch', w]
    return c


def names(args):
    return args or list(scripts())


def cmd_scripts():
    for n, s in scripts().items():
        open(os.path.join(EXTRA, n + '.txt'), 'w').write(s.text())
        print('%s: %d lines, %.1f s' % (n, len(s.lines), s.t))


def cmd_run(args):
    os.makedirs(OUT, exist_ok=True)
    sc = scripts()
    for n in names(args):
        secs = sc[n].t + 0.5
        c = emu_cmd(n, secs)
        t0 = time.time()
        r = subprocess.run(c, cwd=ROOT, stdout=open(os.path.join(OUT, n + '.out'), 'w'), stderr=subprocess.STDOUT)
        print('%s: %.1f emulated s, %.1f s wall, exit %d' % (n, secs, time.time() - t0, r.returncode))
        print('  ' + ' '.join(os.path.relpath(x, ROOT) if x.startswith('/') else x for x in c))


def check(ns, quiet=False):
    ck = Checker()
    for n in ns:
        ck.reset()
        ck.run(n)
    if not quiet:
        for g in GROUPS:
            n, e = ck.n[g]
            print('%-11s compared %7d  equal %7d' % (g, n, e))
            for d in ck.diff[g]:
                print('    ' + d)
            if ck.br[g]:
                print('    branches: ' + '; '.join(sorted(ck.br[g])))
        print('structure_setup (bank 4) partial_ctrl_set stores (O7): ' + ', '.join('%s x%d' % kv for kv in sorted(ck.o7.items())))
    return ck


def cmd_check(args):
    ck = check(names(args))
    bad = [g for g in GROUPS if ck.n[g][0] == 0 or ck.n[g][0] != ck.n[g][1]]
    print('check: %s' % ('every group equal' if not bad else 'groups with differences or nothing compared: ' + ' '.join(bad)))
    return 1 if bad else 0


def cmd_selftest(args):
    global FAULT
    ns = names(args)
    fail = []
    for g in GROUPS:
        if g in ('eow',):
            continue                                           # no restatement to make wrong: the words are copies
        FAULT = g
        ck = check(ns, quiet=True)
        n, e = ck.n[g]
        found = n != e
        print('selftest %-11s fault planted: %d of %d words differ: %s' % (g, n - e, n, 'found' if found else 'NOT FOUND'))
        if not found:
            fail.append(g)
    FAULT = None
    print('selftest: %s' % ('every planted fault found' if not fail else 'not found: ' + ' '.join(fail)))
    return 1 if fail else 0


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    c, a = sys.argv[1], sys.argv[2:]
    if c == 'scripts':
        cmd_scripts()
    elif c == 'run':
        cmd_run(a)
    elif c == 'check':
        sys.exit(cmd_check(a))
    elif c == 'selftest':
        sys.exit(cmd_selftest(a))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
