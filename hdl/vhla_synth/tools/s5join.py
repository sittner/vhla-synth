#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""s5join.py: the flash CPU joined into the full design, in simulation (hdl/vhla_synth/README.md 7.6;
make check-hdl-synth-join). tb/tb_s5join.vhd (GHDL, GCC back end), judged here.

    s5join.py [--plants] [--keep] [RUN ...]      RUN: j1 j2busy j2idle (default: all three)

j1      the instrument's flash CPU program (fw/flash, gcc RV32IC) and the real boot ROM (fw/boot) on a flash holding our
        directory, license-clean test images (fcpu_rtl.make_image: mask ROM 8 KiB, EPROM 64 KiB, PCM A 4 KiB, PCM B 4 KiB) and a
        formatted slot store, a partial power-on: from the configuration until the LCD's line 2 says "loading the
        EPROM", 7 ms more. Judged: the reset order (the main CPU leaves /RESET after rst; the flash CPU's hold puts it
        back within 2 clocks and keeps it there; it leaves again only after the hold falls), **the hold released during
        the load** (fw/flash's boot follows the power-fail input within 5 ms;
        the input reads high once the 1 ms filter has settled, so the hold falls within HOLD_FALL_MAX of rst_cfg's end,
        rises only once, and the main CPU leaves /RESET behind it), **a PROGRESS text read by the boot ROM during the
        load** (a line 2 "flash CPU: ..." before done; none of another kind), the mask ROM's port writes = the image's 8 KiB
        (written while the main CPU is held: H runs then), the HyperRAM's 110000-111FFF = the EPROM
        image's 0000-1FFF (the third port), mem_eprom's port B writes from 2000 on = the image, no protocol violation
        (HyperRAM, flash), no stall.
j2busy  a test program for the flash CPU (tb/s5join_fc.c: the main CPU's tb/s5join_main.asm into the mask ROM,
        "loaded", after done the failure state and the HyperRAM's third port busy without end) and the real boot ROM:
        the boot to done and 1.5 ms of the main CPU reading the tone RAM window beside the flash CPU's load. Judged: one
        done, the flash CPU not restarted by it (no mask ROM write behind it), no hold behind it, the CPU's HyperRAM
        reads within part B's bound with the flash CPU busy (request to valid <= 63 clocks, <= 3 wait states;
        hdl/hyperram/README.md 3.6, docs/system.md 7.8), the MIDI LED = P0.2 (high) XOR the blink (BLINK_LOG2 = 12:
        an edge every 2 048 clocks exactly).
jfull   j1's bench and flash without the stop: the whole power-on to "loaded" and done (about 120 M clocks: the
        compute host, about 5 h). Judged as j1 and: one done, the whole EPROM image written (2000-FFFF), the run ended
        by done, not by its limit, every numbered line 2 text (the records) with its two digits.
j1old   the plant of j1's hold statements: the same bench with fw/flash's program as it was before the boot followed
        the power-fail input: a copy of today's program with the flash judge's plant boot-hold-not-followed
        (fw/flash/judge/plant.py: the boot's looks taken away, so it looks only at its start and at "loaded"), which
        holds the main CPU through the whole load (no release, no line 2 text): it must fail j1.
j2idle  as j2busy with the flash CPU idle behind done: the CPU's reads <= 49 clocks, <= 2 wait states.
--plants  each run's planted faults (vhla_synth_core FAULT 10-15), each must fail its run.
Exit 0 = PASS. Products in build/hdl/vhla_synth/join*/.
"""
import argparse, os, re, shutil, subprocess, sys, time

R = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(R, 'hdl', 'flash_cpu', 'tools'))
import fcpu_rtl                                         # make_image, fixed_images (hdl/flash_cpu/tools, not changed)

W1 = os.path.join(R, 'build', 'hdl', 'vhla_synth', 'join')
W2 = os.path.join(R, 'build', 'hdl', 'vhla_synth', 'join2')
sys.path.insert(0, os.path.join(R, 'model', 'tools'))
import cpuroot  # noqa: E402  the CPU tree's place
ASL = cpuroot.cpu('asm', 'asl-current', 'asl')
P2BIN = cpuroot.cpu('asm', 'asl-current', 'p2bin')
ASLINC = cpuroot.cpu('asm', 'asl-current', 'include')
BLINK = 12
CPU_BUSY = (63, 3)                                      # part B's bound (clocks request to valid, wait states)
CPU_IDLE = (49, 2)
HOLD_FALL_MAX = 6 * 98304                               # clocks from rst_cfg's end: the filter's 1 ms + the boot's 5 ms
# fw/flash as before the boot followed the power-fail input: the flash judge's plant of that fault, by name
PRE_Q9 = 'boot-hold-not-followed'
W1OLD = os.path.join(R, 'build', 'hdl', 'vhla_synth', 'join-preq9')
# the runs' generics; the time-outs are the clean run's measured wall time with room
RUNS = {
    'j1': dict(dir=W1, gen=dict(STOP_EPW=4096, LIMIT_US=27000), wall=1500),
    # the whole joined power-on (the compute host, about 5 h): j1's bench and flash to "loaded" and done
    'jfull': dict(dir=W1, gen=dict(DONE_US=200, LIMIT_US=2000000), wall=36000),
    'j1old': dict(dir=W1OLD, gen=dict(STOP_EPW=4096, LIMIT_US=27000), wall=1500),
    'j2busy': dict(dir=os.path.join(W2, 'b1'), gen=dict(DONE_US=1500, LIMIT_US=40000, BLINK_LOG2=BLINK), wall=1200),
    'j2idle': dict(dir=os.path.join(W2, 'b0'), gen=dict(DONE_US=1500, LIMIT_US=40000, BLINK_LOG2=BLINK), wall=1200),
}
# planted faults: (run, generics, what must fail)
PLANTS = [
    ('j1', dict(FAULT=10), 'the hold not wired: the main CPU runs while held'),
    ('j1', dict(FAULT=12), 'the mask ROM H not wired to the flash CPU: its writes stall'),
    ('j1', dict(FAULT=13), 'the EPROM port B write not wired'),
    ('j1old', dict(), 'the program before the boot followed the power-fail input: the main CPU held through the whole load'),
    ('j2busy', dict(FAULT=11), 'the channel read data FFH: the boot ROM reads "loaded" with RESULT FFH'),
    ('j2busy', dict(FAULT=14), 'the flash CPU reset by rst: done restarts it'),
    ('j2busy', dict(FAULT=15), 'the MIDI LED gate OR instead of XOR'),
    # (the HyperRAM's FAULT 13, a flash CPU two-word read served as one transaction, was planted once and
    # MISSED: 27 clocks behind done without PCM requests; the arbiter's bound is judged by hdl/hyperram's bench, where
    # that plant fails. The CPU figures here are measurements against the bound)
]


def sh(cmd, cwd=R, env=None, timeout=1800):
    r = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                       timeout=timeout)
    if r.returncode:
        sys.stdout.write(r.stdout[-3000:])
        raise SystemExit('s5join: %s failed' % cmd[0])
    return r.stdout


def old_program(work):
    """j1old's program: a copy of fw/flash with the plant PRE_Q9 of fw/flash/judge/plant.py applied (its text replaced
    exactly once, or the build stops), built as fw/flash builds it; the product is work/b/gcc-rv32ic/fcpu.bin"""
    sys.path.insert(0, os.path.join(R, 'fw', 'flash', 'judge'))
    import plant
    src, b = os.path.join(work, 'src'), os.path.join(work, 'b')
    shutil.rmtree(src, ignore_errors=True)
    shutil.rmtree(b, ignore_errors=True)
    shutil.copytree(os.path.join(R, 'fw', 'flash'), src, ignore=shutil.ignore_patterns('history', 'bench', '*.md'))
    err = plant.apply(src, next(p for p in plant.PLANTS if p[0] == PRE_Q9))
    if err:
        raise SystemExit('s5join: the plant %s: %s' % (PRE_Q9, err))
    sh(['make', '-s', '-C', src, 'B=' + b, b + '/gcc-rv32ic/fcpu.bin'])
    return b + '/gcc-rv32ic/fcpu.bin'


def build(runs):
    """the benches: join (fw/flash's program), join2/b1 and b0 (the test program, LOAD 1 / 0)"""
    bj = os.path.join(R, 'hdl', 'vhla_synth', 'tools', 'build_join.sh')
    if 'j1' in runs:
        sh(['make', '-s', '-C', os.path.join(R, 'fw', 'flash'), '../../build/flash/gcc-rv32ic/fcpu.bin'])
        sh(['sh', bj], env=dict(os.environ, S5JOIN_DIR=W1))
        os.makedirs(fcpu_rtl.W, exist_ok=True)
        fcpu_rtl.make_image('formatted', os.path.join(W1, 'flash.bin'))
    if 'j1old' in runs:
        old_program(W1OLD)
        sh(['sh', bj], env=dict(os.environ, S5JOIN_DIR=W1OLD, PROG=os.path.join(W1OLD, 'b', 'gcc-rv32ic', 'fcpu.bin')))
        os.makedirs(fcpu_rtl.W, exist_ok=True)
        fcpu_rtl.make_image('formatted', os.path.join(W1OLD, 'flash.bin'))
    if 'j2busy' in runs or 'j2idle' in runs:
        os.makedirs(W2, exist_ok=True)
        lst, p, b = (os.path.join(W2, 's5join_main.' + e) for e in ('lst', 'p', 'bin'))
        sh([ASL, '-q', '-L', '-i', ASLINC, '-olist', lst, '-o', p,
            os.path.join(R, 'hdl', 'vhla_synth', 'tb', 's5join_main.asm')])
        sh([P2BIN, '-q', p, b, '-r', '$0-$7f', '-l', '0'])
        sh(['python3', cpuroot.cpu('model', 'tools', 'aslcheck.py'), b, lst])
        d = open(b, 'rb').read()
        open(os.path.join(W2, 's5join_main.h'), 'w').write(
            '/* generated by hdl/vhla_synth/tools/s5join.py from tb/s5join_main.asm */\n'
            'static const unsigned char MAIN[] = {%s};\n#define MAIN_LEN %d\n' % (','.join(map(str, d)), len(d)))
        for load, run in ((1, 'j2busy'), (0, 'j2idle')):
            if run not in runs:
                continue
            elf, bn = (os.path.join(W2, 'fc%d.%s' % (load, e)) for e in ('elf', 'bin'))
            sh(['riscv64-unknown-elf-gcc', '-march=rv32ic', '-mabi=ilp32', '-Os', '-ffreestanding', '-fno-common',
                '-Wall', '-Wextra', '-Werror', '-nostdlib', '-Wl,--gc-sections', '-Wl,--no-warn-rwx-segments',
                '-Wl,--defsym=RAM_SIZE=0x3000', '-Wl,-T,' + os.path.join(R, 'fw', 'flash', 'link.ld'),
                '-I' + os.path.join(R, 'fw', 'flash'), '-I' + W2, '-DLOAD=%d' % load, '-o', elf,
                os.path.join(R, 'fw', 'flash', 'crt0.S'), os.path.join(R, 'hdl', 'vhla_synth', 'tb', 's5join_fc.c')])
            sh(['riscv64-unknown-elf-objcopy', '-O', 'binary', elf, bn])
            sh(['sh', bj], env=dict(os.environ, S5JOIN_DIR=RUNS[run]['dir'], PROG=bn))
            open(os.path.join(RUNS[run]['dir'], 'flash.bin'), 'wb').write(b'\xff' * 0x800000)


def run(name, extra, tag):
    """one simulation; returns its report lines, the LCD lines and the run directory"""
    cfg = RUNS[name]
    d = os.path.join(cfg['dir'], tag)
    os.makedirs(d, exist_ok=True)
    gen = dict(cfg['gen'], **extra)
    args = ['../tb_s5join', '-gIMG=../flash.bin', '-gOUTF=out.txt'] + \
           ['-g%s=%s' % (k, v) for k, v in gen.items()] + ['--ieee-asserts=disable']
    t0 = time.time()
    with open(os.path.join(d, 'run.log'), 'w') as f:
        subprocess.run(args, cwd=d, stdout=f, stderr=subprocess.STDOUT, timeout=cfg['wall'],
                       preexec_fn=fcpu_rtl.nostack)
    wall = time.time() - t0
    out = open(os.path.join(d, 'out.txt')).read().splitlines()
    lcd = open(os.path.join(d, 'out.txt.lcd')).read().splitlines()
    return out, lcd, d, wall


def parse(out):
    ev = []
    sm = {}
    stall = None
    for ln in out:
        f = ln.split()
        if f[0] == 'EV':
            ev.append((int(f[1]), f[2], f[3]))
        elif f[0] == 'SUM':
            k = 1
            pre = ''
            while k < len(f):
                if f[k] == 'after_done':
                    pre = 'a_'
                    k += 1
                    continue
                v = f[k + 1]
                sm[pre + f[k]] = int(v) if re.fullmatch(r'\d+', v) else v
                k += 2
        elif f[0] == 'STALL':
            stall = int(f[1])
    return ev, sm, stall


def reset_order(ev, fail):
    """the main CPU's /RESET against rst and the flash CPU's hold (EV lines in clock order)"""
    hold, rst, resn = '0', '1', '0'
    t_hold = None
    held_once = False
    for t, n, v in ev:
        if n == 'hold':
            hold = v
            if v == '1':
                t_hold = t
                held_once = True
        elif n == 'rst':
            rst = v
        elif n == 'reset_n':
            if v == '1' and (hold == '1' or rst == '1'):
                fail('the main CPU left /RESET at clock %d with the hold %s, rst %s' % (t, hold, rst))
            resn = v
        if hold == '1' and resn == '1' and t_hold is not None and t > t_hold + 2:
            fail('the main CPU not in /RESET %d clocks after the hold rose (clock %d)' % (t - t_hold, t_hold))
            t_hold = None
    # a hold still on at the end with /RESET high: the line above catches it only at a later event
    if hold == '1' and resn == '1':
        fail('the main CPU out of /RESET while the hold is on (at the end)')
    return held_once


def judge_j1(out, lcd, d, fail, full=False):
    ev, sm, stall = parse(out)
    if stall is not None:
        fail('stalled at clock %d' % stall)
    if not sm:
        fail('no SUM line (the run did not end)')
        return
    if sm['limit'] == 'true':
        fail('the run reached its limit (%d clocks) before its end (4 096 EPROM writes; jfull: done)' % sm['clocks'])
    if not reset_order(ev, fail):
        fail('the flash CPU never held the main CPU (its power-fail check at the start)')
    if any(ln.startswith('BADL2') for ln in lcd):
        fail('a line 2 text not of the flash CPU: %s' % lcd)
    # the hold released during the load (the boot follows the power-fail input): once, within HOLD_FALL_MAX of rst_cfg's end, /RESET behind it
    t_cfg = next((t for t, n, v in ev if n == 'rst_cfg' and v == '0'), None)
    rises = [t for t, n, v in ev if n == 'hold' and v == '1']
    falls = [t for t, n, v in ev if n == 'hold' and v == '0' and t > 0]
    if t_cfg is None:
        fail('rst_cfg never fell')
    elif not falls:
        fail('the hold never fell: the main CPU held through the load')
    else:
        if falls[0] - t_cfg > HOLD_FALL_MAX:
            fail('the hold fell %d clocks after rst_cfg\'s end (bound %d)' % (falls[0] - t_cfg, HOLD_FALL_MAX))
        if len(rises) != 1:
            fail('the hold rose %d times with the power-fail input high' % len(rises))
        if not any(n == 'reset_n' and v == '1' and t > falls[0] for t, n, v in ev):
            fail('the main CPU did not leave /RESET behind the hold\'s fall')
    l2 = [ln for ln in lcd if ln.startswith('L2 ')]
    if full:
        if sm['dones'] != 1:
            fail('%d dones (one wanted)' % sm['dones'])
        if sm['ep_writes'] != 0xE000:
            fail('%d EPROM port B writes, not the whole 2000-FFFF (57 344)' % sm['ep_writes'])
        l2 = [ln for ln in l2 if int(ln.split()[1]) < next(t for t, n, v in ev if n == 'done')] if sm['dones'] else l2
        if not l2:
            fail('no PROGRESS text on line 2 before done')
        # the numbered texts (the records): always a full template with two digits, never the template's "nn"
        # (a flicker of the template, which fw/boot avoids, would show here as a text ending in "nn")
        num = [ln for ln in l2 if ', id' in ln]
        badn = [ln for ln in num if not re.search(r'\d\d\s*$', ln)]
        if badn:
            fail('a numbered line 2 text without its number: %s' % badn[0])
    elif not l2 or sm['dones']:
        fail('no PROGRESS text on line 2 during the load (%d texts, %d dones)' % (len(l2), sm['dones']))
    imgs = fcpu_rtl.fixed_images()
    mrom, ep = imgs[0], imgs[1]
    got_m = open(os.path.join(d, 'mrom.bin'), 'rb').read()
    if got_m != mrom:
        bad = [i for i in range(len(mrom)) if got_m[i] != mrom[i]]
        fail('the mask ROM port writes differ from the image at %d places (first %04X)' % (len(bad), bad[0]))
    if not sm['mrom_writes_held'] or not sm['h_held']:
        fail('no mask ROM write / H while the main CPU was held (%d / %d)' % (sm['mrom_writes_held'], sm['h_held']))
    hr = open(os.path.join(d, 'hr.bin'), 'rb').read()
    if hr[:0x2000] != ep[:0x2000]:
        fail('the HyperRAM 110000-111FFF differs from the EPROM image 0000-1FFF')
    got_e = open(os.path.join(d, 'ep.bin'), 'rb').read()
    n = sm['ep_writes']
    if n == 0 or got_e[0x2000:0x2000 + n] != ep[0x2000:0x2000 + n]:
        fail('mem_eprom port B: %d writes, from 2000 on %s the image' % (n, 'not' if n else 'nothing like'))
    for k in ('hr_violations', 'flash_violations', 'flash_ndrop', 'flash_steps'):
        if sm[k]:
            fail('%s %d' % (k, sm[k]))
    return sm, ev


def judge_j2(out, lcd, d, fail, bound):
    ev, sm, stall = parse(out)
    if stall is not None:
        fail('stalled at clock %d' % stall)
    if not sm:
        fail('no SUM line')
        return
    if sm['dones'] != 1 or sm['limit'] == 'true':
        fail('dones %d, limit %s' % (sm['dones'], sm['limit']))
    reset_order(ev, fail)
    l2 = [ln[ln.index(' ', 3) + 1:].rstrip() for ln in lcd if ln.startswith('L2 ')]
    if any(ln.startswith('BADL2') for ln in lcd):
        fail('line 2 texts %s (one not of the flash CPU before done)' % l2)
    t_done = next((t for t, n, v in ev if n == 'done'), None)
    if t_done is not None and any(n == 'hold' and t > t_done for t, n, v in ev):
        fail('a hold behind done')
    if sm['a_mrom_writes']:
        fail('the flash CPU wrote the mask ROM %d times behind done (restarted)' % sm['a_mrom_writes'])
    if sm['a_cpu_reads'] < 100:
        fail('only %d CPU HyperRAM reads behind done' % sm['a_cpu_reads'])
    if sm['a_cpu_latency_max'] > bound[0] or sm['a_cpu_waits_max'] > bound[1]:
        fail('the CPU read: %d clocks, %d wait states (bound %d / %d)' % (sm['a_cpu_latency_max'],
             sm['a_cpu_waits_max'], bound[0], bound[1]))
    half = 2 ** (BLINK - 1)
    want = sm['clocks'] - (t_done or sm['clocks'])
    if t_done is None or not (sm['a_led_spacing_min'] == sm['a_led_spacing_max'] == half) or \
            sm['a_led_edges'] < (want - 4 * 3072) // half - 4:
        fail('the MIDI LED behind done: %d edges, spacing %s-%s (want an edge every %d clocks)' % (
             sm['a_led_edges'], sm['a_led_spacing_min'], sm['a_led_spacing_max'], half))
    if not any(n == 'failure' and v == '1' for t, n, v in ev):
        fail('the failure state never set')
    for k in ('hr_violations', 'flash_violations'):
        if sm[k]:
            fail('%s %d' % (k, sm[k]))
    return sm, ev


def lcd_of(name, tag='clean'):
    return open(os.path.join(RUNS[name]['dir'], tag, 'out.txt.lcd')).read().splitlines()


def check(name, extra, tag):
    out, lcd, d, wall = run(name, extra, tag)
    msgs = []
    fail = msgs.append
    if name in ('j1', 'j1old', 'jfull'):
        r = judge_j1(out, lcd, d, fail, full=name == 'jfull')
    else:
        r = judge_j2(out, lcd, d, fail, CPU_BUSY if name == 'j2busy' else CPU_IDLE)
    return msgs, r, wall


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('runs', nargs='*', default=['j1', 'j2busy', 'j2idle'])
    ap.add_argument('--plants', action='store_true')
    ap.add_argument('--no-build', action='store_true')
    a = ap.parse_args()
    if not a.no_build:
        build(a.runs)
    ok = True
    if not a.plants:
        for name in a.runs:
            msgs, r, wall = check(name, {}, 'clean')
            sm = r[0] if r else {}
            ev = r[1] if r else []
            fig = ''
            if sm and name in ('j1', 'jfull'):
                hold = [t for t, n, v in ev if n == 'hold']
                l2 = [ln for ln in lcd_of(name) if ln.startswith('L2 ')]
                fig = ('clocks %d; hold %s; mask ROM writes held %d / running %d, H held %d; EPROM writes %d; '
                       'HyperRAM transactions %d; line 2: %s' % (
                           sm['clocks'], hold, sm['mrom_writes_held'], sm['mrom_writes_running'], sm['h_held'],
                           sm['ep_writes'], sm['nv_transactions'], [' '.join(x.split()[1:]) for x in l2]))
            elif sm:
                t_done = next((t for t, n, v in ev if n == 'done'), 0)
                fig = ('done at clock %d; behind it: CPU reads %d, worst %d clocks / %d wait states, PCM requests %d, '
                       'LED edges %d (spacing %d-%d)' % (t_done, sm['a_cpu_reads'], sm['a_cpu_latency_max'],
                                                         sm['a_cpu_waits_max'], sm['a_pcm_requests'],
                                                         sm['a_led_edges'], sm['a_led_spacing_min'],
                                                         sm['a_led_spacing_max']))
            print('%s: %s (%.0f s) %s' % (name, 'PASS' if not msgs else 'FAIL: ' + '; '.join(msgs), wall, fig))
            ok = ok and not msgs
    else:
        for name, extra, what in PLANTS:
            if name not in a.runs:
                continue
            tag = 'plant_' + '_'.join('%s%d' % (k.lower(), v) for k, v in extra.items())
            msgs, r, wall = check(name, extra, tag)
            print('plant %s %s (%s): %s (%.0f s)%s' % (name, extra, what, 'fails, as it must' if msgs else 'MISSED',
                                                      wall, (': ' + msgs[0]) if msgs else ''))
            ok = ok and bool(msgs)
    print('s5join: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
