#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The instruction-test sets that call one routine of the D-550's mask ROM (the µPD78312G-022's own program), moved
here from fw/itest/bench.py: the CPU repository holds nothing of that ROM. The sets are bus-trace sets as bench.py's
(one capture per test, marker write before the part of interest; probe set w17), built with bench.py's helpers:

  q59   one routine of the mask ROM that reads tables and external RAM, called three times per input, with TM0
        requests inside it; its parts S and P (a string instruction's exit, POP PSW's release) call no ROM routine
  q59b  that routine entered at every instruction boundary of two of its paths

  bench_rom.py tests2.json outdir [set ...]   as bench.py, with these sets and bench.py's
  bench_rom.py --list SET [SET ...]

Run a set with ITEST_BENCH=fw/itest-rom/bench_rom.py fw/itest/bench.sh <set>. The sets that hold or show code of the
mask ROM (short routines of it as test code, their stored comparison logs) are not in this repository.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'model', 'tools'))
import cpuroot  # noqa: E402  the CPU tree's place
sys.path.insert(0, cpuroot.cpu('fw', 'itest'))
import bench  # noqa: E402
from bench import C, db, iram, regs, tr  # noqa: E402,F401


def q59():
    """The mask ROM's fetch where the firmware runs it, which none of the stored mask-ROM captures of q5 / q5b has.
    R and I call one routine of the D-550's mask ROM (partial_ctrl_set, 045EH) that reads internal RAM, two tables of
    the mask ROM, two tables of the EPROM's address space (here the monitor's EPROM) and external RAM, and writes
    CD5CH - CD6BH only (nothing the monitor or the harness uses: monitor CF00H - CF8FH, D000H - D0FFH, stack below
    DFFFH; harness C000H - (image end), D100H - D2FFH). UF is PSW bit 3 (psw 7008H).
    R (0 - 23):  eight inputs (FE7FH, UF, CD74H / CD84H), three calls each, plain / behind MULU / behind NOP
    I (24 - 39): TM0 (MD0 = 3, 6, ... 48, level 7, IE = 1) during one call, 16 places: the entry at a mask-ROM
                 boundary; the handler (external) masks TMIC0 and returns
    S (40 - 43): TM0 during MOVM [DE+],A and CMPME [DE+],A with C = 40H (the string's exit)
    P (44 - 47): a pending TM0 request (written, level 0 / 7, IE = 0 behind PUSH PSW ; DI), released by POP PSW:
                 does a rise of IE by POP PSW clear the scan counter (as EI and the returns do)
    S and P call nothing of the mask ROM; they stay in this set because the stored captures are numbered by it.
    Probe set w17. No port, WDM or STBC write; every test leaves TM0 free running from FFFFH with TMIC0 masked."""
    out = []
    TM = C.TMIC0
    N = [db(0x00)]
    end = [f'mov     {TM},#47h', 'movw    0ff8ah,#0ffffh', 'mov     0ff80h,#80h']
    h = dict(subs=['h{i}:', f'mov     {TM},#47h', 'reti'])

    def inputs(part, st, wave=1, res=12, pcm=5):
        return ['movw    de,#0cc00h', f'mov     a,#0{wave:02X}h', 'mov     !0cc06h,a', f'mov     a,#0{pcm:02X}h',
                'mov     !0cc07h,a', f'mov     a,#0{res:02X}h', 'mov     !0cc0eh,a', f'mov     a,#0{st:02X}h',
                'mov     !0cd74h,a', 'mov     !0cd84h,a', f'mov     0fe7fh,#0{part:02X}h']
    CALL = ['call    !0045eh']
    for part, uf, st, what in ((0, 0, 0, 'synth'), (1, 0, 1, 'synth, ring'), (0, 1, 1, 'synth'), (1, 1, 0, 'synth'),
                               (1, 0, 2, 'synth'), (0, 0, 2, 'PCM'), (1, 1, 4, 'PCM'), (0, 1, 5, 'PCM')):
        for pn, pad in (('', []), ('after MULU ', [db(0x05, 0x08)]), ('after NOP ', N)):
            out.append(tr(f'R: partial_ctrl_set {pn}x3, cur_partial {part}, UF {uf}, structure {st + 1} ({what})',
                          (pad + CALL) * 3, setup=inputs(part, st), psw=0x7000 | uf << 3))
    for md in range(3, 51, 3):
        for k in (0,):
            out.append(tr(f'I: TM0 md={md} level 7, NOP x{k} ; partial_ctrl_set (synth, partial 1, UF 0)',
                          [f'movw    0ff8ah,#0{md:04X}h', f'mov     {TM},#07h', 'mov     0ff80h,#80h'] + N * k + CALL + N * 4 + end,
                          setup=inputs(0, 0) + C.install(6, 'h{i}'), psw=0x7200, **h))
    fill = ['movw    de,#0d400h', 'mov     a,#11h', 'mov     c,#40h', 'movm    [de+],a', 'movw    de,#0d400h', 'mov     c,#40h']
    for name, ins, a in (('MOVM [DE+],A', 'movm    [de+],a', 0x22), ('CMPME [DE+],A', 'cmpme   [de+],a', 0x11)):
        for md in (20, 23):
            out.append(tr(f'S: TM0 md={md} level 7 during {name}, C = 40H', [f'mov     a,#0{a:02X}h', f'movw    0ff8ah,#0{md:04X}h',
                          f'mov     {TM},#07h', 'mov     0ff80h,#80h', ins] + N * 4 + end,
                          setup=fill + C.install(6, 'h{i}'), psw=0x7200, **h))
    for lvl in (0, 7):
        for k in (0, 1):
            out.append(tr(f'P: PUSH PSW ; DI ; TM0 request written (level {lvl}) ; NOP x{10 + k} ; POP PSW (IE 0 -> 1)',
                          ['push    psw', 'di', f'mov     {TM},#0{0x80 | lvl:02X}h'] + N * (10 + k) + ['pop     psw'] + N * 24 + end,
                          setup=['mov     0ff80h,#00h', f'mov     {TM},#47h'] + C.install(6, 'h{i}'), psw=0x7200, **h))
    for t in out:
        t['regs'] = regs()
    return out


def q59b():
    """Added after q59's R part fitted no rule: the same routine entered at every instruction boundary of two of its
    paths, so that the difference of two neighbouring entries is one instruction's time in the mask ROM (table
    reads, stores to external RAM, bit forms, branches). A = X = B = 0 and CY = 0 before every call fix the path.
    41 entries of the first path and 16 of the second (the last of each is the RET alone); the entry addresses
    below are instruction boundaries read from your own dump's disassembly.
    Writes: CD5CH - CD65H only, as q59.  Three calls per test."""
    out = []
    ins = ['movw    de,#0cc00h', 'mov     a,#01h', 'mov     !0cc06h,a', 'mov     a,#05h', 'mov     !0cc07h,a',
           'mov     a,#0ch', 'mov     !0cc0eh,a', 'mov     a,#00h', 'mov     !0cd74h,a', 'mov     !0cd84h,a',
           'mov     0fe7fh,#00h']
    zero = ['mov     a,#00h', 'mov     x,#00h', 'mov     b,#00h']
    synth = (0x45E, 0x460, 0x462, 0x464, 0x468, 0x46C, 0x46E, 0x477, 0x47B, 0x47F, 0x481, 0x487, 0x489, 0x48B, 0x48D,
             0x48F, 0x491, 0x492, 0x494, 0x497, 0x49A, 0x49C, 0x49E, 0x49F, 0x4A5, 0x4A7, 0x4D4, 0x4D5, 0x4D7, 0x4D9,
             0x4DA, 0x4DD, 0x4DE, 0x4E0, 0x4E2, 0x4E4, 0x4E6, 0x4E7, 0x4EB, 0x4EC, 0x4F0)
    pcm = (0x4AA, 0x4AB, 0x4AD, 0x4AF, 0x4B0, 0x4B3, 0x4B7, 0x4B9, 0x4BB, 0x4BF, 0x4C0, 0x4C4, 0x4C7, 0x4CB, 0x4CF, 0x4D3)
    for name, lst in (('synth path', synth), ('PCM tail', pcm)):
        for e in lst:
            out.append(tr(f'E: partial_ctrl_set entered at L:{e:04X} x3 ({name})', (zero + [f'call    !0{e:04X}h']) * 3,
                          setup=ins, psw=0x7000))
    for t in out:
        t['regs'] = regs()
    return out


bench.SETS.update({'q59b': q59b, 'q59': q59})

if __name__ == '__main__':
    bench.main()
