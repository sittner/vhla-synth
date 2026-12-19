#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The shared part of the full design's judges (hdl/vhla_synth/README.md 6.3, 6.4): what a run of the design (its debug records,
hdl/vhla_synth/tools/s5dbg.py) is compared with.

1. The chain's reference fed with the design's own writes (exact, by construction): the LA32 writes go to the scheduled
   reference (build/la32sim --sched) inside their slot at the reference's clock that is equivalent to the core's clock
   they came in (hdl/la32/tools/tbrun.py collide_map, the LA32's collision bench's mapping), each odd write with the
   low byte the design's latch held then; the LA32's four words per frame, the reverb words (they act from the frame
   behind the one they were presented in) and the chorus writes (at their clock) go to build/s5chain (the reverb's step
   machine and the chorus's interpreter joined as vhla_synth_snd joins the cores); the three running CRC32 (the chain's
   record) and the I2S slots (model/tools/audio_out's model of the DAC words, the mode FC09 gave) are compared with
   every BLK record of the run.
2. The emulator run of the same input (build/d550emu --bus-log) on the EPROM image the board's flash holds (the caller
   names it: the stock image EPROM by default, the patched firmware SI1's image for a board that holds it; the chain's
   reference of 1 is fed with the design's own writes and does not depend on the image): the design's MIDI IN bytes at the crystal cycle the
   debug port saw their stop bit (CPU-relative: the CPU leaves its reset 16 crystal cycles behind rst's end, N_RST),
   the same tone RAM image, the A/D inputs at the D-550's values (AN_D550: AN1 = AN2 = 99H, as vhla_synth_core ties them). Compared: event sequences per
   device, and the state at quiet points (6.4 says which is exact).
"""
import os
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hdl', 'la32', 'tools'))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools', 'audio_out'))
import s5dbg  # noqa: E402

LA32SIM = os.path.join(ROOT, 'build', 'la32sim')
S5CHAIN = os.path.join(ROOT, 'build', 's5chain')
EMU = os.path.join(ROOT, 'build', 'd550emu')
CHROM = os.path.join(ROOT, 'model', 'tools', 'ramprog', 'mb87137_rom.txt')
IROM_EMU = os.path.join(ROOT, 'roms', 'firmware', 'd78312g-022_15179266.ic25')
EPROM = os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin')
PCM = (os.path.join(ROOT, 'build', 'boot', 's2_pcma.bin'), os.path.join(ROOT, 'build', 'boot', 's2_pcmb.bin'))
N_RST = 16                                                     # crystal cycles from rst's end to the CPU's /RESET release


def last_run(recs):
    """the records of the last run behind a START with boot = 0 (the firmware's), or None"""
    runs = [r for r in s5dbg.split_runs(recs) if not r[0].boot]
    return runs[-1] if runs else None


# ---- 1. the chain's reference on the design's writes ------------------------------------------------------------------
def la32_script(run, nframes):
    import tbrun
    per = {}
    latch = 0xFF
    for r in run:
        if r.kind != 'LA32' or r.frame >= nframes:
            continue
        s, cc = r.clk // 96, r.clk % 96
        if r.off >= 0x1C0:
            cp = tbrun.collide_map(cc, r.off, s)
            per.setdefault(r.frame, []).append((s, cp, cc, [(r.off, r.data)]))
        elif r.off % 2 == 0:
            latch = r.data
        else:
            cp = tbrun.collide_map(cc, r.off, s)
            per.setdefault(r.frame, []).append((s, cp, cc, [(r.off - 1, latch), (r.off, r.data)]))
    lines = ['rst']
    for m in range(nframes):
        for s, cp, cc, bs in sorted(per.get(m, []), key=lambda x: (x[0], x[1], x[2])):
            if cp is None:
                raise SystemExit(f's5ref: an LA32 write in frame {m} slot {s} clock {cc} has no equivalent clock')
            lines += [f'slotm {s} {cp} {cc} {o:X} {v:X}' for o, v in bs]
        lines.append('run 1')
    return '\n'.join(lines) + '\n'


def local_place(name, default):
    """a place the Makefile sets (OUT_ROOT, VIVADO_TMP; exported as S5_OUT, S1_OUT, VIVADO_TMP): from the environment
    under make, else from the untracked local.mk beside the Makefile (NAME = $(CURDIR)/...), else the Makefile's
    default under build/, so a run by hand looks where the builds of this checkout write"""
    v = os.environ.get(name)
    if v:
        return v
    try:
        for line in open(os.path.join(ROOT, 'local.mk')):
            k, eq, val = line.partition('=')
            if eq and k.strip().rstrip(':?') .strip() == name:
                return val.strip().replace('$(CURDIR)', ROOT)
    except OSError:
        pass
    return os.path.join(ROOT, default)


def scratch_dir():
    """where the big temporary files go: the Makefile's VIVADO_TMP (build/tmp, or the place local.mk names). The
    LA32's dump is about 2 KiB a frame, over 1 GiB for a 17 s session: it does not belong on a small /tmp"""
    d = local_place('VIVADO_TMP', os.path.join('build', 'tmp'))
    os.makedirs(d, exist_ok=True)
    return d


def la32_words(script):
    want = script.count('run 1\n')
    with tempfile.TemporaryDirectory(dir=scratch_dir()) as td:
        dump = os.path.join(td, 'dump')
        r = subprocess.run([LA32SIM, '--sched', '--pcm-a', PCM[0], '--pcm-b', PCM[1]], input=script, capture_output=True,
                           text=True, env={**os.environ, 'LA32_DUMP': f'{dump}:0:-1'})
        if r.returncode:
            raise SystemExit(f's5ref: la32sim failed: {r.stderr[-400:]}')
        words = [tuple(int(x) for x in ln.split()[10:14]) for ln in open(dump) if ln.startswith('F ')]
    # la32sim does not notice a dump it could not write (a full disk): a short dump is no reference
    if len(words) < want:
        raise SystemExit(f's5ref: the LA32 reference gave {len(words)} frames of {want} (the dump in '
                         f'{scratch_dir() or tempfile.gettempdir()} cut short: is that disk full?)')
    return words


def chain(run, words, nframes):
    rvw, cho = {}, {}
    for r in run:
        if r.kind == 'RVW':
            rvw.setdefault(r.frame + 1, []).append(f'rv {r.step:X} {r.w1:X} {r.w2:X}')
        elif r.kind == 'CHO':
            cho.setdefault(r.frame, []).append((r.clk, f'ch {r.clk} {r.a:X} {r.data:X}'))
    lines = []
    for m in range(nframes):
        lines += rvw.get(m, [])
        lines += [x[1] for x in sorted(cho.get(m, []), key=lambda x: x[0])]
        w = words[m - 1] if m > 0 else (0, 0, 0, 0)
        lines.append('f %d %d %d %d' % w)
    r = subprocess.run([S5CHAIN, CHROM], input='\n'.join(lines) + '\n', capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f's5ref: s5chain failed: {r.stderr[-400:]}')
    return [tuple(int(x) for x in ln.split()[1:]) for ln in r.stdout.splitlines() if ln.startswith('F ')]


def le16(v):
    return struct.pack('<H', v & 0xFFFF)


def frame_bytes(words, ch, m):
    """the chain's record of frame m (PARTS.md 4): LA32 words 0-3; reverb Y3a, Y3b, DAC lower / upper (bits 15-0, 19-16 sign-extended);
    chorus L, R (each 16 bits, low byte first)"""
    y3a, y3b, chl, chr_, dl, du = ch[m]
    la = b''.join(le16(x) for x in words[m])
    rv = le16(y3a) + le16(y3b) + le16(dl) + le16(dl >> 16) + le16(du) + le16(du >> 16)
    return la, rv, le16(chl) + le16(chr_)


def i2s_slots(ch, nframes, settings):
    import audio_out as aom
    lo = [ch[m][4] for m in range(nframes)]
    up = [ch[m][5] for m in range(nframes)]
    wl, wu = aom.process(lo, up, raw=bool(settings & 1), offset=not (settings & 2))
    out = []
    for a, b in zip(wl.tolist(), wu.tolist()):
        out += [(a & 0xFFFFFF) << 8, (b & 0xFFFFFF) << 8]
    return out


def judge_blocks(run, check, label='', until=None):
    """every BLK of the run against the reference fed with the run's writes; returns the number of blocks judged.
    until: the stream position of the first damage of the link (s5dbg.damage): the records from there on are not used
    and the blocks from there on not judged (the reference needs every write: a lost one changes its state, a phase
    for ever)"""
    cut = ''
    if until is not None:
        run = [r for r in run if r.pos < until]
    blks = [r for r in run if r.kind == 'BLK']
    if until is not None:
        cut = (f'; the capture is damaged behind block {blks[-1].k if blks else 0}: the blocks from there on not '
               f'judged')
    if not blks:
        check(False, f'{label}no block record in the run{cut}')
        return 0
    last_frame = max(r.frame for r in run if s5dbg.TYPES[s5dbg.BYNAME[r.kind]][3]) if any(
        s5dbg.TYPES[s5dbg.BYNAME[r.kind]][3] for r in run) else 0
    nframes = max(blks[-1].k * 1024 + 2, last_frame + 2)
    words = la32_words(la32_script(run, nframes))
    ch = chain(run, words, nframes)
    settings = run[0].settings
    slots = i2s_slots(ch, nframes, settings)
    cl = cr = cc = 0
    m = 0
    bad = [None] * 4                                    # the first differing block per part: LA32, reverb, chorus, I2S
    for b in blks:
        while m < b.k * 1024:
            la, rv, cho = frame_bytes(words, ch, m)
            cl, cr, cc = zlib.crc32(la, cl), zlib.crc32(rv, cr), zlib.crc32(cho, cc)
            m += 1
        ci = zlib.crc32(b''.join(struct.pack('<I', s) for s in slots[:b.n_i2s]))
        for i, (d, r) in enumerate(((b.crc_la, cl), (b.crc_rv, cr), (b.crc_ch, cc), (b.crc_i2s, ci))):
            if d != r and bad[i] is None:
                bad[i] = (b.k, d, r)
    flags = [b for b in blks if b.perr or b.ovf]
    check(not flags, f'{label}the blocks\' flags: frame phase and overflow clear in {len(blks)} blocks' +
          ('' if not flags else f'; block {flags[0].k}: perr {flags[0].perr}, ovf {flags[0].ovf}'))
    nw = (sum(1 for r in run if r.kind == 'LA32'), sum(1 for r in run if r.kind == 'RVW'),
          sum(1 for r in run if r.kind == 'CHO'))
    names = ("the LA32's words against the reference", "the reverb's outputs (Y3a, Y3b, DAC) against the reference",
             "the chorus's outputs against the reference", 'the I2S slots against the reference (audio_out\'s model)')
    for i, name in enumerate(names):
        check(bad[i] is None, f'{label}{name}: {len(blks)} blocks ({blks[-1].k * 1024} frames from frame 0, '
              f'{nw[0]} LA32 writes, {nw[1]} reverb words, {nw[2]} chorus writes fed in)' +
              ('' if bad[i] is None else f'; first differing block {bad[i][0]}: design {bad[i][1]:08x}, reference '
                                         f'{bad[i][2]:08x}') + cut)
    return len(blks)


# the A/D converter's inputs as vhla_synth_core ties them (D550_AN0 - 3; docs/system.md 3.4, 9.1): AN1 = AN2 = 99H, AN0 =
# AN3 = 00H (the emulator's default)
AN_D550 = ['--an', '1=0x99', '--an', '2=0x99']


# ---- 2. the emulator --------------------------------------------------------------------------------------------------
def design_xtal(r):
    return r.frame * 375 + r.clk * 125 // 1024 - N_RST


def emulator(seconds, midi=(), tone=None, tag='emu', keep=None, eprom=None):
    """build/d550emu with the design's MIDI IN bytes [(xtal, byte, ferr)] (CPU-relative crystal cycles) on the EPROM
    image `eprom` (default EPROM: the image the board's flash holds must be named by the caller); returns the bus log's
    lines and the MIDI OUT bytes"""
    eprom = eprom or EPROM
    with tempfile.TemporaryDirectory(dir=scratch_dir()) as td:
        bus, mo, mi = os.path.join(td, 'bus'), os.path.join(td, 'mo'), os.path.join(td, 'mi')
        with open(mi, 'w') as f:
            for t, b, fe in midi:
                f.write(f'{max(t, 0) / 12e6:.7f} {b:02X}{"!" if fe else ""}\n')
        # the card as the clone mounts it at every power-on: card 0 of the flash's slot store, which mkflash.py writes
        # as the empty writable card (32 KiB of FFH, flags 01H; docs/system.md 9.5 item 7): C3:BFFF reads FFH on both
        # (without --card the emulator answers F8H, "no card": docs/emu-clone-differences.md A16)
        card = os.path.join(td, 'card')
        with open(card, 'wb') as f:
            f.write(b'\xff' * 32768)
        cmd = [EMU, '--irom', IROM_EMU, '--eprom', eprom] + AN_D550 + ['--seconds', f'{seconds:.4f}',
               '--bus-log', bus, '--midi-out', mo, '--card', card]
        if midi:
            cmd += ['--midi-in', mi]
        if tone:
            cmd += ['--nvram-in', tone]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f's5ref: the emulator failed: {r.stderr[-400:]}')
        if keep:
            subprocess.run(['cp', bus, keep])
        return open(bus).read().splitlines(), open(mo, 'rb').read()


def image_id(path):
    """an EPROM image as the judges print it: its file name and the first 12 hex digits of its SHA-256"""
    import hashlib
    return f'{os.path.relpath(path, ROOT) if path.startswith(ROOT) else path} (sha256 ' \
           f'{hashlib.sha256(open(path, "rb").read()).hexdigest()[:12]})'


def split_ours(b):
    """a MIDI byte stream split into our own exclusive messages (F0 7D ... F7: the patched firmware's run-time SysEx,
    docs/system.md 7.4.2) and every other byte, each in its order: (ours: [bytes], the rest: bytes). A message of ours
    cut off by the end of the stream counts as ours, as it stands"""
    ours, rest, i = [], bytearray(), 0
    b = bytes(b)
    while i < len(b):
        if b[i] == 0xF0 and i + 1 < len(b) and b[i + 1] == 0x7D:
            j = b.find(0xF7, i)
            j = len(b) - 1 if j < 0 else j
            ours.append(b[i:j + 1])
            i = j + 1
        else:
            rest.append(b[i])
            i += 1
    return ours, bytes(rest)


def emu_events(lines):
    """the emulator's bus log as the design's event kinds: (kind, xtal, fields)"""
    ev = []
    p0 = (0, 0)                                         # the debug port's P0 watch starts from 0 (vhla_synth_dbg's p0_last)
    for ln in lines:
        f = ln.split()
        if not f:
            continue
        if f[0] == 'A' and f[2] == 'W':
            t, a, v, k = int(f[1]), int(f[3], 16), int(f[4], 16), f[5]
            if k == 'L':
                ev.append(('LA32', t, ((a & 0x3F) | ((a >> 8) & 7) << 6, v)))
            elif k == 'H':
                ev.append(('CHO', t, (a & 7, v)))
            elif k in ('T', 'C') and 0x8000 <= a <= 0xBFFF:
                ev.append(('NV', t, (int(k == 'C'), int(f[6], 16) & 0x7FFF, v)))
        elif f[0] == 'F':
            ev.append(('RVW', int(f[1]), (int(f[3], 16), int(f[4], 16), int(f[5], 16))))
        elif f[0] == 'B':
            ev.append(('LCD', int(f[1]), (int(f[3]), int(f[4], 16))))
        elif f[0] == 'P':
            oe = ~int(f[3], 16) & 31                            # the outputs (PM0 bit = 0) and their latch bits
            v = (int(f[2], 16) & oe, oe)
            if v != p0:
                p0 = v
                ev.append(('P0', int(f[1]), v))
    return ev


def design_events(run):
    ev = []
    for r in run:
        t = design_xtal(r)
        if r.kind == 'LA32':
            ev.append(('LA32', t, (r.off, r.data)))
        elif r.kind == 'CHO':
            ev.append(('CHO', t, (r.a, r.data)))
        elif r.kind == 'NV':
            ev.append(('NV', t, (r.card, r.a, r.data)))
        elif r.kind == 'RVW':
            ev.append(('RVW', t, (r.step, r.w1, r.w2)))
        elif r.kind == 'LCD':
            ev.append(('LCD', t, (r.rs, r.data)))
        elif r.kind == 'P0':
            v = (r.p0 & r.oe & 31, r.oe & 31)               # the output bits only (an input bit's latch: README 6.4)
            if not any(e[0] == 'P0' for e in ev) or [e for e in ev if e[0] == 'P0'][-1][2] != v:
                if v != (0, 0) or any(e[0] == 'P0' for e in ev):
                    ev.append(('P0', t, v))
    return ev


def screen(events):
    """the HD44780's two lines after an event list's LCD bytes (8-bit, 2 lines: DDRAM 00-27 and 40-67)"""
    dd, a = [0x20] * 128, 0
    for k, t, f in events:
        if k != 'LCD':
            continue
        rs, d = f
        if rs == 0:
            if d & 0x80:
                a = d & 0x7F
            elif d == 0x01:
                dd, a = [0x20] * 128, 0
        else:
            dd[a & 0x7F] = d
            a = (a + 1) & 0x7F
    txt = lambda b: ''.join(chr(c) if 0x20 <= c < 0x7F else '?' for c in b)
    return txt(dd[0:40]), txt(dd[0x40:0x68])


def compare_sequences(dev, emu, check, kinds, prefix=True, label=''):
    """per kind: the design's events equal the emulator's as a sequence (prefix: the design's run may end earlier);
    prints the time differences of the matched events (CPU-relative crystal cycles)"""
    worst = []
    for k in kinds:
        a = [e for e in dev if e[0] == k]
        b = [e for e in emu if e[0] == k]
        n = len(a) if prefix else max(len(a), len(b))
        same = len(b) >= len(a) and all(x[2] == y[2] for x, y in zip(a, b)) if prefix else \
            len(a) == len(b) and all(x[2] == y[2] for x, y in zip(a, b))
        i = next((i for i, (x, y) in enumerate(zip(a, b)) if x[2] != y[2]), min(len(a), len(b)))
        dt = [x[1] - y[1] for x, y in zip(a, b)][:i]
        rel = max((abs(x[1] - y[1]) / max(y[1], 1) for x, y in zip(a[:i], b[:i])), default=0)
        check(same, f'{label}{k}: {len(a)} events of the design {"a prefix of" if prefix else "equal to"} the emulator\'s '
              f'{len(b)}' + (f'; time design - emulator {min(dt) / 12:.1f} .. {max(dt) / 12:.1f} us, at most '
                             f'{100 * rel:.2f} % of the time' if dt else '') +
              ('' if same else f'; first difference at {i}: design {a[i] if i < len(a) else None}, '
                               f'emulator {b[i] if i < len(b) else None}'))
        worst.append(rel)
    return worst


# the registers the firmware rewrites in every pass of the voice update (L:287B) from cells that the timer 1 handler
# (L:27AA, every 10.24 ms: portamento, pitch envelope, LFOs) moves: their value at an instant depends on where the
# passes fall against the ticks (README 6.4; docs/firmware.md "While a note sounds"):
# - the PITCH word of every partial (file 3, 32 words): voice_loop's second walk (B6:8078) calls voice_pitch_write
#   (L:04F1) for every voice that is not starting, partial_pitch's sum of key_pitch, penv_pitch, pmod_lfo and the bend
# - the twelve SMOOTH targets (file 5, entries 8g + 0, 1, 2 of the four groups): smooth_write (L:0FF8, called at
#   L:296A at the end of every pass) from lfo_out and the controllers
# (the first board session's set was 60-6F, A2, AA: what differed under patch I-11, whose lower tone has no LFO; patch I-23
# at the third quiet point moves 70-77 as well: the board gate of 2026-12-06)
LA32_TIMED = set(range(0x60, 0x80)) | {0xA0 + 8 * g + e for g in range(4) for e in range(3)}


def la32_changes(events):
    """per LA32 register (16-bit words, 1C0-1C3 bytes): the sequence of the values it took (a write that leaves it unchanged
    is no change), without the time-sampled registers: the LA32's writes as far as they do not depend on when the
    firmware's passes and the LA32's interrupts fall (README 6.4)"""
    reg, latch, seq = {}, 0xFF, {}
    for k, t, f in events:
        if k != 'LA32':
            continue
        o, v = f
        if o >= 0x1C0:
            key, w = o, v
        elif o % 2 == 0:
            latch = v
            continue
        else:
            key, w = o >> 1, v << 8 | latch
        if key in LA32_TIMED:
            continue
        if reg.get(key) != w:
            reg[key] = w
            seq.setdefault(key, []).append(w)
    return seq


def compare_la32_changes(dev, emu, check, prefix=True, label=''):
    a, b = la32_changes(dev), la32_changes(emu)
    bad = [k for k in sorted(set(a) | set(b))
           if (b.get(k, [])[:len(a.get(k, []))] != a.get(k, []) if prefix else a.get(k, []) != b.get(k, []))]
    check(not bad, f'{label}LA32: the values each register took ({len(a)} registers, {sum(map(len, a.values()))} '
          f'changes; without the time-sampled {len(LA32_TIMED)}) {"a prefix of" if prefix else "equal to"} the '
          f'emulator\'s' + ('' if not bad else f'; differ: {[hex(k) for k in bad[:6]]}, first {hex(bad[0])}: design '
                                                 f'{[hex(x) for x in a.get(bad[0], [])[:6]]}, emulator '
                                                 f'{[hex(x) for x in b.get(bad[0], [])[:6]]}'))
