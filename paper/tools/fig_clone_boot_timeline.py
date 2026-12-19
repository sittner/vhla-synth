#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Figure data: the clone's boot on the board, from the end of the configuration to the firmware's first display write
(paper section 11.4, fig. clone-boot-timeline).

  fig_clone_boot_timeline.py CAPTURE OUT_TEX

CAPTURE is a stage-5 debug-port capture (hdl/vhla_synth/README.md 6; the record format is
hdl/vhla_synth/rtl/vhla_synth_dbg.vhd's header, decoded by hdl/vhla_synth/tools/s5dbg.py): one power-on of the joined design with
the flash CPU, recorded from before the configuration's end (the board's first boot with the flash CPU, build dce8bc9f:
boot-2026-12-11-fcpu-first.dbg, outside the public tree, paper/tools/README.md). The capture
holds the firmware's display writes after the boot, of which this script takes nothing but the times of the first
instruction and the first character. Everything it reads by content is our boot ROM's own display text
(fw/boot/boot.asm, hdl/boot/README.md 5).

The capture holds two runs (s5dbg.split_runs: one per end of the reset `rst`): run 1 is boot mode (the boot ROM, its
START has boot = 1), run 2 the instrument behind "done" (boot = 0). Each run's time base starts at its own reset end
(frame 0 = the first 32 kHz frame behind `rst`; a record's time = (frame * 3072 + clk) / 98.304 MHz).

The display is rebuilt from the LCD records (an HD44780: instruction 80H + address sets the address, 01H clears; data
writes at the address, which counts up) and the time is taken at which line 2 first holds each of the boot ROM's
progress texts whole. OUT_TEX gets one macro per time, in seconds (three decimals) or milliseconds:
  \\bootTlcd      the boot ROM's first display write (its LCD set-up)
  \\bootTeprom    line 2 "flash CPU: loading the EPROM" (the mask ROM is loaded before it: the first text shown)
  \\bootTpcma     "... PCM A"       \\bootTpcmb  "... PCM B"
  \\bootTrec      "... the records, id 00" (the slot store's first record)
  \\bootTtone     "... the tone RAM" (the last record)
  \\bootTloaded   "flash CPU: loaded"
  \\bootTdone     run 1's last record (the boot ROM's last act before "done" resets the system)
  \\bootNrec      the card records seen (distinct ids on line 2)
  \\bootTrecms    the mean time per card record, ms
  \\bootTfwinst   run 2: the firmware's first display instruction, s behind its reset
  \\bootTfwtext   run 2: the firmware's first display character, s behind its reset
  \\bootTtotal    \\bootTdone + \\bootTfwtext
  \\bootBuild     the build identity in the capture's START records (hex)
The script fails when a text is missing, when the runs are not one boot-mode run and one instrument run of the same
build, or when the capture has a decode error.
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'hdl', 'vhla_synth', 'tools'))
import s5dbg  # noqa: E402

CLK = 98_304_000
TEXTS = (('eprom', 'flash CPU: loading the EPROM'), ('pcma', 'flash CPU: loading PCM A'),
         ('pcmb', 'flash CPU: loading PCM B'), ('rec', 'flash CPU: loading the records, id    00'),
         ('tone', 'flash CPU: loading the tone RAM'), ('loaded', 'flash CPU: loaded'))
REC = 'flash CPU: loading the records, id    '


def t(r):
    return (r.frame * 3072 + r.clk) / CLK


def main(cap, out):
    data = open(cap, 'rb').read()
    recs, errs = s5dbg.decode(data)
    if errs:
        sys.exit(f'fig_clone_boot_timeline: {len(errs)} decode errors in {cap}')
    runs = s5dbg.split_runs(recs)
    if len(runs) != 2 or runs[0][0].f['boot'] != 1 or runs[1][0].f['boot'] != 0 or \
            runs[0][0].f['build'] != runs[1][0].f['build']:
        sys.exit('fig_clone_boot_timeline: not one boot-mode run and one instrument run of the same build')
    ram, ac, seen, ids = [0x20] * 128, 0, {}, set()
    lcd = [r for r in runs[0] if r.kind == 'LCD']
    if not lcd:
        sys.exit('fig_clone_boot_timeline: no display write in the boot run')
    for r in lcd:
        v = r.f['data']
        if r.f['rs'] == 0:
            if v & 0x80:
                ac = v & 0x7F
            elif v == 0x01:
                ram, ac = [0x20] * 128, 0
            continue
        ram[ac], ac = v, (ac + 1) & 0x7F
        line2 = bytes(ram[64:104]).decode('latin1').rstrip()
        for key, txt in TEXTS:
            if line2 == txt and key not in seen:
                seen[key] = t(r)
        if line2.startswith(REC) and line2[len(REC):].isdigit() and len(line2) == len(REC) + 2:
            ids.add(int(line2[len(REC):]))
    missing = [k for k, _ in TEXTS if k not in seen]
    if missing:
        sys.exit(f'fig_clone_boot_timeline: texts not seen on line 2: {missing}')
    fw = [r for r in runs[1] if r.kind == 'LCD']
    fwinst = t(fw[0])
    fwtext = t(next(r for r in fw if r.f['rs'] == 1))
    done = t(runs[0][-1])
    nrec = len(ids)
    recms = (seen['tone'] - seen['rec']) / nrec * 1000
    m = {'Tlcd': '%.3f' % t(lcd[0]), 'Teprom': '%.3f' % seen['eprom'], 'Tpcma': '%.3f' % seen['pcma'],
         'Tpcmb': '%.3f' % seen['pcmb'], 'Trec': '%.3f' % seen['rec'], 'Ttone': '%.3f' % seen['tone'],
         'Tloaded': '%.3f' % seen['loaded'], 'Tdone': '%.3f' % done, 'Nrec': '%d' % nrec, 'Trecms': '%.1f' % recms,
         'Tfwinst': '%.2f' % fwinst, 'Tfwtext': '%.2f' % fwtext, 'Ttotal': '%.2f' % (done + fwtext),
         'Build': '%08x' % runs[0][0].f['build']}
    with open(out, 'w') as f:
        f.write('%% generated by paper/tools/fig_clone_boot_timeline.py from %s (the debug port\'s capture of '
                'build %s): one power-on on the board, seconds behind each reset\n' % (os.path.basename(cap), m['Build']))
        for k, v in m.items():
            f.write('\\newcommand{\\boot%s}{%s}\n' % (k, v))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
