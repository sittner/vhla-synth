#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs the LA32 core's testbench (hdl/la32/README.md 2).

  python3 tbrun.py gate1 [CASE ...]   slot for slot against LA32_DUMP on the scripts of checkla32.py, default all cases
  python3 tbrun.py collide            CPU writes with the clock running, at swept clocks inside the slot, every collision
                                      with the machine's register-file accesses and interrupt tests (README 2.3); the
                                      reference takes each write at the instant collide_map gives; once per PCM answer
                                      time of COLLIDE_LATS; then the cases of `blank` (the quick check's second line;
                                      about two minutes)
  python3 tbrun.py blank              no PCM image: the blank images (all 00, all FF) and a memory that never answers,
                                      and what the core then outputs (README 2.3; seconds)
  python3 tbrun.py script FILE [L1 [L2]]  a given la32sim script at 96 clocks per slot, the PCM memory L1 / L2 clocks behind
                                      each request (default: at the deadlines 80 / 81)
  python3 tbrun.py ringeven           the ring bit on an even slot and on the odd slot beside it, 96 clocks per slot, R
                                      lines (the quick check's third line; seconds)
  python3 tbrun.py list               the gate-1 cases
  python3 tbrun.py selftest           the replay and fault verdicts on made-up runs (seconds)
A replay passes only if the reference (build/la32sim) exited 0, the test bench passed and took every frame of the dump,
and the dump carried the frames the script asks for.

Gate-1 cases: the 16 scripts of model/tools/la32/checkla32.py (the same text it writes), each cut after FRAMES[name]
frames (the reference and the coverage run see the same cut script). The core runs with SKIP (the clocks whose word is
empty in every class are skipped: 49 of 96 per slot; README workaround 1), except the cases marked '@96' (the real cadence).
'ring' also compares the R lines (every temporary of the reference after every slot). The PCM memory answers at the
latest clock the core allows (word 1 in clock 80, word 2 in 81); 'pcm@early' answers in the clock after the request.
The dump goes from build/la32sim --sched through a FIFO and this script (which counts the slot types and what the case
exercised) into the simulation: no dump file is stored. JOBS (default 2) simulations run at the same time.

Environment: GHDL_WORK (default build/hdl/la32) holds the analysed design (make hdl-la32-tb)."""
import os, random, re, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools', 'la32'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import need                                             # noqa: E402  the inputs' places (docs/checks.md)
SIM = os.path.join(ROOT, 'build', 'la32sim')
WORK = os.environ.get('GHDL_WORK', os.path.join(ROOT, 'build', 'hdl', 'la32'))
PCMA = os.path.join(ROOT, need.path('pcm_a'))
PCMB = os.path.join(ROOT, need.path('pcm_b'))
JOBS = int(os.environ.get('JOBS', '2'))

# frames per case (README 2.1: as many as GHDL allows in about 20 minutes with JOBS simulations)
FRAMES = dict(synth=3000, pcm=3000, ring=2400, ramps=2530, pairs=2000, pan=1200, overflow=1500, smooth=2000,
              **{f'fuzz{k}': 1500 for k in range(8)})
EXTRA = {'ring@96': ('ring', 300, dict(skip=False, regs=True)), 'pcm@early': ('pcm', 300, dict(early=True)),
         # as the joined design gives it (hdl/vhla_synth): a frame start in the last clock of every frame (the reverb's
         # step 7F) and each PCM answer 22 clocks behind its request (the HyperRAM unit's, measured in the joined design's first run)
         'pcm@joined': ('pcm', 300, dict(skip=False, resync=True, lat=22))}
TYPES = ['synth', 'pcm-i', 'pcm-2']


def scripts():
    import checkla32
    return {n: f().text() for n, f in checkla32.SCRIPTS.items()}


def cut(text, frames):
    """the script up to `frames` clocked frames ('out' becomes 'run': the dump has the values)"""
    out, fr = [], 0
    for l in text.splitlines():
        p = l.split()
        if not p:
            continue
        if p[0] in ('run', 'out'):
            n = min(int(p[1]), frames - fr)
            if n > 0:
                out.append(f'run {n}'); fr += n
            if fr >= frames:
                break
        else:
            out.append(l)
    return '\n'.join(out) + '\n', fr


class Stats:
    """what a case exercised, from the dump's lines as they pass: the 30 slot types (wave type, ring, smoothing role,
    slot 31) as slots and as frames with at least one, the saturated frames, the reports, the writes"""
    def __init__(self):
        self.rf4 = [0] * 32
        self.latch = 0
        self.slots = {}
        self.frames_with = {}
        self.cur = set()
        self.sat = self.frames = self.writes = self.rl = self.mids = self.peak = 0
        self.ref_rc = None

    def line(self, l):
        c = l[:1]
        if c == 'M':
            self.mids += 1
            p = l.split(); off, v = int(p[1], 16), int(p[2], 16)
            if off & 0x1C0 != 0x1C0:
                if off & 1 == 0:
                    self.latch = v
                elif off >> 6 == 4:
                    self.rf4[(off >> 1) & 31] = v << 8 | self.latch
        elif c == 'W':
            p = l.split(); off, v = int(p[1], 16), int(p[2], 16)
            self.writes += 1
            if off & 0x1C0 == 0x1C0:
                return
            if off & 1 == 0:
                self.latch = v
            elif off >> 6 == 4:
                self.rf4[(off >> 1) & 31] = v << 8 | self.latch
        elif c == 'S':
            i = int(l.split()[2])
            ct = self.rf4[i]
            ty = 0 if not ct & 0x80 else (1 if ct & 0x40 else 2)
            ring = int(bool(ct & 0x20) and ty != 1)
            role = 1 if 1 <= (i & 7) <= 3 else (2 if (i & 7) == 7 else 0)
            k = (TYPES[ty] + ('+ring' if ring else ''), ('', 'smu', 'sml')[role], 'slot31' if i == 31 else '')
            self.slots[k] = self.slots.get(k, 0) + 1
            self.cur.add(k)
        elif c == 'R':
            self.rl += 1
        elif c == 'F':
            x = [int(t) for t in l.split()[2:]]
            self.frames += 1
            self.sat += any(abs(x[k]) > 32767 for k in (0, 2, 4, 6))
            self.peak = max([self.peak] + [abs(v) for v in x[8:12]])
            for k in self.cur:
                self.frames_with[k] = self.frames_with.get(k, 0) + 1
            self.cur = set()


def ghdl(dump, skip=True, early=False, maxerr=10, work=None, resync=False, lat=0, lat2=0, none=False, pcm=None):
    pa, pb = pcm or (PCMA, PCMB)
    gen = [f'-gDUMP={dump}', f'-gPCMA={pa}', f'-gPCMB={pb}', f'-gSKIP={str(skip).lower()}',
           f'-gPCM_EARLY={str(early).lower()}', f'-gMAXERR={maxerr}', f'-gRESYNC={str(resync).lower()}', f'-gPCM_LAT={lat}',
           f'-gPCM_LAT2={lat2}', f'-gPCM_NONE={str(none).lower()}']
    return ['ghdl', '-r', '--std=08', '-frelaxed', f'--workdir={work or WORK}', 'tb_la32_dump', *gen,
            '--ieee-asserts=disable-at-0']


def poke(path, flags):
    """open the far end of a FIFO without blocking and close it again: an open() blocked on the FIFO returns (and its
    reader then sees end of file); False if nobody waits on it"""
    try:
        os.close(os.open(path, flags | os.O_NONBLOCK))
        return True
    except OSError:                                    # ENXIO: no reader
        return False


def need_pcm(pcm=None):
    for p in pcm or (PCMA, PCMB):
        if not os.path.isfile(p):
            raise SystemExit(f'{p} missing: the LA32 core\'s checks need the PCM images ({need.path("pcm")}; `tbrun.py blank` runs '
                             f'without them)')


def run_case(script, skip=True, early=False, regs=False, work=None, maxerr=10, env=None, resync=False, lat=0, lat2=0,
             none=False, pcm=None):
    """reference -> FIFO -> Stats -> FIFO -> GHDL; returns (passed, stats, ghdl output, seconds); pcm = the two images
    (default PCMA, PCMB) for both"""
    t0 = time.time()
    need_pcm(pcm)
    pa, pb = pcm or (PCMA, PCMB)
    with tempfile.TemporaryDirectory() as td:
        f1, f2 = os.path.join(td, 'ref.fifo'), os.path.join(td, 'tb.fifo')
        os.mkfifo(f1); os.mkfifo(f2)
        ref = subprocess.Popen([SIM, '--sched', '--pcm-a', pa, '--pcm-b', pb], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True, cwd=ROOT,
                               env={**os.environ, **(env or {}), 'LA32_DUMP': f1 + (':0:-1:regs' if regs else '')})
        stats = Stats()

        def feed():
            try:
                ref.stdin.write(script); ref.stdin.close()
            except BrokenPipeError:
                pass

        gone = threading.Event()                       # the simulation has ended

        def relay():
            # never a blocking open of the test bench's FIFO: a simulation that stops early (a planted fault) or
            # never opens it must not hang the runner (it did: the main thread's unblocking open raced this thread)
            with open(f1) as src:
                dst = None
                for l in src:
                    if dst is None:
                        while not gone.is_set():
                            try:
                                fd = os.open(f2, os.O_WRONLY | os.O_NONBLOCK)
                            except OSError:            # ENXIO: no reader yet
                                time.sleep(0.01); continue
                            os.set_blocking(fd, True); dst = os.fdopen(fd, 'w'); break
                        if dst is None: break
                    stats.line(l)
                    try: dst.write(l)
                    except BrokenPipeError: break
                if dst is not None:
                    try: dst.close()                   # the simulation may have stopped early: no flush error
                    except BrokenPipeError: pass
                for l in src: pass
            if dst is None:                            # no line came (the reference failed): let the simulation's open go
                while not gone.is_set() and not poke(f2, os.O_WRONLY):
                    time.sleep(0.01)

        def watch():
            # a reference that ends before it opens its FIFO (e.g. without the PCM images) leaves the relay in open():
            # let it go, so that a failed producer ends the run instead of hanging it
            ref.wait()
            while tr.is_alive():
                poke(f1, os.O_WRONLY); tr.join(0.1)

        tf = threading.Thread(target=feed); tr = threading.Thread(target=relay); tw = threading.Thread(target=watch)
        tf.start(); tr.start(); tw.start()
        sim = subprocess.run(ghdl(f2, skip, early, maxerr, work, resync, lat, lat2, none, (pa, pb)), capture_output=True,
                             text=True, cwd=work or WORK)
        gone.set()
        tr.join(); tf.join(); tw.join()
        stats.ref_rc = ref.wait()                      # the reference's exit status: a failed producer is no replay
        out = sim.stdout + sim.stderr
        if stats.ref_rc:
            out += f'\nfailure: the reference build/la32sim --sched exited {stats.ref_rc}\n'
        return replay_ok(sim.returncode, out, stats), stats, out, time.time() - t0


def tb_frames(out):
    """the frames the test bench's PASS line counted (None: no PASS line)"""
    m = re.search(r'PASS (\d+) frames', out)
    return int(m.group(1)) if m else None


def tb_mids(out):
    """the mid-slot writes the test bench's PASS line counted (0: none or no PASS line)"""
    m = re.search(r'PASS .* (\d+) mid-slot writes', out)
    return int(m.group(1)) if m else 0


def replay_ok(rc, out, stats, frames=None, writes=None):
    """a pass only if the reference exited 0, the test bench passed, and it took every frame the reference wrote and
    made every mid-slot write the dump carried (and, given, the expected number of frames and of writes: a dump cut at a
    frame boundary or a replay without writes is no pass)"""
    return (rc == 0 and stats.ref_rc == 0 and tb_frames(out) is not None and tb_frames(out) == stats.frames
            and tb_mids(out) == stats.mids
            and (frames is None or stats.frames == frames) and (writes is None or stats.writes == writes))


def coverage(script):
    """the reference's coverage counters (LA32SCHED_COVER) on the same cut script"""
    r = subprocess.run([SIM, '--sched'], input=script, capture_output=True, text=True, cwd=ROOT,
                       env={**os.environ, 'LA32SCHED_COVER': '1'})
    cov = {k: int(v) for k, v in re.findall(r'(\w+)=(\d+)', r.stderr)}
    if r.returncode or not cov:                    # (a failed reference gives no counters: nothing "NOT reached")
        cov['the_reference_counters'] = 0
    return cov


def verdict(out):
    line = [l for l in out.splitlines() if 'PASS' in l or 'FAIL' in l]
    return line[0].split('(report note): ')[-1].split('(report failure): ')[-1] if line else 'no verdict'


def gate1(names):
    sc = scripts()
    cases = {n: (n, f, {}) for n, f in FRAMES.items()}
    cases.update(EXTRA)
    names = names or list(cases)
    jobs = []
    for nm in names:
        base, fr, opt = cases[nm]
        text, nfr = cut(sc[base], fr)
        if base == 'ring' and 'regs' not in opt:
            opt = dict(opt, regs=True)
        jobs.append((nm, text, nfr, opt))
    cov, slots, fwith = {}, {}, {}
    tot_fr = tot_sat = bad = tot_r = 0
    t0 = time.time()

    def one(j):
        nm, text, nfr, opt = j
        return j, run_case(text, **opt)

    with ThreadPoolExecutor(JOBS) as ex:
        for (nm, text, nfr, opt), (ok, st, out, sec) in ex.map(one, jobs):
            if ok and st.frames != nfr:                # the cut script's frames, every one replayed
                ok = False
                out += f'\nfailure: the dump carried {st.frames} frames, the cut script {nfr}\n'
            if not opt.get('early') and opt.get('skip', True) and not opt.get('lat'):
                for k, v in coverage(text).items():
                    cov[k] = cov.get(k, 0) + v
                for k, v in st.slots.items(): slots[k] = slots.get(k, 0) + v
                for k, v in st.frames_with.items(): fwith[k] = fwith.get(k, 0) + v
            tot_fr += st.frames; tot_sat += st.sat; tot_r += st.rl
            mode = ('96 clocks per slot' if not opt.get('skip', True) else 'SKIP') + (', PCM early' if opt.get('early') else f', PCM {opt["lat"]} clocks behind the request' if opt.get('lat') else ', PCM at 80 / 81') + (', R lines' if opt.get('regs') else '') + (', a frame start every frame' if opt.get('resync') else '')
            print(f'{nm:10s} {"pass" if ok else "FAIL"}: {verdict(out)} ({mode}; {st.sat} saturated frames; {sec:.0f} s)', flush=True)
            if not ok:
                bad += 1
                print('\n'.join(['        ' + l for l in out.splitlines() if 'error' in l or 'failure' in l][:12]))
    print(f'slot types (wave type, smoothing role, slot 31): slots / frames with one, over the SKIP cases:')
    for k in sorted(slots, key=lambda k: (k[0], k[1], k[2])):
        print(f'  {" ".join(x for x in k if x):24s} {slots[k]:8d} slots {fwith.get(k, 0):6d} frames')
    print('the reference\'s coverage counters on the same scripts: ' + ', '.join(f'{k} {v}' for k, v in cov.items()))
    missing = [k for k, v in cov.items() if v == 0]
    if missing and len(jobs) >= len(cases):         # the coverage is a property of the full set
        print('NOT reached: ' + ', '.join(missing)); bad += 1
    print(f'gate 1: {len(jobs) - bad} / {len(jobs)} cases slot for slot equal ({tot_fr} frames, {32 * tot_fr} slots, '
          f'{tot_r} R lines, {tot_sat} frames with a sum beyond 16 bits; {time.time() - t0:.0f} s)')
    return bad == 0


# ---- gate 2: a firmware log --------------------------------------------------------------------------------------
GATE2 = [(0.0, 0.2), (10.0, 12.1)]       # the init writes; the first note (note on at 10.1 s, fw/cov/envelopes.txt) + 2 s


def log_windows(path, windows):
    """per window (writes in it, the frames la32sim's logt clocks for it): the writes are the log's lines `T OFF VAL` with
    T (us) in [t0, t1) ('RD' lines are reads); logt queues each at slot (T - first) * 1.024 and clocks frames until the
    last is written, so a window takes (its last write's slot) // 32 + 1 frames (model/tools/la32/la32sim.cpp)"""
    out = []
    for t0, t1 in windows:
        ts = []
        for ln in open(path):
            f = ln.split()
            if len(f) != 3 or f[0] == 'RD':
                continue
            try:
                t = float(f[0])
            except ValueError:
                continue
            if t0 * 1e6 <= t < t1 * 1e6:
                ts.append(t)
        out.append((len(ts), int((ts[-1] - ts[0]) * 1.024) // 32 + 1 if ts else 0))
    return out


def gate2_judge(win, ok, st, out, tail=10):
    """gate 2's verdict: (pass?, reason); a window without writes, a failed reference, a frame count other than the log
    asks for, or writes lost are each a failure, whatever the test bench says"""
    if any(n == 0 for n, _ in win):
        return False, 'no writes in the window(s) ' + ', '.join(f'{a}-{b} s' for (a, b), (n, _) in zip(GATE2, win) if n == 0)
    want_fr, want_w = sum(f for _, f in win) + tail, sum(n for n, _ in win)
    if st.ref_rc != 0:
        return False, f'the reference exited {st.ref_rc}'
    if st.frames != want_fr:
        return False, f'the dump carried {st.frames} frames, the log asks for {want_fr} (a truncated or wrong replay)'
    if st.writes != want_w:
        return False, f'the dump carried {st.writes} writes, the windows hold {want_w}'
    if not ok:
        return False, verdict(out)
    return True, f'{verdict(out)}; {want_w} writes in {len(win)} windows, {want_fr} frames'


def selftest():
    """the replay rules on made-up runs (no simulation, a small log file); returns True when every verdict is right"""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        log = os.path.join(td, 'x.la32')
        open(log, 'w').write('100000.0 1C2 00\n150000.0 040 12\nRD 1C0\n10000100.0 041 34\n10031350.0 041 35\n')

        def st(frames, writes, rc=0):
            s = Stats()
            s.frames, s.writes, s.ref_rc = frames, writes, rc
            return s
        win = log_windows(log, GATE2)
        good_out = 'tb (report note): PASS 1000 frames'
        empty = os.path.join(td, 'empty.la32')
        open(empty, 'w').write('')
        want_fr = sum(f for _, f in win) + 10
        cases = [('the windows of the small log', [n for n, _ in win] == [2, 2], True),
                 ('an empty firmware log', gate2_judge(log_windows(empty, GATE2), True, st(10, 0), good_out)[0], False),
                 ('a complete replay', gate2_judge(win, True, st(want_fr, 4), good_out)[0], True),
                 ('the reference exited 1', gate2_judge(win, True, st(want_fr, 4, 1), good_out)[0], False),
                 ('a dump cut at a frame boundary', gate2_judge(win, True, st(want_fr // 2, 4), good_out)[0], False),
                 ('writes lost', gate2_judge(win, True, st(want_fr, 3), good_out)[0], False),
                 ('the test bench took fewer frames than the dump', replay_ok(0, 'PASS 10 frames', st(11, 0)), False),
                 ('the test bench made fewer mid-slot writes than the dump carried',
                  replay_ok(0, 'PASS 10 frames, 320 slots, 0 R lines, 5 writes, 3 mid-slot writes',
                            (lambda x: (setattr(x, 'mids', 4), x)[1])(st(10, 5))), False),
                 ('a collision plant caught by another field', collide_fault_verdict(
                     'intf', False, FAIL_SAMPLE, st(17, 0)).split(':')[0] == 'inconclusive', True),
                 ('a fault run that crashed', fault_verdict('rom', False, 'ghdl: error: crash', st(5, 0)).split(':')[0]
                  == 'inconclusive', True),
                 ('a fault caught by another field', fault_verdict('ring', False, FAIL_SAMPLE.replace(' rs:', ' r1:'),
                                                                   st(17, 0)).split(':')[0] == 'inconclusive', True),
                 ('a fault whose reference failed', fault_verdict('ring', False, FAIL_SAMPLE, st(17, 0, 1)).split(':')[0]
                  == 'inconclusive', True),
                 ('a fault caught by its field', fault_verdict('ring', False, FAIL_SAMPLE, st(17, 0)) == 'caught', True)]
        for what, got, want in cases:
            ok &= got == want
            print(f'la32 tbrun selftest: {what}: {"ok" if got == want else "WRONG"}')
    return ok


# ---- the collision bench: CPU writes with the clock running (README 2.3) ------------------------------------------
# Where a CPU byte write in the core's clock c of slot s is seen, against the machine's accesses in that slot (the core's
# clocks: gen_ctl.py --report; the reference's: la32sched.h TABLE). An observer is (core clock, rule, reference clock):
# 'lt' = the write is seen by the access iff c < core clock (a read of a register or of the register file at the
# write's own clock returns the old value; a machine write of the register file at the write's own clock is overwritten
# by the CPU's word: the CPU's access counts as after the machine's in its clock), 'le' = seen iff c <= core clock (the
# interrupt tests: a clear by a write in the test's clock counts as made before the test). In the reference a write
# applied at the start of clock C is seen by the operations of clock C and later. collide_map gives the C at which the
# reference must take the write so that every observer of the slot sees it on the same side as in the core.
CORE_RF = {3: 0, 4: 1, 1: 2, 0: 3, 2: 4}          # file -> the clock of its read (RD_PITCH, RD_CTRL, RD_WAVE, RD_RW0, RD_RW1)
INT_TESTS = [(9, 'le', 7), (10, 'le', 8), (11, 'le', 9), (12, 'le', 10)]   # INT_R0, INT_R1, INT_E1, INT_E2
PCM_AT = (80, 81)                                  # the PCM words' deadlines (word 1, word 2): 1C1 bit 6 decodes them there,
                                                   # whenever the memory answered (README 1.3)
# the PCM memory's answer times the collision bench runs at, in clocks from each request (clock 6 / 8) to its answer, word
# 1 / word 2; None = in the deadline clocks 80 / 81 themselves. From the minimum (the clock after the request) through the
# HyperRAM port's measured "PCM alone" 22 to its worst case, word 1 <= 37 and word 2 <= 50 clocks behind its own request
# (hdl/hyperram/README.md 3.6, "The bounds"), and the deadlines.
COLLIDE_LATS = [(1, 1), (22, 22), (37, 50), None]


def collide_observers(off, s):
    """the observers of a byte write to LA32 offset `off` inside slot `s`"""
    if off & 0x1C0 == 0x1C0:
        a = off & 3
        obs = []
        if a in (0, 1):
            obs.append((0, 'lt', 0))                                   # DEC (CR0, CR1)
        if a == 1:
            obs += [(PCM_AT[0], 'lt', 81), (PCM_AT[1], 'lt', 82)]      # the PCM words' decode (ADD_T23 81, ADD_T25 82)
        if a == 3:
            obs.append((9, 'lt', 7))                                   # the ramp test RT_R1 (ADD_R1): the 1C3 level
        return obs
    if off & 1 == 0:
        return []                                                      # the low-byte latch: read by odd writes only
    obs = list(INT_TESTS)                                              # any odd write below 1C0 clears INTF
    f, p = off >> 6, (off >> 1) & 31
    if f < 5 and s == p:
        obs.append((CORE_RF[f], 'lt', CORE_RF[f]))
    if f == 5:
        g, k = p >> 3, p & 7
        if k <= 2 and s == 8 * g + k + 1:
            obs.append((59, 'lt', 60))                                 # RD_TG
        if 5 <= k <= 7:
            if s == 8 * g + k - 4:
                obs.append((64, 'lt', 63))                             # WR_SM: the machine's write of this entry
            if s == (8 * g - 1) % 32:
                obs.append((65 + k - 5, 'lt', 64 + k - 5))             # RD_SM0-2
    return obs


def collide_map(c, off, s):
    """the reference's clock for a write in the core's clock c (None: no clock is equivalent)"""
    obs = collide_observers(off, s)
    for cp in range(96):
        if all((c < kc if r == 'lt' else c <= kc) == (cp <= kr) for kc, r, kr in obs):
            return cp
    return None


COLLIDE_FRAMES = 160


def collide_script(frames=COLLIDE_FRAMES, seed=21):
    """the collision script: a set-up with synth and PCM partials whose ramps arrive and report again (interrupts in
    most frames), then per frame mid-slot writes: the same-address cases (a word of files 0-4 in its own slot at its read
    clock and one either side; a smoothing target at RD_TG's; a working copy at WR_SM's (the machine's write) and at
    RD_SM's), odd writes at the interrupt tests' clocks and one either side, the control bytes at DEC's, RT_R1's and the
    PCM decode's clocks, 1C0 / 1C1 anywhere between the PCM requests and the deadlines (where the answers arrive at
    the latencies of COLLIDE_LATS), words at random clocks, and writes between slots; at most one mid-slot word per slot
    (the low-byte latch is shared); returns (text, kinds)"""
    rng = random.Random(seed)
    import checkla32
    sc = checkla32.Script()
    sc.ctl(0x55, 0xE1, 0x60); sc.smooth()
    waves = [0x40, 0x54, 0x5A, 0x9C, 0xB1, 0x60, 0x80, 0xBF]

    def ctrl_v():
        if rng.random() < .4:
            return rng.randrange(256) << 8 | 0x80 | rng.randrange(2) << 6 | rng.randrange(4) << 3 | rng.randrange(8)
        return rng.randrange(256) << 8 | rng.randrange(2) << 6 | (rng.random() < .2) << 5 | rng.randrange(4) << 3 | rng.randrange(8)

    def ramp_v():
        return rng.randrange(256) << 8 | rng.choice((0, 0x7F, 0xFF, 0x80, 0x01, 0x81, rng.randrange(256)))

    def value(f, p):
        if f == 3:
            return 0xF000 | rng.randrange(0x1000) if rng.random() < .15 else 0x6000 + rng.randrange(0x5000)
        if f == 4:
            return ctrl_v()
        if f == 1:
            return rng.choice(waves) << 8 | rng.choice(waves) if rng.random() < .5 else rng.randrange(65536)
        if f in (0, 2):
            return ramp_v()
        return rng.choice((0x0000, 0xFFFF, 0x8000, 0x7FFF, 0xF5FF, 0x6000, rng.randrange(65536)))

    for p in range(32):
        sc.part(p, ctrl_v(), rng.choice(waves) << 8 | rng.choice(waves), ramp_v(), ramp_v(), 0x7000 + rng.randrange(0x4000))
    sc.run(4)
    kinds = {}
    lines = []

    def count(kind):
        kinds[kind] = kinds.get(kind, 0) + 1

    def word(s, f, p, v, ch, kind):
        """a word: its low byte two to six clocks before its high byte at clock ch (for ch < 2 in clock 90 of the slot
        before, which take() keeps free); the reference takes both at the high byte's clock (the latch has no other
        observer)"""
        off = f * 64 + p * 2
        cp = collide_map(ch, off | 1, s)
        if cp is None:
            raise SystemExit(f'collide: no reference clock for a write at clock {ch} of slot {s} to {off | 1:03X}')
        count(kind)
        if ch < 2:
            per.setdefault(s - 1, []).append((collide_map(90, off, s - 1), 90, off, v & 0xFF))
        else:
            per.setdefault(s, []).append((cp, ch - rng.randrange(2, min(7, ch + 1)), off, v & 0xFF))
        per.setdefault(s, []).append((cp, ch, off | 1, v >> 8))

    def take(cond=lambda x: True, prev=False):
        """a slot no write of this frame uses (and, prev, the slot before it too)"""
        for x in free:
            if cond(x) and (not prev or (x >= 1 and x - 1 in free)):
                free.remove(x)
                if prev:
                    free.remove(x - 1)
                return x
        return None

    for fr in range(frames):
        per = {}                                             # slot -> [(ref clock, core clock, off, byte)]
        free = list(range(32)); rng.shuffle(free)
        # same-address cases: files 0-4 in their own slot at the read clock, one either side
        for _ in range(4):
            f = rng.choice((0, 1, 2, 3, 4)); d = rng.choice((-1, 0, 0, 1)); c = max(0, CORE_RF[f] + d)
            s = take(prev=c < 2)
            word(s, f, s, value(f, s), c,
                 f'file {f} in its own slot at {"its read clock" if c == CORE_RF[f] else ("read - 1" if c < CORE_RF[f] else "read + 1")}')
        # a smoothing target at RD_TG (slot 8g + k + 1 reads entry 8g + k)
        s = take(lambda x: 1 <= (x & 7) <= 3)
        if s is not None:
            e = (s & 0x18) | ((s & 7) - 1); d = rng.choice((-1, 0, 0, 1))
            word(s, 5, e, value(5, e), 59 + d, f'smoothing target at RD_TG {"same clock" if not d else "%+d" % d}')
        # a working copy at WR_SM (the machine's write of the same entry: case d) and at RD_SM
        s = take(lambda x: 1 <= (x & 7) <= 3)
        if s is not None:
            e = (s & 0x18) | 4 | (s & 3); d = rng.choice((-1, 0, 0, 0, 1))
            word(s, 5, e, value(5, e), 64 + d, f'working copy at WR_SM {"same clock" if not d else "%+d" % d}')
        s = take(lambda x: (x & 7) == 7)
        if s is not None:
            k = rng.randrange(3); g = ((s + 1) % 32) >> 3; e = 8 * g + 5 + k; d = rng.choice((-1, 0, 0, 1))
            word(s, 5, e, value(5, e), 65 + k + d, f'working copy at RD_SM{k} {"same clock" if not d else "%+d" % d}')
        # odd writes at the interrupt tests (an entry nobody reads: only the clear acts)
        for _ in range(4):
            s = take()
            t = rng.choice((9, 10, 11, 12)) + rng.choice((-1, 0, 0, 1))
            e = 8 * rng.randrange(4) + rng.choice((3, 4))
            word(s, 5, e, rng.randrange(65536), t, f'interrupt clear at clock {t}')
        # the control bytes at their observers' clocks
        for _ in range(2):
            s = take()
            a = rng.choice((0, 1, 3))
            c = rng.choice({0: (0, 1, 2), 1: (0, 1, 79, 80, 81, 82), 3: (8, 9, 10)}[a])
            v = {0: rng.choice((0x55, 0x75, 0xAA, 0x00)), 1: rng.choice((0xE1, 0xA1, 0xC1, 0xF1, 0x81)),
                 3: rng.choice((0x00, 0x60, 0xF0, 0xFF))}[a]
            per.setdefault(s, []).append((collide_map(c, 0x1C0 | a, s), c, 0x1C0 | a, v))
            count(f'1C{a} at clock {c}')
        # 1C0 / 1C1 around the PCM fetches: from the first request (clock 6) to past the deadlines (80 / 81)
        for _ in range(2):
            s = take()
            a = rng.choice((0, 1, 1))
            c = rng.randrange(6, 84)
            v = rng.choice((0x55, 0x75, 0xAA, 0x00)) if a == 0 else rng.choice((0xE1, 0xA1, 0xC1, 0xF1, 0x81))
            per.setdefault(s, []).append((collide_map(c, 0x1C0 | a, s), c, 0x1C0 | a, v))
            count(f'1C{a} between the PCM requests and the deadlines')
        # words at random clocks (case b) and between slots (case a)
        for _ in range(3):
            s = take()
            f, p = rng.randrange(6), rng.randrange(32)
            word(s, f, p, value(f, p), rng.randrange(2, 96), 'a word at a random clock')
        for _ in range(2):
            f, p = rng.randrange(6), rng.randrange(32)
            lines.append(f'slotw {rng.randrange(32)} {f * 64 + p * 2:X} {value(f, p):X}')
            count('a word between slots')
        for s in sorted(per):
            for cp, cc, off, v in sorted(per[s], key=lambda x: (x[0], x[1])):
                lines.append(f'slotm {s} {cp} {cc} {off:X} {v:X}')
        lines.append('run 1')
    return sc.text() + '\n'.join(lines) + '\nrun 2\n', kinds


def lat_name(lat):
    return 'PCM at 80 / 81' if lat is None else f'PCM {lat[0]} / {lat[1]} clocks behind the requests'


def collide(work=None, script=None, maxerr=3, lat=None):
    """the collision bench: the core at 96 clocks per slot (no SKIP), the PCM memory at the answer times lat (one of
    COLLIDE_LATS); returns (passed, output, stats, kinds, seconds)"""
    text, kinds = script or collide_script()
    ok, st, out, sec = run_case(text, skip=False, work=work, maxerr=maxerr, **lat_opt(lat))
    want = sum(1 for l in text.splitlines() if l.startswith('slotm'))
    if ok and st.mids != want:
        ok = False
        out += f'\nfailure: the dump carried {st.mids} mid-slot writes, the script {want}\n'
    return ok, out, st, kinds, sec


def lat_opt(lat):
    return {} if lat is None else dict(lat=lat[0], lat2=lat[1])


def collide_main():
    need_pcm()
    script = collide_script()
    print('collide cases: ' + '; '.join(f'{k} {v}' for k, v in sorted(script[1].items())), flush=True)
    bad = 0
    with ThreadPoolExecutor(JOBS) as ex:
        for lat, (ok, out, st, kinds, sec) in zip(COLLIDE_LATS, ex.map(lambda l: collide(script=script, lat=l), COLLIDE_LATS)):
            print(f'collide: {"pass" if ok else "FAIL"}: {verdict(out)} (96 clocks per slot, {lat_name(lat)}; '
                  f'{st.frames} frames, {st.mids} mid-slot writes; {sec:.0f} s)', flush=True)
            if not ok:
                bad += 1
                print('\n'.join(['  ' + l for l in out.splitlines() if 'error' in l or 'failure' in l][:12]))
    return blank_main() and bad == 0


# ---- no PCM image (README 2.3): the block must not hang, and what it outputs is the reference's on the same image -----
BLANK_FRAMES = 120


def blank_main():
    """the core without a PCM image: two blank images (all 00, all FF), each against the reference on the same image,
    and a memory that never answers (the core holds its words: from reset all zero, so the reference on the 00 image is
    its judge, with every deadline missed and counted); prints what the core outputs"""
    import checkla32
    text, nfr = cut(checkla32.SCRIPTS['pcm']().text(), BLANK_FRAMES)
    bad = 0
    with tempfile.TemporaryDirectory() as td:
        img = {}
        for b in (0x00, 0xFF):
            img[b] = os.path.join(td, f'{b:02X}.bin')
            open(img[b], 'wb').write(bytes([b]) * 0x40000)
        for nm, b, opt in (('image 00', 0x00, {}), ('image FF', 0xFF, {}), ('no answer', 0x00, dict(none=True))):
            ok, st, out, sec = run_case(text, pcm=(img[b], img[b]), **opt)
            ok = ok and st.frames == nfr and (not opt or bool(re.search(r'PASS .*, [1-9]\d* slots after a missed', out)))
            print(f'blank {nm:9s} {"pass" if ok else "FAIL"}: {verdict(out)} (the script "pcm", {st.frames} frames; output '
                  f'words up to |{st.peak}|, {st.sat} saturated frames; {sec:.0f} s)', flush=True)
            if not ok:
                bad += 1
                print('\n'.join(['  ' + l for l in out.splitlines() if 'error' in l or 'failure' in l][:12]))
    return bad == 0


def script_main(path, lat):
    """a given la32sim script at 96 clocks per slot"""
    ok, st, out, sec = run_case(open(path).read(), skip=False, maxerr=3, **lat_opt(lat))
    print('\n'.join(l for l in out.splitlines() if 'error' in l or 'failure' in l or 'PASS' in l or 'FAIL' in l))
    print(f'script: {"pass" if ok else "FAIL"} (96 clocks per slot, {lat_name(lat)}; {st.frames} frames, {st.mids} '
          f'mid-slot writes; {sec:.0f} s)')
    return ok


def ringeven_main():
    """the ring bit on an even slot and on the odd slot beside it (checkla32.s_ringeven: synth, two-level and interpolating
    PCM; each slot on its own accumulator): the core at 96 clocks per slot, slot for slot against the reference, with the
    R lines; the reference itself is held to the rule by check-la32 (the even slots' accumulators stay 0)"""
    import checkla32
    need_pcm()
    ok, st, out, sec = run_case(checkla32.s_ringeven().text(), skip=False, regs=True, maxerr=3)
    print('\n'.join('  ' + l for l in out.splitlines() if 'error' in l or 'failure' in l))
    print(f'ringeven: {"pass" if ok else "FAIL"}: {verdict(out)} (96 clocks per slot, R lines; {st.frames} frames; {sec:.0f} s)')
    return ok


# ---- gate 3: planted faults --------------------------------------------------------------------------------------
# each fault's expected diagnostic (the runs of 2026-12-05): the field of the test bench's first difference - the
# log-sine entry shows in a temporary of the R lines (frame 4 slot 29 field R42), the ring operand in rs (frame 17 slot
# 18); a fault is caught only if the reference exited 0, the test bench ran to its FAIL verdict and its first difference
# is in that field: a crash or another field is inconclusive and fails gate 3
FAULT_FIELD = {'rom': ' field R', 'ring': ' field rs:'}
FAIL_SAMPLE = ('tb_la32_dump.vhd:172:11:@1ns:(report error): frame 17 slot 18 field rs: dump 0, vhdl 1\n'
               'tb_la32_dump.vhd:279:7:@2ns:(report failure): FAIL 1 differences (first 3 shown) after 563 slots')


def fault_verdict(nm, ok, out, st):
    if ok:
        return 'MISSED'
    if st.ref_rc != 0:
        return f'inconclusive: the reference exited {st.ref_rc}'
    if not re.search(r'\(report failure\): FAIL \d+ differences', out):
        return 'inconclusive: the test bench did not reach its FAIL verdict (a crash?)'
    first = [l.split('(report error): ')[-1] for l in out.splitlines() if '(report error)' in l][:1]
    if first and FAULT_FIELD[nm] in ' ' + first[0]:
        return 'caught'
    return f'inconclusive: the first difference is not in{FAULT_FIELD[nm]} ({first[0] if first else "none"})'


# ---- the collision plants (README 2.3): each must fail `collide` by its expected field -----------------------------
# each plant's expected diagnostic (the runs of 2026-12-06): the field of the test bench's first difference; a crash,
# a failed reference or another field is inconclusive
COLLIDE_FIELD = {'new': ' field ramp1:', 'lost': ' field sm', 'intf': ' field intf:', 'pin': ' /INT fell'}


def collide_fault_verdict(nm, ok, out, st):
    if ok:
        return 'MISSED'
    if st.ref_rc != 0:
        return f'inconclusive: the reference exited {st.ref_rc}'
    if not re.search(r'\(report failure\): FAIL \d+ differences', out):
        return 'inconclusive: the test bench did not reach its FAIL verdict (a crash?)'
    first = [l.split('(report error): ')[-1] for l in out.splitlines() if '(report error)' in l][:1]
    if first and COLLIDE_FIELD[nm] in ' ' + first[0]:
        return 'caught'
    return f'inconclusive: the first difference is not in{COLLIDE_FIELD[nm]} ({first[0] if first else "none"})'


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gate1'
    if cmd == 'gate1': sys.exit(0 if gate1(sys.argv[2:]) else 1)
    elif cmd == 'collide': sys.exit(0 if collide_main() else 1)
    elif cmd == 'blank': sys.exit(0 if blank_main() else 1)
    elif cmd == 'ringeven': sys.exit(0 if ringeven_main() else 1)
    elif cmd == 'script':
        l = [int(x) for x in sys.argv[3:5]]
        sys.exit(0 if script_main(sys.argv[2], None if not l else (l[0], l[-1])) else 1)
    elif cmd == 'list': print(' '.join(list(FRAMES) + list(EXTRA)))
    elif cmd == 'selftest': sys.exit(0 if selftest() else 1)
    else: sys.exit(f'unknown command {cmd}')
