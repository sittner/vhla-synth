#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the reverb core's testbench (hdl/mb87126/README.md 2).

  python3 tbrun.py gate1 [CASE ...]   step for step against REVERB_DUMP (build/rvstep_check dump), default all cases
  python3 tbrun.py gate2              the firmware's own program change (a patch load, about 350 words) while a chord
                                      sounds, at 24 clocks per step; and the same words made too early must differ
  python3 tbrun.py list               the gate-1 cases

Gate-1 cases: 'lock0'-'lock5' = the six random programs of `rvstep_check lock 6 1000` (1000 frames each: the same draws,
written by rvstep_check itself as scripts); 'dense0' = lock0 with
its addresses moved into 00-FF (a read finds the words of the frames before, not an unwritten cell); 'hall', 'delay',
'gate' = emulator runs of rvcheck.py emu's reverb types 1 /
12 / 15 with their EQ boost / cut on PN-D50-00 patch 0 (loaded at 2.0 s), the type change (the reverb part of a patch load, 256 words) and a four-note chord
from its start, frames from 10 ms before the type change to 1 s after the chord's start; 'lock0@24' = lock0 at the
real cadence of 24 clocks per step. The others run at 7 clocks per step (the core's minimum: GHDL's mcode runtime
costs about 6 us per delta cycle, so the step length is the simulation's time).

An emulator case starts the core from reset with the program the firmware had written before its first frame (one
write per step before frame 0) and the memory empty; the reference runs from the same script, so both sides see the
same inputs. The dump goes from build/rvstep_check through a FIFO and this script (which counts what the case
exercised) into the simulation: no dump file is stored.

Environment: GHDL_WORK (default build/hdl/mb87126) holds the analysed design (make hdl-reverb-tb)."""
import os, subprocess, sys, tempfile, threading
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
RAMPROG = os.path.join(ROOT, 'model', 'tools', 'ramprog')
sys.path.insert(0, RAMPROG)
BUILD = os.path.join(ROOT, 'build')
RVSTEP = os.path.join(BUILD, 'rvstep_check')
EMU = os.path.join(BUILD, 'd550emu')
IROM = os.path.join(ROOT, 'roms', 'firmware', 'd78312g-022_15179266.ic25')
EPROM = os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin')
WORK = os.environ.get('GHDL_WORK', os.path.join(BUILD, 'hdl', 'mb87126'))
STEP_CLKS = 7           # the core's minimum; 24 = the real cadence ('<case>@24')
FPS = 32000             # frames per second (128 steps of 0.244 us)


# ---- scripts: 'p S ADDR COEF' (hex) = a write, 'f L2 L1 U2 U1 CL CR' (decimal) = one frame -------------------------
def lock_scripts(sets=6, frames=1000, seed=1):
    """the programs of rvstep_check lock SETS FRAMES SEED, as rvstep_check writes them"""
    with tempfile.TemporaryDirectory() as td:
        r = subprocess.run([RVSTEP, 'lock', str(sets), str(frames), str(seed), os.path.join(td, 'lock')],
                           capture_output=True, text=True)
        if r.returncode: sys.exit('rvstep_check lock failed:\n' + r.stdout + r.stderr)
        return [open(os.path.join(td, f'lock{i}.txt')).read().splitlines() for i in range(sets)]


def emu_script(midi, seconds):
    """d550emu with REVERB_SCRIPT: the step machine's inputs of the emulator run (writes, frames)"""
    with tempfile.TemporaryDirectory() as td:
        mp = os.path.join(td, 'midi.txt'); open(mp, 'w').write(midi)
        sp = os.path.join(td, 'script.txt')
        r = subprocess.run([EMU, '--irom', IROM, '--eprom', EPROM, '--seconds', str(seconds), '--midi-in', mp,
                            '--adcr', '0xff', '--wav', os.path.join(td, 'w.wav'),
                            '--fx-log', os.path.join(td, 'fx.txt')],
                           capture_output=True, text=True, cwd=ROOT, env=dict(os.environ, REVERB_SCRIPT=sp))
        if r.returncode: sys.exit('d550emu failed:\n' + r.stdout[-2000:] + r.stderr[-2000:])
        fx = [l.split() for l in open(os.path.join(td, 'fx.txt')) if ' reverb ' in l]
        return open(sp).read().splitlines(), fx


def dense(lines):
    """a lock program with every step's address moved into 00-FF ((29 s) mod 256): random addresses spread the cells over
    16 K, so in 1000 frames most reads find a cell nobody wrote (0); here a read finds the words of the 255 frames before"""
    out = []
    for l in lines:
        if l[0] == 'p':
            p = l.split(); s = int(p[1], 16)
            l = f'p {p[1]} {(29 * s) & 0xFF:04X} {p[3]}'
        out.append(l)
    return out


def trim(lines, f0, f1):
    """frames f0 .. f1 - 1 of a script; the writes before frame f0 collapsed into one per step (their last value),
    made before the first frame"""
    words = {}; out = []; f = 0
    for l in lines:
        if l[0] == 'p':
            p = l.split()
            if f < f0: words[int(p[1], 16)] = l
            elif f < f1: out.append(l)
        else:
            if f0 <= f < f1: out.append(l)
            f += 1
    return [words[s] for s in sorted(words)] + out


def stim(lines):
    """the testbench's stimulus: per frame 'L2 L1 U2 U1 CL CR k s1 a1 c1 ...' with the k writes made before it"""
    out = []; pend = []
    for l in lines:
        p = l.split()
        if p[0] == 'p': pend += [str(int(p[1], 16)), str(int(p[2], 16)), str(int(p[3], 16))]
        else: out.append(' '.join(p[1:7] + [str(len(pend) // 3)] + pend)); pend = []
    return '\n'.join(out) + '\n', len(out)


class Stats:
    """what a case exercised, from the reference's dump lines as they pass (and the script's coefficient words)"""
    def __init__(self, lines):
        import gen_rom, rvprog
        cp = rvprog.Compiled()
        self.st = [r.st for r in cp.rows]; self.sat = [r.sat for r in cp.rows]
        self.prodstep = [r.src is not None for r in cp.rows]
        self.writes = []; pend = []                        # per frame: the coefficient words written before it
        for l in lines:
            p = l.split()
            if p[0] == 'p': pend.append((int(p[1], 16), int(p[3], 16)))
            else: self.writes.append(pend); pend = []
        self.coef = [0] * 128
        self.prev = None
        self.frames = self.steps = self.satst = self.sat64 = self.e0 = self.writes_n = 0
        self.maxacc = 0

    def line(self, l):
        p = l.split()
        if len(p) != 20: return
        n, s = int(p[0], 16), int(p[1], 16)
        if s == 0:
            if n < len(self.writes):
                for st, c in self.writes[n]: self.coef[st] = c; self.writes_n += 1
            self.frames += 1
        sg = lambda x, b: (int(x, 16) ^ (1 << (b - 1))) - (1 << (b - 1))
        acc = [sg(x, 32) for x in p[2:7]]
        self.maxacc = max(self.maxacc, max(abs(a) for a in acc))
        if self.prev is not None and self.st[s] is not None and self.sat[s]:
            raw = self.prev[self.st[s]]                      # the accumulator the store took (the state after s - 1)
            if not -(1 << 23) <= raw < (1 << 23):
                self.satst += 1
                if s == 0x64: self.sat64 += 1                # W64 saturated, W68 continues it (+= at 65 ...)
        if self.prodstep[s] and (self.coef[s] >> 12 & 3) == 0 and self.coef[s] & 0xFFF and int(p[13], 16):
            self.e0 += 1                                     # a product with e = 0 (a fine coefficient), not zero
        self.prev = acc; self.steps += 1

    def __str__(self):
        return (f'{self.frames} frames, {self.writes_n} writes; saturating stores {self.satst} (W64 continued into W68: '
                f'{self.sat64}); products with e = 0, nonzero: {self.e0}; |acc| <= {self.maxacc}')


def run_case(lines, step_clks=STEP_CLKS, work=None, maxerr=10, wrstep=127, stats=True):
    """reference -> FIFO -> Stats -> FIFO -> GHDL; returns (passed, frames, stats, ghdl output)"""
    work = work or WORK
    with tempfile.TemporaryDirectory() as td:
        st, nfr = stim(lines)
        sp = os.path.join(td, 'stim.txt'); open(sp, 'w').write(st)
        scp = os.path.join(td, 'script.txt'); open(scp, 'w').write('\n'.join(lines) + '\n')
        f1, f2 = os.path.join(td, 'ref.fifo'), os.path.join(td, 'tb.fifo')
        os.mkfifo(f1); os.mkfifo(f2)
        ref = subprocess.Popen([RVSTEP, 'dump', scp, f1], stdout=subprocess.DEVNULL)
        sts = Stats(lines) if stats else None

        def relay():
            with open(f1) as src, open(f2, 'w') as dst:
                for l in src:
                    if sts: sts.line(l)
                    try: dst.write(l)
                    except BrokenPipeError: break
                for l in src: pass

        tr = threading.Thread(target=relay); tr.start()
        sim = subprocess.run(['ghdl', '-r', '--std=08', f'--workdir={work}', 'tb_mb87126_dump', f'-gSTIM={sp}',
                              f'-gDUMP={f2}', f'-gSTEP_CLKS={step_clks}', f'-gMAXERR={maxerr}', f'-gWRSTEP={wrstep}',
                              '--ieee-asserts=disable-at-0'], capture_output=True, text=True, cwd=work)
        if tr.is_alive():                       # the simulation stopped early: drain the reference
            try: open(f2).close()
            except OSError: pass
        tr.join()
        rrc = ref.wait()                        # the reference's exit status: a failed producer is no pass
        out = sim.stdout + sim.stderr + (f'\nfailure: the reference {RVSTEP} exited {rrc}\n' if rrc else '')
        return sim.returncode == 0 and rrc == 0 and 'PASS' in out, nfr, sts, out


# ---- the cases --------------------------------------------------------------------------------------------------
# (name, reverb type 0-based, upper low EQ gain, upper high EQ gain): rvcheck.py emu's runs (12 = 0 dB, 24 = +12, 0 = -12)
EMU_RUNS = {'hall': (0, 24, 24), 'delay': (11, 0, 0), 'gate': (14, 24, 0)}
T_TYPE = 3.0            # the type change; EQ at + 20 / 40 ms, the chord at + 60 ms
CHORD = '90 3C 7F 90 40 7F 90 43 7F 90 48 7F'


def patch_syx(td, n):
    """PN-D50-00 patch n as a temporary-patch message (d50syx.py temp); the emulator's own internal patches are blank
    and silent"""
    syx = os.path.join(td, f'p{n}.syx')
    subprocess.run([sys.executable, os.path.join(ROOT, 'model', 'tools', 'd50syx.py'), 'temp',
                    os.path.join(ROOT, 'assets', 'sysex', 'PN-D50-00.syx'), str(n), '-o', syx], check=True, capture_output=True)
    return syx


def emu_case(name):
    import rvcheck
    rt, lo, hi = EMU_RUNS[name]
    td = tempfile.mkdtemp()
    midi = '\n'.join([f'2.00 @{patch_syx(td, 0)} 50',                    # a sounding patch (its load ends at 2.86 s)
                      f'{T_TYPE:.2f} {rvcheck.dt1(rvcheck.PATCH + 30, [rt])}',
                      f'{T_TYPE + 0.02:.2f} {rvcheck.dt1(rvcheck.UPPER_COMMON + 38, [lo])}',
                      f'{T_TYPE + 0.04:.2f} {rvcheck.dt1(rvcheck.UPPER_COMMON + 41, [hi])}',
                      f'{T_TYPE + 0.06:.2f} {CHORD}', '']) + '\n'
    lines, fx = emu_script(midi, T_TYPE + 1.2)
    subprocess.run(['rm', '-rf', td])
    f0, f1 = int((T_TYPE - 0.01) * FPS), int((T_TYPE + 0.06 + 1.0) * FPS) + 64
    return trim(lines, f0, f1)


def cases(names):
    out = {}
    lk = None
    for nm in names:
        base = nm.partition('@')[0]
        if base.startswith('lock'):
            lk = lk or lock_scripts()
            out[nm] = lk[int(base[4:])]
        elif base.startswith('dense'):
            lk = lk or lock_scripts()
            out[nm] = dense(lk[int(base[5:])])
        else: out[nm] = emu_case(base)
    return out


ALL = ['lock0', 'lock1', 'lock2', 'lock3', 'lock4', 'lock5', 'dense0', 'lock0@24', 'hall', 'delay', 'gate']


def gate1(names):
    names = names or ALL
    bad = 0; tot_f = tot_s = 0
    for nm in names:
        lines = cases([nm])[nm]
        clks = int(nm.partition('@')[2] or STEP_CLKS)
        ok, nfr, sts, out = run_case(lines, clks)
        tot_f += nfr; tot_s += sts.steps
        line = [l for l in out.splitlines() if 'PASS' in l or 'FAIL' in l]
        print(f'{nm:9s} {"pass" if ok else "FAIL"} ({clks} clocks per step): '
              f'{line[0].split("(report note): ")[-1] if line else "no verdict"}', flush=True)
        print(f'          {sts}', flush=True)
        if not ok:
            bad += 1
            print('\n'.join(['          ' + l for l in out.splitlines() if 'error' in l or 'failure' in l][:12]))
    print(f'gate 1: {len(names) - bad} / {len(names)} cases step for step equal ({tot_f} frames, {tot_s} steps, 20 fields of the dump)')
    return bad == 0


# ---- gate 2: a program change while audio runs ----------------------------------------------------------------------
PATCH_N = 12            # PN-D50-00 patch 12 (Harpsichord Stabs): 350 reverb words


def gate2(work=None):
    """patch 0 loaded at 2.0 s, its chord from 2.9 s, at 3.3 s the firmware loads patch 12 (its own sequence: 350 reverb words, one at a time,
    about 2 ms apart); frames from the last frame before the first word to 64 frames after the last, at 24 clocks per
    step. Each word is made during step 7F of the frame before the frame in which the reference takes it (README 1.4).
    The same with the words made during step 40 of that frame: a word for a step after 40 then acts one frame early,
    and the run must differ (the test sees the write timing)."""
    with tempfile.TemporaryDirectory() as td:
        lines, fx = emu_script(f'2.0 @{patch_syx(td, 0)} 50\n2.9 {CHORD}\n3.3 @{patch_syx(td, PATCH_N)} 50\n', 4.4)
    fr = []; f = 0
    for l in lines:
        if l[0] == 'p':
            if f >= int(3.0 * FPS): fr.append(f)
        else: f += 1
    f0, f1 = fr[0] - 1, fr[-1] + 64
    sub = trim(lines, f0, f1)
    nw = sum(1 for l in sub[128:] if l[0] == 'p') if len(sub) > 128 else 0
    # the script's words are the fx log's words of odd parity, in order: the firmware's own sequence. (The fx log has
    # every word the CPU wrote; since branch hdl-ga d550emu drops a word of even parity as the gate array does, here
    # the three all-zero words at boot: counted.)
    odd = [w for w in fx if sum(bin(int(x, 16)).count('1') for x in w[2:7]) & 1]
    logged = [(int(w[2], 16) & 0x7f, (int(w[4], 16) << 8 | int(w[3], 16)) & 0x3fff,
               (int(w[6], 16) << 8 | int(w[5], 16)) & 0x3fff) for w in odd]
    even = len(fx) - len(odd)
    words = [tuple(int(x, 16) for x in l.split()[1:4]) for l in lines if l[0] == 'p']
    same = logged == words
    print(f'  the emulator\'s script = its fx log: {len(words)} words taken, {len(fx)} in the fx log '
          f'({even} of even parity, refused): {"the same sequence" if same else "DIFFERENT"}')
    ok, nfr, sts, out = run_case(sub, 24, work)
    line = [l for l in out.splitlines() if 'PASS' in l or 'FAIL' in l]
    print(f'  patch load while the chord sounds: {nw} words in frames {f0} .. {f1 - 1} (the emulator\'s frames), '
          f'24 clocks per step: {"pass" if ok else "FAIL"}: {line[0].split("(report note): ")[-1] if line else "no verdict"}')
    print(f'    {sts}')
    if not ok: print('\n'.join(['    ' + l for l in out.splitlines() if 'error' in l or 'failure' in l][:12]))
    ok2, nfr2, sts2, out2 = run_case(sub, 24, work, maxerr=1, wrstep=0x40, stats=False)
    first = [l.split('(report error): ')[-1] for l in out2.splitlines() if '(report error)' in l][:1]
    print(f'  the same words made in step 40 of the frame before: {"PASSES (the test does not see the timing)" if ok2 else "differs as it must: " + (first[0] if first else "")}')
    print(f'gate 2: {"pass" if ok and not ok2 and same else "FAIL"}: {nw} words of the firmware\'s patch load, taken '
          f'while running, give the reference\'s words in every frame')
    return ok and not ok2 and same


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gate1'
    if cmd == 'gate1': sys.exit(0 if gate1(sys.argv[2:]) else 1)
    elif cmd == 'gate2': sys.exit(0 if gate2() else 1)
    elif cmd == 'list': print(' '.join(ALL))
    else: sys.exit(f'unknown command {cmd}')
