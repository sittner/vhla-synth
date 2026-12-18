#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The first-stage top level's host test (hdl/stage1/README.md 9): one judge for the board and for the joined
simulation. It speaks the monitor's protocol through fw/remon/remon.py (imported: encode, decode, the Monitor class
and its requests), on one of two links:

  stage1test.py --port /dev/ttyUSB0 [--soak N]      the board (pyserial, 31 250 baud 8N1; load the design first)
  stage1test.py --sim [--fault F] [--quick]          build/hdl/stage1/sim/tb_stage1 through stdin / stdout (tb_stage1.vhd's
                                                     protocol); the bench's own checks come back as SUM lines and are
                                                     judged here too

What it checks (each a counted check; a difference is printed and the exit status is 1):
  the boot (stage 1b: hdl/boot): in the simulation the bench's SUM BOOT (done once, the flash CPU stand-in's 81 920
  bytes read back through the ports equal to the image files, no fetch outside the boot ROM in boot mode, no HyperRAM
  write of the CPU's in boot mode) and the time from time 0 to
  done and from done to the hello (the monitor's own LCD wait); on both links the boot's registers FD20-FD27 (the time
  to done; the boot block's state 6, settings 02H and card register 00H (the flash CPU's; on the bench its stand-in's), read live when
  the check runs: a register cleared after done fails it);
  hello (simulation; on the board only with --hello: it comes at configuration), ping and the version (remon.asm's
  MONVER); the test registers FD00-FD1F (stage1_test: 'S1', HyperRAM ready, boot done, ID0 0C83H, CR0 8FFFH, no
  error); the EPROM (2000H ..., the bank-4 window at 8000H) against build/remon/remon.bin; the mask ROM (/EA high
  through the P0.4 net): on the board the whole 8 KiB with the CRC fw/remon/README.md gives (9564903f), in the
  simulation the first and the last 256 bytes against the image; the work RAM (patterns); the reverb word port's
  handshake through poke (INT2 into P2.2, F9BF 02H; a word of even parity: a resend request, F9BF 01H); the HyperRAM
  windows through d550_bus with the routine tools/s1hyper.asm (tone RAM low / high, card low / high, the EPROM's low
  8 KiB with /EA low against the test pattern the flash image's EPROM holds there, the card's status byte), the card unmounted (stores dropped, FFH),
  mounted and writable, read only; each with the PCM traffic off, on and worst case: the routine's mismatches, the
  test block's PCM flags and largest latencies (word 1 <= 37, word 2 <= 50 clocks: hdl/hyperram/README.md 3.6;
  deadlines 74 / 73: docs/system.md 7.8), the CPU's wait states per HyperRAM read (0 .. 3: 7.8; none with the traffic
  off), the counts of HyperRAM reads and writes, the CPU's largest answer time (<= 63 clocks); an LCD text through the
  gate array, then INT2 / F9BF as the monitor sees them (P2.2 low, F9BF 04H, 00H, P2.2 high).
"""
import argparse
import os
import random
import subprocess
import sys
import time
import zlib

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import cpuroot  # noqa: E402  the CPU tree's place
sys.path.insert(0, cpuroot.cpu('fw', 'remon'))
import remon  # noqa: E402  (the monitor's protocol: encode, decode, messages, reply_len, Monitor, MonError)

IMAGE = os.path.join(ROOT, 'build', 'remon', 'remon.bin')
IROM = os.path.join(ROOT, 'roms', 'firmware', 'upd78312-irom.bin')
PROG = os.path.join(ROOT, 'build', 'hdl', 'stage1', 's1hyper.bin')
SIMDIR = os.path.join(ROOT, 'build', 'hdl', 'stage1', 'sim')
BOOTD = os.path.join(ROOT, 'build', 'boot')
FLASH_GENS = [f'MROMF={IROM}', f'EPROMF={BOOTD}/s1_eprom.bin',
              f'PCMAF={BOOTD}/s1_pcma.bin']      # the images the bench's flash CPU stand-in loads (tb_stage1)
SETTINGS = 0x02                                  # the stand-in's settings (tb_stage1); on the board the flash's
PARM, SRC, STAT, EPL, CODE = 0xC400, 0xC408, 0xC5FF, 0xC600, 0xC000
EXIC1 = 0xFFCA                                   # INTE1's control register (bit 7 EXIF1; 47H: masked, level 7)
LINE1 = 'D-550 FPGA stage 1: remon on CPU+GA+HRAM'


def monver():
    for ln in open(cpuroot.cpu('fw', 'remon', 'remon.asm')):
        if ln.startswith('MONVER'):
            return int(ln.split()[2].rstrip('hH'), 16)


def fpat(b):
    """the test pattern (hdl/stage1/tools/s1images.py, stage1_test's PCM checker): HyperRAM byte address b, w = b / 2"""
    w = b >> 1
    return (w & 0xFF) ^ 0xA5 if b % 2 == 0 else ((w >> 8) + (w & 0xFF) + 0x3C) & 0xFF


# ---- links --------------------------------------------------------------------------------------------------------------
class SerialLink:
    """the board: a 3.3 V USB serial adapter at 31 250 baud on J2-1 (RxD) / J2-2 (TxD)"""

    def __init__(self, port, timeout=2.0):
        import serial
        self.s = serial.Serial(port, 31250, timeout=0.02)
        self.timeout, self.buf = timeout, b''

    def read_msg(self, timeout):
        end = time.time() + timeout
        while True:
            for m in remon.messages(self.buf):
                self.buf = self.buf[self.buf.find(m) + len(m):]
                d = remon.decode(m)
                if d:
                    return d
            if time.time() > end:
                return None
            self.buf += self.s.read(256)

    def xfer(self, reqs):
        out = []
        for r in reqs:
            self.s.write(r)
            n, extra = remon.reply_len(r)
            d = self.read_msg(self.timeout + extra + (len(r) + n) * 320e-6)
            if d is None:
                raise remon.MonError('no reply (adapter TXD -> J2-1, RXD <- J2-2, 31 250 baud; is the bitstream loaded?)')
            out.append(d)
        return out

    def hello(self, timeout):
        return self.read_msg(timeout)


class SimLink:
    """the joined simulation (tb_stage1): the bytes go out on RxD at 31 250 baud in simulated time"""

    def __init__(self, gens, log):
        self.log = open(log, 'w')
        self.p = subprocess.Popen([os.path.join(SIMDIR, 'tb_stage1'), '--ieee-asserts=disable-at-0'] +
                                  [f'-g{g}' for g in gens], cwd=SIMDIR, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.log, text=True, bufsize=1)
        self.rx, self.f7, self.t_us, self.sums = bytearray(), 0, 0, {}

    def _send(self, line):
        self.p.stdin.write(line + '\n')
        self.p.stdin.flush()

    def _until(self, kinds):
        while True:
            ln = self.p.stdout.readline()
            if not ln:
                raise remon.MonError('the simulation ended (see ' + self.log.name + ')')
            self.log.write(ln)
            f = ln.split()
            if not f:
                continue
            if f[0] in ('B', 'X'):
                self.rx.append(int(f[2], 16))
                self.t_us = int(f[1])
            elif f[0] in kinds:
                return f

    def run(self, k, tmo_us):
        f = self._until_after(f'W {k} {int(tmo_us)}', ('D', 'T'))
        self.t_us = int(f[1])
        return f[0] == 'D'

    def _until_after(self, cmd, kinds):
        self._send(cmd)
        return self._until(kinds)

    def _next_msg(self):
        for m in remon.messages(bytes(self.rx)):
            self.rx = self.rx[bytes(self.rx).find(m) + len(m):]
            return remon.decode(m)
        return None

    def xfer(self, reqs):
        out = []
        for r in reqs:
            n, extra = remon.reply_len(r)
            self._send('S ' + ' '.join(f'{b:02X}' for b in r))
            self.f7 += 1
            if not self.run(self.f7, (len(r) + n) * 320 + extra * 1e6 + 30000):
                raise remon.MonError(f'no reply in the simulation by {self.t_us} us')
            d = self._next_msg()
            if d is None:
                raise remon.MonError('a reply that is not a monitor message')
            out.append(d)
        return out

    def hello(self, timeout):
        self.f7 += 1
        if not self.run(self.f7, timeout * 1e6):
            return None
        return self._next_msg()

    def boot(self, tmo_us):
        """run until the boot ends (tb_stage1's B: done, a failure state, a failed boot check, or the time out)"""
        f = self._until_after(f'B {int(tmo_us)}', ('BD', 'BF', 'BX', 'BT'))
        self.t_us = int(f[1])
        return f

    def idle(self, us):
        """run for us microseconds (the bench's R)"""
        f = self._until_after(f'R {int(us)}', ('R',))
        self.t_us = int(f[1])

    def lcd(self):
        self._send('L')
        a = self._until(('LCD1',))
        b = self._until(('LCD2',))
        return bytes.fromhex(a[1]), bytes.fromhex(b[1])

    def query(self):
        self._send('Q')
        sums = {}
        while True:
            f = self._until(('SUM', 'QEND'))
            if f[0] == 'QEND':
                return sums
            sums[f[1]] = f[2:]

    def stop(self):
        self.p.terminate()
        self.p.wait()

    def end(self):
        self._send('E')
        while True:
            ln = self.p.stdout.readline()
            if not ln:
                break
            self.log.write(ln)
            f = ln.split()
            if f and f[0] == 'SUM':
                self.sums[f[1]] = f[2:]
            if f and f[0] == 'END':
                break
        self.p.wait(timeout=60)
        return self.sums


# ---- the test --------------------------------------------------------------------------------------------------------
class Stop(Exception):
    pass


T_LAST = [time.time()]


def phase(name, link=None):
    """the wall time of the part that just ended (README 7.2's table of where a run's time goes)"""
    t = time.time()
    sim_t = f', simulated to {link.t_us} us' if isinstance(link, SimLink) else ''
    print(f'time: {name} {t - T_LAST[0]:.0f} s{sim_t}', flush=True)
    T_LAST[0] = t


class Judge:
    def __init__(self, stop=False):
        self.n = self.bad = 0
        self.stop = stop                 # end at the first failing check (the planted faults' runs)

    def check(self, ok, what):
        self.n += 1
        if not ok:
            self.bad += 1
            print(f'  FAIL {what}', flush=True)
            if self.stop:
                raise Stop()
        return ok


def regs(mon):
    r = mon.read(0xFD00, 32, block=32)
    h = [r[16 + 2 * i] | r[17 + 2 * i] << 8 for i in range(6)]
    return dict(id=r[0:2], mode=r[2], st=r[4], card=r[5], max1=r[6], max2=r[7],
                pairs=r[8] | r[9] << 8 | r[10] << 16, derr=r[11], miss=r[12], oerr=r[13], cr0=r[14] << 8 | r[15],
                hist=h[0:5], writes=h[5], cmax=r[28], id0=r[30] << 8 | r[31])


def hyper(mon, J, rnd, n, loops, mode, card, label, off=None, expect_old=None):
    """one run of s1hyper with the traffic in mode, the card register as card; returns the source bytes, the wait
    histogram and the offset"""
    # (the offset below 2000H: the same offset reads the EPROM's 0000-1FFF with /EA low)
    off = off if off is not None else rnd.randrange(0, 0x2000 - n)
    src = bytes(rnd.randrange(256) for _ in range(n))
    # FD02 the mode, FD03 01H: clear the counters and the sticky flags, FD04 (read only), FD05 the card register
    mon.write(0xFD02, [mode, 1, 0, card])
    mon.write(PARM, bytes([n, off & 255, off >> 8, loops, 0, 0, 0, 0]) + src, block=256)
    a, x = mon.call(CODE)
    # the expected mismatches: tone RAM never; the card windows when no image is mounted (the window reads FFH) or a
    # read-only image keeps the old bytes (expect_old: the source of the last writable run, same offset)
    exp = 0
    for k, xk in ((2, 0x88), (3, 0xC8)):
        for i in range(n):
            want = src[i] ^ xk
            got = 0xFF if not card & 1 else (want if card & 2 else expect_old[i] ^ xk)
            exp += want != got
    exp = min(exp * loops, 255)
    rg = regs(mon)
    d = mon.read(STAT, n + 1, block=256)
    status, epl = d[0], d[1:]
    st_exp = 0xF8 if not card & 1 else 0xFC | 2 | (card >> 1 & 1)
    hs = rg['hist']
    reads = (4 if card & 1 else 2) * n * loops + n          # an unmounted card's window is no HyperRAM access
    writes = 4 * n * loops if card == 3 else 2 * n * loops
    print(f'  {label}: mode {mode} card {card:02X} offset {off:04X} n {n} loops {loops}: mismatches {a} '
          f'(expected {exp}); waits {hs[0]} / {hs[1]} / {hs[2]} / {hs[3]} / {hs[4]}+; writes {rg["writes"]}; CPU answer '
          f'<= {rg["cmax"]} clocks; PCM pairs {rg["pairs"]}, word 1 <= {rg["max1"]}, word 2 <= {rg["max2"]} clocks; '
          f'status {rg["st"]:02X}', flush=True)
    J.check(a == exp and x == 0, f'{label}: the routine counted {a} mismatches, expected {exp}')
    J.check(list(epl) == [fpat(0x110000 + off + i) for i in range(n)],
            f'{label}: the EPROM\'s 0000-1FFF with /EA low (HyperRAM 110000H) differs from the test pattern')
    J.check(status == st_exp, f'{label}: the card\'s status byte {status:02X}, expected {st_exp:02X}')
    J.check(sum(hs) == reads, f'{label}: {sum(hs)} HyperRAM reads counted, expected {reads}')
    J.check(rg['writes'] == writes, f'{label}: {rg["writes"]} HyperRAM writes counted, expected {writes}')
    J.check(hs[4] == 0, f'{label}: {hs[4]} reads with 4 or more wait states (docs/system.md 7.8: 3 at most)')
    if mode == 0:
        J.check(hs[0] == reads, f'{label}: wait states with the traffic off (7.8: a read alone has none)')
    J.check(rg['cmax'] <= 63, f'{label}: the CPU\'s answer time {rg["cmax"]} clocks > 63 (7.8)')
    if mode == 2 and n * loops >= 64:
        # (the volume's check: the board's runs and the old long simulation; with 4 bytes the case may not come up)
        # the arbiter's order (PCM before CPU, 7.8): with every pair two single reads some CPU read waits behind both
        # (15 + 15 + 19 clocks); served first, a CPU read waits behind one transaction in progress at the most
        # (16 + 19 = 35: hdl/hyperram/README.md 3.6)
        J.check(rg['cmax'] > 35, f'{label}: no CPU read waited behind two transactions (answer <= {rg["cmax"]} '
                'clocks): the PCM is not served before the CPU')
    J.check(rg['st'] & 0x3F == 0x03, f'{label}: the test block\'s status {rg["st"]:02X} (ready, boot done, no error)')
    J.check(rg['derr'] == 0 and rg['miss'] == 0 and rg['oerr'] == 0,
            f'{label}: PCM data errors {rg["derr"]}, deadline misses {rg["miss"]}, order errors {rg["oerr"]}')
    if mode:
        J.check(rg['pairs'] > 1000, f'{label}: only {rg["pairs"]} PCM pairs answered')
        J.check(rg['max1'] <= 37 and rg['max2'] <= 50,
                f'{label}: PCM latency word 1 {rg["max1"]} (<= 37), word 2 {rg["max2"]} (<= 50) clocks')
    else:
        J.check(rg['pairs'] == 0, f'{label}: {rg["pairs"]} PCM pairs with the traffic off')
    return src, hs, off


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--port', help='the board\'s serial adapter (e.g. /dev/ttyUSB0)')
    ap.add_argument('--sim', action='store_true', help='the joined simulation (make stage1-sim builds it)')
    ap.add_argument('--fault', type=int, default=0, help='with --sim: a planted fault (README 7.3)')
    ap.add_argument('--gen', action='append', default=[], help='with --sim: another generic NAME=VALUE')
    ap.add_argument('--log', default=os.path.join(SIMDIR, 'stage1test.log'))
    ap.add_argument('--hello', action='store_true', help='on the board: wait for the hello (load the bitstream after the start)')
    ap.add_argument('--soak', type=int, default=0, help='on the board: this many more HyperRAM runs with random modes')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--stop', action='store_true', help='end at the first failing check (the planted faults)')
    a = ap.parse_args()
    if bool(a.port) == bool(a.sim):
        ap.error('--port or --sim')
    rnd = random.Random(a.seed)
    J = Judge(a.stop)
    t0 = time.time()
    img = open(IMAGE, 'rb').read()
    irom = open(IROM, 'rb').read()
    prog = open(PROG, 'rb').read().rstrip(b'\0')
    ver = monver()
    sim = a.sim
    link = SimLink([f'FAULT={a.fault}'] + FLASH_GENS + a.gen, a.log) if sim else SerialLink(a.port)
    mon = remon.Monitor(link)
    # the simulation runs the minimal set (README 7.1: each kind of access once, every bench monitor armed; the volume
    # is the board's): 4 bytes per window, one loop, one HyperRAM run (traffic worst case, card writable)
    n, loops = (4, 1) if sim else (200, 8)
    hsum = None
    try:
        # ---- the hello, the bench's checks of the start (simulation), ping, the test registers
        if sim:
            # the boot first: done by 500 ms (458.7 ms measured, hdl/boot/README.md 6), else the run ends here (a planted fault in the boot path, or a failure
            # state: the hello cannot come)
            f = link.boot(500000)
            J.check(f[0] == 'BD', f'the boot: {" ".join(f)} (expected done by 500 ms)')
            if f[0] != 'BD':
                raise remon.MonError('no boot')
            phase('boot to done', link)
            link.idle(100)                               # the bench's boot record takes done at the next clock edge
            bench(J, link.query(), None)                 # the crystal enable, the LCD pins (the boot's own sends)
        if sim or a.hello:
            h = link.hello(0.3 if sim else 30)
            J.check(h == (0x40, bytes([ver])), f'the hello at reset: {h}')
            print(f'hello: {h}' + (f' at {link.t_us} us' if sim else ''), flush=True)
            phase('done to the hello', link)
        if sim:
            q = link.query()
            bench(J, q, None)
            # the boot: done by 500 ms (docs/system.md 7.4 expects seconds for 700 KiB; this image is 80 KiB), the hello
            # 240 - 270 ms behind it (the monitor's own LCD wait and init: 252.3 ms behind /RESET in stage 1a)
            bt = dict(zip(q.get('BOOT', [])[0::2], q.get('BOOT', [])[1::2]))
            done = int(bt.get('done_us', 0))
            print(f'boot: done at {done} us, the hello {link.t_us - done} us behind it', flush=True)
            J.check(0 < done <= 500000, f'the boot\'s done at {done} us (by 500 000)')
            J.check(240000 <= link.t_us - done <= 270000, f'the hello {link.t_us - done} us behind done (240 - 270 ms)')
        # the boot's registers (stage1_test FD20-FD27)
        b = mon.read(0xFD20, 8)
        frames = b[0] | b[1] << 8 | b[2] << 16
        print(f'boot registers: {frames} frames to done ({frames * 31.25 / 1000:.1f} ms), card {b[3]:02X}, settings '
              f'{b[4]:02X}, state {b[5]:X}, {bytes(b[6:8])!r}', flush=True)
        J.check(b[6:8] == bytes([0x42, 0x01]), f'FD26 / FD27 {bytes(b[6:8])!r}: not the boot registers')
        J.check(b[5] == 6 and b[4] == SETTINGS and b[3] == 0,
                f'the boot\'s state {b[5]:X} (6: done), settings {b[4]:02X} ({SETTINGS:02X}), card {b[3]:02X} (00H)')
        if sim:
            J.check(abs(frames * 31.25 - done) <= 64, f'the boot time {frames} frames against done at {done} us')
        v = mon.ping()
        J.check(v == ver, f'ping: version {v}, expected {ver}')
        rg = regs(mon)
        print(f'test registers: {bytes(rg["id"])!r} status {rg["st"]:02X} ID0 {rg["id0"]:04X} CR0 {rg["cr0"]:04X}', flush=True)
        J.check(rg['id'] == b'S1', 'FD00 / FD01: not the stage-1 test registers')
        J.check(rg['st'] & 0x07 == 0x03, f'status {rg["st"]:02X}: HyperRAM ready, boot done, no controller error')
        J.check(rg['id0'] == 0x0C83 and rg['cr0'] == 0x8FFF, f'ID0 {rg["id0"]:04X} (0C83H), CR0 {rg["cr0"]:04X} (8FFFH)')
        # ---- INT2 and F9BF as the monitor's start left them (simulation, or a fresh board: the LCD init's report)
        p2 = mon.read(0xFF02, 1)[0]
        f1 = mon.read(0xF9BF, 1)[0]
        f2 = mon.read(0xF9BF, 1)[0]
        p2b = mon.read(0xFF02, 1)[0]
        e0 = mon.read(EXIC1, 1)[0]
        print(f'after the start: P2 {p2:02X}, F9BF {f1:02X} then {f2:02X}, P2 {p2b:02X}, EXIC1 {e0:02X}', flush=True)
        if sim:
            J.check(e0 & 0x80 == 0x80, f'EXIC1 {e0:02X}: the LCD init\'s report did not set EXIF1 (INTE1\'s edge)')
        if sim:
            J.check(p2 & 4 == 0 and f1 == 0x04, 'the LCD init\'s report: P2.2 low, F9BF 04H')
        J.check(f2 == 0x00 and p2b & 4 == 4, 'F9BF read: no report left, INT2 (P2.2) high')
        phase('ping, boot and test registers, INT2 after the start', link)
        # ---- the HyperRAM windows (the routine s1hyper), the card register, the PCM traffic
        mon.write(CODE, prog, block=256)
        J.check(mon.read(CODE, 16) == prog[:16], 'the routine s1hyper in the work RAM')
        hsum = [0] * 5
        if sim:
            src, hs, off = hyper(mon, J, rnd, n, loops, 2, 0x03, 'traffic worst case')
            hsum = [p + q for p, q in zip(hsum, hs)]
        else:
            src, hs, off = hyper(mon, J, rnd, n, loops, 0, 0x00, 'card unmounted')
            hsum = [p + q for p, q in zip(hsum, hs)]
            for mode, label in ((2, 'traffic worst case'), (1, 'traffic on'), (0, 'traffic off')):
                src, hs, off = hyper(mon, J, rnd, n, loops, mode, 0x03, label)
                hsum = [p + q for p, q in zip(hsum, hs)]
            # read only: the card keeps the last writable run's bytes at the same offset, its stores are dropped
            src, hs, off = hyper(mon, J, rnd, n, loops, 1, 0x01, 'card read only', off=off, expect_old=src)
            hsum = [p + q for p, q in zip(hsum, hs)]
        for i in range(a.soak):
            src, hs, off = hyper(mon, J, rnd, n, loops, rnd.choice((1, 2)), 0x03, f'soak {i + 1}')
            hsum = [p + q for p, q in zip(hsum, hs)]
        mon.write(0xFD02, [0])
        phase('HyperRAM windows', link)
        # ---- the reverb word port's handshake (poke): INT2 into P2.2, F9BF
        r = mon.poke([(0xF800, 0x00), (0xF801, 0x80), (0xF802, 0xFE), (0xF803, 0xFF), (0xF804, 0x7F)])
        print(f'poke, the configuration word (odd parity): timeouts {r[0]}, resends {r[1]}, last F9BF {r[2]:02X}', flush=True)
        J.check(r == (0, 0, 0x02), 'poke F800-F804 (odd parity): no timeout, no resend, F9BF 02H')
        if not sim:
            r = mon.poke([(0xF800, 0x00), (0xF801, 0x00), (0xF802, 0x00), (0xF803, 0x00), (0xF804, 0x00)])
            print(f'poke, a word of even parity: timeouts {r[0]}, resends {r[1]}, last F9BF {r[2]:02X}', flush=True)
            J.check(r == (0, 1, 0x01), 'poke F800-F804 (even parity): a resend request, F9BF 01H')
        phase('poke (the reverb word port)', link)
        # ---- the EPROM (block RAM), the work RAM
        ne = 16 if sim else 0x400
        J.check(mon.read(0x2000, ne) == img[0x2000:0x2000 + ne], f'EPROM 2000H, {ne} bytes')
        J.check(mon.read(0x7FF0, 16) == img[0x7FF0:0x8000], 'EPROM 7FF0H, 16 bytes')
        nb = 16 if sim else 128
        J.check(mon.read(0x8000, nb) == img[0x8000:0x8000 + nb], 'EPROM 8000H through the bank window (bank 4, P0 = 28H)')
        for addr, data in (((0xD100, bytes(rnd.randrange(256) for _ in range(16))),) if sim else
                           ((0xC800, bytes([0x55, 0xAA] * 8)), (0xD100, bytes(rnd.randrange(256) for _ in range(255))),
                            (0xDE00, bytes(range(16))))):
            mon.write(addr, data)
            J.check(mon.read(addr, len(data)) == data, f'work RAM {addr:04X}: {len(data)} bytes written and read back')
        phase('EPROM, work RAM', link)
        # ---- the LCD through the gate array, then INT2 / F9BF as the monitor sees them
        line2 = f'stage1test so far: {J.n + 2} checks, {J.bad} failed'.ljust(40)[:40]
        for addr, line in ((0x80, LINE1.ljust(40)[:40]),) + (() if sim else ((0xC0, line2),)):
            mon.write(EXIC1, [0x47])                   # EXIF1 cleared (masked, as the monitor's tidy leaves it)
            mon.write(0xF840, bytes([addr]) + line.encode())
            mon.write(0xF87F, [0])                     # the send: 41 bytes, 23 us + 62.5 us each
            p2 = mon.read(0xFF02, 1)[0]
            e1 = mon.read(EXIC1, 1)[0]
            f1 = mon.read(0xF9BF, 1)[0]
            f2 = mon.read(0xF9BF, 1)[0]
            p2b = mon.read(0xFF02, 1)[0]
            mon.write(EXIC1, [0x47])
            e2 = mon.read(EXIC1, 1)[0]
            J.check(p2 & 4 == 0 and f1 == 0x04 and f2 == 0x00 and p2b & 4 == 4,
                    f'the LCD send\'s report: P2 {p2:02X}, F9BF {f1:02X} then {f2:02X}, P2 {p2b:02X} '
                    '(expected P2.2 low, 04H, 00H, P2.2 high)')
            # INTE1 (P2.2) through the external interrupts' edge detector (INTM = 00H: the falling edge): the report's
            # fall set EXIF1; the release behind the read (a rising edge) sets nothing
            J.check(e1 == 0xC7 and e2 == 0x47, f'EXIC1 behind the report {e1:02X} (C7H: EXIF1 set by INT2\'s fall), '
                    f'behind the release and a clear {e2:02X} (47H)')
        print(f'LCD: "{LINE1.ljust(40)[:40]}" / "{line2}"', flush=True)
        if sim:
            l1, l2 = link.lcd()
            J.check(l1 == LINE1.ljust(40)[:40].encode(),
                    f'the LCD model\'s lines: {l1!r} / {l2!r}')
        phase('LCD, INTE1', link)
        # ---- the mask ROM (/EA high through the P0.4 net)
        if sim:
            J.check(mon.read(0x0000, 16) == irom[0:16], 'mask ROM 0000-000F')
            J.check(mon.read(0x1FF0, 16) == irom[0x1FF0:0x2000], 'mask ROM 1FF0-1FFF')
            print('mask ROM: 0000-000F and 1FF0-1FFF compared with the image', flush=True)
        else:
            d = mon.read(0, 0x2000, block=256)
            crc = zlib.crc32(d)
            J.check(crc == remon.MAME_022_CRC, f'mask ROM CRC32 {crc:08x}, expected {remon.MAME_022_CRC:08x}')
            J.check(d == irom, 'mask ROM against the D-550 mask ROM image')
            print(f'mask ROM: 8 KiB, CRC32 {crc:08x}', flush=True)
    except (remon.MonError, Stop) as e:
        if isinstance(e, remon.MonError):
            try:
                J.check(False, f'monitor: {e}')
            except Stop:
                pass
        hsum = None
    if sim:
        if J.stop and J.bad:
            link.stop()
        else:
            s = link.end()
            print('simulation: ' + '; '.join(f'{k} {" ".join(v)}' for k, v in s.items()), flush=True)
            try:
                bench(J, s, hsum)
            except Stop:
                pass
            print(f'simulated {s.get("CLK", ["?", "?", "?"])[2]} us', flush=True)
            phase('mask ROM, the end', link)
    print(f'stage1test: {J.n - J.bad} / {J.n} checks passed ({time.time() - t0:.0f} s)')
    print('stage1test: PASS' if J.bad == 0 else 'stage1test: FAIL')
    return 1 if J.bad else 0


def bench(J, s, hsum):
    """the joined bench's own checks (tb_stage1.vhd's SUM lines); hsum None: the checks that hold at any time"""
    def kv(key):
        f = s.get(key, [])
        return dict(zip(f[0::2], f[1::2])), f
    x = s.get('XTAL', [])
    J.check(len(x) == 7 and x[1] == '8' and x[2] == '9' and x[6] == '0',
            f'the crystal enable: {x} (gaps 8 / 9 clocks, 375 per 3 072-clock frame)')
    lc, f = kv('LCD')
    J.check(all(lc.get(k) == '0' for k in ('pweh', 'cyc', 'tas', 'tdsw', 'hold', 'exec')) and int(lc.get('bytes', 0)) > 0,
            f'the LCD pins against the HD44780U: {f}')
    hr = s.get('HR', [])
    J.check(len(hr) == 2 and hr[1] == '0', f'the device model\'s protocol violations: {hr}')
    bt = dict(zip(s.get('BOOT', [])[0::2], s.get('BOOT', [])[1::2]))
    J.check(all(bt.get(k) == v for k, v in (('checked', 'true'), ('bytes', '81920'), ('wrong', '0'), ('else', '0'),
                                            ('fetch_bad', '0'), ('dones', '1'), ('boot', '0'))),
            f'the boot (SUM BOOT): {s.get("BOOT")}')
    if hsum is None:
        return
    w = s.get('WAITS', [])
    wk = dict(zip(w[5:11:2], w[6:12:2]))
    J.check(wk.get('early') == '0', f'a HyperRAM byte taken by the core before the controller answered: {w[:11]}')
    J.check([int(v) for v in w[0:5]] == hsum, f'the bench\'s wait states per read {w[0:5]} against the test block\'s {hsum}')
    J.check(int(wk.get('margin', 0)) >= 8, f'the least time from the answer to the core\'s take: {wk.get("margin")} clocks (>= 8)')
    pc = s.get('PCM', [])
    J.check(len(pc) == 4 and 0 <= int(pc[1]) - int(pc[3]) <= 2, f'PCM requests and answers: {pc}')
    i2 = s.get('INT2', [])
    J.check(len(i2) == 3 and int(i2[0]) > 0 and i2[0] == i2[2], f'INT2\'s falls at the gate array and at P2.2: {i2}')


if __name__ == '__main__':
    sys.exit(main())
