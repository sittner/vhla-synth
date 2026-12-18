#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests of the emulator options that the reading of the firmware relies on (docs/firmware.md, "Emulator"). Part of
make check-fw-tools. Each test runs build/d550emu on the original images and checks what an option logs against facts
read from the listing; exit status 1 on the first failure.

  --watch-sum             the counted form of the same accesses adds up to the log's lines
  --watch / --watch-log   the first stack write after reset is the return address of L:20E3; the only reads of the
                          mask ROM's bytes 0400-0601 as data are the two of lfo_wave (L:16E5, L:16EB); and the logs
                          the shift test compares are byte for byte those of a run without the options
  --calls                 the timer 0 handler (slot L:2015): about one call per 10 ms, 6 bytes of stack (PC, PSW and
                          one call), 0.05 ... 0.6 ms; the run's lowest SP inside the stack area
  --mark / --mark-log     the main loop's head L:243D: about 820 passes in 8 s; timer 1's slot L:2018: the median
                          distance is 10 241 us
  +tm1: in a MIDI script  a note sent 2000 / 6000 us after a reload of timer 1 enters the receive handler (slot
                          L:202D) that long after timer 1's slot was entered (within the latency of both)
The reception errors of NEC's manual, PDF 160:
  overrun                 three bytes sent while the init has interrupts off (0.23 s): two overruns; the reception
                          error handler (slot L:202A) is entered once, in front of the receive handler; rx_int stores
                          the mark FEH (L:4BB3) in place of a byte, and midi_status answers it at L:4C03 without the
                          message of L:4C00. The same bytes after the init: no error, three bytes in the ring
  XX! in a MIDI script    a byte with a framing error: one entry of L:202A, the mark FEH in the ring where the byte
                          would be, the bytes before and behind it as they are; no overrun
  a long script line      3000 bytes on one line (9000 characters) all arrive; a word that is no hex byte is an error
The gate array model's times as options, the two error answers, the write log, the A/D converter:
  defaults                with --ga-lcd-byte given at its default value (62.5 us; --ga-fx-int replaces the
                          measured frame rule), --nv-log and --an 0=0 the LA32, LCD and effect logs are byte for
                          byte those of a run without them
  --ga-fx-int             the distance between two words of the reverb update (the writes of F804) grows by the
                          time added to the option (100 against 500 us): the firmware waits for the answer of each word
  --ga-lcd-byte           the time from a write of F87F to the handler's store into ga_status (L:26DD) is ten
                          times as long with ten times the value (40 against 400 us); by default a line takes
                          23 + 41 x 62.5 us (measured on the D-550)
  --ga-fx-resend          words 4-259 (the configuration word and its 255 repeats; the answer is held until read):
                          the set-up gives up (B4:AE4F once); one later word: the update takes the answer
                          (B4:AF0D once) and sends the same words as without it (the firmware's fault, findings B8)
  --chorus-busy           256 busy reads of F007: B4_B033 gives up (B4:B069) and the set-up returns at B4:AF7B
  --nv-log                as many lines as the exit line counts tone RAM writes, all in the views T0 / T1
  --an N=V                the read of ADCR behind a start of the converter returns the value of the input ADM
                          selects; at the exit ADIC has ADF set (the converter runs on); --adcr sets all four; through
                          the monitor's A/D program (adbench.py --emu): AN2 by the firmware's sequence, four
                          conversions each ended by ADF, scan mode over AN0 ... AN2
The memory card as the firmware sees it, a tone RAM image that is only read, stores that do not take:
  defaults                with --card-status 0xFF and no card the LA32, LCD and effect logs are those of a run without
  --nvram-in / -out       a boot from the image a first boot left (--nvram-out) shows no "Check Internal Battery",
                          and the file it read is byte for byte as before; --nvram-out = the tone RAM part of --dump-ram
  --card / --card-out     Int~Crd by the keys onto a card of zeros: the image at exit has the header of L:393F at
                          0000 and the tone RAM's bytes at 0040-3F3F and 4000-7CBF, nothing else changed; the file
                          given as --card is as before
  --card-protect          the same keys: "Card Memory Protected", no byte of the image changed
  --card-status 0xFD      "Card Not Ready"
  --card-drop             the first try's 31712 stores dropped: the second try ends in "Complete ."; every store
                          dropped: "Verify Error ."
  --nv-drop 1-19          the settings' defaults at power-on are not stored: 7F00-7F12 of the image stay as they were
                          (but 7F10, the selected patch, a later store)
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
import cpuroot  # noqa: E402  the CPU tree's place
EMU = [os.path.join(ROOT, 'build', 'd550emu'), '--irom', os.path.join(ROOT, 'roms', 'firmware', 'upd78312-irom.bin'),
       '--eprom', os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin')]


def run(args, d):
    # the emulator runs in the repository (its PCM ROM defaults are relative); the log names get the test's directory
    files = ('--la32-log', '--lcd-log', '--fx-log', '--watch-log', '--watch-sum', '--calls', '--mark-log', '--midi-in')
    args = [os.path.join(d, x) if i and args[i - 1] in files else x for i, x in enumerate(args)]
    r = subprocess.run(EMU + args, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode not in (0,):
        sys.exit('fwemutest: d550emu %s failed:\n%s' % (' '.join(args), r.stderr[-600:]))


def need(cond, what):
    if not cond:
        sys.exit('fwemutest: FAILED: ' + what)
    print('  ok: ' + what)


def main():
    with tempfile.TemporaryDirectory(prefix='fwemutest') as d:
        f = lambda n: os.path.join(d, n)
        # the play script needs the patch files of the coverage runs only for its sound; boot needs nothing
        run(['--seconds', '8', '--la32-log', 'la0.txt', '--lcd-log', 'lcd0.txt', '--fx-log', 'fx0.txt'], d)
        run(['--seconds', '8', '--la32-log', 'la1.txt', '--lcd-log', 'lcd1.txt', '--fx-log', 'fx1.txt',
             '--watch', 'DFFD-DFFE:w', '--watch', '0400-0601:r', '--watch-log', 'w.txt', '--watch-sum', 'ws.txt',
             '--calls', 'calls.txt', '--mark', 'L:243D', '--mark', 'L:2018', '--mark-log', 'marks.txt'], d)
        for n in ('la', 'lcd', 'fx'):
            need(open(f(n + '0.txt'), 'rb').read() == open(f(n + '1.txt'), 'rb').read(),
                 f'the {n} log is the same with and without --watch / --calls / --mark')
        w = [ln.split() for ln in open(f('w.txt'))]
        need(w[0][1:] == ['W', 'R:DFFE', '20', 'L:20E3'] and w[1][1:] == ['W', 'R:DFFD', 'E6', 'L:20E3'],
             'watch: the first stack write is the return address 20E6 of the call at L:20E3, high byte first')
        rom = [x for x in w if x[1] == 'R' and x[2].startswith('L:0')]
        need(len(rom) > 100 and {x[4] for x in rom} == {'L:16E5', 'L:16EB'} and all(0x400 <= int(x[2][2:], 16) <= 0x601 for x in rom),
             f'watch: {len(rom)} data reads of the mask ROM in 0400-0601, all by L:16E5 / L:16EB')
        need(all(x[1] == 'W' and x[2] in ('R:DFFD', 'R:DFFE') for x in w if x[2].startswith('R:')),
             'watch: no line outside the ranges and directions asked for')
        need(any(x[4] == 'INT' for x in w if x[2].startswith('R:')), 'watch: the pushes of an interrupt entry are marked INT')
        ws = [ln.split() for ln in open(f('ws.txt'))]
        need(sum(int(x[3]) for x in ws) == len(w) and sum(int(x[3]) for x in ws if x[0] == 'R') == len(rom)
             and {x[2] for x in ws if x[0] == 'R'} == {'L:16E5', 'L:16EB'},
             f'watch-sum: the counts add up to the {len(w)} lines of the log, the readers are the same two')
        c = {tuple(ln.split()[:2]): ln.split()[2:] for ln in open(f('calls.txt')) if ln[0] in 'CI'}
        t0 = c[('I', 'L:2015')]
        need(700 <= int(t0[0]) <= 800 and t0[1] == '6' and 50 <= float(t0[3]) and float(t0[5]) <= 600,
             'calls: timer 0 (slot L:2015) %s times, %s bytes of stack, %s ... %s us' % (t0[0], t0[1], t0[3], t0[5]))
        s = next(ln.split() for ln in open(f('calls.txt')) if ln.startswith('S '))
        need(0xdf00 <= int(s[1], 16) <= 0xdffd, f'calls: the lowest SP of the run is {s[1]} (at {s[2]})')
        mk = {ln.split()[1]: ln.split()[2:] for ln in open(f('calls.txt')) if ln.startswith('M ')}
        need(780 <= int(mk['L:243D'][0]) <= 860 and 8000 <= float(mk['L:243D'][2]) <= 10500,
             'mark: the main loop L:243D %s times, a pass every %s us on average' % (mk['L:243D'][0], mk['L:243D'][2]))
        t1 = [float(ln.split()[0]) for ln in open(f('marks.txt')) if ln.split()[1] == 'L:2018']
        ds = sorted(b - a for a, b in zip(t1, t1[1:]))
        need(abs(ds[len(ds) // 2] - 10241) < 3, 'mark: timer 1 (slot L:2018), median distance %.1f us' % ds[len(ds) // 2])
        # a MIDI byte at a phase of timer 1
        open(f('sync.txt'), 'w').write('9.0 +tm1:2000 90 3C 64\n9.5 +tm1:6000 80 3C 00\n')
        run(['--seconds', '10', '--midi-in', 'sync.txt', '--mark', 'L:2018', '--mark', 'L:202D', '--mark-log', 'm2.txt'], d)
        ev = [(float(ln.split()[0]), ln.split()[1]) for ln in open(f('m2.txt'))]
        rx = [i for i, e in enumerate(ev) if e[1] == 'L:202D']
        need(len(rx) == 6, 'sync: six bytes received')
        for i, want in ((rx[0], 2000), (rx[3], 6000)):
            tick = max(t for t, k in ev[:i] if k == 'L:2018' and t <= ev[i][0] - want + 500)
            need(abs(ev[i][0] - tick - want) < 500, 'sync: a byte asked for at +%d us arrives %.1f us after the tick' % (want, ev[i][0] - tick))
        # the serial receiver: reception errors
        def errors(args, d):
            r = subprocess.run(EMU + args, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            ln = [x for x in r.stderr.splitlines() if x.startswith('MIDI bytes in')]
            return r.returncode, (ln[0] if ln else '')
        marks = ['--mark', 'L:202A', '--mark', 'L:202D', '--mark', 'L:4BB3', '--mark', 'L:4C00', '--mark', 'L:4C03']
        ring = ['--watch', 'C000-C1FF:w']
        open(f('ovr.txt'), 'w').write('0.230 90 3C 64\n')
        rc, ln = errors(['--seconds', '1', '--midi-in', f('ovr.txt'), '--mark-log', f('m3.txt'), '--watch-log', f('w3.txt')] + marks + ring, d)
        ev = [ln_.split()[1] for ln_ in open(f('m3.txt'))]
        put = [x.split() for x in open(f('w3.txt')) if x.split()[4] == 'L:5382']      # the store of rx_ring_put, not rx_ring_fill of the init
        need(rc == 0 and ln.endswith('3 of 3; reception errors: 2 overrun, 0 framing'), 'overrun: three bytes with interrupts off: "%s"' % ln)
        need(ev == ['L:202A', 'L:202D', 'L:4BB3', 'L:4C03'],
             'overrun: SEF is served once and before SRF; rx_int takes L:4BB3; midi_status goes to L:4C03, not through L:4C00')
        need(len(put) == 1 and put[0][3] == 'FE', 'overrun: one byte is stored in the receive ring, the mark FEH')
        open(f('ok.txt'), 'w').write('0.500 90 3C 64\n')
        rc, ln = errors(['--seconds', '1', '--midi-in', f('ok.txt'), '--mark-log', f('m4.txt'), '--watch-log', f('w4.txt')] + marks + ring, d)
        put = [x.split()[3] for x in open(f('w4.txt')) if x.split()[4] == 'L:5382']
        need(rc == 0 and ln == 'MIDI bytes in: 3 of 3' and put == ['90', '3C', '64'] and 'L:202A' not in open(f('m4.txt')).read(),
             'overrun: the same bytes with interrupts on: no error, the ring gets 90 3C 64')
        open(f('frm.txt'), 'w').write('0.500 90 3C! 64\n')
        rc, ln = errors(['--seconds', '1', '--midi-in', f('frm.txt'), '--mark-log', f('m5.txt'), '--watch-log', f('w5.txt')] + marks + ring, d)
        ev = [ln_.split()[1] for ln_ in open(f('m5.txt'))]
        put = [x.split()[3] for x in open(f('w5.txt')) if x.split()[4] == 'L:5382']
        need(rc == 0 and ln.endswith('3 of 3; reception errors: 0 overrun, 1 framing'), 'framing: "%s"' % ln)
        need(ev == ['L:202D', 'L:202A', 'L:202D', 'L:4BB3', 'L:202D', 'L:4C03'] and put == ['90', 'FE', '64'],
             'framing: 3C! enters L:202A once; the ring gets 90 FE 64; midi_status answers the mark at L:4C03')
        open(f('long.txt'), 'w').write('0.500 ' + ' '.join(['F8'] * 3000) + '\n')
        rc, ln = errors(['--seconds', '2', '--midi-in', f('long.txt')], d)
        need(rc == 0 and ln == 'MIDI bytes in: 3000 of 3000', 'a script line of 9000 characters: "%s"' % ln)
        open(f('bad.txt'), 'w').write('0.500 90 3C 6G\n')
        rc, ln = errors(['--seconds', '1', '--midi-in', f('bad.txt')], d)
        need(rc != 0, 'a script word that is no hex byte stops the emulator with an error')
        session12(d, f)
        session14(d, f)
    print('fwemutest: the emulator options --watch, --calls, --mark, the +tm1 script line, the reception errors, the gate '
          'array options, --nv-log, the A/D converter, the memory card options and the tone RAM images pass')


def session12(d, f):
    def emu(args):
        r = subprocess.run(EMU + args, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if r.returncode:
            sys.exit('fwemutest: d550emu %s failed:\n%s' % (' '.join(args), r.stderr[-600:]))
        return r.stderr
    med = lambda v: sorted(v)[len(v) // 2]
    lines = lambda n: [ln.split() for ln in open(f(n))]
    # the defaults: the logs of the first test's plain run (la0 / lcd0 / fx0) again, with every new option at its default
    emu(['--seconds', '8', '--la32-log', f('la2.txt'), '--lcd-log', f('lcd2.txt'), '--fx-log', f('fx2.txt'),
         '--ga-lcd-byte', '62.5', '--nv-log', f('nv2.txt'), '--an', '0=0'])
    for n in ('la', 'lcd', 'fx'):
        need(open(f(n + '0.txt'), 'rb').read() == open(f(n + '2.txt'), 'rb').read(),
             f'defaults: the {n} log is the same with the gate array options at their default values, --nv-log and --an 0=0')
    # the reverb port's interrupt time: the update's words (after the set-up, 0.2 s on) are one answer apart
    def word_gap(opts, name):
        emu(['--seconds', '1', '--watch', 'F804:w', '--watch-log', f(name)] + opts)
        t = [float(x[0]) for x in lines(name) if x[4].startswith('B4:AEFF')]
        return min(b - a for a, b in zip(t, t[1:])), len(t)      # the shortest: two words of one call at 6 MHz
    g0, n0 = word_gap(['--ga-fx-int', '100'], 'g0.txt')
    g1, n1 = word_gap(['--ga-fx-int', '500'], 'g1.txt')
    need(n0 > 100 and n1 > 100 and 380 < g1 - g0 < 420,
         'ga-fx-int: %d update words, at the least %.0f us apart with the answer 100 us after F804, %.0f us with 500 us' % (n0, g0, g1))
    # the LCD's time per byte
    def lcd_time(opts, name):
        emu(['--seconds', '4', '--watch', 'F87F:w', '--watch', 'FE36:w', '--watch-log', f(name)] + opts)   # the banner stays for 2 s
        w = [x for x in lines(name) if float(x[0]) > 400000]
        i = next(i for i, x in enumerate(w) if x[2] == 'R:F87F')
        j = next(j for j in range(i, len(w)) if w[j][4] == 'L:26DD' and int(w[j][3], 16) & 4)   # the store that brings bit 2
        return float(w[j][0]) - float(w[i][0])
    ld, l0, l1 = lcd_time([], 'ld.txt'), lcd_time(['--ga-lcd-byte', '40'], 'l0.txt'), lcd_time(['--ga-lcd-byte', '400'], 'l1.txt')
    need(8 < l1 / l0 < 10.5, 'ga-lcd-byte: a line is sent in %.0f us with 40 us per byte, in %.0f us with 400 us per byte' % (l0, l1))
    need(23 + 41 * 62.5 <= ld < 23 + 41 * 62.5 + 150, 'ga-lcd-byte: by default a line (41 bytes) is answered %.0f us after F87F: 23 + 41 x 62.5 = %.1f us and the handler' % (ld, 23 + 41 * 62.5))
    # 0 is "idle again at once", not "never" (the first form of the option never reported idle: found by a run of the session)
    emu(['--seconds', '8', '--lcd-log', f('lcdz.txt'), '--ga-lcd-byte', '0'])
    last = lambda n: [ln[11:] for ln in open(f(n))][-2:]
    need(last('lcdz.txt') == last('lcd0.txt') and 'I-11' in last('lcd0.txt')[0], 'ga-lcd-byte 0: the run ends with the play page on the display, as by default')
    # the two error answers
    marks = ['--mark', 'B4:AE4F', '--mark', 'B4:AF0D', '--mark', 'B4:B069', '--mark', 'B4:AF7B']
    count = lambda name: {k: sum(1 for x in lines(name) if x[1] == k) for k in ('B4:AE4F', 'B4:AF0D', 'B4:B069', 'B4:AF7B')}
    emu(['--seconds', '1', '--mark-log', f('e0.txt')] + marks)
    need(not any(count('e0.txt').values()), 'without the options none of the four error paths is entered')
    err = emu(['--seconds', '1', '--mark-log', f('e1.txt'), '--ga-fx-resend', '4-259'] + marks)
    need(count('e1.txt') == {'B4:AE4F': 1, 'B4:AF0D': 0, 'B4:B069': 0, 'B4:AF7B': 0} and '256 answered "again" by --ga-fx-resend' in err,
         'ga-fx-resend 4-259: the configuration word is sent 256 times and the set-up gives up at B4:AE4F')
    emu(['--seconds', '1', '--mark-log', f('e2.txt'), '--ga-fx-resend', '300', '--fx-log', f('fx3.txt')] + marks)
    emu(['--seconds', '1', '--fx-log', f('fx4.txt')])
    rv, rv0 = ([x[2:] for x in lines(n) if x[1] == 'reverb'] for n in ('fx3.txt', 'fx4.txt'))
    need(count('e2.txt')['B4:AF0D'] == 1 and len(rv) >= 300,
         'ga-fx-resend 300: the update takes the answer "again" for word 300 (B4:AF0D once)')
    # what the firmware does with it is the firmware's (docs/firmware-findings.md, B8): this line holds the behaviour
    # the session saw, so that a change of the model that alters it is noticed
    need(rv == rv0, 'ga-fx-resend 300: the firmware sends the same %d words as without it: the word is not sent again' % len(rv0))
    err = emu(['--seconds', '1', '--mark-log', f('e3.txt'), '--chorus-busy', '1-256'] + marks)
    need(count('e3.txt')['B4:B069'] == 1 and count('e3.txt')['B4:AF7B'] == 1 and '256 busy' in err,
         'chorus-busy 1-256: B4_B033 gives up after 256 reads (B4:B069), its caller returns at B4:AF7B')
    # the write log of the tone RAM
    r = subprocess.run(EMU + ['--seconds', '2', '--nv-log', f('nv.txt')], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    nw = int(next(x for x in r.stderr.splitlines() if x.startswith('tone RAM:')).split(',')[1].split()[0])
    nv = lines('nv.txt')
    need(nw > 0 and len(nv) == nw and all(x[1] == 'W' and x[2][:3] in ('T0:', 'T1:') and 0x8000 <= int(x[2][3:], 16) <= 0xbfff for x in nv),
         'nv-log: %d lines = the %d tone RAM writes of the exit line, all in the window with the tone RAM selected' % (len(nv), nw))
    need(any(x[2] == 'T1:BF00' for x in nv), 'nv-log: the settings\' defaults are written to T1:BF00 (the empty tone RAM of the run)')
    # the A/D converter
    def adc(opts, name):
        emu(['--seconds', '1', '--watch', 'FF68:w', '--watch', 'FF6A:r', '--watch-log', f(name), '--dump-ram', f(name + '.ram')] + opts)
        w, res = lines(name), []
        for i, x in enumerate(w):
            if x[1] == 'W' and int(x[3], 16) & 0x80:
                rd = next((y for y in w[i + 1:] if y[1] == 'R'), None)
                if rd:
                    res.append((int(x[3], 16) >> 1 & 3, int(rd[3], 16)))
        return res, open(f(name + '.ram'), 'rb').read()
    res, ram = adc(['--an', '1=0x91', '--an', '2=0x22'], 'ad1.txt')
    need(res and all(v == {1: 0x91, 2: 0x22}.get(ch) for ch, v in res),
         'an: %d battery checks, each reads the value of the input its ADM selects (%s)' % (len(res), ', '.join('AN%d = %02XH' % x for x in sorted(set(res)))))
    need(len(ram) == 0x2000 + 0x8000 + 0x200 and ram[0xa000 + 0x1e0] & 0x80, 'an: ADIC has ADF set at the exit (the converter is never stopped)')
    res, ram = adc(['--adcr', '0x90'], 'ad2.txt')
    need(res and all(v == 0x90 for ch, v in res), 'adcr: every input reads 90H')
    # the converter by itself, through the monitor's A/D program (model/tools/adbench.py, fw/remon/prog/adconv.asm):
    # AN2 in select mode as battery_low reads it; conversion by conversion with ADF polled; scan mode AN0 ... AN2
    def bench(args):
        r = subprocess.run([sys.executable, cpuroot.cpu('model', 'tools', 'adbench.py'), '--emu'] + args, cwd=ROOT, capture_output=True, text=True,
                           env=dict(os.environ, ADBENCH_EMU_ARGS='--an 0=0x10 --an 1=0x91 --an 2=0x22 --an 3=0x33'))
        if r.returncode:
            sys.exit('fwemutest: adbench.py --emu %s failed:\n%s' % (' '.join(args), (r.stdout + r.stderr)[-600:]))
        return r.stdout.split()
    need(bench(['fw', '15', '4']) == ['22'] * 4, 'an: the firmware\'s sequence with ADM = 15H reads AN2 (22H)')
    sq = [x.split('/')[0] for x in bench(['seq', '15', '4'])]
    need(sq == ['22'] * 4, 'an: four conversions in select mode, each ended by ADF, each AN2')
    sq = [x.split('/')[0] for x in bench(['seq', '04', '6'])]
    need(sq == ['10', '91', '22', '10', '91', '22'], 'an: scan mode with ADM = 04H converts AN0, AN1, AN2 in turn')
    res, ram = adc([], 'ad3.txt')
    need(res and all(v == 0 for ch, v in res), 'without --an / --adcr every input reads 00H, as before the converter was modelled')


def session14(d, f):
    def emu(args):
        r = subprocess.run(EMU + args, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if r.returncode:
            sys.exit('fwemutest: d550emu %s failed:\n%s' % (' '.join(args), r.stderr[-600:]))
        return r.stderr
    rd = lambda n: open(f(n), 'rb').read()
    lcd = lambda n: open(f(n), errors='replace').read()
    eprom = open(EMU[4], 'rb').read()
    # the defaults: the first test's plain run again with the status byte given as what it is without a card
    emu(['--seconds', '8', '--la32-log', f('la3.txt'), '--lcd-log', f('lcd3.txt'), '--fx-log', f('fx3.txt'), '--card-status', '0xFF'])
    for n in ('la', 'lcd', 'fx'):
        need(rd(n + '0.txt') == rd(n + '3.txt'), f'defaults: the {n} log is the same with --card-status 0xFF and no card')
    # a tone RAM image that is only read: a pattern in every byte (the settings fail their check: defaults at power-on)
    pat = bytes((i * 7 + 3) & 0xff for i in range(0x8000))
    open(f('pat.nv'), 'wb').write(pat)
    err = emu(['--seconds', '2', '--adcr', '0x90', '--nvram-in', f('pat.nv'), '--nvram-out', f('a.nv'), '--dump-ram', f('a.ram'), '--lcd-log', f('a.lcd')])
    a = rd('a.nv')
    need(rd('pat.nv') == pat, 'nvram-in: the file is as it was')
    need('Check Internal Battery' in lcd('a.lcd') and a[0x7f00:0x7f13] == eprom[0x23ba:0x23cd]
         and all(a[i] == pat[i] for i in range(0x8000) if not (0x7f00 <= i < 0x7f13 or 0x7f40 <= i < 0x7f60)),
         'nvram-in / nvram-out: the pattern fails the settings\' check; the image at exit is the pattern with the defaults at 7F00-7F12 and 7F40-7F5F')
    need(rd('a.ram')[0x2000:0xa000] == a, 'nvram-out: the same bytes as the tone RAM part of --dump-ram')
    emu(['--seconds', '2', '--adcr', '0x90', '--nvram-in', f('a.nv'), '--nvram-out', f('b.nv'), '--lcd-log', f('b.lcd')])
    need('Check Internal Battery' not in lcd('b.lcd') and rd('a.nv') == a and rd('b.nv') == a,
         'nvram-in: a boot from the image the first boot left shows no "Check Internal Battery" and changes nothing')
    err = emu(['--seconds', '2', '--nvram-in', f('pat.nv'), '--nvram-out', f('c.nv'), '--nv-drop', '1-19'])
    c = rd('c.nv')
    need(c[0x7f00:0x7f10] == pat[0x7f00:0x7f10] and c[0x7f11:0x7f13] == pat[0x7f11:0x7f13] and c[0x7f10] == 0
         and c[0x7f40:0x7f60] == a[0x7f40:0x7f60] and '19 writes dropped (--nv-drop)' in err,
         'nv-drop 1-19: the 19 defaults are not stored (7F00-7F12 stay, but 7F10, which patch_load stores later), the stores behind them are')
    # the card: Data Transfer, cursor right twice, Enter ("Illegal Card" for a card without the header, then "Are you
    # sure"), Enter: Int~Crd
    open(f('k.keys'), 'w').write('6.0 3 2 0.2\n6.6 2 4 0.2\n7.2 2 4 0.2\n7.8 4 3 0.2\n11.0 4 3 0.2\n')
    zero = bytes(0x8000)
    open(f('zero.crd'), 'wb').write(zero)
    base = ['--seconds', '16', '--adcr', '0x90', '--keys', f('k.keys'), '--nvram-in', f('pat.nv')]
    def card(name, opts):
        err = emu(base + ['--card', f('zero.crd'), '--card-out', f(name + '.crd'), '--lcd-log', f(name + '.lcd')] + opts)
        return rd(name + '.crd'), lcd(name + '.lcd'), err
    img, txt, err = card('c1', [])
    want = bytearray(zero)
    want[0:32] = eprom[0x393f:0x395f]
    want[0x40:0x3f40] = pat[0x40:0x3f40]
    want[0x4000:0x7cc0] = pat[0x4000:0x7cc0]
    need(rd('zero.crd') == zero, 'card: the file given as --card is as it was')
    need('Illegal Card' in txt and 'Complete .' in txt and img == bytes(want) and '31712 writes stored' in err,
         'card / card-out: Int~Crd onto a card of zeros: "Illegal Card", "Complete .", the header at 0000 and the tone RAM\'s '
         '0040-3F3F and 4000-7CBF in the image, nothing else changed (31712 stores)')
    img, txt, err = card('c2', ['--card-protect'])
    need('Card Memory Protected' in txt and 'Complete .' not in txt and img == zero and 'status byte FE' in err,
         'card-protect: C3:BFFF reads FEH: "Card Memory Protected", no byte of the image changed')
    img, txt, err = card('c3', ['--card-status', '0xFD'])
    need('Card Not Ready' in txt and 'Complete .' not in txt and img == zero, 'card-status 0xFD: "Card Not Ready", nothing written')
    err = emu(base + ['--lcd-log', f('c4.lcd'), '--card-status', '0xFD'])
    need('Card Not Ready' in lcd('c4.lcd'), 'card-status 0xFD without a card: "Card Not Ready"')
    img, txt, err = card('c5', ['--card-drop', '1-31712'])
    need('Complete .' in txt and 'Verify Error' not in txt and img == bytes(want) and '31712 dropped' in err,
         'card-drop 1-31712: the first try\'s stores are lost, the second try ends in "Complete ." with the same image')
    img, txt, err = card('c6', ['--card-drop', '1-999999'])
    need('Verify Error .' in txt and 'Complete .' not in txt and img == zero,
         'card-drop of every store: "Verify Error .", the image unchanged')


if __name__ == '__main__':
    main()
