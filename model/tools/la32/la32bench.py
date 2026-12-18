# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""LA32 bench through the monitor EPROM (fw/remon): write LA32 registers directly and capture the LA32 output words on the
reverb DRAM data bus DR8-DR23 (docs/la32_registers.md, "DR bus words"). Probe layout as rvprobe.py: pods D0-D15 = DR8-DR23,
32 kHz sync on CH2. The LA32 drives the bus in slots 15 / 47 / 79 / 111 of the 128-slot reverb frame (from the sync edge):
accumulators out2-B / out0-A / out2-A / out0-B (the reverb chip's c10 / c30 / c50 / c70 inputs).

Capture: segmented memory, one 10 us segment per frame (a longer segment misses every second sync edge), 500 consecutive
frames per acquisition; group 'lo' = slots 15 and 47, 'hi' = slots 79 and 111. A segment that ends later than about 25 us after
the sync misses the next edge: 'hi' gets every second frame ('frame' = the frame index of each segment).

Bench state: chsetup.sh (monitor, LA32 init, reverb configuration word, patch effect setup)."""
import os
import pickle
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
ROOT = os.path.join(HERE, '..', '..', '..')
OUT = os.path.join(ROOT, 'assets', 'captures', '2026-11-15', 'la32')
import cpuroot  # noqa: E402  the CPU tree's place
sys.path.append(cpuroot.cpu('model', 'tools'))         # benchhost.py, the CPU side's
import benchhost
REMON = f'python3 remon.py --dev {benchhost.MIDI} '
SLOT = 31.248e-6 / 128
SLOTS = {'lower2': 15, 'lower1': 47, 'upper2': 79, 'upper1': 111}
WORD_ACC = {'lower2': 6, 'lower1': 0, 'upper2': 2, 'upper1': 4}       # LA32 accumulator (la32sim 'out' column) of each word
GROUPS = {'lo': ('lower2', 'lower1'), 'hi': ('upper2', 'upper1')}
POS = {'lo': 4.0e-6, 'hi': 20.0e-6}                                   # the record spans pos - 1 us .. pos + 9 us


def remon(args):
    r = subprocess.run(benchhost.ssh() + [REMON + args], capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    return r.stdout.strip()


def cpu_addr(off):
    return 0xe000 | (off & 0x3f) | (off >> 6) << 8


# the checkout with build/remon/remon.bin (chsetup.sh): the main checkout, the first entry of `git worktree list`
MAIN = (lambda w: w.split('\n', 1)[0].split(' ', 1)[1] if w.startswith('worktree ') else
        os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..')))(
    subprocess.run(['git', 'worktree', 'list', '--porcelain'], capture_output=True, text=True,
                   cwd=os.path.dirname(os.path.abspath(__file__))).stdout)


def reload():
    """the monitor hangs now and then: reload it through the EPROM emulator and redo the bench setup (chsetup.sh)"""
    print('monitor: no reply, reloading (chsetup.sh)', flush=True)
    r = subprocess.run(['sg', 'dialout', '-c', 'CHDIR=build/chbench_map sh model/tools/ramprog/chsetup.sh'], cwd=MAIN,
                       capture_output=True, text=True, timeout=900)
    if 'monitor version' not in r.stdout:
        raise RuntimeError(r.stdout + r.stderr)


def write(regs, chunk=48, retry=True):
    """regs: [(LA32 offset of the word (file * 64 + partial * 2), 16-bit value)], low byte then high byte, in order"""
    pairs = []
    for off, v in regs:
        if off == 'run':
            continue
        pairs += [(cpu_addr(off & ~1), v & 255), (cpu_addr(off | 1), v >> 8)]
    for i in range(0, len(pairs), chunk):
        try:
            out = remon('poke ' + ' '.join(f'{a:04X}={v:02X}' for a, v in pairs[i:i + chunk]))
        except RuntimeError as e:
            if not retry or 'no reply' not in str(e):
                raise
            reload()
            return write(regs, chunk, False)
        if 'timeouts 0' not in out:
            raise RuntimeError(out)


def reg(f, p):
    return f * 64 + p * 2


class Scope:
    def __init__(self, trig=2):
        import mso
        self.m = mso.MSO()
        self.trig = trig
        self.group = None

    def arm(self, group, n=500):
        m = self.m
        m.setup(scale=1e-6, pos=POS[group], trig=self.trig)
        m.w(':ACQuire:MODE SEGMented')
        m.w(f':ACQuire:SEGMented:COUNt {n}')
        self.group, self.n = group, n

    def capture(self, group, name=None, n=500):
        """n consecutive frames: {word name: [signed 16-bit value per frame]}, plus 'ttag' (s) per segment"""
        if self.group != group:
            self.arm(group, n)
        m = self.m
        m.w(':SINGle')
        time.sleep(0.3)
        while int(m.q(':OPERegister:CONDition?')) & 8:
            time.sleep(0.1)
        for c in (':WAVeform:FORMat BYTE', ':WAVeform:POINts:MODE RAW', ':WAVeform:POINts MAX', ':WAVeform:SOURce POD1'):
            m.w(c)
        pre = m.q(':WAVeform:PREamble?').split(',')
        xi, xo = float(pre[4]), float(pre[5])
        raw, tt = [], []
        for i in range(1, self.n + 1):
            m.w(f':ACQuire:SEGMented:INDex {i}')
            if i in (1, self.n):
                tt.append(float(m.q(':WAVeform:SEGMented:TTAG?')))
            p = []
            for pod in ('POD1', 'POD2'):
                m.w(f':WAVeform:SOURce {pod}')
                p.append(np.frombuffer(m.block(':WAVeform:DATA?'), np.uint8).astype(np.uint32))
            raw.append(p[0] | (p[1] << 8))
        # one frame per segment when the last segment is n - 1 frames after the first (else every second: 'hi')
        step = int(round((tt[1] - tt[0]) / 31.248e-6 / (self.n - 1)))
        tt = tt[0] + np.arange(self.n) * step * 31.248e-6
        raw = np.array(raw)
        c = dict(group=group, raw=raw, xi=xi, xo=xo, ttag=np.array(tt))
        if name:
            os.makedirs(OUT, exist_ok=True)
            path = os.path.join(OUT, name + '.pkl')
            if os.path.exists(path) and not os.environ.get('LA32_OVERWRITE'):
                raise RuntimeError(f'{path} exists')
            pickle.dump(c, open(path, 'wb'))
        return decode(c)


def decode(c):
    """{word: np.array of signed 16-bit values}, sampled in the middle of the slot; 'ok' = all segments one frame apart"""
    out = {}
    for nm in GROUPS[c['group']]:
        j = int(round(((SLOTS[nm] + 0.45) * SLOT - c['xo']) / c['xi']))
        x = (c['raw'][:, j - 2:j + 3].astype(np.int64) & 0xffff) ^ 0x8000
        x = np.where(x >= 32768, x - 65536, x)
        stable = (x == x[:, 2:3]).all(1)
        out[nm] = x[:, 2]
        out[nm + '_stable'] = stable
    f = (c['ttag'] - c['ttag'][0]) / 31.248e-6
    out['frame'] = np.round(f).astype(int)
    out['ok'] = bool(np.all(np.abs(f - out['frame']) < 0.01))
    return out


def load(name):
    return decode(pickle.load(open(os.path.join(OUT, name + '.pkl'), 'rb')))


# ---- the model (build/la32sim) ----
SIM = os.path.join(ROOT, 'build', 'la32sim')
# LA32SIM_ARGS=--sched: every fit and run of these tools through the scheduled reference instead of la32.cpp
SIMCMD = [SIM] + os.environ.get('LA32SIM_ARGS', '').split()


def sim(script):
    r = subprocess.run(SIMCMD, input=script, capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError(r.stderr)
    return np.array([[int(x) for x in l.split()] for l in r.stdout.splitlines() if l.strip()])


def script_writes(regs, gap=0):
    """('run', n) entries advance the model n frames (a pause between writes on the bench)"""
    return ''.join((f'run {v}\n' if off == 'run' else f'w {off:X} {v:X}\n' + (f'run {gap}\n' if gap else '')) for off, v in regs)


def best(model, hw, frame=None):
    """(offset, number of exact frames) of the best alignment"""
    frame = np.arange(len(hw)) if frame is None else np.asarray(frame)
    from numpy.lib.stride_tricks import sliding_window_view
    w = sliding_window_view(model, frame[-1] + 1)[:, frame]
    e = (w == hw).sum(1)
    k = int(np.argmax(e))
    return k, int(e[k])
