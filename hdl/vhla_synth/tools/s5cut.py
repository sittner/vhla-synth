#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""s5cut.py: the power-cut campaign on the board: the VM's part and the judge (docs/system.md 7.4.2 "How it is
checked"; the Pi's part: s5cutpi.py). Run on the board: 315 cuts, every one fully old or fully new
(hdl/vhla_synth/README.md 10). Every step that switches the board, sends MIDI or uses the cable is THE HARDWARE: run it
only with the bench below set up and nothing else using the board.

The set-up: a Raspberry Pi 3 Model B+ switches the board's 5 V (a high-side switch on
one GPIO), drives J2-18 (open drain on a second GPIO), sends the MIDI edits and records the debug stream (both adapters
on its USB). The VM keeps the JTAG cable: the slot store's readback through Vivado runs here.

THE VM LEADS: this script opens ONE persistent ssh connection to the Pi, runs s5cutpi.py serve there and sends it one
command at a time (JSON lines). Every interval that is measured (an edit's last byte to the cut, J2-18 low to the cut)
is one command the Pi runs alone, so the link's latency (milliseconds, variable) never enters it; the long steps
(the boot, the readback of minutes) have no timing to keep, and they and the campaign directory, Vivado and the judge
stay on one machine. If the link breaks, the Pi switches the board off (s5cutpi.py: EOF).

    s5cut.py selftest                      both parts without a device: s5cutpi.py --dry here behind the same pipe,
                                           the read backs from files, the judges on them (make check-s5cut)
    s5cut.py judge DIR                     a campaign directory: per cut the residue (raw) and the recovered state, the
                                           kinds seen, the timing from the debug stream; for a hold-up directory the
                                           table T -> windows kept
    s5cut.py model                         the timing model of one save and the expected shares (MODEL below)
    s5cut.py syx-ab -o PREFIX              the record edits: two patch writes A / B from a bank file (--bank)
    s5cut.py calib --host H --dir D --kind entry|record   THE HARDWARE: the calibration series (the cut stepped)
    s5cut.py aim --host H --dir D --kind entry|record --n N   THE HARDWARE: cuts aimed at the save's write steps
    s5cut.py cycle --host H --dir D --n N  THE HARDWARE: the random campaign (per cut: a boot, an edit over MIDI, the
                                           power off a random time behind it, power on with J2-18 low and read the
                                           slot store back, power on normally and read it back)
    (calib / aim / cycle: --cheap = --partial --skip-recovered, --full-every N; --vivado PATH. The board is left
    off at the end.)
    s5cut.py holdup --host H --dir D       THE HARDWARE: the hold-up series (the Pi as a scripted supervisor: an edit
                                           pending, J2-18 low, the power off T ms later; T from --t-ms)
    s5cut.py supply --port P CMD ...       THE HARDWARE: one Manson HCS-3202 command (on, off, volt V, curr A, read),
                                           kept for a later sagging-supply series

The supply: Manson HCS-3202 over its USB serial port. **The command table is NOT VERIFIED** (written from the
HCS-3xxx series' remote protocol as commonly described; the supply's manual is the authority, to be confirmed line
by line before that series): 9600 baud 8N1, each command ends with CR, the supply answers "OK" CR (GETD first sends its
reading). SOUT0 = output ON and SOUT1 = OFF, VOLT<nnn> in 0.1 V, CURR<nnn> in 0.1 A for the 3202 (to confirm),
GETD -> "VVVVCCCCM" (V in 0.01 V, C in 0.01 A, M 0 = CV / 1 = CC).

The readback: hdl/boot/tools/flash.tcl readback (Vivado, the cable; read only; it loads Vivado's programming core
into the FPGA, so the design is gone until the next power-on configures it from the flash) of the slot store
300000-7FFFFF (fw/flash/fcpu.h FL_STORE, NSLOTS 80 x 64 KiB) into a raw image of the whole 8 MiB (FFH elsewhere),
judged by fw/flash's reference reader: fcpu-ref IMAGE --slots (every slot's kind) and fcpu-ref IMAGE (the load view).
"""
import argparse, base64, collections, json, os, random, re, shutil, subprocess, sys, time, zlib

R = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
REF = os.path.join(R, 'build', 'flash', 'host', 'fcpu-ref')
FLASH_TCL = os.path.join(R, 'hdl', 'boot', 'tools', 'flash.tcl')
STORE, STORE_LEN, FLASH, SLOT, NSLOTS = 0x300000, 0x500000, 0x800000, 0x10000, 80

# the supply's commands (NOT VERIFIED: see the docstring)
SUPPLY = {
    'on': 'SOUT0',
    'off': 'SOUT1',
    'volt': 'VOLT%03d',          # 0.1 V
    'curr': 'CURR%03d',          # 0.1 A (HCS-3202: to confirm)
    'read': 'GETD',
}
BOARD_V = 5.0                    # the sagging-supply series: the supply's set point
BOARD_I = 1.0                    # its current limit (A)


class Supply:
    def __init__(self, port, dry=None):
        self.dry = dry
        if dry is None:
            import serial                                  # pyserial; only for the hardware
            self.s = serial.Serial(port, 9600, timeout=1)

    def cmd(self, name, *arg):
        c = SUPPLY[name] % tuple(arg) if arg else SUPPLY[name]
        if self.dry is not None:
            self.dry.append(('supply', c))
            return 'OK'
        self.s.write((c + '\r').encode())
        ans = b''
        t0 = time.time()
        while not ans.endswith(b'OK\r') and time.time() - t0 < 2:
            ans += self.s.read(1)
        if not ans.endswith(b'OK\r'):
            raise SystemExit('s5cut: the supply did not answer OK to %s: %r' % (c, ans))
        return ans[:-3].decode(errors='replace').strip()

    def on(self):
        self.cmd('on')

    def off(self):
        self.cmd('off')

    def setup(self):
        self.cmd('volt', int(round(BOARD_V * 10)))
        self.cmd('curr', int(round(BOARD_I * 10)))


class Pi:
    """the Pi's side (s5cutpi.py serve) over ONE persistent ssh connection: every command is one JSON line and one
    answer. The timed steps (an edit and the cut, J2-18 low and the cut) are single commands that run on the Pi alone,
    so the link's latency never enters a measured interval. steps lists every command sent (the selftest's order
    check); the readback appends its own entry there."""
    def __init__(self, cmd, log=None):
        self.cmd = cmd
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.log = open(log, 'a') if log else None
        self.steps = []
        r = self._read()
        if r.get('op') != 'ready':
            raise SystemExit('s5cut: the Pi\'s side did not start: %r' % r)
        self.hello = r

    def _read(self):
        ln = self.p.stdout.readline()
        if not ln:
            raise SystemExit('s5cut: the Pi\'s side ended (the ssh connection gone?); it switches the board off')
        if self.log:
            self.log.write('< ' + (ln if len(ln) < 400 else ln[:400] + '...\n'))
        return json.loads(ln)

    def __call__(self, op, **kw):
        q = json.dumps(dict(op=op, **kw))
        if self.log:
            self.log.write('> ' + q + '\n')
        self.steps.append(op if op not in ('power', 'pf') else '%s %s' % (op, kw.get('on', kw.get('how'))))
        self.p.stdin.write(q + '\n')
        self.p.stdin.flush()
        r = self._read()
        if not r.get('ok'):
            raise SystemExit('s5cut: the Pi refused %s: %s' % (op, r.get('error')))
        return r

    def fetch(self, name, out):
        open(out, 'wb').write(base64.b64decode(self('get', name=name)['data']))

    def close(self):
        try:
            self.p.stdin.write('quit\n')
            self.p.stdin.flush()
            self.p.wait(10)
        except Exception:
            self.p.kill()


def pi_link(a, log=None):
    """ssh HOST python3 -u REMOTE serve PI_ARGS: the Pi's address is given (--host), never assumed"""
    return Pi(['ssh', '-o', 'ServerAliveInterval=15', '-o', 'BatchMode=yes', a.host, 'python3', '-u', a.remote,
               'serve'] + a.pi_args.split(), log)

VIVADO_DEFAULT = os.path.expanduser('~/xilinx/2026.1/Vivado/bin/vivado')     # the Makefile's VIVADO ?=


def vivado_path(a):
    """--vivado, else $VIVADO, else the Makefile's default; refused BEFORE the board is touched when it is not an
    executable (the first try ran into FileNotFoundError after its first cut: `vivado` was not on PATH)"""
    v = getattr(a, 'vivado', None) or os.environ.get('VIVADO') or VIVADO_DEFAULT
    if not (os.path.isfile(v) and os.access(v, os.X_OK)):
        raise SystemExit('s5cut: no Vivado at %s (--vivado PATH or VIVADO=PATH, as the Makefile takes it)' % v)
    return v


class VivadoSession:
    """ONE Vivado for all readbacks of a run (flash.tcl serve): started once with the hardware server connected; per
    readback one request line, one answer line ("S5CUT ok open=MS core=MS read=MS" / "S5CUT error ..."). The target
    is opened again and the programming core loaded again inside every request (the board's power cycle removes
    both). A session that dies or does not answer is started afresh once, the request repeated; a second failure
    stops the run. cmd: the command line (Vivado, or tclsh with flash_stub.tcl in the selftest)."""
    T_START, T_READ = 180, 600

    def __init__(self, cmd, log=None):
        self.cmd = cmd
        self.log = log
        self.times = []
        self.starts = 0
        self.p = None
        self._start()

    def _start(self):
        import queue, threading
        self.starts += 1
        self.p = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, bufsize=1)
        self.q = queue.Queue()

        def pump(f, q):
            for ln in f:
                q.put(ln)
            q.put(None)
        threading.Thread(target=pump, args=(self.p.stdout, self.q), daemon=True).start()
        r = self._answer(self.T_START)
        if r != 'ready':
            self.kill()
            raise RuntimeError('the Vivado session did not start: %s' % r)

    def _answer(self, t):
        import queue
        end = time.time() + t
        while True:
            try:
                ln = self.q.get(timeout=max(0.1, end - time.time()))
            except queue.Empty:
                return 'error no answer in %d s' % t
            if ln is None:
                return 'error the session ended (exit %s)' % self.p.wait()
            if self.log:
                self.log.write('vivado: ' + ln)
            if ln.startswith('S5CUT '):
                return ln[6:].strip()

    def kill(self):
        if self.p and self.p.poll() is None:
            self.p.kill()
            self.p.wait()

    def read(self, trip):
        """trip: [(file, offset, length)]; returns the times dict"""
        line = 'readback ' + ' '.join('%s 0x%X %d' % t for t in trip)
        for attempt in (1, 2):
            try:
                if self.p is None or self.p.poll() is not None:
                    self._start()
                self.p.stdin.write(line + '\n')
                self.p.stdin.flush()
                r = self._answer(self.T_READ)
            except (OSError, RuntimeError) as e:
                r = 'error %s' % e
            if r.startswith('ok'):
                t = dict(kv.split('=') for kv in r.split()[1:])
                t = {k: int(v) for k, v in t.items()}
                self.times.append(t)
                return t
            self.kill()
            if attempt == 2:
                raise SystemExit('s5cut: the Vivado session failed twice: %s' % r)
            print('s5cut: the Vivado session failed (%s): started afresh' % r)

    def close(self):
        if self.p and self.p.poll() is None:
            try:
                self.p.stdin.write('quit\n')
                self.p.stdin.flush()
                self.p.wait(30)
            except Exception:
                self.kill()


def vivado_session_cmd(vivado):
    return [vivado, '-mode', 'batch', '-nojournal', '-nolog', '-source', FLASH_TCL, '-tclargs', 'serve']


def stub_session_cmd():
    return ['tclsh', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'flash_stub.tcl'), FLASH_TCL, 'serve']


def slot_range(n):
    return STORE + n * SLOT, SLOT


def readback(out, dry=None, src=None, ranges=None, base=None, vivado=None, session=None):
    """the slot store into a raw 8 MiB image OUT (FFH outside the store). ranges: a list of (offset, length) read in
    ONE Vivado call (flash.tcl readback takes several triples behind one programming-core load), laid over the image
    base (the state before: a partial readback reads only the slots the save can change); None: the whole store"""
    whole = ranges is None
    if whole:
        ranges = [(STORE, STORE_LEN)]
    parts = ['%s.%06X' % (out, off) for off, _ in ranges]
    if session is not None:
        if dry is not None:
            dry.append('jtag' if whole else 'jtag %d' % len(ranges))
            open(os.environ['S5CUT_FAKE_SRC_FILE'], 'w').write(src)    # the stub's image for this request
        session.read([(f, off, ln) for (off, ln), f in zip(ranges, parts)])
    elif dry is not None:
        dry.append('jtag' if whole else 'jtag %d' % len(ranges))     # the step list: one Vivado call
        s = open(src, 'rb').read()
        for (off, ln), f in zip(ranges, parts):
            open(f, 'wb').write(s[off:off + ln])
    else:
        args = []
        for (off, ln), f in zip(ranges, parts):
            args += [f, '0x%X' % off, str(ln)]
        r = subprocess.run([vivado, '-mode', 'batch', '-nojournal', '-nolog', '-source', FLASH_TCL, '-tclargs',
                            'readback'] + args, capture_output=True, text=True, timeout=900)
        if r.returncode or not all(os.path.exists(f) for f in parts):
            raise SystemExit('s5cut: the readback failed:\n' + r.stdout[-2000:])
    img = bytearray(b'\xff' * FLASH) if whole or base is None else bytearray(open(base, 'rb').read())
    for (off, ln), f in zip(ranges, parts):
        st = open(f, 'rb').read()
        if len(st) != ln:
            raise SystemExit('s5cut: the readback at %06X has %d bytes, not %d' % (off, len(st), ln))
        img[off:off + ln] = st
        os.remove(f)
    open(out, 'wb').write(img)


# ---- the timing model of one save ----------------------------------------------------------------------------------
# ms; t = 0 is the edit's LAST store into a window, seen in the debug stream as its last NV record (board clock).
# Sources: fw/flash/save.c / store.c (the order of the steps), fcpu.h (T_QUIET), docs/system.md "The complete program"
# (the flash program's measured figures: a 32 KiB compare 10.0 ms; an entry 0.22 ms from its program to its read back; a record 58 ms
# from its first page to its read back, before it the look at the log area about 17 ms), the ISSI IS25LP064A data
# sheet Rev. A18 (tPP 0.2 / 0.8 ms, the 64 KiB block erase D8H 0.15 / 1.0 s typical / maximum).
# ESTIMATES (no figure measured; the calibration series measures the sum): the harbor copy (snap) as the compare's
# word cost; the record's data CRC from the HyperRAM (crc); the rail's fall behind the switch's write is the bench's
# 0.42 ms (measured on the bench, hdl/vhla_synth/README.md 5).
MODEL = dict(
    quiet=2000.0,   # T_QUIET: the window's counter unchanged this long (save_poll)
    poll=0.01,      # the idle loop's counter poll (save_sample) behind the store: microseconds when no job runs
    snap=4.0,       # save_window: the working copy -> the safe harbor, 32 KiB. Set from the entry calibration
                    # (cal-entry, 39 cuts, measured 2026-12-11): nothing up to 2010.9 ms behind the NV store, the entry complete
                    # from 2017.1 ms: the program starts at about 2014 ms (10 ms first, as the compare: 6 ms late)
    cmp=10.0,       # save_diff: 32 KiB; a record's compare stops at the 6th differing byte (cmp * its offset / 32 KiB)
    rset=4.6,       # the record's set-up from the compare's end to its first flash command (no figure of its own: the
                    # rest of the measured start). The program as it ran on the board: the
                    # suspect erase's pre-programming starts at 2017.4 ms behind the NV store (a line through 22 cuts of
                    # cal-record2 and aim-record1, 00H up to X against the time: rms 0.7 ms); the compare of patch 63
                    # ends at 2012.8
    scan=18.0,      # program_record: slot_blank, the new slot read 0000-FFFF before a record that is not the first
                    # behind a power-on (measured: about 18 ms); a slot with any bit is then erased
    crc=11.0,       # the data CRC over 32 KiB from the HyperRAM (6 estimated; 11 puts the first page at 2040.7 ms,
                    # where cal-record's pages start: 4 pages at 2044.9, 13 at 2050.0, 125 at 2137.2)
    pp=0.22,        # an entry: one 32-byte page program and its read back (measured: 0.22 ms; ISSI tPP max 0.8)
    mark=0.22,      # the entry's taken mark under the signature flow [D]: byte 1B alone to 00H, read back
                    # (one short program: about the entry's 0.22 ms, its transfer and read back; to be calibrated)
    mgap=0.02,      # from the mark's read back to the body's program (the CPU's code between them; to be calibrated)
    page=0.786,     # a data page: 256 bytes, program and read back: a line through 42 pages cuts of cal-record2 and
                    # aim-record1 (measured 2026-12-11 evening): 0.786 ms a page, the first at 2136.2 ms, rms 6.7 ms (the page
                    # times vary; the suspect erase's start does not). cal-record (the old program): 0.78
    pre=50.5,       # an erase's first phase, seen on the board: the part programs the sector to 00H from its start.
                    # The suspect slot: 1.27 KiB a ms, 64 KiB in 50.5 ms (22 cuts, rms 0.7 ms); fcpu-ref names it
                    # "pages of 00 (an erase cut while pre-programming)"
    se=107.5,       # the suspect slot's whole erase, the pre-programming included (ISSI 64 KiB typical 0.15 s, max 1.0
                    # s): its erase proper about 57 ms (the CRC's 11 ms before the first page at 2136.2); cut near its
                    # end it leaves single bits scattered over the slot (cal-record2 cut0010, 2071.0 ms)
    hgap=5.0,       # the header's program -> the old slot's first program (no figure of its own: the old slot's
                    # pre-programming starts at 2242.0 ms, 24 cuts, rms 7.3 ms; the header by the pages at 2236.8)
    opre=44.0,      # the old slot's pre-programming: 1.45 KiB a ms, 64 KiB in 44 ms (24 cuts); its erase proper taken
                    # as the suspect slot's (se - pre: it leaves FFH, 'record complete', from 2293 ms in cal-record2)
    rail=0.42,      # the switch's write -> the 3.3 V rail down (the bench)
)
MODEL_MAX = dict(MODEL, pp=0.8, page=1.05, se=1000.0)  # ISSI maxima (page: tPP max + the transfer and read back)
PAGES = 128                                            # 32 KiB of data pages; then the header (one program)
TONE_PATCH0 = 0x0100                                   # the tone RAM window's patch I-11: cal-record's NV stores of I-88 at
                                                       # 6F40-70FF = 0100 + 63 * 448 (0040 before, from T0:8040)
PATCH = 448


def save_ops(kind, m=MODEL, cmp_frac=1.0, reerase=False, first=True):
    """the save's steps as (name, start, end, writes) in ms behind the last NV store. kind entry / record; cmp_frac:
    where a record's compare stops (the 6th differing byte's offset / 32 KiB). A record (store.c program_record, the
    program as it ran on the board): first = the first record behind a power-on, whose new slot the boot marked suspect: it is
    erased whatever it reads, no read before ('spre' the part's pre-programming to 00H, 'serase' the erase proper);
    every later record reads its new slot 0000-FFFF ('scan') and erases it only when a bit is found (reerase: the
    model's guess that it holds bits; 'repre', 'reerase'). Then the data CRC, the 128 pages, the header and the old
    slot's erase ('preprogram', 'erase')"""
    t = m['quiet'] + m['poll']
    ops = [('snap', t, t + m['snap'], False)]
    t += m['snap']
    c = m['cmp'] * (1.0 if kind == 'entry' else cmp_frac)
    ops.append(('compare', t, t + c, False))
    t += c
    if kind == 'entry':
        if m.get('flow', 'save') == 'sig':
            # the taken mark [D]: byte 1B alone to 00H and read back, then the
            # rest of the entry (1B sent as FFH) in a second program
            ops += [('mark', t, t + m['mark'], True), ('mgap', t + m['mark'], t + m['mark'] + m['mgap'], False),
                    ('body', t + m['mark'] + m['mgap'], t + m['mark'] + m['mgap'] + m['pp'], True)]
        else:
            ops.append(('entry', t, t + m['pp'], True))
        return ops
    if m.get('flow', 'save') == 'sig':
        # the clean-erase signature [D]: the record takes a clean slot (its
        # signature read again: 64 bytes), cancels the signature (16 x 00H, one short program), the data CRC, the 128
        # pages, the header; then the old slot's erase (pre-programming, erase proper) and its signing (one short
        # program). No erase in front of the pages. Times from the lines measured 2026-12-11 (to be recalibrated)
        steps = [('rset', m['rset'], False), ('cancel', m['pp'], True), ('crc', m['crc'], False),
                 ('pages', PAGES * m['page'], True), ('header', m['pp'], True), ('hgap', m['hgap'], False),
                 ('preprogram', m['opre'], True), ('erase', m['se'] - m['pre'], True), ('sign', m['pp'], True)]
        for name, d, w in steps:
            ops.append((name, t, t + d, w))
            t += d
        return ops
    steps = [('rset', m['rset'], False)]
    if first:
        steps += [('spre', m['pre'], True), ('serase', m['se'] - m['pre'], True)]
    else:
        steps += [('scan', m['scan'], False)]
        if reerase:
            steps += [('repre', m['pre'], True), ('reerase', m['se'] - m['pre'], True)]
    steps += [('crc', m['crc'], False), ('pages', PAGES * m['page'], True), ('header', m['pp'], True),
              ('hgap', m['hgap'], False), ('preprogram', m['opre'], True), ('erase', m['se'] - m['pre'], True)]
    for name, d, w in steps:
        ops.append((name, t, t + d, w))
        t += d
    return ops


SIG = bytes([0xA7, 0x3C, 0x59, 0xE2, 0x1B, 0xC6, 0x74, 0x8D, 0x36, 0xD9, 0x62, 0xB5, 0x0E, 0xF1, 0x4A, 0x9B])
SIG_OFF = 0x30                      # the clean-erase signature at +0030-003F (docs/system.md 7.4.2 "A clean slot")
SLOT_FREE = ('blank', 'blank-header-bits')          # the slots next_blank took (the flows in the campaign of 2026-12-11)
SLOT_CLEAN = ('clean', 'clean-bits')                # the slots next_clean takes (it reads 64 bytes: header + signature)


def is_sig(image):
    """the store uses the clean-erase signature: some slot reads clean, opened or carries the signature's
    states (fcpu-ref's words). The store of the runs of 2026-12-11 has none"""
    return any(k.split('-')[0] in ('clean', 'opened') for k, _ in slots(image)[0].values())


def flow_of(image):
    return 'sig' if is_sig(image) else 'save'


def sig_state(sl):
    """the signature place of a slot's bytes: 'sig' (the signature), 'zero' (16 x 00H: cancelled), 'ff', 'part'"""
    f = sl[SIG_OFF:SIG_OFF + 16]
    return 'sig' if f == SIG else 'zero' if f == bytes(16) else 'ff' if f == b'\xff' * 16 else 'part'


def clean_bytes():
    """a clean slot's bytes: FFH, the signature at +0030"""
    b = bytearray(b'\xff' * SLOT)
    b[SIG_OFF:SIG_OFF + 16] = SIG
    return bytes(b)


def has_bits(image, n):
    """slot n reads blank by its header (48 bytes FFH) but its data pages hold bits: a half-written slot"""
    if n is None:
        return False
    sl = slot_bytes(image)[n]
    return sl[:48] == b'\xff' * 48 and pages_used(sl) > 0


def reerase_expected(a, before):
    """the model inserts the erase before reuse when the new slot holds bits and the record is not the first behind
    the power-on (the first erases its suspect slot anyway)"""
    if getattr(a, 'reuse', 'either') in ('boot', 'sig', None) or not getattr(a, 'edits_before_cut', 0):
        return False
    pred = predicted_slots(before)
    return bool(pred) and has_bits(before, pred[1])


def op_at(t, ops):
    """the save step a cut at t (ms behind the last NV store, the rail's fall) falls into"""
    if t < ops[0][1]:
        return 'before'
    for name, t0, t1, _ in ops:
        if t0 <= t < t1:
            return name
    return 'after'


def cmp_frac_of(dest):
    """a patch write to patch dest (0-63): the compare stops in that patch (its first byte, a lower bound)"""
    return min(1.0, (TONE_PATCH0 + dest * PATCH + PATCH // 2) / 0x8000)


def aim_plan(kind, n, rng, m, nv_ms, jitter, p_control, ops_wanted, cmp_frac=1.0):
    """n cut times (ms behind the drain of the edit's last byte) aimed at the save's flash steps: each wanted step
    gets an equal share (ops_wanted may repeat a step to weigh it), the time uniform over the step widened by the
    jitter of the last store's time on both sides; p_control of the cuts are controls just before the first write step
    and just after the last. Returns [(target step, ms behind the drain)] for a clean store (no erase before reuse)"""
    plan = []
    for tgt, u in aim_targets(n, rng, p_control, ops_wanted):
        plan.append((tgt, aim_time(kind, tgt, u, m, nv_ms, jitter, cmp_frac, False)))
    return plan


def aim_targets(n, rng, p_control, ops_wanted):
    """the plan's targets with a uniform number each (the time is fixed per cut from the state: aim_time)"""
    out = []
    for i in range(n):
        if rng.random() < p_control:
            out.append(('control before' if rng.random() < 0.5 else 'control after', rng.random()))
        else:
            out.append((ops_wanted[(i * len(ops_wanted)) // n], rng.random()))   # in proportion
    rng.shuffle(out)
    return out


def aim_time(kind, tgt, u, m, nv_ms, jitter, cmp_frac, reerase, first=True):
    ops = save_ops(kind, m, cmp_frac, reerase, first)
    by = {o[0]: o for o in ops}
    wr = [o for o in ops if o[3]]
    if tgt == 'control before':
        t = wr[0][1] - 20.0 + u * (20.0 - jitter)
    elif tgt == 'control after':
        t = wr[-1][2] + jitter + u * (50.0 - jitter)
    else:
        _, t0, t1, _ = by[tgt]
        if tgt in ('erase', 'serase', 'reerase'):
            t1 = min(t1, t0 + 100.0)        # an erase proper: its first 100 ms (its length is open: 0.1-0.95 s)
        t = t0 - jitter + u * (t1 - t0 + 2 * jitter)
    return round(nv_ms + t - m['rail'], 3)


def entry_ops(m):
    return ['mark', 'body'] if m.get('flow') == 'sig' else ['entry']


def default_ops(m):
    return ['cancel', 'pages', 'header', 'preprogram', 'erase', 'sign'] if m.get('flow') == 'sig' else \
        ['spre', 'serase', 'pages', 'header', 'preprogram', 'erase']


def parse_weights(text):
    """--weights header:40,erase:25,...: the steps repeated by their weight (a list for aim_targets)"""
    out = []
    for it in text.split(','):
        k, w = it.split(':')
        out += [k.strip()] * int(w)
    return out


def hit_share(kind, m, jitter, p_control, ops_wanted, cmp_frac=1.0, first=True):
    """the expected share of cuts that fall inside a write step, the last store's time uniform within +-jitter"""
    ops = {o[0]: o for o in save_ops(kind, m, cmp_frac, False, first)}
    rows = []
    for name in ops_wanted:
        _, t0, t1, w = ops[name]
        if name in ('erase', 'serase', 'reerase'):
            t1 = min(t1, t0 + 100.0)        # aimed at its first 100 ms (aim_time)
        rows.append((name, t1 - t0, (t1 - t0) / (t1 - t0 + 2 * jitter) if w else 0.0))
    total = (1 - p_control) * sum(r[2] for r in rows) / len(rows)
    return rows, total


# ---- the judge -------------------------------------------------------------------------------------------------------
SLOT_RE = re.compile(r'slot\s+(\d+)\s+([0-9A-F]{6})\s+(\S+)\s*(.*)')


def slots(image):
    """fcpu-ref --slots: per slot (kind, the rest of the line); kind = blank / blank-header-bits / valid / garbage"""
    out = subprocess.run([REF, image, '--slots'], capture_output=True, text=True)
    res = {}
    for ln in out.stdout.splitlines():
        m = SLOT_RE.match(ln.strip())
        if m:
            res[int(m.group(1))] = (m.group(3).rstrip(':'), m.group(4))
    return res, out.stdout


def load_view(image):
    out = subprocess.run([REF, image], capture_output=True, text=True)
    return out.returncode, out.stdout


def classify(raw, rec, sig=None):
    """one cut: the residue's kinds (the slots that are neither blank nor a plain valid record with a clean log), and
    whether the recovered store is clean and loads. sig: the clean-erase signature's flow (None: seen from the bytes,
    a slot reading clean or opened, raw or recovered): every slot a counted record or clean; else every slot blank or
    valid, no record not counted"""
    s_raw, _ = slots(raw)
    s_rec, _ = slots(rec)
    if sig is None:
        sig = any(k.split('-')[0] in ('clean', 'opened') for k, _ in list(s_raw.values()) + list(s_rec.values()))
    kinds = []
    for n, (k, rest) in sorted(s_raw.items()):
        if sig and k == 'blank':
            kinds.append('blank without its signature (an erase or its signing cut)')
        elif k in ('opened', 'opened-bits'):
            kinds.append('opened (the signature cancelled)' + (': ' + rest.strip() if rest.strip() else ''))
        elif k == 'clean-bits':
            kinds.append('clean with bits outside the signature: ' + rest.strip())
        elif k == 'garbage':
            kinds.append('garbage: ' + rest.strip())
        elif k == 'blank-header-bits':
            # fcpu-ref's "blank-header-bits: data pages without a header" / "bits under a blank header": blank by its
            # header, but bits behind it (a record cut before its header, an erase cut). Counted as a residue (the
            # selftest's plant 'pages' guards that)
            kinds.append('blank ' + rest.strip())
        elif k == 'valid':
            m = re.search(r'(\d+) failing', rest)
            if m and int(m.group(1)):
                kinds.append('valid, a failing log entry')
            if 'not counted' in rest:
                kinds.append('valid, not counted')
    # the recovered store: the boot's clean-up (store.c cleanup) erased every garbage slot and every valid record
    # that is not counted; what it leaves BY DESIGN: a failing log entry (a cut entry program: skipped by the load,
    # the append point behind it) and bits under a blank header (the next record into that slot restarts it:
    # program_record's log_blank)
    # with the clean-erase signature (fcpu-ref's words clean / opened in the store) the boot leaves only counted
    # records and signed slots: a slot that is blank without its signature, opened or garbage after a boot is a fault.
    # (Found on the board: this test did not know the word "clean" and failed every cut of a sound store)
    if sig:
        ok_words = ('valid', 'clean')
    else:
        ok_words = ('valid', 'blank', 'blank-header-bits')
    clean = all(k in ok_words for k, rest in s_rec.values()) and \
        not any('not counted' in rest for k, rest in s_rec.values())
    rc, view = load_view(rec)
    return kinds or ['no residue (the cut fell outside a write)'], clean and rc == 0, view


LOG_RE = re.compile(r'log: (\d+) valid, (\d+) failing')


def tone_slot(image):
    """the tone RAM's slot in the load view (None: none)"""
    m = re.search(r'tone slot\s+(\d+)', load_view(image)[1])
    return int(m.group(1)) if m else None


def predicted_slots(before):
    """the slots a save of the tone RAM window can change, from the state before (store.c): an entry goes into the
    tone RAM's slot (its log); a record into the first blank slot behind the newest record (next_blank, round-robin
    from the slot with the highest number), then the old slot is erased (erase after). None: not predictable (no
    blank slot: next_blank's second pass erases one; read everything)"""
    s, txt = slots(before)
    old = tone_slot(before)
    num = {n: int(m.group(1), 16) for n, (k, rest) in s.items() if k == 'valid'
           for m in [re.search(r'number ([0-9A-F]{8})', rest)] if m}
    if old is None or not num:
        return None
    newest = max(num, key=lambda n: num[n])
    free = SLOT_CLEAN if any(k.split('-')[0] in ('clean', 'opened') for k, _ in s.values()) else SLOT_FREE
    for k in range(1, NSLOTS + 1):
        n = (newest + k) % NSLOTS
        if s.get(n, ('',))[0] in free:              # next_blank goes by the header; next_clean by the signature too
            return [old, n]
    return None


def touched_slots(before, edits_before=0):
    """predicted_slots plus, per earlier record of the same power-on (--edits-before-cut), the next slot that reads
    blank by its header behind the last one: the slots the cut record can change are then that record's old slot (the
    earlier record's new slot) and its new slot. Reading only the first record's two slots is not enough: in
    aim-record2 the second record's slot went unread, and the readback composed onto the state before showed no tone
    record at all ("no tone RAM image", cut0000: slot 78 = record 143 unread)"""
    pred = predicted_slots(before)
    if not pred or not edits_before:
        return pred
    s = slots(before)[0]
    free = SLOT_CLEAN if any(k.split('-')[0] in ('clean', 'opened') for k, _ in s.values()) else SLOT_FREE
    out = list(pred)
    for _ in range(edits_before):
        last = out[-1]
        nxt = next((n % NSLOTS for n in range(last + 1, last + NSLOTS) if n % NSLOTS not in out and
                    s.get(n % NSLOTS, ('',))[0] in free), None)
        if nxt is None:
            return None
        out.append(nxt)
    return out


def slot_bytes(image):
    with open(image, 'rb') as f:
        f.seek(STORE)
        st = f.read(STORE_LEN)
    return [st[n * SLOT:(n + 1) * SLOT] for n in range(NSLOTS)]


def pages_used(sl):
    """data pages (0x8000-0xFFFF, 256 bytes) not all FFH"""
    return sum(1 for k in range(0x8000, SLOT, 256) if sl[k:k + 256] != b'\xff' * 256)


def fresh_pages(sl):
    """a slot's data pages programmed in order from 8000 with no bit behind the last (no single-bit residue)"""
    used = [k for k in range(0x8000, SLOT, 256) if sl[k:k + 256] != b'\xff' * 256]
    return bool(used) and used == list(range(0x8000, 0x8000 + 256 * len(used), 256))


def marginal_page(b, r):
    """the bits that went from 0 back to 1 all lie in one data page, the last one the slot had programmed (a page
    whose program was cut): cal-record cut0037 read page 9100 of slot 65 with 16 bytes differing from cut0036's read
    of the same cells, some bits back to 1 with no erase in between (weakly programmed cells read either way).
    Returns that page's offset, else None"""
    up = [k for k in range(0x8000, SLOT) if b[k] & ~r[k] & 0xFF == 0 and r[k] & ~b[k] & 0xFF]
    if not up:
        return None
    pg = {k & ~0xFF for k in up}
    last = max((k for k in range(0x8000, SLOT, 256) if b[k:k + 256] != b'\xff' * 256), default=None)
    return pg.pop() if len(pg) == 1 and last in pg else None


def outcome(before, raw, first=True):
    """the raw readback against the state before, BY THE BYTES of every slot (fcpu-ref's words name a slot's kind,
    not its progress: cal-record's cut0035-0052 added data pages to a slot that read "blank header: data pages
    without a header" before and after, which the words alone judge "nothing"). old = the tone RAM's slot before;
    new = the slot the next record takes: the first behind the newest record that reads blank by its header,
    whatever bits it holds (store.c next_blank: the state is the header's; the boot marks the same slot suspect).
    first: the record is the first behind the power-on (its new slot erased before the pages, whatever it reads: the
    'suspect erase'); else the erase before reuse comes only for a slot with bits. Returns (class, the save step)."""
    if is_sig(before):
        return outcome_sig(before, raw)
    sb, sr = slot_bytes(before), slot_bytes(raw)
    ch = [n for n in range(NSLOTS) if sb[n] != sr[n]]
    if not ch:
        return 'nothing', 'before'
    old = tone_slot(before)
    pred = predicted_slots(before)
    new = pred[1] if pred else None
    wb, wr = slots(before)[0], slots(raw)[0]
    out = []
    if old in ch:
        ob, orw = sb[old], sr[old]
        if ob[:0x100] == orw[:0x100] and ob[0x8000:] == orw[0x8000:]:
            out.append(entry_old_outcome(ob, orw))
    if new is not None and new in ch:
        nb, nr = sb[new], sr[new]
        hdr = nr[:48] != b'\xff' * 48
        half = nb[:48] == b'\xff' * 48 and pages_used(nb) > 0
        if nr[:256] == bytes(256) and (first or half):
            # the part pre-programs the sector to 00H from its start (recal-record cut0002 / cut0003: 00H up to 5E00
            # and F000 of the blank slot 73; fcpu-ref reads the header of 00H as garbage: "header cut" before)
            z = next((k for k in range(SLOT) if nr[k] != 0), SLOT)
            out.append((('record: suspect erase cut while pre-programming (00H up to %04X)' if first else
                         'record: the erase before reuse cut while pre-programming (00H up to %04X)') % z,
                        'spre' if first else 'repre'))
        elif not half and all(bin(x ^ 0xFF).count('1') <= 2 for x in nr if x != 0xFF):
            # the erase proper cut near its end: single bits left scattered over the whole slot, the log area included
            # (cal-record2 cut0010 at 2071.0 ms: 51 bytes with one 0 bit each, 0A59-F79A)
            nz = sum(1 for x in nr if x != 0xFF)
            out.append(('record: %s cut in its erase proper (%d bytes with single bits left, scattered)' % (
                'the suspect erase' if first else 'an erase of the new slot', nz), 'serase' if first else 'reerase'))
        elif half and nr == b'\xff' * SLOT:
            out.append(('record: the suspect slot erased, no page yet' if first else
                        'record: the half-written slot erased, no page yet', 'serase' if first else 'reerase'))
        elif half and not hdr and marginal_page(nb, nr) is not None:
            out.append(('record: a cut page program reads differently (bits of page %04X back to 1, no erase: '
                        'marginal cells; %d data pages)' % (marginal_page(nb, nr), pages_used(nr)), 'pages'))
        elif half and not hdr and nr[:0x8000] == b'\xff' * 0x8000 and fresh_pages(nr) and \
                not all((x & y) == y for x, y in zip(nb, nr)):
            # the suspect erase (or the erase before reuse) removed the bits and the record programmed its pages
            # again from the first (aim-record1: 8 cuts by the time in the pages judged "the suspect erase cut")
            out.append(('record: pages cut (%d data pages, the %d before erased first)' % (pages_used(nr),
                                                                                         pages_used(nb)), 'pages'))
        elif half and not hdr and not all((x & y) == y for x, y in zip(nb, nr)):
            out.append(('record: %s cut (bits back to 1: %d data pages, %d before)' % (
                'the suspect erase' if first else 'the erase before reuse', pages_used(nr), pages_used(nb)),
                'serase' if first else 'reerase'))
        elif not hdr:
            out.append(('record: pages cut (%d data pages, %d before)' % (pages_used(nr), pages_used(nb)), 'pages'))
        elif wr[new][0] == 'garbage':
            out.append(('record: header cut', 'header'))
        elif wr[new][0] == 'valid':
            if old is not None and old in ch and not (sb[old][:0x100] == sr[old][:0x100] and
                                                     sb[old][0x8000:] == sr[old][0x8000:]):
                orw = sr[old]
                if orw == b'\xff' * SLOT:
                    out.append(('record complete', 'after'))
                else:
                    z = next((k for k in range(SLOT) if orw[k] != 0), SLOT)
                    pre = sum(1 for k in range(0, SLOT, 256) if orw[k:k + 256] == bytes(256))
                    down = all((x & y) == y for x, y in zip(ob, orw))
                    if z >= 256:
                        out.append(('record: erase cut while pre-programming (00H up to %04X, %d pages of 00)' %
                                    (z, pre), 'preprogram'))
                    elif down:
                        # bits only programmed, none erased, 00H not reached in the first bytes: the pre-programming's
                        # first moment (aim-record1 cut0103, 2239.1 ms: slot 69's first page only, the header's bits
                        # partly down; fcpu-ref: "a foreign header")
                        nd = sum(1 for x, y in zip(ob, orw) if x != y)
                        out.append(('record: erase cut at the start of its pre-programming (%d bytes with bits down, '
                                    'none up; the old slot: %s)' % (nd, wr[old][1].strip()[:30]), 'preprogram'))
                    else:
                        out.append(('record: erase cut (the old slot: %s)' % wr[old][1].strip()[:40], 'erase'))
            else:
                out.append(('record: header written, the old slot untouched', 'header/erase'))
    elif old in ch and not out:
        out.append(('the old slot changed without a new record', '?'))
    rest = [n for n in ch if n != old and n != new]
    # a residue under a blank header that only reads differently (bits back to 1, none down): no write, weak cells
    # of a cut program or erase read either way (aim-record1 cut0039: slot 70, cut0016's erase residue of 5 bytes,
    # read again 23 cuts later with one bit of byte 2375 back to 1)
    weak = [n for n in rest if sb[n][:48] == b'\xff' * 48 and all((x & y) == x for x, y in zip(sb[n], sr[n]))]
    for n in weak:
        k = sum(bin(y & ~x & 0xFF).count('1') for x, y in zip(sb[n], sr[n]))
        out.append(('a residue reads differently (slot %d: %d bits back to 1, none down, no write: marginal cells)' %
                    (n, k), 'marginal'))
    rest = [n for n in rest if n not in weak]
    if rest:
        out.append(('UNPREDICTED: slots %s changed' % rest, '?'))
    if not out:
        out.append(('other: slots %s changed' % ch, '?'))
    return '; '.join(c for c, _ in out), out[0][1]


LOG0, NPLACES, MARK = 0x100, 1016, 0x1B


def entry_class(e, tone=True):
    """fcpu-ref's ref_entry_class (fw/flash/judge/ref.c) on 32 bytes: 0 blank (the taken mark FFH), 1 valid, 2 not
    valid (garbage: a marked place whose entry is not valid)"""
    if e[MARK] == 0xFF:
        return 0
    t = e[0]
    if not (t == 1 or (t == 2 and tone) or (t in (3, 4) and not tone)):
        return 2
    if zlib.crc32(bytes(e[:0x1C])) != int.from_bytes(e[0x1C:0x20], 'little'):
        return 2
    if t == 1 and (not 1 <= e[1] <= 5 or any(e[3 + 3 * k] & 0x80 for k in range(e[1]))):
        return 2
    if t == 2 and e[2] > 0x3F and e[2] != 0xFF:
        return 2
    return 1


def places(sl):
    return [sl[LOG0 + 32 * k:LOG0 + 32 * k + 32] for k in range(NPLACES)]


def append_place(sl):
    """the append point [D]: the first place whose taken mark reads FFH (None: the log is full)"""
    return next((k for k, e in enumerate(places(sl)) if e[MARK] == 0xFF), None)


def entry_mark_outcome(ob, orw, tone=True):
    """an entry's residue under the taken mark, by the bytes of the log area: (class, step), or None when the log
    area is unchanged. Steps: mark (the mark's program), mgap / body (marked, the body not visible or cut), after"""
    pb, pr = places(ob), places(orw)
    ch = [k for k in range(NPLACES) if pb[k] != pr[k]]
    if not ch:
        return None
    if len(ch) > 1:
        return 'UNPREDICTED: the log changed in %d places (%s)' % (len(ch), ch[:4]), '?'
    k = ch[0]
    ap = append_place(ob)
    where = '' if k == ap else 'NOT AT THE APPEND POINT (place %s): ' % ap
    e = pr[k]
    body_ff = e[:MARK] + e[MARK + 1:] == b'\xff' * 31
    if e[MARK] == 0xFF:
        return 'UNPREDICTED: %sthe entry\'s body in place %d without its taken mark' % (where, k), '?'
    if body_ff:
        c = ('entry: mark only (place %d taken, the body not begun or nothing visible)' % k if e[MARK] == 0 else
             'entry: the mark cut (place %d: the mark %02XH, set in part: the place taken)' % (k, e[MARK]))
        return ('UNPREDICTED: ' + where + c, '?') if where else (c, 'mark' if e[MARK] else 'mgap')
    c = entry_class(e, tone)
    c = ('entry complete (place %d)' % k, 'after') if c == 1 else \
        ('entry: marked, the body cut (place %d, not valid)' % k, 'body')
    return ('UNPREDICTED: ' + where + c[0], '?') if where else c


def mark_rules(before, raw, rec=None, tone=None):
    """the taken mark's rule as a test on the bytes [D]: no byte of a log place changes after a readback
    showed its mark set and its entry not valid (the place is passed over for good), in any slot whose header is
    unchanged (an erase is no change of a place); the next entry lies in the next place (outcome's append point).
    Returns the failures"""
    out = []
    sb = slot_bytes(before)
    for img, what in ((raw, 'raw'),) + (((rec, 'recovered'),) if rec else ()):
        sr = slot_bytes(img)
        for n in range(NSLOTS):
            b, r = sb[n], sr[n]
            if b == r or b[:48] != r[:48] or b[:48] == b'\xff' * 48:
                continue
            t = n == (tone if tone is not None else tone_slot(before))
            for k, (e0, e1) in enumerate(zip(places(b), places(r))):
                if e0 != e1 and e0[MARK] != 0xFF and entry_class(e0, t) == 2:
                    out.append('RULE MARK: slot %d place %d (marked, not valid before) changed (%s)' % (n, k, what))
        sb = slot_bytes(raw)                        # the recovered against the raw readback
    return out


def entry_outcome(old, sb, sr, wb, wr, sig=False):
    """an entry's residue in the tone RAM's slot (its log area 0100-7FFF only), or None"""
    ob, orw = sb[old], sr[old]
    if sig and ob[:0x100] == orw[:0x100] and ob[0x8000:] == orw[0x8000:]:
        return entry_mark_outcome(ob, orw)
    if ob[:0x100] == orw[:0x100] and ob[0x8000:] == orw[0x8000:]:
        return entry_old_outcome(ob, orw)
    return None


def entry_old_outcome(ob, orw):
    """an entry's residue under the program before the taken mark (one program; the folders of the campaign of 2026-12-11), by the bytes:
    one place changed, valid or not (fcpu-ref's counts no longer see a cut entry whose byte 1B reads FFH)"""
    pb, pr = places(ob), places(orw)
    ch = [k for k in range(NPLACES) if pb[k] != pr[k]]
    if len(ch) != 1:
        return 'the old slot\'s log area changed in %d places' % len(ch), '?'
    return ('entry complete', 'after') if entry_class(pr[ch[0]]) == 1 else ('entry cut', 'entry')


def outcome_sig(before, raw):
    """the raw readback against the state before under the clean-erase signature (the words for what a
    cut leaves, docs/system.md 7.4.2 "A power cut in the flow"). old = the tone RAM's slot, new = the next clean slot
    behind the newest record. Returns (class, the save step)"""
    sb, sr = slot_bytes(before), slot_bytes(raw)
    ch = [n for n in range(NSLOTS) if sb[n] != sr[n]]
    if not ch:
        return 'nothing', 'before'
    old = tone_slot(before)
    pred = predicted_slots(before)
    new = pred[1] if pred else None
    wb, wr = slots(before)[0], slots(raw)[0]
    out = []
    if old in ch:
        e = entry_outcome(old, sb, sr, wb, wr, True)
        if e:
            out.append(e)
    if new is not None and new in ch:
        nb, nr = sb[new], sr[new]
        hdr = nr[:48] != b'\xff' * 48
        st = sig_state(nr)
        rest_ff = nr[0x40:] == b'\xff' * (SLOT - 0x40) and not hdr
        if not hdr and rest_ff and st in ('part', 'sig'):
            out.append(('record: cancel cut (the signature partly 00H)', 'cancel'))
        elif not hdr and rest_ff and st == 'zero':
            out.append(('record: cut behind the cancel, no page yet (opened)', 'cancel'))
        elif not hdr:
            out.append(('record: pages cut (%d data pages; the signature %s)' % (pages_used(nr), st), 'pages'))
        elif wr[new][0] == 'garbage':
            out.append(('record: header cut', 'header'))
        elif wr[new][0] == 'valid':
            ob, orw = (sb[old], sr[old]) if old is not None else (None, None)
            if old is None or orw == ob:
                out.append(('record: header written, the old slot untouched', 'header/hgap'))
            elif orw == clean_bytes():
                out.append(('record complete', 'after'))
            elif orw[SIG_OFF:SIG_OFF + 16] != b'\xff' * 16 and orw[:SIG_OFF] + orw[SIG_OFF + 16:] == \
                    b'\xff' * (SLOT - 16):
                out.append(('record: the old slot\'s signing cut (the signature place %s)' % sig_state(orw), 'sign'))
            elif orw == b'\xff' * SLOT:
                out.append(('record: the old slot erased, not yet signed (the erase proper cut, or the signing '
                            'not begun)', 'erase'))
            elif all((x & y) == y for x, y in zip(ob, orw)):
                z = next((k for k in range(SLOT) if orw[k] != 0), SLOT)
                if z >= 256:
                    out.append(('record: the old slot\'s erase cut while pre-programming (00H up to %04X)' % z,
                                'preprogram'))
                else:
                    out.append(('record: the old slot\'s erase cut at the start of its pre-programming (%d bytes with '
                                'bits down, none up)' % sum(1 for x, y in zip(ob, orw) if x != y), 'preprogram'))
            else:
                nz = sum(1 for x in orw if x != 0xFF)
                out.append(('record: the old slot\'s erase cut in its erase proper (%d bytes not FFH)' % nz, 'erase'))
        else:
            out.append(('record: the new slot reads %s' % wr[new][0], '?'))
    elif old in ch and not out:
        out.append(('the old slot changed without a new record', '?'))
    rest = [n for n in ch if n != old and n != new]
    weak = [n for n in rest if sb[n][:48] == b'\xff' * 48 and all((x & y) == x for x, y in zip(sb[n], sr[n]))]
    for n in weak:
        k = sum(bin(y & ~x & 0xFF).count('1') for x, y in zip(sb[n], sr[n]))
        out.append(('a residue reads differently (slot %d: %d bits back to 1, none down, no write: marginal cells)' %
                    (n, k), 'marginal'))
    rest = [n for n in rest if n not in weak]
    if rest:
        out.append(('UNPREDICTED: slots %s changed' % rest, '?'))
    if not out:
        out.append(('other: slots %s changed' % ch, '?'))
    return '; '.join(c for c, _ in out), out[0][1]


def sig_rules(before, raw, rec, full=False, read=None):
    """the signature's rules (docs/system.md 7.4.2 "A clean slot") as tests on the bytes [D]: (1) no data page programmed into a slot whose
    signature place is not 00H, and only into a slot that was clean before; (2) a recovered store holds only counted
    records and clean slots (over the slots read; every slot on a full readback); (4) no slot reads clean with a bit
    outside its signature (fcpu-ref's clean-bits), raw or recovered. (3), the content check, is content_check.
    Returns the failures"""
    out = []
    sb, sr = slot_bytes(before), slot_bytes(raw)
    wb = slots(before)[0]
    read = list(range(NSLOTS)) if full or read is None else read
    for n in read:
        b, r = sb[n], sr[n]
        down = any(x & ~y & 0xFF for x, y in zip(b[0x8000:], r[0x8000:]))
        if down and wb.get(n, ('',))[0] != 'valid':   # (the old slot's pre-programming: a valid record before)
            if sig_state(r) != 'zero':
                out.append('RULE 1: slot %d took data bits with its signature place %s' % (n, sig_state(r)))
            elif wb.get(n, ('',))[0] != 'clean':
                out.append('RULE 1: slot %d took data bits but read %s before (not clean)' % (n, wb.get(n, ('?',))[0]))
    for img, what in ((raw, 'raw'), (rec, 'recovered')):
        w = slots(img)[0]
        for n in read:
            if w.get(n, ('',))[0] == 'clean-bits':
                out.append('RULE 4: slot %d reads clean with bits outside its signature (%s)' % (n, what))
    w = slots(rec)[0]
    for n in read:
        k, rest = w.get(n, ('?', ''))
        if not (k == 'clean' or k == 'valid' and ' counted' in ' ' + rest and 'not counted' not in rest):
            out.append('RULE 2: the recovered slot %d reads %s (neither a counted record nor clean)' % (
                n, (k + ' ' + rest.strip())[:50]))
    return out


def sig_zero(before, raw, full=False, read=None):
    """the 00H rule (the evidence for programming the 16 bytes twice) [D]: in the raw readback
    every slot that a record has started reads exactly 16 x 00H at +0030, never a mix. Started: fcpu-ref reads it
    valid, opened or opened-bits, or anything is programmed outside the signature's place (a header, the log, a data
    page). A mix in a slot with nothing else programmed is a cut cancel (fcpu-ref: blank, no signature), no fault;
    a slot changed in the cycle counts only if it was clean or opened before (the old record under its erase: its
    pre-programming and erase proper leave the place as they leave the rest). Returns (the started slots the cut's cycle changed, of those 00H, the older started slots read, of those 00H,
    the failures)"""
    sb, sr = slot_bytes(before), slot_bytes(raw)
    w, wb = slots(raw)[0], slots(before)[0]
    read = list(range(NSLOTS)) if full or read is None else read
    n = good = n_old = good_old = 0
    out = []
    for k in read:
        r = sr[k]
        word = w.get(k, ('',))[0]
        rest = r[:SIG_OFF] + r[SIG_OFF + 16:]
        if not (word in ('valid', 'opened', 'opened-bits') or rest.count(0xFF) != len(rest)):
            continue
        if r != sb[k] and wb.get(k, ('',))[0] not in ('clean', 'opened', 'opened-bits'):
            continue                                    # an old record under its erase (pre-programming, erase proper)
        z = sig_state(r) == 'zero'
        if r != sb[k]:
            n, good = n + 1, good + z
        else:
            n_old, good_old = n_old + 1, good_old + z
        if not z:
            out.append('RULE 00H: slot %d (%s) reads %s at +0030, not 16 x 00H: %s' % (
                k, word, sig_state(r), r[SIG_OFF:SIG_OFF + 16].hex()))
    return n, good, n_old, good_old, out


def tone_image(image, tmp):
    return image_of(image, 'ffff', os.path.join(tmp, 't%d' % (hash(image) & 0xFFFF)))


def last_burst(mrx, gap_ms=500.0):
    """the MRX records of the last edit: behind the last gap of more than gap_ms (a patch write is one burst)"""
    k = 0
    for i in range(1, len(mrx)):
        if (mrx[i].xtal - mrx[i - 1].xtal) / 12000.0 > gap_ms:
            k = i
    return mrx[k:]


def mid_state(before, raw, out):
    """--edits-before-cut 1: the state between the first record (complete) and the cut second one, made from the
    bytes: the first record's old slot erased (o1), its new slot n1 as the raw readback holds it when that reads as a
    valid record, else (the second record's erase-after has begun on n1) the second record's slot n2 copied into n1
    (a header newer than every other: predicted_slots then names n1 and n2 as the second record's old and new)"""
    pred = predicted_slots(before)
    if not pred:
        return before
    o1, n1 = pred
    img = bytearray(open(before, 'rb').read())
    r = open(raw, 'rb').read()
    sig = is_sig(before)
    if o1 is not None:
        img[STORE + o1 * SLOT:STORE + (o1 + 1) * SLOT] = clean_bytes() if sig else b'\xff' * SLOT
    w = slots(raw)[0]
    sb = slot_bytes(before)
    n2 = next((k % NSLOTS for k in range(n1 + 1, n1 + NSLOTS) if sb[k % NSLOTS][:48] == b'\xff' * 48
               and k % NSLOTS != o1 and (not sig or sig_state(sb[k % NSLOTS]) == 'sig')), None)
    src = n1 if w.get(n1, ('',))[0] == 'valid' or n2 is None else n2
    img[STORE + n1 * SLOT:STORE + (n1 + 1) * SLOT] = r[STORE + src * SLOT:STORE + (src + 1) * SLOT]
    open(out, 'wb').write(img)
    return out


def content_check(before, rec, run, tmp, edits_before=0):
    """old or new, never a mix (R-commit): the recovered tone RAM image must be the state OLD (the image before, with
    the stores the run made before the edit's first MIDI byte: the boot's) or NEW (with every store of the run laid
    over it). Anything else is a MIX, with the addresses that differ from both. A prefix of the stores is no NEW: a
    rule that took one ("new (423 of 450 stores)", where the last 27 stores wrote the values already in place) could
    hide a partial edit. Returns (verdict, text)."""
    b, r = tone_image(before, tmp), tone_image(rec, tmp)
    if b is None or r is None:
        return None, 'no tone RAM image'
    run = run or []
    mrx = [x for x in run if x.kind == 'MRX']
    if edits_before:
        mrx = last_burst(mrx)                           # OLD: with the earlier edits' stores (their saves completed)
    t0 = mrx[0].xtal if mrx else None
    nv = [x for x in run if x.kind == 'NV' and x.card == 0]
    old, new = bytearray(b), bytearray(b)
    for x in nv:
        new[x.a] = x.data
        if t0 is not None and x.xtal < t0:
            old[x.a] = x.data
    if r == bytes(old) or (r == b and not edits_before):
        return True, 'old'
    if r == bytes(new):
        return True, 'new (%d stores, %d bytes changed)' % (len(nv), sum(1 for i in range(len(b)) if b[i] != new[i]))
    d = [i for i in range(len(r)) if r[i] != new[i] and r[i] != old[i]]
    dn = [i for i in range(len(r)) if r[i] != new[i]]
    return False, 'a MIX: %d bytes neither old nor new%s; %d bytes not new (%s)' % (
        len(d), (' (%s)' % ' '.join('%04X' % i for i in d[:16])) if d else '', len(dn),
        ' '.join('%04X' % i for i in dn[:16]))


def lcd_screens(run):
    """the LCD's screens from the debug stream's LCD records (HD44780: 80H|addr sets the address, 01H clears, data
    writes and steps on); [(xtal, line 1 + ' | ' + line 2)] at every change"""
    ram, ac, out = [0x20] * 128, 0, []
    for r in run:
        if r.kind != 'LCD':
            continue
        if r.rs == 0:
            if r.data & 0x80:
                ac = r.data & 0x7F
            elif r.data == 1:
                ram, ac = [0x20] * 128, 0
        else:
            ram[ac] = r.data
            ac = (ac + 1) & 0x7F
        s = bytes(ram[0:40]).decode('latin1') + ' | ' + bytes(ram[64:104]).decode('latin1')
        if not out or out[-1][1] != s:
            out.append((r.xtal, s))
    return out


def stream_run(p):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import s5dbg
    fb = os.path.join(p, 'dbg.bin')
    if not os.path.exists(fb):
        return None
    runs = s5dbg.split_runs(s5dbg.decode(open(fb, 'rb').read())[0])
    return runs[-1] if runs else None


def screen_before_edit(run):
    """the screen the boot left before the edit's first byte: the recovered state of the cut BEFORE this one"""
    if not run:
        return None
    mrx = [r for r in run if r.kind == 'MRX']
    t = mrx[0].xtal if mrx else None
    sc = [s for x, s in lcd_screens(run) if t is None or x < t]
    return sc[-1].rstrip() if sc else None


def rule_check(before, raw, rec, t_rel, m, cmp_frac, rule='new', reuse='either', first=True):
    """the rule [D] as a test on the bytes: no page program onto cells not erased since their last
    program, i.e. **no slot's data pages may grow over a readback that already showed bits in it under a blank
    header**. R1 (--reuse boot): the boot leaves no half-written slot (the recovered store has none). R2: the new slot
    held bits under a blank header before; the raw slot changed by programming alone (only 1 -> 0, the header still
    FFH, its first page not the erase's 00H) at a time before the erase before reuse could have ended its
    pre-programming (behind the suspect erase's or the erase before reuse's pre-programming; with --reuse boot never
    allowed). Returns the failures;
    --rule old: none (the rule before the decision: over-programming equal data allowed)"""
    if rule == 'old':
        return []
    out = []
    if reuse == 'boot':
        half = [n for n, sl in enumerate(slot_bytes(rec)) if sl[:48] == b'\xff' * 48 and pages_used(sl) > 0]
        if half:
            out.append('RULE: the boot left half-written slots %s (bits under a blank header)' % half)
    pred = predicted_slots(before)
    if pred and has_bits(before, pred[1]):
        n = pred[1]
        b, r = slot_bytes(before)[n], slot_bytes(raw)[n]
        if r != b and r[:48] == b'\xff' * 48 and r[:256] != bytes(256):
            only_down = all((x & y) == y for x, y in zip(b[0x8000:], r[0x8000:]))
            if only_down:
                # after an erase before reuse the pages start again from the first: at most this many by the cut
                # (the erase proper taken as short as nothing, a page as fast as 0.6 ms: the bounds in its favour)
                ops = {o[0]: o for o in save_ops('record', m, cmp_frac, True, first)}
                bound = ops['spre' if first else 'repre'][2] + m['crc']
                allowed = 0 if t_rel is None or t_rel < bound else int((t_rel - bound) / 0.6) + 1
                if reuse == 'boot' or pages_used(r) > allowed:
                    out.append('RULE: slot %d\'s data pages grew over bits left under its blank header (%d -> %d '
                               'pages, programming only, the cut %s ms behind the store%s)' % (
                                   n, pages_used(b), pages_used(r), '%.1f' % t_rel if t_rel is not None else '-',
                                   '' if reuse == 'boot' else ', more than the %d an erase before reuse '
                                   'could have let it program by then' % allowed))
    return out


D50_CHARS = ' ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz1234567890-'


def patch_name(pt):
    return ''.join(D50_CHARS[x] if x < 64 else '?' for x in pt[384:402]).rstrip()


def edit_patches(run, gap_ms=500.0):
    """per edit (an MRX burst) of a run: the patch its NV stores wrote ({window address: byte}, the selection 7F10
    left out); [] when the run has none"""
    mrx = [r for r in run if r.kind == 'MRX']
    starts = [m.xtal for i, m in enumerate(mrx) if i == 0 or (m.xtal - mrx[i - 1].xtal) / 12000.0 > gap_ms]
    out = []
    for k, t0 in enumerate(starts):
        t1 = starts[k + 1] if k + 1 < len(starts) else float('inf')
        out.append({r.a: r.data for r in run if r.kind == 'NV' and r.card == 0 and t0 <= r.xtal < t1 and
                    r.a != 0x7F10})
    return out


def audit_edits(d, cuts):
    """--edits-before-cut runs with readbacks recorded 2026-12-11 or earlier (--partial without the cut record's new slot: the
    state before each cut is not known, see touched_slots): judged by what the bytes and the screens still prove.
    Per cut: the patch at the boot (the screen), the patches of the two edits (their NV stores), the patch the next
    boot shows. Checks: (1) every valid tone record read is the base's tone RAM with patch dest = one of the edits'
    patches, nothing else changed (no mix); (2) record numbers: the first edit makes a record when its patch differs
    from the boot's, the second when the next boot shows it; the newest number read never runs ahead of that count,
    a full readback's newest equals it (a lost record shows as a gap), and every number holds one patch. Returns
    {cut: (class, step, [faults])}"""
    import tempfile
    base = os.path.join(d, 'base.bin')
    res = {}
    with tempfile.TemporaryDirectory() as tmp:
        bt = tone_image(base, tmp)
        num_patch = {}
        sb, _ = slots(base)
        count = max((int(m.group(1), 16) for n, (k, rest) in sb.items() if k == 'valid' and n >= 64
                     for m in [re.search(r'number ([0-9A-F]{8})', rest)] if m), default=0)
        info = []
        for c in cuts:
            p = os.path.join(d, c)
            meta = json.load(open(os.path.join(p, 'cut.json')))
            run = stream_run(p)
            info.append((c, p, meta, run))
        for i, (c, p, meta, run) in enumerate(info):
            faults = []
            eds = edit_patches(run) if run else []
            if len(eds) < 2 or not eds[0] or not eds[1]:
                res[c] = ('no two edits in the stream', '?', ['the stream holds %d edits' % len(eds)])
                continue
            addrs = sorted(eds[1])
            w0 = addrs[0]
            pats = [bytes(e.get(w0 + k, 0) for k in range(PATCH)) for e in eds[:2]]
            names = [patch_name(x) for x in pats]
            boot = screen_before_edit(run) or ''
            nxt = None
            if i + 1 < len(info) and info[i + 1][3]:
                nxt = screen_before_edit(info[i + 1][3])
            pboot = next((k for k in (0, 1) if names[k] and names[k] in boot), None)
            prec = next((k for k in (0, 1) if nxt and names[k] and names[k] in nxt), None)
            first_saves = pboot != 0
            second_done = prec == 1 if nxt else None
            count += int(first_saves) + int(bool(second_done))
            read = list(range(64, NSLOTS)) if meta.get('full') else (meta.get('slots') or [])
            seen = []
            for f in ('raw.bin', 'recovered.bin'):
                fp = os.path.join(p, f)
                if not os.path.exists(fp) or (f == 'recovered.bin' and meta.get('skipped')):
                    continue
                w = slots(fp)[0]
                img = open(fp, 'rb').read()
                for n in read:
                    k, rest = w.get(n, ('', ''))
                    m = re.search(r'number ([0-9A-F]{8})', rest)
                    if k != 'valid' or not m:
                        continue
                    q = int(m.group(1), 16)
                    dt = img[STORE + n * SLOT + 0x8000:STORE + (n + 1) * SLOT]
                    which = next((k2 for k2 in (0, 1) if dt[w0:w0 + PATCH] == pats[k2]), None)
                    other = [a for a in range(0x8000) if not (w0 <= a < w0 + PATCH or a == 0x7F10) and dt[a] != bt[a]]
                    if which is None or other:
                        faults.append('a MIX: record %d in slot %d (%s) holds neither edit\'s patch whole or differs '
                                      'outside it at %d bytes' % (q, n, f, len(other)))
                    else:
                        pn = names[which]
                        if num_patch.setdefault(q, pn) != pn:
                            faults.append('record %d holds %s here, %s elsewhere' % (q, pn, num_patch[q]))
                    seen.append(q)
            hi = count + (1 if second_done is None else 0)      # the last cut: no next boot tells the second
            if seen and max(seen) > hi:
                faults.append('record %d read, more than the %d the edits can have made' % (max(seen), hi))
            if meta.get('full') and seen and not count <= max(seen) <= hi:
                faults.append('the full readback\'s newest record is %d, the edits made %d: %s' % (
                    max(seen), count, 'a record lost' if max(seen) < count else 'more records than edits'))
            if nxt is not None and prec is None:
                faults.append('the next boot shows %r: neither edit\'s patch' % nxt)
            if first_saves:
                cls = 'the second record %s' % ('complete (the next boot shows the second patch)' if second_done else
                                                 'cut (the next boot shows the first edit\'s patch)')
            else:
                cls = 'the first edit equal to the stored patch (no save): the cut record is the first behind the ' \
                      'power-on, %s' % ('complete' if second_done else 'cut')
            res[c] = (cls + '; records read %s' % sorted(set(seen)), 'after' if second_done else 'cut', faults)
    return res


def judge(d, model=None, rule='new', reuse=None):
    import tempfile
    cuts = sorted(x for x in os.listdir(d) if re.fullmatch(r'cut\d{4}', x))
    base = os.path.join(d, 'base.bin')
    if reuse is None:                   # the flow from the store's bytes: a clean slot anywhere = the signature
        reuse = 'sig' if os.path.exists(base) and is_sig(base) else 'save'
        print('s5cut judge: the flow from the store: --reuse %s' % reuse)
    model = dict(model or MODEL, flow='sig' if reuse == 'sig' else 'save')
    table = collections.Counter()
    ops = collections.Counter()
    bad = []
    zero = [0, 0, 0, 0]                                 # the 00H rule: changed slots, of those 00H; older, of those
    unfinished = []
    audit = None
    legacy = False                  # an --edits-before-cut run read back without the cut record's slot: no state known
    for c in cuts:
        f = os.path.join(d, c, 'cut.json')
        if os.path.exists(f):
            m0 = json.load(open(f))
            e0 = m0.get('edits_before', 0)
            legacy |= bool(e0) and not m0.get('full') and len(m0.get('slots') or []) < 2 + e0
    with tempfile.TemporaryDirectory() as tmp:
        for i, c in enumerate(cuts):
            p = os.path.join(d, c)
            if not (os.path.exists(os.path.join(p, 'cut.json')) and os.path.exists(os.path.join(p, 'raw.bin')) and
                    os.path.exists(os.path.join(p, 'recovered.bin'))):
                print('  %s: unfinished (no cut.json or no readback: a run stopped by hand), not judged' % c)
                unfinished.append(c)
                continue
            meta = json.load(open(os.path.join(p, 'cut.json')))
            rec = os.path.join(p, 'recovered.bin')
            eb = meta.get('edits_before', 0)
            if eb and legacy:
                if audit is None:
                    audit = audit_edits(d, [x for x in cuts if x not in unfinished and
                                            os.path.exists(os.path.join(d, x, 'recovered.bin'))])
                cls, step, faults = audit.get(c, ('not audited', '?', ['not audited']))
                txt, tm = timing(p, meta)
                ops[(meta.get('target', '-'), '-', step)] += 1
                table['(audited) ' + cls.split(';')[0]] += 1
                print('  %s: record, %d edit before, the cut %.1f ms behind the NV store, partial readback without '
                      'the cut record\'s new slot: audited: %s' % (c, eb, tm.get('cut_after_nv_ms', -1), cls))
                if faults:
                    bad.append((c, meta, faults))
                continue
            kinds, clean, _ = classify(os.path.join(p, 'raw.bin'), rec, True if reuse == 'sig' else None)
            for k in kinds:
                table[k] += 1
            txt, tm = timing(p, meta)
            line = '  %s: %s, %s (asked %.3f%s): %s; %s' % (
                c, meta['edit'], cut_text(meta), meta['want_ms'], ' behind the NV store, on the board\'s clock' if
                meta.get('aim_on') == 'nv' else '', kinds[0] if len(kinds) == 1 else kinds, txt)
            why = []
            if not clean:
                why.append('the recovered store not clean (a garbage slot or a record not counted; the raw residue was %s)' % kinds)
            before = meta.get('before') and os.path.join(d, meta['before'])
            if before and os.path.exists(before):
                kind = meta.get('kind', 'record' if meta['edit'] == 'record' else 'entry')
                first = not meta.get('edits_before', 0)
                bj = before
                if not first and kind == 'record':
                    bj = mid_state(before, os.path.join(p, 'raw.bin'), os.path.join(tmp, 'mid.bin'))
                cls, step = outcome(bj, os.path.join(p, 'raw.bin'), first)
                t_rel = tm.get('cut_after_nv_ms')
                reer = kind == 'record' and not first and reuse not in ('boot', 'sig') and bool(predicted_slots(bj)) and \
                    has_bits(bj, predicted_slots(bj)[1])
                by_t = op_at(t_rel, save_ops(kind, model or MODEL, meta.get('cmp_frac', 1.0), reer, first)) \
                    if t_rel is not None else '-'
                if cls == 'record complete' and by_t == 'erase':
                    cls = 'record complete (by the time: the old slot\'s erase cut in its erase proper, nothing visible)'
                if cls == 'nothing' and by_t in ('serase', 'reerase'):
                    cls = 'nothing (by the time: %s cut: nothing visible, the slot reads FFH)' % (
                        'suspect erase' if by_t == 'serase' else 'the erase before reuse')
                ops[(meta.get('target', '-'), by_t, step)] += 1
                if reuse == 'sig':
                    why += sig_rules(bj, os.path.join(p, 'raw.bin'), rec, meta.get('full', True),
                                     meta.get('slots'))
                    zn, zg, zo, zgo, zf = sig_zero(bj, os.path.join(p, 'raw.bin'), meta.get('full', True),
                                                   meta.get('slots'))
                    zero = [x + y for x, y in zip(zero, (zn, zg, zo, zgo))]
                    why += zf
                    why += mark_rules(bj, os.path.join(p, 'raw.bin'), rec)
                elif kind == 'record':
                    why += rule_check(bj, os.path.join(p, 'raw.bin'), rec, t_rel, model or MODEL,
                                      meta.get('cmp_frac', 1.0), rule, reuse, first)
                ok, ctext = content_check(before, rec, stream_run(p), tmp, meta.get('edits_before', 0))
                line += '\n      raw against before: %s (step %s); by the time: %s; recovered: %s' % (
                    cls, step, by_t, ctext)
                if ok is False:
                    why.append(ctext)
                if cls.startswith('UNPREDICTED') or 'UNPREDICTED' in cls:
                    why.append(cls)
            nxt = os.path.join(d, cuts[i + 1]) if i + 1 < len(cuts) else None
            if nxt:
                sc = screen_before_edit(stream_run(nxt))
                if sc:
                    line += '\n      the next boot shows: %r' % sc
            if why:
                bad.append((c, meta, why))
            print(line)
    print('s5cut judge: %d cuts in %s%s' % (len(cuts) - len(unfinished), d, ', %d unfinished (not judged): %s' % (
        len(unfinished), ' '.join(unfinished)) if unfinished else ''))
    for k, n in table.most_common():
        print('  %5d  %s' % (n, k))
    if ops:
        print('  per cut: the aimed step, the step by the time against the model, the step the residue shows')
        print('  %5s  %-16s %-14s %s' % ('n', 'aimed', 'by the time', 'by the residue'))
        for (tg, bt, st), n in sorted(ops.items()):
            print('  %5d  %-16s %-14s %s' % (n, tg, bt, st))
    if reuse == 'sig':
        print('  cancelled signatures read 00H: %d of %d (slots a record started, changed in the cut\'s cycle; the '
              'older ones read again: %d of %d)%s' % (zero[1], zero[0], zero[3], zero[2],
                                                      '' if zero[1] == zero[0] and zero[3] == zero[2] else ': FAIL'))
    for c, meta, why in bad:
        print('  NOT RECOVERED: %s (edit %s, %s): %s' % (c, meta['edit'], cut_text(meta),
                                                                           '; '.join(why)))
    done = len(cuts) - len(unfinished)
    print('s5cut judge: %s' % ('PASS' if done and not bad else 'FAIL'))
    return 0 if done and not bad else 1


def replay_dirs(dirs):
    """--aim-on nv proven on stored captures: per cut the capture replayed read by read as the Pi received it
    (s5dbg.replay from the edit's first MIDI byte on the Pi's clock), the anchor against the full decode's last NV
    store of the edit, the mapped time against the run's lower envelope (a line through the 500 ms bins' lowest
    (arrival - board time): the Pi's and the board's clocks with their rate), and the old op's drain -> store.
    Prints the distributions; 0 when every cut's anchor is the true last store and the mapping is within 0.2 ms"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import s5dbg, statistics

    def pct(v, q):
        v = sorted(v)
        return v[min(len(v) - 1, int(q * len(v)))]

    def dist(v, f='%.3f'):
        return ('min ' + f + ', p10 ' + f + ', median ' + f + ', p90 ' + f + ', max ' + f) % (
            min(v), pct(v, 0.1), statistics.median(v), pct(v, 0.9), max(v))
    bad = 0
    for d in dirs:
        err, drain, lat, ppm, faults = [], [], [], [], []
        for c in sorted(x for x in os.listdir(d) if re.fullmatch(r'cut\d{4}', x)):
            p = os.path.join(d, c)
            if not (os.path.exists(os.path.join(p, 'cut.json')) and os.path.exists(os.path.join(p, 'dbg.idx'))):
                continue
            m = json.load(open(os.path.join(p, 'cut.json')))
            kind = m.get('kind', m.get('edit'))
            data = open(os.path.join(p, 'dbg.bin'), 'rb').read()
            idx = [tuple(map(int, ln.split())) for ln in open(os.path.join(p, 'dbg.idx')) if ln.strip()]
            e = m['cut']
            out, aim = s5dbg.replay(data, idx, e['t0'], PATCH + 1 if kind == 'record' else 1)
            run = s5dbg.split_runs(s5dbg.decode(data)[0])[-1]
            mrx = [r for r in run if r.kind == 'MRX']
            # the edit's own MRX: the first one the Pi can have caused (the replay's rule) and its NV stores
            if out is None:
                faults.append('%s: no anchor' % c)
                continue
            nvs = [r.xtal / s5dbg.XTAL_MS for r in run if r.kind == 'NV']
            true_last = max(x for x in nvs if x <= out['last_anchor_ms'] + 1e-6)
            later = [x for x in nvs if x > out['last_anchor_ms'] + 1e-6]
            if later and later[0] - out['last_anchor_ms'] < 2500 and later[0] - true_last < 2500:
                faults.append('%s: an NV store %.1f ms behind the anchor' % (c, later[0] - true_last))
            bins = {}
            for x, dd in aim.floor:
                k = int(x // 500)
                bins[k] = min(bins.get(k, 1e18), dd)
            pts = sorted((k * 500 + 250, dd) for k, dd in bins.items())
            for _ in range(2):
                n = len(pts)
                mx, my = sum(x for x, _ in pts) / n, sum(y for _, y in pts) / n
                sl = sum((x - mx) * (y - my) for x, y in pts) / sum((x - mx) ** 2 for x, _ in pts)
                a0 = my - sl * mx
                pts = [(x, y) for x, y in pts if y - (a0 + sl * x) < 0.3] or pts
            ppm.append(sl * 1e6)
            truth = a0 + sl * out['anchor_ms']
            err.append(out['offset_ms'] - truth)
            lat.append(out['final_ns'] / 1e6 - (out['anchor_ms'] + out['offset_ms']))
            drain.append(out['anchor_ms'] + truth - e['t2'] / 1e6)
            if out['state'] != 'final' or out['damaged']:
                faults.append('%s: %s, damage %s' % (c, out['state'], out['damaged'][:2]))
        if not err:
            print('s5cut replay: %s: no cut with a capture' % d)
            bad += 1
            continue
        print('s5cut replay: %s: %d cuts' % (d, len(err)))
        print('  the store\'s time on the Pi\'s clock from the last 2 s against the run\'s envelope (ms): ' + dist(err))
        print('  the old op: the drain -> the store (ms): ' + dist(drain, '%.1f'))
        print('  the anchor final behind the store (ms): ' + dist(lat, '%.1f'))
        print('  the Pi\'s clock against the board\'s (ppm): ' + dist(ppm, '%.1f'))
        print('  faults (no anchor, not the last store, short, damage): %s' % (faults or 'none'))
        bad += bool(faults) or max(abs(x) for x in err) > 0.2
    print('s5cut replay: %s' % ('PASS' if not bad else 'FAIL'))
    return 1 if bad else 0


def cut_text(meta):
    e = meta.get('cut') or {}
    if e.get('cut') is False:
        return 'NO CUT (%s: %s)' % (e.get('mode'), e.get('note', ''))
    if e.get('nv_cut_ms') is not None:
        return 'the cut %.3f ms behind the NV store on the board\'s clock (%s)' % (e['nv_cut_ms'], e.get('mode'))
    return 'the cut %.3f ms behind the drain%s' % (e.get('got_ms') or 0.0, ' (%s)' % e['mode'] if e.get('mode') else '')


# ---- the timing against the debug stream ---------------------------------------------------------------------------
def timing(p, meta):
    """what the cut really was, from the capture of the debug stream on the Pi (dbg.bin, dbg.idx: per read the
    stream position after it and the Pi's monotonic ns). The edit's last byte is the run's last MRX record (the board's
    clock: frame 31.25 us, clock 10.2 ns); the Pi time it reached the Pi is the first read that holds the record's
    last byte (late by the adapter's USB path, about 1-2 ms). Returns (text, dict): the edit's byte on the board ->
    the switch's write on the Pi (ms, Pi clock, an upper bound by the USB delay), and the stream's last byte after the
    switch's write (how long the module ran on its own capacitance, plus the USB delay; the BLK records every 32 ms
    keep the stream going when the firmware is idle)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import s5dbg
    fb, fi = os.path.join(p, 'dbg.bin'), os.path.join(p, 'dbg.idx')
    if not (os.path.exists(fb) and os.path.exists(fi)):
        return 'no capture', {}
    data = open(fb, 'rb').read()
    idx = [tuple(map(int, ln.split())) for ln in open(fi) if ln.strip()]
    recs, errs = s5dbg.decode(data)
    runs = s5dbg.split_runs(recs)
    if not runs or not idx:
        return 'no run in the capture (%d bytes)' % len(data), {}
    run = runs[-1]
    out = dict(errors=len(errs), damaged=len(s5dbg.damage(data, recs, errs, run)))

    def pi_time(end):
        for pos, t in idx:
            if pos >= end:
                return t
        return None
    t_cut = meta.get('cut', {}).get('t_cut')
    mrx = [r for r in run if r.kind == 'MRX']
    if mrx and t_cut is not None and meta.get('series') in ('cycle', 'aim', 'calib'):
        m = mrx[-1]
        t = pi_time(m.pos + s5dbg.TYPES[s5dbg.BYNAME['MRX']][1])
        if t is not None:
            out['edit_to_cut_ms'] = (t_cut - t) / 1e6
        out['mrx_xtal'] = m.xtal
    t_last = idx[-1][1] if idx else None
    if t_cut is not None and t_last is not None:
        out['stream_after_cut_ms'] = (t_last - t_cut) / 1e6
    if mrx:
        # the save's clock: the edit's last store into a window (the last NV record behind the edit's last byte);
        # the cut against it: the later of (the Pi's switch write against the byte's arrival on the Pi + the rail's
        # fall: early by the debug adapter's USB delay) and the stream's last record (the module's last word: early
        # by what stood in the port's FIFO), both on the board's crystal behind the MRX record
        m = mrx[-1]
        nv = [r for r in run if r.kind == 'NV' and r.xtal >= m.xtal]
        end_ms = (run[-1].xtal - m.xtal) / 12000.0
        out['end_after_mrx_ms'] = end_ms
        if nv:
            out['nv_after_mrx_ms'] = (nv[-1].xtal - m.xtal) / 12000.0
            out['nv_n'] = len(nv)
            est = end_ms
            if 'edit_to_cut_ms' in out:
                est = max(est, out['edit_to_cut_ms'] + meta.get('rail', MODEL['rail']))
            out['cut_after_nv_ms'] = est - out['nv_after_mrx_ms']
    e = meta.get('cut') or {}
    if e.get('anchor_ms') is not None and e.get('offset_ms') is not None and t_cut is not None:
        # the cut on the board's clock: the Pi's cut against the NV store's time mapped by the lowest arrival (the
        # USB latency's floor --nv-lat added: the store's own instant), plus the rail's fall; checked against the
        # stored capture replayed (s5dbg.replay: the same anchor and offset within 0.05 ms)
        if 'cut_after_nv_ms' in out:
            out['cut_after_nv_old_ms'] = out['cut_after_nv_ms']
        out['cut_after_nv_ms'] = t_cut / 1e6 - (e['anchor_ms'] + e['offset_ms']) + meta.get('rail', MODEL['rail']) + \
            meta.get('nv_lat', 0.0)
        rp, _ = s5dbg.replay(data, idx, e['t0'], PATCH + 1 if meta.get('kind') == 'record' else 1)
        if rp is None or abs(rp['anchor_ms'] - e['anchor_ms']) > 0.05 or \
                abs(rp['offset_ms'] - e['offset_ms']) > 0.05:
            out['replay_differs'] = 'the replay: %s' % (rp and (round(rp['anchor_ms'], 3), round(rp['offset_ms'], 3)))
    txt = ', '.join('%s %s' % (k, ('%.3f' % v) if isinstance(v, float) else v) for k, v in out.items())
    return txt, out


# ---- the windows of the hold-up series -----------------------------------------------------------------------------
def image_of(img, ident, out):
    r = subprocess.run([REF, img, '--image', ident, out], capture_output=True, text=True)
    return open(out, 'rb').read() if r.returncode == 0 and os.path.exists(out) else None


def windows(base, rec, tmp):
    """which window's loaded state differs between two read backs: the tone RAM (--image ffff) and the card the
    recovered store selects (its 'selection'); a window that changed is a window the power-fail save kept"""
    sel = re.search(r'selection (\w+)', load_view(rec)[1])
    sel = sel.group(1) if sel else 'FF'
    ch = {}
    ch['tone'] = image_of(base, 'ffff', os.path.join(tmp, 'b.t')) != image_of(rec, 'ffff', os.path.join(tmp, 'r.t'))
    if sel in ('FF', 'none'):
        ch['card'] = False
    else:
        ch['card'] = image_of(base, sel, os.path.join(tmp, 'b.c')) != image_of(rec, sel, os.path.join(tmp, 'r.c'))
    return ch


def judge_holdup(d):
    steps = sorted(x for x in os.listdir(d) if re.fullmatch(r'hold\d{4}', x))
    rows = collections.OrderedDict()
    bad = []
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        for s in steps:
            p = os.path.join(d, s)
            meta = json.load(open(os.path.join(p, 'cut.json')))
            rec = os.path.join(p, 'recovered.bin')
            eb = meta.get('edits_before', 0)
            if eb and legacy:
                if audit is None:
                    audit = audit_edits(d, [x for x in cuts if x not in unfinished and
                                            os.path.exists(os.path.join(d, x, 'recovered.bin'))])
                cls, step, faults = audit.get(c, ('not audited', '?', ['not audited']))
                txt, tm = timing(p, meta)
                ops[(meta.get('target', '-'), '-', step)] += 1
                table['(audited) ' + cls.split(';')[0]] += 1
                print('  %s: record, %d edit before, the cut %.1f ms behind the NV store, partial readback without '
                      'the cut record\'s new slot: audited: %s' % (c, eb, tm.get('cut_after_nv_ms', -1), cls))
                if faults:
                    bad.append((c, meta, faults))
                continue
            ch = windows(os.path.join(d, meta['base']), rec, tmp)
            kinds, clean, _ = classify(os.path.join(p, 'raw.bin') if os.path.exists(os.path.join(p, 'raw.bin'))
                                       else rec, rec)
            row = rows.setdefault(meta['t_ms'], collections.Counter())
            row['n'] += 1
            row['tone'] += ch['tone']
            row['card'] += ch['card']
            row['both'] += ch['tone'] and ch['card']
            row['clean'] += clean
            got = meta['cut']['got_ms']
            row['late'] += got > meta['t_ms'] + meta['tol_ms']
            if not clean:
                bad.append((s, meta['t_ms'], kinds))
    print('s5cut judge: the hold-up series in %s (%d steps): J2-18 low, the power off T ms later' % (d, len(steps)))
    print('  %8s %4s %12s %12s %12s %10s %8s' % ('T (ms)', 'n', 'tone saved', 'card saved', 'both saved',
                                               'recovered', 'late'))
    for t, r in sorted(rows.items()):
        print('  %8.1f %4d %12d %12d %12d %10d %8d' % (t, r['n'], r['tone'], r['card'], r['both'], r['clean'],
                                                       r['late']))
    for s, t, kinds in bad:
        print('  NOT RECOVERED: %s (T %.1f ms): residue %s' % (s, t, kinds))
    ok = steps and not bad
    print('s5cut judge: %s' % ('PASS' if ok else 'FAIL'))
    return rows, 0 if ok else 1


# ---- the loops ------------------------------------------------------------------------------------------------------
def wait(t):
    time.sleep(t)


def boot(pi, a, low=False, cap=None):
    pi('pf', how='low' if low else 'release')           # J2-18 set BEFORE the power: the filter starts low
    if cap:
        pi('capture_start', name=cap)
    pi('power', on='on')


def off(pi, a):
    """the power off: with --t-low > 0 (the sense input wired) the Pi answers once the sense has read 0 for --t-low ms
    (off_low; --t-off s the bound), else after --t-off s (wait_off)"""
    if getattr(a, 't_low', 0):
        return pi('off_low', ms=a.t_off * 1000, low_ms=a.t_low)
    return pi('wait_off', ms=a.t_off * 1000)


def fetch_capture(pi, name, p):
    pi('capture_stop')
    pi.fetch(name + '.bin', os.path.join(p, 'dbg.bin'))
    pi.fetch(name + '.idx', os.path.join(p, 'dbg.idx'))


def readbacks(pi, a, p, src, raw=True):
    """the raw residue (J2-18 low at power-on: no boot write) and the recovered state (a normal power-on)"""
    if raw:
        boot(pi, a, low=True)
        wait(a.t_settle)
        readback(os.path.join(p, 'raw.bin'), **readback_args(a, pi, src, 'raw'))
        off(pi, a)
    boot(pi, a)
    wait(a.t_boot)                                      # the repair, the load, done
    readback(os.path.join(p, 'recovered.bin'), **readback_args(a, pi, src, 'recovered'))
    off(pi, a)


def readback_args(a, pi, src, kind):
    """readback()'s device arguments: the files of the selftest, or Vivado"""
    sess = getattr(a, 'session', None)
    if src:
        return dict(dry=pi.steps, src=src(kind), session=sess)
    return dict(vivado=a.vivado_path, session=sess)


def start_state(a, pi, src):
    """the state before the first cut: a normal boot (the repair of what an earlier run left), the whole store read"""
    base = os.path.join(a.dir, 'base.bin')
    pi('power', on='off')
    boot(pi, a)
    wait(a.t_boot)
    readback(base, **readback_args(a, pi, src, 'base'))
    off(pi, a)
    return 'base.bin'


SKIP_OK = ('nothing', 'entry complete', 'record complete')   # (exact classes: a byte change of any kind is not 'nothing')


def run_cuts(a, pi, plan, series, src=None):
    """the cuts of one series. plan: per cut (kind, target, ms behind the drain); the edit: a program change other
    than the one the store holds (an entry), or the patch write A / B that differs from the one it holds (a record).
    Per cut: a normal boot with the capture, the edit and the cut (one Pi command), the raw readback (J2-18 low at
    power-on: no boot write), the recovered readback (a normal boot). --partial reads only the slots the save can
    change (predicted_slots), every --full-every-th cut everything (the control: the judge sees a slot outside the
    prediction); --skip-recovered takes the raw state as the recovered one when it is the state before or a complete
    save (nothing for the boot to repair; the next cut's boot shows its screen in the next capture)"""
    os.makedirs(a.dir, exist_ok=True)
    rng = random.Random(a.seed + 7)
    syx = [open(f, 'rb').read() for f in (a.syx_a, a.syx_b)] if a.syx_a and a.syx_b else None
    before = start_state(a, pi, src)
    held_prog, held_rec = None, None
    last_sent, last_step = None, None
    import tempfile
    for i, (kind, target, ms) in enumerate(plan):
        name = 'cut%04d' % i
        p = os.path.join(a.dir, name)
        os.makedirs(p, exist_ok=True)
        bpath = os.path.join(a.dir, before)
        eb = getattr(a, 'edits_before_cut', 0) if kind == 'record' else 0
        first = not eb
        nvmode = getattr(a, 'aim_on', 'drain') == 'nv' and series in ('aim', 'calib')
        reer = kind == 'record' and reerase_expected(a, bpath)
        if isinstance(ms, tuple):                       # aimed: the time from the state (aim_time)
            u = ms[1]
            if not first and target in ('spre', 'serase'):
                target = 'pages'                        # no suspect erase in a later record
            if reer and getattr(a, 'aim_reerase', True) and not target.startswith('control'):
                target = 'repre' if u < 0.3 else 'reerase'      # a half-written slot: the erase before reuse
                u = u / 0.3 if u < 0.3 else (u - 0.3) / 0.7
            ms = aim_time(kind, target, u, model_of(a), -a.nv_lat if nvmode else nv_ms_of(a, kind), a.jitter,
                          cmp_frac_of(a.dest), reer, first)
        elif nvmode:                                    # calib in nv mode: the step is ms behind the NV store
            ms = round(ms - MODEL['rail'] - a.nv_lat, 3)
        if kind == 'record':
            if syx is None:
                raise SystemExit('s5cut: a record edit needs --syx-a and --syx-b (s5cut.py syx-ab)')
            which = 1 if held_rec == 0 else 0
            if getattr(a, 'alternate_after_pages', False) and last_step == 'pages' and last_sent is not None:
                which = 1 - last_sent                   # the other patch meets the leftover bits
            pre_edits = []
            for _ in range(eb):                         # --edits-before-cut: complete records first, alternating
                pre_edits.append(syx[which])
                which = 1 - which
            data = syx[which]
            last_sent = which
        else:
            which = rng.choice([n for n in range(64) if n != held_prog])
            data = bytes([0xC0 | a.channel, which])
        pred = touched_slots(bpath, eb) if a.partial else None
        full = pred is None or (a.full_every and i % a.full_every == a.full_every - 1)
        ranges = None if full else [slot_range(n) for n in pred]
        if ranges and getattr(a, 'header_scan', False):
            ranges += [(STORE + n * SLOT, 256) for n in range(NSLOTS) if n not in pred]   # every other header
        boot(pi, a, cap=name)
        wait(a.t_boot)
        for d0 in (pre_edits if kind == 'record' else []):
            pi('midi', hex=d0.hex())                    # a record that completes: T_QUIET + the save + the old erase
            wait(a.t_edit_gap)
        if nvmode:
            # the cut on the board's clock (s5cutpi.py edit_cut_nv): ms behind the edit's last NV store; at least
            # n_min stores behind its first MIDI byte (a patch write: the program change's 7F10 and the 448 patch
            # bytes; a program change: 1); the drain-timed equivalent as the fall-back
            e = pi('edit_cut_nv', hex=data.hex(), ms=ms, n_min=PATCH + 1 if kind == 'record' else 1,
                   fallback_ms=round(ms + a.nv_lat + nv_ms_of(a, kind), 3))
            e.setdefault('got_ms', None)
        else:
            e = pi('edit_cut', hex=data.hex(), ms=ms)
        w = off(pi, a)
        fetch_capture(pi, name, p)
        raw, rec = os.path.join(p, 'raw.bin'), os.path.join(p, 'recovered.bin')
        boot(pi, a, low=True)
        wait(a.t_settle)
        readback(raw, ranges=ranges, base=bpath, **readback_args(a, pi, src, 'raw'))
        off(pi, a)
        if first:
            cls, last_step = outcome(bpath, raw)
        else:
            cls, last_step = outcome(mid_state(bpath, raw, os.path.join(p, 'mid.bin')), raw, False)
        skipped = a.skip_recovered and not full and cls in SKIP_OK
        if skipped:
            os.link(raw, rec)
        else:
            boot(pi, a)
            wait(a.t_boot)
            readback(rec, ranges=ranges, base=bpath, **readback_args(a, pi, src, 'recovered'))
            off(pi, a)
        with tempfile.TemporaryDirectory() as tmp:
            ok, ctext = content_check(bpath, rec, stream_run(p), tmp, eb)
        if kind == 'record' and eb and ctext.startswith('old'):
            held_rec = 1 - which                        # the earlier edit's record holds
        if kind == 'record':
            # from the bytes when they tell (a partial readback can miss the newest record: then the screen of the
            # next boot is the only witness; aim-record2 sent a first edit equal to the store's patch six times
            # while this followed the content check's verdict "no tone RAM image")
            h = held_patch(rec, [syx_patch(x) for x in syx], a.dest)
            if h is not None:
                held_rec = h
        if ctext.startswith('new'):
            if kind == 'record':
                held_rec = which
            else:
                held_prog = which
        json.dump(dict(series=series, kind=kind, edit=kind, target=target, data=data[:8].hex(), want_ms=ms, cut=e,
                       fall=w, seed=a.seed, i=i, before=before, full=full, skipped=skipped,
                       slots=pred if not full else None, raw_class=cls, recovered=ctext, rail=MODEL['rail'],
                       cmp_frac=cmp_frac_of(a.dest) if kind == 'record' else 1.0, reerase=reer, edits_before=eb,
                       reuse=getattr(a, 'reuse', 'either'), aim_on='nv' if nvmode else 'drain',
                       nv_lat=getattr(a, 'nv_lat', 0.0)),
                  open(os.path.join(p, 'cut.json'), 'w'))
        print('s5cut: %s %s %s at %.3f ms: %s; recovered %s%s' % (name, kind, target, ms, cls, ctext,
                                                                 ' (raw taken)' if skipped else ''))
        before = os.path.join(name, 'recovered.bin')
    return 0


def cycle(a, pi, src=None):
    """the random campaign (the first design): per cut an entry or (with --syx-a / -b, share --p-record) a record,
    the cut uniform within --t-window behind the edit's drain. Almost never inside a write: nothing is written
    before T_QUIET (2 s) and a write is 0.2 ms (an entry) or about 230 ms (a record) wide (MODEL)"""
    rng = random.Random(a.seed)
    plan = []
    for i in range(a.n):
        kind = 'record' if a.syx_a and rng.random() < a.p_record else 'entry'
        plan.append((kind, 'uniform', round(rng.uniform(0, a.t_window * 1000), 3)))
    return run_cuts(a, pi, plan, 'cycle', src)


def model_of(a):
    m = dict(MODEL_MAX if getattr(a, 'max_times', False) else MODEL)
    m['flow'] = 'save' if getattr(a, 'reuse', None) in ('save', 'either', 'boot') else 'sig'
    for k in MODEL:
        v = getattr(a, 'm_' + k, None)
        if v is not None:
            m[k] = v
    return m


def nv_ms_of(a, kind):
    return a.nv_entry if kind == 'entry' else a.nv_record


def aim(a, pi, src=None):
    """aimed cuts: --n cuts at the save's flash steps of --kind (aim_plan), the model's times from the options"""
    if a.weights:
        wanted = parse_weights(a.weights)
    else:
        wanted = a.ops.split(',') if a.ops else (entry_ops(model_of(a)) if a.kind == 'entry' else
                                                 default_ops(model_of(a)))
    plan = aim_targets(a.n, random.Random(a.seed), a.p_control, wanted)
    return run_cuts(a, pi, [(a.kind, t, ('u', u)) for t, u in plan], 'aim', src)


def parse_steps(text):
    """--steps: comma-separated items, each a time in s or a range FROM:TO:STEP (both ends included)"""
    out = []
    for it in text.split(','):
        it = it.strip()
        if not it:
            continue
        if ':' in it:
            f, t, st = (float(x) for x in it.split(':'))
            n = int(round((t - f) / st)) + 1
            out += [f + k * st for k in range(n)]
        else:
            out.append(float(it))
    return out


def calib_plan(a):
    if getattr(a, 'steps', None):
        ts = parse_steps(a.steps)
    else:
        n = int(round((a.t_to - a.t_from) / a.step)) + 1
        ts = [a.t_from + k * a.step for k in range(n)]
    return [(a.kind, 'step', round(t * 1000, 3)) for t in ts for _ in range(a.repeat)]


def calib(a, pi, src=None):
    """the calibration series: the cut stepped from --from to --to s behind the drain in --step s, --repeat cuts a
    step; the judge's per-step table (s5cut.py judge DIR) shows nothing / the residue's kind / complete"""
    return run_cuts(a, pi, calib_plan(a), 'calib', src)


def print_calib(d):
    rows = calib_table(d)
    if not rows:
        return
    print('s5cut judge: the calibration series, per step (ms behind the drain): the raw outcome; the last NV store '
          'behind the edit\'s last byte; the cut behind that store')
    for ms, lst in rows.items():
        for cls, nv, cut in lst:
            print('  %9.3f  %-50s %8s %10s' % (ms, cls, '%.3f' % nv if nv is not None else '-',
                                              '%.3f' % cut if cut is not None else '-'))


def calib_table(d):
    """per step of a calibration directory: the raw outcome and the cut against the last NV store"""
    rows = collections.OrderedDict()
    for c in sorted(x for x in os.listdir(d) if re.fullmatch(r'cut\d{4}', x)):
        p = os.path.join(d, c)
        if not os.path.exists(os.path.join(p, 'cut.json')):
            continue
        meta = json.load(open(os.path.join(p, 'cut.json')))
        if meta.get('series') != 'calib':
            return None
        _, tm = timing(p, meta)
        rows.setdefault(meta['want_ms'], []).append((meta['raw_class'], tm.get('nv_after_mrx_ms'),
                                                     tm.get('cut_after_nv_ms')))
    return rows


def holdup(a, pi, src=None):
    """the hold-up series: the Pi as a scripted supervisor. Per step a normal boot, an edit that changes the stored
    state (two edits A / B: the one that differs from the state the store holds now), --t-pending s (under T_QUIET:
    the change is pending, only the power-fail save can keep it), J2-18 low and the power off T ms later; both read
    backs; the windows that changed against the step before tell what the save kept"""
    os.makedirs(a.dir, exist_ok=True)
    rng = random.Random(a.seed)
    times = [float(x) for x in a.t_ms.split(',')]
    plan = [t for t in times for _ in range(a.repeat)]
    rng.shuffle(plan)                                   # no drift of the board or the rail tied to T
    edits = [open(f, 'rb').read() if f else bytes([0xC0 | a.channel, n])
             for f, n in ((a.edit_a, a.prog_a), (a.edit_b, a.prog_b))]
    pi('power', on='off')
    boot(pi, a)
    wait(a.t_boot)
    readback(os.path.join(a.dir, 'base.bin'), **readback_args(a, pi, src, 'base'))
    off(pi, a)
    base, held = 'base.bin', None                       # held: the edit the store holds (None: neither)
    import tempfile
    for k, t in enumerate(plan):
        name = 'hold%04d' % k
        p = os.path.join(a.dir, name)
        os.makedirs(p, exist_ok=True)
        which = 1 if held == 0 else 0
        boot(pi, a, cap=name)
        wait(a.t_boot)
        pi('midi', hex=edits[which].hex())
        wait(a.t_pending)
        c = pi('pf_cut', ms=t)
        w = off(pi, a)
        fetch_capture(pi, name, p)
        readbacks(pi, a, p, src, raw=a.raw)
        with tempfile.TemporaryDirectory() as tmp:
            ch = windows(os.path.join(a.dir, base), os.path.join(p, 'recovered.bin'), tmp)
        if ch['tone'] or ch['card']:
            held = which
        json.dump(dict(series='holdup', t_ms=t, tol_ms=a.tol_ms, edit=which, cut=c, fall=w, base=base,
                       changed=ch, seed=a.seed, k=k), open(os.path.join(p, 'cut.json'), 'w'))
        base = os.path.join(name, 'recovered.bin')
    return 0


# ---- the record edit: two patch writes A / B -----------------------------------------------------------------------
def patch_write(data, dest, dev):
    """the D-550's patch write over MIDI (docs/firmware.md, the DT1 table; findings B11 / D10): a program change to
    the destination (patch_select_dest: write_dest = the patch selected), the patch into the temporary area 00-00-00
    (DT1, 448 bytes in four messages of 128 / 128 / 128 / 64), then PATCH MEMORY WRITE (DT1 to 00-20-00, the data
    00H 00H; the store happens when the checksum behind them arrives, not at F7H): 448 stores into the tone RAM window
    at TONE_PATCH0 + 448 * dest"""
    sys.path.insert(0, os.path.join(R, 'model', 'tools'))
    import d50syx
    out = bytes([0xC0 | dev, dest])
    for o in range(0, PATCH, 128):
        out += d50syx.dt1(dev, o, data[o:o + 128])
    return out + d50syx.dt1(dev, 0x1000, [0, 0])           # 00-20-00: 7-bit address 0x1000


def syx_patch(data):
    """the 448 patch bytes of a patch write (patch_write: four DT1 messages into the temporary area, then PATCH
    MEMORY WRITE): the data of the DT1 messages in order, the last one (two bytes to 00-20-00) left out"""
    out, i = b'', 0
    while True:
        i = data.find(0xF0, i)
        if i < 0:
            break
        j = data.find(0xF7, i)
        out += data[i + 8:j - 1]
        i = j
    return out[:PATCH]


def held_patch(image, patches, dest=63):
    """which of the patches the newest tone record of an image holds at patch dest (None: neither, or no record):
    the campaign's A / B choice from the bytes, not from the content check's verdict"""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        t = tone_image(image, tmp)
    if t is None:
        return None
    w0 = TONE_PATCH0 + dest * PATCH
    return next((k for k, pt in enumerate(patches) if t[w0:w0 + PATCH] == pt), None)


def syx_ab(a):
    """two alternating patch writes from a bank file (default: the factory bank's SysEx file, outside the public tree)"""
    sys.path.insert(0, os.path.join(R, 'model', 'tools'))
    import d50syx
    mem = d50syx.bulk_memory(a.bank)
    pa = [mem.get(a.a * PATCH + i, 0) for i in range(PATCH)]
    pb = [mem.get(a.b * PATCH + i, 0) for i in range(PATCH)]
    diff = [i for i in range(PATCH) if pa[i] != pb[i]]
    if len(diff) <= 5:
        raise SystemExit('s5cut: patches %d and %d differ in %d bytes: an entry, not a record' % (a.a, a.b, len(diff)))
    fa, fb = a.out + '-a.syx', a.out + '-b.syx'
    for f, d in ((fa, pa), (fb, pb)):
        open(f, 'wb').write(patch_write(d, a.dest, a.channel))
    n = len(open(fa, 'rb').read())
    w0 = TONE_PATCH0 + a.dest * PATCH
    print('s5cut syx-ab: %s / %s: %d bytes each (a program change, four DT1 of the temporary area, PATCH MEMORY '
          'WRITE), %.0f ms on the MIDI line; the patch I-%d%d at window offset %04X-%04X; A and B differ in %d of '
          '448 bytes (a record: more than 5), the first at %04X' % (
              fa, fb, n, n * 0.32, a.dest // 8 + 1, a.dest % 8 + 1, w0, w0 + PATCH - 1, len(diff), w0 + diff[0]))
    return 0


def model_report(a):
    """the timing model's table (both offsets: behind the last NV store and behind the drain, the step axis of calib
    and the cuts) and, for --n cuts with --weights / --ops, the expected hits per step (MODEL)"""
    m = model_of(a)
    for kind, first in ((('entry', True), ('record', True)) if m.get('flow') == 'sig' else
                        (('entry', True), ('record', True), ('record', False))):
        cf = cmp_frac_of(a.dest) if kind == 'record' else 1.0
        nv = nv_ms_of(a, kind)
        print('s5cut model: %s save%s, t = 0 the last NV store, %.1f ms behind the drain of the edit (--nv-%s)' % (
            kind, '' if kind == 'entry' else (' (the clean-erase signature: every record alike)' if m.get('flow') ==
                                                'sig' else ' (the first record behind the power-on: the suspect erase)'
                                                if first else ' (a later record, --edits-before-cut 1: the slot read)'),
            nv, kind))
        print('  %-10s %9s .. %9s ms   %9s .. %9s ms behind the drain' % ('step', 'from', 'to', 'from', 'to'))
        for name, t0, t1, w in save_ops(kind, m, cf, False, first):
            print('  %-10s %9.2f .. %9.2f ms   %9.2f .. %9.2f      %8.2f ms  %s' % (
                name, t0, t1, t0 + nv - m['rail'], t1 + nv - m['rail'], t1 - t0, 'WRITES' if w else 'reads'))
    if getattr(a, 'n', None):
        kind = getattr(a, 'kind', None) or 'record'
        first = not getattr(a, 'edits_before_cut', 0)
        wanted = parse_weights(a.weights) if getattr(a, 'weights', None) else (
            a.ops.split(',') if getattr(a, 'ops', None) else
            (entry_ops(m) if kind == 'entry' else default_ops(m)))
        cf = cmp_frac_of(a.dest) if kind == 'record' else 1.0
        rows, tot = hit_share(kind, m, a.jitter, a.p_control, wanted, cf, first)
        per = collections.OrderedDict()
        for name, wid, share in rows:
            per.setdefault(name, [0, wid, share])[0] += 1
        n_main = a.n * (1 - a.p_control)
        print('s5cut model: %d %s cuts (+-%.1f ms jitter, %.0f %% controls), per step: aimed cuts, the step\'s aimed '
              'width, the share inside it, the expected hits' % (a.n, kind, a.jitter, 100 * a.p_control))
        for name, (k, wid, share) in per.items():
            na = n_main * k / len(wanted)
            print('  %-10s %6.1f cuts  %7.2f ms  %4.0f %%  %6.1f hits' % (name, na, wid, 100 * share, na * share))
        print('  controls   %6.1f cuts; inside a write step in all: %.0f of %d' % (a.n * a.p_control, a.n * tot, a.n))
    return 0


def plant_record(img, old, new, seq_add=100, flip=0x100):
    """a valid record of the tone RAM in slot new: slot old's header and data, one data byte changed, a newer number
    (the CRCs as the CRC unit makes them: CRC-32 as zlib)"""
    import struct, zlib
    so, sn = STORE + old * SLOT, STORE + new * SLOT
    h = bytearray(img[so:so + 48])
    data = bytearray(img[so + 0x8000:so + 0x10000])
    data[flip] ^= 0x55
    struct.pack_into('<I', h, 0x0C, struct.unpack_from('<I', h, 0x0C)[0] + seq_add)
    struct.pack_into('<I', h, 0x14, zlib.crc32(data))
    struct.pack_into('<I', h, 0x2C, zlib.crc32(bytes(h[:0x2C])))
    img[sn:sn + 48] = h
    img[sn + 0x8000:sn + 0x10000] = data


def plant_entry(img, slot, k, off, val):
    """a valid delta entry (type 1, one byte) at place k of slot's log"""
    import struct, zlib
    e = bytearray(32)
    e[0:5] = bytes([1, 1, off & 0xFF, off >> 8, val])
    struct.pack_into('<I', e, 0x1C, zlib.crc32(bytes(e[:0x1C])))
    a = STORE + slot * SLOT + 0x100 + 32 * k
    img[a:a + 32] = e


class FakeNV:
    def __init__(self, a, data):
        self.kind, self.card, self.a, self.data = 'NV', 0, a, data


TESTDATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'testdata', 'cal-record')


class Rec5:
    def __init__(self, d):
        self.__dict__.update(d)


def selftest_real(td):
    """plants from the board's record calibration (cal-record; testdata/cal-record: the slot store of
    base.bin and slots 64 / 65 of five readbacks, the rest of each store is base's, checked when extracted; the NV and
    MRX records of cut0053's stream)"""
    import gzip, json as js, struct, zlib
    ok = True

    def say(good, txt):
        print('s5cut selftest: %s: %s' % (txt, 'right' if good else 'WRONG'))
        return good
    base = gzip.decompress(open(os.path.join(TESTDATA, 'base.store.gz'), 'rb').read())

    def img(name, s6465=None):
        st = bytearray(base)
        if s6465 is not None:
            st[64 * SLOT:66 * SLOT] = s6465
        path = os.path.join(td, name + '.bin')
        open(path, 'wb').write(b'\xff' * STORE + bytes(st))
        return path

    def real(name):
        return img(name, gzip.decompress(open(os.path.join(TESTDATA, name + '.s6465.gz'), 'rb').read()))
    c34, c35 = real('cut0034-recovered'), real('cut0035-raw')
    cls, st = outcome(c34, c35)
    ok &= say(st == 'pages' and '13 data pages, 4 before' in cls, 'cut0035 against cut0034: %r (fcpu-ref\'s words '
              'are the same in both: the judge said "nothing")' % cls)
    c52, c53r, c53 = real('cut0052-recovered'), real('cut0053-raw'), real('cut0053-recovered')
    cls, st = outcome(c52, c53r)
    ok &= say(st == 'preprogram' and 'UNPREDICTED' not in cls, 'cut0053 against cut0052: %r (the new record in slot '
              '65, which held bits under a blank header: it was "UNPREDICTED: slots [65]")' % cls)
    c36, c37 = real('cut0036-recovered'), real('cut0037-raw')
    cls, stp = outcome(c36, c37)
    ok &= say(stp == 'pages' and 'marginal' in cls, 'cut0037 against cut0036 (page 9100 read with bits back to 1, '
              'no erase): %r (was taken for an erase)' % cls[:80])
    # the rule [D]: no page program onto bits left under a blank header
    m, cf = MODEL, cmp_frac_of(63)
    f_new = rule_check(c34, c35, c35, 2050.0, m, cf, 'new', 'either')
    f_old = rule_check(c34, c35, c35, 2050.0, m, cf, 'old', 'either')
    ok &= say(f_new and not f_old, 'cut0035 against cut0034 under the new rule: FAIL (%s); under --rule old: pass' %
              (f_new[0][:70] if f_new else '-'))
    f_boot = rule_check(c34, c34, c34, None, m, cf, 'new', 'boot')
    f_eith = rule_check(c34, c34, c34, None, m, cf, 'new', 'either')
    ok &= say(any('boot left' in x for x in f_boot) and not f_eith, 'a recovered store with the half-written slot '
              '65: FAIL with --reuse boot, accepted with either / save (the save erases it)')
    st = bytearray(open(c34, 'rb').read())
    a65 = STORE + 65 * SLOT
    st[a65:a65 + 0xC00] = bytes(0xC00)                  # the erase before reuse cut while pre-programming
    pre = os.path.join(td, 'reerase-pre.bin')
    open(pre, 'wb').write(st)
    f_pre = rule_check(c34, pre, pre, 2035.0, m, cf, 'new', 'either')
    cls, stp = outcome(c34, pre)
    ok &= say(not f_pre, 'the half-written slot pre-programmed to 00H from its start (the erase before reuse, '
              'cut): accepted by the rule (%s)' % cls[:60])
    st = bytearray(open(c35, 'rb').read())
    late = os.path.join(td, 'reerase-late.bin')
    f_late = rule_check(c34, c35, c35, 2240.0, m, cf, 'new', 'save')
    f_mid = rule_check(c34, c35, c35, 2077.0, m, cf, 'new', 'save')
    ok &= say(not f_late and bool(f_mid), 'the same 13 pages at 2240 ms (possible behind an erase before reuse): accepted '
              'with --reuse save; at 2077 ms (at most 1 page after the suspect erase\'s pre-programming + the CRC): FAIL')
    run = [Rec5(d) for d in js.loads(gzip.decompress(open(os.path.join(TESTDATA, 'cut0053-nv-mrx.json.gz'),
                                                        'rb').read()))]
    v, txt = content_check(c52, c53, run, td)
    ok &= say(v is True and txt.startswith('new (450 stores'), 'cut0053 recovered: %s (was "new (423 of 450 '
              'stores)")' % txt)
    # a planted mix: the recovered record's data with 20 bytes of the patch put back to the old values, the CRCs
    # made right, so the store loads and only the content check can see it
    b52 = image_of(c52, 'ffff', os.path.join(td, 'm52'))
    s = bytearray(open(c53, 'rb').read())
    a = STORE + 65 * SLOT
    data = bytearray(s[a + 0x8000:a + 0x10000])
    nvs = [x.a for x in run if x.kind == 'NV' and x.a != 0x7F10]
    changed = [x for x in nvs if data[x] != b52[x]][:20]
    for x in changed:
        data[x] = b52[x]
    h = bytearray(s[a:a + 48])
    struct.pack_into('<I', h, 0x14, zlib.crc32(bytes(data)))
    struct.pack_into('<I', h, 0x2C, zlib.crc32(bytes(h[:0x2C])))
    s[a:a + 48] = h
    s[a + 0x8000:a + 0x10000] = data
    mix = os.path.join(td, 'mix.bin')
    open(mix, 'wb').write(s)
    v, txt = content_check(c52, mix, run, td)
    ok &= say(v is False and ('%04X' % changed[0]) in txt, 'a planted mix (20 patch bytes old, the record valid): %s'
              % txt[:90])
    return ok


def selftest_recal(td):
    """plants from the board's recalibration with the program before the clean-erase signature (recal-record;
    testdata/recal-record: the slot store of base.bin and slots 72 / 73 of the raw readbacks of cut0002 / cut0003, the
    rest of each store is base's, checked when extracted): the first record behind the power-on erases its suspect
    slot 73 (blank) before its first page; cut there, the part's pre-programming shows as 00H from the slot's start,
    which fcpu-ref reads as a garbage header (the judge said "record: header cut")"""
    import gzip
    ok = True

    def say(good, txt):
        print('s5cut selftest: %s: %s' % (txt, 'right' if good else 'WRONG'))
        return good
    td2 = os.path.join(os.path.dirname(TESTDATA), 'recal-record')
    base = gzip.decompress(open(os.path.join(td2, 'base.store.gz'), 'rb').read())

    def img(name, s7273=None):
        st = bytearray(base)
        if s7273 is not None:
            st[72 * SLOT:74 * SLOT] = s7273
        path = os.path.join(td, 'recal-' + name + '.bin')
        open(path, 'wb').write(b'\xff' * STORE + bytes(st))
        return path
    b = img('base')
    ok &= say(predicted_slots(b) == [72, 73], 'recal-record\'s base: the tone RAM in slot 72, the suspect / new slot 73')
    for c, z, t in (('cut0002', 0x5E00, 2035.3), ('cut0003', 0xF000, 2064.3)):
        r = img(c, gzip.decompress(open(os.path.join(td2, c + '-raw.s7273.gz'), 'rb').read()))
        cls, st = outcome(b, r)
        ok &= say(st == 'spre' and cls.startswith('record: suspect erase cut while pre-programming (00H up to %04X)'
                                                  % z), '%s (%.1f ms behind the NV store) against base: %r' % (c, t, cls))
        cls2, st2 = outcome(b, r, first=False)
        ok &= say(st2 == 'repre' or 'header cut' in cls2, '%s judged as a later record (no suspect erase): %r (a blank '
                  'slot is not erased there: 00H from its start would be a fault)' % (c, cls2[:60]))
        ok &= say(not rule_check(b, r, b, t, MODEL, cmp_frac_of(63), 'new', 'save'), '%s: no rule failure' % c)
    return ok


def selftest_aim(td):
    """plants from the aimed campaigns of 2026-12-11 evening (testdata/aim-record1: the card slots of base.bin and
    the ring 64-79 of three cuts' before / raw; the audit of aim-record2's kind of run with fake streams)"""
    import gzip
    ok = True

    def say(good, txt):
        print('s5cut selftest: %s: %s' % (txt, 'right' if good else 'WRONG'))
        return good
    t3 = os.path.join(os.path.dirname(TESTDATA), 'aim-record1')
    cards = gzip.decompress(open(os.path.join(t3, 'base.store.gz'), 'rb').read())

    def img(name):
        path = os.path.join(td, 'aim1-' + name + '.bin')
        ring = gzip.decompress(open(os.path.join(t3, name + '.ring.gz'), 'rb').read())
        open(path, 'wb').write(b'\xff' * STORE + cards + ring)
        return path
    for c, want, step, was in (
            ('cut0039', 'a residue reads differently (slot 70: 1 bits back to 1', 'pages', 'UNPREDICTED: slots [70]'),
            ('cut0103', 'record: erase cut at the start of its pre-programming', 'preprogram',
             'erase cut (the old slot: a foreign header)'),
            ('cut0005', 'record: pages cut (62 data pages, the 100 before erased first)', 'pages',
             'the suspect erase cut (bits back to 1)')):
        cls, st = outcome(img(c + '-before'), img(c + '-raw'))
        ok &= say(want in cls and st == step and 'UNPREDICTED' not in cls, 'aim-record1 %s: %r, step %s (was "%s")' % (
            c, cls[:110], st, was))
    # the audit of an --edits-before-cut run read back without the cut record's slot: fake streams and screens
    fmt = os.path.join(td, 'aud-fmt.bin')
    b0 = bytearray(b'\xff' * FLASH)
    pa, pb = bytes((i * 7 + 1) % 64 for i in range(PATCH)), bytes((i * 5 + 2) % 64 for i in range(PATCH))
    pa = pa[:384] + bytes([6, 1]) + pa[386:]
    pb = pb[:384] + bytes([13, 1]) + pb[386:]
    w0 = TONE_PATCH0 + 63 * PATCH
    import struct, zlib

    def record(img_, slot, num, pt):
        data = bytearray(b'\x5a' * 0x8000)
        data[w0:w0 + PATCH] = pt
        h = bytearray(48)
        h[0:8] = b'D550SLOT'
        h[8], h[9], h[0xA], h[0xB] = 1, 0, 0xFF, 0xFF
        struct.pack_into('<I', h, 0x0C, num)
        struct.pack_into('<I', h, 0x10, 0x8000)
        struct.pack_into('<I', h, 0x14, zlib.crc32(bytes(data)))
        h[0x28] = 0xFF
        struct.pack_into('<I', h, 0x2C, zlib.crc32(bytes(h[:0x2C])))
        a0 = STORE + slot * SLOT
        img_[a0:a0 + SLOT] = b'\xff' * SLOT
        img_[a0:a0 + 48] = h
        img_[a0 + 0x8000:a0 + SLOT] = data
    record(b0, 64, 10, pb)
    open(fmt, 'wb').write(b0)
    if slots_ok_for_audit(b0, td) is False:
        return say(False, 'the audit plant\'s store does not load in fcpu-ref')
    ok &= say(touched_slots(fmt, 1) == [64, 65, 66] and touched_slots(fmt, 0) == [64, 65], '--partial with '
              '--edits-before-cut 1 reads the cut record\'s slot too: %s (aim-record2 read only %s)' % (
                  touched_slots(fmt, 1), touched_slots(fmt, 0)))
    d = os.path.join(td, 'aud')
    names = {0: 'I-88 ' + patch_name(pa), 1: 'I-88 ' + patch_name(pb)}

    def mk(case):
        import shutil
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        open(os.path.join(d, 'base.bin'), 'wb').write(b0)
        runs = {}
        # cut0000: boot B, edits A then B; the second completes (records 11 = A, 12 = B), partial read of 64 / 65
        # cut0001: full read: 66 = 12 (B) must be newest; the plant 'lost' leaves it at 11
        st = bytearray(b0)
        record(st, 65, 11, pa)
        st[STORE + 64 * SLOT:STORE + 65 * SLOT] = b'\xff' * SLOT
        if case == 'mix':
            st[STORE + 65 * SLOT + 0x8000 + w0 + 5] ^= 1
            record(st, 65, 11, bytes(st[STORE + 65 * SLOT + 0x8000 + w0:STORE + 65 * SLOT + 0x8000 + w0 + PATCH]))
        st2 = bytearray(st)
        record(st2, 66, 12, pb)
        st2[STORE + 65 * SLOT:STORE + 66 * SLOT] = b'\xff' * SLOT
        full = bytearray(st2)                           # cut0001: its first edit A as 13 in 67, its second cut
        record(full, 67, 13, pa)
        full[STORE + 66 * SLOT:STORE + 67 * SLOT] = b'\xff' * SLOT
        if case == 'lost':                              # cut0000's second record (12) lost: cut0001's first is 12
            full = bytearray(st)
            record(full, 66, 12, pa)
            full[STORE + 65 * SLOT:STORE + 66 * SLOT] = b'\xff' * SLOT
        for c, image, meta, scr in (('cut0000', st, dict(full=False, slots=[64, 65]), names[1]),
                                    ('cut0001', full, dict(full=True, slots=None),
                                     names[1] if case != 'lost' else names[0])):
            p = os.path.join(d, c)
            os.makedirs(p)
            for f in ('raw.bin', 'recovered.bin'):
                open(os.path.join(p, f), 'wb').write(image)
            json.dump(dict(meta, edits_before=1, kind='record', edit='record', target='pages', want_ms=2200.0,
                           cut=dict(got_ms=2200.0), before='base.bin', skipped=False), open(os.path.join(p, 'cut.json'), 'w'))
            ev = [Rec5(dict(kind='LCD', rs=0, data=1, xtal=0))]
            for ch in scr.ljust(16).encode():
                ev.append(Rec5(dict(kind='LCD', rs=1, data=ch, xtal=1)))
            for k, pt in enumerate((pa, pb)):
                t = 1000000 + k * 50000000
                ev.append(Rec5(dict(kind='MRX', xtal=t)))
                ev += [Rec5(dict(kind='NV', card=0, a=w0 + i, data=pt[i], xtal=t + 10 + i)) for i in range(PATCH)]
            runs[c] = ev
        return runs
    global stream_run
    keep = stream_run
    try:
        for case, want in (('good', None), ('lost', 'a record lost'), ('mix', 'a MIX')):
            runs = mk(case)
            # each cut's boot shows the patch the cut before left: cut0000 boots with B, cut0001 with what cut0000 left
            boot = {'cut0000': names[1], 'cut0001': names[1]}
            stream_run = lambda p, runs=runs, boot=boot: [r for r in fake_boot(boot[os.path.basename(p)])] + \
                [r for r in runs[os.path.basename(p)] if r.kind != 'LCD']
            res = audit_edits(d, ['cut0000', 'cut0001'])
            faults = [f for c in res for f in res[c][2]]
            if case == 'good':
                ok &= say(not faults and 'complete' in res['cut0000'][0], 'the audit of an edits-before-cut run '
                          'without the cut record\'s slot: %s; no fault' % res['cut0000'][0][:70])
            else:
                ok &= say(any(want in f for f in faults), 'the audit\'s plant %s: %s' % (
                    case, faults[0][:90] if faults else 'no fault'))
    finally:
        stream_run = keep
    return ok


def old_store(fmt, out):
    """the store as the program before the clean-erase signature left it (the series of the campaign of 2026-12-11): every record with FFH
    at +0030 (never programmed), every free slot blank (FFH). The selftest's fixtures of that flow start here: the
    formatted store the current program makes is signed (65 valid, 15 clean)"""
    img = bytearray(open(fmt, 'rb').read())
    w = slots(fmt)[0]
    for n in range(NSLOTS):
        a0 = STORE + n * SLOT
        if w[n][0] == 'valid':
            img[a0 + SIG_OFF:a0 + SIG_OFF + 16] = b'\xff' * 16
        elif w[n][0] in ('clean', 'blank'):
            img[a0:a0 + SLOT] = b'\xff' * SLOT
    open(out, 'wb').write(img)
    return out


def selftest_clean(td, fmt):
    """the recovered store under the signature (classify's clean test, seen missing on the board 2026-12-13): a sound
    signed store is clean; a slot blank without its signature, an opened slot, opened with bits, clean over a bit,
    garbage, a record not counted are not, each alone"""
    ok = True

    def say(good, txt):
        print('s5cut selftest: %s: %s' % (txt, 'right' if good else 'WRONG'))
        return good
    w = slots(fmt)[0]
    kinds = collections.Counter(k for k, _ in w.values())
    _, clean, _ = classify(fmt, fmt)
    _, clean_t, _ = classify(fmt, fmt, True)
    ok &= say(is_sig(fmt) and kinds['valid'] == 65 and kinds['clean'] == 15 and clean and clean_t,
              'the formatted store of the current program (%s) judged clean under the signature' % dict(kinds))
    b = open(fmt, 'rb').read()
    S = lambda n: STORE + n * SLOT
    free = [n for n in range(NSLOTS) if w[n][0] == 'clean']
    f0 = free[0]

    def opened(i):
        i[S(f0) + SIG_OFF:S(f0) + SIG_OFF + 16] = bytes(16)

    def opened_bits(i):
        opened(i)
        i[S(f0) + 0x8000:S(f0) + 0x8100] = bytes(256)

    def blank(i):
        i[S(f0):S(f0) + SLOT] = b'\xff' * SLOT

    def clean_bits(i):
        i[S(f0) + 0x9000] = 0xFE

    def garbage(i):
        opened(i)
        i[S(f0):S(f0) + 8] = b'D550SLOT'

    def not_counted(i):
        t = tone_slot(fmt)
        plant_record(i, t, f0)                          # a newer record of the tone RAM: the old one not counted
        i[S(f0) + SIG_OFF:S(f0) + SIG_OFF + 16] = bytes(16)
    for name, f in (('blank without its signature', blank), ('opened', opened), ('opened with bits', opened_bits),
                    ('clean over a bit', clean_bits), ('garbage', garbage), ('a record not counted', not_counted)):
        img = bytearray(b)
        f(img)
        path = os.path.join(td, 'clean-' + name.replace(' ', '-') + '.bin')
        open(path, 'wb').write(img)
        k_rec, clean, _ = classify(fmt, path)
        _, clean_t, _ = classify(fmt, path, True)
        ok &= say(not clean and not clean_t, 'a recovered store with %s (slot %d: %s) is not clean' % (
            name, f0, slots(path)[0][f0][0]))
    return ok


def sig_store(fmt, out):
    """the formatted store under the clean-erase signature: every record with 00H at +0030 (cancelled by its own
    record), every free slot clean (FFH, the signature)"""
    img = bytearray(open(fmt, 'rb').read())
    w = slots(fmt)[0]
    for n in range(NSLOTS):
        a0 = STORE + n * SLOT
        if w[n][0] == 'valid':
            img[a0 + SIG_OFF:a0 + SIG_OFF + 16] = bytes(16)
        elif w[n][0] == 'blank':
            img[a0:a0 + SLOT] = clean_bytes()
    open(out, 'wb').write(img)
    return out


def selftest_sig(td, fmt):
    """the clean-erase signature: constructed residues for each step of the record (no board data yet),
    the signature's rules as tests, the slot lists"""
    ok = True

    def say(good, txt):
        print('s5cut selftest: %s: %s' % (txt, 'right' if good else 'WRONG'))
        return good
    base = sig_store(fmt, os.path.join(td, 'sig-base.bin'))
    b = open(base, 'rb').read()
    S = lambda n: STORE + n * SLOT
    ok &= say(is_sig(base) and not is_sig(fmt) and predicted_slots(base) == [64, 65] and
              touched_slots(base, 1) == [64, 65, 66], 'the signature store: the flow seen from the bytes, the slots '
              '%s, with an edit before %s' % (predicted_slots(base), touched_slots(base, 1)))

    def mk(name, f):
        img = bytearray(b)
        f(img)
        path = os.path.join(td, 'sig-' + name + '.bin')
        open(path, 'wb').write(img)
        return path
    nb = mk('noclean65', lambda i: i.__setitem__(slice(S(65), S(66)), b'\xff' * SLOT))
    ok &= say(predicted_slots(nb) == [64, 66], 'a blank slot without the signature is not taken: %s' %
              predicted_slots(nb))

    def opened(i, n=65):
        i[S(n) + SIG_OFF:S(n) + SIG_OFF + 16] = bytes(16)

    def pages(i):
        opened(i)
        i[S(65) + 0x8000:S(65) + 0x8300] = bytes(0x300)

    def written(i):
        opened(i)
        plant_record(i, 64, 65)

    def complete(i):
        written(i)
        i[S(64):S(65)] = clean_bytes()

    def pre(i):
        written(i)
        i[S(64):S(64) + 0x2000] = bytes(0x2000)

    def pre0(i):
        written(i)
        i[S(64)] &= 0x0F

    def erp(i):
        written(i)
        i[S(64):S(65)] = b'\xff' * SLOT
        i[S(64) + 0x9123] = 0xFB
        i[S(64) + 0x0456] = 0x7F

    def ff(i):
        written(i)
        i[S(64):S(65)] = b'\xff' * SLOT

    def sign(i):
        ff(i)
        i[S(64) + SIG_OFF:S(64) + SIG_OFF + 4] = SIG[:4]

    def hdrcut(i):
        pages(i)
        i[S(65) + 0x8300:S(66)] = bytes(SLOT - 0x8300)
        i[S(65):S(65) + 8] = b'D550SLOT'
    cases = [('nothing', lambda i: None, 'nothing', 'before', []),
             ('cancel-part', lambda i: i.__setitem__(slice(S(65) + SIG_OFF, S(65) + SIG_OFF + 5), bytes(5)),
              'record: cancel cut', 'cancel', []),
             ('opened', opened, 'record: cut behind the cancel', 'cancel', []),
             ('pages', pages, 'record: pages cut (3 data pages; the signature zero)', 'pages', []),
             ('pages-unopened', lambda i: i.__setitem__(slice(S(65) + 0x8000, S(65) + 0x8100), bytes(256)),
              'record: pages cut', 'pages', ['RULE 1', 'RULE 4']),    # (a clean slot with bits: clean-bits)
             ('header-cut', hdrcut, 'record: header cut', 'header', []),
             ('written', written, 'record: header written, the old slot untouched', 'header/hgap', []),
             ('preprogram', pre, 'record: the old slot\'s erase cut while pre-programming (00H up to 2000)',
              'preprogram', []),
             ('pre-start', pre0, 'record: the old slot\'s erase cut at the start', 'preprogram', []),
             ('erase-proper', erp, 'record: the old slot\'s erase cut in its erase proper', 'erase', []),
             ('erased', ff, 'record: the old slot erased, not yet signed', 'erase', []),
             ('sign-cut', sign, 'record: the old slot\'s signing cut', 'sign', []),
             ('complete', complete, 'record complete', 'after', []),
             ('clean-bits', lambda i: i.__setitem__(S(70) + 0x9000, 0xFE), 'UNPREDICTED', '?', ['RULE 1', 'RULE 4'])]
    for name, f, want, step, rules in cases:
        raw = mk(name, f)
        cls, st = outcome(base, raw)
        fails = sig_rules(base, raw, base, True)
        got = sorted({x.split(':')[0] for x in fails})
        ok &= say(cls.startswith(want) and st == step and got == rules, 'signature plant %s: %r, step %s, rules %s' % (
            name, cls[:80], st, got or 'none'))
    # the entry's taken mark [D]: the raw outcomes by the bytes and the rule (a marked invalid place never
    # changes again; the next entry in the next place)
    def entry(k, mark=0x00, body=True, n=32, sl=64):
        e = bytearray(b'\xff' * 32)
        if body:
            v = bytearray(32)
            v[0], v[1], v[2], v[3], v[4] = 1, 1, 0x00, 0x01, 0x41
            v[0x1C:0x20] = zlib.crc32(bytes(v[:0x1C])).to_bytes(4, 'little')
            e[:n] = v[:n]
        e[MARK] = mark
        def f(i):
            a0 = S(sl) + LOG0 + 32 * k
            i[a0:a0 + 32] = bytes(x & y for x, y in zip(i[a0:a0 + 32], e))
        return f
    ecases = [('mark-only', entry(0, body=False), 'entry: mark only', 'mgap', []),
              ('mark-part', entry(0, 0x5F, body=False), 'entry: the mark cut', 'mark', []),
              ('body-cut', entry(0, n=8), 'entry: marked, the body cut', 'body', []),
              ('entry-done', entry(0), 'entry complete', 'after', []),
              ('body-no-mark', entry(0, 0xFF, n=8), 'UNPREDICTED', '?', []),
              ('next-but-one', entry(1), 'UNPREDICTED', '?', [])]
    for name, f, want, step, rules in ecases:
        raw = mk('e-' + name, f)
        cls, st = outcome(base, raw)
        fails = mark_rules(base, raw, raw)
        got = sorted({x.split(':')[0] for x in fails})
        ok &= say(cls.startswith(want) and st == step and got == rules, 'taken-mark plant %s: %r, step %s, rules %s' %
                  (name, cls[:90], st, got or 'none'))
    # a place left marked and invalid by a cut: the next entry goes behind it, never over it
    cut0 = mk('e-cut0', entry(0, n=8))
    b0 = b
    b = open(cut0, 'rb').read()
    for name, f, want, rules in (('next-place', entry(1), 'entry complete (place 1)', []),
                                 ('over-the-cut', entry(0), 'UNPREDICTED', ['RULE MARK']),
                                 ('mark-again', entry(0, body=False), 'nothing', [])):
        raw = mk('e2-' + name, f)
        cls, st = outcome(cut0, raw)
        fails = mark_rules(cut0, raw, raw)
        got = sorted({x.split(':')[0] for x in fails})
        ok &= say(cls.startswith(want) and got == rules, 'taken-mark plant behind a cut body (place 0 marked, not '
                  'valid) %s: %r, rules %s' % (name, cls[:90], got or 'none'))
    b = b0
    m = dict(MODEL, flow='sig')
    eo = save_ops('entry', m)
    ok &= say([o[0] for o in eo][2:] == ['mark', 'mgap', 'body'] and entry_ops(m) == ['mark', 'body'] and
              entry_ops(MODEL) == ['entry'], 'the entry\'s steps under the signature: %s (mark %.2f ms at %.2f, body '
              'at %.2f)' % (' '.join(o[0] for o in eo[2:]), m['mark'], eo[2][1], eo[4][1]))
    # the 00H rule: a started slot reads 16 x 00H at +0030; a mix only in a cut cancel (nothing else programmed)
    def mixed_pages(i):
        pages(i)
        i[S(65) + SIG_OFF + 7] = 0x5B                   # one byte of the cancel not programmed, data behind it
    def mixed_valid(i):
        complete(i)
        i[S(65) + SIG_OFF:S(65) + SIG_OFF + 16] = SIG[:8] + bytes(8)
    for name, f, want in (('pages', pages, (1, 1, [])), ('complete', complete, (1, 1, [])),
                          ('cancel-cut', lambda i: i.__setitem__(slice(S(65) + SIG_OFF, S(65) + SIG_OFF + 5), bytes(5)),
                           (0, 0, [])),
                          ('preprogram', pre, (1, 1, [])), ('erase-proper', erp, (1, 1, [])),
                          ('mix-pages', mixed_pages, (1, 0, ['RULE 00H'])),
                          ('mix-valid', mixed_valid, (1, 0, ['RULE 00H']))):
        raw = mk('z-' + name, f)
        zn, zg, zo, zgo, zf = sig_zero(base, raw, True)
        got = (zn, zg, sorted({x.split(':')[0] for x in zf}))
        ok &= say(got == want and zo == zgo and zo > 0, 'the 00H rule, plant %s: %d of %d changed started slots 00H, '
                  'the older %d of %d, rules %s' % (name, zg, zn, zgo, zo, got[2] or 'none'))
    # rule 2 on the recovered store: an opened slot left by the boot fails; a complete record passes
    rec_bad = mk('rec-opened', opened)
    rec_ok = mk('rec-complete', complete)
    f2 = sig_rules(base, rec_ok, rec_bad, True)
    f2b = sig_rules(base, rec_ok, rec_ok, True)
    ok &= say(any(x.startswith('RULE 2') for x in f2) and not f2b, 'rule 2: a recovered store with an opened slot '
              'fails (%s); every slot counted or clean passes' % (f2[0][:60] if f2 else '-'))
    f2p = sig_rules(base, rec_ok, rec_bad, False, [64, 66])
    ok &= say(not f2p, 'rule 2 on a partial readback: only the slots read (64, 66: slot 65 not among them)')
    # the model: the record's steps under the signature, no erase in front of the pages
    m = dict(MODEL, flow='sig')
    names = [o[0] for o in save_ops('record', m, cmp_frac_of(63))]
    ok &= say(names == ['snap', 'compare', 'rset', 'cancel', 'crc', 'pages', 'header', 'hgap', 'preprogram', 'erase',
                        'sign'] and default_ops(m) == ['cancel', 'pages', 'header', 'preprogram', 'erase', 'sign'],
              'the signature flow\'s steps: %s' % ' '.join(names[2:]))
    # the state between two records under the signature: the first's old slot erased and signed
    def two(i):
        complete(i)
        i[S(66) + SIG_OFF:S(66) + SIG_OFF + 16] = bytes(16)
        i[S(66) + 0x8000:S(66) + 0x8200] = bytes(0x200)
    raw2 = mk('second-pages', two)
    mid = mid_state(base, raw2, os.path.join(td, 'sig-mid.bin'))
    cls, st = outcome(mid, raw2, False)
    ok &= say(st == 'pages' and 'UNPREDICTED' not in cls and slot_bytes(mid)[64] == clean_bytes(),
              'a later record cut in its pages (--edits-before-cut 1): %r; the first\'s old slot clean in the state '
              'between' % cls[:60])
    return ok


def fake_boot(screen):
    ev = [Rec5(dict(kind='LCD', rs=0, data=1, xtal=0))]
    return ev + [Rec5(dict(kind='LCD', rs=1, data=ch, xtal=1)) for ch in screen.ljust(16).encode()]


def slots_ok_for_audit(image, td):
    path = os.path.join(td, 'aud-check.bin')
    open(path, 'wb').write(image)
    return tone_slot(path) is not None


def selftest_model(td, fmt):
    """the model, the plans, the outcome classes on planted residues, the content check, syx-ab, the Vivado path"""
    ok = True

    def say(good, txt):
        print('s5cut selftest: %s: %s' % (txt, 'right' if good else 'WRONG'))
        return good
    ops = save_ops('entry')
    ok &= say(ops[-1][0] == 'entry' and abs(ops[-1][1] - 2014.01) < 1e-6, 'the entry\'s program 2014.01 ms behind '
              'the last store (T_QUIET 2000 + the poll + the copy 4 + the compare 10; the calibration: 2010.9-2017.1)')
    r = save_ops('record', MODEL, 0.5)
    names = [o[0] for o in r]
    r2 = save_ops('record', MODEL, 0.5, False, False)
    ok &= say(names == ['snap', 'compare', 'rset', 'spre', 'serase', 'crc', 'pages', 'header', 'hgap', 'preprogram',
                        'erase'] and abs((r[6][2] - r[6][1]) - 128 * MODEL['page']) < 1e-6 and
              [o[0] for o in r2] == ['snap', 'compare', 'rset', 'scan', 'crc', 'pages', 'header', 'hgap', 'preprogram',
                                     'erase'],
              'the record\'s steps in store.c\'s order: the first behind a power-on erases its suspect slot first, a '
              'later one reads its slot; 128 pages of the model\'s page time, each erase\'s pre-programming apart')
    rr = {o[0]: o for o in save_ops('record', MODEL, cmp_frac_of(63))}
    ok &= say(op_at(1987.9, list(rr.values())) == 'before' and op_at(2035.3, list(rr.values())) == 'spre' and
              op_at(2064.3, list(rr.values())) == 'spre' and op_at(2078.0, list(rr.values())) == 'serase' and
              op_at(2099.5, list(rr.values())) == 'serase', 'recal-record\'s six cuts by the time: nothing at 1945.7 / '
              '1987.9, the suspect erase\'s pre-programming at 2035.3 / 2064.3, its erase proper at 2078.0 / 2099.5')
    ok &= say(op_at(2014.1, ops) == 'entry' and op_at(1999.0, ops) == 'before' and op_at(2015.0, ops) == 'after',
              'a cut time placed in the step it falls into')
    plan = aim_plan('entry', 400, random.Random(3), MODEL, 8.8, 2.0, 0.1, ['entry'])
    lo, hi = 8.8 + 2014.01 - 2.0 - 0.42, 8.8 + 2014.23 + 2.0 - 0.42
    main = [ms for t, ms in plan if t == 'entry']
    ctl = [t for t, ms in plan if t.startswith('control')]
    ok &= say(all(lo - 1e-3 <= ms <= hi + 1e-3 for ms in main) and 20 <= len(ctl) <= 60,
              'aimed entry cuts within the program +- the jitter (%d), %d controls of 400' % (len(main), len(ctl)))
    plan = aim_plan('record', 400, random.Random(4), MODEL, 12.0, 2.0, 0.0, ['spre', 'pages', 'header', 'erase'])
    cnt = collections.Counter(t for t, _ in plan)
    ok &= say(all(cnt[x] == 100 for x in ('spre', 'pages', 'header', 'erase')), 'aimed record cuts: equal shares '
              'of the four steps %s' % dict(cnt))
    t0 = aim_time('record', 'pages', 0.5, MODEL, 45.0, 4.6, 0.876, False, False)
    t1 = aim_time('record', 'pages', 0.5, MODEL, 45.0, 4.6, 0.876, True, False)
    tg = [t for t, _ in aim_targets(100, random.Random(5), 0.0, parse_weights('header:40,erase:30,pages:15,'
                                                                              'preprogram:15'))]
    ok &= say(abs((t1 - t0) - MODEL['se']) < 1e-6 and tg.count('header') == 40 and tg.count('erase') == 30,
              'the erase before reuse shifts the pages by %.0f ms; weighted targets in proportion (%d header, %d '
              'erase of 100)' % (t1 - t0, tg.count('header'), tg.count('erase')))
    k = argparse.Namespace(kind='entry', t_from=1.9, t_to=2.4, step=0.005, repeat=1)
    cp = calib_plan(k)
    ok &= say(len(cp) == 101 and cp[0][2] == 1900.0 and cp[-1][2] == 2400.0, 'the calibration plan 1.9-2.4 s in '
              '5 ms: 101 cuts')
    # the outcome classes against the formatted store (tone RAM in slot 64, the next blank 65)
    b = open(fmt, 'rb').read()
    old, new = predicted_slots(fmt)
    ok &= say((old, new) == (64, 65), 'the slots a save can change: the tone RAM\'s 64 and the next blank 65')
    cases = []

    def case(name, f, want, step):
        img = bytearray(b)
        f(img)
        path = os.path.join(td, name + '.bin')
        open(path, 'wb').write(img)
        cases.append((name, path, want, step))
    S = lambda n: STORE + n * SLOT
    case('nothing', lambda i: None, 'nothing', 'before')
    case('entry-cut', lambda i: i.__setitem__(slice(S(64) + 0x100, S(64) + 0x108), bytes(8)), 'entry cut', 'entry')
    case('entry-done', lambda i: plant_entry(i, 64, 0, 0x7F10, 0x11), 'entry complete', 'after')
    case('pages', lambda i: i.__setitem__(slice(S(65) + 0x8000, S(65) + 0x8100), bytes(256)), 'record: pages cut',
         'pages')
    case('header-cut', lambda i: (i.__setitem__(slice(S(65) + 0x8000, S(65) + 0x10000), b'\0' * 0x8000),
                                  i.__setitem__(slice(S(65), S(65) + 16), b'D550SLOT\x01\0\0\0\0\0\0\0')),
         'record: header cut', 'header')
    case('rec-written', lambda i: plant_record(i, 64, 65), 'record: header written, the old slot untouched',
         'header/erase')

    def erase_cut(i):
        plant_record(i, 64, 65)
        i[S(64) + 0x10:S(64) + 0x30] = b'\xff' * 0x20       # (the formatted store's data are FFH: the header's bits)
    case('erase-cut', erase_cut, 'record: erase cut', 'erase')

    def erase_hdr(i):
        plant_record(i, 64, 65)
        i[S(64):S(64) + 0x10] = b'\xff' * 0x10
    case('erase-hdr', erase_hdr, 'record: erase cut', 'erase')

    def complete(i):
        plant_record(i, 64, 65)
        i[S(64):S(64) + SLOT] = b'\xff' * SLOT
    case('complete', complete, 'record complete', 'after')
    case('elsewhere', lambda i: i.__setitem__(slice(S(5) + 0x8010, S(5) + 0x8020), bytes(16)), 'UNPREDICTED', '?')
    for name, path, want, step in cases:
        cls, st = outcome(fmt, path)
        ok &= say(cls.startswith(want) and st == step, 'plant %s: %r, step %s' % (name, cls, st))
    # --edits-before-cut 1: the first record complete (65 valid, 64 erased), the second cut in its pages (66)
    def second_pages(i):
        plant_record(i, 64, 65)
        i[S(64):S(64) + SLOT] = b'\xff' * SLOT
        i[S(66) + 0x8000:S(66) + 0x8300] = bytes(0x300)
    case('second-pages', second_pages, '', '')
    def second_hdr(i):
        plant_record(i, 64, 65)
        i[S(64):S(64) + SLOT] = b'\xff' * SLOT
        plant_record(i, 65, 66, seq_add=1, flip=0x200)
        i[S(65):S(65) + 0x2000] = bytes(0x2000)         # the second's erase-after pre-programming 65
    case('second-erase', second_hdr, '', '')
    for name, want, step in (('second-pages', 'record: pages cut (3 data pages', 'pages'),
                             ('second-erase', 'record: erase cut while pre-programming (00H up to 2000', 'preprogram')):
        path = [c[1] for c in cases if c[0] == name][0]
        cls, st = outcome(mid_state(fmt, path, os.path.join(td, name + '-mid.bin')), path, False)
        ok &= say(cls.startswith(want) and st == step, 'a later record cut (--edits-before-cut 1, the state between '
                  'the records made from the bytes) %s: %r, step %s' % (name, cls, st))
    # an erase cut that only the bytes show: the old record superseded (fcpu-ref does not check its data CRC) with
    # one data bit erased. The state before: a record of the tone RAM in slot 65 (a data byte not FFH), 64 erased
    b2 = bytearray(b)
    plant_record(b2, 64, 65)
    b2[S(64):S(64) + SLOT] = b'\xff' * SLOT
    bef2 = os.path.join(td, 'before2.bin')
    open(bef2, 'wb').write(b2)
    r2 = bytearray(b2)
    plant_record(r2, 65, 66, seq_add=1, flip=0x200)
    r2[S(65) + 0x8100] = 0xFF                           # the byte the record above changed, erased again
    raw2 = os.path.join(td, 'erase-data.bin')
    open(raw2, 'wb').write(r2)
    cls, st = outcome(bef2, raw2)
    ok &= say(predicted_slots(bef2) == [65, 66] and st == 'erase', 'plant erase-data (the superseded record\'s data '
              'partly erased, its words unchanged in fcpu-ref): %r, step %s' % (cls, st))
    kinds, _, _ = classify(os.path.join(td, 'pages.bin'), fmt)
    ok &= say(any('without a header' in x for x in kinds), 'the raw residue of data pages without a header is seen '
              '(it was counted as no residue): %s' % kinds)
    _, clean, _ = classify(fmt, os.path.join(td, 'header-cut.bin'))
    ok &= say(not clean, 'a garbage slot left after the boot is not clean')
    # old or new: the recovered tone RAM image against the NV records
    run = [FakeNV(0x0102, 0x33), FakeNV(0x0103, 0x44)]
    full, half = bytearray(b), bytearray(b)
    plant_record(full, 64, 65, flip=0x0102)
    full[S(64):S(64) + SLOT] = b'\xff' * SLOT
    tone_b = image_of(fmt, 'ffff', os.path.join(td, 'tb'))
    exp = bytearray(tone_b)
    exp[0x102], exp[0x103] = 0x33, 0x44
    for name, img, want in (('new', exp, True), ('half', bytearray(tone_b[:0x102]) + bytes([0x33]) +
                                                 tone_b[0x103:], False),     # a partial edit: a mix since the strict rule
                            ('mix', bytearray(tone_b[:0x103]) + bytes([0x44]) + tone_b[0x104:], False)):
        # the image laid into a valid record: slot 65 with the data as given, slot 64 erased
        import struct, zlib
        im = bytearray(b)
        plant_record(im, 64, 65)
        sn = S(65)
        im[sn + 0x8000:sn + 0x10000] = img
        h = bytearray(im[sn:sn + 48])
        struct.pack_into('<I', h, 0x14, zlib.crc32(bytes(img)))
        struct.pack_into('<I', h, 0x2C, zlib.crc32(bytes(h[:0x2C])))
        im[sn:sn + 48] = h
        im[S(64):S(64) + SLOT] = b'\xff' * SLOT
        path = os.path.join(td, 'cc-%s.bin' % name)
        open(path, 'wb').write(im)
        v, txt = content_check(fmt, path, run, td)
        ok &= say(v is want, 'the content check, recovered %s: %s' % (name, txt))
    # syx-ab from the bank in the repo
    x = argparse.Namespace(bank=os.path.join(R, 'assets', 'sysex', 'PN-D50-00.syx'), a=0, b=1, dest=63, channel=0,
                           out=os.path.join(td, 'ab'))
    if os.path.exists(x.bank):
        syx_ab(x)
        fa = open(x.out + '-a.syx', 'rb').read()
        fb = open(x.out + '-b.syx', 'rb').read()
        ok &= say(len(fa) == len(fb) == 502 and fa[:2] == bytes([0xC0, 63]) and
                  fa[-12:] == bytes.fromhex('f041001412002000000060f7') and fa != fb,
                  'syx-ab: 502 bytes each, the program change to I-88 first, PATCH MEMORY WRITE last')
    else:
        print('s5cut selftest: syx-ab skipped: %s missing (an input outside the public tree)' % x.bank)
    k2 = argparse.Namespace(kind='record', steps='2.000:2.300:0.005', repeat=1)
    cp = calib_plan(k2)
    ok &= say(len(cp) == 61 and cp[0][2] == 2000.0 and cp[-1][2] == 2300.0 and
              [x[2] for x in calib_plan(argparse.Namespace(kind='entry', steps='2.0, 2.1:2.11:0.005', repeat=2))] ==
              [2000.0, 2000.0, 2100.0, 2100.0, 2105.0, 2105.0, 2110.0, 2110.0],
              'the steps given directly: 2.000:2.300:0.005 is 61 cuts; a list and a range mixed, repeated')
    try:
        vivado_path(argparse.Namespace(vivado=os.path.join(td, 'no-vivado')))
        ok &= say(False, 'a missing Vivado refused before the board is touched')
    except SystemExit:
        ok &= say(True, 'a missing Vivado refused before the board is touched')
    return ok


def selftest():
    """both parts without a device: the Pi's script runs here with --dry (fake GPIO, fake serial ports, a made-up
    debug stream) behind the same pipe protocol the ssh link carries; the readbacks come from files: a formatted store
    and one with slot 5 damaged (as a cut program leaves bits), the hold-up's windows from the host judge's two
    setups (their cards differ)"""
    sys.path.insert(0, os.path.join(R, 'hdl', 'flash_cpu', 'tools'))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import fcpu_rtl, s5dbg
    import tempfile
    ok = True
    with tempfile.TemporaryDirectory() as td:
        os.makedirs(fcpu_rtl.W, exist_ok=True)
        fmt = os.path.join(td, 'formatted.bin')
        fcpu_rtl.make_image('formatted', fmt)
        cards = os.path.join(td, 'cards.bin')
        fcpu_rtl.make_image('cards', cards)
        cut = bytearray(open(fmt, 'rb').read())
        # a record cut in its pages under the signature flow: slot 65's signature cancelled, data pages, no header
        cut[STORE + 65 * SLOT + SIG_OFF:STORE + 65 * SLOT + SIG_OFF + 16] = bytes(16)
        cut[STORE + 65 * SLOT + 0x8000:STORE + 65 * SLOT + 0x8100] = bytes(256)
        cutf = os.path.join(td, 'cut.bin')
        open(cutf, 'wb').write(cut)
        # the fake debug stream: START, the edit's two bytes, LCD records, a BLK-less tail
        st = s5dbg.encode(0, dict(nrst=1, boot=0, settings=0, build=0x12345678))
        for f in range(2, 8):
            st += s5dbg.encode(5, dict(rs=1, data=0x41 + f), f, 0)
        st += s5dbg.encode(8, dict(data=0xC0, ferr=0), 10, 100) + s5dbg.encode(8, dict(data=0x0A, ferr=0), 10, 3000)
        st += s5dbg.encode(7, dict(card=0, a=0x7F10, data=0x0A), 12, 0)
        for f in range(20, 200, 20):
            st += s5dbg.encode(5, dict(rs=1, data=0x41), f, 0)
        dbgf = os.path.join(td, 'stream.bin')
        open(dbgf, 'wb').write(st)
        piscript = os.path.join(os.path.dirname(os.path.abspath(__file__)), 's5cutpi.py')

        def fake_pi(d):
            return Pi([sys.executable, '-u', piscript, 'serve', '--dry', '--dry-dbg', dbgf, '--dir', d],
                      os.path.join(td, 'pi.log'))

        def cut_args(**kw):
            d = dict(dir=os.path.join(td, 'camp'), n=2, seed=1, syx_a=None, syx_b=None, channel=0, p_record=0.0,
                     t_boot=0.05, t_window=0.02, t_off=0.01, t_settle=0.01, partial=False, full_every=10,
                     skip_recovered=False, dest=63, vivado_path=None)
            d.update(kw)
            return argparse.Namespace(**d)
        # the cut on the board's clock (--aim-on nv): a calibration step 100 ms behind the NV store, the fake stream
        # with the edit's byte at 300 ms and its store at 305 ms (s5cutpi.made_up_stream: the board's time = the fake's)
        import s5cutpi
        nvf = os.path.join(td, 'nvstream.bin')
        open(nvf, 'wb').write(s5cutpi.made_up_stream(mrx_ms=300.0, nv_ms=(305.0,), end_ms=1500.0))
        an = cut_args(dir=os.path.join(td, 'nvcal'), kind='entry', steps='0.100', repeat=1, aim_on='nv', nv_lat=0.0,
                      nv_entry=5.1, nv_record=127.5, t_from=0, t_to=0, step=1)
        pin = Pi([sys.executable, '-u', piscript, 'serve', '--dry', '--dry-dbg', nvf, '--dir', os.path.join(td, 'pin')],
                 os.path.join(td, 'pin.log'))
        calib(an, pin, src=lambda kind: fmt)
        pin.close()
        mn = json.load(open(os.path.join(an.dir, 'cut0000', 'cut.json')))
        txt, tm = timing(os.path.join(an.dir, 'cut0000'), mn)
        e = mn['cut']
        good = e.get('mode') == 'nv' and 'edit_cut_nv' in pin.steps and abs(mn['want_ms'] - (100 - MODEL['rail'])) < 1e-6 \
            and 100.0 <= tm.get('cut_after_nv_ms', 0) <= 115.0 and 'replay_differs' not in tm and \
            abs(e['anchor_ms'] - 305.0) < 0.1
        good = good and cut_text(dict(cut=dict(cut=False, mode='no_nv', note='no NV record'))).startswith('NO CUT')
        print('s5cut selftest: a calibration step on the board\'s clock (--aim-on nv): the Pi asked %.2f ms behind the '
              'store, the cut %.2f ms behind it (rail included), the replay of the capture agrees: %s' % (
                  mn['want_ms'], tm.get('cut_after_nv_ms', -1), 'right' if good else 'WRONG: %s / %s' % (e, txt)))
        ok &= good
        a = cut_args()
        pi = fake_pi(os.path.join(td, 'pirun'))
        cycle(a, pi, src=lambda kind: cutf if kind == 'raw' else fmt)
        pi.close()
        per = ['pf release', 'capture_start', 'power on', 'edit_cut', 'wait_off', 'capture_stop', 'get', 'get',
               'pf low', 'power on', 'jtag', 'wait_off', 'pf release', 'power on', 'jtag', 'wait_off']
        want = ['power off', 'pf release', 'power on', 'jtag', 'wait_off'] + per * 2
        good = pi.steps == want
        print('s5cut selftest: the campaign\'s steps through the Pi\'s side %s' %
              ('in order' if good else 'WRONG: %s' % pi.steps))
        ok &= good
        kinds, clean, _ = classify(os.path.join(a.dir, 'cut0000', 'raw.bin'),
                                   os.path.join(a.dir, 'cut0000', 'recovered.bin'))
        good = clean and any('without a header' in k for k in kinds)
        print('s5cut selftest: data pages without a header in slot 65 seen as %s, the recovered store clean %s: %s' %
              (kinds, clean, 'right' if good else 'WRONG'))
        ok &= good
        kinds, clean, _ = classify(fmt, fmt)
        good = clean and kinds == ['no residue (the cut fell outside a write)']
        print('s5cut selftest: a clean store: %s: %s' % (kinds, 'right' if good else 'WRONG'))
        ok &= good
        txt, tm = timing(os.path.join(a.dir, 'cut0000'), json.load(open(os.path.join(a.dir, 'cut0000', 'cut.json'))))
        good = 'edit_to_cut_ms' in tm and 'stream_after_cut_ms' in tm and tm['errors'] == 0 and \
            tm['mrx_xtal'] == 10 * 375 + 3000 * 125 // 1024 and abs(tm['nv_after_mrx_ms'] -
                                                                  (12 * 375 - tm['mrx_xtal']) / 12000.0) < 1e-9 \
            and 'cut_after_nv_ms' in tm
        print('s5cut selftest: the timing from the capture: %s: %s' % (txt, 'found' if good else 'WRONG'))
        ok &= good
        sc = screen_before_edit(stream_run(os.path.join(a.dir, 'cut0001')))
        good = sc is not None and sc.startswith('CDEFGH')
        print('s5cut selftest: the screen the boot shows before the edit: %r: %s' % (sc, 'right' if good else 'WRONG'))
        ok &= good
        good = judge(a.dir) == 0
        print('s5cut selftest: the judge passes the two cuts (a residue the boot cleaned): %s' %
              ('right' if good else 'WRONG'))
        ok &= good
        hdr = os.path.join(td, 'garb.bin')
        g = bytearray(open(fmt, 'rb').read())
        g[STORE + 65 * SLOT:STORE + 65 * SLOT + 16] = b'D550SLOT\x01' + bytes(7)
        open(hdr, 'wb').write(g)
        os.remove(os.path.join(a.dir, 'cut0001', 'recovered.bin'))
        shutil.copy(hdr, os.path.join(a.dir, 'cut0001', 'recovered.bin'))
        good = judge(a.dir) == 1
        print('s5cut selftest: a store left with a garbage slot after the normal power-on: the judge %s' %
              ('fails it, as it must' if good else 'MISSED it'))
        ok &= good
        # the cheap cycle: partial readbacks of slots 64 / 65, the recovered one skipped when the raw state is the
        # state before, every 3rd cut everything
        c = cut_args(dir=os.path.join(td, 'cheap'), n=4, partial=True, skip_recovered=True, full_every=3)
        pi = fake_pi(os.path.join(td, 'pirun3'))
        cycle(c, pi, src=lambda kind: fmt)
        pi.close()
        js = [json.load(open(os.path.join(c.dir, 'cut%04d' % i, 'cut.json'))) for i in range(4)]
        good = pi.steps.count('jtag 2') == 3 and pi.steps.count('jtag') == 3 and \
            [m['skipped'] for m in js] == [True, True, False, True] and js[0]['slots'] == [64, 65] and \
            os.path.samefile(os.path.join(c.dir, 'cut0000', 'raw.bin'), os.path.join(c.dir, 'cut0000', 'recovered.bin'))
        print('s5cut selftest: the cheap cycle: %d partial readbacks of two slots, %d whole (the base and the control '
              'cut\'s two), recovered skipped %s: %s' % (pi.steps.count('jtag 2'), pi.steps.count('jtag'),
                                                       [m['skipped'] for m in js], 'right' if good else 'WRONG'))
        ok &= good
        good = judge(c.dir) == 0
        print('s5cut selftest: the judge on the cheap cycle: %s' % ('PASS' if good else 'WRONG'))
        ok &= good
        # the persistent Vivado session: flash.tcl's real serve loop under tclsh with Vivado's commands stubbed
        # (flash_stub.tcl): the chain absent for the first looks (the board's power cycle), then a session that dies
        # at its 3rd readback and is started afresh
        os.environ['S5CUT_FAKE_SRC_FILE'] = os.path.join(td, 'fake-src')
        os.environ['S5CUT_FAKE_ABSENT'] = '3'
        os.environ['S5CUT_FAKE_DIE'] = '3'
        sess = VivadoSession(stub_session_cmd(), open(os.path.join(td, 'vivado.log'), 'w'))
        c3 = cut_args(dir=os.path.join(td, 'sess'), n=3, partial=True, skip_recovered=True, full_every=10)
        c3.session = sess
        pi = fake_pi(os.path.join(td, 'pirun5'))
        cycle(c3, pi, src=lambda kind: fmt)
        pi.close()
        sess.close()
        for k in ('S5CUT_FAKE_ABSENT', 'S5CUT_FAKE_DIE'):
            del os.environ[k]
        js = [json.load(open(os.path.join(c3.dir, 'cut%04d' % i, 'cut.json'))) for i in range(3)]
        good = sess.starts == 2 and len(sess.times) == 4 and all(m['raw_class'] == 'nothing' for m in js) and \
            open(os.path.join(c3.dir, 'base.bin'), 'rb').read()[STORE:] == open(fmt, 'rb').read()[STORE:] and \
            judge(c3.dir) == 0
        print('s5cut selftest: the persistent session (flash.tcl serve under tclsh): %d readbacks in %d starts (the '
              'chain absent at first, one death), the images right, the judge passes: %s' %
              (len(sess.times), sess.starts, 'right' if good else 'WRONG: %s' % sess.times))
        ok &= good
        # an unfinished cut folder (a run stopped by hand) is reported and skipped
        os.makedirs(os.path.join(c3.dir, 'cut0003'))
        r = judge(c3.dir)
        good = r == 0
        print('s5cut selftest: an unfinished cut folder reported as not judged, the rest judged: %s' %
              ('right' if good else 'WRONG'))
        ok &= good
        fmt_old = old_store(fmt, os.path.join(td, 'formatted-old.bin'))      # the flow before the signature
        ok &= selftest_clean(td, fmt)
        ok &= selftest_model(td, fmt_old)
        # the plants from the board's flash readbacks (testdata/, private: not in the public tree): this part skips
        # without them, the rest runs
        recs = [TESTDATA] + [os.path.join(os.path.dirname(TESTDATA), d) for d in ('recal-record', 'aim-record1')]
        if all(os.path.isdir(d) for d in recs):
            ok &= selftest_real(td)
            ok &= selftest_recal(td)
            ok &= selftest_aim(td)
        else:
            sys.path.insert(0, os.path.join(R, 'model', 'tools'))
            import need
            print(need.line(os.environ.get('NEED_TARGET', 's5cut selftest') + ' (its part: the plants from the board\'s '
                            'readbacks)', [d for d in recs if not os.path.isdir(d)]))
        ok &= selftest_sig(td, fmt_old)
        # a planted change outside the predicted slots on the control cut
        c2 = cut_args(dir=os.path.join(td, 'cheap2'), n=3, partial=True, skip_recovered=True, full_every=3)
        pi = fake_pi(os.path.join(td, 'pirun4'))
        cycle(c2, pi, src=lambda kind: os.path.join(td, 'elsewhere.bin') if kind == 'raw' else fmt)
        pi.close()
        good = judge(c2.dir) == 1
        print('s5cut selftest: a slot outside the prediction changed (seen on the control cut): the judge %s' %
              ('fails it, as it must' if good else 'MISSED it'))
        ok &= good
        # the hold-up series: base formatted; step 0 recovers to 'cards' (the card window changed: saved), every
        # later step recovers to 'cards' again (nothing changed: not saved)
        h = argparse.Namespace(dir=os.path.join(td, 'hold'), seed=2, t_ms='0,10', repeat=2, channel=0, prog_a=10,
                               prog_b=11, edit_a=None, edit_b=None, t_boot=0.05, t_pending=0.01, t_off=0.01,
                               t_settle=0.01, raw=True, tol_ms=50.0)
        pi = fake_pi(os.path.join(td, 'pirun2'))
        holdup(h, pi, src=lambda kind: fmt if kind == 'base' else (cutf if kind == 'raw' else cards))
        pi.close()
        n_cut = pi.steps.count('pf_cut')
        good = n_cut == 4 and pi.steps.index('pf_cut') > pi.steps.index('midi')
        print('s5cut selftest: the hold-up series sent %d timed cuts, each behind its edit: %s' %
              (n_cut, 'right' if good else 'WRONG: %s' % pi.steps))
        ok &= good
        rows, r = judge_holdup(h.dir)
        saved = sum(x['card'] for x in rows.values())
        tone = sum(x['tone'] for x in rows.values())
        good = r == 0 and saved == 1 and tone == 0 and sum(x['n'] for x in rows.values()) == 4
        print('s5cut selftest: the hold-up table: one step with the card window kept, none with the tone window: %s' %
              ('right' if good else 'WRONG'))
        ok &= good
        m = json.load(open(os.path.join(h.dir, 'hold0001', 'cut.json')))
        good = m['edit'] == 1 and m['base'] == os.path.join('hold0000', 'recovered.bin')
        print('s5cut selftest: after a kept edit A the next step sends B against the new state: %s' %
              ('right' if good else 'WRONG: %s' % m))
        ok &= good
    print('s5cut selftest: %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1

def model_opts(c):
    for k, v in MODEL.items():
        c.add_argument('--m-' + k, type=float, help='the model: %s ms (default %g)' % (k, v))
    c.add_argument('--max-times', action='store_true', help='the model at the ISSI maxima (pp 0.8, page 1.05, '
                   'se 1000 ms)')
    c.add_argument('--nv-entry', type=float, default=5.1, help='ms from the drain to the last NV store of a '
                   'program change (cal-entry: 0.5-9.7 ms, the middle)')
    c.add_argument('--nv-record', type=float, default=127.5, help='ms from the drain of the patch write (the Pi\'s '
                   'tcdrain on the MIDI adapter, where the step axis of calib and of the cuts counts from) to the '
                   'last NV store of the patch: about 82 ms while the adapter\'s FIFO still sends the last 256 '
                   'bytes (0.32 ms a byte; the stream\'s last MRX record 81.9-83.9 ms behind the drain) + 39-49 ms '
                   'from the checksum byte to the last of the 448 stores (cal-record / recal-record: drain -> NV '
                   '121.6-133.3 ms)')
    c.add_argument('--jitter', type=float, default=4.6, help='+- ms of the last store\'s time behind the drain '
                   '(cal-entry: 0.5-9.7 ms, about uniform: the firmware\'s main loop)')
    c.add_argument('--p-control', type=float, default=0.1, help='the share of control cuts before / after')
    c.add_argument('--dest', type=int, default=63, help='the patch the record edits write (0-63; 63 = I-88)')
    c.add_argument('--reuse', choices=('sig', 'boot', 'save', 'either'), default=None, help='the slot flow: sig (the '
                   'clean-erase signature: the default for the cuts; the judge takes it from the store\'s '
                   'bytes when not given); for the folders of the campaign of 2026-12-11: save (the erase before reuse in the save), '
                   'boot, either')


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('selftest')
    j = sub.add_parser('judge')
    j.add_argument('dir')
    model_opts(j)
    j.add_argument('--rule', choices=('new', 'old'), default='new', help='new: no page program onto bits left under '
                   'a blank header; old: over-programming equal data allowed')
    rp = sub.add_parser('replay', help='--aim-on nv proven on stored captures: where the Pi would have put the store')
    rp.add_argument('dirs', nargs='+')
    mo = sub.add_parser('model')
    model_opts(mo)
    mo.add_argument('--n', type=int, help='the expected hits per step for this many aimed cuts')
    mo.add_argument('--kind', choices=('entry', 'record'), default='record')
    mo.add_argument('--ops')
    mo.add_argument('--weights')
    mo.add_argument('--edits-before-cut', type=int, default=0)
    x = sub.add_parser('syx-ab')
    x.add_argument('--bank', default=os.path.join(R, 'assets', 'sysex', 'PN-D50-00.syx'))
    x.add_argument('--a', type=int, default=0, help='patch A from the bank (0-63)')
    x.add_argument('--b', type=int, default=1, help='patch B from the bank (0-63)')
    x.add_argument('--dest', type=int, default=63, help='the destination patch (0-63; 63 = I-88)')
    x.add_argument('--channel', type=int, default=0, help='the basic channel (= the device ID)')
    x.add_argument('-o', '--out', required=True, help='PREFIX: PREFIX-a.syx and PREFIX-b.syx')
    s = sub.add_parser('supply')
    s.add_argument('--port', required=True)
    s.add_argument('what', nargs='+')

    def common(c):
        c.add_argument('--host', required=True, help='the Pi (user@address: asked through the coordinator)')
        c.add_argument('--remote', default='s5cut/s5cutpi.py', help='the Pi\'s copy of s5cutpi.py')
        c.add_argument('--pi-args', default='', help='s5cutpi.py serve options (the pins, the ports, --gpio)')
        c.add_argument('--dir', required=True)
        c.add_argument('--seed', type=int, default=1)
        c.add_argument('--channel', type=int, default=0)
        c.add_argument('--vivado', help='the Vivado binary (default $VIVADO, else %s)' % VIVADO_DEFAULT)
        c.add_argument('--t-boot', type=float, default=8.0, help='s from power-on to the firmware running')
        c.add_argument('--t-off', type=float, default=1.0, help='s off at most (the rail below the Pi\'s threshold '
                       '0.1-1.1 ms behind the switch on this board)')
        c.add_argument('--t-low', type=float, default=200.0, help='ms the sense input must read 0 before the Pi goes '
                       'on (off_low; 0: always the whole --t-off, wait_off; needs the Pi\'s s5cutpi.py with off_low)')
        c.add_argument('--one-shot', action='store_true', help='a fresh Vivado per readback instead of one session')
        c.add_argument('--t-settle', type=float, default=3.0, help='s from power-on (J2-18 low) to the readback')

    def cuts(c):
        common(c)
        c.add_argument('--syx-a', help='record edit A (s5cut.py syx-ab)')
        c.add_argument('--syx-b', help='record edit B')
        c.add_argument('--partial', action='store_true', help='read back only the slots the save can change')
        c.add_argument('--full-every', type=int, default=10, help='with --partial: every N-th cut everything')
        c.add_argument('--skip-recovered', action='store_true', help='no recovered readback when the raw state is '
                       'the state before or a complete save')
        c.add_argument('--cheap', action='store_true', help='= --partial --skip-recovered')
        c.add_argument('--header-scan', action='store_true', help='with --partial: also the first 256 bytes of every '
                       'other slot (their headers) in the same request')
        c.add_argument('--alternate-after-pages', action='store_true', help='after a pages cut send the other patch '
                       '(both patches meet leftover bits)')
        c.add_argument('--aim-on', choices=('nv', 'drain'), default='nv', help='aim and calib: nv (the '
                       'default) cuts on the board\'s clock, the times ms behind the edit\'s last NV store (s5cutpi.py '
                       'edit_cut_nv; needs s5dbg.py beside s5cutpi.py on the Pi); drain: the old op, the times behind '
                       'the drain of the edit\'s last byte (--nv-record / --nv-entry put the store there)')
        c.add_argument('--nv-lat', type=float, default=0.0, help='with --aim-on nv: ms the debug link\'s lowest '
                       'latency adds (the NV store\'s instant lies that much before its mapped time; set from the '
                       'calibration: the cuts\' cut_after_nv_old_ms against cut_after_nv_ms)')
        c.add_argument('--edits-before-cut', type=int, default=0, help='record cuts: this many patch writes sent '
                       'and left to complete in the same power-on before the cut one (alternating A / B): the cut '
                       'record is then not the first behind the power-on (no suspect erase: the slot read, an erase '
                       'only for a slot with bits)')
        c.add_argument('--t-edit-gap', type=float, default=3.5, help='s from such an earlier edit to the next (its '
                       'record and the old slot\'s erase complete: about 0.16 + 0.13 + 2.45 s typical)')
    c = sub.add_parser('cycle')
    cuts(c)
    model_opts(c)
    c.add_argument('--n', type=int, required=True)
    c.add_argument('--p-record', type=float, default=0.3)
    c.add_argument('--t-window', type=float, default=2.5, help='the cut within this many s behind the edit')
    m = sub.add_parser('aim')
    cuts(m)
    model_opts(m)
    m.add_argument('--n', type=int, required=True)
    m.add_argument('--kind', choices=('entry', 'record'), required=True)
    m.add_argument('--ops', help='the save steps aimed at (default entry: entry; record: '
                   'spre,serase,pages,header,preprogram,erase)')
    m.add_argument('--weights', help='the steps with weights instead of --ops, e.g. header:40,erase:30,pages:15,'
                   'preprogram:15')
    m.add_argument('--no-aim-reerase', dest='aim_reerase', action='store_false', help='do not aim a cut behind a '
                   'pages cut at the erase before reuse')
    k = sub.add_parser('calib')
    cuts(k)
    model_opts(k)
    k.add_argument('--kind', choices=('entry', 'record'), required=True)
    k.add_argument('--from', dest='t_from', type=float, default=1.9, help='s behind the drain of the edit (a record\'s '
                   'last NV store is --nv-record later, about 0.13 s; an entry\'s --nv-entry)')
    k.add_argument('--to', dest='t_to', type=float, default=2.4)
    k.add_argument('--step', type=float, default=0.005)
    k.add_argument('--repeat', type=int, default=1)
    k.add_argument('--steps', help='the steps given directly instead of --from / --to / --step: s, comma-separated, '
                   'each a time or FROM:TO:STEP (e.g. 2.000:2.300:0.005)')
    h = sub.add_parser('holdup')
    common(h)
    h.add_argument('--t-ms', default='0,2,5,10,20,30,50', help='the hold-up times (J2-18 low to the cut)')
    h.add_argument('--repeat', type=int, default=3)
    h.add_argument('--prog-a', type=int, default=10)
    h.add_argument('--prog-b', type=int, default=11)
    h.add_argument('--edit-a', help='edit A as a raw MIDI file instead of program change A (e.g. one that dirties '
                   'both windows)')
    h.add_argument('--edit-b')
    h.add_argument('--t-pending', type=float, default=0.5, help='s from the edit to J2-18 low (under T_QUIET 2 s)')
    h.add_argument('--no-raw', dest='raw', action='store_false', help='skip the raw residue read back')
    h.add_argument('--tol-ms', type=float, default=0.25, help='a cut later than T + this is counted as late')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        return selftest()
    if a.cmd == 'replay':
        return replay_dirs(a.dirs)
    if a.cmd == 'model':
        return model_report(a)
    if a.cmd == 'syx-ab':
        return syx_ab(a)
    if a.cmd == 'judge':
        if any(re.fullmatch(r'hold\d{4}', x) for x in os.listdir(a.dir)):
            return judge_holdup(a.dir)[1]
        r = judge(a.dir, model_of(a), a.rule, a.reuse)
        print_calib(a.dir)
        return r
    if a.cmd == 'supply':
        sup = Supply(a.port)
        w = a.what
        if w[0] in ('volt', 'curr'):
            print(sup.cmd(w[0], int(round(float(w[1]) * 10))))
        else:
            print(sup.cmd(w[0]))
        return 0
    if getattr(a, 'cheap', False):
        a.partial = a.skip_recovered = True
    a.vivado_path = vivado_path(a)                          # refused here, before the Pi or the board is touched
    os.makedirs(a.dir, exist_ok=True)
    a.session = None
    if not a.one_shot:
        t0 = time.time()
        a.session = VivadoSession(vivado_session_cmd(a.vivado_path), open(os.path.join(a.dir, 'vivado.log'), 'a'))
        print('s5cut: the Vivado session ready in %.1f s' % (time.time() - t0))
    pi = pi_link(a, os.path.join(a.dir, 'pi.log'))
    print('s5cut: the Pi: %s' % pi.hello)
    try:
        return dict(cycle=cycle, aim=aim, calib=calib, holdup=holdup)[a.cmd](a, pi)
    finally:
        pi.close()
        if a.session:
            a.session.close()
            if a.session.times:
                for k in ('open', 'core', 'read'):
                    v = [t[k] for t in a.session.times]
                    print('s5cut: the session\'s readbacks: %s %d-%d ms (mean %d)' % (k, min(v), max(v),
                                                                                   sum(v) // len(v)))
        print('s5cut: the board is left OFF (the Pi switched it off at the last step / on quit)')

if __name__ == '__main__':
    sys.exit(main())
