# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""LA32 bench, model side (build/la32sim): a setup = register writes applied after the init (control registers, smoothing
targets, all partials held by PITCH FFFF), the release writes last. model() runs it from the release, phasefit() searches a
state word (phase or ramp) exactly against captured values, from_phase() gives the accumulators from a given phase."""
import sys, os, json
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import la32bench as B

INIT = "b 1C2 0\nb 1C1 E1\nb 1C0 55\nb 1C3 60\n"
SMOOTH = [(B.reg(5, g + k), v) for g in (0, 8, 16, 24) for k, v in ((0, 0x8000), (1, 0x8000), (2, 0xF236))]
RESET = [(B.reg(3, p), 0xFFFF) for p in range(32)]


def model(setup, nframes, group_words, settle=4000):
    s = INIT + B.script_writes(SMOOTH) + B.script_writes(RESET) + f'run {settle}\n' + B.script_writes(setup) + f'out {nframes}\n'
    a = B.sim(s)
    return {w: a[:, B.WORD_ACC[w]] for w in group_words}


def phasefit(setup, h, p, acc, tol=0, n=24, start=0, count=1 << 19, step=1, settle=10000, extra='', maxhits=50):
    """phases of partial p (bits 0-18; the synth path uses no higher bit) where the model's accumulator acc reproduces the
    hardware values h[:n] within tol: (list of (phase, maxdiff), best phase, frames matched by the best).  The list holds at
    most maxhits candidates (la32sim's cap; 0 = all): with the default it is a sample, not the set"""
    import subprocess
    s = INIT + B.script_writes(SMOOTH) + B.script_writes(RESET) + 'run 4000\n' + B.script_writes(setup) + f'run {settle}\n'
    s += extra + f'maxhits {maxhits}\nphasefit {p} {acc} {start} {step} {count} {tol} {n} ' + ' '.join(str(int(x)) for x in h[:n]) + '\n'
    r = subprocess.run(B.SIMCMD, input=s, capture_output=True, text=True, cwd=B.ROOT)
    lines = r.stdout.split('\n')
    hits = [tuple(map(int, l.split())) for l in lines if l and not l.startswith('end')]
    e = [l for l in lines if l.startswith('end')][0].split()
    return hits, int(e[2]), int(e[3])


def from_phase(setup, p, phase, n, settle=10000, extra=''):
    """the 8 accumulators for n frames from the given phase of partial p (after the setup has settled)"""
    s = INIT + B.script_writes(SMOOTH) + B.script_writes(RESET) + 'run 4000\n' + B.script_writes(setup) + f'run {settle}\n'
    s += extra + f'ram 2 {p} {phase:X}\nout {n}\n'
    return B.sim(s)
