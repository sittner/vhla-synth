#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Figure data: the FPGA clone's resources per block, as placed and routed in the whole instrument (hdl/vhla_synth).

  fig_clone_util.py UTIL_HIER_RPT BUILD_ID OUT_CSV OUT_TEX

UTIL_HIER_RPT is Vivado's hierarchical utilisation report of a stage-5 build (report_utilization -hierarchical,
depth 6: `make bitfile` writes util_hier6.rpt and copies it to build/hdl/vhla_synth/reports; never committed),
BUILD_ID the file with that build's identity (`make bitfile` writes it beside the bitstream). OUT_CSV gets one
row per block: LUT, FF, RAMB18 (a RAMB36 counts as two) and DSP; OUT_TEX the macro \\cloneutilbuild, the build the
figure shows (its caption prints it). The committed extract is build c1b89c52's; without a build of your own
data-clone.sh leaves it as it is.

There is no column for a block's own out-of-context synthesis any more: per-block synthesis is retired
(docs/checks.md "Retired"; bitfile is the synthesis that counts), so the only figures are the joined build's.

The report is read as a tree (an instance's depth from its indentation); the blocks are the rows under
vhla_synth_top/u_core (depth 2) and the three sound cores under u_core/u_snd (depth 3). What the report has no row for:
- the boot block (hdl/boot `boot`: the boot ROM and the boot-mode registers), `mem_eprom` and `mem_work` are folded
  into u_core's own cells by Vivado (no u_boot, u_rom, u_ram row). Their block RAMs are u_core's own RAMB36: the
  EPROM 14, the work RAM 2 and the boot ROM 1 (4 KiB, two RAMB18 halves) = CORE_RAMS (hdl/vhla_synth/README.md 4.1 and the
  block table of 8.2, whose row "boot, mem_eprom, mem_work" read 16 / 1 before the boot ROM grew to 4 KiB;
  docs/system.md 6.0.2). Their logic is counted in "glue".
- vhla_synth_snd places the reverb's working memory and the chorus's delay lines itself (hdl/vhla_synth/README.md 2): its own
  14 RAMB36 are the reverb's 12 and the chorus's 2 (the block table of hdl/vhla_synth/README.md 8.2) = SND_SPLIT.
"glue" is the rest of the total: the top level's own logic and u_core's own (the boot block, the memories' muxes).
The script fails loudly when the hierarchy is not the one expected (a child of vhla_synth_top, u_core or u_snd missing or
unknown), when the own block RAMs of u_core or u_snd differ from the constants, when the glue would hold a block RAM
or a DSP or be negative, and when the blocks do not sum to the report's totals in every column.
Public inputs only (a synthesis report of our own design).
"""
import re
import sys

SND_SPLIT = {'reverb + memory': 12, 'chorus + lines': 2}      # vhla_synth_snd's own RAMB36 (hdl/vhla_synth/README.md 8.2)
CORE_RAMS = 14 + 2 + 1                                        # u_core's own RAMB36: EPROM 14, work RAM 2, boot ROM 1
CORE_KIDS = {'u_vol', 'g_fcpu.u_fcpu', 'u_au', 'u_cpu', 'u_d550', 'u_dbg', 'u_hr', 'u_snd'}
SND_KIDS = {'u_ch', 'u_la', 'u_rv'}

# | Instance | Module | Total LUTs | Logic LUTs | LUTRAMs | SRLs | FFs | RAMB36 | RAMB18 | DSP Blocks |
ROW = re.compile(r'^\|(\s*)(\S+)\s*\|\s*\S+\s*\|\s*(\d+)\s*\|\s*\d+\s*\|\s*\d+\s*\|\s*\d+\s*\|\s*(\d+)\s*\|'
                 r'\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|')


def tree(path):
    """'vhla_synth_top/u_core/...' -> (lut, ff, ramb36, ramb18, dsp); a row "(name)" (an instance's own cells) is skipped"""
    out, stack = {}, []
    for line in open(path):
        m = ROW.match(line)
        if not m:
            continue
        depth = (len(m.group(1)) - 1) // 2
        name = m.group(2)
        if name.startswith('('):
            continue
        del stack[depth:]
        if len(stack) != depth:
            sys.exit(f'fig_clone_util: {path}: the row {name} has no parent at depth {depth - 1}')
        stack.append(name)
        out['/'.join(stack)] = tuple(int(m.group(i)) for i in range(3, 8))
    return out


def kids(t, parent):
    pre = parent + '/'
    return {k[len(pre):] for k in t if k.startswith(pre) and '/' not in k[len(pre):]}


def main():
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    rpt, bid, out, out_tex = sys.argv[1:]
    build = open(bid).read().strip()
    t = tree(rpt)
    # (the top level was called stage5_top until the rename to vhla_synth_top: the report of build c1b89c52 has that)
    top = 'stage5_top' if 'stage5_top' in t else 'vhla_synth_top'
    core, snd = top + '/u_core', top + '/u_core/u_snd'
    for need in (top, core, snd):
        if need not in t:
            sys.exit(f'fig_clone_util: {rpt} has no row {need}')
    for parent, want_kids in ((top, {'u_core'}), (core, CORE_KIDS), (snd, SND_KIDS)):
        if kids(t, parent) != want_kids:
            sys.exit(f'fig_clone_util: {parent} has the children {sorted(kids(t, parent))}, '
                     f'expected {sorted(want_kids)}')

    def r(name):
        return t[core + '/' + name]

    def s(name):
        return t[snd + '/' + name]

    snd36 = t[snd][2] - sum(s(k)[2] for k in SND_KIDS)
    snd18 = t[snd][3] - sum(s(k)[3] for k in SND_KIDS)
    if (snd36, snd18) != (sum(SND_SPLIT.values()), 0):
        sys.exit(f'fig_clone_util: vhla_synth_snd holds {snd36} RAMB36 / {snd18} RAMB18 itself, the split names '
                 f'{sum(SND_SPLIT.values())} / 0')
    core36 = t[core][2] - sum(r(k)[2] for k in CORE_KIDS)
    core18 = t[core][3] - sum(r(k)[3] for k in CORE_KIDS)
    if (core36, core18) != (CORE_RAMS, 0):
        sys.exit(f'fig_clone_util: vhla_synth_core holds {core36} RAMB36 / {core18} RAMB18 itself, '
                 f'expected {CORE_RAMS} / 0')

    def blk(lut, ff, r36, r18, dsp):
        return [lut, ff, 2 * r36 + r18, dsp]

    def add(a, b):
        return [x + y for x, y in zip(a, b)]
    b = {
        'CPU': blk(*r('u_cpu')),
        'LA32': blk(*s('u_la')),
        'reverb + memory': add(blk(*s('u_rv')), [0, 0, 2 * SND_SPLIT['reverb + memory'], 0]),
        'chorus + lines': add(blk(*s('u_ch')), [0, 0, 2 * SND_SPLIT['chorus + lines'], 0]),
        'audio output, volume': add(blk(*r('u_au')), blk(*r('u_vol'))),
        'bus, gate array, card': blk(*r('u_d550')),
        'HyperRAM unit': blk(*r('u_hr')),
        'flash CPU': blk(*r('g_fcpu.u_fcpu')),
        'EPROM, work RAM, boot ROM': [0, 0, 2 * CORE_RAMS, 0],
    }
    dbg = blk(*r('u_dbg'))
    want = blk(*t[top])
    glue = [want[i] - dbg[i] - sum(v[i] for v in b.values()) for i in range(4)]
    if glue[2] or glue[3] or glue[0] < 0 or glue[1] < 0:
        sys.exit(f'fig_clone_util: the glue would be {glue} (LUT, FF, RAMB18, DSP): the blocks do not cover the '
                 f'report\'s block RAMs / DSPs, or exceed its LUT / FF totals')
    b['glue'] = glue
    b['debug port (test only)'] = dbg
    tot = [sum(v[i] for v in b.values()) for i in range(4)]
    if tot != want:
        sys.exit(f'fig_clone_util: the blocks sum to {tot}, the report total is {want}')
    with open(out, 'w') as fh:
        fh.write(f'# generated by paper/tools/fig_clone_util.py from the stage-5 build\'s util_hier6.rpt (build {build}); '
                 f'device XC7S25: 14600 LUT, 29200 FF, '
                 f'90 RAMB18, 80 DSP\n')
        fh.write('i block lut ff ramb18 dsp\n')
        for i, (k, v) in enumerate(b.items()):
            fh.write(f'{i} {{{k}}} {v[0]} {v[1]} {v[2]} {v[3]}\n')
    with open(out_tex, 'w') as fh:
        fh.write(f'% generated by paper/tools/fig_clone_util.py: the build of data/clone-util.csv\n'
                 f'\\newcommand{{\\cloneutilbuild}}{{{build}}}\n')
    d = b['debug port (test only)']
    print(f'{out}: {len(b)} blocks; total {tot[0]} LUT, {tot[1]} FF, {tot[2]} RAMB18, {tot[3]} DSP; '
          f'without the debug port {tot[0] - d[0]} LUT, {tot[1] - d[1]} FF, {tot[2] - d[2]} RAMB18')


if __name__ == '__main__':
    main()
