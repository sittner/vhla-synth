#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Coverage of the D-550 firmware in the emulator against the tracer's code / data split (fwtrace.py).

  fwcov.py run [NAME ...]     run the emulator for every run of fw/cov/runs.txt (or the named ones) -> build/fw-cov/NAME.cov
  fwcov.py entries            write fw/cov/d550-v102.entries: what the trace needs from the runs and cannot read from the code
  fwcov.py check              compare the runs with the trace (make check-fw-cov); exit status 1 if they disagree
  fwcov.py image DESC OUT     a tone RAM or card image from its description (fw/cov/NAME.nvram / .card format)

fw/cov/runs.txt: one run per line, "NAME SECONDS [emulator options]"; if fw/cov/NAME.txt exists it is the run's --midi-in
script, fw/cov/NAME.keys its --keys script, fw/cov/NAME.nvram a tone RAM image and fw/cov/NAME.card a memory card
(image_file: lines "OFFSET hex bytes" over a fill of FF, "factory", "header", "fill XX"), written to build/fw-cov/NAME.nv
/ NAME.crd before the run, which names them in its options (--nvram-in / --card). The emulator writes with --cover (model/emu/d550.cpp):
  X VIEW ADDR COUNT                an executed instruction start; VIEW = L (0000-7FFF), B4 / B6 (the window with an EPROM
                                   bank), T0 / T1 (tone RAM), C2 / C3 (card), R (C000 and up)
  J VIEW ADDR VIEW ADDR COUNT TEXT a transfer the code does not spell out: BR / CALL with a register operand, and every BR /
                                   CALL from outside the window into it (which shows the bank)

The entries file holds only what is needed: 'X VIEW:ADDR run' for the first address of every executed stretch the trace
does not reach by itself, and 'J VIEW:ADDR VIEW:ADDR run' for a transfer whose target (or bank) the trace cannot read.
Coverage proves code; what no run executes proves nothing.
"""
import argparse
import collections
import os
import shlex
import subprocess
import sys

import fwtrace
from fwtrace import VIEWS, va

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COV = os.path.join(ROOT, 'fw', 'cov')
OUT = os.path.join(ROOT, 'build', 'fw-cov')
ENTRIES = os.path.join(COV, 'd550-v102.entries')
EPROM = os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin')
IROM = os.path.join(ROOT, 'roms', 'firmware', 'D550-uPD78312G-022-irom.bin')


def runs():
    out = []
    for ln in open(os.path.join(COV, 'runs.txt')):
        p = shlex.split(ln, comments=True)
        if p:
            out.append((p[0], p[1], p[2:]))
    return out


PATCHES = (0, 9, 20, 37, 63)      # patches of the factory bank the scripts send as build/fw-cov/p<N>.syx


def factory_memory(path=None):
    """The factory bank (assets/sysex/PN-D50-00.syx, the card PN-D50-00's content as bulk data) in the layout of the
    tone RAM and of a card (docs/firmware.md, "The memory"): {offset in the 32 KiB image: bytes}. 64 patches of 448
    bytes at 0040 (36) and 4000 (28), the sixteen reverb types 17-32 of 188 bytes at 7100, sent as two nibbles each,
    the low half first (nibble_merge, L:5352; findings D9). fwtooltest.py checks the image against the bytes the
    firmware's own bulk load stored in the run bulkload."""
    d = open(path or os.path.join(ROOT, 'assets', 'sysex', 'PN-D50-00.syx'), 'rb').read()
    data = b''.join(m[8:-1] for m in d.split(b'\xf7')[:-1])
    if len(data) != 64 * 448 + 16 * 376:
        sys.exit('%s: %d data bytes, not 34688' % (os.path.basename(path or 'PN-D50-00.syx'), len(data)))
    pat, rv = data[:64 * 448], data[64 * 448:]
    return {0x0040: pat[:36 * 448], 0x4000: pat[36 * 448:], 0x7100: bytes(rv[2 * i] | rv[2 * i + 1] << 4 for i in range(16 * 188))}


def image_file(src, dst):
    """A 32 KiB image from its description: lines "OFFSET hex bytes" over a fill of FF (offset in the image: T1:BF00
    and C3:BF00 are 7F00), in the order of the file; the line "factory" = the factory bank (factory_memory); the line
    "header" = the card's header as Int~Crd writes it (the 32 bytes of L:393F, from the EPROM image); "fill XX" = a
    new fill of the whole image; "copy SRC DST LEN" (hex) = bytes copied within the image. Written anew for every run."""
    img = bytearray(b'\xff' * 0x8000)
    for ln in open(src):
        q = ln.split('#')[0].split()
        if not q:
            continue
        if q[0] == 'factory':
            for off, b in factory_memory().items():
                img[off:off + len(b)] = b
        elif q[0] == 'header':
            img[0:32] = open(EPROM, 'rb').read()[0x393f:0x395f]
        elif q[0] == 'copy':                    # copy SRC DST LEN (hex): bytes within the image, in the file's order
            fr, to, n = (int(x, 16) for x in q[1:4])
            img[to:to + n] = img[fr:fr + n]
        elif q[0] == 'fill':
            img[:] = bytes([int(q[1], 16)]) * 0x8000
        else:
            b = bytes(int(x, 16) for x in q[1:])
            img[int(q[0], 16):int(q[0], 16) + len(b)] = b
    with open(dst, 'wb') as f:
        f.write(img)


def image_problems(cov=None, rs=None):
    """Every image description fw/cov/NAME.nvram / NAME.card must belong to a run NAME of runs.txt whose
    options name the file made from it (--nvram-in build/fw-cov/NAME.nv, --card build/fw-cov/NAME.crd), and an
    option that names such a file must have its description. Else the coverage and the shift test (fwshift.py, which
    passes runs.txt's options and nothing more) would run without the image. Returns the list of what is wrong."""
    cov = cov or COV
    rs = runs() if rs is None else rs
    opts = {name: o for name, _, o in rs}
    bad = []
    for ext, opt, out in (('.nvram', '--nvram-in', '.nv'), ('.card', '--card', '.crd')):
        for fn in sorted(os.listdir(cov)):
            if fn.endswith(ext):
                name, want = fn[:-len(ext)], 'build/fw-cov/' + fn[:-len(ext)] + out
                if name not in opts:
                    bad.append(f'fw/cov/{fn}: no run {name} in runs.txt')
                elif not any(o == opt and i + 1 < len(opts[name]) and opts[name][i + 1] == want for i, o in enumerate(opts[name])):
                    bad.append(f'fw/cov/{fn}: the run {name} does not name it: its options need "{opt} {want}"')
        for name, o in opts.items():
            for i, x in enumerate(o):
                if x == opt and i + 1 < len(o) and o[i + 1].startswith('build/fw-cov/') and not os.path.exists(
                        os.path.join(cov, os.path.basename(o[i + 1])[:-len(out)] + ext)):
                    bad.append(f'run {name}: {opt} {o[i + 1]} has no description fw/cov/{os.path.basename(o[i + 1])[:-len(out)]}{ext}')
    return bad


STAMP = os.path.join(OUT, 'inputs.sha256')
# what determines the runs' outputs: the emulator's sources as the Makefile builds
# build/d550emu (EMU_SRC, the headers, the two generators and their tables), the images it loads (EPROM, mask ROM, the
# PCM ROMs), this file (the options of every run) and the run list with each run's scripts, images and the files its
# MIDI script sends (@FILE, hashed by content: the build/fw-cov/*.syx this file writes from assets/sysex). Not the
# compiler and not CXXFLAGS (the same on this VM and the computing host: a different compiler is not seen)
STAMP_GLOBS = ('model/emu/*.cpp', 'model/emu/*.h', 'model/emu/*.py', 'model/emu/la32/*.cpp', 'model/emu/la32/*.h',
               'model/tools/dasm78k3/mame/*', 'docs/upd78312/timing_part*.csv', 'roms/pcm/*.bin',
               'roms/firmware/D550-V1.02.bin', 'roms/firmware/D550-uPD78312G-022-irom.bin', 'model/tools/fwcov.py',
               'model/tools/d50syx.py', 'assets/sysex/PN-D50-00.syx', 'fw/cov/runs.txt')


def stamp_inputs():
    """[(path relative to ROOT)] of every input of the run set (STAMP_GLOBS and each run's own files)"""
    import glob
    files = set()
    import cpuroot
    for g in STAMP_GLOBS:
        # in this tree and in the CPU tree (the emulator's CPU, the disassembler, the timing table), each file by the
        # name it has in its own tree (cpuroot.name): the stamp does not depend on where the CPU tree lies
        files |= {cpuroot.name(p) for r in {ROOT, cpuroot.CPU} for p in glob.glob(os.path.join(r, g))}
    for name, _, opts in runs():
        for ext in ('.txt', '.keys', '.nvram', '.card'):
            p = os.path.join(COV, name + ext)
            if os.path.exists(p):
                files.add(os.path.relpath(p, ROOT))
                if ext == '.txt':
                    for ln in open(p):
                        for w in ln.split('#')[0].split():
                            if w.startswith('@'):
                                files.add(os.path.normpath(w[1:]))
    return sorted(files)


def stamp_hash(override=None):
    """the SHA-256 over every input's name and content; a missing input gives None. override: {path: bytes} in place
    of a file's content (the planted faults of fwetimes.py: an input changed without touching the tree)"""
    import hashlib
    h = hashlib.sha256()
    import cpuroot
    for f in stamp_inputs():
        p = os.path.join(ROOT, f)
        if not os.path.exists(p) and os.path.exists(cpuroot.cpu(f)):
            p = cpuroot.cpu(f)                  # a CPU file, in the CPU tree (stamp_inputs names it so)
        if override and f in override:
            data = override[f]
        elif not os.path.isfile(p):
            return None
        else:
            data = open(p, 'rb').read()
        h.update(f.encode() + b'\0' + hashlib.sha256(data).digest())
    return h.hexdigest()


def stamp_state(override=None):
    """('current' | 'STALE' | 'NONE', the stamp's hash or None, today's hash)"""
    now = stamp_hash(override)
    if not os.path.exists(STAMP):
        return 'NONE', None, now
    rec = open(STAMP).read().split()[0]
    return ('current' if rec == now else 'STALE'), rec, now


def run(names):
    bad = image_problems()
    if bad:
        sys.exit('fwcov.py run: ' + '; '.join(bad))
    os.makedirs(OUT, exist_ok=True)
    # a run set is stamped only when every run of runs.txt was made from the same inputs: any run removes the stamp,
    # the complete set (no names) writes it at its end
    if os.path.exists(STAMP):
        os.remove(STAMP)
    for n in PATCHES:
        subprocess.run([sys.executable, os.path.join(ROOT, 'model', 'tools', 'd50syx.py'), 'temp',
                        os.path.join(ROOT, 'assets', 'sysex', 'PN-D50-00.syx'), str(n), '-o', os.path.join(OUT, f'p{n}.syx')],
                       check=True, capture_output=True)
    # the factory bank as handshake messages for the bulk load run: every DT1 (12H) as DAT (42H), then EOD (45H)
    msgs = open(os.path.join(ROOT, 'assets', 'sysex', 'PN-D50-00.syx'), 'rb').read().split(b'\xf7')[:-1]
    with open(os.path.join(OUT, 'bank-dat.syx'), 'wb') as f:
        f.write(b''.join(m[:4] + b'\x42' + m[5:] + b'\xf7' for m in msgs) + bytes([0xf0, 0x41, msgs[0][2], 0x14, 0x45, 0xf7]))
    todo = [r for r in runs() if not names or r[0] in names]

    def one(r):
        name, secs, opts = r
        cmd = [os.path.join(ROOT, 'build', 'd550emu'), '--irom', IROM, '--eprom', EPROM, '--seconds', secs,
               '--cover', os.path.join(OUT, name + '.cov'), '--lcd-log', os.path.join(OUT, name + '.lcd'),
               '--midi-out', os.path.join(OUT, name + '.out'),
               # per entry calls, stack depth and time, the pass of the main loop and the two timer
               # handlers (.calls); every data access below the SFRs counted by address and instruction (.wsum)
               '--calls', os.path.join(OUT, name + '.calls'), '--mark', 'L:243D', '--mark', 'L:2015', '--mark', 'L:2018',
               '--watch', '0000-FEFF', '--watch-sum', os.path.join(OUT, name + '.wsum'),
               # every write to the tone RAM and the card window with its time and instruction (.nvlog)
               '--nv-log', os.path.join(OUT, name + '.nvlog')] + opts
        # fw/cov/NAME.nvram describes a tone RAM image, fw/cov/NAME.card a memory card (image_file).
        # The run names the file in its options of runs.txt (--nvram-in build/fw-cov/NAME.nv, --card build/fw-cov/NAME.crd):
        # the emulator only reads it, so the shift test's runs (fwshift.py, which knows runs.txt and nothing of this
        # function) get the same image
        for ext, out in (('.nvram', '.nv'), ('.card', '.crd')):
            if os.path.exists(os.path.join(COV, name + ext)):
                image_file(os.path.join(COV, name + ext), os.path.join(OUT, name + out))
        for ext, opt in (('.txt', '--midi-in'), ('.keys', '--keys')):
            if os.path.exists(os.path.join(COV, name + ext)):
                cmd += [opt, os.path.join(COV, name + ext)]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        with open(os.path.join(OUT, name + '.log'), 'w') as f:
            f.write(' '.join(cmd) + '\n' + r.stdout + r.stderr)
        return name, secs, r.returncode

    h0 = stamp_hash()          # (after the .syx files above: the MIDI scripts send them)
    from concurrent.futures import ThreadPoolExecutor
    # FWCOV_JOBS: emulators at once (this VM's rule, docs/checks.md 5: no more than 2 beside other sessions)
    with ThreadPoolExecutor(max_workers=int(os.environ.get('FWCOV_JOBS', '0')) or os.cpu_count() or 4) as ex:
        for name, secs, rc in ex.map(one, todo):
            if rc:
                sys.exit(f'{name}: emulator failed, see build/fw-cov/{name}.log')
            nx = sum(1 for ln in open(os.path.join(OUT, name + '.cov')) if ln.startswith('X'))
            print(f'{name:<12} {secs:>5} s  {nx:6d} addresses executed, {os.path.getsize(os.path.join(OUT, name + ".out"))} MIDI bytes out')
    if not names:
        if stamp_hash() != h0:
            sys.exit('fwcov.py run: an input changed while the runs ran: no stamp written (run again)')
        with open(STAMP, 'w') as f:
            f.write(h0 + '\n# the SHA-256 of the inputs of this run set (model/tools/fwcov.py stamp_inputs), written at the end of\n'
                    '# a complete make fw-cov; make check-fw-etimes refuses the set when today\'s inputs hash otherwise\n'
                    + ''.join(f'#   {x}\n' for x in stamp_inputs()))
        print(f'fw-cov: stamp {os.path.relpath(STAMP, ROOT)} written (sha256 {h0[:12]})')


def load():
    """{run: (executed {(view, addr)}, transfers {((view, pc), (view, addr)): text})} in the order of runs.txt."""
    out = collections.OrderedDict()
    for name, _, _ in runs():
        path = os.path.join(OUT, name + '.cov')
        if not os.path.exists(path):
            sys.exit(f'{path} missing: make fw-cov')
        xs, js = set(), {}
        for ln in open(path):
            p = ln.split(None, 6)
            if p[0] == 'X':
                xs.add((p[1], int(p[2], 16)))
            else:
                js[((p[1], int(p[2], 16)), (p[3], int(p[4], 16)))] = p[6].strip()
        out[name] = (xs, js)
    return out


def tracer(entries):
    return fwtrace.trace(fwtrace.load(EPROM, IROM), (), entries, fwtrace.load_low(EPROM),
                         fwtrace.read_sigs(os.path.join(ROOT, 'fw', 'd550-v102.sig')))


def rom_of(t, v, a):
    """An address executed in RAM that a traced MOVBK fills from ROM (the tracer's ramcopy) is the ROM address it is a
    copy of; every other address is itself."""
    if v == 'R':
        for dst, n, sv, rom, ev in t.ramcopy:
            if dst <= a < dst + n:
                return sv, rom + a - dst
    return v, a


def missing(t, cov):
    """(executed addresses that are no instruction start, transfers the trace does not have), each with its first run."""
    xs, js = {}, {}
    for name, (x, j) in cov.items():
        for (v, a) in x:
            rv, ra = rom_of(t, v, a)
            if rv not in VIEWS or ra not in t.code[rv]:
                xs.setdefault((v, a), name)
        for (frm, to), txt in j.items():
            if frm[0] in VIEWS and to not in [(tv, tg) for k, tv, tg in t.succ[frm]]:
                js.setdefault((frm, to), name)
    return xs, js


def entries():
    cov = load()
    tmp = ENTRIES + '.tmp'
    lines = []
    for it in range(200):
        with open(tmp, 'w') as f:
            f.write('\n'.join(lines) + '\n')
        t = tracer(tmp)
        xs, js = missing(t, cov)
        # a bank the trace only assumed ([O]: one bank holds code there) is replaced by the run that showed it
        for name, (x, j) in cov.items():
            for (frm, to) in j:
                if t.bank_calls.get(frm, (None, None, ''))[2].startswith('[O]') and t.bank_calls[frm][:2] == to:
                    js.setdefault((frm, to), name)
        new = []
        for (frm, to), name in sorted(js.items()):
            if to[0] in VIEWS:
                new.append('J %s %s %s' % (va(*frm), va(*to), name))
        if not new:
            # heads of the executed stretches the trace does not reach: an address whose predecessor in the listing was
            # not executed-and-missing as well. One head per stretch and round, so that the trace finds the rest itself.
            byview = collections.defaultdict(list)
            for (v, a), name in xs.items():
                if v in VIEWS:
                    byview[v].append(a)
            for v, addrs in sorted(byview.items()):
                addrs.sort()
                prev = None
                for a in addrs:
                    if prev is None or a - prev > 8:
                        new.append('X %s %s' % (va(v, a), xs[(v, a)]))
                    prev = a
        new = [x for x in new if x not in lines]
        if not new:
            break
        lines += new
        print(f'round {it}: {len(new)} new lines')
    os.remove(tmp)
    head = ['# Entries of the D-550 v1.02 firmware that the tracer cannot read from the code, with the emulator run that showed',
            '# them (fw/cov/runs.txt). Written by model/tools/fwcov.py entries; checked by make check-fw-cov.',
            '#   X VIEW:ADDR run              executed, and not reached from the vector table by the trace',
            '#   J VIEW:ADDR VIEW:ADDR run    a transfer seen at this instruction: the bank of a call into the window that the',
            '#                                P0 state does not give, or the target of a BR / CALL with a register operand']
    with open(ENTRIES, 'w') as f:
        f.write('\n'.join(head + sorted(lines)) + '\n')
    print(f'{ENTRIES}: {sum(1 for x in lines if x[0] == "X")} entries, {sum(1 for x in lines if x[0] == "J")} transfers')


def check():
    cov = load()
    t = tracer(ENTRIES)
    xs, js = missing(t, cov)
    bad = 0
    print('run           executed   of traced code (instructions)      not an instruction start   transfers not in the trace')
    allx = set()
    for name, (x, j) in cov.items():
        allx |= {rom_of(t, *k) for k in x}
        nx = sum(1 for k in x if k in xs)
        nj = sum(1 for k in j if k in js)
        tot = sum(len(t.code[v]) for v in VIEWS)
        print(f'{name:<12} {len(x):9d}   {100 * len(x) / tot:5.1f} %                             {nx:6d}                     {nj:6d}')
    for (v, a), name in sorted(xs.items()):
        bad += 1
        where = 'outside the ROM views' if v not in VIEWS else 'not an instruction start of the source'
        print(f'  executed {va(v, a)} ({name}): {where}')
    for (frm, to), name in sorted(js.items()):
        bad += 1
        print(f'  transfer {va(*frm)} -> {va(*to)} ({name}): not in the trace')
    for v in VIEWS:
        n = len(t.code[v])
        e = sum(1 for a in t.code[v] if (v, a) in allx)
        nb = sum(t.code[v].values())
        eb = sum(n_ for a, n_ in t.code[v].items() if (v, a) in allx)
        print(f'{v:<3} {e:5d} of {n:5d} instructions executed in some run ({eb} of {nb} bytes)')
    for b in image_problems():
        bad += 1
        print('  ' + b)
    xe, je = fwtrace.read_entries(ENTRIES)
    print(f'entries file: {len(xe)} executed entries the trace did not reach, {len(je)} transfers it could not read')
    print('check-fw-cov: ' + ('FAILED, %d differences' % bad if bad else 'every executed address is an instruction start of the source'))
    sys.exit(1 if bad else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['run', 'entries', 'check', 'image'])
    ap.add_argument('names', nargs='*')
    a = ap.parse_args()
    if a.cmd == 'run':
        run(a.names)
    elif a.cmd == 'entries':
        entries()
    elif a.cmd == 'image':
        if len(a.names) != 2:
            sys.exit('fwcov.py image DESCRIPTION OUT: a 32 KiB image from its description (image_file)')
        image_file(*a.names)
    else:
        check()


if __name__ == '__main__':
    main()
