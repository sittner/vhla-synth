#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The checks of the reverb step machine (docs/mb87126.md, "Reference as a step machine"), each with its documented count.

  rvcheck.py table          rvprog.py's table compiles without an error and model/emu/mb87126_step_table.h is its emission
  rvcheck.py dumps [N F]    the C++ step machine (build/rvstep_check dump) = rvprog.py's Chip, per-step dump line for line, on
                            N random programs x F frames (words changed between frames, loud inputs)
  rvcheck.py emu            d550emu --reverb-step --reverb-check: the step machine = the frame core in chip timing in every
                            stored word, on emulator runs of four reverb types (hall, delay, gate, room) with EQ boost and cut;
                            and with --reverb-check-old where the frame core's own timing first differs (W33 / W73)
  rvcheck.py captures       needs the stored captures: every capture check of the reverb chip with its documented count
  rvcheck.py faults         gate 3: two unlike planted faults (a wrong output-stage row; products without the +1 of negative
                            products) make the checks fail
`make check-reverb` = table, dumps, lock (build/rvstep_check lock), emu, faults; `make check-reverb-captures` = captures."""
import json, os, random, re, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, '..'))
BUILD = os.path.join(ROOT, 'build')
EMU = os.path.join(BUILD, 'd550emu')
IROM = os.path.join(ROOT, 'roms', 'firmware', 'd78312g-022_15179266.ic25')
EPROM = os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin')
CXX = os.environ.get('CXX', 'g++')
FLAGS = ['-O2', '-std=c++17', '-Wall', '-Wno-unused']


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def table():
    r = run([sys.executable, os.path.join(HERE, 'rvprog.py'), 'emit', '--check'])
    print(r.stdout.strip())
    return r.returncode == 0


def random_script(rnd, frames):
    lines = []
    def cw(): return rnd.choice((0, rnd.randrange(1 << 14), 0x1000 | rnd.randrange(4096), 0x2000 | rnd.randrange(4096),
                                 rnd.randrange(4096)))
    for s in range(128): lines.append(f'p {s:02X} {rnd.randrange(1 << 14):04X} {cw():04X}')
    amp = rnd.choice((200, 3000, 32767))
    for f in range(frames):
        if rnd.random() < .25:
            for _ in range(3): lines.append(f'p {rnd.randrange(128):02X} {rnd.randrange(1 << 14):04X} {cw():04X}')
        lines.append('f ' + ' '.join(str(rnd.randint(-amp, amp)) for _ in range(6)))
    return lines


def dumps(n=8, frames=150, seed=1, binary=os.path.join(BUILD, 'rvstep_check')):
    import rvprog
    cp = rvprog.Compiled()
    rnd = random.Random(seed); lines = bad = 0
    with tempfile.TemporaryDirectory() as td:
        for i in range(n):
            sc = random_script(rnd, frames)
            sp = os.path.join(td, 's.txt'); open(sp, 'w').write('\n'.join(sc) + '\n')
            pd, cd = os.path.join(td, 'py.txt'), os.path.join(td, 'cpp.txt')
            with open(pd, 'w') as f: rvprog.run_script(cp, sc, f)
            r = run([binary, 'dump', sp, cd])
            if r.returncode: print(r.stderr); return False
            a, b = open(pd).read().splitlines(), open(cd).read().splitlines()
            lines += len(a)
            d = [k for k in range(max(len(a), len(b))) if k >= len(a) or k >= len(b) or a[k] != b[k]]
            if d:
                bad += len(d)
                k = d[0]
                print(f'  set {i}: first difference at line {k}:\n    py  {a[k] if k < len(a) else "-"}\n    C++ {b[k] if k < len(b) else "-"}')
    print(f'C++ step machine = rvprog.py Chip, per-step dump: {lines - bad} / {lines} lines ({n} programs x {frames} frames)')
    return bad == 0


# ------------------------------------------------------------------------------------------------------------ emulator runs
def dt1(addr, data):
    a = [(addr >> 14) & 0x7f, (addr >> 7) & 0x7f, addr & 0x7f]
    b = a + list(data)
    cs = (128 - sum(b) % 128) % 128
    return 'F0 41 00 14 12 ' + ' '.join(f'{x:02X}' for x in b) + f' {cs:02X} F7'


UPPER_COMMON, PATCH = 0x80, 0x180          # 7-bit addresses (00 01 00, 00 03 00)
CHORD_ON = '90 3C 7F 90 40 7F 90 43 7F 90 48 7F'
CHORD_OFF = '80 3C 40 80 40 40 80 43 40 80 48 40'
# (name, reverb type 0-based, upper low EQ gain, upper high EQ gain): 12 = 0 dB, 24 = +12 dB, 0 = -12 dB
RUNS = (('hall type 1, EQ boost', 0, 24, 24), ('delay type 12, EQ cut', 11, 0, 0), ('gate type 15, EQ boost / cut', 14, 24, 0),
        ('room type 6, EQ cut / boost', 5, 0, 24))


def emu_script(rtype, lo, hi):
    return '\n'.join([
        f'3.0 {dt1(PATCH + 30, [rtype])}',
        f'3.2 {dt1(UPPER_COMMON + 38, [lo])}', f'3.3 {dt1(UPPER_COMMON + 41, [hi])}',
        f'4.0 {CHORD_ON}', f'5.5 {CHORD_OFF}', f'6.0 90 30 7F 90 54 50', f'6.4 80 30 40 80 54 40', '']) + '\n'


def emu_run(td, name, script, *extra):
    sp = os.path.join(td, 's.txt'); open(sp, 'w').write(script)
    r = run([EMU, '--irom', IROM, '--eprom', EPROM, '--seconds', '8', '--midi-in', sp, '--wav', os.path.join(td, 'w.wav'),
             *extra], cwd=ROOT)
    out = r.stdout + r.stderr
    m = re.search(r'reverb check \(([^)]*)\): (\d+) frames, (\d+) words compared, (\d+) differ(.*)', out)
    if not m: print(out[-2000:]); return None
    return m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), m.group(5).strip(), out


def emu():
    ok = True; tw = 0
    with tempfile.TemporaryDirectory() as td:
        for name, rt, lo, hi in RUNS:
            sc = emu_script(rt, lo, hi)
            res = emu_run(td, name, sc, '--reverb-step', '--reverb-check')
            if res is None: return False
            mode, fr, w, d, rest, out = res
            tw += w
            ov = re.search(r'reverb (?:core|step) overflows \(step: writes\):([^\n]*)', out)
            print(f'  {name:30s} step machine = frame core ({mode}): {w - d} / {w} words, {fr} frames'
                  f'{"; saturating writes:" + ov.group(1) if ov and ov.group(1).strip() else ""}')
            ok &= d == 0 and w > 0
            res = emu_run(td, name, sc, '--reverb-step', '--reverb-check-old')
            mode, fr, w, d, rest, out = res
            first = re.search(r'first: frame (\d+) (W..)', rest)
            tone = ' '.join(re.findall(r'(W(?:13|33|53|73):\d+)', rest))
            print(f'  {"":30s} against the frame core\'s own timing: {d} of {w} words differ, first at frame '
                  f'{first[1] if first else "?"} in {first[2] if first else "?"} (the tone steps: {tone})')
            ok &= d > 0 and first is not None and first[2] in ('W13', 'W33', 'W53', 'W73')
    print(f'emulator runs: step machine = frame core in chip timing, {tw} words: {"all equal" if ok else "NOT all equal"}')
    return ok


# ------------------------------------------------------------------------------------------------------------ faults
def faults():
    """gate 3: each fault planted in the one table / product rule; the checks that must catch it, and that they do"""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        # fault 1, a wrong output-stage row: c74 takes R72 (the wet sum side 0) instead of R71 (side 1)
        env = dict(os.environ, RVPROG_FAULT='row')
        r = run([sys.executable, os.path.join(HERE, 'rvprog.py'), 'emit', '--check'], env=env)
        caught_table = r.returncode != 0
        hdr = os.path.join(td, 'table_row.h')
        src = run([sys.executable, '-c', f'import sys; sys.path.insert(0, {HERE!r}); import rvprog; '
                   f'open({hdr!r}, "w").write(rvprog.emit(rvprog.Compiled()))'], env=env)
        b = os.path.join(td, 'rv_row')
        c = run([CXX, *FLAGS, f'-DRV_TABLE_FILE="{hdr}"', '-o', b, os.path.join(HERE, 'rvstep_check.cpp')])
        if c.returncode: print(c.stderr); return False
        lk = run([b, 'lock', '6', '1000'])
        caught_lock = lk.returncode != 0
        print(f'  fault "row" (c74 x R72): table check {"fails" if caught_table else "PASSES"}; '
              f'lock {"fails" if caught_lock else "PASSES"}: {lk.stdout.splitlines()[0] if lk.stdout else ""}')
        if lk.stdout.count('\n') > 1: print('   ', lk.stdout.splitlines()[1].strip(), '|', lk.stdout.splitlines()[2].strip()[:90])
        ok &= caught_table and caught_lock
        # fault 2, a wrong rounding: no +1 for negative products, in the C++ step machine (and in rvprog.py for its own checks)
        b2 = os.path.join(td, 'rv_round')
        c = run([CXX, *FLAGS, '-DRV_FAULT_ROUND', '-o', b2, os.path.join(HERE, 'rvstep_check.cpp')])
        if c.returncode: print(c.stderr); return False
        lk = run([b2, 'lock', '6', '1000'])
        # (rvprog.py check compares its machine with the formulas, both with the same rule: it cannot see a rounding fault;
        # what sees it is the frame core (lock) and, with the stored captures: rvcheck.py faults-captures)
        caught = lk.returncode != 0
        print(f'  fault "round" (no +1): lock {"fails" if caught else "PASSES"}: {lk.stdout.splitlines()[0] if lk.stdout else ""}')
        if lk.stdout.count('\n') > 1: print('   ', lk.stdout.splitlines()[1].strip())
        ok &= caught
    print(f'planted faults: {"both caught" if ok else "NOT caught"}')
    return ok


def faults_captures():
    """the two faults against the capture checks (needs the stored captures): every line that leaves its documented count"""
    ok = True
    for f, what in (('row', 'c74 x R72'), ('round', 'no +1')):
        r = run([sys.executable, os.path.join(HERE, 'rvcheck.py'), 'captures'], env=dict(os.environ, RVPROG_FAULT=f))
        bad = [l.strip() for l in r.stdout.splitlines() if '-- documented' in l]
        print(f'  fault "{f}" ({what}): rvcheck.py captures {"fails" if r.returncode else "PASSES"}, {len(bad)} lines off:')
        for l in bad: print('     ', l)
        ok &= r.returncode != 0
    print(f'planted faults against the captures: {"both caught" if ok else "NOT caught"}')
    return ok


# ------------------------------------------------------------------------------------------------------------ captures
def expect(label, got, want):
    good = got == want
    print(f'  {label}: {got} {"(as documented)" if good else f"-- documented {want}"}')
    return good


LA32MAP = {'W13': '496 / 496', 'W53': '496 / 496', 'W33': '496 / 496', 'W73': '496 / 496'}   # docs/mb87126.md, la32map check


def captures():
    import numpy as np, warnings
    warnings.filterwarnings('ignore')
    import rvprog
    ok = True
    if not os.path.isdir(os.path.join(ROOT, 'assets', 'captures')):
        print('the stored captures are missing (not in git)'); return False
    # 1. the write formulas on the DRAM data (verify.py) and the frame core on the same data (core_check)
    r = run([sys.executable, 'verify.py'], cwd=HERE); m = re.search(r'total: (\d+)/(\d+)', r.stdout)
    ok &= expect('verify.py, 31 write formulas on 5 DRAM sets', f'{m[1]} / {m[2]}', '109200 / 109200')
    with tempfile.TemporaryDirectory() as td:
        dp = os.path.join(td, 'cc.txt'); run([sys.executable, 'core_check.py', dp], cwd=HERE)
        b = os.path.join(td, 'core_check')
        run([CXX, *FLAGS, '-o', b, os.path.join(HERE, 'core_check.cpp')])
        r = run([b, dp]); m = re.search(r'total (\d+)/(\d+)', r.stdout)
        ok &= expect('core_check (frame core, every write but 13 33 53 73)', f'{m[1]} / {m[2]}', '114576 / 114576')
    # 2. the table: DRAM writes and DAC words from the same rows (gate 1)
    cp = rvprog.Compiled()
    t = rvprog.check_captures(cp, verbose=False)
    ok &= expect('rvprog.py table, DRAM formula writes', f'{t["formula"][0]} / {t["formula"][1]}', '105896 / 105896')
    ok &= expect('rvprog.py table, tone inputs and dry sums (outside words recovered from the writes)',
                 f'{t["bus"][0]} / {t["bus"][1]}', '20496 / 20496')
    d = rvprog.check_dac(cp, verbose=False)
    ok &= expect('rvprog.py table, DAC UPPER (Dimension captures)', f'{d["UPPER"][0]} / {d["UPPER"][1]}', '2612 / 2612')
    ok &= expect('rvprog.py table, DAC LOWER', f'{d["LOWER"][0]} / {d["LOWER"][1]}', '2612 / 2612')
    # 3. the DAC rule itself (dacround.py), the wet / LOWER-UPPER relations of the DAC-bus probing (rvdac.py data)
    r = run([sys.executable, 'dacround.py'], cwd=HERE)
    for side in ('UPPER (R)', 'LOWER (L)'):
        m = re.search(re.escape(side) + r': (\d+) frames; word from c.., nibble from c..: (\d+) / (\d+)', r.stdout)
        ok &= expect(f'dacround.py {side}', f'{m[2]} / {m[3]}', '2612 / 2612')
    ok &= rvdac_relations()
    ok &= rvdac_model(cp)
    # 4. partial 2 one frame late (tonesteps.py), and the step machine reproduces those frames
    r = run([sys.executable, 'tonesteps.py'], cwd=HERE)
    for ws, w, r_, want in (('13', '33', '2E', '335 / 335'), ('53', '73', '6E', '566 / 566')):
        m = re.search(rf'where W{ws} changed: W{w} - R{r_} \(previous frame\) is one product\s+(\d+) / (\d+)', r.stdout)
        ok &= expect(f'tonesteps.py: where W{ws} changed, W{w} - R{r_} is one product', f'{m[1]} / {m[2]}', want)
        m = re.search(rf'R{r_}\[k\] = W{ws}\[k-1\]\s+(\d+) / (\d+)', r.stdout)
        ok &= expect(f'tonesteps.py: R{r_}[k] = W{ws}[k-1]', f'{m[1]} / {m[2]}', '3472 / 3472')
    s = tone_frames(cp)
    ok &= expect('step machine: W33 in the frames where W13 changed', s['33'], '335 / 335')
    ok &= expect('step machine: W73 in the frames where W53 changed', s['73'], '566 / 566')
    ok &= expect('R31[k] = W63[k-1] (UPPER\'s dry term, "Reference as a step machine")', r31_check(), '3472 / 3472')
    lm = la32map(cp)
    if 'error' in lm: print('  la32map:', lm['error']); ok = False
    else:
        for k in ('W13', 'W53', 'W33', 'W73'):
            ok &= expect(f'la32map captures, Chip from the captured LA32 words: {k} (top 16 bits)', lm[k], LA32MAP[k])
        for k in ('W33 same frame', 'W73 same frame'):
            print(f'  la32map captures, the emulator\'s sum (partial 2 of the same frame): {k[:3]} {lm[k]}')
    # 5. the EQ fine coefficients on the full-precision captures (heqcheck.py; program words from the emulator)
    fp = os.path.join(ROOT, 'assets', 'captures', '2026-11-13', 'fp')
    for syx, glob_, fix, want in (('fp_f12.syx', 'G_f12_[0-9]*.pkl', [], {'1A': '1260 / 1260', '20': '1260 / 1260'}),
                                  ('fp_l35.syx', 'F_c4_[0-9]*.pkl', ['--fix14'], {'20': '1260 / 1260'})):
        if not os.path.exists(os.path.join(fp, syx)):
            print(f'  heqcheck: {syx} missing'); ok = False; continue
        r = run([sys.executable, 'heqcheck.py', os.path.join(fp, syx), os.path.join(fp, glob_), *fix], cwd=HERE)
        for w, v in want.items():
            m = re.search(rf'W{w}: (\d+) / (\d+) exact', r.stdout)
            ok &= expect(f'heqcheck.py {glob_[:5]} W{w} (low EQ with fine parts)', f'{m[1]} / {m[2]}' if m else 'no output', v)
    hi = heq_high(fp)
    ok &= expect('heqcheck.py high EQ W30 / W7A with fine parts, three captures sets', hi, '7560 / 7560')
    print(f'capture checks: {"all as documented" if ok else "NOT all as documented"}')
    return ok


def heq_high(fp):
    tot = [0, 0]
    for syx, glob_, fix in (('fp_l35.syx', 'F_c4_[0-9]*.pkl', ['--fix14']), ('fp_q5.syx', 'G_q5_[0-9]*.pkl', []),
                            ('fp_f12.syx', 'G_f12_[0-9]*.pkl', [])):
        r = run([sys.executable, 'heqcheck.py', os.path.join(fp, syx), os.path.join(fp, glob_), *fix], cwd=HERE)
        for w in ('30', '7A'):
            m = re.search(rf'W{w}: (\d+) / (\d+) exact', r.stdout)
            if m: tot[0] += int(m[1]); tot[1] += int(m[2])
    return f'{tot[0]} / {tot[1]}'


def rvdac_relations():
    """docs/mb87126.md "DAC output", wet operands: with one wet gain per output at 1.0 (dry off) LOWER[k] = UPPER[k - 1] in all
    20 bits (wet1: c34 + c74, wet0: c35 + c75; sum_fw: the firmware's gains mirrored), 158 / 158 frames per window"""
    import numpy as np
    d = os.path.join(ROOT, 'assets', 'captures', '2026-11-15', 'reverb', 'dac')
    ok = True
    for nm in ('wet1', 'wet0', 'sum_fw'):
        j = json.load(open(os.path.join(d, nm + '.json')))
        res = []
        for w in j['windows']:
            a = np.array(w)
            res.append(f'{int(np.sum(a[1:, 0] == a[:-1, 1]))} / {len(a) - 1}')
        ok &= expect(f'rvdac.py {nm}: LOWER[k] = UPPER[k-1], per window', ', '.join(res), ', '.join(['158 / 158'] * len(res)))
    return ok


def rvdac_model(cp):
    """the same DAC-bus probes in the model: rvprog.py's Chip with the replayed program (build/chbench_map/chord_fx.txt) and each
    capture's coefficient settings, fed with four synthetic LA32 words (3000 frames, the last 159 compared), must show the
    relation the capture shows: wet1 / wet0 / sum_fw LOWER[k] = UPPER[k - 1] in every frame; wetx (c34 + c75) in none;
    wet_z5a (every term of W5A zeroed, c75) LOWER = 0 in every frame while UPPER carries signal. This is what pins the wet
    operands of the output-stage rows (c34 / c74 = W7C through R2A / R71, c35 / c75 = W5A through R2C / R72)."""
    import math, rvprobe, rvprog
    d = os.path.join(ROOT, 'assets', 'captures', '2026-11-15', 'reverb', 'dac')
    fx = os.path.join(ROOT, 'build', 'chbench_map', 'chord_fx.txt')
    if not os.path.exists(fx): print('  rvdac model: build/chbench_map/chord_fx.txt missing'); return False
    rvprobe.FX = fx
    prog = rvprobe.program()
    ok = True
    for nm, rel, want in (('wet1', 'L[k] = U[k-1]', '158 / 158'), ('wet0', 'L[k] = U[k-1]', '158 / 158'),
                          ('sum_fw', 'L[k] = U[k-1]', '158 / 158'), ('wetx', 'L[k] = U[k-1]', '0 / 158'),
                          ('wet_z5a', 'L = 0, U not', '159 / 159')):
        j = json.load(open(os.path.join(d, nm + '.json')))
        words = [prog.get(s, (0, 0))[1] for s in range(128)]; addrs = [prog.get(s, (0, 0))[0] for s in range(128)]
        for k, v in j['steps'].items(): words[int(k, 16)] = int(v, 16)
        chip = rvprog.Chip(cp, words, addrs)
        L, U = [], []
        for k in range(3000):
            la = tuple(int(9000 * math.sin(2 * math.pi * k * f / 32000) + 2000 * math.sin(k * 0.37 * (i + 1)))
                       for i, f in enumerate((261.6, 329.6, 392.0, 523.3)))
            chip.frame(la32=la)
            L.append(chip.dac_l); U.append(chip.dac_u)
        L, U = L[-159:], U[-159:]
        if nm == 'wet_z5a': got = f'{sum(x == 0 for x in L) if any(U) else 0} / 159'
        else: got = f'{sum(L[k] == U[k - 1] for k in range(1, 159))} / 158'
        ok &= expect(f'model with the {nm} settings: {rel}', got, want)
    return ok


def r31_check():
    import numpy as np, arith, verify
    ok = n = 0
    for tf, pat in verify.SETS.values():
        for a in arith.load(pat).values():
            m = ~np.isnan(a[1:, 0x31]) & ~np.isnan(a[:-1, 0x63])
            ok += int(np.sum(a[1:, 0x31][m] == a[:-1, 0x63][m])); n += int(m.sum())
    return f'{ok} / {n}'


def tone_frames(cp):
    """the step machine on the DRAM data sets (tonesteps.py's frames): reads from the capture, the LA32 words recovered from W13
    / W53 (partial 2) and from W33 - R2E / W73 - R6E (partial 1); in the frames where W13 (W53) changed, the machine's W33
    (W73) is compared with the capture: it adds partial 2 through the read R2E (R6E) of the frame before"""
    import numpy as np, arith, verify, rvprog
    res = {'33': [0, 0], '73': [0, 0]}
    for tf, pat in verify.SETS.values():
        T = verify.tab(os.path.join(HERE, tf)); words = [T[s][1] & 0x3fff for s in range(128)]
        for a in arith.load(pat).values():
            a = np.nan_to_num(a).astype(np.int64)
            m = rvprog.Machine(cp, words)
            for f in range(len(a)):
                row = a[f]; feed = {0x1F: rvprog.bus_word(0), 0x5F: rvprog.bus_word(0)}
                for xs, wst, c, base in ((0x0D, 0x13, 0x10, None), (0x2D, 0x33, 0x30, 0x2E), (0x4D, 0x53, 0x50, None),
                                         (0x6D, 0x73, 0x70, 0x6E)):
                    s = rvprog.recover(int(row[wst]) - (int(row[base]) if base else 0), words[c])
                    feed[xs] = rvprog.bus_word(s if s is not None else 0)
                got = {}
                for s in range(128):
                    mem = rvprog.MEM[s]
                    v = int(row[s]) if mem == 'R' else feed.get(s, rvprog.UNDRIVEN) if mem == 'X' else None
                    o = m.step(v)
                    if o is not None: got[s] = o
                if f >= 1:                                   # tonesteps.py's frames: those where W13 (W53) changed
                    for ws, w in ((0x13, '33'), (0x53, '73')):
                        if row[ws] != a[f - 1, ws]:
                            res[w][1] += 1; res[w][0] += got[int(w, 16)] == row[int(w, 16)]
    return {k: f'{v[0]} / {v[1]}' for k, v in res.items()}


def la32map(cp):
    """the la32map captures of 2026-11-15 (the four LA32 words on the DR bus and the DRAM writes, top 16 bits, in the same frames;
    patch with all four partials at TVA level 100): the Chip runs with its own memory and the captured LA32 words in their
    slots; its tone writes W13 / W53 (partial 2 alone) and W33 / W73 (R2E / R6E = its own W13 / W53 of the frame before, plus
    partial 1) are compared with the captured top 16 bits, exactly. Also counted: the same-frame reading (partial 2 of this
    frame in W33 / W73), which the emulator's sum had. Program: build/chbench_map/chord_fx.txt (the replayed program, made as
    chsetup.sh makes it; its words 10 11 13 2E 30 31 33 50 51 53 6E 70 71 73 are those of the run of 2026-11-15)."""
    import numpy as np, pickle, rvprobe, rvprog
    d = os.path.join(ROOT, 'assets', 'captures', '2026-11-15', 'reverb')
    fx = os.path.join(ROOT, 'build', 'chbench_map', 'chord_fx.txt')
    if not os.path.exists(fx): return {'error': 'build/chbench_map/chord_fx.txt missing'}
    rvprobe.FX = fx
    prog = rvprobe.program()
    words = [prog.get(s, (0, 0))[1] for s in range(128)]; addrs = [prog.get(s, (0, 0))[0] for s in range(128)]
    res = {k: [0, 0] for k in ('W13', 'W53', 'W33', 'W73', 'W33 same frame', 'W73 same frame')}
    i = 0
    while os.path.exists(os.path.join(d, f'la32map_{i:02d}.pkl')):
        c = pickle.load(open(os.path.join(d, f'la32map_{i:02d}.pkl'), 'rb')); i += 1
        a = rvprobe.decode(c); wd = rvprobe.la32_words(c)
        chip = rvprog.Chip(cp, words, addrs)
        nf = min(len(a), len(wd['upper1']))
        prev = None
        for k in range(nf):
            la = tuple(wd[nm][k] for nm in ('lower2', 'lower1', 'upper2', 'upper1'))
            if any(x is None for x in la): prev = None; continue
            out = chip.frame(la32=la)
            if prev is not None and k >= 2:
                for w in (0x13, 0x53, 0x33, 0x73):
                    if not np.isnan(a[k, w]):
                        res[f'W{w:02X}'][1] += 1; res[f'W{w:02X}'][0] += (out[w] >> 8) == int(a[k, w])
                for w, p2, c2, p1 in ((0x33, 0, 0x10, 1), (0x73, 2, 0x50, 3)):
                    if not np.isnan(a[k, w]):
                        alt = rvprog.coef(words[c2], rvprog.bus_word(la[p2])) + rvprog.coef(words[c2 + 1], rvprog.UNDRIVEN) + \
                            rvprog.coef(words[c2 + 0x20], rvprog.bus_word(la[p1])) + rvprog.coef(words[c2 + 0x21], rvprog.UNDRIVEN)
                        res[f'W{w:02X} same frame'][1] += 1; res[f'W{w:02X} same frame'][0] += (alt >> 8) == int(a[k, w])
            prev = la
    return {k: f'{v[0]} / {v[1]}' for k, v in res.items()}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'table': ok = table()
    elif cmd == 'dumps': ok = dumps(*(int(x) for x in sys.argv[2:4]))
    elif cmd == 'emu': ok = emu()
    elif cmd == 'faults': ok = faults()
    elif cmd == 'faults-captures': ok = faults_captures()
    elif cmd == 'captures': ok = captures()
    else: print(__doc__); ok = False
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
