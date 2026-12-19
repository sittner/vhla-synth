#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""A MIDI script of the firmware track (fw/cov/*.txt, the format of d550emu --midi-in) played to the instrument, with
everything the instrument sends logged with its time and, on request, the audio outputs recorded: what the emulator
showed, played on the D-550 with its own EPROM image.

  fwbench.py play SCRIPT -o OUT [--audio] [--ab] [--dbg PORT] [--skip S] [--tail S] [--takes N]
                  [--host USER@HOST | --host local] [--midi-dev PATH] [--audio-dev DEV]
        SCRIPT  lines "<seconds> <hex bytes>" and "<seconds> @FILE.syx <ms>" (the file's messages, <ms> apart);
                "+tm1:" lines are the emulator's alone and are refused
        OUT     OUT.json: sent [[t, hex]], recv [[t, hex]] (one entry per chunk the port delivered; t in seconds of
                the script less --skip; a chunk's time is the time it was read: USB delivery, about 1 ms coarse);
                OUT.wav with --audio (inputs 1 + 2 of the interface, 24 bit, sample 0 = time 0, within about 10 ms)
        --ab    the A/B bench: OUT.wav has all four inputs, 1 + 2 the D-550, 3 + 4 the FPGA clone
                behind the D-550's MIDI THRU (implies --audio; read it with `channels`, not `audio`)
        --dbg   PORT on the bench host (the clone's debug stream, 921 600 baud): its bytes into OUT.dbg (raw, as
                hdl/vhla_synth/tools/s5dbg.py reads them), OUT.json's "dbg" = [[t, offset]] per chunk read
        --skip  seconds cut from the script's times (default: the first event's time less 0.5: the emulator's
                scripts wait for its boot)
        --tail  seconds logged after the last event (default 2)
        --takes N        the script N times in a row, 3 s between: OUT1 ... OUTN (each a take of its own files)
        --host           the bench host (default: benchhost.py's, BENCH_HOST); `local`: the devices hang on this
                         machine, nothing is copied
        --midi-dev       the MIDI port's raw device there (default benchhost.MIDI, /dev/snd/midiC1D0)
        --audio-dev      the ALSA capture device there (default benchhost.AUDIO, hw:1,0; four inputs, 48 kHz, S32_LE)
  fwbench.py devices [--host USER@HOST | --host local]
        what the host has: capture devices (arecord -l), raw MIDI ports, serial adapters: the values for --audio-dev
        (hw:CARD,0), --midi-dev (/dev/snd/midiC<CARD>D0) and --dbg
  fwbench.py emu SCRIPT -o OUT [--audio] [--boot S] [--fast] [--usb] [--binary PATH] [emulator options]
        the same script in build/d550emu, OUT.json (and OUT.wav with --audio) in the same form: recv = one entry per byte, its time the write of
        TXB (so the byte is on the line from then, 320 us).  --boot: seconds added to the script's times (default 8 less
        the first event's time + 0.5, i.e. `play`'s time 0 is the emulator's second 8; 0 for a script that waits
        itself).  The emulator runs in its cycle mode (its default, the mode the instrument's times were found to
        agree with; --cycle is passed all the same); --fast: the emulator's --fast.  --binary PATH: another
        emulator binary (a scratch build) instead of build/d550emu; OUT.json names the binary it ran.
        --usb: the bytes as the bench's interface sends them (a status byte with every message, 353 us per byte):
        needed wherever the script's rate matters.  Lines of an extra `--watch LO-HI` are kept in OUT.json (watch)
  fwbench.py lines OUT.wav T0 T1 STEP FLO FHI [FLO FHI ...]
        the strongest spectral line of each band FLO ... FHI Hz in windows of STEP seconds from T0 to T1 (the middle 60 %
        of each): frequency, semitones against the band's first window, level
  fwbench.py starts OUT.wav [MS]
        every note of a recording with silence between the notes: its onset and the pitch of its first MS (default 20)
        milliseconds and of the 20 ms behind them (autocorrelation, 60 ... 1500 Hz); then the count per start pitch
  fwbench.py notes OUT.wav
        every note of a recording with silence between the notes: onset, length, level (RMS of the note's middle
        half), attack (from the onset until the 10 ms RMS is within 3 dB of that level)
  fwbench.py watch arm [VOLT] | state
        the scope waits (single, normal sweep) for a falling edge on CH2 = CPU pin 17 (NMI) below VOLT (default 3.0);
        `state` says whether it has triggered.  The EPROM's NMI slot (L:2003) is FF FF FF: one edge sends the firmware
        through CALLT [7EH] to FFFFH (the state `cpubus.py where` shows as cycles at 7E / FF).  Arm it after the load
  fwbench.py host JOB.json      the part that runs on the bench host (benchhost.py; `play` copies this file there)

The instrument must run the firmware: python3 model/tools/benchhost.py eprom IMAGE (the D-550's EPROM image, your own dump:
python3 model/tools/need.py --path eprom names its place)
"""
import json
import os
import select
import subprocess
import sys
import threading
import time
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RATE = 48000


def flatten(path):
    """the script as [(seconds, bytes)], files expanded as the emulator does it"""
    ev = []
    for line in open(path):
        line = line.split('#')[0].strip()
        if not line:
            continue
        t, rest = line.split(None, 1)
        t = float(t)
        if rest.startswith('+tm1:'):
            sys.exit(f'{path}: a "+tm1:" line needs the emulator\'s timer; not for the instrument')
        if rest.startswith('@'):
            name, *gap = rest[1:].split()
            gap = float(gap[0]) / 1000 if gap else 0.03
            data = open(os.path.join(ROOT, name), 'rb').read()
            i = 0
            while (s := data.find(b'\xf0', i)) >= 0:
                e = data.find(b'\xf7', s)
                ev.append((t, data[s:e + 1]))
                t += (e + 1 - s) * 320e-6 + gap
                i = e + 1
        else:
            ev.append((t, bytes(int(x, 16) for x in rest.split())))
    return sorted(ev, key=lambda e: e[0])


def host(job):
    j = json.load(open(job))
    events = [(t, bytes.fromhex(h)) for t, h in j['events']]
    length = (events[-1][0] if events else 0) + j['tail']
    fd = os.open(j['midi'], os.O_RDWR | os.O_NONBLOCK)
    while select.select([fd], [], [], 0.2)[0]:              # what was waiting in the port
        os.read(fd, 4096)
    rec, frames = None, [0]
    raw = j['out'] + '.raw'                                 # on the disk: a long --ab take does not fit the host's RAM
    if j['audio']:
        rec = subprocess.Popen(['arecord', '-q', '-t', 'raw', '-D', j['audio'], '-c', '4', '-f', 'S32_LE', '-r', str(RATE),
                                '--buffer-time=500000', '--period-time=10000'], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE)
        rawf = open(raw, 'wb')
        import collections
        q, rec_err, done = collections.deque(), [], [False]

        def reader():                                       # never waits for the disk: a stall there must not reach ALSA
            while b := rec.stdout.read1(65536):
                q.append(b)
                frames[0] += len(b) // 16
            done[0] = True

        def writer():
            while not done[0] or q:
                if q:
                    rawf.write(q.popleft())
                else:
                    time.sleep(0.005)
        rth = threading.Thread(target=reader, daemon=True)
        wth = threading.Thread(target=writer, daemon=True)
        eth = threading.Thread(target=lambda: rec_err.append(rec.stderr.read().decode(errors='replace')), daemon=True)
        rth.start(); wth.start(); eth.start()
        t_wait = time.monotonic()
        while frames[0] < RATE * 0.3:                       # let the stream settle
            if rec.poll() is not None or time.monotonic() - t_wait > 5:
                sys.exit('arecord does not deliver')
            time.sleep(0.005)
    recv, stop = [], [False]
    dbg, dbg_t, ser = [], [], None
    if j.get('dbg'):
        import serial
        ser = serial.Serial(j['dbg'], 921600, timeout=0.02)
        ser.reset_input_buffer()
    t0 = time.monotonic()
    if ser:
        def dbg_reader():
            n = 0
            while not stop[0]:
                b = ser.read(65536)
                if b:
                    dbg_t.append((time.monotonic() - t0, n))
                    dbg.append(b)
                    n += len(b)
        dth = threading.Thread(target=dbg_reader, daemon=True)
        dth.start()
    f0 = frames[0]

    def listen():
        while not stop[0]:
            if select.select([fd], [], [], 0.05)[0]:
                b = os.read(fd, 4096)
                recv.append((time.monotonic() - t0, b.hex()))
    th = threading.Thread(target=listen, daemon=True)
    th.start()
    sent = []
    for t, b in events:
        while (d := t0 + t - time.monotonic()) > 0:
            time.sleep(min(d, 0.0005))
        sent.append((time.monotonic() - t0, b.hex()))
        while b:                                            # a long message: the port takes it in parts
            try:
                b = b[os.write(fd, b):]
            except BlockingIOError:
                time.sleep(0.001)
    while time.monotonic() - t0 < length:
        time.sleep(0.01)
    stop[0] = True
    th.join()
    out = dict(sent=sent, recv=recv)
    if ser:
        dth.join()
        ser.close()
        open(j['out'] + '.dbg', 'wb').write(b''.join(dbg))
        out['dbg'] = dbg_t
    if rec:
        while frames[0] < f0 + length * RATE and rec.poll() is None:
            time.sleep(0.01)
        rec.terminate()
        rec.wait()
        rth.join(); wth.join(); eth.join()
        rawf.close()
        if rec_err and rec_err[0].strip():                  # an overrun = samples lost: the take is void
            out['arecord'] = rec_err[0].strip()
        import numpy as np
        x = np.memmap(raw, '<i4', 'r')
        x = x[:len(x) // 4 * 4].reshape(-1, 4)[f0:f0 + int(length * RATE), :j.get('channels', 2)]
        with wave.open(j['out'] + '.wav', 'wb') as w:
            w.setnchannels(x.shape[1]); w.setsampwidth(3); w.setframerate(RATE)
            for i in range(0, len(x), RATE * 10):
                w.writeframes(np.ascontiguousarray(x[i:i + RATE * 10]).astype('<i4').view(np.uint8).reshape(-1, 4)[:, 1:].tobytes())
        out['frames'] = len(x)
        del x
        os.unlink(raw)
    json.dump(out, open(j['out'] + '.json', 'w'))


def bench(host):
    """benchhost, talking to HOST (None: BENCH_HOST)"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cpuroot
    sys.path.append(cpuroot.cpu('model', 'tools'))         # benchhost.py, the CPU side's
    import benchhost
    if host and host != 'local':
        benchhost.HOST = host
    return benchhost


def play(script, out, audio=False, skip=None, tail=2.0, channels=2, dbg=None, host=None, midi_dev=None, audio_dev=None):
    """play SCRIPT on the instrument; the dictionary of OUT.json"""
    benchhost = bench(host)
    ev = flatten(script) if isinstance(script, str) else script
    if skip is None:
        skip = max(ev[0][0] - 0.5, 0) if ev else 0
    name = os.path.basename(out)
    job = dict(events=[(t - skip, b.hex()) for t, b in ev], tail=tail, midi=midi_dev or benchhost.MIDI,
               audio=(audio_dev or benchhost.AUDIO) if audio else None, out=f'{benchhost.DIR}/fwbench/' + name, channels=channels, dbg=dbg)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    if host == 'local':                                     # the devices are here: the host part writes OUT.* itself
        job['out'] = os.path.abspath(out)
        json.dump(job, open(out + '.job.json', 'w'))
        r = subprocess.run([sys.executable, os.path.abspath(__file__), 'host', out + '.job.json'])
        if r.returncode:
            sys.exit('fwbench: the host part failed')
        os.unlink(out + '.job.json')
        d = json.load(open(out + '.json'))
        if d.get('arecord'):
            sys.exit(f'fwbench: VOID TAKE, the recorder reported: {d["arecord"]} (files kept: {out}.*)')
        return d
    json.dump(job, open(out + '.job.json', 'w'))
    benchhost.run(f'mkdir -p {benchhost.DIR}/fwbench', check=True)
    benchhost.put([out + '.job.json', os.path.abspath(__file__)], f'{benchhost.DIR}/fwbench/')
    r = benchhost.run(f'python3 {benchhost.DIR}/fwbench/fwbench.py host {benchhost.DIR}/fwbench/{name}.job.json')
    if r.returncode:
        sys.exit('fwbench: the host part failed')
    os.unlink(out + '.job.json')
    benchhost.get(f'{benchhost.DIR}/fwbench/{name}.json', out + '.json')
    if audio:
        benchhost.get(f'{benchhost.DIR}/fwbench/{name}.wav', out + '.wav')
    if dbg:
        benchhost.get(f'{benchhost.DIR}/fwbench/{name}.dbg', out + '.dbg')
    benchhost.run(f'rm -f {benchhost.DIR}/fwbench/{name}.*')
    d = json.load(open(out + '.json'))
    if d.get('arecord'):
        sys.exit(f'fwbench: VOID TAKE, the recorder reported: {d["arecord"]} (files kept: {out}.*)')
    return d


USB_BYTE = 353e-6       # the bench's interface (UMC404HD), measured 2026-11-27: 6000 x FEH in 2110 ms; 2000 note messages
                        # written in running status in 2118 ms = 3 bytes each: it sends a status byte with every message


def as_interface(ev):
    """the events as the bench's USB MIDI interface puts them on the line: running status written out, one byte every
    USB_BYTE, a message when the line is free; one event per message"""
    out, free, status = [], 0.0, 0                          # running status lasts over the events, as on the line
    for t, b in ev:
        msgs, i = [], 0
        while i < len(b):
            c = b[i]
            if c == 0xf0:
                e = b.index(0xf7, i) + 1
                msgs.append(b[i:e]); i = e; status = 0
            elif c >= 0xf8:
                msgs.append(b[i:i + 1]); i += 1
            else:
                if c & 0x80:
                    status = c; i += 1
                n = 1 if status >> 4 in (0xc, 0xd) else 2
                msgs.append(bytes([status]) + b[i:i + n]); i += n
        for m in msgs:
            t = max(t, free)
            out.append((t, m))
            free = t + len(m) * USB_BYTE
    return out


def emu(script, out, boot=None, tail=2.0, fast=False, extra=(), audio=False, usb=False, binary=None):
    """SCRIPT in the emulator (build/d550emu, or the binary BINARY); the dictionary of OUT.json (times as `play` gives them
    with its default --skip)"""
    ev = flatten(script) if isinstance(script, str) else script
    if usb:
        ev = as_interface(ev)
    skip = max(ev[0][0] - 0.5, 0) if ev else 0
    if boot is None:
        boot = 8.0 - skip
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out + '.emu.txt', 'w') as f:
        for t, b in ev:
            f.write(f'{t + boot:.6f} {b.hex(" ")}\n')
    fw = os.path.join(ROOT, 'roms', 'firmware')
    binary = os.path.abspath(binary) if binary else os.path.join(ROOT, 'build', 'd550emu')
    if not os.access(binary, os.X_OK):
        sys.exit(f'fwbench.py emu: {binary} is not an executable')
    cmd = [binary, '--irom', fw + '/d78312g-022_15179266.ic25', '--eprom', fw + '/D550-V1.02.bin',
           '--seconds', f'{ev[-1][0] + boot + tail:.3f}', '--midi-in', out + '.emu.txt', '--watch', 'FF57:w',
           '--watch-log', out + '.emu.watch', '--fast' if fast else '--cycle', *(['--wav', out + '.full.wav'] if audio else []),
           *extra]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode or 'FAULT' in r.stderr:
        sys.exit('emulator failed:\n' + r.stderr[-2000:])
    if audio:                                               # cut to the script's time 0, as `play` records
        with wave.open(out + '.full.wav') as w:
            par = w.getparams()
            w.readframes(int(round((boot + skip) * par.framerate)))
            data = w.readframes(par.nframes)
        with wave.open(out + '.wav', 'wb') as w:
            w.setparams(par); w.writeframes(data)
        os.unlink(out + '.full.wav')
    recv, watch = [], []
    for line in open(out + '.emu.watch'):
        w = line.split()
        if (float(w[0]) / 1e6 - boot - skip) > 0:
            if w[2] == 'R:FF57':
                recv.append((float(w[0]) / 1e6 - boot - skip, w[3].lower()))
            else:                                           # an extra --watch of the caller: time, the log's line
                watch.append((float(w[0]) / 1e6 - boot - skip, ' '.join(w[1:])))
    os.unlink(out + '.emu.watch')
    d = dict(sent=[(t - skip, b.hex()) for t, b in ev], recv=recv, watch=watch, emulator=cmd[7:], binary=binary)
    json.dump(d, open(out + '.json', 'w'))
    return d


def messages(recv):
    """[(time of the chunk that held the message's last byte, message)] from the chunks; real-time bytes apart"""
    out, cur = [], b''
    for t, h in recv:
        for c in bytes.fromhex(h):
            if c >= 0xf8:
                out.append((t, bytes([c])))
            elif c == 0xf0:
                cur = bytes([c])
            elif cur:
                cur += bytes([c])
                if c == 0xf7:
                    out.append((t, cur)); cur = b''
            else:
                out.append((t, bytes([c])))
    return out


def audio(path):
    """(rate, mono samples as float, full scale 1) of a recording of `play` (24 bit) or `emu` (16 bit)"""
    import numpy as np
    with wave.open(path) as w:
        n, ch, width, rate = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = np.frombuffer(w.readframes(n), np.uint8).reshape(-1, width)
    x = np.zeros(len(raw), np.int32)
    for i in range(width):
        x |= raw[:, i].astype(np.int32) << (8 * i + 32 - 8 * width)
    return rate, (x.reshape(-1, ch).astype(float) / 2 ** 31).mean(axis=1)


def channels(path):
    """(rate, samples as float [frame, channel], full scale 1) of a recording, every channel (`play --ab`: 0, 1 the
    D-550's left and right, 2, 3 the clone's)"""
    import numpy as np
    with wave.open(path) as w:
        n, ch, width, rate = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = np.frombuffer(w.readframes(n), np.uint8).reshape(-1, width)
    x = np.zeros(len(raw), np.int32)
    for i in range(width):
        x |= raw[:, i].astype(np.int32) << (8 * i + 32 - 8 * width)
    return rate, x.reshape(-1, ch).astype(float) / 2 ** 31


def peak(rate, x, t0, t1, flo, fhi):
    """(frequency, level in dB) of the strongest spectral line between flo and fhi Hz in the seconds t0 ... t1"""
    import numpy as np
    seg = x[int(t0 * rate):int(t1 * rate)]
    n = 1 << 18
    sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), n))
    lo, hi = int(flo * n / rate), int(fhi * n / rate)
    k = lo + int(np.argmax(sp[lo:hi]))
    a, b, c = np.log(sp[k - 1:k + 2] + 1e-30)
    return (k + 0.5 * (a - c) / (a - 2 * b + c)) * rate / n, 20 * np.log10(sp[k] * 4 / len(seg) + 1e-30)


def f0(rate, seg):
    """the pitch of a short piece by its autocorrelation, 60 ... 1500 Hz"""
    import numpy as np
    seg = seg - seg.mean()
    n = len(seg)
    ac = np.correlate(seg, seg, 'full')[n - 1:]
    ac = ac / (np.arange(n, 0, -1) * (ac[0] / n + 1e-30))           # unbiased, normalised
    lo, hi = int(rate / 1500), min(int(rate / 60), n * 2 // 3)
    k = lo + int(np.argmax(ac[lo:hi]))
    while True:                                             # the shortest lag that is nearly as good (not a multiple)
        for d in (2, 3, 4, 5):
            j = round(k / d)
            if j >= lo and ac[j - 1:j + 2].max() > 0.85 * ac[k]:
                k = j - 1 + int(np.argmax(ac[j - 1:j + 2]))
                break
        else:
            break
    a, b, c = ac[k - 1:k + 2]
    return rate / (k + 0.5 * (a - c) / (a - 2 * b + c + 1e-30))


def starts(path, ms=20.0):
    """[(onset in seconds, pitch of the first ms, pitch of the 20 ms behind)] of the notes of a recording"""
    import numpy as np
    rate, x = audio(path)
    w = rate // 1000
    env = np.sqrt(np.convolve(x * x, np.ones(w) / w, 'same'))
    th = max(10 * np.percentile(env, 2), 0.1 * np.percentile(env, 95))
    on = env > th
    out, i, quiet = [], 0, int(0.03 * rate)
    while True:
        j = np.argmax(on[i:])
        if not on[i + j]:
            break
        i += j
        if i >= quiet and not on[i - quiet:i].any() and i + int((ms + 20) * rate / 1000) < len(x):
            a, b = i + int(0.001 * rate), i + int(ms * rate / 1000)
            out.append((i / rate, f0(rate, x[a:b]), f0(rate, x[b:b + int(0.02 * rate)])))
        k = np.argmin(on[i:])
        if on[i + k]:
            break
        i += k
    return out


def notes(path):
    """[(onset s, length s, attack in ms: onset to 3 dB below the level, level dB)] of the notes of a recording"""
    import numpy as np
    rate, x = audio(path)
    w = rate // 500
    env = np.sqrt(np.convolve(x * x, np.ones(w) / w, 'same'))
    th = max(10 * np.percentile(env, 2), 0.02 * np.percentile(env, 99))      # the floor: the quietest 2 %
    on = env > th
    edges = np.flatnonzero(np.diff(on.astype(int)))
    out, i = [], 0
    seg = []
    for a, b in zip(edges[::2], edges[1::2]) if not on[0] else zip(edges[1::2], edges[2::2]):
        if seg and a - seg[-1][1] < 0.05 * rate:            # a dip inside a note
            seg[-1] = (seg[-1][0], b)
        else:
            seg.append((a, b))
    for a, b in seg:
        if b - a < 0.02 * rate:
            continue
        mid = x[a + (b - a) // 4:b - (b - a) // 4]
        level = np.sqrt((mid * mid).mean())
        e = np.sqrt(np.convolve(x[a:b] ** 2, np.ones(5 * w) / (5 * w), 'same'))     # 10 ms RMS
        out.append((a / rate, (b - a) / rate, np.argmax(e > level / 2 ** 0.5) * 1000 / rate, 20 * np.log10(level + 1e-30)))
    return out


def main():
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == 'host':
        return host(a[1])
    if len(a) >= 2 and a[0] == 'watch' and a[1] in ('arm', 'state'):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from mso import MSO
        m = MSO()
        if a[1] == 'arm':
            for c in (':CHAN2:DISP 1', ':TIM:SCAL 200e-6', ':TIM:POS 0', ':TRIG:MODE EDGE', ':TRIG:EDGE:SOUR CHAN2',
                      ':TRIG:EDGE:SLOP NEG', ':TRIG:EDGE:LEV ' + (a[2] if len(a) > 2 else '3.0'), ':TRIG:SWE NORM'):
                m.w(c)
            m.q(':TER?')
            m.w(':SING')
            time.sleep(0.5)
        print(('triggered: an edge on NMI' if int(m.q(':TER?')) else 'not triggered') +
              ('; waiting' if int(m.q(':OPER:COND?')) >> 3 & 1 else '; stopped'))
        return
    if a and a[0] == 'devices':
        where = a[a.index('--host') + 1] if '--host' in a else None
        cmd = ('echo "capture devices (--audio-dev hw:CARD,0):"; arecord -l 2>&1 | grep -E "^(card|Karte)"; '
               'echo "raw MIDI ports (--midi-dev):"; ls /dev/snd/midiC* 2>&1; '
               'echo "serial adapters (--dbg):"; ls -l /dev/serial/by-id/ 2>&1 | tail -n +2; ls /dev/ttyUSB* 2>&1')
        if where == 'local':
            subprocess.run(cmd, shell=True)
        else:
            bench(where).run(cmd)
        return
    if len(a) in (2, 3) and a[0] == 'starts':
        import collections, math
        S = starts(a[1], *map(float, a[2:]))
        c = collections.Counter(round(12 * math.log2(f / 261.63)) for _, f, _ in S)
        print(f'{len(S)} notes; semitones of the first piece against C4: ' + ', '.join(f'{k:+d}: {v}' for k, v in sorted(c.items())))
        common = c.most_common(1)[0][0]
        for t, f, g in S:
            if round(12 * math.log2(f / 261.63)) != common:
                print(f'  {t:8.3f} s  {f:7.1f} Hz ({12 * math.log2(f / 261.63):+6.2f} st), then {g:7.1f} Hz ({12 * math.log2(g / 261.63):+6.2f} st)')
        return
    if len(a) == 2 and a[0] == 'notes':
        for t, ln, att, db in notes(a[1]):
            print(f'{t:8.3f} s  length {ln:6.3f} s  attack {att:7.1f} ms  level {db:6.1f} dB')
        return
    if len(a) >= 7 and a[0] == 'lines':
        import math
        rate, x = audio(a[1])
        t0, t1, step = map(float, a[2:5])
        bands = [(float(a[i]), float(a[i + 1])) for i in range(5, len(a) - 1, 2)]
        ref = [None] * len(bands)
        t = t0
        while t < t1 - 1e-9:
            row = f'{t:7.2f} s'
            for i, (lo, hi) in enumerate(bands):
                f, db = peak(rate, x, t + 0.2 * step, t + 0.8 * step, lo, hi)
                ref[i] = ref[i] or f
                row += f'   {f:8.2f} Hz {12 * math.log2(f / ref[i]):+6.2f} st {db:6.1f} dB'
            print(row)
            t += step
        return
    if len(a) < 4 or a[0] not in ('play', 'emu') or '-o' not in a:
        sys.exit(__doc__)
    opt = dict(audio=True) if '--audio' in a or '--ab' in a else {}
    if '--ab' in a:
        opt['channels'] = 4
        a.remove('--ab')
    if '--dbg' in a:
        opt['dbg'] = a[a.index('--dbg') + 1]
        del a[a.index('--dbg'):a.index('--dbg') + 2]
    for k in ('skip', 'tail', 'boot'):
        if '--' + k in a:
            opt[k] = float(a[a.index('--' + k) + 1])
            del a[a.index('--' + k):a.index('--' + k) + 2]
    takes = 1
    if a[0] == 'play':
        for k in ('host', 'midi-dev', 'audio-dev'):
            if '--' + k in a:
                opt[k.replace('-', '_')] = a[a.index('--' + k) + 1]
                del a[a.index('--' + k):a.index('--' + k) + 2]
        if '--takes' in a:
            takes = int(a[a.index('--takes') + 1])
            del a[a.index('--takes'):a.index('--takes') + 2]
    out = a[a.index('-o') + 1]
    del a[a.index('-o'):a.index('-o') + 2]
    if a[0] == 'emu':
        if '--binary' in a:
            opt['binary'] = a[a.index('--binary') + 1]
            del a[a.index('--binary'):a.index('--binary') + 2]
        r = emu(a[1], out, fast='--fast' in a, usb='--usb' in a, extra=[x for x in a[2:] if x not in ('--fast', '--audio', '--usb')], **opt)
    elif takes > 1:
        for i in range(1, takes + 1):
            r = play(a[1], out + str(i), **opt)
            print(f'take {i} of {takes}: {len(r["sent"])} events sent, {sum(len(bytes.fromhex(h)) for _, h in r["recv"])} '
                  f'bytes received -> {out}{i}.json', flush=True)
            if i < takes:
                time.sleep(3.0)
        return
    else:
        r = play(a[1], out, **opt)
    m = messages(r['recv'])
    print(f'{len(r["sent"])} events sent, {sum(len(bytes.fromhex(h)) for _, h in r["recv"])} bytes received '
          f'({sum(1 for _, x in m if x[0] == 0xf0)} exclusive messages) -> {out}.json')


if __name__ == '__main__':
    main()
