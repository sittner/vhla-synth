#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Table data: the stage-5 board gate's 20 checks (hdl/vhla_synth/tools/s5board.py checks(), s5ref.judge_blocks; README
6.2-6.4, 9.1) on the current build, as two runs printed them: the gate with the bitstream loaded into the FPGA's RAM,
and the same session after a reboot from the configuration flash (s5board.py gate --flash).

  fig_validation_gate.py OUTFILE RAM_RUN_LOG FLASH_RUN_LOG
      the board gate's logs of build 5dd779d8: `s5board.py gate` with the bitstream loaded into RAM, and
      `s5board.py gate --flash` on the same build rebooted from the flash; each is
      s5board's printed output; the block of checks up to "N / 20 checks passed" is read. Both are outside the
      public tree (paper/tools/README.md).

Writes OUTFILE: a LaTeX tabular (check, what it is judged against, the figures of the RAM-load run, the run from the
flash: "pass" and its figures only where they differ). The LCD's text and MIDI OUT's bytes are not copied (patch
names, SysEx bytes): only whether they were equal. The script stops unless both runs have the same 20 checks in the
order of CHECKS and both printed 20 / 20.
"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
N = 20
LEDS = ('CHASE', 'MONO', 'MIDI')                       # P0 bits 0-2 (s5board.py's LED line)


def fill(t):
    m = re.search(r'fill mark (\d+) bytes \(at most (\d+) of (\d+)', t)
    return '\\num{{{}}} of \\num{{{}}} bytes (bound \\num{{{}}})'.format(m.group(1), m.group(3), m.group(2))


def stream(t):
    m = re.search(r"no record lost \(\[\]\).*the link's damage: (\d+)", t)
    return f'no record lost, link damage {m.group(1)}'


def power_on(t):
    m = re.search(r'(\d+) chorus writes and (\d+) LCD bytes in the first 0.4 s, the emulator (\d+) and (\d+)', t)
    return '{} chorus writes, {} LCD bytes in \\SI{{0.4}}{{s}}'.format(m.group(1), m.group(2))


def leds(t):
    m = re.search(r'design (\d+), emulator (\d+)', t)
    v = int(m.group(1))
    on = [n for i, n in enumerate(LEDS) if v >> i & 1]
    return 'all off' if not on else ', '.join(on) + ' on'


def regs(t):
    m = re.search(r'LA32 (\d+) \(without the time-sampled (\d+)\), reverb (\d+) steps, chorus (\d+)', t)
    return (f'\\lathirtytwo{{}} {m.group(1)} (time-sampled {m.group(2)} left out), reverb {m.group(3)} steps, '
            f'chorus {m.group(4)}')


def midi_out(t):
    m = re.search(r'(\d+) bytes at the adapter from the first F0H, (\d+) on TxD', t)
    return f'{m.group(1)} bytes at the adapter and on TxD'


def tone(t):
    return re.search(r'(\d+) of the design', t).group(1) + ' writes, as a sequence'


def flags(t):
    return 'clear in ' + re.search(r'in (\d+) blocks', t).group(1) + ' blocks'


def crc(t):
    m = re.search(r'(\d+) blocks \((\d+) frames', t)
    return '{} blocks, \\num{{{}}} frames'.format(m.group(1), m.group(2))


def hello(t):
    m = re.search(r'RESULT 00H "([^"]*)" at the adapter and on TxD', t)
    return f'\\enquote{{{m.group(1)}}} at the adapter and on TxD'


def lcd(t):
    return 'two lines'


EMU, REF, OWN = 'emulator', 'chain reference', 'own records'
# (pattern on the printed check, the table's label, judged against, the figures)
CHECKS = [
    (r"^the debug FIFO's fill mark", 'debug FIFO fill mark', OWN, fill),
    (r'^the debug stream: no record lost', 'debug stream complete', OWN, stream),
    (r"^the firmware's power-on", 'power-on: chorus set-up, LCD init', EMU, power_on),
    (r'^the LCD at quiet point 1', 'LCD, quiet point 1 (\\SI{3.1}{s})', EMU, lcd),
    (r'^the LEDs at quiet point 1', 'LEDs, quiet point 1', EMU, leds),
    (r"^the chips' registers at quiet point 1", 'chip registers, quiet point 1', EMU, regs),
    (r'^the LCD at quiet point 2', 'LCD, quiet point 2 (\\SI{8.4}{s})', EMU, lcd),
    (r'^the LEDs at quiet point 2', 'LEDs, quiet point 2', EMU, leds),
    (r"^the chips' registers at quiet point 2", 'chip registers, quiet point 2', EMU, regs),
    (r'^the LCD at quiet point 3', 'LCD, quiet point 3 (\\SI{13.5}{s})', EMU, lcd),
    (r'^the LEDs at quiet point 3', 'LEDs, quiet point 3', EMU, leds),
    (r"^the chips' registers at quiet point 3", 'chip registers, quiet point 3', EMU, regs),
    (r'^MIDI OUT', "MIDI OUT (the RQ1's answer)", EMU, midi_out),
    (r'^the tone RAM writes', 'tone RAM writes', EMU, tone),
    (r'^the firmware: HELLO answer', 'firmware identity (SI1\'s answer)', EMU, hello),
    (r"^the blocks' flags", 'frame phase, overflow flags', OWN, flags),
    (r"^the LA32's words", 'CRC32: \\lathirtytwo{} words', REF, crc),
    (r"^the reverb's outputs", 'CRC32: reverb outputs', REF, crc),
    (r"^the chorus's outputs", 'CRC32: chorus outputs', REF, crc),
    (r'^the I2S slots', 'CRC32: I2S slots', REF, crc),
]


def checks(path):
    out, total = [], None
    for line in open(os.path.join(ROOT, path)):
        m = re.match(r'\s+(pass|FAIL): (.*)', line)
        if m:
            out.append((m.group(1), m.group(2)))
        m = re.match(r's5board: (\d+) / (\d+) checks passed', line)
        if m:
            total = (int(m.group(1)), int(m.group(2)))
            break
    return out, total


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    out, ram, fl = sys.argv[1:]
    a, ta = checks(ram)
    b, tb = checks(fl)
    if ta != (N, N) or tb != (N, N) or len(a) != N or len(b) != N or len(CHECKS) != N:
        sys.exit(f'fig_validation_gate: totals {ta} / {tb}, {len(a)} / {len(b)} checks; expected {N} / {N} in both')
    with open(out, 'w') as fh:
        fh.write(f'% generated by paper/tools/fig_validation_gate.py from the board gate\'s logs {os.path.basename(ram)} '
                 f'(RAM load) and {os.path.basename(fl)} (from the flash)\n')
        col = lambda w: '>{\\raggedright\\arraybackslash}p{%s\\linewidth}' % w
        fh.write('\\begin{tabular}{@{}' + col(0.24) + col(0.13) + col(0.32) + col(0.21) + '@{}}\n'
                 '    \\toprule\n    check & judged against & RAM load: figures & from the flash \\\\\n'
                 '    \\midrule\n')
        for (pat, label, ref, fig), (ra, xa), (rb, xb) in zip(CHECKS, a, b):
            if not (re.search(pat, xa) and re.search(pat, xb)):
                sys.exit(f'fig_validation_gate: expected "{pat}", found "{xa[:60]}" / "{xb[:60]}"')
            if ra != 'pass' or rb != 'pass':
                sys.exit(f'fig_validation_gate: "{label}" did not pass ({ra} / {rb}); the record says 20 / 20')
            fa, fb = fig(xa), fig(xb)
            fh.write(f'    {label} & {ref} & {fa} & {"pass" if fb == fa else "pass: " + fb} \\\\\n')
        fh.write('    \\bottomrule\n\\end{tabular}\n')


if __name__ == '__main__':
    main()
