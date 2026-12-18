#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The second-stage top level's host test (hdl/stage2/README.md 7, 9): one judge for the board and the joined
simulation, built on hdl/stage1/tools/stage1test.py (imported: its links, the judge, the bench's SUM checks, the test
registers' parser; the monitor's protocol through fw/remon/remon.py).

  stage2test.py --sim [--fault F]                      build/hdl/stage2/sim/tb_stage1 (tb_stage1.vhd, STAGE 2)
  stage2test.py --port /dev/ttyUSB0 [--build-id HEX] [--logs]   the board (--logs: the LA32 replays)
  stage2test.py --preamble-check                       the preamble against the reference and the LA32 core (no link)

What it checks (each a counted check; a difference is printed, the exit status is 1):
  the boot (simulation: the bench's SUM BOOT with PCM A and PCM B, done and the hello's time; both: FD20-FD27);
  ping; the test registers ('S2', ready, done, ID0, CR0); the build identity FD35-FD38 (simulation: the bench's
  generic; board: --build-id, the build's build_id.txt: board.py passes it);
  the LA32 on the bus, the HyperRAM and INTE0: the preamble s2pre (LA32 reset, every register-file word, 162 frames:
  README 6.2) through `write` + `call`; then LA32 writes through the monitor's poke (no handshake: the LA32 takes a
  write in any clock, hdl/stage2/README.md 1) while the LA32 stands between frames, then frames run with the capture on:
  the CRC32 and the frame count of the four output words against the scheduled reference (build/la32sim --sched) fed
  the same writes at the same frame boundaries (exact: independent of the monitor's instants, README 6.2); the
  captured words in the buffer against the reference's for diagnosis; the PCM watch (no deadline miss, no order error,
  latencies word 1 <= 37, word 2 <= 50 clocks: hdl/hyperram/README.md 3.6; pairs answered = the reference's PCM slots);
  /INT: a ramp's arrival sets EXIF0 through INTE0's edge detector (EXIC0 C7H), P2.1 low, E000 reads the reference's
  status byte; a write releases P2.1; FD39 counts the falls;
  the board only: the HyperRAM windows (tools/s1hyper.asm by reference) with the LA32's PCM traffic (32 two-level PCM
  partials: every pair two single reads, the worst case), the arbiter's order (some CPU read behind two transactions);
  the EPROM, the work RAM, the mask ROM's CRC32; with --logs the replays of two emulator LA32 logs (REPLAYS)."""
import argparse
import os
import random
import struct
import subprocess
import sys
import tempfile
import time
import zlib

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'hdl', 'stage1', 'tools'))
import stage1test as s1  # noqa: E402  (links, Judge, phase, bench, regs, fpat; remon through it)
remon = s1.remon

SIMDIR = os.path.join(ROOT, 'build', 'hdl', 'stage2', 'sim')
BOOTD = os.path.join(ROOT, 'build', 'boot')
LA32SIM = os.path.join(ROOT, 'build', 'la32sim')
PRE = os.path.join(ROOT, 'build', 'hdl', 'stage2', 's2pre.bin')
HYP = os.path.join(ROOT, 'build', 'hdl', 'stage1', 's1hyper.bin')
PCM_FULL = (os.path.join(BOOTD, 's2_pcma.bin'), os.path.join(BOOTD, 's2_pcmb.bin'))
PCM_SIM = (os.path.join(BOOTD, 's2_pcma8k.bin'), os.path.join(BOOTD, 's2_pcmb8k.bin'))
SIM_LEN = 0x2000
SIM_ID = 0x5157AB1E                     # tb_stage1's BUILD_ID generic
FLASH_GENS = [f'FLASH={BOOTD}/flash_s2_sim.bin', f'MROMF={s1.IROM}', f'EPROMF={BOOTD}/s1_eprom.bin',
              f'PCMAF={PCM_SIM[0]}', f'PCMBF={PCM_SIM[1]}', f'PCM_LEN={SIM_LEN}', 'STAGE=2']
EXIC0 = 0xFFC8
T_CTL, T_CLR, T_ST, T_CRC, T_RUN, T_IDX, T_DAT, T_ID, T_INTS = 0xFD02, 0xFD03, 0xFD04, 0xFD28, 0xFD2F, 0xFD31, 0xFD33, 0xFD35, 0xFD39
PRE_FRAMES = 162                        # s2pre's frames after the arming one (160 + 2)
# the emulator logs the board gate replays (README 9): (name, the log in the main checkout's build, windows (s), why)
REPLAYS = [
    ('synth', 'build/fw-shift/ref-pin/separate.la32', [(0.0, 0.3), (10.4, 11.6)],
     'synth partials only: the init and the upper tone\'s first three notes (the lower PCM tone starts at 15.2 s)'),
    ('pcm', 'build/fw-shift/ref-pin/chase.la32', [(0.0, 0.3), (10.85, 12.35)],
     'PCM partials (the lower tone: CTRL 18C7 / 88D0, the interpolating and the two-level decode, PCM A and B) with '
     'the upper synth tone: the init, a lower note at 10.90 s, an upper one at 11.11 s (words 1 and 0 carry the PCM '
     'partials, up to 930 / 1811; control.la32\'s PCM notes were looked at first: their slow attack keeps them '
     'below 30 in the window)'),
]
CHUNK = 32                              # frames per chunk of a replay (1 ms): every write of a chunk at its start


def init_byte(a):
    """hdl/hyperram/tb/hyperram_dev_pkg.vhd init_byte: what the device model holds where nothing was written"""
    s = ((a & 0xFF) + (((a >> 8) & 0x7F) << 1 | 1) + ((a >> 16) & 0x7F) + 0x35) & 0xFF
    return s ^ ((a >> 15) & 0xFF)


def sim_pcm_images(td):
    """the reference's PCM A / B for the simulation: the 8 KiB the boot loaded, then the device model's content"""
    out = []
    for k, (f, base) in enumerate(zip(PCM_SIM, (0x40000, 0x80000))):
        head = open(f, 'rb').read()
        img = bytearray(init_byte(base + i) for i in range(0x40000))
        img[:len(head)] = head
        p = os.path.join(td, f'pcm{k}.bin')
        open(p, 'wb').write(bytes(img))
        out.append(p)
    return out


# ---- the reference ------------------------------------------------------------------------------------------------
def pre_script():
    """s2pre's writes as la32sim commands (tools/s2pre.asm: vals1 (files 0-4), vals5 (file 5), 160 frames, vals2
    (files 0-4), 2 frames)"""
    v1 = [0x00FF, 0x0000, 0x00FF, 0x8000, 0x0000]
    v2 = [0x0000, 0x0000, 0x0000, 0xFFFF, 0x0000]
    v5 = [0x8000, 0x8000, 0xF5FF, 0x0000, 0x0000, 0x4000, 0x4000, 0x7AFF]
    out = []

    def word(off, v):
        return [f'b {off:X} {v & 0xFF:X}', f'b {off | 1:X} {v >> 8:X}']
    for f in range(5):
        for p in range(32):
            out += word(f * 64 + p * 2, v1[f])
    for p in range(32):
        out += word(5 * 64 + p * 2, v5[p & 7])
    out.append('run 160')
    for f in range(5):
        for p in range(32):
            out += word(f * 64 + p * 2, v2[f])
    out.append('run 2')
    return out


def reference(chunks, pcm):
    """la32sim --sched on the preamble and chunks [(writes [(off, byte)], frames)]: the captured frames' words and the
    status byte / INTF after the last slot; PCM slots counted per frame"""
    script = pre_script()
    for writes, n in chunks:
        script += [f'b {off:X} {v:X}' for off, v in writes] + [f'run {n}']
    with tempfile.TemporaryDirectory() as td:
        dump = os.path.join(td, 'dump')
        r = subprocess.run([LA32SIM, '--sched', '--pcm-a', pcm[0], '--pcm-b', pcm[1]], input='\n'.join(script) + '\n',
                           capture_output=True, text=True, cwd=ROOT, env={**os.environ, 'LA32_DUMP': f'{dump}:{PRE_FRAMES}:-1'})
        if r.returncode:
            raise SystemExit(f'stage2test: the reference failed: {r.stderr[-500:]}')
        words, last = [], None
        for ln in open(dump):
            f = ln.split()
            if f and f[0] == 'F':
                words.append(tuple(int(x) for x in f[10:14]))
            elif f and f[0] == 'S':
                last = (int(f[10]), int(f[11], 16))
    return words, last


def crc_of(words):
    return zlib.crc32(b''.join(struct.pack('<4h', *w) for w in words))


# ---- the LA32 through the monitor -----------------------------------------------------------------------------------
def la32_addr(off):
    return 0xE000 | (off & 0x3F) | (off >> 6) << 8


def wait_run(mon, link, sim, n):
    """the frames of a run: in the simulation the bench runs the time first (no polling of a running simulation)"""
    if sim:
        link.idle(n * 31.25 + 40)
    for _ in range(200):
        if not mon.read(T_ST, 1)[0] & 0x08:
            return True
    return False


def run_frames(mon, link, sim, n):
    mon.write(T_RUN, [n & 0xFF, n >> 8])
    return wait_run(mon, link, sim, n)


def capture(mon):
    """(CRC32, frames, frames left) as the test block holds them (FD28 takes the snapshot)"""
    d = mon.read(T_CRC, 9)
    return d[0] | d[1] << 8 | d[2] << 16 | d[3] << 24, d[4] | d[5] << 8 | d[6] << 16, d[7] | d[8] << 8


def buffer(mon, nwords):
    mon.write(T_IDX, [0, 0])
    out = []
    for _ in range(nwords):
        d = mon.read(T_DAT, 2)
        v = d[0] | d[1] << 8
        out.append(v - 0x10000 if v & 0x8000 else v)
    return out


def preamble(mon, J, label):
    pre = open(PRE, 'rb').read().rstrip(b'\0')
    mon.write(0xC000, pre, block=256)
    a, x = mon.call(0xC000)
    st = mon.read(T_ST, 1)[0]
    J.check(a == 0 and st & 0x48 == 0, f'{label}: the preamble s2pre: A {a:02X}, status {st:02X} (the LA32 stands, no run)')


def replay(mon, link, J, sim, chunks, pcm, label, nbuf=0, exic0=False, nfail=256):
    """the preamble, then each chunk's writes through poke and its frames with the capture on; returns the reference's
    words and the board's capture"""
    preamble(mon, J, label)
    mon.write(T_CTL, [0x03]); mon.write(T_CLR, [0x03])
    if exic0:
        mon.write(EXIC0, [0x47])                     # EXIF0 cleared behind the preamble's own reports
    t0 = time.time()
    for writes, n in chunks:
        if writes:
            r = mon.poke([(la32_addr(off), v) for off, v in writes])
            J.check(r[0] == 0 and r[1] == 0, f'{label}: poke: {r[0]} timeouts, {r[1]} resends')
        if not run_frames(mon, link, sim, n):
            J.check(False, f'{label}: a run of {n} frames did not end')
            break
    crc, frames, left = capture(mon)
    want, last = reference(chunks, pcm)
    wcrc = crc_of(want)
    print(f'  {label}: {len(chunks)} chunks, {sum(len(w) for w, _ in chunks)} writes, {frames} frames captured; '
          f'CRC32 {crc:08x}, the reference {wcrc:08x} ({len(want)} frames; {time.time() - t0:.0f} s)', flush=True)
    J.check(frames == len(want) and left == 0, f'{label}: {frames} frames captured, the reference ran {len(want)}')
    if crc != wcrc or nbuf:                          # (the buffer first: its diagnosis is a plant's expected one)
        nb = min(nfail, len(want)) if crc != wcrc else nbuf
        got = buffer(mon, 4 * nb)
        ref = [x for w in want[:nb] for x in w]
        bad = [i for i in range(len(got)) if got[i] != ref[i]]
        prev = [x for w in ([(0, 0, 0, 0)] + want[:nb - 1]) for x in w]
        shifted = bool(bad) and got == prev
        print(f'  {label}: the buffer\'s first {nb} frames: {len(bad)} words differ' +
              (f', first at frame {bad[0] // 4} word {bad[0] % 4}: {got[bad[0]]} (the reference {ref[bad[0]]})' if bad else '') +
              ('; the buffer holds the reference\'s words one frame late (a stale capture)' if shifted else ''), flush=True)
        J.check(not bad, f'{label}: the captured words differ from the reference\'s ({len(bad)} of {len(got)})'
                + (': one frame late (a stale capture)' if shifted else ''))
    J.check(crc == wcrc, f'{label}: the CRC32 of the output words {crc:08x}, the reference\'s {wcrc:08x}')
    return want, last


def log_chunks(path, windows, chunk=CHUNK, tail=32):
    """an emulator LA32 log's windows as chunks: each window's writes by their frame (32 per ms from the window's first
    write), grouped CHUNK frames a chunk, every write of a chunk at its start; tail frames after each window"""
    chunks = []
    for t0, t1 in windows:
        ws = []
        for ln in open(path):
            f = ln.split()
            if len(f) != 3 or f[0] == 'RD':
                continue
            t = float(f[0])
            if t0 * 1e6 <= t < t1 * 1e6:
                ws.append((t, int(f[1], 16), int(f[2], 16)))
        if not ws:
            raise SystemExit(f'stage2test: no writes in {path} {t0}-{t1} s')
        first = ws[0][0]
        by = {}
        for t, off, v in ws:
            by.setdefault(int((t - first) * 0.032) // chunk, []).append((off, v))
        for k in range(max(by) + 1):
            chunks.append((by.get(k, []), chunk))
        chunks.append(([], tail))
    return chunks


def preamble_check(pcm=PCM_FULL):
    """the preamble's claim (README 6.2) without a board: from three unlike histories (checkla32.py's fuzz scripts, 400
    lines each) then the core's reset (la32sim `rst`) and the preamble, the note start's 32 frames equal a fresh
    reference's; and once through the LA32 core itself (hdl/la32's test bench, slot for slot against the reference, the
    reset as its `Z` line); returns True when all hold"""
    sys.path.insert(0, os.path.join(ROOT, 'model', 'tools', 'la32'))
    sys.path.insert(0, os.path.join(ROOT, 'hdl', 'la32', 'tools'))
    import checkla32
    import tbrun
    stim = []
    for wr, n in sim_stimulus():
        stim += [f'b {o:X} {v:X}' for o, v in wr] + [f'run {n}']
    fresh, _ = reference(sim_stimulus(), pcm)
    ok = True
    hists = []
    for seed in (3, 7, 11):
        fz = [ln for ln in checkla32.s_fuzz(seed).text().splitlines()
              if ln.split() and ln.split()[0] in ('w', 'b', 'run', 'out', 'slotw')]
        fz = [('run ' + ln.split()[1]) if ln.startswith('out') else ln for ln in fz][:400]
        hists.append(fz)
        nfr = sum(int(ln.split()[1]) for ln in fz if ln.startswith('run'))
        with tempfile.TemporaryDirectory() as td:
            dump = os.path.join(td, 'd')
            sc = fz + ['rst'] + pre_script() + stim
            r = subprocess.run([LA32SIM, '--sched', '--pcm-a', pcm[0], '--pcm-b', pcm[1]], input='\n'.join(sc) + '\n',
                               capture_output=True, text=True, cwd=ROOT,
                               env={**os.environ, 'LA32_DUMP': f'{dump}:{nfr + PRE_FRAMES}:-1'})
            got = [tuple(int(x) for x in ln.split()[10:14]) for ln in open(dump) if ln.startswith('F')]
        good = r.returncode == 0 and got == fresh
        ok &= good
        print(f'preamble check: fuzz {seed} ({nfr} frames), rst, the preamble: the note start '
              f'{"equals" if good else "DIFFERS from"} a fresh reference\'s ({len(got)} frames)')
    sc = hists[1] + ['rst'] + pre_script() + stim
    good, st, out, sec = tbrun.run_case('\n'.join(sc) + '\n', skip=True, maxerr=3)
    ok &= good
    print(f'preamble check: the LA32 core through the same history, reset and preamble: {tbrun.verdict(out)} ({sec:.0f} s)')
    print(f'preamble check: {"PASS" if ok else "FAIL"}')
    return ok


# ---- the test ---------------------------------------------------------------------------------------------------------
def sim_stimulus():
    """a handful of writes (the firmware's note start of docs/la32_registers.md: one synth, one PCM partial) in two
    chunks, the second a pitch change and the interrupt's acknowledgement"""
    def w(f, p, v):
        off = f * 64 + p * 2
        return [(off, v & 0xFF), (off | 1, v >> 8)]
    c1 = [(0x1C2, 0x00), (0x1C1, 0xE1), (0x1C0, 0x55), (0x1C3, 0x60)]
    for g in (0, 2):
        c1 += w(5, 8 * g, 0x8000) + w(5, 8 * g + 1, 0x8000) + w(5, 8 * g + 2, 0xF5FF)
    c1 += w(4, 0, 0x0140) + w(1, 0, 0x9E00) + w(0, 0, 0xC0FF) + w(2, 0, 0xFFFF) + w(3, 0, 0x813D)
    c1 += w(4, 16, 0x98C7) + w(1, 16, 0x4040) + w(0, 16, 0xFFFF) + w(2, 16, 0x0001) + w(3, 16, 0x6981)
    c2 = w(3, 0, 0x8800) + w(5, 3, 0x1234)        # a pitch, then a write to an entry nobody reads (the acknowledgement)
    return [(c1, 24), (c2, 8)]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--port')
    ap.add_argument('--sim', action='store_true')
    ap.add_argument('--fault', type=int, default=0)
    ap.add_argument('--gen', action='append', default=[])
    ap.add_argument('--log', default=os.path.join(SIMDIR, 'stage2test.log'))
    ap.add_argument('--build-id', help='the board: the identity of the build, build_id.txt (hex)')
    ap.add_argument('--logs', action='store_true', help='the board: the emulator log replays (REPLAYS)')
    ap.add_argument('--soak', type=int, default=0)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--stop', action='store_true', help='end at the first failing check (the board plants)')
    ap.add_argument('--preamble-check', action='store_true', help='the preamble against the reference (no link)')
    a = ap.parse_args()
    if a.preamble_check:
        return 0 if preamble_check() else 1
    if bool(a.port) == bool(a.sim):
        ap.error('--port or --sim')
    rnd = random.Random(a.seed)
    J = s1.Judge(a.stop)
    t0 = time.time()
    img = open(s1.IMAGE, 'rb').read()
    irom = open(s1.IROM, 'rb').read()
    ver = s1.monver()
    sim = a.sim
    if sim:
        s1.SIMDIR = SIMDIR                       # stage1test's SimLink starts SIMDIR/tb_stage1
        link = s1.SimLink([f'FAULT={a.fault}'] + FLASH_GENS + a.gen, a.log)
    else:
        link = s1.SerialLink(a.port)
    mon = remon.Monitor(link)
    phase = s1.phase
    td = tempfile.TemporaryDirectory()
    pcm = sim_pcm_images(td.name) if sim else PCM_FULL
    try:
        if sim:
            f = link.boot(800000)
            J.check(f[0] == 'BD', f'the boot: {" ".join(f)} (expected done by 800 ms)')
            if f[0] != 'BD':
                raise remon.MonError('no boot')
            phase('boot to done', link)
            link.idle(100)
            s1.bench(J, link.query(), None)
            h = link.hello(0.3)
            J.check(h == (0x40, bytes([ver])), f'the hello at reset: {h}')
            q = link.query()
            bt = dict(zip(q.get('BOOT', [])[0::2], q.get('BOOT', [])[1::2]))
            done = int(bt.get('done_us', 0))
            print(f'boot: done at {done} us, the hello {link.t_us - done} us behind it', flush=True)
            J.check(240000 <= link.t_us - done <= 270000, f'the hello {link.t_us - done} us behind done (240 - 270 ms)')
            phase('done to the hello', link)
        b = mon.read(0xFD20, 8)
        frames = b[0] | b[1] << 8 | b[2] << 16
        print(f'boot registers: {frames} frames to done ({frames * 31.25 / 1000:.1f} ms), card {b[3]:02X}, settings '
              f'{b[4]:02X}, state {b[5]:X}', flush=True)
        J.check(b[6:8] == bytes([0x42, 0x01]) and b[5] == 6 and b[4] == s1.SETTINGS and b[3] == 0,
                f'the boot registers: state {b[5]:X} (6), settings {b[4]:02X} ({s1.SETTINGS:02X}), card {b[3]:02X} (00H)')
        J.check(mon.ping() == ver, 'ping')
        rg = s1.regs(mon)
        print(f'test registers: {bytes(rg["id"])!r} status {rg["st"]:02X} ID0 {rg["id0"]:04X} CR0 {rg["cr0"]:04X}', flush=True)
        J.check(rg['id'] == b'S2', 'FD00 / FD01: not the stage-2 test registers')
        J.check(rg['st'] & 0x37 == 0x03, f'status {rg["st"]:02X}: HyperRAM ready, boot done, no error')
        J.check(rg['id0'] == 0x0C83 and rg['cr0'] == 0x8FFF, f'ID0 {rg["id0"]:04X}, CR0 {rg["cr0"]:04X}')
        bid = mon.read(T_ID, 4)
        bid = bid[0] | bid[1] << 8 | bid[2] << 16 | bid[3] << 24
        want_id = SIM_ID if sim else (int(a.build_id, 16) if a.build_id else None)
        print(f'build identity: {bid:08x}' + (f' (expected {want_id:08x})' if want_id is not None else ''), flush=True)
        J.check(want_id is None or bid == want_id, f'the build identity {bid:08x}, expected {want_id}')
        phase('boot registers, ping, test registers, build identity', link)
        # ---- the LA32: the preamble, writes through poke, frames, the capture against the reference; INTE0
        chunks = sim_stimulus()
        # (the simulation reads 4 frames of the buffer on a failure: each word costs 9 ms of MIDI, 4 minutes of
        # simulation; the bench's log holds every byte for a deeper look)
        want, last = replay(mon, link, J, sim, chunks, pcm, 'LA32 note start', nbuf=2 if sim else 0, exic0=True,
                            nfail=4 if sim else 256)
        st = mon.read(T_ST, 1)[0]
        p2 = mon.read(0xFF02, 1)[0]
        e0 = mon.read(EXIC0, 1)[0]
        s = mon.read(0xE000, 1)[0]
        ints = mon.read(T_INTS, 1)[0]
        rg = s1.regs(mon)
        print(f'  after it: status {st:02X}, P2 {p2:02X}, EXIC0 {e0:02X}, E000 {s:02X} (the reference INTF {last[0]} '
              f'status {last[1]:02X}), /INT falls {ints}; PCM pairs {rg["pairs"]}, word 1 <= {rg["max1"]}, word 2 <= '
              f'{rg["max2"]} clocks, misses {rg["miss"]}, order errors {rg["oerr"]}', flush=True)
        J.check(ints > 0 and e0 == 0xC7, f'INTE0: /INT fell {ints} times, EXIC0 {e0:02X} (C7H: EXIF0 set by its fall)')
        J.check(s == last[1], f'E000 (the status byte) {s:02X}, the reference\'s {last[1]:02X}')
        J.check(bool(st & 0x80) == bool(last[0]) and bool(p2 & 2) != bool(last[0]),
                f'/INT as the reference (INTF {last[0]}): FD04 {st:02X}, P2 {p2:02X}')
        J.check(rg['miss'] == 0 and rg['oerr'] == 0 and rg['max1'] <= 37 and rg['max2'] <= 50 and rg['pairs'] > 0,
                f'the PCM watch: pairs {rg["pairs"]}, word 1 <= {rg["max1"]} (37), word 2 <= {rg["max2"]} (50), '
                f'misses {rg["miss"]}, order errors {rg["oerr"]}')
        if last[0]:
            mon.poke([(la32_addr(5 * 64 + 3 * 2), 0x00), (la32_addr(5 * 64 + 3 * 2 + 1), 0x00)])
            p2 = mon.read(0xFF02, 1)[0]
            J.check(p2 & 2 == 2, f'P2.1 high behind a write (the acknowledgement): P2 {p2:02X}')
        phase('the LA32: preamble, writes, frames, capture, INTE0', link)
        if not sim:
            board_part(mon, link, J, rnd, img, irom, pcm, a)
    except (remon.MonError, s1.Stop) as e:
        if isinstance(e, remon.MonError):
            try:
                J.check(False, f'monitor: {e}')
            except s1.Stop:
                pass
    if sim and not (a.stop and J.bad):
        s = link.end()
        print('simulation: ' + '; '.join(f'{k} {" ".join(v)}' for k, v in s.items()), flush=True)
        s1.bench(J, s, None)
        pc = s.get('PCM', [])
        J.check(len(pc) == 4 and int(pc[1]) > 0 and 0 <= int(pc[1]) - int(pc[3]) <= 2,
                f'PCM requests and answers at the unit (the bench): {pc}')
        i0 = s.get('INT0', [])
        J.check(len(i0) == 3 and int(i0[0]) > 0 and i0[0] == i0[2], f'the LA32\'s /INT falls at the LA32 and at P2.1: {i0}')
        print(f'simulated {s.get("CLK", ["?", "?", "?"])[2]} us', flush=True)
        phase('the end', link)
    td.cleanup()
    print(f'stage2test: {J.n - J.bad} / {J.n} checks passed ({time.time() - t0:.0f} s)')
    print('stage2test: PASS' if J.bad == 0 else 'stage2test: FAIL')
    return 1 if J.bad else 0


def board_part(mon, link, J, rnd, img, irom, pcm, a):
    """the board's volume: the HyperRAM windows under the LA32's worst-case PCM traffic, the EPROM, the work RAM, the
    mask ROM, the replays"""
    # 32 two-level PCM partials (CTRL 88xx: mode 0, two waves from different ROMs: every pair two single reads), free run
    mon.write(T_CTL, [0x00])
    pairs = []
    for p in range(32):
        for f, v in ((0, 0xFF7F), (2, 0xFF7F), (1, 0x4090 + (p & 7) * 0x0101), (4, 0x8880 | (p & 3) << 3), (3, 0x7000 + 0x80 * p)):
            off = f * 64 + p * 2
            pairs += [(la32_addr(off), v & 0xFF), (la32_addr(off | 1), v >> 8)]
    mon.poke(pairs)
    prog = open(HYP, 'rb').read().rstrip(b'\0')
    mon.write(s1.CODE, prog, block=256)
    for i in range(1 + a.soak):
        n, loops = 200, 8
        off = rnd.randrange(0, 0x2000 - n)
        src = bytes(rnd.randrange(256) for _ in range(n))
        mon.write(T_CLR, [0x01]); mon.write(0xFD05, [0x03])
        mon.write(s1.PARM, bytes([n, off & 255, off >> 8, loops, 0, 0, 0, 0]) + src, block=256)
        ax, x = mon.call(s1.CODE)
        rg = s1.regs(mon)
        d = mon.read(s1.STAT, n + 1, block=256)
        hs = rg['hist']
        print(f'  HyperRAM windows under the LA32\'s PCM traffic ({i + 1}): mismatches {ax}; waits {hs}; CPU answer <= '
              f'{rg["cmax"]}; PCM pairs {rg["pairs"]}, word 1 <= {rg["max1"]}, word 2 <= {rg["max2"]}', flush=True)
        J.check(ax == 0 and x == 0, f'HyperRAM windows: {ax} mismatches')
        J.check(list(d[1:]) == [s1.fpat(0x110000 + off + j) for j in range(n)], 'the EPROM\'s 0000-1FFF with /EA low')
        J.check(d[0] == 0xFF, f'the card\'s status byte {d[0]:02X} (FFH: mounted, writable)')
        J.check(hs[4] == 0 and rg['cmax'] <= 63, f'waits {hs}, CPU answer {rg["cmax"]} (7.8: 3 waits, 63 clocks)')
        J.check(rg['cmax'] > 35, f'no CPU read waited behind two transactions (answer <= {rg["cmax"]} clocks): the PCM '
                'is not served before the CPU')
        J.check(rg['miss'] == 0 and rg['oerr'] == 0 and rg['pairs'] > 1000 and rg['max1'] <= 37 and rg['max2'] <= 50,
                f'the PCM watch under the CPU\'s traffic: pairs {rg["pairs"]}, word 1 <= {rg["max1"]}, word 2 <= '
                f'{rg["max2"]}, misses {rg["miss"]}, order errors {rg["oerr"]}')
    s1.phase('HyperRAM windows under the LA32\'s traffic', link)
    J.check(mon.read(0x2000, 0x400) == img[0x2000:0x2400], 'EPROM 2000H, 1 KiB')
    data = bytes(rnd.randrange(256) for _ in range(255))
    mon.write(0xD100, data)
    J.check(mon.read(0xD100, 255) == data, 'work RAM D100H, 255 bytes')
    d = mon.read(0, 0x2000, block=256)
    J.check(zlib.crc32(d) == remon.MAME_022_CRC, f'mask ROM CRC32 {zlib.crc32(d):08x}')
    s1.phase('EPROM, work RAM, mask ROM', link)
    if a.logs:
        main_build = s1_main_checkout()
        for name, path, windows, why in REPLAYS:
            p = path if os.path.isabs(path) else os.path.join(main_build, path)
            if not os.path.exists(p):
                J.check(False, f'replay {name}: the log {p} is missing (make fw-shift-ref in the main checkout)')
                continue
            print(f'  replay {name}: {os.path.relpath(p, main_build)} {windows}: {why}', flush=True)
            replay(mon, link, J, False, log_chunks(p, windows), pcm, f'replay {name}')
            s1.phase(f'replay {name}', link)


def s1_main_checkout():
    w = subprocess.run(['git', 'worktree', 'list', '--porcelain'], cwd=ROOT, capture_output=True, text=True).stdout
    return w.split('\n', 1)[0].split(' ', 1)[1] if w.startswith('worktree ') else ROOT


if __name__ == '__main__':
    sys.exit(main())
