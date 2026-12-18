#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""ldtest.py: the loader over MIDI in the co-simulation (build/boot/ldsim, hdl/boot/tools/ldsim.cpp: the real boot ROM
on the emulator's 78K/3 core, the real fw/flash program on its host hardware model) driven by the real host script
(model/tools/d550load.py) through a port that speaks ldsim's lines. Every image is made up here (no Roland byte).

  ldtest.py [CASE ...]        the cases (default all); "plants" the planted faults; prints one line per case and
                              "ldtest: N / N pass" (exit 1 on a failure)

The cases (hdl/boot/README.md 6):
  block      one good block (STAGE_WR) and its read back (STAGE_RD): the staged page is the block
  badcheck   a block with a wrong check byte: answer 40H, nothing staged; the repeat is taken
  badlen     a block one byte short: answer 41H; a status byte inside: 42H; a real-time byte passed over
  refused    LOADER (20H) in boot mode: RESULT 01; STAGE_WR page 1024: RESULT 02; an unknown code: 05
  leavebad   LEAVE with the EPROM missing: refused with RELOAD's code 6, the loader stays
  hello      HELLO: the entry reason, the boot's code
  image      a new unit (no directory: the loader by itself): the mask ROM, the EPROM and PCM A (4 KiB) through
             STORE_FIXED, LEAVE: done, and the mask ROM's program starts (MIDI OUT F0 7D 48 mark F7); the images loaded
             are the files; the next power-on boots them too
  record     the tone RAM and card 3 as records, a label, the flags, the selection; LEAVE; the next power-on with
             CARD + COPY: the backup gives the files back
  breaks     the class-1 statement: an image replaced by a new one, the transfer broken after every request of the
             mask ROM's and PCM A's upload and at seven points of the EPROM's (the cable pulled), and the power cut at
             every flash operation of PCM A's STORE_FIXED and six of the others' (3 - 4 residues each); the next
             power-on either runs every fixed image whole (each the old or the new file) with its program, or enters
             the loader for the boot's code 3 - 7 (its entry report on MIDI OUT and HELLO agree); nothing else
  plants     the planted faults, each caught only by its expected diagnostic: see PLANTS
"""
import os
import random
import struct
import subprocess
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import d550load as dl                                   # noqa: E402

B = os.path.join(ROOT, 'build', 'boot')
W = os.path.join(B, 'ldtest')
LDSIM = os.path.join(B, 'ldsim')
BOOT = os.path.join(B, 'boot.bin')
HELLO = os.path.join(ROOT, 'build', 'hdl', 'boot', 'ldhello.bin')
JOBS = 3                                                # co-simulations at a time (the VM has 4 cores)
SIMEXE = [LDSIM]                                        # the co-simulation in use (a plant's build swaps it)


class SimPort:
    """d550load's transport on ldsim: write -> "S", read_msg -> "W" (simulated seconds)"""

    def __init__(self, flash, keys=0, boot=BOOT, log=None):
        self.p = subprocess.Popen([SIMEXE[0], boot, flash, str(keys)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  text=True, bufsize=1)
        self.t = 0.0
        self.rx = bytearray()
        self.f7 = 0
        self.cuts = []
        self.log = open(log, 'w') if log else None
        self.break_after = None              # the cable pulled after this many requests (then nothing more is sent)
        self.sent = 0

    def line(self, s, kinds):
        self.p.stdin.write(s + '\n')
        self.p.stdin.flush()
        while True:
            ln = self.p.stdout.readline()
            if not ln:
                raise RuntimeError('ldsim ended')
            if self.log:
                self.log.write(ln)
            f = ln.split()
            if not f:
                continue
            if f[0] == 'B' and len(f) == 3:
                self.rx.append(int(f[2], 16))
                self.t = int(f[1]) / 1e6
                continue
            if f[0] == 'CUT':
                self.cuts.append(f[1:])
                continue
            if f[0] in kinds:
                if len(f) > 1 and f[1].lstrip('-').isdigit():
                    self.t = int(f[1]) / 1e6
                return f

    def clock(self):
        return self.t

    def write(self, b):
        self.sent += 1
        if self.break_after is not None and self.sent > self.break_after:
            raise BrokenPipeError('the cable is pulled')
        for i in range(0, len(b), 64):
            self.line('S ' + ' '.join(f'{x:02X}' for x in b[i:i + 64]), ('S',))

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
        self.f7 = self.p_f7() + 1
        self.line(f'W {self.f7} {timeout * 1e6:.0f}', ('D', 'T'))
        return self.take() or b''

    def p_f7(self):
        return self.q().get('f7', 0)

    def q(self):
        self.p.stdin.write('Q\n')
        self.p.stdin.flush()
        s = {}
        while True:
            ln = self.p.stdout.readline()
            if not ln:
                raise RuntimeError('ldsim ended')
            if self.log:
                self.log.write(ln)
            f = ln.split()
            if f and f[0] == 'B' and len(f) == 3:
                self.rx.append(int(f[2], 16))
                continue
            if f and f[0] == 'QEND':
                return s
            if f and f[0] == 'SUM':
                for k, v in zip(f[1::2], f[2::2]):
                    s[k] = int(v, 16) if k in ('pc', 'state', 'leds', 'card', 'settings') else \
                        (int(v) if v.lstrip('-').isdigit() else v)

    def boot(self, tmo_s=60):
        return self.line(f'B {tmo_s * 1e6:.0f}', ('BD', 'BF', 'BL', 'BT'))

    def lcd(self):
        a = self.line('L', ('LCD1',))
        b = self.p.stdout.readline().split()
        return bytes.fromhex(a[1]).decode('latin-1').rstrip(), bytes.fromhex(b[1]).decode('latin-1').rstrip()

    def run(self, us):
        self.line(f'R {us:.0f}', ('R',))

    def power(self, keys=0):
        self.rx.clear()
        self.line(f'P {keys}', ('P',))

    def cut_at(self, n, res):
        self.line(f'X {n} {res}', ('X',))

    def images(self, path):
        self.line(f'M {path}', ('M',))
        d = open(path, 'rb').read()
        os.remove(path)
        return {'mrom': d[:0x2000], 'eprom': d[0x2000:0x12000], 'pcma': d[0x12000:0x52000], 'pcmb': d[0x52000:]}

    def close(self):
        try:
            self.line('E', ('END',))
        except (RuntimeError, BrokenPipeError):
            pass
        self.p.wait()
        if self.log:
            self.log.close()


def made_up(seed, mark):
    """a made-up image set: the mask ROM = ldhello (its mark byte at 0100H) and random bytes from 0200H, the EPROM
    64 KiB random, PCM A and PCM B 4 KiB random each (every image is required: RESULT 6 for a missing one)"""
    r = random.Random(seed)
    m = bytearray(open(HELLO, 'rb').read()[:0x2000])
    m[0x100] = mark
    for a in range(0x200, 0x2000):
        m[a] = r.randrange(256)
    return {'mrom': bytes(m), 'eprom': bytes(r.randrange(256) for _ in range(0x10000)),
            'pcma': bytes(r.randrange(256) for _ in range(0x1000)),
            'pcmb': bytes(r.randrange(256) for _ in range(0x1000))}


_made = {}


def flash_file(name, imgs=None):
    """mkflash.py's data area with the images (None: blank, no directory: a new unit); made once per name in a run"""
    os.makedirs(W, exist_ok=True)
    out = os.path.join(W, name + '.bin')
    key = (name, None if imgs is None else zlib.crc32(b''.join(imgs[k] for k in sorted(imgs))))
    if _made.get(name) == key and os.path.exists(out):
        return out
    _made[name] = key
    if imgs is None:
        # no directory, the slot store as mkflash writes it (a shipped unit: its records written, images blank)
        tmp = os.path.join(W, name + '_full.bin')
        flash_file(name + '_full', made_up(99, 0x99))
        d = bytearray(open(tmp, 'rb').read())
        d[0:0xC0000] = b'\xff' * 0xC0000               # 200000-2BFFFF erased: the directory and the fixed images
        open(out, 'wb').write(d)
        os.remove(tmp)
        return out
    files = {}
    for k, v in imgs.items():
        files[k] = os.path.join(W, f'{name}_{k}.img')
        open(files[k], 'wb').write(v)
    subprocess.run([sys.executable, os.path.join(HERE, 'mkflash.py'), out, '--mrom', files['mrom'], '--eprom',
                    files['eprom'], '--pcma', files['pcma'], '--pcmb', files['pcmb'], '--settings', '0'], check=True, stdout=subprocess.DEVNULL)
    for f in files.values():
        os.remove(f)
    return out


# ---- the cases: each returns a list of failures (empty: pass) and a line of information
def ld_of(p, tries=dl.TRIES):
    return dl.Loader(p, tries=tries)


def raw_request(p, m):
    """send the bytes m, return the parsed answer (or None)"""
    p.write(m)
    while True:                                          # other messages (the loader's entry report) passed over
        a = p.read_msg(2)
        if not a:
            return None
        r = dl.parse_answer(a)
        if r:
            return r


def c_block(boot=BOOT):
    bad = []
    p = SimPort(flash_file('blank'), boot=boot, log=os.path.join(W, 'block.log'))
    e = p.boot(60)
    if e[0] != 'BL':
        bad.append(f'the boot ended {e}, expected the loader (no directory)')
    ld = ld_of(p)
    r = random.Random(11)
    blk = bytes(r.randrange(256) for _ in range(256))
    try:
        ld.cmd(dl.C_STAGE_WR, args=struct.pack('<H', 7), buf=blk)
        back = ld.cmd(dl.C_STAGE_RD, args=struct.pack('<H', 7), want=32)[2]
        if back != blk:
            n = sum(a != b for a, b in zip(back, blk))
            bad.append(f'page 7 read back: {n} of 256 bytes differ')
    except dl.LoaderError as x:
        bad.append(str(x))
    q = p.q()
    if q['overruns']:
        bad.append(f'{q["overruns"]} receive overruns')
    l1, l2 = p.lcd()
    if l2 != 'read block       00007 ok':
        bad.append(f'LCD line 2 {l2!r}')
    p.close()
    return bad, f'a block written and read back; LCD "{l1}" / "{l2}"'


def c_badcheck(boot=BOOT):
    bad = []
    p = SimPort(flash_file('blank'), boot=boot, log=os.path.join(W, 'badcheck.log'))
    p.boot(60)
    r = random.Random(12)
    blk = bytes(r.randrange(256) for _ in range(256))
    m = bytearray(dl.request(9, dl.C_STAGE_WR, struct.pack('<H', 3), blk))
    m[-3] ^= 0x01                                       # s1 wrong
    a = raw_request(p, bytes(m))
    if not a or a[2] != 0x40:
        bad.append(f'a wrong check byte: answer {a and a[:4]}, expected res 40')
    m = bytearray(dl.request(10, dl.C_STAGE_WR, struct.pack('<H', 3), blk))
    m[40] ^= 0x04                                       # a data byte changed, the check left
    a = raw_request(p, bytes(m))
    if not a or a[2] != 0x40:
        bad.append(f'a changed data byte: answer {a and a[:4]}, expected res 40')
    ld = ld_of(p)
    back = ld.cmd(dl.C_STAGE_RD, args=struct.pack('<H', 3), want=32)[2]
    if back != b'\xff' * 256 and back == blk:
        bad.append('the page was staged from a message with a wrong check')
    ld.cmd(dl.C_STAGE_WR, args=struct.pack('<H', 3), buf=blk)      # the repeat is taken
    if ld.cmd(dl.C_STAGE_RD, args=struct.pack('<H', 3), want=32)[2] != blk:
        bad.append('the repeat: page 3 is not the block')
    p.close()
    return bad, 'a wrong check byte and a changed data byte answered 40H, nothing staged; the repeat taken'


def c_badlen(boot=BOOT):
    bad = []
    p = SimPort(flash_file('blank'), boot=boot, log=os.path.join(W, 'badlen.log'))
    p.boot(60)
    r = random.Random(13)
    blk = bytes(r.randrange(256) for _ in range(256))
    m = dl.request(4, dl.C_STAGE_WR, struct.pack('<H', 2), blk)
    body = m[3:-3]
    body = body[:100] + body[101:]                      # one byte lost; the check made right for what is left
    m2 = b'\xf0\x7d\x4c' + body + dl.check(body) + b'\xf7'
    a = raw_request(p, m2)
    if not a or a[2] != 0x41:
        bad.append(f'one byte short: answer {a and a[:4]}, expected res 41')
    m3 = bytearray(dl.request(5, dl.C_STAGE_WR, struct.pack('<H', 2), blk))
    m3.insert(50, 0x90)                                  # a status byte inside the message
    a = raw_request(p, bytes(m3))
    if not a or a[2] != 0x42:
        bad.append(f'a status byte inside: answer {a and a[:4]}, expected res 42')
    m4 = dl.request(6, dl.C_HELLO, want=1)
    a = raw_request(p, m4[:5] + b'\xf8' + m4[5:])         # a real-time byte inside: passed over
    if not a or a[2] != 0:
        bad.append(f'a real-time byte F8 inside HELLO: answer {a and a[:4]}, expected res 0')
    p.close()
    return bad, 'one byte short: 41H; a status byte inside: 42H; a real-time byte passed over'


def c_refused(boot=BOOT):
    bad = []
    p = SimPort(flash_file('blank'), boot=boot, log=os.path.join(W, 'refused.log'))
    p.boot(60)
    ld = ld_of(p)
    for cmd, args, want, what in ((0x20, b'', 1, 'LOADER in boot mode'), (dl.C_STAGE_WR, b'\x00\x04', 2,
                                                                          'STAGE_WR page 1024'),
                                  (0x30, b'', 5, 'an unknown code 30H')):
        res = ld.cmd(cmd, args=args, buf=b'\x00' * 256 if cmd == dl.C_STAGE_WR else b'', ok=(0, 1, 2, 3, 4, 5, 6))[0]
        if res != want:
            bad.append(f'{what}: RESULT {res:02X}, expected {want:02X}')
    l1, l2 = p.lcd()
    p.close()
    return bad, f'LOADER 01, page 1024 02, code 30H 05; LCD "{l2}"'


def c_hello(boot=BOOT):
    bad = []
    p = SimPort(flash_file('old', made_up(1, 0x11)), keys=1, boot=boot, log=os.path.join(W, 'hello.log'))
    e = p.boot(60)
    l1, l2 = p.lcd()
    if e[0] != 'BL' or l2 != '(CARD + COPY held at power-on)':
        bad.append(f'CARD + COPY: the boot ended {e}, LCD 2 {l2!r}')
    h = ld_of(p).hello()
    if (h['version'], h['reason'], h['boot']) != (1, 1, 0):
        bad.append(f'HELLO {h}')
    p.close()
    return bad, f'CARD + COPY -> the loader; HELLO {h}'


def boot_check(p, imgs_ok, what, allow=('BD', 'BL')):
    """a clean power-on behind a break: done with every fixed image whole (each one of imgs_ok's versions) and the
    mask ROM's program running, or the loader; returns failures"""
    bad = []
    p.power(0)
    e = p.boot(120)
    if e[0] not in allow:
        if e[0] == 'BF':
            bad.append(f'{what}: the next power-on ends in failure {int(e[2], 16) - 7}, neither the old state nor the '
                       'loader')
        else:
            bad.append(f'{what}: the next power-on ended {e}')
        return bad, e[0]
    if e[0] == 'BL':                                     # the loader for the boot's code, said on MIDI OUT and HELLO
        p.run(5000)
        tail = bytes(p.rx[-5:])
        h = dl.Loader(p).hello()
        if not (tail[:3] == b'\xf0\x7d\x42' and 3 <= tail[3] <= 7 and h['reason'] == 2 and h['boot'] == tail[3]):
            bad.append(f'{what}: the loader, but not for the boot\'s code 3 - 7 (MIDI OUT {tail.hex(" ")}, HELLO {h})')
        return bad, f'BL{tail[3] if len(tail) == 5 else "?"}'
    if e[0] == 'BD':
        got = p.images(os.path.join(W, f'img{os.getpid()}_{id(p)}.bin'))
        for k in ('mrom', 'eprom', 'pcma', 'pcmb'):
            vs = [v[k] for v in imgs_ok]
            if not any(got[k][:len(v)] == v for v in vs):
                bad.append(f'{what}: the {k} loaded is none of the images sent (a mixed or broken image runs)')
        p.run(5000)
        marks = {v['mrom'][0x100] for v in imgs_ok}
        tail = bytes(p.rx[-5:])
        if not (len(tail) == 5 and tail[:3] == b'\xf0\x7d\x48' and tail[3] in marks):
            bad.append(f'{what}: the mask ROM program did not report (MIDI OUT {tail.hex(" ")})')
        elif got['mrom'][0x100] != tail[3]:
            bad.append(f'{what}: the program\'s mark {tail[3]:02X} is not the loaded mask ROM\'s')
    return bad, e[0]


def c_image(boot=BOOT):
    bad = []
    p = SimPort(flash_file('blank'), boot=boot, log=os.path.join(W, 'image.log'))
    e = p.boot(60)
    if e[0] != 'BL':
        bad.append(f'a new unit: the boot ended {e}, expected the loader')
    new = made_up(5, 0x55)
    ld = ld_of(p)
    try:
        for k in ('mrom', 'eprom', 'pcma', 'pcmb'):
            ld.fixed(k, new[k])
        ld.leave()
    except dl.LoaderError as x:
        bad.append(f'the upload: {x}')
        p.close()
        return bad, ''
    t = p.t
    p.line(f'W {p.p_f7() + 1} 2000000', ('D', 'T'))
    tail = bytes(p.rx[-5:])
    if tail != b'\xf0\x7d\x48\x55\xf7':
        bad.append(f'behind LEAVE the mask ROM\'s program did not run (MIDI OUT {tail.hex(" ")})')
    got = p.images(os.path.join(W, 'img.bin'))
    for k in new:
        if got[k][:len(new[k])] != new[k]:
            bad.append(f'the {k} loaded is not the file')
    b2, how = boot_check(p, [new], 'the next power-on', allow=('BD',))
    bad += b2
    p.close()
    return bad, f'mask ROM, EPROM, PCM A and B (4 KiB each) stored, LEAVE at {t:.1f} s (simulated), the program ran; the next ' \
                f'power-on: {how} ({ld.repeats} repeats)'


def c_leavebad(boot=BOOT):
    bad = []
    p = SimPort(flash_file('blank'), boot=boot, log=os.path.join(W, 'leavebad.log'))
    p.boot(60)
    ld = ld_of(p)
    ld.fixed('mrom', made_up(6, 0x66)['mrom'])
    try:
        ld.leave()
        bad.append('LEAVE with the EPROM missing was not refused')
    except dl.LoaderError as x:
        info = str(x)
    p.run(300000)
    q = p.q()
    if q['dones'] or q['state'] != 7:
        bad.append(f'behind the refused LEAVE: {q["dones"]} dones, state {q["state"]:X} (the loader must stay)')
    l1, l2 = p.lcd()
    if l2 != 'boot error 6: image missing':
        bad.append(f'LCD 2 {l2!r}')
    p.close()
    return bad, f'LEAVE refused ({info if not bad else "-"}); LCD "{l2}"'


def c_record(boot=BOOT):
    bad = []
    old = made_up(1, 0x11)
    p = SimPort(flash_file('old', old), keys=1, boot=boot, log=os.path.join(W, 'record.log'))
    p.boot(60)
    r = random.Random(21)
    tone = bytes(r.randrange(256) for _ in range(0x8000))
    card = bytes(r.randrange(256) for _ in range(0x8000))
    ld = ld_of(p)
    try:
        ld.record(dl.ID_TONE, tone, 'MY TONES')
        ld.record(3, card, 'STRINGS', flags=1)
        ld.label(3, 'STRINGS 2')
        ld.flags(3, 0)
        ld.select(3)
        ld.settings(2)
        ld.leave()
    except dl.LoaderError as x:
        bad.append(f'the stores: {x}')
    p.run(20000)
    p.power(1)
    e = p.boot(120)
    if e[0] != 'BL':
        bad.append(f'the next power-on with CARD + COPY ended {e}')
    ld = ld_of(p)
    h = ld.hello()
    if h['settings'] != 2:
        bad.append(f'the settings {h["settings"]:02X}, expected 02')
    rows = {x['id']: x for x in ld.list()}
    img, lab, fl = ld.read_record(3)
    if img != card or lab != 'STRINGS 2       ' or fl != 0:
        bad.append(f'card 3 read back: image {"ok" if img == card else "differs"}, label {lab!r}, flags {fl}')
    img, lab, fl = ld.read_record(dl.ID_TONE)
    if img != tone or lab != 'MY TONES        ':
        bad.append(f'the tone RAM read back: image {"ok" if img == tone else "differs"}, label {lab!r}')
    if len(rows) != 65 or rows[3]['label'] != 'STRINGS 2       ':
        bad.append(f'LIST: {len(rows)} rows, card 3 {rows.get(3)}')
    ci = ld.cmd(dl.C_CARD_INFO, args=b'\x03', want=4)[2]
    if ci[17] != 3:
        bad.append(f'CARD_INFO: the mounted index {ci[17]:02X}, expected 03')
    p.close()
    return bad, f'tone RAM and card 3 stored, label, flags, select 3, settings 02; after a power-on: list, backup of ' \
                f'both, CARD_INFO mounted 03'


def run_break(old, new, kind, k, boot=BOOT, tag=''):
    """one break: the images of new (one kind) sent to a unit holding old; the transfer broken after k requests
    (k >= 0) or the power cut at flash operation -k with residue res (k = (n, res)); returns failures"""
    p = SimPort(flash_file('old', old), keys=1, boot=boot)
    p.boot(60)
    ld = ld_of(p, tries=1 if isinstance(k, tuple) else dl.TRIES)
    what = f'{kind} ' + (f'cut at operation {k[0]} residue {k[1]}' if isinstance(k, tuple) else f'cable pulled after '
                                                                                                    f'{k} requests')
    if isinstance(k, tuple):
        p.cut_at(*k)
    else:
        p.break_after = k
    done = False
    try:
        ld.fixed(kind, new[kind])
        done = True
        ld.leave()
    except (dl.LoaderError, BrokenPipeError):
        pass
    p.break_after = None
    mix = dict(old)
    mix[kind] = new[kind]
    bad, how = boot_check(p, [old, mix] if not done else [mix], what)
    if isinstance(k, tuple) and not p.cuts:
        bad.append(f'{what}: the cut did not come')
    p.close()
    return bad, how


def c_breaks(boot=BOOT, quick=False):
    old, new = made_up(1, 0x11), made_up(2, 0x22)
    bad, hows, n = [], {}, 0
    # the number of flash operations of each STORE_FIXED (an uncut run), and of its requests
    plan = []
    for kind in ('mrom', 'pcma', 'eprom'):
        p = SimPort(flash_file('old', old), keys=1, boot=boot)
        p.boot(60)
        ops0 = p.q()['ops']
        ld = ld_of(p)
        ld.fixed(kind, new[kind])
        ops = p.q()['ops'] - ops0
        p.close()
        nreq = len(new[kind]) // 256 + 1
        ks = list(range(0, nreq + 2)) if kind != 'eprom' else [0, 1, 128, 255, 256, 257, 258]
        cuts = [1, 2, ops // 2, ops - 2, ops - 1, ops] if kind != 'pcma' else list(range(1, ops + 1))
        for c in sorted(set(cuts)):
            for res in range(4 if c == 1 or c == ops - 1 else 3):   # erases: 4 residues, programs 3
                ks.append((c, res))
        plan += [(kind, k) for k in ks]
    if quick:
        plan = plan[::7]
    t0 = time.time()
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(JOBS) as ex:                 # each break is its own co-simulation (a process)
        for i, ((kind, k), (b, how)) in enumerate(zip(plan, ex.map(lambda x: run_break(old, new, x[0], x[1], boot),
                                                                   plan))):
            if os.environ.get('LDTEST_V'):
                print(f'  break {i + 1} / {len(plan)} {kind} {k}: {how} {b[:1]} ({time.time() - t0:.0f} s)',
                      file=sys.stderr, flush=True)
            bad += b
            hows[how] = hows.get(how, 0) + 1
            n += 1
    return bad, f'{n} breaks (cable and power cut) over mask ROM, PCM A, EPROM: next power-on {hows}'


def c_pcmcut(boot=BOOT):
    """the board's sequence: a blank directory; the mask ROM, the EPROM and PCM A stored; the power cut
    in PCM B's STORE_FIXED; the next power-on enters the loader for RESULT 6 (an image missing, a PCM one too:
    [D]); then PCM B stored, LEAVE, done, the program runs"""
    bad = []
    p = SimPort(flash_file('blank'), boot=boot, log=os.path.join(W, 'pcmcut.log'))
    p.boot(60)
    new = made_up(5, 0x55)
    new['pcmb'] = bytes(random.Random(55).randrange(256) for _ in range(0x1000))
    ld = ld_of(p, tries=1)
    for k in ('mrom', 'eprom', 'pcma'):
        ld.fixed(k, new[k])
    p.cut_at(3, 0)                                       # inside PCM B's store (its erase and programs)
    try:
        ld.fixed('pcmb', new['pcmb'])
        bad.append('PCM B was stored: the cut did not come')
    except (dl.LoaderError, BrokenPipeError):
        pass
    if not p.cuts:
        bad.append('the cut did not come')
    p.power(0)
    e = p.boot(120)
    p.run(5000)
    tail = bytes(p.rx[-5:])
    l1, l2 = p.lcd()
    if e[0] != 'BL' or tail != b'\xf0\x7d\x42\x06\xf7' or l2 != 'boot error 6: image missing':
        bad.append(f'after the cut: the boot ended {e}, MIDI OUT {tail.hex(" ")}, LCD 2 {l2!r} (expected the loader '
                   f'for RESULT 6)')
    ld = ld_of(p)
    h = ld.hello()
    if (h['reason'], h['boot']) != (2, 6):
        bad.append(f'HELLO {h}')
    ld.fixed('pcmb', new['pcmb'])
    ld.leave()
    p.line(f'W {p.p_f7() + 1} 2000000', ('D', 'T'))
    tail = bytes(p.rx[-5:])
    if tail != b'\xf0\x7d\x48\x55\xf7':
        bad.append(f'behind LEAVE the program did not run (MIDI OUT {tail.hex(" ")})')
    got = p.images(os.path.join(W, 'img_pcmcut.bin'))
    for k in new:
        if got[k][:len(new[k])] != new[k]:
            bad.append(f'the {k} loaded is not the file')
    p.close()
    return bad, f'cut in PCM B\'s store -> the loader for RESULT 6 ("{l2}", 42 06); PCM B sent again, LEAVE, the program ran'


CASES = {'block': c_block, 'badcheck': c_badcheck, 'badlen': c_badlen, 'refused': c_refused, 'hello': c_hello,
         'image': c_image, 'leavebad': c_leavebad, 'pcmcut': c_pcmcut, 'record': c_record, 'breaks': c_breaks}


# ---- the planted faults: each must make its case fail (hdl/boot/README.md 7)
def build_nocrc():
    """ldsim with fw/flash's load not comparing an image's CRC32 (a copy of the program, built here; fw/flash itself
    is not changed): a power cut inside STORE_FIXED then leaves a half-new image that runs"""
    import shutil
    d = os.path.join(W, 'plant_nocrc')
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, 'fw', 'flash'), os.path.join(d, 'fw'),
                    ignore=shutil.ignore_patterns('judge', 'bench', 'history', '*.md'))
    f = os.path.join(d, 'fw', 'boot.c')
    src = open(f).read()
    good = '    if (k != crc)\n        return 7;\n'
    if src.count(good) != 1:
        sys.exit('ldtest: the nocrc plant\'s line is not in fw/flash/boot.c once')
    open(f, 'w').write(src.replace(good, '    (void)crc;\n'))
    subprocess.run(['make', '-s', '-C', os.path.join(d, 'fw'), f'B={d}/b', f'{d}/b/host/fw.o'], check=True,
                   stdout=subprocess.DEVNULL)
    exe = os.path.join(d, 'ldsim')
    objs = [os.path.join(B, f'ldsim_{x}.o') for x in ('core', 'hwsim', 'res', 'fws')]
    subprocess.run(['g++', '-o', exe] + objs + [f'{d}/b/host/fw.o'], check=True)
    return exe


# (name, what, boot ROM, the co-simulation's build or None, the case, the diagnostic expected in a failure line): a
# plant counts as caught only by its expected diagnostic; failing another way is inconclusive (bootrun.py's rule)
PLANTS = [('unpack', 'the unpack takes the MSB one bit off (BOOTFAULT 2)', 'boot_f2.bin', None, 'image',
           'command 03: CRC'),
          ('nocheck', 'the check bytes not compared (BOOTFAULT 3)', 'boot_f3.bin', None, 'badcheck', 'expected res 40'),
          ('leave', 'LEAVE ignores RELOAD\'s result (BOOTFAULT 4)', 'boot_f4.bin', None, 'leavebad',
           'was not refused'),
          ('nocrc', 'fw/flash\'s load does not compare an image\'s CRC32 (a copy)', 'boot.bin', build_nocrc,
           'breaks', ('neither the old state nor the loader', 'none of the images sent'))]


def main(argv):
    os.makedirs(W, exist_ok=True)
    sel = argv or list(CASES) + ['plants']
    ok = n = 0
    t00 = time.time()
    for c in sel:
        if c == 'plants':
            continue
        t0 = time.time()
        try:
            bad, info = CASES[c]()
        except Exception as x:                          # a crash fails the case
            bad, info = [f'{type(x).__name__}: {x}'], ''
        n += 1
        ok += not bad
        print(f'{"ok  " if not bad else "BAD "} {c}: {info} ({time.time() - t0:.0f} s)' +
              ''.join(f'\n     FAIL {b}' for b in bad[:12]) + (f'\n     ... {len(bad)} in all' if len(bad) > 12 else ''),
              flush=True)
    if 'plants' in sel:
        for name, what, boot, build, case, want in PLANTS:
            t0 = time.time()
            SIMEXE[0] = build() if build else LDSIM
            try:
                kw = {'quick': True} if case == 'breaks' else {}
                bad, info = CASES[case](boot=os.path.join(B, boot), **kw)
            except Exception as x:
                bad, info = [f'{type(x).__name__}: {x}'], ''
            SIMEXE[0] = LDSIM
            n += 1
            want = (want,) if isinstance(want, str) else want
            hit = next((b for b in bad if any(w in b for w in want)), None)
            ok += hit is not None
            verdict = ('caught by ' + case + ': ' + hit if hit else
                       'INCONCLUSIVE (failed another way: ' + bad[0] + ')' if bad else 'MISSED')
            print(f'{"ok  " if hit else "BAD "} plant {name} ({what}): {verdict}'
                  f' ({time.time() - t0:.0f} s)', flush=True)
    print(f'ldtest: {ok} / {n} as expected ({time.time() - t00:.0f} s)')
    return 0 if ok == n else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
