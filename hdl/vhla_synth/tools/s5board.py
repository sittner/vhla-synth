#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The board gate of the full design (hdl/vhla_synth/README.md 9): the D-550's firmware running on the board, judged
against the emulator (where that is exact) and against the chain's reference fed with the design's own writes. Run
with the TE0890 attached, the MIDI adapter on J2-1 / J2-2 (31 250 baud:
the host plays MIDI IN / OUT), a second USB-serial adapter's RXD on J9-5 (the debug port, 921 600 baud, test only) and
the configuration flash's data area holding the full design's images (the Makefile's flash-data). OUT below is the
Makefile's S5_OUT. Built on boardflash.py (the load, the reboot from the flash, the flash helpers).

  s5board.py gate --port P --dbg D [--eprom IMAGE] [--tone TONE] [--flash]
      0. the build in OUT (build_id.txt, the bitstream): what the result is attributed to
      1. the debug port captured from before the bitstream is loaded into the FPGA's RAM (--flash: from before a reboot
         from the flash instead; a failed load or reboot stops the gate: nothing judged); the firmware's START must
         carry the build's identity, else the gate stops. The gate writes nothing into the flash
      2. the session (SESSION below: a patch request, notes on the power-on patch, a patch change, notes, our HELLO
         behind the last quiet point), the MIDI OUT bytes read at the adapter; then the checks (CHECKS: the emulator
         run of the design's own MIDI IN, its bytes at the crystal cycles the debug port saw them, on IMAGE: the EPROM
         image the board's flash holds, default the stock v1.02, and from TONE, the tone RAM image it starts from; the
         chain's reference on the design's writes; the firmware check: the board's answer to HELLO as the reference's)
  s5board.py failboots --port P --dbg D [--eprom IMAGE]
      the failure boots (stage 1's failure images: MIDI OUT's F0 7D 42 0n F7; n = 3, 7, 6, 3 all end in the loader,
      which sends it once on entry), then the full design's flash_data written back and verified, a reboot, the power-on part
      of the checks again. This erases and programs the flash's data sectors
  s5board.py play --port P [--smf FILE.mid]
      the listening test (README 9.3): a patch change and a few notes (or a standard MIDI file), with what the LCD shows
  s5board.py selftest [--si1 IMAGE] [--ram-cap DBG] [--flash-cap DBG] [--timing]   the firmware chain on the emulator
      against itself and the session's timing on two stored captures replayed by a fake port, no board (selftest())
  s5board.py judge DBGFILE MIDIOUTFILE [--eprom IMAGE] [--tone TONE]   the checks on a session captured before (files
      a gate run keeps); a capture without HELLO (recorded before it was in the session) is judged without the
      firmware check, which then says that the firmware is not proved
"""
import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import d550load  # noqa: E402
import s5dbg  # noqa: E402
import s5port  # noqa: E402
import s5ref  # noqa: E402


# the build's folders: the Makefile's S5_OUT / S1_OUT (exported; its OUT_ROOT, default build/out), so a run by hand
# without them looks where a build without a local setting writes
OUT = os.environ.get('S5_OUT') or os.path.join(s5ref.local_place('OUT_ROOT', os.path.join('build', 'out')), 'vhla_synth')
S1OUT = os.environ.get('S1_OUT') or os.path.join(s5ref.local_place('OUT_ROOT', os.path.join('build', 'out')), 'stage1')
TONE = os.path.join(ROOT, 'build', 'boot', 's5_tone.bin')
DBG_BAUD = 921600
# the session (seconds behind the firmware's START): (time, bytes, what); quiet points (time, name) at which the state
# is compared: each at least QUIET_MIN behind the input before it (a message shows for 1.5 s; the envelopes have ended)
RQ1 = bytes.fromhex('F0 41 00 14 11 00 03 00 00 00 40 3D F7')   # the temporary area's patch block: answered by DT1
# which firmware runs: our run-time HELLO (docs/system.md 7.4.2; the loader's format, d550load.py): the patched firmware
# SI1 answers it with its version text at once (fw/patches/README.md: HELLO answered by the firmware, not through the
# flash CPU's channel); the stock firmware drops a message whose first header byte is not 41H and sends nothing. It
# comes behind the last quiet point (and every input lags, never leads, its planned time): it cannot move a quiet point's
# state
HELLO = d550load.request(1, d550load.C_HELLO, want=2)
SESSION = [
    (3.20, RQ1, 'RQ1: the patch block of the temporary area (answered with DT1)'),
    (3.80, bytes.fromhex('90 3C 64'), 'note on C4 (patch I-11: an upper synth tone, a lower PCM tone)'),
    (3.90, bytes.fromhex('90 40 64'), 'note on E4'),
    (4.00, bytes.fromhex('90 43 64'), 'note on G4'),
    (5.00, bytes.fromhex('80 3C 00 80 40 00 80 43 00'), 'the three notes off'),
    (8.50, bytes.fromhex('C0 0A'), 'program change 11: patch I-23'),
    (9.50, bytes.fromhex('90 30 70'), 'note on C3'),
    (9.60, bytes.fromhex('90 3C 70'), 'note on C4'),
    (10.60, bytes.fromhex('80 30 00 80 3C 00'), 'the notes off'),
    (13.70, bytes.fromhex('C0 00'), 'program change 1: patch I-11 back (the battery RAM keeps the selection)'),
    (15.00, HELLO, 'HELLO: the patched firmware answers with its version, the stock firmware does not answer'),
]
QUIET = [(3.10, 'quiet point 1'), (8.40, 'quiet point 2'), (13.50, 'quiet point 3')]
# the quiet points are timed from the firmware's START, the session's MIDI from the arrival of START at the host
# (StartWatch): a late session moves the input towards (or past) a quiet point. The judge measures each quiet point's
# distance to the last MIDI IN byte before it (the debug stream's MRX records) and does not judge a quiet point nearer
# than this: void; the session itself stops at once when it cannot keep the plan's bound (LATE_MAX, below)
QUIET_MIN = 1.5
VOID = 'void, not judged'
PRECOND = 'precondition not met'                    # the board's stored patch selection is not the reference's
# the firmware writes the selected patch into the tone RAM (T1:BF10) and the flash CPU saves it 2 s after the last
# write (fw/flash/fcpu.h T_QUIET), so the board keeps it across runs: the session ends on the patch it began with
# (I-11, the build's tone RAM build/boot/s5_tone.bin, which the emulator starts from) and lasts until that save is done
SESSION_END = 17.0
# the LA32 registers whose values the firmware recomputes from time-driven sources in every pass (PITCH, the SMOOTH
# targets: s5ref.LA32_TIMED names the code): their state at a quiet point is up to timing
LA32_TIMED = s5ref.LA32_TIMED


# ---- capture ----------------------------------------------------------------------------------------------------------
class Capture(threading.Thread):
    """a port's bytes, read in its own thread from before the load or reboot begins; every piece stamped with the host's
    time.monotonic() at its arrival (s5port.read_stamped: the ssh bridge's reader stamps what ssh delivers). data: the
    bytes; marks: (end offset in data, arrival) per piece, in order (the bytes are added before their mark: a reader
    that takes a mark finds its bytes)"""
    def __init__(self, port, baud):
        super().__init__(daemon=True)
        self.s = s5port.open_port(port, baud, timeout=0.05)
        self.s.reset_input_buffer()
        self.data = bytearray()
        self.marks = []
        self.stop = threading.Event()

    def run(self):
        while not self.stop.is_set():
            for t, d in s5port.read_stamped(self.s, 65536):
                self.data += d
                self.marks.append((len(self.data), t))
        self.s.close()


def late_bound(session=SESSION, quiet=QUIET, qmin=QUIET_MIN):
    """how late (s) the session may come against its plan, every message equally late: the least lateness at which a
    byte of the plan (at its stop bit, 320 us a byte at 31 250 baud) enters the QUIET_MIN window ahead of a quiet point.
    The session's input lags its plan, never leads it, so this one bound covers every quiet point"""
    return min(tq - qmin - (t + 320e-6 * (i + 1)) for t, b, _ in session for i in range(len(b)) for tq, n in quiet
               if t + 320e-6 * (i + 1) < tq - qmin)


# the plan's own bound: the notes off at 10.60 s (six bytes, the last stop bit at 10.602 s) reach quiet point 3's window
# (12.0 .. 13.5 s) at 1.398 s late; the session after a RAM load came 0.86 s late, after a reboot 4.19 s (README 6.4a)
LATE_MAX = late_bound()


class StartWatch:
    """the session's START in the debug capture, and the session's time base.
    Which START: the firmware's (boot 0) that follows the boot ROM's (boot 1) with no START between, both in bytes that
    arrived after the load or reboot began (t_go). The build identity cannot tell (a reboot from the same flash, a retry
    of the same bitstream: the old design carries the same); the stream's order and the load's progress can: a design
    configures with the boot ROM's START first, and before t_go the new design does not exist. Bytes that arrived
    before t_go are not decoded (a stale pair there is never seen); the pieces are decoded as they arrive (s5dbg.Stream:
    no decode of the whole capture per look).
    The base: START is the CPU-relative time 0 (rst's end, N_RST cycles ahead of the CPU). A piece that arrived at t
    holding START or records behind it was made no earlier than the last of them (its board time x): START's host time
    is at most t - x, the link's latency and the FIFO's wait only make it later. t0 = the least of these over the pieces
    seen up to the first message (frozen there: one base for the whole session). The session's events are planned at
    t0 + their time; what remains is the link's own latency, not the load tool's or the host's look"""
    def __init__(self, cap, t_go):
        self.cap, self.t_go = cap, t_go
        self.k = 0                                   # the next mark to look at
        self.dec = None
        self.boot = self.start = None
        self.t_arr = self.t_seen = self.t0 = None
        self.pieces = 0
        self.frozen = False
        self.later = []                              # STARTs behind the session's (the design started again)

    def poll(self):
        marks, data = self.cap.marks, self.cap.data
        n = len(marks)
        while self.k < n:
            end, t = marks[self.k]
            if self.dec is None:
                if t < self.t_go:
                    self.k += 1
                    continue
                self.dec = s5dbg.Stream(marks[self.k - 1][0] if self.k else 0, {'START', 'EPOCH'})
            recs, _ = self.dec.feed(data, end)
            self.k += 1
            x = None
            for r in recs:
                if r.kind == 'START':
                    if self.start is not None:
                        self.later.append(r)
                    elif r.boot:
                        self.boot = r
                    elif self.boot is not None:
                        self.start, self.t_arr, x = r, t, -s5ref.N_RST / 12e6
                elif self.start is not None and not self.later and s5dbg.TYPES[s5dbg.BYNAME[r.kind]][3]:
                    x = s5ref.design_xtal(r) / 12e6
            if x is not None and not self.frozen:
                self.t0 = t - x if self.t0 is None else min(self.t0, t - x)
                self.pieces += 1
        if self.start is not None and self.t_seen is None:
            self.t_seen = time.monotonic()
        return self.start


class Loader(threading.Thread):
    """the load or the reboot (a call that returns when its tool has ended) in its own thread: the session does not
    wait for it. ok: True / False when it has ended (a sys.exit in the call: False, its text in err)"""
    def __init__(self, fn):
        super().__init__(daemon=True)
        self.fn, self.ok, self.err, self.done_at = fn, None, None, None

    def run(self):
        try:
            self.ok = bool(self.fn())
        except SystemExit as e:
            self.ok, self.err = False, str(e.code)
        except Exception as e:                           # noqa: BLE001
            self.ok, self.err = False, repr(e)
        self.done_at = time.monotonic()


def session(watch, mw, loader, session=SESSION, end=SESSION_END, bound=LATE_MAX, wait=12.0):
    """the session's MIDI written to mw at the planned times against START's arrival (watch); loader: the load or the
    reboot, running. Returns a dict: start (the START record, None when none came within `wait` s of the loader's end
    or the loader failed), late (per message sent: s behind its planned time when the write had returned), void (the
    text when a message could not leave within `bound` of its plan: the session stopped there, nothing more sent)"""
    res = dict(start=None, late=[], void=None)
    while watch.poll() is None:
        if loader.ok is False or (loader.done_at is not None and time.monotonic() - loader.done_at > wait):
            return res
        time.sleep(0.005)
    res['start'] = watch.start
    for t, b, what in session:
        while True:
            if not watch.frozen:
                watch.poll()
            now = time.monotonic()
            due = watch.t0 + t
            if now >= due:
                break
            time.sleep(min(0.002, due - now))
        if now - due >= bound:
            res['void_late'], res['void_t'] = now - due, t
            res['void'] = (f'"{what}" ({t:.2f} s) could not leave before {now - due:+.3f} s against its plan, the bound '
                           f'{bound:.3f} s (QUIET_MIN and the plan: late_bound); START was seen '
                           f'{watch.t_seen - watch.t_arr:.3f} s after its arrival')
            return res
        watch.frozen = True
        mw.write(b)
        mw.flush()
        res['late'].append(time.monotonic() - due)
    while time.monotonic() < watch.t0 + end:
        time.sleep(0.05)
    return res


# ---- the checks -------------------------------------------------------------------------------------------------------
def state_at(events, t):
    """the LA32 register words (low byte latch applied), the reverb steps' words, the chorus registers, the screen, the
    LEDs (P0.0-2 where outputs) as they stand at crystal cycle t"""
    la, latch, rv, ch, sel, hi, led = {}, 0xFF, {}, {}, 0, 0, None
    lcd = []
    for k, tt, f in events:
        if tt > t:
            break
        if k == 'LA32':
            o, v = f
            if o >= 0x1C0:
                la[o] = v
            elif o % 2 == 0:
                latch = v
            else:
                la[o >> 1] = v << 8 | latch
        elif k == 'RVW':
            rv[f[0]] = (f[1], f[2])
        elif k == 'CHO':
            a, v = f
            if a == 7:
                sel = v
            elif a == 0:
                hi = v & 15
            elif a == 1:
                ch[sel] = hi << 8 | v
        elif k == 'LCD':
            lcd.append((k, tt, f))
        elif k == 'P0':
            led = f[0] & 7
    return la, rv, ch, s5ref.screen(lcd), led


def quiet_distances(mrx, session=SESSION, quiet=QUIET):
    """per quiet point: (time, name, the last MIDI IN byte's time before it or None, its distance in s or None); and how
    late the session's first byte came against its planned time (s; None without MIDI IN). Times CPU-relative, s"""
    ts = [t / 12e6 for t, b, fe in mrx]
    out = []
    for tq, name in quiet:
        before = [t for t in ts if t <= tq]
        out.append((tq, name, before[-1] if before else None, tq - before[-1] if before else None))
    return out, (ts[0] - session[0][0] if ts else None)


def firmware_check(check, mrx, ad, mtx, emu_mo, eprom, dmg=(), njt=''):
    """the firmware: the board's answer to the session's HELLO (ad: at the adapter, mtx: on TxD) against the reference's
    (emu_mo: the emulator on `eprom`). mrx: the MIDI IN bytes the design received; without a HELLO in them no check is
    made: the firmware is not proved"""
    if HELLO not in bytes(mrx):
        print('  the firmware: no HELLO in this session\'s MIDI IN: the firmware is not proved (no check made; the '
              f'reference ran {s5ref.image_id(eprom)})', flush=True)
        return
    a_ad, _ = s5ref.split_ours(ad)
    a_tx, _ = s5ref.split_ours(mtx)
    a_em, _ = s5ref.split_ours(emu_mo)

    def say(msgs):
        if not msgs:
            return 'no answer'
        out = []
        for m in msgs:
            p = d550load.parse_answer(m, full=True)
            out.append(f'RESULT {p[2]:02X}H "{p[4].decode("latin-1").rstrip()}"' if p and p[1] == d550load.C_HELLO
                       else f'a message of ours that is no valid HELLO answer ({m[:20].hex(" ")})')
        return '; '.join(out)
    same = a_ad == a_em and a_tx == a_em
    if same and not a_em:
        text = f'stock firmware: no answer expected, none came (the reference ran {s5ref.image_id(eprom)})'
    elif same:
        text = f'the HELLO answer {say(a_em)} at the adapter and on TxD, as the reference\'s ({s5ref.image_id(eprom)})'
    else:
        text = (f'the HELLO answer DIFFERS: the board {say(a_ad)} at the adapter, {say(a_tx)} on TxD; the reference '
                f'({s5ref.image_id(eprom)}) {say(a_em)}: the board holds another firmware than the reference ran')
    check(not dmg and same, 'the firmware: HELLO answer as the reference\'s: ' + text + njt)


def checks(recs, midi_out, check, quick=False, data=b'', errs=(), eprom=None, tone=TONE, out=None):
    """CHECKS, in this order. eprom: the EPROM image the board's flash holds (the reference's: s5ref.emulator's
    default, the stock image, when None); tone: the tone RAM image the board starts from"""
    eprom = eprom or s5ref.EPROM
    run = s5ref.last_run(recs)
    if run is None:
        check(False, 'the firmware\'s run: no START with boot 0 in the debug stream')
        return
    # the link (the adapter, the host) can lose, add or change bytes: what it damaged is not the design's, and nothing
    # behind it can be judged (README 6.2)
    dmg = s5dbg.damage(data, recs, errs, run)
    until = dmg[0][0] if dmg else None
    t_bad = dmg[0][1] * 375 - s5ref.N_RST if dmg else None
    # the FIFO's own fill mark (docs/system.md 6.0.2: 4 KiB drop nothing below a fill of 4 066)
    fills = [r.hw for r in run if r.kind == 'FILL']
    check(bool(fills) and fills[-1] <= s5dbg.FIFO - s5dbg.LONGEST,
          f'the debug FIFO\'s fill mark {fills[-1] if fills else "missing"} bytes (at most {s5dbg.FIFO - s5dbg.LONGEST} '
          f'of {s5dbg.FIFO}: no record can have been dropped for room)')
    check(not any(r.kind == 'OVF' for r in recs) and not dmg,
          f'the debug stream: no record lost ({[r.lost for r in recs if r.kind == "OVF"]}), the capture complete '
          f'(the link\'s damage: {len(dmg)}' + ('' if not dmg else
          f'; first at {dmg[0][1] / 32000:.3f} s (frame {dmg[0][1]}): ' + '; '.join(t for p, f, t in dmg[:3])) + ')')
    nj = lambda t: t_bad is not None and t_bad <= t
    njt = (f': not judged, the capture is damaged at {dmg[0][1] / 32000:.3f} s' if dmg else '')
    dev = s5ref.design_events(run)
    mrx = [(s5ref.design_xtal(r), r.data, r.ferr) for r in run if r.kind == 'MRX']
    last = max((r.frame for r in run if s5dbg.TYPES[s5dbg.BYNAME[r.kind]][3]), default=0)
    secs = (last + 1) / 32000 + 0.05
    emu_lines, emu_mo = s5ref.emulator(secs, midi=mrx, tone=tone if tone and os.path.exists(tone) else None,
                                       eprom=eprom)
    emu = s5ref.emu_events(emu_lines)
    x = lambda s: int(s * 12e6)
    qd, late = quiet_distances(mrx)
    if out is not None:
        out.update(late=late, qd=qd)
    print(f'  the session\'s MIDI IN: {len(mrx)} bytes' + ('' if late is None else
          f', the first {late:+.3f} s against its planned {SESSION[0][0]:.2f} s (at the design, against START)') + '; ' +
          '; '.join(f'{n} ({tq} s): ' + ('no MIDI before it' if d is None else f'{d:.3f} s behind the last byte')
                    for tq, n, t, d in qd), flush=True)
    # the precondition: the board starts where the reference starts. The board's battery RAM is the flash's and keeps
    # the last selected patch; the emulator starts from the build's tone RAM (START_PATCH). Read at quiet point 1,
    # before any input: another patch name there is the board's stored state, and everything that follows the patch
    # (screen, registers, tone RAM writes, MIDI OUT) differs with it. The session ends by selecting START_PATCH again
    tq0 = QUIET[0][0]
    if tq0 <= secs and not nj(x(tq0)):
        p1, p2 = state_at(dev, x(tq0))[3][0][:4].strip(), state_at(emu, x(tq0))[3][0][:4].strip()
        if p1 != p2 and re.fullmatch(r'[IC]-\d\d', p1) and re.fullmatch(r'[IC]-\d\d', p2):
            if out is not None:
                out['start_patch'] = (p1, p2)
            print(f'  {PRECOND}: the board started on patch {p1}, the reference starts on {p2} (the battery RAM keeps '
                  f'the last selection): the checks that follow the patch will differ; the session ends by selecting '
                  f'{p2}, so the next session starts as the reference', flush=True)
    # the power-on (the first 0.4 s, before any input): the chorus set-up's writes and the LCD's init bytes
    pc = lambda ev, k: [e[2] for e in ev if e[0] == k and e[1] < x(0.4)]
    check(not nj(x(0.4)) and pc(dev, 'CHO') == pc(emu, 'CHO') and pc(dev, 'LCD') == pc(emu, 'LCD') and
          len(pc(emu, 'CHO')) > 0,
          f"the firmware's power-on: the chorus set-up and the LCD's init: {len(pc(dev, 'CHO'))} chorus writes and "
          f"{len(pc(dev, 'LCD'))} LCD bytes in the first 0.4 s, the emulator {len(pc(emu, 'CHO'))} and "
          f"{len(pc(emu, 'LCD'))}" + (njt if nj(x(0.4)) else ''))
    for qi, (tq, name) in enumerate(QUIET):
        if quick and qi > 0:
            break
        if tq > secs:
            check(False, f'{name} ({tq} s): the run ended at {secs:.2f} s')
            continue
        if nj(x(tq)):
            for what in (f'the LCD at {name} ({tq} s)', f'the LEDs at {name}', f'the chips\' registers at {name}'):
                check(False, what + njt)
            continue
        dq = qd[qi][3]
        if dq is not None and dq < QUIET_MIN:
            # the input came too near: the state there is not the end of the event-driven work, and a comparison
            # would judge the timing (README 6.4); not a verdict on the design (the host's timing)
            why = (f': {VOID}: the last MIDI IN byte came {dq:.3f} s before it (at {qd[qi][2]:.3f} s), under the '
                   f'session\'s {QUIET_MIN} s; the session started {late:+.3f} s against its plan (at the design, '
                   f'against START): the capture is void at this point')
            for what in (f'the LCD at {name} ({tq} s)', f'the LEDs at {name}', f'the chips\' registers at {name}'):
                check(False, what + why)
            continue
        la1, rv1, ch1, sc1, led1 = state_at(dev, x(tq))
        la2, rv2, ch2, sc2, led2 = state_at(emu, x(tq))
        check(sc1 == sc2, f'the LCD at {name} ({tq} s): design |{sc1[0]}| |{sc1[1]}|, emulator |{sc2[0]}| |{sc2[1]}|')
        check(led1 == led2, f'the LEDs at {name}: design {led1}, emulator {led2} (bit 0 CHASE, 1 MONO, 2 MIDI)')
        dl = sorted(k for k in set(la1) | set(la2) if la1.get(k) != la2.get(k) and k not in LA32_TIMED)
        dr = sorted(k for k in set(rv1) | set(rv2) if rv1.get(k) != rv2.get(k))
        dc = sorted(k for k in set(ch1) | set(ch2) if ch1.get(k) != ch2.get(k))
        check(not dl and not dr and not dc,
              f'the chips\' registers at {name}: LA32 {len(la1)} (without the time-sampled {len(LA32_TIMED)}), reverb '
              f'{len(rv1)} steps, chorus {len(ch1)} registers equal to the emulator\'s' +
              ('' if not (dl or dr or dc) else f'; differ: LA32 {[hex(k) for k in dl[:6]]}, reverb '
                                               f'{[hex(k) for k in dr[:6]]}, chorus {[hex(k) for k in dc[:6]]}'))
    if not quick:
        mtx = bytes(r.data for r in run if r.kind == 'MTX')
        # the adapter listened from before the reboot: the pin floats while the FPGA configures (PUDC_B high: no
        # pull-ups), so what came before the first F0H is not the firmware's
        ad = bytes(midi_out)[bytes(midi_out).find(0xF0):] if midi_out is not None and 0xF0 in midi_out else b''
        # our own exclusive messages (the HELLO answer) are the firmware check's; MIDI OUT is the rest
        o_ad, r_ad = s5ref.split_ours(ad)
        o_tx, r_tx = s5ref.split_ours(mtx)
        o_em, r_em = s5ref.split_ours(emu_mo)
        n_ours = len(o_ad) + len(o_tx) + len(o_em)
        check(not dmg and r_ad == r_em and r_tx == r_em,
              f'MIDI OUT: {len(r_ad)} bytes at the adapter from the first F0H, {len(r_tx)} on TxD (the debug port), the '
              f'emulator {len(r_em)}: {"equal" if r_ad == r_em and r_tx == r_em else "DIFFER"} '
              f'({r_em[:12].hex(" ")} ...)' +
              (f' (our exclusive messages apart: {len(o_ad)} / {len(o_tx)} / {len(o_em)}, the firmware check)'
               if n_ours else '') + njt)
        nv1 = [e[2] for e in dev if e[0] == 'NV']
        nv2 = [e[2] for e in emu if e[0] == 'NV' and e[1] <= x(secs - 0.05)]
        check(not dmg and nv1 == nv2, (f'the tone RAM writes: {len(nv1)} of the design, {len(nv2)} of the emulator, '
              f'equal as a sequence' if nv1 == nv2 else f'the tone RAM writes differ: {len(nv1)} / {len(nv2)}') + njt)
        firmware_check(check, bytes(r.data for r in run if r.kind == 'MRX'), ad, mtx, emu_mo, eprom, dmg, njt)
    # the audio: exact against the chain's reference fed with the design's writes
    s5ref.judge_blocks(run, check, until=until)
    # up to timing: the sequences per device and their times (printed, not judged)
    info = lambda ok, text: print(f'  info: {text}')
    s5ref.compare_sequences(dev, [e for e in emu if e[1] <= x(secs - 0.05)], info,
                            ('LA32', 'RVW', 'CHO', 'LCD', 'NV', 'P0'), prefix=False)


def judge_files(dbgfile, mofile, quick=False, eprom=None, tone=TONE, out=None):
    """the checks on a captured session; eprom / tone: what the board's flash holds (checks()). Returns (all passed,
    [the first failing check's text]); out (a dict): gets the session's delay at the design (late) and the quiet
    points' distances (qd: quiet_distances)"""
    eprom = eprom or s5ref.EPROM
    n = [0, 0]
    first_fail = []

    def check(cond, text):
        n[1] += 1
        n[0] += bool(cond)
        if not cond and not first_fail:
            first_fail.append(text)
        print(f'  {"pass" if cond else "FAIL"}: {text}', flush=True)
    out = {} if out is None else out
    data = open(dbgfile, 'rb').read()
    recs, errs = s5dbg.decode(data)
    first = next((r.pos for r in recs if r.kind == 'START'), len(data))
    print(f'  the debug stream: {len(recs)} records; {sum(1 for p, e in errs if p < first)} decode errors before the '
          f'first START (the configuration\'s pin noise: expected), {sum(1 for p, e in errs if p >= first)} behind it')
    print(f'  the reference: the emulator on {s5ref.image_id(eprom)}, the tone RAM '
          f'{os.path.relpath(tone, ROOT) if tone and os.path.exists(tone) else "none (all FFH)"}', flush=True)
    checks(recs, open(mofile, 'rb').read() if mofile and os.path.exists(mofile) else None, check, quick, data, errs,
           eprom=eprom, tone=tone, out=out)
    print(f's5board: {n[0]} / {n[1]} checks passed' + (f' (a quiet point {VOID}: the capture is void, not a verdict on '
          f'the design)' if first_fail and VOID in first_fail[0] else '') +
          (f' ({PRECOND}: the board started on patch {out["start_patch"][0]}, not {out["start_patch"][1]}; not a '
           f'verdict on the design)' if first_fail and out and out.get('start_patch') else ''))
    out['count'] = n
    return n[0] == n[1], first_fail


# ---- the self-test (no board) -----------------------------------------------------------------------------------------
def session_midi(session, late=0.0):
    """the session's MIDI IN as the emulator takes it: [(CPU-relative crystal cycle, byte, ferr)], each message at its
    planned time + late, its bytes 320 us apart (31 250 baud)"""
    return [(int((t + late) * 12e6) + 3840 * i, x, 0) for t, b, _ in session for i, x in enumerate(b)]


def selftest(si1, ram_cap, flash_cap, timing_only=False):
    """the gate's firmware chain without the board (make check-s5board): the emulator against itself on both images.
    1. the HELLO moves nothing the 19 checks compare: per image, the reference of the session with HELLO against the one
       without (every event before HELLO's first byte equal; the state at the quiet points, the power-on, MIDI OUT
       without our messages and the tone RAM writes over the whole session equal)
    2. the firmware check on the emulator's own MIDI OUT as the 'board': each image against itself passes (stock: no
       answer expected, none came; SI1: its version); each against the other fails; a planted wrong answer (one
       character of the version changed) fails; a session without HELLO makes no check
    3. the quiet points: the stored captures' delays (+0.86 s: none void; +4.19 s: quiet points 2 and 3 void)
    4. the session's time base on two stored captures replayed by a fake port (timing_tests; alone: timing_only)"""
    ok = [0, 0]

    def check(cond, text):
        ok[1] += 1
        ok[0] += bool(cond)
        print(f'  {"pass" if cond else "FAIL"}: {text}', flush=True)
    if timing_only:
        timing_tests(ram_cap, flash_cap, check)
        print(f's5board selftest (timing): {ok[0]} / {ok[1]} checks passed')
        return ok[0] == ok[1]
    x = lambda s: int(s * 12e6)
    secs = SESSION_END + 0.5
    tone = TONE if os.path.exists(TONE) else None
    without = [e for e in SESSION if e[1] != HELLO]
    t_hello = x(next(t for t, b, _ in SESSION if b == HELLO))
    out = {}
    for name, img in (('stock', s5ref.EPROM), ('SI1', si1)):
        runs = {}
        for k, ses in (('with', SESSION), ('without', without)):
            lines, mo = s5ref.emulator(secs, midi=session_midi(ses), tone=tone, eprom=img)
            runs[k] = (s5ref.emu_events(lines), mo)
        (ew, mw), (eo, mo) = runs['with'], runs['without']
        out[name] = mw
        check([e for e in ew if e[1] < t_hello] == [e for e in eo if e[1] < t_hello],
              f'{name}: the reference with HELLO equal to the one without up to HELLO\'s first byte '
              f'({sum(1 for e in eo if e[1] < t_hello)} events)')
        same_q = all(state_at(ew, x(tq)) == state_at(eo, x(tq)) for tq, n in QUIET)
        pc = lambda ev, k: [e[2] for e in ev if e[0] == k and e[1] < x(0.4)]
        nv = lambda ev: [e[2] for e in ev if e[0] == 'NV']
        rw, ro = s5ref.split_ours(mw)[1], s5ref.split_ours(mo)[1]
        check(same_q and pc(ew, 'CHO') == pc(eo, 'CHO') and pc(ew, 'LCD') == pc(eo, 'LCD') and rw == ro and
              nv(ew) == nv(eo),
              f'{name}: with HELLO the compared reference is unchanged: the state at the {len(QUIET)} quiet points, '
              f'the power-on, MIDI OUT without our messages ({len(rw)} / {len(ro)} bytes), the tone RAM writes '
              f'({len(nv(ew))} / {len(nv(eo))}); our messages: {len(s5ref.split_ours(mw)[0])}')
    hello_in = bytes(b for t, b, f in session_midi(SESSION))
    plain_in = bytes(b for t, b, f in session_midi(without))
    for board, ref, want in (('stock', 'stock', True), ('SI1', 'SI1', True), ('SI1', 'stock', False),
                             ('stock', 'SI1', False)):
        res = []
        firmware_check(lambda c, t: res.append((c, t)), hello_in, out[board], out[board], out[ref],
                       s5ref.EPROM if ref == 'stock' else si1)
        check(len(res) == 1 and res[0][0] == want, f'the firmware check, the board running {board}, the reference '
              f'{ref}: {"passes" if want else "fails"}: {res[0][1] if res else "no check made"}')
    ours, rest = s5ref.split_ours(out['SI1'])
    p = d550load.parse_answer(ours[0], full=True) if ours else None
    if p:
        bad = d550load.answer(p[0], p[1], p[2], p[3], p[4].replace(b'SI1', b'SI2'))
        planted = out['SI1'].replace(ours[0], bad)
        res = []
        firmware_check(lambda c, t: res.append((c, t)), hello_in, planted, planted, out['SI1'], si1)
        check(len(res) == 1 and not res[0][0] and 'DIFFERS' in res[0][1],
              f'a planted wrong answer ("SI2") against the SI1 reference fails: {res[0][1] if res else "no check made"}')
    else:
        check(False, 'the SI1 reference gave no answer to plant from')
    res = []
    firmware_check(lambda c, t: res.append((c, t)), plain_in, out['stock'], out['stock'], out['stock'], s5ref.EPROM)
    check(not res, 'a session without HELLO: no firmware check made (the line says the firmware is not proved)')
    for late, void in ((0.86, set()), (4.19, {'quiet point 2', 'quiet point 3'})):
        qd, lt = quiet_distances(session_midi(SESSION, late))
        got = {n for tq, n, t, d in qd if d is not None and d < QUIET_MIN}
        check(got == void, f'the session {late:+.2f} s late: void at {sorted(got) or "no quiet point"} '
              f'(distances {[None if d is None else round(d, 3) for tq, n, t, d in qd]})')
    timing_tests(ram_cap, flash_cap, check)
    print(f's5board selftest: {ok[0]} / {ok[1]} checks passed')
    return ok[0] == ok[1]


# ---- the session's timing without the board (selftest part 4) ---------------------------------------------------------
class FakeScene:
    """the board's side of a timing test: t_go (when the fake load or reboot began: the replayed stream's time 0) and
    how long that call lasts (load_s: from its begin)"""
    def __init__(self, load_s):
        self.load_s, self.t_go, self.dbg, self.midi = load_s, None, None, None

    def go(self):
        self.t_go = time.monotonic()
        time.sleep(self.load_s)
        return True


class FakeDbg:
    """the debug port replaying a stored capture: data[:pre_end] arrives at once (before the load), then the pieces
    [(end offset, arrival s behind t_go)]; a piece ending behind hold_from is handed to the reader hold_s later than its
    stamp (a reader that falls behind; its stamp stays the arrival). read_t: s5port's stamped pieces; read: the bytes"""
    def __init__(self, scene, data, pre_end, pieces, hold_from=None, hold_s=0.0, timeout=0.05):
        self.scene, self.data, self.pieces, self.timeout = scene, data, pieces, timeout
        self.hold_from, self.hold_s = hold_from, hold_s
        self.pre, self.i, self.off = pre_end, 0, 0

    def read_t(self, n=65536):
        out, t_end = [], time.monotonic() + self.timeout
        while not out:
            now = time.monotonic()
            if self.off < self.pre:
                e = min(self.pre, self.off + n)
                out.append((now, bytes(self.data[self.off:e])))
                self.off = e
                break
            if self.scene.t_go is not None and self.i < len(self.pieces):
                e, t = self.pieces[self.i]
                arr = self.scene.t_go + t
                hand = arr + (self.hold_s if self.hold_from is not None and e > self.hold_from else 0.0)
                if now >= hand:
                    e2 = min(e, self.off + n)
                    out.append((arr, bytes(self.data[self.off:e2])))
                    self.off = e2
                    if e2 == e:
                        self.i += 1
                    break
                wake = hand
            else:
                wake = t_end
            if now >= t_end:
                break
            time.sleep(max(0.0, min(wake, t_end) - now))
        return out

    def read(self, n=1):
        return b''.join(d for t, d in self.read_t(n))

    def reset_input_buffer(self):
        pass

    def close(self):
        pass


class FakeMidi:
    """the MIDI port: written messages kept with their time (log); a reading open gets nothing"""
    def __init__(self, timeout=0.05):
        self.log, self.timeout = [], timeout

    def write(self, b):
        self.log.append((time.monotonic(), bytes(b)))
        return len(b)

    def read(self, n=1):
        time.sleep(self.timeout or 0.05)
        return b''

    def read_t(self, n=65536):
        return [(time.monotonic(), d) for d in [self.read(n)] if d]

    def flush(self):
        pass

    def reset_input_buffer(self):
        pass

    def close(self):
        pass


def replay_pieces(data, nth=0, t_boot=0.5, lat=0.005, piece=0.002):
    """a stored capture as a link delivers it: from its nth boot ROM START (boot 1) on, each record made at the board
    time it carries (the boot run's from t_boot, the firmware's from its START, made 1 ms behind the boot run's last
    record), all arriving lat s behind the end of their `piece` s window. Returns (pre_end: the bytes before that START,
    arriving at once; [(end offset, arrival)], t_fw: when the firmware's START was made; its position)"""
    recs, _ = s5dbg.decode(bytes(data))
    i0 = [i for i, r in enumerate(recs) if r.kind == 'START' and r.boot][nth]
    pre_end = recs[i0].pos
    t = base = t_boot
    t_fw = pos_fw = None
    out, cur = [], None
    for r in recs[i0:]:
        if r.kind == 'START' and r is not recs[i0]:
            t = base = t + 0.001
            if not r.boot and t_fw is None:
                t_fw, pos_fw = base, r.pos
        elif s5dbg.TYPES[s5dbg.BYNAME[r.kind]][3]:
            t = base + r.xtal / 12e6
        w = int(t / piece)
        if cur is not None and w != cur[0]:
            out.append((cur[1], (cur[0] + 1) * piece + lat))
        cur = (w, r.pos + s5dbg.TYPES[s5dbg.BYNAME[r.kind]][1])
    out.append((cur[1], (cur[0] + 1) * piece + lat))
    return pre_end, out, t_fw, pos_fw


def timing_run(mod, data, pre_end, pieces, load_s, how='reboot', hold_from=None, hold_s=0.0, **kw):
    """mod's run_session (this module's, or another version of s5board for the comparison) against the fake board:
    s5port.open_port, the board module and OUT patched for the call, restored behind it. Returns (the scene, the
    MIDI log, run_session's result, the time from the fake call's begin to run_session's return)"""
    import argparse as ap
    import shutil
    import tempfile
    import types
    sc = FakeScene(load_s)
    sc.dbg = FakeDbg(sc, data, pre_end, pieces, hold_from, hold_s)
    sc.midi = FakeMidi()

    def fake_open(port, baud, timeout=None, read=True):
        return sc.dbg if port == 'fake:dbg' else (FakeMidi(timeout) if read else sc.midi)
    fb = types.ModuleType('board')
    fb.wait_hw = lambda: None
    fb.sh = lambda cmd, quiet=False: (sc.go(), (0, 'load: FPGA is configured'))[1]
    fb.reboot = sc.go
    keep_open, keep_board, keep_out = mod.s5port.open_port, sys.modules.get('board'), mod.OUT
    tmp = tempfile.mkdtemp(prefix='s5late-', dir=s5ref.scratch_dir())
    try:
        mod.s5port.open_port, sys.modules['board'], mod.OUT = fake_open, fb, tmp
        args = ap.Namespace(dbg='fake:dbg', port='fake:midi')
        res = mod.run_session(args, 'late', load='fake.bit' if how == 'load' else None, **kw)
        return sc, sc.midi.log, res, time.monotonic() - sc.t_go
    finally:
        mod.s5port.open_port, mod.OUT = keep_open, keep_out
        if keep_board is None:
            sys.modules.pop('board', None)
        else:
            sys.modules['board'] = keep_board
        shutil.rmtree(tmp)


def test_a(mod, flash_cap, check, lat=0.005, **kw):
    """(a) START arrives during a slow reboot that returns 4 s behind it: the first message must leave 3.20 s behind
    START's arrival (its making + the link's lat), not behind the call's return"""
    data = open(flash_cap, 'rb').read()
    pre, pcs, t_fw, _ = replay_pieces(data, 0, t_boot=0.46, lat=lat)
    sc, log, res, wall = timing_run(mod, data, pre, pcs, load_s=t_fw + 4.0, **kw)
    want = sc.t_go + t_fw + lat + SESSION[0][0]
    d = log[0][0] - want if log else None
    check(d is not None and -0.002 <= d < 0.03,
          f'(a) START arrives {t_fw + lat:.3f} s into a reboot that returns {t_fw + 4.0:.3f} s in: the first message '
          + ('was never sent' if d is None else f'left {d:+.3f} s against {SESSION[0][0]:.2f} s behind START\'s arrival')
          + ' (within 30 ms: planned from the arrival, not from the call\'s return)')
    return d


def timing_tests(ram_cap, flash_cap, check):
    """part 4: the session's time base on replayed captures, no board. (a) START during a slow reboot (test_a);
    (b) a stale START pair from before the load is ignored; (c) START reaches the session too late for the bound:
    VOID at once, nothing sent; (d) the RAM-load capture at real pace: every message within the bound"""
    mod = sys.modules[__name__]
    for f in (ram_cap, flash_cap):
        print(f'  the replayed capture {s5ref.image_id(f)}', flush=True)
    check(abs(LATE_MAX - 1.39808) < 1e-6, f'the bound from QUIET_MIN and the plan: {LATE_MAX:.5f} s (the notes off at '
          f'10.60 s, six bytes, reach quiet point 3\'s window 13.5 - {QUIET_MIN} s)')
    test_a(mod, flash_cap, check, n_events=1, end=SESSION[0][0] + 0.2)
    # (b): the flash capture's boot pair and 1 s of its firmware run, then the RAM-load capture from its boot START
    fl, ram = open(flash_cap, 'rb').read(), open(ram_cap, 'rb').read()
    recs, _ = s5dbg.decode(fl)
    fw = next(r for r in recs if r.kind == 'START' and not r.boot)
    stale_end = next(r.pos for r in recs if r.pos > fw.pos and r.kind == 'BLK' and r.k >= 31)
    rr, _ = s5dbg.decode(ram)
    boot = next(r for r in rr if r.kind == 'START' and r.boot)
    data = fl[:stale_end] + ram[boot.pos:]
    pre, pcs, t_fw, pos_fw = replay_pieces(data, 1, t_boot=1.0)
    sc, log, res, wall = timing_run(mod, data, pre, pcs, load_s=t_fw - 0.2, how='load', n_events=1,
                                    end=SESSION[0][0] + 0.2)
    st = res['start']
    d = log[0][0] - (sc.t_go + t_fw + 0.005 + SESSION[0][0]) if log else None
    check(st is not None and st.pos == pos_fw and d is not None and -0.002 <= d < 0.03,
          f'(b) a stale START pair ahead of the load (at bytes {fw.pos}, the run before) is ignored: the session\'s '
          f'START at byte {st.pos if st else None} (the new run\'s at {pos_fw}), the first message '
          + ('never sent' if d is None else f'{d:+.3f} s against its plan from the new START'))
    # (c): every piece from the firmware's START on reaches the reader 3.2 s + the bound + 0.3 s behind its arrival
    pre, pcs, t_fw, pos_fw = replay_pieces(fl, 0, t_boot=0.46)
    hold = SESSION[0][0] + LATE_MAX + 0.3
    sc, log, res, done = timing_run(mod, fl, pre, pcs, load_s=t_fw + 0.5, hold_from=pos_fw, hold_s=hold)
    w = res['watch']
    seen = (w.t_seen - sc.t_go) if w.t_seen else float('nan')
    check(res['void'] is not None and not log and done - seen < 0.3
          and abs(res['void_late'] - (hold - SESSION[0][0])) < 0.05,
          f'(c) START reaches the session {hold:.3f} s behind its arrival: VOID at once ({(done - seen) * 1e3:.0f} ms '
          f'from START\'s sight to the session\'s end), nothing sent ({len(log)} messages), the delay measured '
          f'{res.get("void_late", float("nan")):+.3f} s (expected {hold - SESSION[0][0]:+.3f} s): {res["void"]}')
    # (d): the RAM-load capture at real pace, the whole plan
    pre, pcs, t_fw, pos_fw = replay_pieces(ram, 0, t_boot=1.0)
    sc, log, res, wall = timing_run(mod, ram, pre, pcs, load_s=t_fw - 0.2, how='load', end=SESSION[-1][0] + 0.2)
    lt = [tw - (sc.t_go + t_fw + 0.005 + t) for (tw, b), (t, b2, w) in zip(log, SESSION)]
    w = res['watch']
    check(len(log) == len(SESSION) and all(0 <= x < LATE_MAX for x in lt) and abs(w.t0 - (sc.t_go + t_fw + 0.005)) < 0.003,
          f'(d) the RAM-load capture at real pace: {len(log)} of {len(SESSION)} messages, '
          f'{min(lt):+.3f} .. {max(lt):+.3f} s against their plan from START (the bound {LATE_MAX:.3f} s); the time base '
          f'{(w.t0 - sc.t_go - t_fw) * 1e3:+.1f} ms against START\'s making (the link\'s 5 ms) over {w.pieces} pieces')


# ---- the board --------------------------------------------------------------------------------------------------------
def build_id_expected():
    """(identity, bitstream sha) of the build in OUT: the identity `make bitfile` kept in
    build_id.txt, the bitstream as it is on the disk; exit when either is missing"""
    import boardflash as b1
    idf, bitf = os.path.join(OUT, 'build_id.txt'), os.path.join(OUT, 'vhla_synth_top.bit')
    if not (os.path.exists(idf) and os.path.exists(bitf)):
        sys.exit('s5board: no build in the output folder (build_id.txt, vhla_synth_top.bit): build the bitstream first '
                 '(make bitfile); nothing is judged')
    bid, bit = open(idf).read().strip(), b1.sha(bitf)
    return bid, bit


def run_session(a, tag, reboot=True, load=None, n_events=None, end=SESSION_END):
    """both ports captured (and the MIDI port open for writing) from before the load or reboot begins; the load of
    the bitstream `load` into the FPGA's RAM (else the reboot from the flash) in its own thread; the session timed from
    the arrival of its START (StartWatch); keeps the captures in OUT/<tag>.dbg / .midi and the debug capture's arrival
    stamps in OUT/<tag>.arr. n_events / end: the first messages and the session's length only (the self-test). Returns
    session()'s dict with dp, mp, loader (the Loader), watch, line (the delay line, printed)"""
    import boardflash as b1
    capd = Capture(a.dbg, DBG_BAUD)
    capm = Capture(a.port, 31250)
    mw = s5port.open_port(a.port, 31250, timeout=0.05, read=False)     # (the capture of this port reads it)
    capd.start(); capm.start()
    if load:
        what = 'load'

        def fn():
            b1.wait_hw()
            return b1.sh(f'make board-load S5_BIT={load}', quiet=True)[0] == 0
    elif reboot:
        what, fn = 'reboot', b1.reboot
    else:
        what, fn = 'start', lambda: True
    t_go = time.monotonic()
    watch = StartWatch(capd, t_go)
    ld = Loader(fn)
    ld.start()
    res = session(watch, mw, ld, SESSION[:n_events] if n_events else SESSION, end)
    ld.join()
    mw.close()
    capd.stop.set(); capm.stop.set()
    capd.join(); capm.join()
    os.makedirs(OUT, exist_ok=True)
    dp, mp = os.path.join(OUT, f'{tag}.dbg'), os.path.join(OUT, f'{tag}.midi')
    open(dp, 'wb').write(capd.data)
    # MIDI OUT: what the adapter received behind the firmware's START (the boot ROM sends nothing on a good boot)
    open(mp, 'wb').write(capm.data)
    with open(os.path.join(OUT, f'{tag}.arr'), 'w') as f:
        f.write(f'# {tag}.dbg: per piece read, its end offset and its arrival (s behind the {what}\'s begin)\n')
        f.writelines(f'{e} {t - t_go:.6f}\n' for e, t in capd.marks)
    res.update(dp=dp, mp=mp, loader=ld, watch=watch, line=None)
    w = watch
    if w.start is not None:
        ret = 'still running' if ld.done_at is None else f'returned at {ld.done_at - t_go:.3f} s'
        lt = res['late']
        res['line'] = (f'the session\'s delay: START arrived {w.t_arr - t_go:.3f} s after the {what} began (the {what} '
                       f'{ret}), seen {(w.t_seen - w.t_arr) * 1e3:.0f} ms after its arrival; the time base '
                       f'{(w.t0 - w.t_arr) * 1e3:+.1f} ms against that arrival ({w.pieces} pieces); ' +
                       (f'{len(lt)} messages left {min(lt):+.3f} .. {max(lt):+.3f} s against their plan' if lt else
                        'no message sent') + f' (bound {LATE_MAX:.3f} s)' +
                       (f'; VOID at once: {res["void"]}' if res['void'] else '') +
                       (f'; {len(w.later)} further START records behind it (the design started again)' if w.later else ''))
        print(f's5board: {res["line"]}', flush=True)
    return res


def failboots(a):
    import boardflash as b1
    lines, ok = [], True
    for img, n, what in b1.FAILS:
        if not flash(os.path.join(S1OUT, f'{img}.mcs')):
            lines.append(f'failure boot {img}: the flash write failed'); ok = False
            print(lines[-1], flush=True)
            continue
        b1.reboot()
        got = b1.listen(a.port)
        want = bytes([0xF0, 0x7D, 0x42, n, 0xF7])
        good = want in got
        ok &= good
        lines.append(f'failure boot {img} ({what}): MIDI OUT {got[:10].hex(" ")}, expected {want.hex(" ")}: '
                     f'{"PASS" if good else "FAIL"}')
        print(lines[-1], flush=True)
    good = flash(os.path.join(OUT, 'flash_data.mcs')) and flash(os.path.join(OUT, 'flash_data.mcs'), verify=True)
    ok &= good
    lines.append(f'the full design\'s flash_data written back and verified: {"PASS" if good else "FAIL"}')
    print(lines[-1], flush=True)
    return ok, lines


def flash(path, verify=False):
    import boardflash as b1
    b1.wait_hw()
    rc, out = b1.sh(f'make S5_FLASH_DATA={path} flash-{"verify" if verify else "data"}', quiet=True)
    if rc:                                               # a failed write is never silent: its output is kept and shown
        log = os.path.join(OUT, 'flash_fail.out')
        open(log, 'a').write(f'==== {time.strftime("%F %T")} {"verify" if verify else "program"} {path}: rc {rc}\n{out}\n')
        print(f's5board: flash {"verify" if verify else "write"} of {os.path.basename(path)} failed (rc {rc}; {log}): '
              + ' / '.join(out.strip().splitlines()[-4:])[:600], flush=True)
    return rc == 0


LINK_TRIES = 3


def judged_session(a, tag, bid, load=None, quick=False, out=None):
    """one session (the bitstream loaded into the FPGA's RAM, or a reboot from the flash) and its checks. A void
    capture is not a verdict on the design: one the link damaged, one whose session could not keep the plan's bound
    (stopped at once), one with a quiet point too near the input. Each is repeated, together at most LINK_TRIES
    sessions, and every attempt is printed; when every one was void the run ends VOID (all for timing, with each try's
    delay) or FAIL (the link). Returns (ok, lines); out (a dict): gets the judged session's checks (count: passed, all)."""
    lines, tries = [], []
    what = 'load' if load else 'reboot'
    for n in range(1, LINK_TRIES + 1):
        name = tag if n == 1 else f'{tag}{n}'
        r = run_session(a, name, load=load)
        if r['loader'].ok is False:
            sys.exit(f's5board: FAIL: the {what} failed ({r["loader"].err or "its tool failed"}); nothing judged')
        st = r['start']
        if st is None:
            sys.exit(f's5board: FAIL: no firmware START on the debug port within 12 s of the {what}\'s end (the debug '
                     'adapter, its port or the boot); nothing judged')
        if f'{st.build:08x}' != bid:
            sys.exit(f's5board: FAIL: the running design\'s build identity is {st.build:08x}, the build (build_id.txt) has '
                     f'{bid}; nothing judged')
        if n == 1:
            lines.append(f'build identity {st.build:08x} from the firmware run\'s START = the build (build_id.txt) (settings '
                         f'{st.settings:02X}H, rst ends {st.nrst})')
            print(lines[-1], flush=True)
        if r['void']:
            tries.append(('time', f'try {n}: stopped at once, the message of {r["void_t"]:.2f} s '
                                  f'{r["void_late"]:+.3f} s late (the host\'s sight)'))
            lines.append(f'{name} (attempt {n}): void, the session too late for the quiet points: {r["void"]}')
            print(f's5board: {lines[-1]}', flush=True)
            continue
        jo = {}
        ok, ff = judge_files(r['dp'], r['mp'], quick=quick, eprom=a.eprom, tone=a.tone, out=jo)
        if out is not None:
            out['count'] = jo['count']
        if not ok and VOID in ff[0]:
            # a quiet point too near the input: the host's or the link's timing, not the design
            tries.append(('time', f'try {n}: MIDI IN {jo["late"]:+.3f} s against the plan, quiet points ' +
                          ', '.join(f'{d:.3f}' for tq, nm, t, d in jo['qd'] if d is not None) + ' s behind the input'))
            lines.append(f'{name} (attempt {n}): void, a quiet point too near the input: {ff[0][:200]}')
            print(f's5board: {lines[-1]}', flush=True)
            continue
        if not ok and jo.get('start_patch') and not any(k == 'start' for k, t in tries):
            # the board's stored selection, not the design: the session has selected the reference's patch again, so
            # one more session tells. A second session that starts wrong too is a failure (the selection was not kept)
            tries.append(('start', f'try {n}: the board started on patch {jo["start_patch"][0]}'))
            lines.append(f'{name} (attempt {n}): {PRECOND}: the board started on patch {jo["start_patch"][0]}, the '
                         f'reference on {jo["start_patch"][1]}; not a verdict on the design, the next session starts '
                         f'on {jo["start_patch"][1]}')
            print(f's5board: {lines[-1]}', flush=True)
            continue
        if ok or 'the link\'s damage' not in ff[0]:
            lines.append(f'{name} (attempt {n}): {"PASS" if ok else "FAIL: " + ff[0]}')
            return ok, lines
        tries.append(('link', f'try {n}: damaged by the link'))
        lines.append(f'{name} (attempt {n}): void, the capture was damaged by the link: {ff[0][:160]}')
        print(f's5board: {lines[-1]}', flush=True)
    kinds = {k for k, t in tries}
    if kinds == {'time'}:
        lines.append(f'{tag}: VOID, not a verdict on the design: {LINK_TRIES} sessions in a row too late for the quiet '
                     f'points (bound {LATE_MAX:.3f} s): ' + '; '.join(t for k, t in tries))
    elif kinds == {'link'}:
        lines.append(f'{tag}: FAIL: {LINK_TRIES} captures in a row damaged by the link (the debug adapter / the host); the '
                     'design was not judged')
    else:
        lines.append(f'{tag}: FAIL: {LINK_TRIES} void captures in a row (' + '; '.join(t for k, t in tries) +
                     '): the design was not judged')
    return False, lines


RECORD = 'gate.json'                                    # a passed gate's record, in OUT


def gate(a):
    """the design on the board: the built bitstream (OUT) loaded into the FPGA's RAM (the flash is not
    written; its data area must hold the full design's images), the session, the checks. The failure boots are their own
    command (failboots): only the boot loader, the boot block or the flash layout can change their result. A passed gate
    leaves its record in OUT (RECORD: tools/release.py reads it); the next gate and the next build remove it."""
    record = os.path.join(OUT, RECORD)
    if os.path.exists(record):
        os.remove(record)
    bid, bit = build_id_expected()
    print(f's5board: the build: id {bid}, bitstream {bit[:12]}; the reference runs {s5ref.image_id(a.eprom)} (the image '
          'the flash must hold: the firmware check tells)', flush=True)
    # --flash: a reboot from the configuration flash in place of the RAM load (after flash-bit / -full): the
    # START's build identity then proves what the flash holds
    res = {}
    ok, lines = judged_session(a, 'gate-flash' if a.flash else 'gate', bid,
                               load=None if a.flash else os.path.join(OUT, 'vhla_synth_top.bit'), out=res)
    if not ok:
        print(f's5board: {"VOID" if ": VOID, " in lines[-1] else "FAIL"}: {lines[-1]}')
        return 1
    with open(record, 'w') as f:
        json.dump({'result': 'PASS', 'build_id': bid, 'bitstream_sha256': bit, 'checks_passed': res['count'][0],
                   'checks': res['count'][1], 'loaded': 'flash' if a.flash else 'ram',
                   'firmware_sha256': hashlib.sha256(open(a.eprom, 'rb').read()).hexdigest()}, f, indent=1)
        f.write('\n')
    print('s5board: PASS')
    return 0


def failboot_gate(a):
    """the boot ROM's reaction to four bad flash images on the board, then the full design's data written back, verified, and
    the firmware's power-on judged. Trigger: the boot loader (fw/boot), the boot block (hdl/boot/rtl), the flash layout
    (mkflash.py) or this checker: not a design change elsewhere. Each run erases and programs the data sectors 5 times."""
    bid, bit = build_id_expected()
    good, lines = failboots(a)
    ok2, l2 = judged_session(a, 'restore', bid, quick=True)
    lines += l2
    if not (good and ok2):
        print('s5board: failboots: FAIL')
        return 1
    print('s5board: failboots: PASS')
    return 0


# ---- the listening test -----------------------------------------------------------------------------------------------
PLAY = [(0.0, bytes.fromhex('C0 00'), 'program change 1: patch I-11 "Fantasia"'),
        (1.0, bytes.fromhex('90 3C 64 90 40 64 90 43 64'), 'a C major chord (C4 E4 G4)'),
        (4.0, bytes.fromhex('80 3C 00 80 40 00 80 43 00'), 'chord off'),
        (6.0, bytes.fromhex('C0 0A'), 'program change 11: patch I-23'),
        (7.0, bytes.fromhex('90 30 70 90 43 70'), 'C3 (the lower tone) and G4 (the upper)'),
        (9.0, bytes.fromhex('80 30 00 80 43 00'), 'notes off')]


def play(a):
    import subprocess
    ev = PLAY
    if a.smf:
        tmp = os.path.join(OUT, 'play.txt')
        subprocess.run([sys.executable, os.path.join(ROOT, 'model', 'tools', 'smf.py'), 'script', a.smf, '-o', tmp,
                        '--to', '1'], check=True)
        ev = []
        for ln in open(tmp):
            if ln.strip() and not ln.startswith('#') and not ln.split()[1].startswith('@'):
                f = ln.split()
                ev.append((float(f[0]), bytes(int(x, 16) for x in f[1:]), ''))
        t0 = ev[0][0] if ev else 0
        ev = [(t - t0, b, w) for t, b, w in ev]
    # what the LCD shows: the emulator fed the same messages behind its power-on (no board needed for this part)
    mi = [(int((3.0 + t) * 12e6) + 3840 * i, x, 0) for t, b, _ in ev for i, x in enumerate(b)]
    lines, _ = s5ref.emulator(3.0 + (ev[-1][0] if ev else 0) + 2.0, midi=mi,
                              tone=a.tone if a.tone and os.path.exists(a.tone) else None, eprom=a.eprom)
    sc = s5ref.screen(s5ref.emu_events(lines))
    print(f'play: the LCD should show at the end: |{sc[0]}|\n                                     |{sc[1]}|')
    print('play: you should hear (with the DAC wired, hdl/vhla_synth/PARTS.md 7): ' +
          ('; '.join(f'{t:.1f} s {w}' for t, b, w in PLAY) if not a.smf else f'the file {a.smf} on channel 1') +
          '; the MIDI LED (J2-13, if wired) lights with each message')
    m = s5port.open_port(a.port, 31250, read=False)
    t0 = time.time()
    for t, b, w in ev:
        while time.time() - t0 < t:
            time.sleep(0.001)
        m.write(b)
        if w:
            print(f'play: {t:5.1f} s {w}', flush=True)
    time.sleep(2.0)
    m.write(bytes([0xB0, 0x7B, 0x00]))                   # all notes off
    m.close()
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=('gate', 'failboots', 'play', 'judge', 'selftest'))
    ap.add_argument('files', nargs='*')
    ap.add_argument('--port', default='/dev/ttyUSB0')
    ap.add_argument('--dbg', default='/dev/ttyUSB1')
    ap.add_argument('--smf')
    ap.add_argument('--flash', action='store_true', help='gate: reboot from the flash instead of the RAM load')
    ap.add_argument('--eprom', default=s5ref.EPROM,
                    help='the EPROM image the board\'s flash holds, which the reference runs (default the stock image '
                         'v1.02; the patched firmware SI1: build/si1/gen.asm/eprom.bin)')
    ap.add_argument('--tone', default=TONE, help='the tone RAM image the board starts from (default %(default)s)')
    ap.add_argument('--si1', default=os.path.join(ROOT, 'build', 'si1', 'gen.asm', 'eprom.bin'),
                    help='selftest: the patched firmware SI1\'s image (fw/patches/README.md "Build")')
    ap.add_argument('--ram-cap', default=os.path.join(OUT, 'gate.dbg'),
                    help='selftest: a stored capture after a RAM load (replayed by the timing tests)')
    ap.add_argument('--flash-cap', default=os.path.join(OUT, 'gate-flash.dbg'),
                    help='selftest: a stored capture after a reboot from the flash (replayed by the timing tests)')
    ap.add_argument('--timing', action='store_true', help='selftest: the timing tests only (part 4, about 40 s)')
    a = ap.parse_args()
    if a.cmd == 'selftest':
        for f in (a.ram_cap, a.flash_cap) + (() if a.timing else (a.si1,)):
            if not os.path.exists(f):
                sys.exit(f's5board: selftest: {f} is missing')
        return 0 if selftest(a.si1, a.ram_cap, a.flash_cap, a.timing) else 1
    if not os.path.exists(a.eprom):
        sys.exit(f's5board: the EPROM image {a.eprom} is missing (the reference must run the image the board holds); '
                 'nothing is judged')
    if a.cmd == 'judge':
        return 0 if judge_files(a.files[0], a.files[1] if len(a.files) > 1 else None, eprom=a.eprom, tone=a.tone)[0] \
            else 1
    if a.cmd == 'play':
        return play(a)
    import boardflash as b1
    os.makedirs(b1.ENV['TMPDIR'], exist_ok=True)
    return gate(a) if a.cmd == 'gate' else failboot_gate(a)


if __name__ == '__main__':
    sys.exit(main())
