#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The boot path's gates (hdl/boot/README.md 6, 7). Every expectation comes from the documents and the image files,
never from a run.

  bootrun.py units     the unit benches (build/hdl/boot, ghdl-gcc -O2); `units-plants` their planted faults instead
                       (with the self-test; once, when a bench or its checker changes: docs/checks.md rule 3):
                         tb_boot_spi   the SPI master against the flash model: 6 154 bytes compared, the power-up case,
                                       the overrun; plants 1 (MISO one clock late), 2 (no STARTUPE2 preamble) (the
                                       SPI master is the flash CPU's; its file stays in hdl/boot)
                         tb_mrom       the core's internal ROM written through its second port (MROM_INIT false), read
                                       back through the RA port by a program in it; plant: the byte lanes swapped
                         tb_boot_bus   d550_bus's boot decode, the command channel, the card window from the flash
                                       CPU's card base and register, the store strobes, the hold register, the gate
                                       array's race; plants: the race's old rule (d550_ga FAULT 1), the hold removed,
                                       /EA not forced, the card window without the card base (d550_bus FAULT 1 - 3)
  bootrun.py boot [cases] [plants] [good]   the joined bench of stage 1 (build/hdl/stage1/sim/tb_stage1, make
                       stage1-sim) with the flash CPU's stand-in (tb_stage1's header); without a selection the cases and
                       the plants (check-hdl-stage1-boot):
                         good          the stand-in loads the images through the flash CPU's ports and reads them back
                                       (81 920 bytes, none wrong), PROGRESS on LCD line 2 (10 - 12, 45H, 46H: the two digits alone, 83H, the slots'
                                       repair 3BH, 3AH (digits alone), 21H, 14H, 20H, 3CH, FF), done,
                                       no fetch outside the boot ROM in boot mode, no HyperRAM write of the CPU's in
                                       boot mode, settings 02H / card 00H, the CPU in the monitor's code 2 ms behind
                                       done
                         cases         the loader for its reasons (CARD + COPY held; RESULT 3 - 7; STATUS bit 1) with
                                       both LCD lines and, for RESULT n = 3 - 7, F0 7D 42 0n F7 once on MIDI OUT (else
                                       nothing); CARD + COPY + another key: done; the failure state (STATUS bit 4): its
                                       LCD text (the 2 s behind it not simulated); RESULT 8: the failure state F,
                                       "boot error n" with its reason, D14 lit, F0 7D 42 0n F7 on MIDI OUT; the reboot
                                       pulse: a second boot to done
                         plants        stage1_core FAULT 8, 11, 16 (README 7): each must be caught by its check
  bootrun.py loader    the loader over MIDI on the same joined bench (the core's serial port and the real channel,
                       fcpu_chan, behind the stand-in), driven by model/tools/d550load.py, two simulations in parallel
                       (about 12 minutes):
                         lblock        RESULT 3 (no directory): the loader, its entry report F0 7D 42 03 F7; HELLO;
                                       a whole block (309 bytes back to
                                       back at 31 250 baud) through STAGE_WR, read back by STAGE_RD (its 299-byte answer):
                                       the page is the block; no receive error
                         lbad          a block with a wrong check byte: 40H, the stand-in takes no command; LOADER (20H):
                                       the stand-in's 01 passed back
                       (the rest of the loader's cases, the whole image and the class-1 breaks: hdl/boot/tools/ldtest.py)
  bootrun.py selftest  the plant verdicts on made-up runs (a crash, no verdict, another check: inconclusive; the expected
                       check: caught) and the static check; run first by `units-plants` and by `boot` with its plants
  bootrun.py static    every plant still applies to the source (its FAULT value tested where it plants, the lane plant's
                       line once): seconds, no simulation
A plant counts as caught only by its expected diagnostic (UNIT_CASES, PLANTS); a run that fails any other way is
inconclusive and fails the gate. Prints one line per case and "bootrun: N / N pass" (exit 1 on a failure). At most
three simulations of the joined bench run at a time."""
import os
import random
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import cpuroot  # noqa: E402  the CPU tree's place
W = os.path.join(ROOT, 'build', 'hdl', 'boot')
SIM = os.path.join(ROOT, 'build', 'hdl', 'stage1', 'sim')
B = os.path.join(ROOT, 'build', 'boot')
IROM = os.path.join(ROOT, 'roms', 'firmware', 'upd78312-irom.bin')
G = os.environ.get('GHDL', 'ghdl-gcc')


def sh(cmd, cwd=W):
    r = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f'bootrun: {cmd}\n{r.stdout[-3000:]}{r.stderr[-3000:]}')
    return r.stdout


def analyse(cmd, cwd=W):
    """ghdl -a: its own exit status decides; the output goes to ana.out and is shown without the known warnings"""
    r = subprocess.run(cmd + ' > ana.out 2>&1', cwd=cwd, shell=True)
    out = open(os.path.join(cwd, 'ana.out'), errors='replace').read()
    show = [ln for ln in out.splitlines() if not ('hides' in ln or 'Wshared' in ln or ln.startswith(' ')
                                                    or ln.lstrip().startswith('^'))]
    if show:
        print('\n'.join(show))
    if r.returncode:
        sys.exit(f'bootrun: ghdl -a failed (exit {r.returncode}), see {os.path.join(cwd, "ana.out")}')


def run(exe, gens=(), cwd=W):
    r = subprocess.run([exe, '--ieee-asserts=disable'] + [f'-g{g}' for g in gens], cwd=cwd, capture_output=True,
                       text=True)
    return r.stdout + r.stderr


def build_units(plants=True):
    os.makedirs(W, exist_ok=True)
    O = '-O2' if G == 'ghdl-gcc' else ''
    A = f'{G} -a {O} --std=08 -frelaxed --workdir=.'
    E = f'{G} -e {O} --std=08 -frelaxed --workdir=.'
    U, D, BT = cpuroot.cpu('hdl', 'upd78312', 'rtl'), f'{ROOT}/hdl/d550/rtl', f'{ROOT}/hdl/boot'
    sh('rm -f work-obj08.cf')
    analyse(f'{A} {U}/upd78312_tab_pkg.vhd {U}/upd78312_dp.vhd '
            f'{U}/upd78312_seq.vhd {U}/upd78312_biu.vhd {U}/upd78312_ic.vhd {U}/upd78312_sys.vhd {U}/upd78312_core.vhd '
            f'{D}/d550_pkg.vhd {D}/d550_bus.vhd {D}/d550_card.vhd {D}/d550_keys.vhd {D}/d550_ga.vhd '
            f'{BT}/rtl/boot_spi.vhd {BT}/tb/startupe2_cclk.vhd {ROOT}/hdl/flash_cpu/tb/fcpu_flash.vhd {BT}/tb/tb_boot_spi.vhd '
            f'{BT}/tb/tb_boot_bus.vhd {BT}/tb/tb_mrom.vhd')
    for t in ('tb_boot_spi', 'tb_boot_bus', 'tb_mrom'):
        sh(f'{E} {t}')
    if plants:
        # the planted fault of the mask ROM's port: the byte lanes swapped (a copy of the core)
        P = os.path.join(W, 'plant_lanes')
        os.makedirs(P, exist_ok=True)
        src = open(f'{U}/upd78312_core.vhd').read()
        good = 'mw_be <= (mrom_wa(0), not mrom_wa(0));'
        if good not in src:
            sys.exit('bootrun: the lane plant\'s line is not in upd78312_core.vhd')
        open(f'{P}/upd78312_core.vhd', 'w').write(src.replace(good, 'mw_be <= (not mrom_wa(0), mrom_wa(0));'))
        sh('rm -f work-obj08.cf', P)
        analyse(f'{A} {U}/upd78312_tab_pkg.vhd {U}/upd78312_dp.vhd '
                f'{U}/upd78312_seq.vhd {U}/upd78312_biu.vhd {U}/upd78312_ic.vhd {U}/upd78312_sys.vhd upd78312_core.vhd '
                f'{BT}/tb/tb_mrom.vhd', P)
        sh(f'{E} tb_mrom', P)
    # the images: 8 KiB of random bytes for the SPI bench; the mask ROM pattern = mrom_test.bin's program, random rest
    r = random.Random(5)
    open(f'{W}/spi.bin', 'wb').write(bytes(r.randrange(256) for _ in range(8192)))
    p = bytearray(open(f'{W}/mrom_test.bin', 'rb').read()[:0x2000])
    r = random.Random(7)
    for a in range(0x100, 0x2000):
        p[a] = r.randrange(256)
    open(f'{W}/mrom_pat.bin', 'wb').write(bytes(p))


# The unit plants' expected diagnostics: the bench's own FAIL line that README 7 names for each (the texts of the
# benches' runs of 2026-12-05). A plant is caught only if its bench ran to its final verdict line "<bench>: FAIL" and one
# of its FAIL lines holds that text; a run that ends otherwise (a crash, no verdict, another check) is inconclusive and
# fails the plant gate like a missed plant.
UNIT_CASES = [('tb_boot_spi', '', [], None, 'the SPI master against the flash model'),
              ('tb_boot_spi', '', ['FAULT=1'], 'byte 0: X', 'plant: MISO taken one clock behind SCK\'s fall'),
              ('tb_boot_spi', '', ['FAULT=2'], 'a READ at 40 us: 2 violations, expected 1',
               'plant: no preamble for STARTUPE2'),
              ('tb_mrom', '', [], None, 'the mask ROM\'s second port, read back through RA'),
              ('tb_mrom', 'plant_lanes', ['PAT=../mrom_pat.bin', 'EXT=../mrom_ext.bin'], 'the second port\'s word at',
               'plant: the byte lanes swapped'),
              ('tb_boot_bus', '', [], None, 'd550_bus boot decode, hold register, the race'),
              ('tb_boot_bus', '', ['GA_FAULT=1'], 'race, offset 27: 0 reports read',
               'plant: the read clears the first pending report (before the fix)'),
              ('tb_boot_bus', '', ['FAULT=1'], 'hold: the byte at the S (40H), taken 43', 'plant: the hold register removed'),
              ('tb_boot_bus', '', ['FAULT=2'], 'boot mode: /EA not low', 'plant: /EA not forced low in boot mode'),
              ('tb_boot_bus', '', ['FAULT=3'], 'card base 15H: write -> HyperRAM',
               'plant: the card window without the card base')]


def unit_verdict(exe, out, rc, expect):
    """a good case: 'pass' (its final line "<bench>: PASS", exit 0) or 'fail'; a plant: 'caught' (the final line
    "<bench>: FAIL" and a FAIL line with the expected text), 'MISSED' (the bench passed) or 'inconclusive: ...'"""
    lines = [ln for ln in out.splitlines() if ln.startswith(exe + ':')]
    last = lines[-1] if lines else ''
    if expect is None:
        return 'pass' if last == f'{exe}: PASS' and rc == 0 else 'fail'
    if last == f'{exe}: PASS':
        return 'MISSED'
    if last != f'{exe}: FAIL':
        return f'inconclusive: no final verdict (last line {last or "none"!r}, exit {rc})'
    if any(ln.startswith(f'{exe}: FAIL ') and expect in ln for ln in lines):
        return 'caught'
    first = next((ln for ln in lines if ln.startswith(f'{exe}: FAIL ')), 'no FAIL line')
    return f'inconclusive: failed, but not by the expected check ({first})'


def units(plants=False):
    """the good cases (make check-hdl-boot-units); with plants the planted faults and the verdicts' self-test instead
    (make check-hdl-boot-units-plants: once, when a bench or its checker changes, docs/checks.md rule 3)"""
    if plants and selftest():
        return 1
    t0 = time.time()
    build_units(plants)
    ok = 0
    cases = [c for c in UNIT_CASES if (c[3] is not None) == plants]
    for exe, sub, gens, expect, what in cases:
        cwd = os.path.join(W, sub) if sub else W
        r = subprocess.run([os.path.join(cwd, exe), '--ieee-asserts=disable'] + [f'-g{g}' for g in gens], cwd=cwd,
                           capture_output=True, text=True)
        out = r.stdout + r.stderr
        v = unit_verdict(exe, out, r.returncode, expect)
        good = v == ('pass' if expect is None else 'caught')
        ok += good
        lines = [ln for ln in out.splitlines() if ln.startswith(exe + ':')]
        detail = (lines[-2] if len(lines) > 1 else '') if expect is None else next((ln for ln in lines if expect in ln), v)
        print(f'{"ok  " if good else "BAD "} {what}: {exe} {" ".join(gens)} -> {v} ({detail})', flush=True)
    print(f'bootrun: units{" plants" if plants else ""} {ok} / {len(cases)} as expected ({time.time() - t0:.0f} s)')
    return 0 if ok == len(cases) and cases else 1


# ---- the joined bench -----------------------------------------------------------------------------------------------
class Sim:
    def __init__(self, gens, log):
        self.log = open(log, 'w', buffering=1)         # line-buffered: a run killed by its time-out keeps its log
        self.p = subprocess.Popen([os.path.join(SIM, 'tb_stage1'), '--ieee-asserts=disable-at-0'] +
                                  [f'-g{g}' for g in gens], cwd=SIM, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.log, text=True, bufsize=1)
        self.rx = []                                   # bytes from MIDI OUT (the bench's B lines)
        self.lp = {}                                   # the stand-in's LP lines: PROGRESS -> LCD line 2

    def cmd(self, c, kinds):
        self.p.stdin.write(c + '\n')
        self.p.stdin.flush()
        while True:
            ln = self.p.stdout.readline()
            if not ln:
                raise RuntimeError('the simulation ended (see ' + self.log.name + ')')
            self.log.write(ln)
            f = ln.split()
            if f and f[0] == 'B' and len(f) == 3:
                self.rx.append(int(f[2], 16))
            if f and f[0] == 'LP' and len(f) == 4:
                self.lp[f[2]] = bytes.fromhex(f[3])
            if f and f[0] in kinds:
                return f

    def query(self):
        self.p.stdin.write('Q\n')
        self.p.stdin.flush()
        sums = {}
        while True:
            ln = self.p.stdout.readline()
            if not ln:
                raise RuntimeError('the simulation ended')
            self.log.write(ln)
            f = ln.split()
            if f and f[0] == 'QEND':
                return sums
            if f and f[0] == 'SUM':
                sums[f[1]] = f[2:]

    def lcd(self):
        a = self.cmd('L', ('LCD1',))
        ln = self.p.stdout.readline()                  # LCD2 follows LCD1
        self.log.write(ln)
        return bytes.fromhex(a[1]), bytes.fromhex(ln.split()[1])

    def stop(self):
        self.p.terminate()
        self.p.wait()


def boot_sum(s):
    f = s.get('BOOT', [])
    return dict(zip(f[0::2], f[1::2]))


def gens(fault=0, extra=()):
    return [f'FAULT={fault}', f'MROMF={IROM}', f'EPROMF={B}/s1_eprom.bin', f'PCMAF={B}/s1_pcma.bin'] + list(extra)


def txt(b):
    return b.decode('latin-1').rstrip()


# The boot ROM's texts (fw/boot/boot.asm; hdl/boot/README.md 5): line 1 and 2 of each case
T_LOADER = 'D-550 loader: waiting for MIDI data'
REASONS = {'keys': '(CARD + COPY held at power-on)', 'nodir': '(no images in flash)',
           'req': '(requested by the firmware)'}
ERRS = {4: 'boot error 4: directory CRC', 5: 'boot error 5: bad dir. entry',
        6: 'boot error 6: image missing', 7: 'boot error 7: flash CRC', 8: 'boot error 8: RAM check'}
LDERRS = (4, 5, 6, 7)                                    # the boot's RESULT that enter the loader (with 3)
REASONS.update({f'e{n}': ERRS[n] for n in LDERRS})
LDCODE = {'nodir': 3, 'e4': 4, 'e5': 5, 'e6': 6, 'e7': 7}         # the loader's F0 7D 42 0n F7 on entry
PROG = {'11': 'flash CPU: loading the EPROM', '12': 'flash CPU: loading PCM A',
        '45': 'flash CPU: loading the records, id    05', '46': 'flash CPU: loading the records, id    06', '83': 'flash CPU: writing a record, id       03',
        '3B': 'flash CPU: slots to prepare: at most  80', '3A': 'flash CPU: slots to prepare: at most  78',
        '21': 'flash CPU: slots to prepare: at most  03', '14': 'flash CPU: working',
        '20': 'flash CPU: formatting the slot store', '3C': 'flash CPU: formatting the slot store',
        'FF': 'flash CPU: loaded'}


def run_case(name, fault=0):
    """one case of the joined bench; returns (name, list of failures, info, {'end', 'sums'})"""
    t0 = time.time()
    quick = ['SBLOAD=false', 'PHOLD=0']
    spec = {'good': ([], 'BD'), 'keys': (quick + ['KEYS=1'], 'BL'), 'keys3': (quick + ['KEYS=2'], 'BD'),
            'nodir': (quick + ['RESULT=3'], 'BL'), 'req': (quick + ['STX=2'], 'BL'),
            'ffail': (quick + ['STX=16'], 'BT'), 'reboot': (quick + ['SB=2'], 'BD'),
            'plant16': (['PHOLD=0'], 'BD')}
    for n in ERRS:
        spec[f'e{n}'] = (quick + [f'RESULT={n}'], 'BL' if n in LDERRS else 'BF')
    extra, want = spec[name]
    label = name if not fault else f'plant{fault}'
    sim = Sim(gens(fault, extra), os.path.join(SIM, f'boot_{label}.log'))
    bad, info, res = [], '', {'end': None, 'sums': {}}
    try:
        f = sim.cmd('B 30000' if name == 'ffail' else 'B 150000', ('BD', 'BF', 'BL', 'BX', 'BT'))
        res['end'] = f
        if name == 'good' and f[0] == 'BD':
            sim.cmd('R 2000', ('R',))
        if (want == 'BF' and f[0] == 'BF') or (name in LDCODE and f[0] == 'BL'):   # the report on MIDI OUT follows
            sim.cmd('R 3000', ('R',))                                            # LCD line 2: 5 bytes, 1.6 ms
        s = res['sums'] = boot_sum(sim.query())
        l1, l2 = sim.lcd()
        if f[0] != want:
            bad.append(f'the boot ended {" ".join(f)} (expected {want})')
        for k, v in (('fetch_bad', '0'), ('else', '0'), ('keyviol', '0')):
            if s.get(k) != v:
                bad.append(f'SUM BOOT {k} = {s.get(k)}, expected {v}')
        if name in ('good', 'plant16'):
            for k, v in (('checked', 'true'), ('bytes', '81920'), ('wrong', '0'), ('settings', '02'), ('card', '0')):
                if s.get(k) != v:
                    bad.append(f'SUM BOOT {k} = {s.get(k)}, expected {v}')
        if name == 'good':
            pc = int(s.get('pc', '0'), 16)
            if not 0x2000 <= pc < 0x2500:
                bad.append(f'2 ms behind done the PC is {pc:04X}H, not in the monitor (2000-24FF)')
            for p, t in PROG.items():
                if txt(sim.lp.get(p, b'')) != t:
                    bad.append(f'PROGRESS {p}: LCD line 2 {txt(sim.lp.get(p, b""))!r}, expected {t!r}')
            info = (f'done at {s.get("done_us")} us, the stand-in\'s first byte at {s.get("first_data_us")} us, '
                    f'{s.get("bytes")} bytes read back, PC {pc:04X}H; LCD 2 at FF: "{txt(sim.lp.get("FF", b""))}"')
        elif want == 'BL':
            if txt(l1) != T_LOADER or txt(l2) != REASONS[name]:
                bad.append(f'LCD "{txt(l1)}" / "{txt(l2)}", expected "{T_LOADER}" / "{REASONS[name]}"')
            if s.get('state') != '7':
                bad.append(f'state {s.get("state")}, expected 7')
            mw = [0xF0, 0x7D, 0x42, LDCODE[name], 0xF7] if name in LDCODE else []
            if sim.rx[:5] != mw:
                bad.append(f'MIDI OUT {bytes(sim.rx[:8]).hex(" ")}, expected {bytes(mw).hex(" ") or "nothing"}')
            info = f'loader at {f[1]} us: "{txt(l1)}" / "{txt(l2)}"; MIDI OUT {bytes(sim.rx[:5]).hex(" ") or "-"}'
        elif name == 'ffail':
            if txt(l2) != 'flash: saving failed, changes not saved' or s.get('state') != '3':
                bad.append(f'LCD 2 "{txt(l2)}", state {s.get("state")}: expected the failure state\'s text in state 3')
            info = f'at {f[1]} us: state {s.get("state")}, LCD 2 "{txt(l2)}" (done 2 s later: not simulated)'
        elif want == 'BF':
            n = int(name[1:])
            if f[0] == 'BF' and f[2] != f'{7 + n:X}':
                bad.append(f'failure state {f[2]}, expected {7 + n:X}')
            if txt(l2) != ERRS[n]:
                bad.append(f'LCD 2 "{txt(l2)}", expected "{ERRS[n]}"')
            if int(s.get('d14', 0)) < 1:
                bad.append('D14 not lit in the failure state')
            mw = [0xF0, 0x7D, 0x42, n, 0xF7]
            if sim.rx[:5] != mw:
                bad.append(f'MIDI OUT {bytes(sim.rx[:8]).hex(" ")}, expected {bytes(mw).hex(" ")}')
            info = f'state {f[2] if len(f) > 2 else "-"} at {f[1]} us; LCD 2 "{txt(l2)}"; MIDI OUT {bytes(sim.rx[:5]).hex(" ")}'
        elif name == 'keys3':
            info = f'done at {f[1]} us (a third key: not the loader)'
        elif name == 'reboot':
            if s.get('dones') != '2':
                bad.append(f'{s.get("dones")} dones, expected 2 (the reboot pulse: a second boot)')
            info = f'second done at {f[1]} us, dones {s.get("dones")}'
    except RuntimeError as e:
        bad.append(str(e))
        res['end'] = None
    sim.stop()
    return name, bad, info + f' ({time.time() - t0:.0f} s)', res


# The joined plants with their expected diagnostic (README 7): (fault, kind, what, the case it runs, the B line's kind,
# {SUM BOOT field: value or '>0'}). A plant is caught only if the bench answered its B command with that kind and its
# record shows the expected field: a simulation that ends (a crash), another end or another check is inconclusive.
PLANTS = [(8, 'boot mode', '/EA not forced low in boot mode (d550_bus)', 'keys3', ('BX',), {'fetch_bad': '>0'}),
          (11, 'boot ROM', 'the flash CPU\'s RESULT ignored (the boot ROM built with BOOTFAULT = 1)', 'e4', ('BD',), {}),
          (16, 'ports', 'mem_eprom\'s ports A and B crossed at the core (stage1_core)', 'plant16', ('BD',),
           {'wrong': '>0'})]


def plant_verdict(res, bad, end_want, sums_want):
    """'caught' / 'MISSED' / 'inconclusive: ...' of a joined plant from its run's B line and boot record"""
    if not bad:
        return 'MISSED'
    end, s = res['end'], res['sums']
    if end is None:
        return f'inconclusive: the simulation ended ({bad[-1]})'
    if tuple(end[0:1] + end[2:3]) != end_want:
        return f'inconclusive: the boot ended {" ".join(end)}, expected {" .. ".join(end_want)}'
    for k, v in sums_want.items():
        got = s.get(k)
        ok = (got is not None and got.lstrip('-').isdigit() and int(got) > 0) if v == '>0' else \
            (got in v if isinstance(v, tuple) else got == v)
        if not ok:
            return f'inconclusive: SUM BOOT {k} = {got}, expected {v}'
    return 'caught'


def selftest():
    """the plant verdicts on made-up runs (no simulation): a crash, no verdict, another check, the expected one;
    prints one line per case, returns the number of wrong verdicts"""
    bad = 0
    cases = [('a unit plant whose bench crashed (no lines)', unit_verdict('tb_x', 'ghdl: crash', 1, 'byte 0: X'),
              'inconclusive'),
             ('a unit plant failed by another check', unit_verdict('tb_x', 'tb_x: FAIL other\ntb_x: FAIL', 0, 'byte 0: X'),
              'inconclusive'),
             ('a unit plant failed by its check', unit_verdict('tb_x', 'tb_x: FAIL byte 0: X\ntb_x: FAIL', 0, 'byte 0: X'),
              'caught'),
             ('a unit plant that passes', unit_verdict('tb_x', 'tb_x: PASS', 0, 'byte 0: X'), 'MISSED'),
             ('a good bench cut short (no final PASS)', unit_verdict('tb_x', 'tb_x: 3 checks', 0, None), 'fail'),
             ('a joined plant whose simulation ended', plant_verdict({'end': None, 'sums': {}}, ['the simulation ended'],
                                                                    ('BX',), {'fetch_bad': '>0'}), 'inconclusive'),
             ('a joined plant ending in another boot check', plant_verdict(
                 {'end': ['BX', '11304'], 'sums': {'fetch_bad': '0', 'flash_viol': '1'}}, ['x'], ('BX',),
                 {'fetch_bad': '>0'}), 'inconclusive'),
             ('a joined plant ending in another failure state', plant_verdict(
                 {'end': ['BF', '61300', 'E'], 'sums': {}}, ['x'], ('BF', 'F'), {}), 'inconclusive'),
             ('a joined plant caught by its check', plant_verdict(
                 {'end': ['BX', '4136'], 'sums': {'fetch_bad': '1'}}, ['x'], ('BX',), {'fetch_bad': '>0'}), 'caught'),
             ('a joined plant that boots well', plant_verdict({'end': ['BD', '458700'], 'sums': {}}, [], ('BX',), {}),
              'MISSED')]
    for what, got, want in cases:
        ok = got.split(':')[0] == want
        bad += not ok
        print(f'bootrun selftest: {what}: {got} (want {want}): {"pass" if ok else "WRONG"}')
    bad += static()
    return bad


def static():
    """every plant still applies (no simulation): each FAULT / GA_FAULT / BOOTFAULT value the benches set is tested in
    the source it plants into, and the lane plant's line exists once; returns the number that do not"""
    import re
    src = lambda *p: open(os.path.join(ROOT, *p)).read()
    checks = [('boot_spi FAULT 1 / 2', src('hdl', 'boot', 'rtl', 'boot_spi.vhd'), (1, 2), 'FAULT'),
              ('d550_bus FAULT 1 - 3', src('hdl', 'd550', 'rtl', 'd550_bus.vhd'), (1, 2, 3), 'FAULT'),
              ('d550_ga FAULT 1', src('hdl', 'd550', 'rtl', 'd550_ga.vhd'), (1,), 'FAULT'),
              ('boot FAULT 11', src('hdl', 'boot', 'rtl', 'boot.vhd'), (11,), 'FAULT'),
              ('fw/boot BOOTFAULT', src('fw', 'boot', 'boot.asm'), (), 'BOOTFAULT')]
    bad = 0
    for what, text, vals, gen in checks:
        miss = [v for v in vals if not re.search(rf'\b{gen}\s*(=|/=)\s*{v}\b', text)] if vals else \
            ([] if gen in text else ['-'])
        bad += bool(miss)
        if miss:
            print(f'bootrun static: {what}: no test of {gen} = {miss} in the source: the plant no longer applies')
    lane = open(cpuroot.cpu('hdl', 'upd78312', 'rtl', 'upd78312_core.vhd')).read().count('mw_be <= (mrom_wa(0), not mrom_wa(0));')
    if lane != 1:
        bad += 1
        print(f'bootrun static: the lane plant\'s line occurs {lane} times in upd78312_core.vhd (must be once)')
    s1 = src('hdl', 'stage1', 'rtl', 'stage1_core.vhd')
    for f, *_ in PLANTS:
        if not re.search(rf'\bFAULT\s*(=|/=)\s*{f}\b', s1):
            bad += 1
            print(f'bootrun static: stage1_core does not test FAULT = {f}: the joined plant no longer applies')
    return bad


# ---- the loader over MIDI on the joined bench ---------------------------------------------------------------------
class RtlPort:
    """model/tools/d550load.py's transport on tb_stage1: write -> "S" (the bench sends the bytes back to back, no
    answer line), read_msg -> "W k tmo" (simulated time). The host script's time-outs are seconds (HELLO 2 s): on this
    bench (about 3 s wall per simulated ms) a lost answer would wait for hours, so every wait is capped at WAIT_CAP
    simulated seconds; a missing answer then ends the case with the host script's diagnosis"""
    WAIT_CAP = 0.3                                       # the longest answer here: STAGE_RD, about 0.1 s behind its request

    def __init__(self, sim):
        self.sim, self.rx, self.t, self.f7 = sim, bytearray(), 0.0, 0

    def clock(self):
        return self.t

    def write(self, b):
        for i in range(0, len(b), 64):
            self.sim.p.stdin.write('S ' + ' '.join(f'{x:02X}' for x in b[i:i + 64]) + '\n')
        self.sim.p.stdin.flush()

    def take(self):
        if 0xF7 in self.rx:
            j = self.rx.index(0xF7) + 1
            m, self.rx = bytes(self.rx[:j]), self.rx[j:]
            i = m.rfind(b'\xf0')
            return m[i:] if i >= 0 else m
        return None

    def read_msg(self, timeout):
        m = self.take()
        if m is not None:
            return m
        n0 = len(self.sim.rx)
        timeout = min(timeout, self.WAIT_CAP)
        f = self.sim.cmd(f'W {self.f7 + 1} {timeout * 1e6:.0f}', ('D', 'T'))
        self.t = int(f[1]) / 1e6
        new = self.sim.rx[n0:]
        self.rx += bytes(new)
        self.f7 += sum(1 for b in new if b == 0xF7)
        return self.take() or b''


def run_loader(name):
    sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
    import d550load as dl
    t0 = time.time()
    sim = Sim(gens(0, ['SBLOAD=false', 'PHOLD=0', 'RESULT=3']), os.path.join(SIM, f'loader_{name}.log'))
    bad, info = [], ''
    try:
        f = sim.cmd('B 150000', ('BD', 'BF', 'BL', 'BX', 'BT'))
        if f[0] != 'BL':
            bad.append(f'the boot ended {" ".join(f)}, expected the loader')
        say = lambda m: print(f'  {name}: {m} ({time.time() - t0:.0f} s)', flush=True)
        say(f'{" ".join(f)}')
        port = RtlPort(sim)
        # the entry report (F0 7D 42 03 F7) before the first request: a request that arrives while the boot ROM sends
        # it is lost (an overrun of its first bytes: no F0, no answer) and the host repeats it after its time-out
        # (class 2, hdl/boot/README.md 4.1); the bench sends the first request right at the loader's LCD write, inside
        # that window, so it waits for the report as a host that listens first would
        rep_ = port.read_msg(0.02)
        say(f'entry report {rep_.hex(" ") or "none"}')
        if rep_ != b'\xf0\x7d\x42\x03\xf7':
            bad.append(f'the entry report {rep_.hex(" ") or "missing"}, expected f0 7d 42 03 f7')
        ld = dl.Loader(port, tries=1, log=say)
        blk = bytes(random.Random(31).randrange(256) for _ in range(256))
        if name == 'lblock':
            h = ld.hello()
            if (h['version'], h['reason'], h['boot'], h['settings']) != (1, 2, 3, 2):
                bad.append(f'HELLO {h}')
            say(f'HELLO {h}')
            ld.cmd(dl.C_STAGE_WR, args=b'\x05\x00', buf=blk)
            say('STAGE_WR answered')
            back = ld.cmd(dl.C_STAGE_RD, args=b'\x05\x00', want=32)[2]
            if back != blk:
                bad.append(f'page 5 read back: {sum(a != b for a, b in zip(back, blk))} of 256 bytes differ')
            info = f'HELLO {h}; a block through STAGE_WR and STAGE_RD'
        else:
            m = bytearray(dl.request(9, dl.C_STAGE_WR, b'\x05\x00', blk))
            m[-3] ^= 1
            port.write(bytes(m))
            a = dl.parse_answer(port.read_msg(2))
            say(f'answer {a and a[:4]}')
            if not a or a[2] != 0x40:
                bad.append(f'a wrong check byte: answer {a and a[:4]}, expected res 40')
            res = ld.cmd(0x20, ok=(1,))[0]
            info = f'wrong check: res {a and a[2]:02X}; LOADER: RESULT {res:02X}'
        s = boot_sum(sim.query())
        l1, l2 = sim.lcd()
        info += f'; LCD "{txt(l1)}" / "{txt(l2)}"'
        for k, v in (('fetch_bad', '0'), ('else', '0'), ('keyviol', '0')):
            if s.get(k) != v:
                bad.append(f'SUM BOOT {k} = {s.get(k)}, expected {v}')
    except (RuntimeError, dl.LoaderError) as e:
        bad.append(str(e))
    sim.stop()
    return name, bad, info + f' ({time.time() - t0:.0f} s)'


def loader():
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.time()
    with ThreadPoolExecutor(min(2, max(1, int(os.environ.get('BOOTRUN_JOBS', '2'))))) as ex:   # BOOTRUN_JOBS: fewer
        res = list(ex.map(run_loader, ('lblock', 'lbad')))
    for name, bad, info in res:
        print(f'{"ok  " if not bad else "BAD "} {name}: {info}' + ''.join(f'\n     FAIL {b}' for b in bad), flush=True)
    n = sum(not b for _, b, _ in res)
    print(f'bootrun: loader {n} / {len(res)} as expected ({time.time() - t0:.0f} s)')
    return 0 if n == len(res) else 1


def boot(sel=None):
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.time()
    res = []
    if (not sel or 'plants' in sel) and selftest():
        return 1
    jobs = []
    if sel and 'good' in sel:
        jobs.append(('good', 0))
    if not sel or 'cases' in sel:
        jobs += [(c, 0) for c in ('good', 'keys', 'keys3', 'nodir', 'req', 'ffail', 'reboot')
                 if (c, 0) not in jobs] + [(f'e{n}', 0) for n in ERRS]
    if not sel or 'plants' in sel:
        jobs += [(case, f) for f, _, _, case, _, _ in PLANTS]
    # at most three simulations at a time; BOOTRUN_JOBS sets fewer (a shared compute host's process budget)
    with ThreadPoolExecutor(max(1, int(os.environ.get('BOOTRUN_JOBS', '3')))) as ex:
        futs = [ex.submit(run_case, c, f) for c, f in jobs]
        for (c, f), fu in zip(jobs, futs):
            name, bad, info, r = fu.result()
            if not f:
                res.append(not bad)
                print(f'{"ok  " if not bad else "BAD "} {name}: {info}' + ''.join(f'\n     FAIL {b}' for b in bad),
                      flush=True)
            else:
                p = next(p for p in PLANTS if p[0] == f)
                v = plant_verdict(r, bad, p[4], p[5])
                res.append(v == 'caught')
                print(f'{"ok  " if v == "caught" else "BAD "} plant {f} ({p[1]}: {p[2]}): {v} '
                      f'by: {bad[0] if bad else "-"} ({info})', flush=True)
    print(f'bootrun: boot {sum(res)} / {len(res)} as expected ({time.time() - t0:.0f} s)')
    return 0 if all(res) else 1


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['units']:
        sys.exit(units())
    if a[:1] == ['units-plants']:
        sys.exit(units(plants=True))
    if a[:1] == ['boot']:
        sys.exit(boot(a[1:]))
    if a[:1] == ['loader']:
        sys.exit(loader())
    if a[:1] == ['selftest']:
        sys.exit(1 if selftest() else 0)
    if a[:1] == ['static']:
        n = static()
        print(f'bootrun static: {"every plant still applies" if not n else f"{n} plant(s) no longer apply"}')
        sys.exit(1 if n else 0)
    sys.exit(__doc__)
