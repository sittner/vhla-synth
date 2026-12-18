#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""fwsize.py: the flash CPU program's size per build (fw/flash/Makefile `sizes`).

For each ELF (build/flash/<compiler>-<isa>/fcpu.elf):
  - per module .text / .rodata / .data / .bss from the link map (GNU ld's and lld's formats both read);
  - the stack: the deepest path of the linked code's call graph from _start, each function's frame read from its
    prologue (addi sp,sp,-N), calls from jal / call (a tail call `j f` counted as a call: the safe side); an indirect
    call (jalr through a register other than a return) is reported, it would make the figure a lower bound;
  - the total the program RAM must hold (everything + the stack), and the RAMB18 it takes as hdl/flash_cpu's
    rtl/fcpu_mem.vhd builds it: banks of 1K x 32 (4 KiB), one RAMB36 = 2 RAMB18 each. Two ports that both read
    need the true dual-port mode, where a RAMB18 is at most 18 bits wide: 2 KiB per RAMB18 is reached only in whole
    1K x 32 banks (the first table counted 2 KiB pieces, which Vivado cannot build).

    fwsize.py [--limit BUILD=BYTES ...] ELF ...
--limit: the bound a build's total (RAM: everything + the stack) must keep (docs/checks.md `flash-fw-sizes`: gcc
RV32IC at most 11 KiB = 11 264 bytes); a build over its bound is marked OVER LIMIT and the exit status is 1 (the
table is still printed).
"""
import re, subprocess, sys, os
from collections import defaultdict

OBJDUMP = 'riscv64-unknown-elf-objdump'
SECS = ('text', 'rodata', 'data', 'bss')

def sec_kind(name):
    n = name.lstrip('.')
    for k in ('text', 'rodata', 'srodata', 'data', 'sdata', 'bss', 'sbss'):
        if n == k or n.startswith(k + '.'):
            return {'srodata': 'rodata', 'sdata': 'data', 'sbss': 'bss'}.get(k, k)
    return None

def map_modules(path):
    """{module: {kind: bytes}} from a GNU ld or lld map"""
    out = defaultdict(lambda: defaultdict(int))
    lines = open(path).read().splitlines()
    if lines and lines[0].split()[:3] == ['VMA', 'LMA', 'Size']:          # lld
        for l in lines:
            m = re.match(r'\s+[0-9a-f]+\s+[0-9a-f]+\s+([0-9a-f]+)\s+\d+\s+(\S+\.o):\((\S+)\)', l)
            if m:
                k = sec_kind(m.group(3))
                if k:
                    out[os.path.basename(m.group(2))[:-2]][k] += int(m.group(1), 16)
        return out
    pend = None                                                            # GNU ld
    for l in lines:
        m = re.match(r'^ (\.\S+)\s+0x[0-9a-f]+\s+0x([0-9a-f]+)\s+(\S+\.o)$', l)
        if m:
            k = sec_kind(m.group(1))
            if k:
                out[os.path.basename(m.group(3))[:-2]][k] += int(m.group(2), 16)
            pend = None
            continue
        m = re.match(r'^ (\.\S+)$', l)
        if m:
            pend = m.group(1)
            continue
        m = re.match(r'^\s+0x[0-9a-f]+\s+0x([0-9a-f]+)\s+(\S+\.o)$', l)
        if m and pend:
            k = sec_kind(pend)
            if k:
                out[os.path.basename(m.group(2))[:-2]][k] += int(m.group(1), 16)
        pend = None
    return out

def stack(elf):
    r = subprocess.run([OBJDUMP, '-d', '--no-show-raw-insn', elf], capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():          # an empty listing would count the stack as 0
        sys.exit(f'fwsize: {OBJDUMP} -d {elf} failed (exit {r.returncode}): {r.stderr.strip()[:200]}')
    dis = r.stdout
    frame, calls, indirect = {}, defaultdict(set), []
    cur = None
    for l in dis.splitlines():
        m = re.match(r'^[0-9a-f]+ <([^>+]+)>:$', l)
        if m:
            cur = m.group(1)
            frame.setdefault(cur, 0)
            continue
        if not cur or not re.match(r'^\s+[0-9a-f]+:', l):
            continue
        ins = l.split(':', 1)[1].strip()
        m = re.match(r'(?:c\.)?addi(?:16sp)?\s+sp,\s*sp,\s*-(\d+)', ins)
        if m and cur != '_start':        # _start sets sp (la sp, __stack_top): not a frame
            frame[cur] = max(frame[cur], int(m.group(1)))
            continue
        m = re.match(r'(?:c\.)?(jal|j)\s+[0-9a-f]+\s+<([^>+]+)>', ins)
        if m and m.group(2) != cur:
            calls[cur].add(m.group(2))
            continue
        if re.match(r'(?:c\.)?jalr\b', ins):
            indirect.append((cur, ins))
    best = {}
    def depth(f, path):
        if f in path:
            raise SystemExit('fwsize: recursion through %s' % f)
        if f in best:
            return best[f]
        d = frame.get(f, 0) + max([depth(c, path | {f}) for c in calls[f] if c in frame] or [0])
        best[f] = d
        return d
    return depth('_start', frozenset()), indirect

def ramb18(total):
    """the RAMB18 of the program RAM for `total` bytes and its size in KiB: whole banks of 4 KiB, 2 RAMB18 each"""
    banks = -(-total // 4096)
    return 2 * banks, 4 * banks

def main():
    rows, limits, elfs = [], {}, []
    args = sys.argv[1:]
    while args:
        a = args.pop(0)
        if a == '--limit':
            b, n = args.pop(0).split('=')
            limits[b] = int(n)
        else:
            elfs.append(a)
    print('# fw/flash sizes (hdl/flash_cpu/tools/fwsize.py): bytes per module from the link map; stack = the deepest')
    print('# call path from _start in the linked code; RAM = text + rodata + data + bss + stack')
    for elf in elfs:
        build = os.path.basename(os.path.dirname(elf))
        mods = map_modules(elf + '.map')
        st, ind = stack(elf)
        tot = {k: sum(mods[m][k] for m in mods) for k in SECS}
        ram = sum(tot.values()) + st
        r18, kib = ramb18(ram)
        isa = build.split('-', 1)[1] if '-' in build else ''
        lim = 12288 if 'c' in isa[4:] else 16384          # the program RAM the build is meant for (Makefile `ram`)
        top = subprocess.run(['riscv64-unknown-elf-nm', elf], capture_output=True, text=True).stdout
        top = int(re.search(r'^([0-9a-f]+) \S __stack_top$', top, re.M).group(1), 16)
        over = top > lim         # link.ld's end (the stack room's top) past the RAM: it does not link there
        print('\n## %s' % build)
        print('%-8s %7s %7s %7s %7s' % ('module', 'text', 'rodata', 'data', 'bss'))
        for m in sorted(mods):
            print('%-8s %7d %7d %7d %7d' % (m, *(mods[m][k] for k in SECS)))
        print('%-8s %7d %7d %7d %7d' % ('total', *(tot[k] for k in SECS)))
        print('stack %d bytes%s' % (st, '' if not ind else '; INDIRECT CALLS: %s' % ind))
        print('RAM %d bytes -> %d KiB = %d RAMB18%s' % (ram, kib, r18, '' if not over else '; OVER: does not link in its %d bytes with the 768-byte stack room' % lim))
        rows.append((build, tot, st, ram, r18, lim, over))
    bad = []
    for b, n in sorted(limits.items()):
        row = [r for r in rows if r[0] == b]
        if not row:
            bad.append('%s: no such build among the ELFs' % b)
        elif row[0][3] > n:
            bad.append('%s: %d bytes in all, over its limit of %d' % (b, row[0][3], n))
    print('\n## summary')
    print('%-14s %7s %7s %7s %7s %7s %8s %7s' % ('build', 'text', 'rodata', 'data', 'bss', 'stack', 'RAM', 'RAMB18'))
    for b, t, st, ram, r, lim, over in rows:
        print('%-14s %7d %7d %7d %7d %7d %8d %7d%s' % (b, t['text'], t['rodata'], t['data'], t['bss'], st, ram, r,
                                                       '' if not over else '  OVER %d' % lim))
    for b, n in sorted(limits.items()):
        print('limit %s: %d bytes in all' % (b, n))
    for m in bad:
        print('OVER LIMIT %s' % m)
        print('fwsize: OVER LIMIT %s' % m, file=sys.stderr)
    return 1 if bad else 0

sys.exit(main())
