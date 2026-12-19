#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""rfcheck.py util_hier.rpt [--block] [--root INST]: the checks on a Vivado run's hierarchical utilisation report (tools/syn.sh).

Always (the check behind syn/neorv32_rf.xdc): the instance cpu_regfile_inst holds no RAMB36 /
RAMB18 but LUT RAM (the routed runs of the core comparison: 32 LUTRAMs).

--block (the run of the block flash_cpu; added after its first run built the page buffer in flip-flops:
fcpu_chan 1 988 LUT / 2 136 FF, no LUT RAM, the block 3 749 LUT / 3 410 FF): the page buffer is LUT RAM and the block
stays within its bounds. Vivado flattens the design and rebuilds the hierarchy for the report, booking cells to an
instance by its own rules: in the rerun the buffer's 96 RAMD64E stand in the top's own row
"(flash_cpu)", not in u_chan (LUTRAM 0 there), and fcpu_io's read multiplexer seems booked to u_core/u_bus. So the
check does not judge u_chan's row alone; it judges sums that hold whichever row the cells land in:
  LUT RAM outside u_core (the top's total minus u_core's: the core's register file and prefetch buffers are
    u_core's own)                                    >= BUF_LUTRAM_MIN
  u_chan + (flash_cpu) (the channel and what the top's own row holds)   logic LUT <= CHAN_LOGIC_MAX, FF <= CHAN_FF_MAX
    (logic = Total LUTs minus LUTRAMs: the buffer's LUT RAM is judged by the line above, wherever it is booked; the
    joined design's build 513e6f1b books its 96 LUT RAM cells to u_chan's own row, the block's rerun to the top's)
  flash_cpu                                          LUT <= BLOCK_LUT_MAX, FF <= BLOCK_FF_MAX
The bounds are the rerun's figures with room: the block 1 836 LUT / 1 350 FF
+5 %; the buffer's LUT RAM as
inferred is 96 (32 bit columns x 3: one write-address LUT and one per read address), at least 64 required (2 a bit
column is the least any LUT RAM form of a 64-deep column with two read addresses can take). The channel's logic
bound (changed with the join into the full design, after the joined build's last step failed on a LUT bound
that counted the buffer's LUT RAM once it was booked to u_chan): the larger of the two runs' figures, the joined
build's 149 logic LUT (the block's rerun: 73 + 9 = 82; the joined build books part of fcpu_io's multiplexer to u_chan
that the rerun booked to u_core) +10 %: 165; FF 91 +10 %. The first run's plant (u_chan 1 988 logic LUT / 2 136 FF in
flip-flops) still fails it.
--root INST (added for the joined design's build): the report is of a larger design; the
checks run on the subtree of the first instance named INST, or INST behind generate labels (the full design: u_fcpu, which
util_hier6.rpt names g_fcpu.u_fcpu; the register file sits five levels below the top), its own row "(INST)" taken as
"(flash_cpu)". Without the subtree the first
"u_core" of a full-design report would be vhla_synth_core, not the flash CPU's core.
rfcheck.py --nest IN OUT writes the block's report nested so (the check of --root: make check-fcpu-rfcheck).
One line "RF LUTRAM <n> RAMB36 <n> RAMB18 <n>" (with --block also "BLOCK ..."); exit 1 on any failure.
"""
import sys

BUF_LUTRAM_MIN = 64
CHAN_LOGIC_MAX = 165
CHAN_FF_MAX = 100
BLOCK_LUT_MAX = 1930
BLOCK_FF_MAX = 1420


def nest(src, dst):
    """the block's report as a full-design report would hold it (the check of --root): every row of the block two levels
    deeper, renamed u_fcpu, under the rows vhla_synth_top and u_core (whose u_core is not the flash CPU's), a row u_dbg
    behind it"""
    out, row = [], None
    for ln in open(src).read().splitlines():
        p = ln.split('|')
        if len(p) > 2 and (ln.startswith('| flash_cpu') or ln.startswith('|   ') or ln.startswith('| Instance')):
            name = p[1]
            if 'Instance' in name:
                p[1] = name + '    '
            else:
                ind = len(name) - len(name.lstrip(' '))
                p[1] = (' ' * (ind + 4) + name.strip().replace('flash_cpu', 'u_fcpu')).ljust(len(name) + 4)
                row = row or list(p)
            out.append('|'.join(p))
        else:
            out.append(ln)
    def mk(n, ind):
        r = list(row)
        r[1] = (' ' * ind + n).ljust(len(row[1]))
        return '|'.join(r)
    i = next(k for k, l in enumerate(out) if 'u_fcpu' in l)
    out[i:i] = [mk('vhla_synth_top', 1), mk('u_core', 3)]
    i = max(k for k, l in enumerate(out) if l.startswith('|') and len(l.split('|')) > 2 and l.split('|')[1].startswith('     '))
    out.insert(i + 1, mk('u_dbg', 5))
    open(dst, 'w').write('\n'.join(out) + '\n')


def rows(path, root=None):
    """the report's rows by instance name (the first of each name); with root only the subtree of the first row named
    root, the root renamed flash_cpu and its own row (root) renamed (flash_cpu)"""
    cols, out, depth = None, {}, None
    for ln in open(path):
        raw = ln.strip().strip('|').split('|')
        c = [x.strip() for x in raw]
        if c and c[0] == 'Instance':
            cols = c
            continue
        if not (cols and len(c) == len(cols) and c[0]):
            continue
        ind = len(raw[0]) - len(raw[0].lstrip(' '))
        name = c[0]
        if root is not None:
            if depth is None:
                if name != root and not name.endswith('.' + root):    # g_fcpu.u_fcpu: a generate label in front
                    continue
                depth = ind
                full = name
                name = 'flash_cpu'
            elif ind <= depth:
                break
            elif name == '(%s)' % full:
                name = '(flash_cpu)'
        if name not in out:
            out[name] = dict(zip(cols, c))
    return out


def main():
    if sys.argv[1] == '--nest':
        nest(sys.argv[2], sys.argv[3])
        return 0
    path = sys.argv[1]
    root = sys.argv[sys.argv.index('--root') + 1] if '--root' in sys.argv else None
    r = rows(path, root)
    if root is not None and 'flash_cpu' not in r:
        print('RF the instance %s is not in %s' % (root, path))
        return 1
    n = lambda v, k: float(v[k])
    rf = r.get('cpu_regfile_inst')
    if rf is None:
        print('RF cpu_regfile_inst missing from %s' % path)
        return 1
    bad = []
    line = 'RF LUTRAM %d RAMB36 %g RAMB18 %g' % (n(rf, 'LUTRAMs'), n(rf, 'RAMB36'), n(rf, 'RAMB18'))
    if not (n(rf, 'LUTRAMs') > 0 and n(rf, 'RAMB36') == 0 and n(rf, 'RAMB18') == 0):
        bad.append('the register file is not in LUT RAM')
    if '--block' in sys.argv:
        ch, top, core = r.get('u_chan'), r.get('flash_cpu'), r.get('u_core')
        if ch is None or top is None or core is None:
            print(line + ' BLOCK u_chan, u_core or flash_cpu missing from %s' % path)
            return 1
        own = r.get('(flash_cpu)', {'Total LUTs': 0, 'LUTRAMs': 0, 'FFs': 0})
        buf = n(top, 'LUTRAMs') - n(core, 'LUTRAMs')
        logic = lambda v: n(v, 'Total LUTs') - n(v, 'LUTRAMs')
        clut, cff = logic(ch) + logic(own), n(ch, 'FFs') + n(own, 'FFs')
        line += ' BLOCK LUT %d FF %d LUTRAM-outside-core %d CHAN+TOP logic LUT %d FF %d' % (
            n(top, 'Total LUTs'), n(top, 'FFs'), buf, clut, cff)
        if buf < BUF_LUTRAM_MIN:
            bad.append('the page buffer is not in LUT RAM (LUT RAM outside u_core %d < %d)' % (buf, BUF_LUTRAM_MIN))
        if clut > CHAN_LOGIC_MAX or cff > CHAN_FF_MAX:
            bad.append('u_chan + (flash_cpu) above %d logic LUT / %d FF' % (CHAN_LOGIC_MAX, CHAN_FF_MAX))
        if n(top, 'Total LUTs') > BLOCK_LUT_MAX or n(top, 'FFs') > BLOCK_FF_MAX:
            bad.append('flash_cpu above %d LUT / %d FF' % (BLOCK_LUT_MAX, BLOCK_FF_MAX))
    print(line + ('' if not bad else ' FAIL: ' + '; '.join(bad)))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
