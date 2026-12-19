#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""s5cutpi.py: the Raspberry Pi's part of the power-cut campaign on the board (the VM's part and the judge: s5cut.py;
the campaign ran, hdl/vhla_synth/README.md 10). Run a step that switches the board or sends MIDI only with
the bench set up and nothing else using the board.

It runs ON THE PI (plain Python 3; it imports nothing from this repository, so the one file is copied there):

    python3 s5cutpi.py serve [options]     a command loop on stdin / stdout: the VM's s5cut.py drives it over one ssh
                                           connection (JSON lines), or a person types the same commands by hand for the
                                           first steps (plain words: "power on", "pf low", "sense", "quit")
    python3 s5cutpi.py selftest            every command against a fake GPIO / fake serial ports (no device opened)

What it switches (the bench's wiring, hdl/vhla_synth/README.md 5):
  --pin-power BCM   the high-side switch's driver (a P-channel MOSFET, an NPN driving its gate): 1 = the board's 5 V
                    on, 0 = off. Claimed as an output at 0 when the loop starts; 0 again on quit, on EOF (the ssh
                    connection gone) and on any error.
  --pin-pf BCM      J2-18 (the power-fail input, the FPGA's pull-up to 3.3 V) through about 1 kOhm, open drain: "low"
                    = an output at 0, "released" = an input with no bias (the FPGA's pull-up alone sets the level;
                    the Pi's own default pull-down would fight it). Released when the loop starts.
  --pin-sense BCM   optional (-1 = none): the module's 3.3 V through 10 kOhm, an input with the pull-down: 1 = the
                    rail up. Lets the loop see the rail gone before the next power-on and time its fall.

The GPIO library (--gpio): lgpio (Raspberry Pi OS: the package python3-lgpio, which gpiozero uses since Bookworm) or
gpiod (python3-libgpiod, the version 2 API: request_lines / LineSettings; Bookworm's Debian package is still the old
1.6 API, which this script does not support). WHICH ONE IS INSTALLED MUST BE CHECKED ON THE PI:
    python3 -c 'import lgpio; print(lgpio.LGPIO_PY_VERSION)'
    python3 -c 'import gpiod; print(gpiod.__version__)'
pyserial (python3-serial) for the MIDI adapter and the debug stream's adapter. The user running it must be in the
groups gpio and dialout. Real-time priority (SCHED_FIFO) is tried and reported (needs root or CAP_SYS_NICE); without
it the timed steps still run, with the larger outliers the hello and every answer report.

Commands (JSON {"op": ..., ...} or plain words; every answer is one JSON line, "ok": true or false):
  hello                               the library, the pins, real-time priority, the clock
  power on|off                        the switch; answer: t (monotonic ns)
  pf low|release                      J2-18
  sense                               the 3.3 V sense input (null without one)
  wait_off MS                         power off, then wait MS ms; with a sense input also until it reads 0 (the rail
                                      gone): answer t_fall (ns from the switch's write to the first 0 read, polled
                                      every 50 us) or "rail still up"
  midi HEX                            send bytes to the MIDI adapter; answer t0 / t1 / t2 (before write, after write,
                                      after the drain)
  edit_cut HEX MS                     send the bytes, then switch the power off MS ms after the drain returned;
                                      answer every timestamp and the gap really achieved
  pf_cut MS                           J2-18 low, then the power off MS ms later; answer both timestamps and the gap
  capture_start NAME / capture_stop   record the debug stream into NAME.bin (raw bytes) and NAME.idx (per read:
                                      the stream position after it and the monotonic ns of its return)
  get NAME                            a file of the run directory, base64 (the VM fetches the captures this way)
  log                                 the GPIO writes of this run (pin, level, t)
  quit                                power off, J2-18 released, exit
"""
import argparse, base64, gc, json, os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # s5dbg.py beside this file (edit_cut_nv)

NS = 1_000_000
SPIN = 5 * NS                                       # the last 5 ms of a timed wait are spun


def now():
    return time.monotonic_ns()


def until(t_ns):
    """wait until monotonic t_ns: sleep while more than SPIN remains, then spin (sleep's wake-up jitter on a Raspberry Pi is
    some 50-200 us, with millisecond outliers under load; the spin's error is the GPIO write's own few us). A wake-up
    later than SPIN shows in the answer's got_ms (the step is then repeated by the VM's loop: s5cut.py --tol-ms)"""
    while True:
        d = t_ns - now()
        if d <= 0:
            return
        if d > SPIN + NS:
            time.sleep((d - SPIN) / 1e9)


# ---- GPIO -----------------------------------------------------------------------------------------------------------
class GpioLgpio:
    def __init__(self, chip):
        import lgpio
        self.l = lgpio
        self.h = lgpio.gpiochip_open(chip)
        self.claimed = set()

    def _free(self, pin):
        if pin in self.claimed:
            self.l.gpio_free(self.h, pin)
            self.claimed.discard(pin)

    def output(self, pin, level):
        self._free(pin)
        self.l.gpio_claim_output(self.h, pin, level, self.l.SET_PULL_NONE)
        self.claimed.add(pin)

    def write(self, pin, level):
        self.l.gpio_write(self.h, pin, level)

    def input(self, pin, pull_down=False):
        self._free(pin)
        self.l.gpio_claim_input(self.h, pin, self.l.SET_PULL_DOWN if pull_down else self.l.SET_PULL_NONE)
        self.claimed.add(pin)

    def read(self, pin):
        return self.l.gpio_read(self.h, pin)

    def name(self):
        return 'lgpio %s' % getattr(self.l, 'LGPIO_PY_VERSION', '?')


class GpioGpiod:
    """libgpiod's version 2 Python API (gpiod.request_lines)"""
    def __init__(self, chip, pins):
        import gpiod
        from gpiod.line import Direction, Value, Bias
        self.g, self.D, self.V, self.B = gpiod, Direction, Value, Bias
        self.req = gpiod.request_lines('/dev/gpiochip%d' % chip, consumer='s5cutpi', config={
            p: gpiod.LineSettings(direction=Direction.INPUT, bias=Bias.DISABLED) for p in pins})

    def output(self, pin, level):
        self.req.reconfigure_lines({pin: self.g.LineSettings(direction=self.D.OUTPUT,
                                                             output_value=self.V.ACTIVE if level else self.V.INACTIVE)})

    def write(self, pin, level):
        self.req.set_value(pin, self.V.ACTIVE if level else self.V.INACTIVE)

    def input(self, pin, pull_down=False):
        self.req.reconfigure_lines({pin: self.g.LineSettings(direction=self.D.INPUT,
                                                             bias=self.B.PULL_DOWN if pull_down else self.B.DISABLED)})

    def read(self, pin):
        return 1 if self.req.get_value(pin) == self.V.ACTIVE else 0

    def name(self):
        return 'gpiod %s' % getattr(self.g, '__version__', '?')


class GpioFake:
    """the stand-in: every call recorded; the sense input follows the power pin (the rail falls FALL_NS after off)"""
    FALL_NS = 3 * NS

    def __init__(self, power, sense):
        self.ev = []
        self.mode = {}
        self.level = {}
        self.power, self.sense = power, sense
        self.t_off = None

    def output(self, pin, level):
        self.mode[pin] = 'out'
        self.write(pin, level)

    def write(self, pin, level):
        self.level[pin] = level
        self.ev.append((pin, 'out%d' % level, now()))
        if pin == self.power:
            self.t_off = None if level else now()

    def input(self, pin, pull_down=False):
        self.mode[pin] = 'in-pd' if pull_down else 'in'
        self.ev.append((pin, self.mode[pin], now()))

    def read(self, pin):
        if pin == self.sense:
            if self.level.get(self.power):
                return 1
            return 0 if self.t_off is None or now() - self.t_off >= self.FALL_NS else 1
        return self.level.get(pin, 0)

    def name(self):
        return 'fake'


# ---- serial ports ---------------------------------------------------------------------------------------------------
class FakeMidi:
    def __init__(self):
        self.sent = []

    def write(self, b):
        self.sent.append((bytes(b), now()))

    def flush(self):
        pass


class FakeDbg:
    """returns a file's bytes at 64 a ms from the capture's start (the stream's rate, roughly), by the elapsed time:
    the bytes keep the pace of a clock however late the reads come (edit_cut_nv's test maps the board's time on it)"""
    def __init__(self, path):
        self.data = open(path, 'rb').read() if path else b''
        self.pos = 0
        self.t0 = now()

    def read(self, n):
        time.sleep(0.001)
        upto = min(len(self.data), int((now() - self.t0) / NS * 64))
        b = self.data[self.pos:min(upto, self.pos + n)]
        self.pos += len(b)
        return b

    def reset_input_buffer(self):
        self.pos = 0                                    # every capture gets the whole made-up stream
        self.t0 = now()


class Capture:
    def __init__(self, port, path):
        self.port, self.path = port, path
        self.stop = threading.Event()
        self.data = bytearray()
        self.idx = []
        port.reset_input_buffer()
        self.th = threading.Thread(target=self.run, daemon=True)
        self.th.start()

    def run(self):
        while not self.stop.is_set():
            b = self.port.read(4096)
            if b:
                self.data += b
                self.idx.append((len(self.data), now()))

    def finish(self):
        self.stop.set()
        self.th.join(2)
        open(self.path + '.bin', 'wb').write(self.data)
        with open(self.path + '.idx', 'w') as f:
            for p, t in self.idx:
                f.write('%d %d\n' % (p, t))
        return len(self.data)


# ---- the loop -------------------------------------------------------------------------------------------------------
class Rig:
    def __init__(self, a, gpio, midi, dbg):
        self.a, self.g, self.midi_port, self.dbg = a, gpio, midi, dbg
        self.cap = None
        self.log = []
        os.makedirs(a.dir, exist_ok=True)
        # the safe state first: the board off, J2-18 released (what the Pi's boot left: both inputs with pull-down)
        self.g.output(a.pin_power, 0)
        self.g.input(a.pin_pf)
        if a.pin_sense >= 0:
            self.g.input(a.pin_sense, pull_down=True)
        self.on = False
        # the capture thread must not keep the timed steps waiting for the interpreter lock (5 ms by default)
        sys.setswitchinterval(0.0001)
        self.rt = False
        try:
            os.sched_setscheduler(0, os.SCHED_FIFO, os.sched_param(50))
            self.rt = True
        except (PermissionError, AttributeError, OSError):
            pass

    def _w(self, pin, level):
        t0 = now()
        self.g.write(pin, level)
        t1 = now()
        self.log.append((pin, level, t0, t1))
        return t0, t1

    def power(self, on):
        on = on in (True, 1, 'on', '1')
        t = self._w(self.a.pin_power, 1 if on else 0)
        self.on = on
        return dict(t=t[0], t_done=t[1])

    def pf(self, how):
        low = how in ('low', True, 1, '1')
        t0 = now()
        if low:
            self.g.output(self.a.pin_pf, 0)
        else:
            self.g.input(self.a.pin_pf)
        t1 = now()
        self.log.append((self.a.pin_pf, 0 if low else 'rel', t0, t1))
        return dict(t=t0, t_done=t1)

    def sense(self):
        return dict(sense=None if self.a.pin_sense < 0 else self.g.read(self.a.pin_sense))

    def wait_off(self, ms, low_ms=None):
        """the power off; with the sense input: t_fall (the switch's write -> the first 0 read). low_ms (off_low):
        return as soon as the sense has read 0 for low_ms without a break (a 1 restarts the count), bounded by ms;
        without it (wait_off) the whole ms"""
        r = self.power('off')
        t_off = r['t']
        t_fall = None
        if self.a.pin_sense >= 0:
            end = t_off + max(float(ms), 1) * NS
            while now() < end:
                if not self.g.read(self.a.pin_sense):
                    t_fall = now() - t_off
                    break
                until(now() + 50_000)
            if low_ms is not None and t_fall is not None:
                t_low = t_off + t_fall
                while now() < end:
                    if self.g.read(self.a.pin_sense):
                        t_low = None
                    elif t_low is None:
                        t_low = now()
                    if t_low is not None and now() - t_low >= float(low_ms) * NS:
                        return dict(t=t_off, t_fall=t_fall, t_back=now() - t_off)
                    until(now() + 1_000_000)
                return dict(ok=False, error='the sense not low for %s ms within %s ms of the switch' % (low_ms, ms),
                            t=t_off, t_fall=t_fall)
        until(t_off + float(ms) * NS)
        if self.a.pin_sense >= 0 and t_fall is None:
            return dict(ok=False, error='rail still up %s ms after the switch went off' % ms, t=t_off)
        return dict(t=t_off, t_fall=t_fall)

    def midi(self, hexs):
        b = bytes.fromhex(hexs)
        t0 = now()
        self.midi_port.write(b)
        t1 = now()
        self.midi_port.flush()                          # tcdrain: the driver's queue empty, not the wire's last bit
        t2 = now()
        return dict(t0=t0, t1=t1, t2=t2, n=len(b))

    def edit_cut(self, hexs, ms):
        gc.disable()
        try:
            m = self.midi(hexs)
            until(m['t2'] + float(ms) * NS)
            c = self.power('off')
        finally:
            gc.enable()
        return dict(m, t_cut=c['t'], t_cut_done=c['t_done'], want_ms=float(ms), got_ms=(c['t'] - m['t2']) / NS)

    def edit_cut_nv(self, hexs, ms, n_min, fallback_ms, timeout_ms=1500, gap_ms=20):
        """the cut timed on the board's clock: the MIDI edit, then the capture decoded live (s5dbg.Stream
        from 2.2 s before the edit's first byte: the epoch from the next EPOCH record) into an s5dbg.NvAim: the edit's
        last NV store (at least n_min behind its first MRX record, then 20 ms of board time without one), its board
        time put on the Pi's clock by the lowest (arrival - board time) of the last 2 s, and the power cut ms later.
        A later NV store moves the cut later until 50 ms before it; then the decode stops and the wait spins.
        The failure cases: no NV record by timeout_ms behind the drain -> no cut ('no_nv': the caller switches off
        as for a control); damage in the stream (a decode error or an OVF record) behind the edit's first MRX before
        the anchor stands -> the drain-timed cut at fallback_ms ('fallback': a lost store at the burst's end looks
        like its end, so the anchor cannot be trusted; the drain time is still an aimed cut and the judge places it
        from the bytes; a skip would cost the cycle); the anchor final after its fire time (the decode behind) ->
        the cut at once ('late')"""
        import s5dbg
        if not self.cap:
            return dict(ok=False, error='edit_cut_nv needs a running capture')
        ms, n_min, fallback_ms = float(ms), int(n_min), float(fallback_ms)
        timeout_ms, gap_ms = float(timeout_ms), float(gap_ms)
        cap = self.cap
        gc.disable()
        try:
            m = self.midi(hexs)
            t_start = m['t0']
            idx = list(cap.idx)
            start = 0
            for n, t in idx:
                if t <= t_start - 2200 * NS:
                    start = n
            st = s5dbg.Stream(start, s5dbg.AIM_WANT)
            aim = s5dbg.NvAim(t_start, n_min, gap_ms)
            j = next((k for k, (n, t) in enumerate(idx) if n > start), len(idx))
            mode, fire, work = None, None, 0
            t_dec = 0
            while True:
                k = len(cap.idx)
                if j < k:
                    t0 = now()
                    for n, t in cap.idx[j:k]:
                        recs, errs = st.feed(cap.data, n)
                        for e in errs:
                            aim.add(None, t, e)
                        for r in recs:
                            aim.add(r, t)
                    work += cap.idx[k - 1][0] - (cap.idx[j - 1][0] if j else start)
                    j = k
                    t_dec += now() - t0
                a, state = aim.anchor()
                if aim.damaged and mode is None and state is None:
                    mode, fire = 'fallback', m['t2'] + int(fallback_ms * NS)
                if state and mode is None:
                    if aim.final_at is None:
                        aim.final_at = now()
                    f = aim.fire_ns(ms)
                    if f is not None:
                        fire = f
                if fire is None and mode is None and now() > m['t2'] + int(timeout_ms * NS):
                    if not aim.nv:
                        mode = 'no_nv'
                        break
                    if now() > m['t2'] + int((timeout_ms + 1000) * NS):
                        mode = 'no_anchor'              # NV stores seen, the stream stopped behind them
                        break
                if fire is not None and now() >= fire - 50 * NS:
                    break
                time.sleep(0.002)
            if mode in ('no_nv', 'no_anchor'):
                return dict(m, mode=mode, cut=False, want_ms=ms, decoded=work, t_decode_ms=t_dec / NS,
                            n_nv=len(aim.nv), note='%s within %.0f ms of the drain: no cut' % (
                                'no NV record' if mode == 'no_nv' else 'no final anchor', timeout_ms))
            late = now() > fire
            until(fire)
            c = self.power('off')
        finally:
            gc.enable()
        a, state = aim.anchor()
        off = aim.offset(a) if a is not None else None
        return dict(m, mode=mode or ('late' if late else 'nv'), cut=True, t_cut=c['t'], t_cut_done=c['t_done'],
                    want_ms=ms, got_ms=(c['t'] - m['t2']) / NS, anchor_ms=a, offset_ms=off, state=state,
                    n_nv=len(aim.nv), moved=aim.moved, damaged=aim.damaged[:5], fire_ns=fire,
                    nv_cut_ms=None if off is None else c['t'] / NS - (a + off), decoded=work, t_decode_ms=t_dec / NS)

    def pf_cut(self, ms):
        gc.disable()
        try:
            p = self.pf('low')
            until(p['t_done'] + float(ms) * NS)
            c = self.power('off')
        finally:
            gc.enable()
        return dict(t_pf=p['t'], t_pf_done=p['t_done'], t_cut=c['t'], t_cut_done=c['t_done'], want_ms=float(ms),
                    got_ms=(c['t'] - p['t_done']) / NS)

    def capture_start(self, name):
        if self.cap:
            self.cap.finish()
        self.cap = Capture(self.dbg, os.path.join(self.a.dir, os.path.basename(name)))
        return dict(name=name)

    def capture_stop(self):
        if not self.cap:
            return dict(ok=False, error='no capture running')
        n = self.cap.finish()
        self.cap = None
        return dict(bytes=n)

    def get(self, name):
        p = os.path.join(self.a.dir, os.path.basename(name))
        return dict(name=name, data=base64.b64encode(open(p, 'rb').read()).decode())

    def hello(self):
        return dict(gpio=self.g.name(), pins=dict(power=self.a.pin_power, pf=self.a.pin_pf, sense=self.a.pin_sense),
                    rt=self.rt, clock='monotonic_ns', dir=self.a.dir)

    def safe(self):
        try:
            self.g.write(self.a.pin_power, 0)
            self.g.input(self.a.pin_pf)
        except Exception:
            pass
        if self.cap:
            self.cap.finish()
            self.cap = None


OPS = {
    'hello': (lambda r: r.hello(), 0),
    'power': (lambda r, x: r.power(x), 1),
    'pf': (lambda r, x: r.pf(x), 1),
    'sense': (lambda r: r.sense(), 0),
    'wait_off': (lambda r, x: r.wait_off(x), 1),
    'off_low': (lambda r, x, y: r.wait_off(x, y), 2),
    'midi': (lambda r, x: r.midi(x), 1),
    'edit_cut': (lambda r, x, y: r.edit_cut(x, y), 2),
    'edit_cut_nv': (lambda r, x, y, z, w: r.edit_cut_nv(x, y, z, w), 4),
    'bench': (lambda r, x: bench(x), 1),
    'pf_cut': (lambda r, x: r.pf_cut(x), 1),
    'capture_start': (lambda r, x: r.capture_start(x), 1),
    'capture_stop': (lambda r: r.capture_stop(), 0),
    'get': (lambda r, x: r.get(x), 1),
    'log': (lambda r: dict(log=r.log), 0),
}
ARGS = {'power': ['on'], 'pf': ['how'], 'wait_off': ['ms'], 'off_low': ['ms', 'low_ms'], 'midi': ['hex'], 'edit_cut': ['hex', 'ms'],
        'edit_cut_nv': ['hex', 'ms', 'n_min', 'fallback_ms'], 'bench': ['name'],
        'pf_cut': ['ms'], 'capture_start': ['name'], 'get': ['name']}


def handle(rig, line):
    line = line.strip()
    if not line:
        return None
    if line.startswith('{'):
        req = json.loads(line)
        op = req.get('op')
        args = [req.get(k) for k in ARGS.get(op, [])]
    else:
        w = line.split()
        op, args = w[0], w[1:]
    if op == 'quit':
        return 'quit'
    if op not in OPS:
        return dict(ok=False, op=op, error='unknown op %r' % op)
    fn, n = OPS[op]
    if len(args) != n or any(x is None for x in args):
        return dict(ok=False, op=op, error='%s takes %d argument(s)' % (op, n))
    try:
        r = fn(rig, *args)
    except Exception as e:                              # the board off on any fault of a step
        rig.safe()
        return dict(ok=False, op=op, error='%s: %s (the board switched off)' % (op, e))
    r.setdefault('ok', True)
    r['op'] = op
    return r


def serve(a, rig, fin=sys.stdin, fout=sys.stdout):
    try:
        for line in fin:
            r = handle(rig, line)
            if r is None:
                continue
            if r == 'quit':
                break
            fout.write(json.dumps(r) + '\n')
            fout.flush()
    finally:
        rig.safe()                                      # EOF (the ssh link gone), quit or an exception: board off
    fout.write(json.dumps(dict(ok=True, op='quit')) + '\n')
    fout.flush()


def make_rig(a):
    if a.dry:
        g = GpioFake(a.pin_power, a.pin_sense)
        return Rig(a, g, FakeMidi(), FakeDbg(a.dry_dbg))
    pins = [p for p in (a.pin_power, a.pin_pf, a.pin_sense) if p >= 0]
    g = GpioLgpio(a.chip) if a.gpio == 'lgpio' else GpioGpiod(a.chip, pins)
    import serial
    midi = serial.Serial(a.midi, 31250)
    dbg = serial.Serial(a.dbg, 921600, timeout=0.01)
    return Rig(a, g, midi, dbg)


def options(ap):
    ap.add_argument('--gpio', choices=('lgpio', 'gpiod'), default='lgpio')
    ap.add_argument('--chip', type=int, default=0, help='the gpiochip (0 on the Pi 3 Model B+)')
    ap.add_argument('--pin-power', type=int, default=23, help='BCM number of the switch driver')
    ap.add_argument('--pin-pf', type=int, default=24, help='BCM number of the J2-18 line')
    ap.add_argument('--pin-sense', type=int, default=-1, help='BCM number of the 3.3 V sense input, -1 = none')
    # the bench's Pi: the debug adapter on USB port 1.1.2 = ttyUSB0, the MIDI adapter on 1.1.3 = ttyUSB1;
    # the by-path names stay when the enumeration order changes
    ap.add_argument('--midi', default='/dev/ttyUSB1', help='the MIDI adapter (better: its /dev/serial/by-path name)')
    ap.add_argument('--dbg', default='/dev/ttyUSB0', help='the debug stream\'s adapter (J9-5, 921 600 baud)')
    ap.add_argument('--dir', default='s5cut-run', help='where the captures go')
    ap.add_argument('--dry', action='store_true', help='fake GPIO and serial ports (no device opened)')
    ap.add_argument('--dry-dbg', help='with --dry: the bytes the fake debug adapter returns')


def bench(path):
    """the live decode's cost on this machine: a stored capture (dbg.bin) decoded in 4 KiB pieces as edit_cut_nv
    does; the answer's bytes_per_s against the stream's rate (stored captures: 39 kB/s on average, 71 kB/s at the
    highest over 100 ms; the port's limit 92 kB/s). Run on the Pi first on Sunday: s5cutpi.py bench FILE"""
    import s5dbg
    data = open(path, 'rb').read()
    st = s5dbg.Stream(0, s5dbg.AIM_WANT)
    aim = s5dbg.NvAim(0, 1)
    t0 = time.process_time()
    for n in range(4096, len(data) + 4096, 4096):
        recs, errs = st.feed(data, min(n, len(data)))
        for r in recs:
            aim.add(r, 0)
    dt = time.process_time() - t0
    return dict(bytes=len(data), cpu_s=dt, bytes_per_s=len(data) / dt if dt else None,
                share_at_71k=71000 * dt / len(data) if len(data) else None)


# ---- the self test --------------------------------------------------------------------------------------------------
def check_log(log, power, pf, kind, want_ms, tol_ms):
    """the GPIO writes of one timed step: the order and the gap. kind 'pf_cut': J2-18 low, then the power off
    want_ms later; 'boot': the power pin driven to 0 before anything else"""
    if kind == 'boot':
        return bool(log) and log[0][0] == power and log[0][1] == 'out0'
    ev = [(p, lv, t) for p, lv, t, *_ in log]
    try:
        i = max(k for k, e in enumerate(ev) if e[0] == pf and e[1] == 0)      # the last J2-18 low
        j = next(k for k, e in enumerate(ev) if k > i and e[0] == power and e[1] == 0)
    except (StopIteration, ValueError):
        return False
    gap = (ev[j][2] - log[i][3]) / NS
    return want_ms <= gap <= want_ms + tol_ms


def selftest():
    import io, tempfile
    ok = True
    tol = 15.0                  # ms: the order and the lower bound are the test; the VM's load (a Vivado run beside it)
                                # makes its wake-ups late; this test does not measure the Pi's precision
    with tempfile.TemporaryDirectory() as td:
        dbgf = os.path.join(td, 'stream.bin')
        stream = bytes(range(256)) * 8
        open(dbgf, 'wb').write(stream)
        ap = argparse.ArgumentParser()
        options(ap)
        a = ap.parse_args(['--dry', '--dry-dbg', dbgf, '--dir', os.path.join(td, 'run'), '--pin-sense', '25'])
        rig = make_rig(a)
        g = rig.g
        good = check_log(g.ev, a.pin_power, a.pin_pf, 'boot', 0, 0) and g.mode.get(a.pin_pf) == 'in' and \
            g.mode.get(a.pin_sense) == 'in-pd'
        print('s5cutpi selftest: at start the board off first, J2-18 released (no bias), the sense input pulled '
              'down: %s' % ('right' if good else 'WRONG: %s %s' % (g.ev, g.mode)))
        ok &= good
        cmds = ['hello', 'pf release', 'capture_start c1', 'power on', 'sense',
                json.dumps(dict(op='edit_cut', hex='c00a', ms=20)), 'wait_off 10', 'capture_stop',
                json.dumps(dict(op='get', name='c1.bin')), 'pf low', 'power on', 'power off', 'pf release',
                'power on', 'pf_cut 5', 'wait_off 10', 'off_low 1000 20', 'bogus', 'midi', 'quit', 'power on']
        out = io.StringIO()
        serve(a, rig, io.StringIO('\n'.join(cmds) + '\n'), out)
        ans = [json.loads(x) for x in out.getvalue().splitlines()]
        by = {}
        for x in ans:
            by.setdefault(x.get('op'), []).append(x)
        e = by['edit_cut'][0]
        good = e['ok'] and 20 <= e['got_ms'] <= 20 + tol and g.level[a.pin_power] == 0
        print('s5cutpi selftest: edit_cut 20 ms: MIDI sent, the power off %.3f ms after the drain: %s' %
              (e['got_ms'], 'right' if good else 'WRONG'))
        ok &= good
        p = by['pf_cut'][0]
        good = p['ok'] and 5 <= p['got_ms'] <= 5 + tol and check_log(rig.log, a.pin_power, a.pin_pf, 'pf_cut', 5, tol)
        print('s5cutpi selftest: pf_cut 5 ms: J2-18 low, the power off %.3f ms later (the GPIO log agrees): %s' %
              (p['got_ms'], 'right' if good else 'WRONG'))
        ok &= good
        w = by.get('off_low', [{}])[0]
        good = w.get('ok') and w.get('t_back') is not None and 20 * NS <= w['t_back'] < (20 + tol) * NS
        print('s5cutpi selftest: off_low returns once the sense read 0 for 20 ms (%.2f ms): %s' %
              ((w.get('t_back') or 0) / NS, 'right' if good else 'WRONG: %s' % w))
        ok &= good
        w = by['wait_off'][0]
        good = w['ok'] and w["t_fall"] is not None and GpioFake.FALL_NS <= w["t_fall"] < GpioFake.FALL_NS + tol * NS
        print('s5cutpi selftest: wait_off sees the (fake) rail fall after %.2f ms: %s' %
              (w['t_fall'] / NS, 'right' if good else 'WRONG'))
        ok &= good
        got = base64.b64decode(by['get'][0]['data'])
        idx = [tuple(map(int, ln.split())) for ln in open(os.path.join(a.dir, 'c1.idx'))]
        good = stream.startswith(got) and len(got) > 0 and idx and idx[-1][0] == len(got) and \
            all(idx[k][0] < idx[k + 1][0] and idx[k][1] <= idx[k + 1][1] for k in range(len(idx) - 1))
        print('s5cutpi selftest: the capture (%d bytes) is the stream\'s start, its index rises: %s' %
              (len(got), 'right' if good else 'WRONG'))
        ok &= good
        good = [x['ok'] for x in by.get('bogus', []) + by.get('midi', [])] == [False, False]
        good = good and ans[-1]['op'] == 'quit' and len(by['power']) == 4 and g.level[a.pin_power] == 0
        print('s5cutpi selftest: an unknown op and a missing argument refused, nothing after quit, the board off at '
              'the end: %s' % ('right' if good else 'WRONG'))
        ok &= good
        # EOF without quit (the ssh connection gone) with the board on: it must be switched off
        rig2 = make_rig(a)
        serve(a, rig2, io.StringIO('power on\n'), io.StringIO())
        good = rig2.g.level[a.pin_power] == 0
        print('s5cutpi selftest: the link gone with the board on: switched off: %s' % ('right' if good else 'WRONG'))
        ok &= good
        # the plants: the order check must refuse a log with the power cut before J2-18, and a gap too short
        t = now()
        bad1 = [(a.pin_power, 0, t, t), (a.pin_pf, 0, t + NS, t + NS)]
        bad2 = [(a.pin_pf, 0, t, t), (a.pin_power, 0, t + 2 * NS, t + 2 * NS)]
        good = not check_log(bad1, a.pin_power, a.pin_pf, 'pf_cut', 5, tol) and \
            not check_log(bad2, a.pin_power, a.pin_pf, 'pf_cut', 5, tol) and \
            not check_log([(a.pin_pf, 'in', t)], a.pin_power, a.pin_pf, 'boot', 0, 0)
        print('s5cutpi selftest: the planted logs (cut before J2-18, a 2 ms gap for 5 ms, J2-18 before the power pin '
              'at start) refused: %s' % ('right' if good else 'MISSED'))
        ok &= good
    ok &= selftest_nv()
    print('s5cutpi selftest: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


def made_up_stream(nv_ms=(305.0,), mrx_ms=300.0, stray_ms=None, end_ms=1000.0):
    """a stream for the fake adapter (64 bytes a ms): START, a timed CHO every 5 bytes whose board time is its byte
    position / 64 (so the fake's arrival follows the board's clock), EPOCH when the frame's high part changes, the
    edit's MRX at mrx_ms, NV stores at nv_ms, a stray byte at stray_ms (damage)"""
    import s5dbg
    out = bytearray(s5dbg.encode(0, dict(nrst=1, boot=0, settings=0, build=1)))
    ep, pend = 0, sorted([(x, 'NV') for x in nv_ms] + [(mrx_ms, 'MRX')] + ([(stray_ms, 'X')] if stray_ms else []))
    while len(out) / 64.0 < end_ms:
        t = len(out) / 64.0
        fr = int(t * 32)
        if fr >> 8 != ep:
            ep = fr >> 8
            out += s5dbg.encode(1, dict(epoch=ep))
            continue
        if pend and pend[0][0] <= t:
            k = pend.pop(0)[1]
            if k == 'MRX':
                out += s5dbg.encode(8, dict(data=0xC0, ferr=0), fr & 0xFF, 0)
            elif k == 'NV':
                out += s5dbg.encode(7, dict(card=0, a=0x7F10, data=1), fr & 0xFF, 0)
            else:
                out += b'\x05'
            continue
        out += s5dbg.encode(4, dict(a=0, data=0), fr & 0xFF, 0)
    return bytes(out)


def selftest_nv():
    """edit_cut_nv against made-up streams on the fake adapter: the cut X ms behind the NV store on the board's
    clock; no NV record -> no cut; damage before the anchor -> the drain-timed cut"""
    import io, tempfile
    ok = True
    tol = 15.0
    with tempfile.TemporaryDirectory() as td:
        for name, kw, call, check in (
                ('nv', dict(), (100, 1, 60), lambda r: r['mode'] == 'nv' and r['cut'] and 100 <= r['nv_cut_ms'] <= 100 + tol
                 and abs(r['anchor_ms'] * 1.0 - 305.0) < 0.1),
                ('two-stores', dict(nv_ms=(305.0, 330.0)), (100, 2, 60), lambda r: r['mode'] == 'nv' and
                 abs(r['anchor_ms'] - 330.0) < 0.1 and r['n_nv'] == 2),
                ('count', dict(nv_ms=(305.0, 500.0)), (100, 2, 60), lambda r: abs(r['anchor_ms'] - 500.0) < 0.1),
                ('no-nv', dict(nv_ms=()), (100, 1, 60), lambda r: r['mode'] == 'no_nv' and not r['cut']),
                ('damage', dict(stray_ms=302.0), (100, 1, 450), lambda r: r['mode'] == 'fallback' and r['cut'] and
                 450 <= r['got_ms'] <= 450 + tol)):
            f = os.path.join(td, name + '.bin')
            open(f, 'wb').write(made_up_stream(**kw))
            ap = argparse.ArgumentParser()
            options(ap)
            a = ap.parse_args(['--dry', '--dry-dbg', f, '--dir', os.path.join(td, 'run-' + name)])
            rig = make_rig(a)
            rig.power('on')
            rig.capture_start('c')
            r = rig.edit_cut_nv('c00a', call[0], call[1], call[2], timeout_ms=400)
            rig.capture_stop()
            good = bool(check(r))
            print('s5cutpi selftest: edit_cut_nv %s: mode %s, anchor %s ms, %s: %s' % (
                name, r.get('mode'), r.get('anchor_ms'), 'the cut %.2f ms behind the store (asked %d)' % (r['nv_cut_ms'], call[0])
                if r.get('nv_cut_ms') is not None else 'got %s ms behind the drain' % (
                    '%.2f' % r['got_ms'] if r.get('got_ms') is not None else '-'), 'right' if good else 'WRONG: %s' % {
                        k: v for k, v in r.items() if k not in ('damaged',)}))
            ok &= good
    return ok


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('serve')
    options(s)
    sub.add_parser('selftest')
    bp = sub.add_parser('bench')
    bp.add_argument('file', help='a stored capture (dbg.bin): the live decode\'s cost here')
    a = ap.parse_args()
    if a.cmd == 'bench':
        r = bench(a.file)
        print(json.dumps(r))
        return 0 if r['bytes_per_s'] and r['bytes_per_s'] > 1.5 * 71000 else 1
    if a.cmd == 'selftest':
        return selftest()
    rig = make_rig(a)
    sys.stdout.write(json.dumps(dict(rig.hello(), ok=True, op='ready')) + '\n')
    sys.stdout.flush()
    serve(a, rig)
    return 0


if __name__ == '__main__':
    sys.exit(main())
