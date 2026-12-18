#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Play the same MIDI test on the real D-550 and on build/d550emu, record both, compare.

  hwcap.py run --patch P.syx NOTES.txt -o DIR      hardware + emulator + comparison
  hwcap.py hw  --patch P.syx NOTES.txt -o HW.wav   hardware capture only
  hwcap.py emu --patch P.syx NOTES.txt -o EMU.wav  emulator only
  hwcap.py compare HW.wav EMU.wav [--svg out.svg]
  hwcap.py sync                                     copy the bench host's tools (benchhost.py sync) and the clone's
                                                    (HOST_FILES below) to the bench host; `hwcap.py check`: the same
                                                    and benchhost.py's link test

NOTES.txt: lines "<seconds> <hex bytes...>" (same format as d550emu --midi-in), times relative to
the start of the recording (time 0 of both WAVs), e.g.  "0.5 90 3C 64" / "2.5 80 3C 00".  The patch (DT1 to the temp area,
see d50syx.py temp [--dry]) is sent before the recording; on hardware it is read back with RQ1
and compared.

Hardware setup (defaults): Behringer UMC404HD, ALSA capture hw:1,0 (4 ch S32_LE, inputs 1+2 = D-550
L/R), raw MIDI /dev/snd/midiC1D0 to D-550 MIDI IN (channel 1) and from D-550 MIDI OUT.
Emulator: the patch is sent at --boot seconds (after the play screen is up), the notes follow
--settle seconds later; the WAV is cut so that it starts at the first note-script time 0.

The comparison refines the alignment on the first onset (hardware latency), then reports
level, envelope (10 ms RMS) and the strongest spectral peaks. Levels are relative to each file's
full scale; the hardware scale depends on the analog gain, so only differences in shape count.
"""
import argparse
import os
import select
import subprocess
import sys
import tempfile
import threading
import time
import wave

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import need  # noqa: E402  (the inputs' places, docs/checks.md "Inputs outside the public tree")
EMU = os.path.join(ROOT, 'build', 'd550emu')
IROM = os.path.join(ROOT, need.path('ic25'))
EPROM = os.path.join(ROOT, need.path('eprom'))
# the clone's tools on the bench host (benchhost.py: its folder DIR), copied by `hwcap.py sync`: this tool and its
# helpers in DIR/model/tools, the session runner, the reverb programs' host side (model/tools/ramprog) in DIR
HOST_FILES = [
    (['model/tools/hwcap.py', 'model/tools/need.py', 'model/tools/hwsession.py', 'model/tools/d50syx.py',
      'model/tools/mso.py'], 'model/tools/'),
    (['model/tools/ramprog/host.py', 'model/tools/ramprog/host_hs.py', 'model/tools/ramprog/host_syx.py'], ''),
]


def host_sync(check=False):
    """benchhost.py sync (or check) with HOST_FILES and, when it is here, the factory patch bank"""
    import cpuroot
    sys.path.append(cpuroot.cpu('model', 'tools'))         # benchhost.py, the CPU side's
    import benchhost
    extra = [(files, benchhost.DIR + '/' + d) for files, d in HOST_FILES]
    bank = os.path.join(ROOT, need.path('sysex'))
    if os.path.exists(bank):
        extra.append(([bank], benchhost.DIR + '/' + os.path.dirname(need.path('sysex')) + '/'))
    return benchhost.check(extra) if check else benchhost.sync(extra)


# ---------------------------------------------------------------- MIDI script

def load_script(path):
    ev = []
    for line in open(path):
        line = line.split('#')[0].strip()
        if not line:
            continue
        t, *b = line.split()
        if b and b[0].startswith('@'):
            sys.exit(f'{path}: sysex lines belong in --patch, not in the note script')
        ev.append((float(t), bytes(int(x, 16) for x in b)))
    return sorted(ev, key=lambda e: e[0])


def sysex_messages(data):
    i = 0
    while (s := data.find(b'\xf0', i)) >= 0:
        e = data.find(b'\xf7', s)
        yield data[s:e + 1]
        i = e + 1


RESET = bytes([0xb0, 0x7b, 0x00,          # all notes off
               0xe0, 0x00, 0x40,          # pitch bend centre
               0xb0, 0x01, 0x00,          # modulation 0
               0xb0, 0x40, 0x00])         # hold off


# ---------------------------------------------------------------- hardware

class Midi:
    def __init__(self, dev):
        self.fd = os.open(dev, os.O_RDWR | os.O_NONBLOCK)

    def send(self, b):
        os.write(self.fd, b)

    def drain_input(self):
        while select.select([self.fd], [], [], 0)[0]:
            if not os.read(self.fd, 4096):
                break

    def read_sysex(self, timeout):
        """Collect complete SysEx messages until timeout seconds pass without data."""
        buf = b''
        while select.select([self.fd], [], [], timeout)[0]:
            buf += os.read(self.fd, 4096)
        buf = bytes(c for c in buf if c < 0xf8)        # drop realtime (active sensing)
        return list(sysex_messages(buf))


def rq1(dev, addr, size):
    a = [addr >> 14 & 0x7f, addr >> 7 & 0x7f, addr & 0x7f, size >> 14 & 0x7f, size >> 7 & 0x7f, size & 0x7f]
    return bytes([0xf0, 0x41, dev, 0x14, 0x11] + a + [-sum(a) & 0x7f, 0xf7])


def temp_bytes(msgs):
    """{address: byte} from DT1 messages (7-bit addresses)."""
    mem = {}
    for m in msgs:
        if len(m) < 10 or m[1] != 0x41 or m[3] != 0x14 or m[4] != 0x12:
            continue
        a = m[5] << 14 | m[6] << 7 | m[7]
        for i, b in enumerate(m[8:-2]):
            mem[a + i] = b
    return mem


def send_patch(midi, path, verify=True):
    data = open(path, 'rb').read()
    want = temp_bytes(list(sysex_messages(data)))
    midi.drain_input()
    for m in sysex_messages(data):
        midi.send(m)
        time.sleep(len(m) * 320e-6 + 0.05)              # wire time + > 20 ms gap (MIDI impl. 9.3)
    if not verify:
        return
    time.sleep(0.2)
    midi.drain_input()
    midi.send(rq1(0, 0, 448))
    got = temp_bytes(midi.read_sysex(0.5))
    bad = [a for a in want if got.get(a) != want[a]]
    if not got:
        sys.exit('patch read-back: no answer from the D-550 (MIDI OUT connected? Exclusive on?)')
    if bad:
        sys.exit(f'patch read-back: {len(bad)} of {len(want)} bytes differ, first at {bad[0]}: '
                 f'sent {want[bad[0]]}, read {got.get(bad[0])}')
    print(f'patch verified: {len(want)} bytes read back', file=sys.stderr)


def record_hw(a, midi, events, length):
    """Record while sending the events. Returns frames [n, 2] from script time 0, or None on an overrun.
    The capture stream is read directly: the number of frames received when an event is sent gives
    its position in the recording, to within about one ALSA period (10 ms)."""
    rec = subprocess.Popen(['arecord', '-q', '-t', 'raw', '-D', a.audio, '-c', '4', '-f', 'S32_LE',
                            '-r', str(a.rate), '--buffer-time=500000', '--period-time=10000'],
                           stdout=subprocess.PIPE)
    chunks, frames = [], [0]

    def reader():
        while b := rec.stdout.read1(65536):
            chunks.append(b)
            frames[0] += len(b) // 16
    th = threading.Thread(target=reader, daemon=True)
    th.start()

    def wait_frames(n):
        t_wait = time.monotonic()
        while frames[0] < n:
            if rec.poll() is not None or time.monotonic() - t_wait > length + 3:
                return False
            time.sleep(0.005)
        return True
    if not wait_frames(a.rate * 0.3):                   # let the stream settle
        rec.kill()
        return None
    t0 = time.monotonic()
    f0 = frames[0]
    for t, b in events:
        while (d := t0 + t - time.monotonic()) > 0:
            time.sleep(min(d, 0.002))
        midi.send(b)
    ok = wait_frames(f0 + length * a.rate)
    rec.terminate()
    rec.wait()
    th.join()
    if not ok:
        return None
    x = np.frombuffer(b''.join(chunks), '<i4')
    return x[:len(x) // 4 * 4].reshape(-1, 4)[f0:f0 + int(length * a.rate), a.channels]


def capture_hw(a, out):
    events = load_script(a.notes)
    length = max([t for t, _ in events] + [0]) + a.tail
    midi = Midi(a.midi)
    midi.send(RESET)
    if a.patch:
        send_patch(midi, a.patch, verify=not a.no_verify)
    time.sleep(0.3)
    for attempt in range(3):
        x = record_hw(a, midi, events, length)
        if x is not None:
            break
        print('capture overrun, retrying', file=sys.stderr)
        midi.send(RESET)
        time.sleep(1.0)
    else:
        sys.exit('capture failed 3 times (ALSA overruns)')
    midi.send(RESET)
    write_wav(out, x.astype('<i4'), a.rate, 4)
    print(f'hardware: {out} ({len(x) / a.rate:.2f} s, time 0 = note script time 0)', file=sys.stderr)


# ---------------------------------------------------------------- emulator

def capture_emu(a, out):
    events = load_script(a.notes)
    t_notes = a.boot + a.settle
    length = t_notes + max([t for t, _ in events] + [0]) + a.tail
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False) as f:
        f.write(f'{a.boot - 0.5:.6f} ' + RESET.hex(' ') + '\n')
        if a.patch:
            f.write(f'{a.boot:.6f} @{os.path.abspath(a.patch)} 50\n')
        for t, b in events:
            f.write(f'{t_notes + t:.6f} {b.hex(" ")}\n')
        script = f.name
    raw = out + '.full.wav'
    cmd = [EMU, '--irom', IROM, '--eprom', EPROM, '--seconds', f'{length:.3f}', '--midi-in', script, '--wav', raw]
    if a.la32_log:
        cmd += ['--la32-log', a.la32_log]
    cmd += os.environ.get('SYS_EMU_ARGS', '').split()          # extra emulator options, e.g. SYS_EMU_ARGS=--reverb-core
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    os.unlink(script)
    if r.returncode or 'FAULT' in r.stderr:
        sys.exit('emulator failed:\n' + r.stderr)
    with wave.open(raw) as w:
        rate = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), '<i2').reshape(-1, 2)
    os.unlink(raw)
    x = x[int(round(t_notes * rate)):]
    write_wav(out, x.astype('<i2'), rate, 2)
    print(f'emulator: {out} ({len(x) / rate:.2f} s, notes at emulated {t_notes:.1f} s)', file=sys.stderr)


# ---------------------------------------------------------------- analysis

def write_wav(path, x, rate, width):
    with wave.open(path, 'wb') as w:
        w.setnchannels(x.shape[1])
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(np.ascontiguousarray(x).tobytes())


def read_wav(path):
    with wave.open(path) as w:
        n, ch, sw, rate = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(n)
    dt = {2: '<i2', 4: '<i4'}[sw]
    return np.frombuffer(raw, dt).reshape(-1, ch).astype(np.float64) / 2.0 ** (8 * sw - 1), rate


def db(v):
    return 20 * np.log10(np.maximum(v, 1e-6))     # floor -120 dB


def frames_rms(x, rate, hop):
    n = int(rate * hop)
    m = len(x) // n
    return np.sqrt((x[:m * n].reshape(m, n, -1) ** 2).mean(axis=1))      # [frame, channel]


def onset(x, rate, rel_db=-30, hold=20):
    """Start of the first run of `hold` 1 ms frames all above the threshold (rel_db below the peak
    frame, but at least 20 dB above the noise floor of the first 100 ms, which must be silent)."""
    e = db(frames_rms(x, rate, 0.001).max(axis=1))
    floor = np.median(e[:100])
    thr = max(e.max() + rel_db, floor + 20)
    run = np.convolve(e > thr, np.ones(hold), 'valid') == hold
    if not run.any():
        return 0.0
    i = int(np.argmax(run))
    # walk back while the level is still clearly above the noise, for a sharper start
    while i > 0 and e[i - 1] > max(thr - 20, floor + 10):
        i -= 1
    return i * 0.001


def peaks(x, rate, t0, dur, n=8):
    """Strongest spectral peaks (Hz, dB rel. strongest) in [t0, t0+dur), mono, Hann window."""
    s = x[int(t0 * rate):int((t0 + dur) * rate)].mean(axis=1)
    if len(s) < 256:
        return []
    nfft = 1 << int(np.ceil(np.log2(len(s) * 4)))
    sp = np.abs(np.fft.rfft(s * np.hanning(len(s)), nfft))
    lsp = db(sp)
    cand = np.where((lsp[1:-1] > lsp[:-2]) & (lsp[1:-1] >= lsp[2:]))[0] + 1
    cand = cand[np.argsort(lsp[cand])[::-1]]
    out = []
    for k in cand:
        if len(out) == n:
            break
        a, b, c = lsp[k - 1], lsp[k], lsp[k + 1]
        p = 0.5 * (a - c) / (a - 2 * b + c) if a - 2 * b + c else 0
        f = (k + p) * rate / nfft
        if f < 20 or any(abs(f - g) < 3 * rate / len(s) for g, _ in out):
            continue
        out.append((f, b))
    top = max(v for _, v in out)
    return [(f, v - top) for f, v in sorted(out)]


def compare(hw_path, emu_path, svg=None, hop=0.01):
    xh, rh = read_wav(hw_path)
    xe, re_ = read_wav(emu_path)
    # Both files start at note-script time 0 (hardware to within ~10 ms of buffering). Refine with the
    # first onset; the difference is the hardware MIDI-to-sound latency.
    oh, oe = onset(xh, rh), onset(xe, re_)
    if abs(oh - oe) > 0.25:
        print(f'warning: onsets differ by {(oh - oe) * 1000:.0f} ms, aligning on script time only')
        oh = oe = 0.0
    xh, xe = xh[int(oh * rh):], xe[int(oe * re_):]
    # Mono signals: the dry D-550 output is mono (L = R); in the emulator L/R are the LA32 A/B
    # accumulator groups (CTRL pan 7 / pan 0), which add up to the full partial output.
    yh, ye = xh.mean(axis=1, keepdims=True), xe.sum(axis=1, keepdims=True)
    eh, ee = frames_rms(xh, rh, hop), frames_rms(xe, re_, hop)
    n = min(len(eh), len(ee))
    eh, ee = eh[:n], ee[:n]
    mh, me = db(frames_rms(yh, rh, hop)[:n, 0]), db(frames_rms(ye, re_, hop)[:n, 0])
    loud = (mh > mh.max() - 30) & (me > me.max() - 30)
    offset = np.median(mh[loud] - me[loud]) if loud.any() else 0.0
    d = mh - me - offset
    print(f'onset: hw {oh * 1000:.1f} ms, emu {oe * 1000:.1f} ms after script time 0 (aligned on these; '
          f'hw - emu = {(oh - oe) * 1000:+.1f} ms)')
    print(f'peak level: hw {db(np.abs(xh).max()):.1f} dBFS, emu {db(np.abs(xe).max()):.1f} dBFS; '
          f'level offset hw-emu (mono, median of loud frames) {offset:+.1f} dB')
    for name, e in (('hw ', eh), ('emu', ee)):
        l, r = db(np.sqrt((e[:, 0] ** 2).mean())), db(np.sqrt((e[:, 1] ** 2).mean()))
        print(f'stereo {name}: L {l:.1f} dB, R {r:.1f} dB, R-L {r - l:+.1f} dB' + ('  (L = A group, R = B group)' if name == 'emu' else ''))
    print(f'envelope difference after level offset (frames within 30 dB of peak): '
          f'mean |d| {np.abs(d[loud]).mean():.1f} dB, max {np.abs(d[loud]).max():.1f} dB' if loud.any() else 'no loud frames')
    print('\n   time    hw dB   emu dB    diff')
    step = max(1, int(0.1 / hop))
    for i in range(0, n, step):
        print(f'{i * hop:7.2f} {mh[i]:8.1f} {me[i] + offset:8.1f} {d[i]:+7.1f}')
    t_peak = 0.3
    dur = 0.5
    print(f'\nspectral peaks, {t_peak:.1f}-{t_peak + dur:.1f} s after onset (Hz, dB rel. strongest):')
    ph, pe = peaks(yh, rh, t_peak, dur), peaks(ye, re_, t_peak, dur)
    for i in range(max(len(ph), len(pe))):
        a = f'{ph[i][0]:9.1f} {ph[i][1]:6.1f}' if i < len(ph) else ' ' * 16
        b = f'{pe[i][0]:9.1f} {pe[i][1]:6.1f}' if i < len(pe) else ''
        print(f'  hw {a}    emu {b}')
    if svg:
        write_svg(svg, hop, mh, me + offset)
        print(f'\nplot: {svg}')
    return offset


def write_svg(path, hop, a, b, w=900, h=360, floor=-90):
    top = np.ceil(max(a.max(), b.max()) / 10) * 10
    n = len(a)

    def pts(v):
        return ' '.join(f'{40 + i * (w - 50) / n:.1f},{10 + (top - max(x, floor)) * (h - 40) / (top - floor):.1f}'
                        for i, x in enumerate(v))
    grid = ''.join(f'<line x1="40" x2="{w - 10}" y1="{10 + (top - g) * (h - 40) / (top - floor):.1f}" '
                   f'y2="{10 + (top - g) * (h - 40) / (top - floor):.1f}" stroke="#ddd"/>'
                   f'<text x="2" y="{14 + (top - g) * (h - 40) / (top - floor):.1f}" font-size="10">{g:.0f}</text>'
                   for g in np.arange(floor, top + 1, 10))
    secs = ''.join(f'<text x="{40 + s / hop * (w - 50) / n:.1f}" y="{h - 12}" font-size="10">{s:g}s</text>'
                   for s in range(0, int(n * hop) + 1))
    open(path, 'w').write(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" style="background:#fff">{grid}{secs}'
        f'<polyline fill="none" stroke="#1f77b4" stroke-width="1.2" points="{pts(a)}"/>'
        f'<polyline fill="none" stroke="#d62728" stroke-width="1.2" points="{pts(b)}"/>'
        f'<text x="{w - 200}" y="20" font-size="12" fill="#1f77b4">hardware</text>'
        f'<text x="{w - 120}" y="20" font-size="12" fill="#d62728">emulator</text></svg>\n')


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)

    def common(p, out_help):
        p.add_argument('notes')
        p.add_argument('--patch', help='SysEx file for the temp area (d50syx.py temp)')
        p.add_argument('-o', '--out', required=True, help=out_help)
        p.add_argument('--tail', type=float, default=2.0, help='seconds recorded after the last event')
        p.add_argument('--audio', default='hw:1,0')
        p.add_argument('--midi', default='/dev/snd/midiC1D0')
        p.add_argument('--channels', type=lambda s: [int(c) - 1 for c in s.split(',')], default=[0, 1],
                       help='interface inputs for L,R (1-based)')
        p.add_argument('--rate', type=int, default=96000)
        p.add_argument('--no-verify', action='store_true', help='skip the RQ1 read-back of the patch')
        p.add_argument('--boot', type=float, default=10.0, help='emulator: seconds before the patch is sent')
        p.add_argument('--settle', type=float, default=2.0, help='emulator: seconds between patch and notes')
        p.add_argument('--la32-log', help='emulator: also write the LA32 register log')

    common(sub.add_parser('run'), 'output directory')
    common(sub.add_parser('hw'), 'output WAV')
    common(sub.add_parser('emu'), 'output WAV')
    c = sub.add_parser('compare')
    c.add_argument('hw')
    c.add_argument('emu')
    c.add_argument('--svg')
    sub.add_parser('sync')
    sub.add_parser('check')
    a = ap.parse_args()

    if a.cmd in ('sync', 'check'):
        sys.exit(1 if host_sync(a.cmd == 'check') else 0)
    if a.cmd == 'hw':
        capture_hw(a, a.out)
    elif a.cmd == 'emu':
        capture_emu(a, a.out)
    elif a.cmd == 'compare':
        compare(a.hw, a.emu, a.svg)
    else:
        os.makedirs(a.out, exist_ok=True)
        hw, emu = os.path.join(a.out, 'hw.wav'), os.path.join(a.out, 'emu.wav')
        if not a.la32_log:
            a.la32_log = os.path.join(a.out, 'emu.la32')
        capture_hw(a, hw)
        capture_emu(a, emu)
        compare(hw, emu, os.path.join(a.out, 'envelope.svg'))


if __name__ == '__main__':
    main()
