#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""cycles.py: the flash CPU's inner loops in clocks, per program build (hdl/flash_cpu/README.md 4).

    cycles.py [-j N] [--pcm both|off|on] [CONFIG ...]      CONFIG = neorv32:<build>, e.g. neorv32:gcc-rv32ic
    (no CONFIG: every build; the table to stdout, the raw marks in build/hdl/flash_cpu)

Each run: the bench program (fw/flash/bench, build/flash/<build>/bench.bin) in NEORV32's wrapper with fcpu_simdev,
in GHDL. The full table (no CONFIG, both PCM cases) ends with the core comparison's PicoRV32 lines, fixed (PICORV32 below). The
marks give (a) a fixed image's load, (a') a record's load (two sinks), (b) the 32 KiB compare, (c) the load's per-entry
log work; the derived times use docs/system.md 7.4.1's amounts.
"""
import os, re, subprocess, sys, argparse
from concurrent.futures import ThreadPoolExecutor

R = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
W = os.path.join(R, 'build', 'hdl', 'flash_cpu')
FC = os.path.join(R, 'hdl', 'flash_cpu')
NEO = os.path.join(R, 'hdl', 'ext', 'neorv32', 'rtl', 'core')
NEO_FILES = ['package', 'prim', 'cpu_decompressor', 'cpu_frontend', 'cpu_control', 'cpu_hwtrig', 'cpu_counters',
             'cpu_alu_shifter', 'cpu_alu_muldiv', 'cpu_alu_bitmanip', 'cpu_alu_fpu', 'cpu_alu_cond', 'cpu_alu_crypto',
             'cpu_alu_cfu', 'cpu_alu', 'cpu_lsu', 'cpu_pmp', 'cpu_trace', 'cpu_regfile', 'cpu']
OURS = [os.path.join(FC, 'rtl', f) for f in ('fcpu_mem.vhd', 'fcpu_dbus.vhd')]
DEV = [os.path.join(R, 'hdl', 'boot', 'rtl', 'boot_spi.vhd'), os.path.join(FC, 'tb', 'fcpu_simdev.vhd')]
BUILDS = ['gcc-rv32i', 'gcc-rv32ic', 'gcc-rv32e', 'gcc-rv32ec', 'clang-rv32i', 'clang-rv32ic', 'clang-rv32e',
          'clang-rv32ec']
CLK = 98.304e6
N_AB, N_CMP, N_ENT = 4096, 16384, 64
# docs/system.md 7.4.1: the slot store's amounts
RECORDS = 65 * 32768
LOG_ENTRIES = 65 * 1016
TIMEOUT = 1800
# The comparison core, PicoRV32 v1.0, measured (the same counts again after the register-file
# and banked-RAM change). The core was removed (NEORV32 was chosen), so these lines are
# not rerun: the full table carries them as they were measured.
PICORV32 = '''\
# PicoRV32 v1.0: measured before the core was removed; not rerun.
picorv32  gcc-rv32i     off     54.5    57.5    41.0   870.3     1.25s     1.76s     3.00s    6.83ms
picorv32  gcc-rv32i     on      54.5    60.0    48.0   912.2     1.30s     1.78s     3.08s    8.00ms
picorv32  gcc-rv32ic    off     54.8    63.5    41.0   895.4     1.38s     1.78s     3.15s    6.83ms
picorv32  gcc-rv32ic    on      54.8    64.0    48.0   959.4     1.39s     1.82s     3.21s    8.00ms
picorv32  clang-rv32i   off     56.3    59.3    41.0   720.3     1.28s     1.69s     2.98s    6.83ms
picorv32  clang-rv32i   on      56.3    60.0    48.0   767.9     1.30s     1.73s     3.03s    8.00ms
picorv32  clang-rv32ic  off     53.8    56.5    42.0   767.3     1.22s     1.67s     2.90s    7.00ms
picorv32  clang-rv32ic  on      53.8    57.6    48.0   769.0     1.25s     1.67s     2.92s    8.00ms'''

def sh(cmd, cwd, log):
    with open(os.path.join(cwd, log), 'a') as f:
        f.write('$ ' + ' '.join(cmd) + '\n')
        f.flush()
        r = subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, timeout=TIMEOUT)
    if r.returncode:
        raise RuntimeError('%s failed (%s/%s)' % (cmd[0], cwd, log))

def neo_lib():
    d = os.path.join(W, 'neorv32')
    os.makedirs(d, exist_ok=True)
    if not os.path.exists(os.path.join(d, 'neorv32-obj08.cf')):
        for f in NEO_FILES:
            sh(['ghdl', '-a', '--std=08', '--work=neorv32', os.path.join(NEO, 'neorv32_%s.vhd' % f)], d, 'lib.log')
    return d

def isa(build):
    s = build.split('-')[1][4:]
    return 'c' in s, 'e' in s

def run(core, build, pcm):
    c, e = isa(build)
    d = os.path.join(W, '%s-%s%s' % (core, build, '-pcm' if pcm else ''))
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        if f.endswith('.log'):
            os.remove(os.path.join(d, f))
    sh(['python3', os.path.join(FC, 'tools', 'bin2pkg.py'), os.path.join(R, 'build', 'flash', build, 'bench.bin'),
        'prog_pkg.vhd'], d, 'run.log')
    g = ['-gC=%d' % c, '-gE=%d' % e, '-gWORDS=4096']
    lib = neo_lib()
    opt = ['--std=08', '-frelaxed', '-P' + lib]
    sh(['ghdl', '-a'] + opt + ['prog_pkg.vhd'] + OURS + [os.path.join(FC, 'rtl', 'fcpu_neorv32.vhd')] + DEV +
       [os.path.join(FC, 'tb', 'tb_fcpu_neorv32.vhd')], d, 'run.log')
    sh(['ghdl', '-e'] + opt + ['tb_fcpu_neorv32'], d, 'run.log')
    sh(['ghdl', '-r'] + opt + ['tb_fcpu_neorv32'] + g + ['-gPCM=%s' % str(pcm).lower(), '--ieee-asserts=disable'],
       d, 'sim.log')
    marks = {}
    for l in open(os.path.join(d, 'sim.log')):
        m = re.search(r'MARK (\d+) (\d+)', l)
        if m:
            v = int(m.group(1))
            marks[v & 0xFF] = (v >> 8, int(m.group(2)))
    if 9 not in marks:
        raise RuntimeError('no end mark in %s/sim.log' % d)
    if marks[9][0] != 0:
        raise RuntimeError('save_diff found %d differences in equal images (%s)' % (marks[9][0], d))
    t = lambda a, b: marks[b][1] - marks[a][1]
    return dict(a=t(1, 2) / N_AB, a2=t(3, 4) / N_AB, b=t(5, 6) / N_CMP, c=t(7, 8) / N_ENT)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-j', type=int, default=3)
    ap.add_argument('--pcm', default='both')
    ap.add_argument('configs', nargs='*')
    a = ap.parse_args()
    cfgs = a.configs or ['neorv32:' + b for b in BUILDS]
    pcms = {'both': [False, True], 'off': [False], 'on': [True]}[a.pcm]
    jobs = [(c.split(':')[0], c.split(':')[1], p) for c in cfgs for p in pcms]
    for core, build, _ in jobs:
        if core != 'neorv32' or build not in BUILDS:
            sys.exit('cycles.py: %s:%s? (CONFIG = neorv32:<build>, builds %s)' % (core, build, ' '.join(BUILDS)))
    neo_lib()
    with ThreadPoolExecutor(a.j) as ex:
        res = list(ex.map(lambda j: (j, run(*j)), jobs))
    print('# hdl/flash_cpu/tools/cycles.py: clocks of 10.17 ns in the cycle bench (fcpu_simdev: SPI = boot_spi, the')
    print('# HyperRAM on an idle bus, or with the PCM\'s worst case beside it). a = a fixed image\'s load per byte, a2 = a')
    print('# record\'s (two sinks) per byte, b = the compare per 16-bit word, c = a valid 5-pair log entry\'s work beside')
    print('# its 32 bytes. Records = 65 x 32 KiB at a2; logs full = 65 x 1 016 entries x (32 a + c); compare = 16 384 b.')
    print('# Bounds: a, a2 <= 81 (the slot store in 3.5 s: 0.825 us a byte), b <= 150 (32 KiB in 25 ms).')
    print('%-9s %-13s %-4s %7s %7s %7s %7s %9s %9s %9s %9s' % ('core', 'build', 'pcm', 'a', 'a2', 'b', 'c',
          'records', 'logs', 'store', 'compare'))
    for (core, build, pcm), r in res:
        rec = RECORDS * r['a2'] / CLK
        logs = LOG_ENTRIES * (32 * r['a'] + r['c']) / CLK
        cmp_ = N_CMP * r['b'] / CLK
        print('%-9s %-13s %-4s %7.1f %7.1f %7.1f %7.1f %8.2fs %8.2fs %8.2fs %7.2fms' % (
            core, build, 'on' if pcm else 'off', r['a'], r['a2'], r['b'], r['c'], rec, logs, rec + logs,
            cmp_ * 1000))
    if not a.configs and a.pcm == 'both':
        print(PICORV32)

main()
