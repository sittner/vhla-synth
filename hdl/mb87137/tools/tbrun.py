#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the chorus core's testbenches (hdl/mb87137/README.md 2).

  python3 tbrun.py gate1 [CASE ...]   word for word against CHORUS_DUMP (build/chint_check rom), default all cases
  python3 tbrun.py gate2              CPU writes one step before / after their deadline (chrom.py's fetch runs)
  python3 tbrun.py readport           every ROM word read back through the CPU port while the program runs
  python3 tbrun.py list               the gate-1 cases

Gate-1 cases: 'rom0'-'rom9' = the 10 register sets of chrom_check.py (600 frames each, same random draws),
'int0'-'int4' = the first five sets of chint_check.py (3 x 700 frames, all 96 registers rewritten twice while running),
'depth0' = every LFO depth 0 (pure delays incl. 0 = 1024 and 1023, 2600 frames: the line position wraps twice),
'limits' = tremolo, delay depths, feedback, gains at 7FF / 800 with full-scale inputs (the 16-bit limiter and the
saturation).  The cases run at 8 clocks per step (GHDL's mcode runtime makes a system call per process run, and the
core's schedule needs 7 clocks); 'rom0@24' runs one of them at the real cadence of 24.  The dump goes from build/chint_check through a FIFO and this script (which counts what the case
exercised) into the simulation: no dump file is stored.

Environment: GHDL_WORK (default build/hdl/mb87137) holds the analysed design (make hdl-chorus-tb); ROMTXT (default the
real ROM) is the program the reference executes."""
import os, random, subprocess, sys, tempfile, threading
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
RAMPROG = os.path.join(ROOT, 'model', 'tools', 'ramprog')
sys.path.insert(0, RAMPROG)
CHINT = os.path.join(ROOT, 'build', 'chint_check')
ROMTXT = os.environ.get('ROMTXT', os.path.join(RAMPROG, 'mb87137_rom.txt'))
WORK = os.environ.get('GHDL_WORK', os.path.join(ROOT, 'build', 'hdl', 'mb87137'))
STEP_CLKS = 8           # gate 1's clocks per step (the core runs at any length from 7; 24 = the real cadence: '<case>@24')


# ---- register scripts: [('r', reg, value) | ('x', upper, lower)] -------------------------------------------------
def rom_sets(sets=10, frames=600, seed=1):
    """chrom_check.main's register sets and inputs (the same calls of the same generator)"""
    import chrom_check
    rnd = random.Random(seed); out = []
    for s in range(sets):
        reg = chrom_check.regset(rnd); amp = rnd.choice((300, 5000, 32767))
        xs = [(rnd.randint(-amp, amp), rnd.randint(-amp, amp)) for _ in range(frames)]
        out.append([('r', a, v) for a, v in reg.items()] + [('x', xu, xl) for xu, xl in xs])
    return out


def int_sets(count=5):
    """chint_check.py's cases 0 .. count-1 (its generator, copied with the same order of random calls)"""
    rnd = random.Random(1); out = []
    for case in range(40):
        script = []
        amp = rnd.choice((300, 3000, 20000, 32767))
        for seg in range(3):
            for a in list(range(0x80, 0xE0)):
                o = a & 15
                if a >= 0xD0: v = rnd.choice((0, 0, 0x800, 0x7FF, 0x400, rnd.randrange(4096)))
                elif o < 4: v = rnd.choice((0, 1, rnd.randrange(64), rnd.randrange(4096)))
                elif o < 6: v = rnd.choice((0, 0, rnd.randrange(4096)))
                elif o < 8: v = rnd.choice((0, 0, rnd.randrange(256), rnd.randrange(4096)))
                elif o < 14: v = rnd.choice((0, 0x400, 0xC00, rnd.randrange(4096)))
                else: v = rnd.choice((0xFF0, 0xE10, 0xFFF, 0, rnd.randrange(4096)))
                if case % 4 == 0 and a >= 0xD0 and a not in (0xD4, 0xD6, 0xDC, 0xDD): v = v if rnd.random() < 0.3 else 0
                script.append(('r', a, v))
            ph = rnd.random()
            for i in range(700):
                xu = int(amp * (rnd.random() * 2 - 1)) if i % 50 else rnd.choice((-32768, 32767))
                xl = int(amp * (rnd.random() * 2 - 1))
                script.append(('x', xu, xl))
        if case < count: out.append(script)
    return out


def depth0():
    """every LFO depth 0 (tap and output tremolo, delay depths): pure delays; delays 0 (= 1024), 1, 1023, 512 and
    others, no feedback; 2 x 1300 frames, the delays changed in between"""
    rnd = random.Random(7); script = []
    delays = ((0x000, 0xFFF), (0xC01, 0xE00), (0x800, 0xF00), (0xE10, 0x001))   # 1024, 1 | 1023, 512 | 0 (= 2048), 256 | 496, 4095
    for seg in range(2):
        for a in range(0x80, 0xE0):
            o = a & 15
            if a < 0xC0:
                if o < 4: v = rnd.choice((1, 0x1F, 0x300, 0xFFF))          # rates run, the depths make them inert
                elif o < 8: v = 0
                elif o < 12: v = rnd.choice((0x400, 0xC00, 0x7FF, 0x800, rnd.randrange(4096)))
                elif o < 14: v = rnd.choice((0x400, 0xC00, 0))
                else: v = delays[((a >> 4) - 8 + seg) % 4][o - 14]
            elif a < 0xD0: v = rnd.choice((0x155, 0xFFF)) if (a & 15) < 4 else 0
            else: v = {0xD4: 0x800, 0xD6: 0x800, 0xDC: 0x800, 0xDD: 0x800, 0xDE: 0x800, 0xDF: 0xC00,
                       0xD0: 0x400, 0xD1: 0x300, 0xD2: 0x200, 0xD3: 0x100, 0xD5: 0x200, 0xD7: 0x100}.get(a, 0)
            script.append(('r', a, v))
        for i in range(1300):
            xu = rnd.randint(-20000, 20000) if i % 37 else 32767
            xl = rnd.randint(-20000, 20000) if i % 41 else -32768
            script.append(('x', xu, xl))
    return script


def limits():
    """tremolo and delay depths, feedback, feeds and gains at their limits 7FF / 800, full-scale inputs: the 16-bit
    limiter (Q, S2, the line inputs) and the output saturation; 2 x 1000 frames, the signs swapped in between"""
    rnd = random.Random(11); script = []
    for seg in range(2):
        hi, lo = (0x7FF, 0x800) if seg == 0 else (0x800, 0x7FF)
        for a in range(0x80, 0xE0):
            o = a & 15
            if a < 0xC0:
                if o < 4: v = rnd.choice((0xFFF, 0x7FF, 0x800))
                elif o < 6: v = hi if (a ^ o) & 1 else lo                    # tremolo depths
                elif o < 8: v = hi if o == 6 else lo                         # delay depths
                elif o < 14: v = hi if (a + o) & 1 else lo                   # output gains, feeds
                else: v = rnd.choice((0xE10, 0xFF0, 0xFFF, 0xC00))
            elif a < 0xD0: v = (0xFFF if (a & 15) < 4 else hi if (a & 15) in (4, 5) else rnd.randrange(4096))
            else: v = hi if (a & 1) else lo                                  # input gains, feedback, line gains, dry
            script.append(('r', a, v))
        for i in range(1000):
            if i % 3: xu, xl = rnd.choice((32767, -32768)), rnd.choice((32767, -32768))
            else: xu, xl = rnd.randint(-32768, 32767), rnd.randint(-32768, 32767)
            script.append(('x', xu, xl))
    return script


def cases():
    c = {f'rom{i}': s for i, s in enumerate(rom_sets())}
    c.update({f'int{i}': s for i, s in enumerate(int_sets())})
    c['depth0'] = depth0(); c['limits'] = limits()
    return c


# ---- files for the two sides --------------------------------------------------------------------------------------
def chint_script(script):
    return ''.join(f'r {e[1]} {e[2]}\n' if e[0] == 'r' else f'x {e[1]} {e[2]}\n' for e in script)


def stim(script):
    """the testbench's stimulus: first the upper word of frame 0, then per frame 'lower, upper of the next frame, k,
    k x (register, value)' (the writes before this frame)"""
    frames = []; pend = []
    for e in script:
        if e[0] == 'r': pend += [e[1], e[2]]
        else: frames.append((e[1], e[2], pend)); pend = []
    out = [f'{frames[0][0]}\n']
    for i, (xu, xl, w) in enumerate(frames):
        nxt = frames[i + 1][0] if i + 1 < len(frames) else 0
        out.append(' '.join(str(x) for x in [xl, nxt, len(w) // 2] + w) + '\n')
    return ''.join(out), len(frames)


class Stats:
    """what a case exercised, from the reference's dump lines as they pass"""
    def __init__(self):
        self.maxabs = {k: 0 for k in ('A', 'B', 'L', 'R', 'P')}
        self.limited = self.wrapped = self.read1024 = self.readwrap = self.words = 0
        self.prevA = 0

    def line(self, l):
        p = l.split()
        if len(p) != 22: return
        s = lambda x, bits: (int(x, 16) ^ (1 << (bits - 1))) - (1 << (bits - 1))
        A, B, P, L, R = s(p[2], 24), s(p[3], 24), s(p[8], 20), s(p[9], 24), s(p[10], 24)
        for k, v in (('A', A), ('B', B), ('L', L), ('R', R), ('P', P)): self.maxabs[k] = max(self.maxabs[k], abs(v))
        Q = int(p[11], 16)
        if not -32768 <= self.prevA <= 32767:
            if Q in (0x7FFF, 0x8000) and Q != self.prevA & 0xFFFF: self.limited += 1
            else: self.wrapped += 1
        if p[17] == '1':
            n = int(p[0], 16); ad = int(p[18], 16) & 1023
            if ad == n & 1023 and int(p[19], 16): self.read1024 += 1
            if n >= 1024 and int(p[19], 16): self.readwrap += 1
        self.prevA = A; self.words += 1

    def __str__(self):
        m = ', '.join(f'|{k}| <= {v}' for k, v in self.maxabs.items())
        return (f'{m}; Q limited {self.limited}, wrapped {self.wrapped} (A outside 16 bits); '
                f'reads 1024 frames back {self.read1024}, reads after the position wrapped {self.readwrap}')


def run_case(name, script, gen=(), work=None):
    """reference -> FIFO -> Stats -> FIFO -> GHDL; returns (passed, frames, words, stats, ghdl output)"""
    with tempfile.TemporaryDirectory() as td:
        st, nfr = stim(script)
        sp = os.path.join(td, 'stim.txt'); open(sp, 'w').write(st)
        f1, f2 = os.path.join(td, 'ref.fifo'), os.path.join(td, 'tb.fifo')
        os.mkfifo(f1); os.mkfifo(f2)
        ref = subprocess.Popen([CHINT, 'rom', ROMTXT, f1], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)
        stats = Stats()

        def feed():
            ref.stdin.write(chint_script(script)); ref.stdin.close()

        def relay():
            with open(f1) as src, open(f2, 'w') as dst:
                for l in src:
                    stats.line(l)
                    try: dst.write(l)
                    except BrokenPipeError: break
                for l in src: pass

        tf = threading.Thread(target=feed); tr = threading.Thread(target=relay)
        tf.start(); tr.start()
        work = work or WORK
        sim = subprocess.run(['ghdl', '-r', '--std=08', f'--workdir={work}', 'tb_mb87137_dump', f'-gSTIM={sp}',
                              f'-gDUMP={f2}', *gen, '--ieee-asserts=disable-at-0'], capture_output=True, text=True,
                             cwd=work)
        if tr.is_alive():                       # the simulation stopped early: drain the reference
            try: open(f2).close()
            except OSError: pass
        tr.join(); tf.join()
        rrc = ref.wait()                        # the reference's exit status: a failed producer is no pass
        out = sim.stdout + sim.stderr
        if rrc:
            out += f'\nfailure: the reference {CHINT} exited {rrc}\n'
        ok = sim.returncode == 0 and rrc == 0 and 'PASS' in out
        return ok, nfr, stats.words, stats, out


def gate1(names):
    allc = cases(); names = names or list(allc) + ['rom0@24']
    bad = 0; tot_w = tot_f = 0
    for nm in names:
        base, _, clks = nm.partition('@')
        ok, nfr, words, stats, out = run_case(nm, allc[base], [f'-gSTEP_CLKS={clks or STEP_CLKS}'])
        tot_w += words; tot_f += nfr
        line = [l for l in out.splitlines() if 'PASS' in l or 'FAIL' in l]
        print(f'{nm:8s} {"pass" if ok else "FAIL"}: {line[0].split("(report note): ")[-1] if line else "no verdict"}')
        print(f'        {stats}')
        if not ok:
            bad += 1
            print('\n'.join(['        ' + l for l in out.splitlines() if 'error' in l or 'failure' in l][:12]))
    print(f'gate 1: {len(names) - bad} / {len(names)} cases word for word equal ({tot_f} frames, {tot_w} words, 22 fields)')
    return bad == 0


# ---- gate 2: writes against the deadlines -------------------------------------------------------------------------
def deadline_class(reg, start):
    """the deadline class of a register: block registers by their run start relative to the block's first read step
    b (docs/mb87137.md: b - 7, b, b + 5, b + 9, b + 13), the tail's registers by name"""
    if 0x80 <= reg < 0xC0:                   # ROM address of the block's first read
        b = {0x80: 0x08, 0x90: 0x20, 0xA0: 0x38, 0xB0: 0x50}[reg & 0xF0]
        return f'b{start - b:+d}'
    return 'tail C' if reg < 0xD0 else 'tail D'


def gate2_events():
    """per register fetched by the main program (chrom.runs: the run of fetch steps and the fetch address), three
    frames: A writes v0 (taken in word 7C); B commits v1 one step before the deadline (at the start of step
    run start - 1): the fetch of B gets v1; B's end restores v0; C commits v1 one step after the deadline (start of step
    run start + 1): C's fetch gets v0, D's gets v1 (D is the next register's A)"""
    import chrom
    rr = chrom.runs(chrom.load())
    regs = sorted(r for r in rr)
    ev = []; chk = []; info = []

    def at(fr, step):                    # step may be negative: the frame before
        return (fr - 1, step + 128) if step < 0 else (fr, step)

    def write(fr, step, reg, v, commit_clk):
        f1, s1 = at(fr, step - 1)        # address and data high one step earlier, the commit in the given step
        ev.append((f1, s1, 2, 7, reg)); ev.append((f1, s1, 6, 0, v >> 8))
        ev.append((fr, step, commit_clk, 1, v & 0xFF))

    fr = 1
    for reg in regs:
        start, fa = rr[reg]
        v0 = (0x5A5 ^ (reg * 37)) & 0xFFF; v1 = v0 ^ 0xFFF
        write(fr, 0x7C, reg, v0, 1)                          # A
        write(fr + 1, start - 1, reg, v1, 1)                 # B: one step before the deadline
        chk.append((fr + 1, fa, v1))
        write(fr + 1, 0x7C, reg, v0, 1)                      # restore
        write(fr + 2, start + 1, reg, v1, 1)                 # C: one step after the deadline
        chk.append((fr + 2, fa, v0)); chk.append((fr + 3, fa, v1))
        info.append((reg, start, fa, deadline_class(reg, start)))
        fr += 3
    lines = sorted([('W',) + e for e in ev], key=lambda e: (e[1], e[2], e[3])) + [('C',) + c for c in chk]
    return lines, info


def gate2(work=None):
    work = work or WORK
    lines, info = gate2_events()
    with tempfile.TemporaryDirectory() as td:
        ep = os.path.join(td, 'events.txt')
        open(ep, 'w').write(''.join(' '.join(str(x) for x in l) + '\n' for l in lines))
        sim = subprocess.run(['ghdl', '-r', '--std=08', f'--workdir={work}', 'tb_mb87137_wr', f'-gEVENTS={ep}',
                              '--ieee-asserts=disable-at-0'], capture_output=True, text=True, cwd=work)
    out = sim.stdout + sim.stderr
    ok = sim.returncode == 0 and 'PASS' in out
    classes = {}
    for reg, start, fa, cl in info: classes.setdefault(cl, []).append(f'{reg:02X}')
    for cl in sorted(classes): print(f'  {cl:7s}: {" ".join(classes[cl])}')
    print('\n'.join(['  ' + l for l in out.splitlines() if 'error' in l or 'failure' in l or 'PASS' in l or 'collisions:' in l][:20]))
    print(f'gate 2: {"pass" if ok else "FAIL"}: {len(info)} registers (deadline = start of their run of fetch steps, '
          f'chrom.runs), a write one step before acts in its frame, one step after in the next: {3 * len(info)} fetches')
    return ok


# ---- the read port: every ROM word read back through the CPU port while the program runs ------------------------
def readport(work=None):
    import gen_rom
    work = work or WORK
    rom = gen_rom.load(ROMTXT)
    with tempfile.TemporaryDirectory() as td:
        ep = os.path.join(td, 'expect.txt')
        open(ep, 'w').write(''.join(f'{a:02X} {rom.get(a, (0xFFFFFFFF, 0xFF))[0]:08X}{rom.get(a, (0xFFFFFFFF, 0xFF))[1]:02X}\n'
                                    for a in range(256)))
        sim = subprocess.run(['ghdl', '-r', '--std=08', f'--workdir={work}', 'tb_mb87137_rd', f'-gEXPECT={ep}',
                              '--ieee-asserts=disable-at-0'], capture_output=True, text=True, cwd=work)
    out = sim.stdout + sim.stderr
    ok = sim.returncode == 0 and 'PASS' in out
    print('\n'.join(['  ' + l for l in out.splitlines() if 'error' in l or 'failure' in l or 'PASS' in l or 'collisions:' in l][:20]))
    print(f'read port: {"pass" if ok else "FAIL"}: 256 addresses (160 words of mb87137_rom.txt, 96 all ones) read back '
          f'byte by byte through F002-F006 / F000 at 24 clocks per step')
    return ok


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gate1'
    if cmd == 'gate1': sys.exit(0 if gate1(sys.argv[2:]) else 1)
    elif cmd == 'gate2': sys.exit(0 if gate2() else 1)
    elif cmd == 'readport': sys.exit(0 if readport() else 1)
    elif cmd == 'list': print(' '.join(cases()))
    else: sys.exit(f'unknown command {cmd}')
