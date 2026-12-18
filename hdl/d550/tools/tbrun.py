#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The gates of hdl/d550 (hdl/d550/README.md 2): d550_bus + d550_ga + d550_card against the emulator's board model.

  tbrun.py gate1 [RUN ...]   coverage runs (fw/cov/runs.txt) through d550emu --bus-log and the testbench, event for event
  tbrun.py gate2             the 32 bench logs' lists (gabench.py benchcmp) the same way
  tbrun.py gate3             the words of a pchange run into the real reverb core (hdl/mb87126), frame for frame
  tbrun.py keys              the key reader's directed cases (README 1.4): each
                             with its expected byte, the 74HC165 model's assertions silent
  tbrun.py keys-plants       the planted fault (sample one bit early) and the model's assertions at DIV = 8 (once, when
                             the bench or its checker changes: docs/checks.md rule 3)
  tbrun.py hyper             the HyperRAM reads' waits (README 1.3): directed and random tone-RAM traffic at the D-550's
                             phases, the responder's latency at the arbiter's cases, the controller's worst case
                             (63 clocks) and 78 clocks, random 0 ... 78 clocks
  tbrun.py case NAME SECS [emulator options]   one emulator run of the firmware as a case

The reference is the board model's event log (d550emu --bus-log, hdl/d550/README.md 2.2); the testbench plays its
external accesses at their crystal cycles and compares every access (target, read byte, target address, HyperRAM
request, dirty strobe) itself; this tool compares the events the testbench writes (INT2's edges, the words presented,
the LCD bytes with E, INT2 at the P2 reads) with the model's, with the T_REL rule applied (README 2.2)."""
import datetime
import math
import glob
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
# the simulator (README 2.2, workaround 7): GHDL = ghdl (default, the mcode back end) or ghdl-gcc (the GCC back end, a
# compiled executable); each back end has its own work directory (their libraries do not mix), as the Makefile's GA_W
GHDL = os.environ.get('GHDL', 'ghdl')
W = os.path.join(ROOT, 'build', 'hdl', 'd550' + ('' if GHDL == 'ghdl' else '-' + GHDL))
EMU = os.path.join(ROOT, 'build', 'd550emu')
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import need                                             # noqa: E402  the inputs' places (docs/checks.md)
IROM = need.path('ic25')                                # the emulator runs of gate 1-3: the mask ROM and the EPROM
EPROM = need.path('eprom')
T_REL, T_E_ON, T_E_OFF = 32, 1, 7
# d550_pkg target codes
T = dict(NONE=0, EPROM=1, BOOT=2, WORK=3, LA32=4, CHORUS=5, GA=6, CARDST=7, HYPER=8, WIN=9, BDEV=10)
TNAME = {v: k for k, v in T.items()}
ACC_CLOCKS = 8      # the testbench's clocks per access at PH = 1 without a wait (README 2.2: the select strobe in clock 6)
STB_CLOCK = 6       # the clock of the access (from 0) in which the read / write select strobe is high
# the key returns come through the carrier's 74HC165, which the instrument does not have (README 1.4, docs/system.md
# 7.4.3): the lines are latched KEY_LATCH clocks behind the F93F write strobe and the byte is in the result register
# from KEY_DONE; the instrument, and so the emulator, reads the lines at the read. The expected byte of an F93F read is
# therefore made here from the key lines at the latch, not taken from the emulator's log (build_case)
KEY_LATCH = 406
KEY_DONE = 496
KEY_NEAR = (-6, 2)  # a key change this close to the latch (the '165's set-up from 4.086 us, whole clocks): counted


def jof(c):
    """the first clock of crystal cycle c"""
    return -(-1024 * c // 125)


def xcof(j):
    """the crystal time of clock j"""
    return 125 * j // 1024


def la32_off(a):
    return (a & 0x3f) | ((a >> 8) & 7) << 6


def emu_cmd(log, secs, opts, scripts=()):
    cmd = [EMU, '--irom', IROM, '--eprom', EPROM, '--seconds', str(secs), '--bus-log', log] + list(opts)
    for o, p in scripts:
        cmd += [o, p]
    return cmd


def emu_run(log, secs, opts, scripts=(), cwd=ROOT):
    cmd = emu_cmd(log, secs, opts, scripts)
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode or 'FAULT' in r.stderr:
        sys.exit('emulator failed: ' + ' '.join(cmd) + '\n' + r.stderr[-2000:])
    return r.stderr


def card_cfg(opts):
    if '--card-status' in opts or '--card-drop' in opts or '--nv-drop' in opts or '--ga-fx-resend' in opts or '--chorus-busy' in opts:
        raise SystemExit('a fault option of the firmware\'s side is not a reference of this block (README 4.1 row 14)')
    return ('--card' in opts), ('--card-protect' not in opts)


def build_case(buslog, mounted, writable, cut, stim):
    """the testbench's stimulus and the model's expected events, in one streaming pass over the bus log (a run's
    accesses are never held in memory: memcard has 14.7 million). Returns (expected dict, counts dict)"""
    kev, qev, rep, words, lcdb, int2_e, xs = [], [], [], [], [], [], []
    mev, mi = None, 0
    counts = dict(acc=0, rd=0, wr=0, ga_rd=0, hyper=0, per={})
    jfree, spilled = 0, 0
    wshift, wshifted = 0, 0                    # the F804 write's presentation frame moved by the placement (below)
    reads, qplayed, bufw = [], [], []          # F9BF reads' strobe clocks, (t, clock) of the P2 reads, buffer writes
    kplayed = [(-1, 0)]                        # (clock, key matrix state) as the testbench plays the key lines
    kres, kpend, kscan = 0xff, None, 0xff      # the result register, (strobe clock, scan byte) of a read not yet
    kcnt = dict(rd=0, diff=0, near=0, early=0) # complete, the last scan byte written; counts of the F93F reads

    def kbyte(scan, bm):
        """the return lines with the scan byte on S0 - S4 and the key matrix state bm (a pressed key reads 0)"""
        v = 0
        for sc in range(5):
            if not scan >> sc & 1:
                v |= bm >> (8 * sc) & 0xff
        return 0xff ^ v

    def kat(j):
        """the key matrix state at clock j, and whether a change lies near it"""
        bm = 0
        for jj, b in kplayed:
            if jj > j:
                break
            bm = b
        return bm, any(KEY_NEAR[0] <= jj - j <= KEY_NEAR[1] for jj, _ in kplayed)

    def ktake(jnow):
        """a read that is complete at clock jnow loads the result register"""
        nonlocal kres, kpend
        if kpend is not None and kpend[0] + KEY_DONE <= jnow:
            bm, nr = kat(kpend[0] + KEY_LATCH)
            kres = kbyte(kpend[1], bm)
            kcnt['near'] += nr
            kpend = None
    last_t = 0
    fo = open(stim, 'w')
    fo.write('C %d %d\n' % (int(mounted), int(writable)))

    def put(t, txt):
        """a stimulus line, and the clock the testbench plays it at (an access takes ACC_CLOCKS; README 2.2)"""
        nonlocal jfree, spilled
        fo.write(txt + '\n')
        j = max(jof(t), jfree)
        if txt[0] == 'A':
            jfree = j + ACC_CLOCKS
            if xcof(j + STB_CLOCK) != t:
                spilled += 1
        return j

    def keys_until(t):
        nonlocal mi
        while mi < len(mev) and mev[mi][0] <= t:
            kplayed.append((put(mev[mi][0], 'M %d %016X' % mev[mi]), mev[mi][1]))
            mi += 1

    with open(buslog) as fi:                   # the key lines: at the log's head, behind the first P line
        for line in fi:
            if line[0] == 'K':
                f = line.split()
                kev.append((int(f[1]), int(f[2]), int(f[3]), int(f[4])))
            elif line[0] != 'P':
                break
    with open(buslog) as fi:
        for line in fi:
            f = line.split()
            k = f[0]
            if k == 'K':
                continue
            if mev is None:
                # key matrix states (bit 8 * scan + return) from the key lines at the log's head; a key on scan 5-7
                # is refused by the testbench
                mev = []
                for t in sorted({x for k_ in kev for x in (k_[0], k_[1])}):
                    if t > cut:
                        break
                    bm = 0
                    for on, off, sc, rt in kev:
                        if on <= t < off:
                            bm |= 1 << (8 * sc + rt)
                    mev.append((t, bm))
            t = int(f[1])
            if t > cut:
                continue
            if k in 'PAS':
                # the CPU's lines come in execution order; at one time the key state first
                if t < last_t:
                    raise SystemExit(f'{buslog}: the CPU\'s lines are not in time order at {t}')
                last_t = t
                keys_until(t)
            if k == 'A':
                wr, a, v, kk, off = f[2] == 'W', int(f[3], 16), int(f[4], 16), f[5], int(f[6], 16)
                hy, dirty, aux = 0, 0, 0
                if kk == 'E':
                    if a < 0x2000:
                        tg, aux = T['HYPER'], 0x110000 + a
                        hy = 0 if wr else 1
                    else:
                        tg, aux = T['EPROM'], off
                elif kk == 'T':
                    tg, aux, hy, dirty = T['HYPER'], 0x100000 + off, 1, (1 if wr else 0)
                elif kk == 'C':
                    if mounted:
                        tg, aux = T['HYPER'], 0x108000 + off
                        hy = 1 if (not wr or writable) else 0
                        dirty = 2 if (wr and writable) else 0
                    else:
                        tg = T['NONE']
                elif kk == 'S':
                    tg = T['CARDST']
                elif kk == 'W':
                    tg, aux = T['WORK'], off
                elif kk == 'L':
                    tg, aux = T['LA32'], la32_off(a)
                elif kk == 'H':
                    tg, aux = T['CHORUS'], a & 7
                elif kk == 'G':
                    tg, aux = T['GA'], a & 0x1ff
                else:
                    tg = T['NONE']
                if a == 0xf93f:
                    js = max(jof(t), jfree) + STB_CLOCK         # this access's strobe clock (as put places it)
                    ktake(js)
                    if wr:
                        kpend, kscan = (js, v), v               # a read still running is not taken (README 1.4, case 1)
                    else:
                        # the emulator's byte is the lines at the read: the formula is checked against it on every
                        # read before the latch's byte replaces it
                        if kbyte(kscan, kat(js)[0]) != v:
                            raise SystemExit(f'{buslog}: F93F read at {t}: the log has {v:02X}, the key lines at the '
                                             f'read with scan {kscan:02X} give {kbyte(kscan, kat(js)[0]):02X}')
                        kcnt['rd'] += 1
                        kcnt['early'] += kpend is not None      # read before the byte is complete: the last byte taken
                        kcnt['diff'] += kres != v
                        v = kres
                j = put(t, 'A %d %s %04X %02X %X %06X %d %d' % (t, 'W' if wr else 'R', a, v, tg, aux, hy, dirty))
                counts['acc'] += 1
                if wr and a == 0xf804:
                    # the word is presented in step 7F of the frame its strobe falls in (d550_ga: hold_v from the clock
                    # behind the strobe, rv_wr in step 7F's clocks 3048 - 3070 of a frame); the model presents it in
                    # the frame of its crystal cycle t. A strobe the placement puts behind clock 3069 of t's frame
                    # (the write in t's last crystal cycles, or pushed by the accesses in front) presents it a frame
                    # later: mirrored here as every other time of the placement (README 2.2, workaround 2)
                    def pres(js):
                        return js // 3072 + (1 if js % 3072 > 3069 else 0)
                    wshift = pres(j + STB_CLOCK) - t // 375
                counts['wr' if wr else 'rd'] += 1
                counts['per'][TNAME[tg]] = counts['per'].get(TNAME[tg], 0) + 1
                counts['hyper'] += hy
                if tg == T['GA'] and not wr:
                    counts['ga_rd'] += 1
                    if a in (0xf9bf, 0xf97f):
                        reads.append(j + STB_CLOCK)
                if wr and 0xf840 <= a <= 0xf87e:
                    bufw.append(t)
            elif k == 'P':
                put(t, 'P %d %02X %02X' % (t, int(f[2], 16), int(f[3], 16)))
            elif k == 'S':
                qev.append((t, int(f[2], 16)))
                qplayed.append((t, put(t, 'Q %d' % t)))
            elif k == 'R':
                rep.append((t, 'r', int(f[2])))
            elif k == 'D':
                rep.append((t, 'l', 0))
            elif k == 'F':
                words.append((int(f[2]) + wshift, int(f[3], 16), int(f[4], 16), int(f[5], 16), t))
                wshifted += wshift != 0
                wshift = 0
            elif k == 'B':
                lcdb.append((t, int(f[3]), int(f[4], 16)))
            elif k == 'I':
                int2_e.append((t, int(f[2])))
            elif k == 'X':
                xs.append((t, int(f[2])))
    if mev is not None:
        keys_until(cut)
    fo.write('Z %d\n' % cut)
    fo.close()
    # INT2 as the block makes it: reports at their crystal cycles, reads at their strobes, the T_REL release
    ev = sorted([(jof(t), 0, kind) for t, kind, _ in rep] + [(j, 1, 'read') for j in reads])

    def wave(trel):
        """INT2's edges as (crystal time, level, clock from which it is visible). Reports are visible from the first
        clock of their crystal cycle, a read's change from the clock after its strobe; every read holds INT2 high
        until the T_REL-th xtal_ce behind the strobe (d550_ga's rel_cnt, README 1.2 "INT2's release"), also for a
        report left by it or set meanwhile, which falls at the release's end; trel = 0: the model's instant re-edge
        (the emulator's bus log: the reports' level)"""
        ipr = ipl = False
        rel_end = None
        out, level, i = [], 1, 0
        while i < len(ev) or rel_end is not None:
            if rel_end is not None and (i >= len(ev) or rel_end <= ev[i][0]):
                vis, rel_end = rel_end, None
            else:
                j, pri, kind = ev[i]
                i += 1
                if kind == 'r':
                    ipr, vis = True, j
                elif kind == 'l':
                    ipl, vis = True, j
                else:
                    if ipr:
                        ipr = False
                    elif ipl:
                        ipl = False
                    vis = j + 1
                    if trel:
                        rel_end = jof(xcof(j + 1) + trel)
                    elif (ipr or ipl) and level == 0:
                        out.append((xcof(vis), 1, vis))
                        level = 1
            nl = 0 if (ipr or ipl) and rel_end is None else 1
            if nl != level:
                out.append((xcof(vis), nl, vis))
                level = nl
        return out

    exp = {}
    wv = wave(T_REL)
    exp['int2'] = [(t, v) for t, v, j in wv]
    # the model's own INT2 (the instant re-edge) from the same events must be the emulator's I lines
    model = [(t, v) for t, v, j in wave(0)]
    exp['int2_model_ok'] = model == int2_e
    exp['int2_model'] = (len(model), len(int2_e))
    exp['words'] = [(fr, st, w1, w2) for fr, st, w1, w2, t in words]
    exp['lcd'] = [(t + T_E_ON, rs, b) for t, rs, b in lcdb]
    exp['lcd_off'] = [t + T_E_OFF for t, rs, b in lcdb]
    # INT2 at the P2 reads: the level the block shows at the sampling clock
    ip = []
    k = 0
    lv = 1
    for t, j in qplayed:                      # both in time order
        while k < len(wv) and wv[k][2] <= j:
            lv = wv[k][1]
            k += 1
        ip.append((t, lv))
    exp['q'] = ip
    exp['q_model'] = [(t, (v >> 2) & 1) for t, v in qev]
    # the two cases the brief requires to occur: a read that leaves a report pending (the model's re-edge), and a
    # buffer write inside a send (from its start, byte 0's time - 276, to its report)
    reads_left = sum(1 for i, (t, v) in enumerate(int2_e) if v == 1 and i + 1 < len(int2_e) and int2_e[i + 1] == (t, 0))
    ends = sorted(t for t, kind, _ in rep if kind == 'l')
    spans = list(zip([t - 276 for t, rs, b in lcdb if rs == 0], ends))
    during = 0
    for t in bufw:
        if True:
            for s0, e in spans:
                if s0 < t < e:
                    during += 1
                    break
    counts.update(keys=kcnt, spilled=spilled, words_moved=wshifted, two_pending=reads_left, buf_during_send=during, reports=len(rep),
                  words_taken=len(words), answers=len(xs), lcd_bytes=len(lcdb), sends=len(ends), p2=len(qev),
                  int2_model=len(int2_e))
    return exp, counts


TB = os.environ.get('D550_TB', 'tb_d550_log')
TBW = os.environ.get('D550_TBW', W)


def run_tb(stim, outf, skip=True, fault=0, extra=()):
    cmd = [GHDL, '-r', '--std=08', '--workdir=.', TB, f'-gSTIM={stim}', f'-gOUTF={outf}',
           f'-gSKIP={"true" if skip else "false"}', f'-gFAULT={fault}'] + list(extra)
    r = subprocess.run(cmd, cwd=TBW, capture_output=True, text=True)
    return r.stdout + r.stderr


def compare(exp, outf):
    got = dict(int2=[], words=[], lcd=[], lcd_off=[], q=[], S=[], T=None)
    for line in open(outf):
        f = line.split()
        if not f:
            continue
        if f[0] == 'I':
            got['int2'].append((int(f[1]), int(f[2])))
        elif f[0] == 'W':
            t = int(f[1])
            got['words'].append((t // 375, int(f[2], 16), int(f[3], 16), int(f[4], 16)))
        elif f[0] == 'E':
            got['lcd'].append((int(f[1]), int(f[2]), int(f[3], 16)))
        elif f[0] == 'F':
            got['lcd_off'].append(int(f[1]))
        elif f[0] == 'Q':
            got['q'].append((int(f[1]), int(f[2])))
        elif f[0] == 'S':
            got['S'].append(f[1:])
        elif f[0] == 'T':
            got['T'] = [int(x) for x in f[1:]]
    res = {}
    for kind in ('int2', 'words', 'lcd', 'lcd_off', 'q'):
        e, g = exp[kind], got[kind]
        first = next((i for i in range(min(len(e), len(g))) if e[i] != g[i]), None)
        if first is None and len(e) != len(g):
            first = min(len(e), len(g))
        res[kind] = (len(e), len(g), first, e[first] if first is not None and first < len(e) else None,
                     g[first] if first is not None and first < len(g) else None)
    tb_err = None
    for s in got['S']:
        if s[0] == 'errors':
            tb_err = int(s[1])
    return res, got, tb_err


def case(name, buslog, mounted, writable, cut, skip=True, fault=0, quiet=False, extra=(), rv=None):
    with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, 'build')) as td:
        stim, outf = os.path.join(td, 'stim.txt'), os.path.join(td, 'out.txt')
        exp, cnt = build_case(buslog, mounted, writable, cut, stim)
        log = run_tb(stim, outf, skip, fault, extra)
        res, got, tb_err = compare(exp, outf)
        if os.environ.get('D550_KEEP'):             # (the testbench's own output kept: two back ends compared line by line)
            import shutil
            os.makedirs(os.environ['D550_KEEP'], exist_ok=True)
            shutil.copy(outf, os.path.join(os.environ['D550_KEEP'], f'{name}.out'))
        if rv is not None:
            rv.extend(l.split() for l in open(outf + '.rv'))
    ok = tb_err == 0 and all(r[2] is None for r in res.values()) and exp['int2_model_ok']
    cnt['q_diff'] = sum(1 for (t, v), (t2, v2) in zip(exp['q'], exp['q_model']) if v != v2)
    if not quiet:
        per = ' '.join(f'{k} {v}' for k, v in sorted(cnt['per'].items()))
        print(f'{"PASS" if ok else "FAIL"} {name}: to crystal cycle {cut} ({cut / 12e6:.2f} s)')
        print(f'  accesses {cnt["acc"]} (reads {cnt["rd"]}, writes {cnt["wr"]}; {per}); gate array reads {cnt["ga_rd"]}, '
              f'HyperRAM requests {cnt["hyper"]}; testbench errors {tb_err}; accesses whose strobe left their crystal cycle {cnt["spilled"]}; words whose frame the placement moved {cnt["words_moved"]}')
        print(f'  INT2 edges {res["int2"][0]} / {res["int2"][1]} (model, T_REL rule / VHDL), the model\'s own {exp["int2_model"][1]} '
              f'reproduced by the rule with T_REL = 0: {exp["int2_model_ok"]}; reports {cnt["reports"]}, answers armed {cnt["answers"]}')
        print(f'  words presented {res["words"][0]} / {res["words"][1]} (frame, step, words); LCD bytes {res["lcd"][0]} / {res["lcd"][1]} '
              f'(E rise, RS, byte) in {cnt["sends"]} sends, E falls {res["lcd_off"][0]} / {res["lcd_off"][1]}; '
              f'INT2 at P2 reads {res["q"][0]} / {res["q"][1]}')
        print(f'  two reports pending at a read (T_REL release): {cnt["two_pending"]}; LCD buffer writes during a send: {cnt["buf_during_send"]}')
        kc = cnt['keys']
        print(f'  F93F reads {kc["rd"]}: the byte of the lines at the latch ({KEY_LATCH} clocks behind the write strobe) differs '
              f'from the emulator\'s (the lines at the read) in {kc["diff"]}; read before the byte is complete: {kc["early"]}; '
              f'a key change near the latch: {kc["near"]}')
        q_diff = sum(1 for (t, v), (t2, v2) in zip(exp['q'], exp['q_model']) if v != v2)
        print(f'  P2 reads where the block\'s INT2 (T_REL) differs from the model\'s instant edge: {q_diff}')
        for k, r in res.items():
            if r[2] is not None:
                print(f'  {k}: first difference at #{r[2]}: model {r[3]}, VHDL {r[4]}')
        if tb_err:
            print('\n'.join('  ' + l for l in log.splitlines() if 'error' in l)[:3000])
        for s in got['S']:
            if s[0] == 'hc165_violations':
                print(f'  74HC165 model: {s[1]} timing assertions fired')
            if s[0] == 'clocks':
                print(f'  testbench: {s[1]} clocks, {s[3]} crystal cycles skipped while idle')
    return ok, res, cnt, tb_err


# ---- the coverage runs ------------------------------------------------------------------------------------------------
def cov_run(name):
    for l in open(os.path.join(ROOT, 'fw', 'cov', 'runs.txt')):
        f = l.split('#')[0].split()
        if f and f[0] == name:
            opts = f[2:]
            scripts = []
            for ext, o in (('.txt', '--midi-in'), ('.keys', '--keys')):
                p = os.path.join(ROOT, 'fw', 'cov', name + ext)
                if os.path.exists(p):
                    scripts.append((o, p))
            return float(f[1]), opts, scripts
    raise SystemExit(f'{name}: not in fw/cov/runs.txt')


def need_cov_inputs(names):
    """the coverage runs' MIDI files and images in build/fw-cov (fwcov.py writes them; run it if they are missing)"""
    missing = [n for n in names if any(x.startswith('build/fw-cov/') and not os.path.exists(os.path.join(ROOT, x))
                                       for x in cov_run(n)[1])]
    if not os.path.exists(os.path.join(ROOT, 'build', 'fw-cov', 'p0.syx')) or missing:
        subprocess.run([sys.executable, os.path.join(ROOT, 'model', 'tools', 'fwcov.py'), 'run'] + (missing or [names[0]]),
                       cwd=ROOT, check=True, capture_output=True)


# gate 1: the runs and how far each is played (seconds; the long runs cut: panel to 60 s,
# with its keys on the scan lines 5-7 from 32 s, which the emulator no longer places: README 1.4 item 3)
GATE1 = [('boot', None), ('pchange', None), ('memcard', None), ('panel', 60.0), ('play', 20.0)]


RSS_MAX_MB = 1536      # the shared machine: no process of a gate-1 run above 1.5 GB resident


def peak_mb():
    """(self, children) peak resident set in MB (ru_maxrss is in kB on Linux; children = the largest waited-for one)"""
    import resource
    return (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
            resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024)


def gate1_one(name):
    """one gate-1 run (a process of its own, so that its peak RSS is its own)"""
    cut_s = dict(GATE1)[name]
    secs, opts, scripts = cov_run(name)
    mounted, writable = card_cfg(opts)
    run_s = cut_s or secs
    with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, 'build')) as td:
        log = os.path.join(td, 'bus.txt')
        emu_run(log, run_s, opts, scripts)
        ok, res, cnt, err = case(name, log, mounted, writable, int(run_s * 12e6) - 1)
    ps, pc = peak_mb()
    print(f'  peak RSS: self (tbrun.py) {ps:.0f} MB, children (d550emu, GHDL) {pc:.0f} MB', flush=True)
    return 0 if ok else 1


def gate1(names=None):
    todo = [(n, c) for n, c in GATE1 if not names or n in names]
    need_cov_inputs([n for n, c in todo])
    bad = 0
    for name, cut_s in todo:
        sys.stdout.flush()
        out_txt = os.path.join(W, f'gate1-{name}.txt')
        with open(out_txt, 'w') as fo:
            p = subprocess.Popen([sys.executable, os.path.abspath(__file__), 'gate1-one', name], cwd=ROOT,
                                 stdout=fo, stderr=subprocess.STDOUT)
            _, status, ru = os.wait4(p.pid, 0)
        sys.stdout.write(open(out_txt).read())
        rss = ru.ru_maxrss / 1024
        code = os.waitstatus_to_exitcode(status)
        over = rss > RSS_MAX_MB
        line = (f'  {name}: exit {code}, largest process of the run {rss:.0f} MB resident (bound {RSS_MAX_MB} MB)'
                + (': OVER THE BOUND' if over else ''))
        print(line, flush=True)
        bad += code != 0 or over
    verdict = 'gate 1: ' + ('pass' if not bad else f'{bad} FAILED')
    print(verdict)
    return 1 if bad else 0


def gate2():
    sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
    import cpuroot
    sys.path.insert(0, cpuroot.cpu('fw', 'remon'))
    import argparse
    import json
    import gabench
    import remon
    if not os.path.isdir(gabench.BENCH):
        print(f'{gabench.BENCH}: not here (an input outside the public tree): gate 2 not run')
        return 1
    bad = n = 0
    tot = dict(acc=0, ga_rd=0, int2=0, q=0, lcd=0, words=0)
    pre = [remon.q_read(0xf9bf, 1), remon.q_read(0xf9bf, 1)]
    a = argparse.Namespace(ga=[], ta=150, tl=40, partial=16, after=False)
    for root, dirs, files in sorted(os.walk(gabench.BENCH)):
        for fn in sorted(files):
            if not fn.endswith('.json') or fn.startswith('G5.wav') or fn.endswith('.wav.json'):
                continue
            d = json.load(open(os.path.join(root, fn)))
            if 'text' not in d:
                continue
            name = d['test']
            b = argparse.Namespace(**vars(a))
            b.ta, b.tl, b.after = d['ta'], d['tl'], False
            q = gabench.TESTS[name][1](b)
            if q.text != d['text']:
                b.after = True
                q = gabench.TESTS[name][1](b)
            rel = os.path.relpath(os.path.join(root, fn), gabench.BENCH)
            n += 1
            with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, 'build')) as td:
                log = os.path.join(td, 'bus.txt')
                gabench.emu(q, pre=pre, extra=['--bus-log', log])
                cut = max(int(x.split()[1]) for x in open(log) if x[0] in 'ASIRDB') + 2 * 375
                ok, res, cnt, err = case(rel, log, False, True, cut, quiet=True)
            for k_ in ('two_pending', 'buf_during_send', 'q_diff'):
                tot[k_] = tot.get(k_, 0) + cnt[k_]
            tot['acc'] += cnt['acc']; tot['ga_rd'] += cnt['ga_rd']; tot['int2'] += res['int2'][1]
            tot['q'] += res['q'][1]; tot['lcd'] += res['lcd'][1]; tot['words'] += res['words'][1]
            diffs = [f'{k}: #{r[2]} model {r[3]} VHDL {r[4]}' for k, r in res.items() if r[2] is not None]
            print(f'{"ok  " if ok else "FAIL"} {rel:22} accesses {cnt["acc"]:5d}, F9BF/F93F reads {cnt["ga_rd"]:4d}, '
                  f'INT2 edges {res["int2"][1]:3d}, P2 reads {res["q"][1]:5d}, LCD bytes {res["lcd"][1]:3d}, words {res["words"][1]:3d}, '
                  f'two pending {cnt["two_pending"]}, buffer writes in a send {cnt["buf_during_send"]}, P2 reads changed by T_REL {cnt["q_diff"]}'
                  + ('' if ok else f'; testbench errors {err}; ' + '; '.join(diffs)))
            bad += not ok
    print(f'gate 2: {n - bad} / {n} bench logs\' lists: VHDL = model ({tot["acc"]} accesses, {tot["ga_rd"]} gate array reads, '
          f'{tot["int2"]} INT2 edges, {tot["q"]} P2 reads, {tot["lcd"]} LCD bytes, {tot["words"]} words; reads with two reports pending {tot["two_pending"]}, LCD buffer writes during a send {tot["buf_during_send"]}, P2 reads that T_REL changes against the model {tot["q_diff"]})')
    return 1 if bad else 0


G3_WORDS = 48           # gate 3: the patch load's first words compared (a short run: about 3000 frames with the core)
CHORD = '90 3C 7F 90 40 7F 90 43 7F 90 48 7F'


def gate3_inputs(td):
    """gate 3's emulator run in the directory td: (command, bus log, reverb script); nothing run yet"""
    syx = {}
    for n in (0, 12):
        syx[n] = os.path.join(td, f'p{n}.syx')
        subprocess.run([sys.executable, os.path.join(ROOT, 'model', 'tools', 'd50syx.py'), 'temp',
                        os.path.join(ROOT, 'assets', 'sysex', 'PN-D50-00.syx'), str(n), '-o', syx[n]],
                       check=True, capture_output=True)
    midi = os.path.join(td, 'midi.txt')
    open(midi, 'w').write(f'2.0 @{syx[0]} 50\n2.9 {CHORD}\n3.3 @{syx[12]} 50\n')
    log, script = os.path.join(td, 'bus.txt'), os.path.join(td, 'script.txt')
    cmd = [EMU, '--irom', IROM, '--eprom', EPROM, '--seconds', '4.0', '--midi-in', midi,
           '--an', '1=0x99', '--an', '2=0x99',          # the D-550's A/D inputs (docs/system.md 3.4, 9.1)
           '--wav', os.path.join(td, 'w.wav'), '--bus-log', log]
    return cmd, log, script


def gate3_emu(td):
    """gate 3's emulator run"""
    cmd, log, script = gate3_inputs(td)
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=dict(os.environ, REVERB_SCRIPT=script))
    if r.returncode:
        sys.exit('emulator failed\n' + r.stderr[-2000:])
    return cmd, log, script


def gate3():
    """the reverb core on d550_ga's word port: PN-D50-00 patch 0 at 2.0 s, a chord, patch 12 at 3.3 s (the reverb
    block's gate 2, hdl/mb87126/tools/tbrun.py): the words before the window go into the core's memory while it is held
    in reset; from frame K0 it runs, and every coefficient / address word it reads at a step must be the emulator's
    for that step in that frame, with the frame offset of docs/system.md 7.3.4 (a word the emulator's reverb takes in
    its frame f is read by the core from frame f + 1)"""
    with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, 'build')) as td:
        cmd, log, script = gate3_emu(td)
        words = [(int(f[2]), int(f[3], 16), int(f[4], 16), int(f[5], 16)) for f in (l.split() for l in open(log)) if f[0] == 'F']
        # the reverb's own record of what it took and when (REVERB_SCRIPT: 'p' words between 'f' frames) = the F lines
        sw, fr = [], 0
        for l in open(script):
            if l[0] == 'f':
                fr += 1
            else:
                f = l.split()
                sw.append((fr, int(f[1], 16), int(f[2], 16), int(f[3], 16)))
        same = sw == words
        late = [w for w in words if w[0] >= 3.3 * 32000]
        k0 = late[0][0] - 3
        last = late[min(G3_WORDS, len(late)) - 1][0] + 1           # the core reads the last compared word in this frame
        kend = last + 2
        cut = kend * 375
        print(f'gate 3: {len(words)} words taken by the emulator\'s reverb, its REVERB_SCRIPT the same words in the same frames: {same}')
        rvl = []
        ok, res, cnt, err = case('patch 12 load', log, False, True, cut, extra=['-gRV=true', f'-gRV_K0={k0}'], rv=rvl)
    # expected: the table at frame k0, then each change in the frame after the emulator's
    cur = [0] * 128
    for f_, st, w1, w2 in words:
        if f_ + 1 <= k0:
            cur[st] = (w1 << 14) | w2
    exp = [(k0, s, cur[s]) for s in range(128)]
    nchg = 0
    for f_, st, w1, w2 in words:
        if k0 < f_ + 1 < kend:
            v = (w1 << 14) | w2
            if v != cur[st]:
                cur[st] = v
                exp.append((f_ + 1, st, v))
                nchg += 1
    got = [(int(f[1]), int(f[2], 16), int(f[3], 16)) for f in rvl if int(f[1]) < kend]
    first = next((i for i in range(min(len(exp), len(got))) if exp[i] != got[i]), None)
    if first is None and len(exp) != len(got):
        first = min(len(exp), len(got))
    nwin = sum(1 for w in words if k0 < w[0] + 1 < kend)
    g3 = first is None and same
    line = (f'  frames {k0} .. {kend - 1} with the core running ({kend - k0} frames, {(kend - k0) * 128} steps): {nwin} words in the window, '
            f'{nchg} of them change their step; the table at frame {k0} (128 words) and every change: {len(got)} / {len(exp)} '
            + ('equal' if first is None else f'first difference #{first}: model {exp[first] if first < len(exp) else None}, '
                                              f'VHDL {got[first] if first < len(got) else None}'))
    print(line)
    own = (f'  the block\'s own events: words {res["words"][0]} / {res["words"][1]}, INT2 edges {res["int2"][0]} / {res["int2"][1]}, '
           f'LCD bytes {res["lcd"][0]} / {res["lcd"][1]}, P2 reads {res["q"][0]} / {res["q"][1]}, testbench errors {err}')
    print(own)
    verdict = 'gate 3: ' + ('pass' if g3 and ok else 'FAIL') + f' (the block\'s own events in the same run: {"pass" if ok else "FAIL"})'
    print(verdict)
    return 0 if g3 and ok else 1


# ---- the key reader's directed cases (README 1.4, item 2) -------------------------------------------------------------
def kbit(*places):
    """the testbench's key bitmap: bit 8 * scan + return of each place pressed"""
    return sum(1 << (8 * sc + rt) for sc, rt in places)


def kw(t, v):
    return f'A {t} W F93F {v:02X} 6 00013F 0 0'


def kr(t, v):
    return f'A {t} R F93F {v:02X} 6 00013F 0 0'


def km(t, *places):
    return f'M {t} {kbit(*places):016X}'


# each case: (name, stimulus lines in crystal cycles, what it shows). A read follows its write by 76 crystal cycles as in
# the emulator's fast mode; the expected byte is the read line's (a pressed key reads 0)
KEY_CASES = [
    ('reset: a read with no write before', [kr(100, 0xFF)], 'the result register after reset: FFH'),
    ('one read, and a read with no write before it', [km(200, (0, 3)), kw(1000, 0xFE), kr(1076, 0xF7), kr(2000, 0xF7)],
     'S0 with R3 down: F7H; read again without a write: the last byte, F7H'),
    ('a write during a running read (restart)',
     [km(200, (0, 3)), kw(1000, 0xFE), kr(1076, 0xF7), km(2000, (0, 1), (1, 5)), kw(3000, 0xFD), kw(3052, 0xFE),
      kr(3064, 0xF7), kr(3128, 0xFD)],
     'FD (S1) written, FE (S0) 52 crystal cycles (4.33 us) later, inside the first read\'s shift: a read 5.33 us behind '
     'the first write still gives the old F7H (the first read\'s byte, DFH, is not taken), the read behind the second '
     'write FDH (S0, R1)'),
    ('two writes closer than one read', [km(200, (0, 1), (1, 5)), kw(1000, 0xFE), kw(1020, 0xFD), kr(1096, 0xDF)],
     'FE then FD 20 crystal cycles (1.67 us) later, inside the settling wait: the byte is the second line\'s, DFH (S1, R5)'),
    ('the lines change 3 us after the write', [kw(1000, 0xFE), km(1036, (0, 2)), kr(1076, 0xFB)],
     'S0 R2 goes down 36 crystal cycles (3.0 us) behind the write, before the load at 4.13 us: read, FBH'),
    ('the lines change 5 us after the write',
     [kw(1000, 0xFE), km(1060, (0, 4)), kr(1076, 0xFF), kw(2000, 0xFE), kr(2076, 0xEF)],
     'S0 R4 goes down 60 crystal cycles (5.0 us) behind the write, after the load: not read, FFH; the next write reads '
     'it, EFH'),
]


def key_case(lines, fault=0, tpd=None, extra=()):
    """one directed case through the testbench: (testbench errors, 74HC165 violations, error lines)"""
    with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, 'build')) as td:
        stim, outf = os.path.join(td, 'stim.txt'), os.path.join(td, 'out.txt')
        last = max(int(l.split()[1]) for l in lines)
        open(stim, 'w').write('C 0 1\n' + '\n'.join(lines) + f'\nZ {last + 200}\n')
        extra = list(extra) + ([f'-gHC_TPD={tpd}'] if tpd else [])
        log = run_tb(stim, outf, True, fault, extra)
        err = viol = None
        for l in open(outf):
            f = l.split()
            if f[:2] == ['S', 'errors']:
                err = int(f[2])
            if f[:2] == ['S', 'hc165_violations']:
                viol = int(f[2])
    return err, viol, [l for l in log.splitlines() if 'error' in l]


def keys():
    bad = 0
    for tpd, label in ((None, 't_pd 88 ns, 25 degC'), (111, 't_pd 111 ns, 85 degC')):
        for name, lines, what in KEY_CASES:
            err, viol, errl = key_case(lines, tpd=tpd)
            ok = err == 0 and viol == 0
            bad += not ok
            exp = ', '.join(l.split()[4] + 'H' for l in lines if l.startswith('A') and l.split()[2] == 'R')
            if ok:
                print(f'ok   [{label}] {name}: reads {exp} as expected')
                if tpd is None:
                    print(f'       {what}')
            else:
                print(f'FAIL [{label}] {name}: testbench errors {err}, 74HC165 violations {viol}\n  ' + '\n  '.join(errl[:6]))
    n = 2 * len(KEY_CASES)
    print(f'gate 2 (keys): {n - bad} / {n} directed cases pass (each read its expected byte); the 74HC165 model\'s '
          f'assertions fired in none' if not bad else f'gate 2 (keys): {bad} of {n} FAILED')
    return 1 if bad else 0


def keys_plants():
    """the planted fault and the 74HC165 model's own test (make check-hdl-ga-keys-plants: once, when the bench, the model
    or the checker changes; docs/checks.md rule 3)"""
    bad = 0
    # gate 3's planted fault: every sample one bit early (d550_keys SMP_SLOT = 0) must fail
    caught = 0
    for name, lines, what in KEY_CASES[1:]:
        err, viol, errl = key_case(lines, fault=3)
        v = fault_verdict(err, [ln for ln in errl if '(report error)' in ln], 'read F93F = ')   # (gate 4's rule)
        caught += v == 'caught'
        print(f'{"ok  " if v == "caught" else "FAIL"} fault 3 (the sample one bit early) in "{name}": {v}: testbench '
              f'errors {err}' + (f', first: {errl[0].split("error):")[-1].strip()}' if errl else ''))
    print(f'gate 3 (keys): the planted fault fails {caught} / {len(KEY_CASES) - 1} cases with a key'
          + ('' if caught == len(KEY_CASES) - 1 else ': NOT CAUGHT everywhere'))
    bad += caught != len(KEY_CASES) - 1
    # the model's own test: a shift clock of 12.288 MHz (DIV = 8: CLK high 41 ns < t_w 47 ns, QH sampled 81 ns behind its
    # CLK edge) must make its assertions fire
    err, viol, errl = key_case(KEY_CASES[1][1], extra=['-gKDIV=8'])
    print(f'{"ok  " if viol else "FAIL"} the 74HC165 model with the reader at DIV = 8: {viol} assertions fired, testbench errors {err}')
    bad += not viol
    return 1 if bad else 0


def fault_verdict(tb_err, errl, expect):
    """'caught' only if the test bench wrote its summary (S errors N, N > 0: it ran to its end) and its first error line
    holds the expected text; 'MISSED' when it found nothing; else 'inconclusive'"""
    if tb_err is None:
        return 'inconclusive: no test bench summary (a crash or a cut run)'
    if tb_err == 0:
        return 'MISSED'
    if errl and expect in errl[0]:
        return 'caught'
    return f'inconclusive: the first error is not the expected one ({errl[0].split("error): ")[-1] if errl else "none"})'


# ---- the HyperRAM reads' waits (README 1.3; hdl/upd78312/README.md 4.5) -------------------------------------------------
def a_k(k, rnd):
    """hdl/upd78312/README.md 4.5: the edges from the request (R) to the last edge that may take the byte (D_k - 1) with k waits at the
    D-550's fXX / 2, m = 0, at the fewest (floor) or the most (ceil) clocks 4 + 2k phases can take"""
    x = 8.192 * (4 + 2 * k)
    return (math.ceil(x - 1e-9) if rnd else math.floor(x + 1e-9)) - 2


def hy_stim(stim, seed, nrand):
    """a directed stimulus: tone-RAM reads and writes (bank 0) alone and back to back (two writes and a read of the
    same byte; a read, a write, a read), a reverb word and the two F9BF reads behind its answer, also back to back with
    tone-RAM reads; then nrand random accesses. Returns the number of reads, writes, F9BF reads. The expected read bytes
    come from the responder's rule (HY_MEM: byte A = (7 A + 3) mod 256, writes in order)."""
    import random
    rng = random.Random(seed)
    mem = {}
    out = ['C 0 1']
    cnt = dict(rd=0, wr=0, ga=0)

    def hya(a):
        return 0x100000 + (a & 0x3fff)

    def rd(t, a):
        ix = hya(a) & 0x1ffff
        v = mem.get(ix, (7 * ix + 3) & 0xff)
        out.append('A %d R %04X %02X 8 %06X 1 0' % (t, a, v, hya(a)))
        cnt['rd'] += 1

    def wr(t, a, v):
        mem[hya(a) & 0x1ffff] = v
        out.append('A %d W %04X %02X 8 %06X 1 1' % (t, a, v, hya(a)))
        cnt['wr'] += 1

    def ga(t, w, a, v):
        out.append('A %d %s %04X %02X 6 %06X 0 0' % (t, 'W' if w else 'R', a, v, a & 0x1ff))
        cnt['ga'] += 0 if w else 1

    t = 2000
    for i in range(24):                                   # reads alone
        rd(t, 0x8000 + 37 * i)
        t += 40
    for i in range(8):                                    # two writes and a read of the byte, back to back
        a = 0x9000 + 3 * i
        wr(t, a, 0x10 + i)
        wr(t, a, 0xa0 + i)
        rd(t, a)
        t += 60
    for i in range(8):                                    # a read, a write of the byte, a read
        a = 0xa000 + 5 * i
        rd(t, a)
        wr(t, a, 0x55 ^ i)
        rd(t, a)
        t += 60
    # a reverb word (odd parity: taken), its answer (02H) read through F9BF back to back with tone-RAM reads, then 00H
    for a, v in ((0xf800, 0), (0xf801, 1), (0xf802, 0), (0xf803, 0), (0xf804, 0)):
        ga(t, True, a, v)
    t += 1200
    rd(t, 0xb000)
    ga(t, False, 0xf9bf, 0x02)
    rd(t, 0xb001)
    ga(t, False, 0xf9bf, 0x00)
    t += 60
    for i in range(nrand):
        a = 0x8000 + rng.randrange(0x4000)
        if rng.random() < 0.35:
            wr(t, a, rng.randrange(256))
        else:
            rd(t, a)
        t += rng.choice((0, 0, 20, 40))                   # 0: behind the access before (one instruction's accesses)
    out.append('Z %d' % (t + 2000))
    open(stim, 'w').write('\n'.join(out) + '\n')
    return cnt


def hyper():
    """the HyperRAM reads' waits: the stimulus of hy_stim at the D-550's phases (PH = 0) with the responder's latency
    fixed at the arbiter's cases (hdl/upd78312/README.md 4.5: 142, 284, 426, 568 ns and 0 / 610 ns), the controller's
    worst case (hdl/hyperram/README.md 2.2: 63 clocks = 641 ns, three waits) and 78 clocks, and random 0 ... 78
    clocks; at PH = 1 random. Every read's byte right (the testbench), its waits exactly while the byte was missing at a
    decision (the testbench), and within hdl/upd78312/README.md 4.5's table (here)."""
    runs = [('PH 0, latency 0', 0, 0, 0, 1, 0), ('PH 0, 142 ns alone', 0, 13, 0, 1, 0),
            ('PH 0, 284 ns: one in progress', 0, 27, 0, 1, 0), ('PH 0, 426 ns: + one PCM word', 0, 41, 0, 1, 0),
            ('PH 0, 568 ns: + two PCM words (PCM first)', 0, 55, 0, 1, 0), ('PH 0, 610 ns', 0, 59, 0, 1, 0),
            ('PH 0, 641 ns: the controller\'s worst case (hdl/hyperram/README.md 2.2)', 0, 63, 0, 1, 0),
            ('PH 0, 78 clocks: three waits\' last', 0, 78, 0, 1, 0),
            ('PH 0, random 0 ... 78 clocks', 0, 0, 78, 7, 3000), ('PH 1, random 0 ... 78 clocks', 1, 0, 78, 11, 3000)]
    bad = 0
    for name, ph, lat, rnd, seed, nrand in runs:
        with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, 'build')) as td:
            stim, outf = os.path.join(td, 'stim.txt'), os.path.join(td, 'out.txt')
            cnt = hy_stim(stim, seed, nrand)
            log = run_tb(stim, outf, False, 0, (f'-gPH={ph}', f'-gHY_LAT={lat}', f'-gHY_RND={rnd}', '-gHY_MEM=true',
                                                 f'-gSEED={seed}'))
            hl, tb_err, waited = [], None, None
            for line in open(outf):
                f = line.split()
                if f and f[0] == 'H':
                    hl.append((int(f[2]), int(f[3])))
                elif f[:2] == ['S', 'errors']:
                    tb_err = int(f[2])
                elif f[:2] == ['S', 'waited_accesses']:
                    waited = (int(f[2]), int(f[4]))
        hist = {}
        off = 0
        for lt, k in hl:
            hist.setdefault(k, []).append(lt)
            if ph == 0:
                klo = next(j for j in range(64) if lt <= a_k(j, True))
                khi = next(j for j in range(64) if lt <= a_k(j, False))
                off += not klo <= k <= khi
        ok = tb_err == 0 and off == 0 and len(hl) == cnt['rd']
        bad += not ok
        hs = ', '.join(f'{k} waits: {len(v)} reads, the byte {min(v)} ... {max(v)} edges behind the request'
                       for k, v in sorted(hist.items()))
        print(f'{"PASS" if ok else "FAIL"} {name}: {cnt["rd"]} tone-RAM reads, {cnt["wr"]} writes, {cnt["ga"]} F9BF reads; '
              f'testbench errors {tb_err}; {hs}; outside hdl/upd78312/README.md 4.5\'s table {off}; waited accesses / wait states {waited}')
        if tb_err:
            print('\n'.join('  ' + l for l in log.splitlines() if 'error' in l)[:2000])
    # a HyperRAM that never answers: the first read's bus_wait never falls; the testbench's bound (WMAX wait states)
    # fails the access and ends the run (the design itself simply waits: hdl/upd78312/README.md 4.5)
    with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, 'build')) as td:
        stim, outf = os.path.join(td, 'stim.txt'), os.path.join(td, 'out.txt')
        hy_stim(stim, 1, 0)
        log = run_tb(stim, outf, False, 0, ('-gPH=0', '-gHY_LAT=1000000', '-gHY_MEM=true', '-gWMAX=64'))
        msg = [l for l in log.splitlines() if 'bus_wait still high' in l]
        ended = any(l.startswith('S errors') for l in open(outf))
    ok = bool(msg) and ended
    bad += not ok
    print(f'{"PASS" if ok else "FAIL"} a HyperRAM that never answers: the bound ends the run with '
          f'"{msg[0].split(": ", 2)[-1] if msg else "no message"}"')
    print(f'hyper: {len(runs) + 1 - bad} / {len(runs) + 1} runs pass')
    return 1 if bad else 0


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == 'hyper':
        return hyper()
    if cmd == 'gate1':
        return gate1(sys.argv[2:])
    if cmd == 'gate1-one':
        return gate1_one(sys.argv[2])
    if cmd == 'gate2':
        return gate2()
    if cmd == 'gate3':
        return gate3()
    if cmd == 'keys':
        return keys()
    if cmd == 'keys-plants':
        return keys_plants()
    if cmd == 'case':
        name, secs, opts = sys.argv[2], float(sys.argv[3]), sys.argv[4:]
        mounted, writable = card_cfg(opts)
        with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, 'build')) as td:
            log = os.path.join(td, 'bus.txt')
            emu_run(log, secs, opts)
            ok, *_ = case(name, log, mounted, writable, int(secs * 12e6) - 1, skip=os.environ.get('SKIP', '1') == '1')
        return 0 if ok else 1
    sys.exit(__doc__)


if __name__ == '__main__':
    sys.exit(main())
