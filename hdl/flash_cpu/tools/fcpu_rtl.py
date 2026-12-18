#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""fcpu_rtl.py: the flash CPU's program on the RTL (hdl/flash_cpu/README.md 4): tb_flash_cpu in GHDL, judged.

    fcpu_rtl.py [--store formatted|blank] [--cut N --res R] [--micron] [--pcm] [--keep] SCEN
    SCEN: boot | entry | record | cut | cmds (tb/tb_flash_cpu.vhd's header)

The flash image: our own directory and fixed images (license-clean test bytes: mask ROM 8 KiB, EPROM 64 KiB, PCM A
4 KiB, PCM B 4 KiB: every image present; an absent one is RESULT 6) and the slot store either formatted (the host judge's plain-poweron setup, 65 records: built
with fw/flash's fcpu-judge) or blank (the load formats it). The run's dumps are judged against the reference reader
(fw/flash's fcpu-ref, which shares no source with the program):
  - the flash model saw no protocol violation and the gate refused nothing;
  - the store after the run has a valid header and 65 counted ids; every other slot blank (the clean-up);
  - every id's working copy and shadow in the HyperRAM = fcpu-ref --image; the labels = fcpu-ref's; the card base and
    register = the selection and its flags;
  - the fixed images in their sinks (the mask ROM and EPROM block RAMs, the HyperRAM's EPROM 0000-1FFF and PCM A);
  - the scenario's own statement (boot: the flash unchanged; entry: one entry, its byte; record: the new record, the
    old slot erased; cut: old or new; cmds: each command's RESULT and effect);
  - the figures: "loaded" in clocks, the stack's deepest point beside the linked size, the run's wall time.
Exit 0 = PASS. Products in build/hdl/flash_cpu/rtl/<run>/.
"""
import argparse, os, re, shutil, struct, subprocess, sys, time, zlib, random

R = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
FC = os.path.join(R, 'hdl', 'flash_cpu')
W = os.path.join(R, 'build', 'hdl', 'flash_cpu', 'rtl')
NEO = os.path.join(R, 'hdl', 'ext', 'neorv32', 'rtl', 'core')
NEO_FILES = ['package', 'prim', 'cpu_decompressor', 'cpu_frontend', 'cpu_control', 'cpu_hwtrig', 'cpu_counters',
             'cpu_alu_shifter', 'cpu_alu_muldiv', 'cpu_alu_bitmanip', 'cpu_alu_fpu', 'cpu_alu_cond', 'cpu_alu_crypto',
             'cpu_alu_cfu', 'cpu_alu', 'cpu_lsu', 'cpu_pmp', 'cpu_trace', 'cpu_regfile', 'cpu']
RTL = [os.path.join(R, 'hdl', 'boot', 'rtl', 'boot_spi.vhd')] + \
      [os.path.join(FC, 'rtl', f + '.vhd') for f in ('fcpu_mem', 'fcpu_dbus', 'fcpu_neorv32', 'fcpu_spi', 'fcpu_crc',
                                                    'fcpu_chan', 'fcpu_hr', 'fcpu_io', 'flash_cpu')]
TB = [os.path.join(FC, 'tb', f + '.vhd') for f in ('fcpu_flash', 'fcpu_hrmodel', 'tb_flash_cpu')]
BUILD = os.path.join(R, 'build', 'flash', 'gcc-rv32ic')
HOST = os.path.join(R, 'build', 'flash', 'host')
CLK = 98.304e6
# GHDL's GCC back end (an executable per build; about 1.6 times the mcode back end's speed on this bench,
# measured 2026-12-10); its processes need a large stack (the memories are on the heap, the aggregates are not)
GHDL = 'ghdl-gcc'


def nostack():
    import resource
    resource.setrlimit(resource.RLIMIT_STACK, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
FLASH = 0x800000
FIX_OFF = [0x210000, 0x220000, 0x240000, 0x280000]
# the slot stores, each the store a host judge scenario's setup leaves (fw/flash/judge/scen.c): formatted = the 65
# records of the format; cards = that, then cards 0-3 written (card 0 by the firmware: data in its image); full =
# every one of the 65 logs full (the program's boot worst case: 4 688 860 bytes read)
STORES = {'formatted': 'plain-poweron', 'cards': 'pf-back', 'full': 'boot-full-logs'}


def sh(cmd, cwd, log, timeout=600):
    with open(os.path.join(cwd, log), 'a') as f:
        f.write('$ ' + ' '.join(cmd) + '\n')
        f.flush()
        r = subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, timeout=timeout)
    if r.returncode:
        raise RuntimeError('%s failed (%s/%s)' % (cmd[0], cwd, log))


def elf_sym(name):
    """a linker symbol of the program, from the link map (a host without the RISC-V tools runs the copied build)"""
    for ln in open(os.path.join(BUILD, 'fcpu.elf.map')):
        m = re.match(r'\s+0x([0-9a-f]+)\s+%s = \.' % re.escape(name), ln)
        if m:
            return int(m.group(1), 16)
    raise KeyError(name)


def build(prog='fcpu'):
    """the GHDL library: NEORV32, the program's package, our RTL, the bench (one build for every run of a program:
    lib/ for the program, libbench/ for the cycle bench's)"""
    if shutil.which('riscv64-unknown-elf-gcc'):          # (a compute host without it runs the build copied to it)
        subprocess.run(['make', '-s', '-C', os.path.join(R, 'fw', 'flash'), 'rv32', 'bench', 'judge'], check=True)
    d = os.path.join(W, 'lib' if prog == 'fcpu' else 'lib' + prog)
    os.makedirs(os.path.join(d, 'neorv32'), exist_ok=True)
    nd = os.path.join(d, 'neorv32')
    if not os.path.exists(os.path.join(nd, 'neorv32-obj08.cf')):
        for f in NEO_FILES:
            sh([GHDL, '-a', '--std=08', '-O2', '--work=neorv32', os.path.join(NEO, 'neorv32_%s.vhd' % f)], nd, 'lib.log')
    sh(['python3', os.path.join(FC, 'tools', 'bin2pkg.py'), os.path.join(BUILD, prog + '.bin'), 'prog_pkg.vhd'], d,
       'build.log')
    opt = ['--std=08', '-frelaxed', '-O2', '-Pneorv32']
    for f in ['prog_pkg.vhd'] + RTL + TB:
        sh([GHDL, '-a'] + opt + [f], d, 'build.log')
    sh([GHDL, '-e'] + opt + ['tb_flash_cpu'], d, 'build.log')
    return d


def test_bytes(seed, n):
    r = random.Random(seed)
    return bytes(r.randrange(256) for _ in range(n))


def fixed_images():
    return [test_bytes(1, 0x2000), test_bytes(2, 0x10000), test_bytes(3, 0x1000), test_bytes(4, 0x1000)]


def make_image(store, path):
    """our directory (hdl/boot/README.md 3, fw/flash/boot.c) and test images; the store formatted or blank"""
    f = bytearray(b'\xff' * FLASH)
    if store in STORES:
        src = os.path.join(W, store + '.bin')
        judge = os.path.join(HOST, 'fcpu-judge')
        if not os.path.exists(src) or os.path.getmtime(src) < os.path.getmtime(judge):
            # made again when the judge (the program's host build) is newer: a store from an older program is not
            # what the program expects (jfull once ran on a store formatted by an older program, without
            # the signature and the taken mark)
            env = dict(os.environ, FCPU_DUMP_SETUP=src)
            subprocess.run([os.path.join(HOST, 'fcpu-judge'), '--scenario', STORES[store], '--no-cuts'],
                           env=env, check=True, stdout=subprocess.DEVNULL)
        f[0x300000:] = open(src, 'rb').read()[0x300000:]
    d = bytearray(0x94)
    d[0:8] = b'D550BOOT'
    d[8] = 1
    d[9] = 8
    d[0x0A] = 0x00
    d[0x0B] = 0xFF
    for i, img in enumerate(fixed_images() + [None] * 4):
        e = 0x10 + 16 * i
        if img is None:
            d[e:e + 16] = b'\xff' * 16
            continue
        d[e] = i
        struct.pack_into('<III', d, e + 4, FIX_OFF[i], len(img), zlib.crc32(img))
        f[FIX_OFF[i]:FIX_OFF[i] + len(img)] = img
    struct.pack_into('<I', d, 0x90, zlib.crc32(bytes(d[:0x90])))
    f[0x200000:0x200000 + 0x94] = d
    open(path, 'wb').write(f)
    return bytes(f)


def ref_view(path):
    out = subprocess.run([os.path.join(HOST, 'fcpu-ref'), path], capture_output=True, text=True)
    sel = None
    ids = {}
    for ln in out.stdout.splitlines():
        m = re.match(r'selection (\S+)', ln)
        if m:
            sel = None if m.group(1) == 'none' else int(m.group(1), 16)
        m = re.match(r"\s*(\d+|tone)\s+slot\s+(\d+)\s+number\s+(\S+)\s+(\S+)\s+'(.{16})'", ln)
        if m:
            idx = 64 if m.group(1) == 'tone' else int(m.group(1))
            ids[idx] = dict(slot=int(m.group(2)), flags=m.group(4), label=m.group(5))
    return out.returncode, sel, ids, out.stdout


def ref_image(path, idx, tmp):
    rc = subprocess.run([os.path.join(HOST, 'fcpu-ref'), path, '--image', 'ffff' if idx == 64 else '%x' % idx, tmp],
                        capture_output=True, text=True).returncode
    return open(tmp, 'rb').read() if rc == 0 else None


def ref_slots(path):
    out = subprocess.run([os.path.join(HOST, 'fcpu-ref'), path, '--slots'], capture_output=True, text=True).stdout
    return out.splitlines()


def judge(scen, d, out, img_in, fails):
    def fail(s):
        fails.append(s)
    lines = out.splitlines()
    get = lambda k: [ln.split()[1:] for ln in lines if ln.startswith(k + ' ')]
    end = get('END')
    if not end:
        fail('the run did not end (%s)' % (lines[-1] if lines else 'no output'))
        return {}
    steps = get('STEPS')[0]
    if int(steps[2]) != 0:
        fail('flash protocol violations: %s' % steps[2])
    if int(steps[4]) != 0:
        fail('the gate refused %s commands (dropped PP / SE)' % steps[4])
    fx = fixed_images()
    hr = open(os.path.join(d, 'hr_out.bin'), 'rb').read()
    roms = open(os.path.join(d, 'roms_out.bin'), 'rb').read()
    fl = os.path.join(d, 'flash_out.bin')
    if roms[:0x2000] != fx[0]:
        fail('the mask ROM block RAM differs from the image')
    if roms[0x2000 + 0x2000:0x2000 + 0x10000] != fx[1][0x2000:]:
        fail('the EPROM block RAM 2000-FFFF differs from the image')
    if hr[0x110000:0x112000] != fx[1][:0x2000]:
        fail('the HyperRAM EPROM 0000-1FFF differs from the image')
    pcm_a = bytes((i * 13 + 1) % 256 for i in range(256)) * 16 if scen == 'cmds' else fx[2]   # (cmds: STORE_FIXED)
    if hr[0x040000:0x041000] != pcm_a:
        fail('the HyperRAM PCM A differs from the image')
    if hr[0x080000:0x081000] != fx[3]:
        fail('the HyperRAM PCM B differs from the image')
    st = int(get('STACK')[0][0])
    if scen in ('fixed', 'format1'):
        pr = get('PROGRESS')[0]
        if int(pr[2], 16):
            fail('RESULT %s after the fixed images' % pr[2])
        tmp = os.path.join(d, 'img.tmp')
        if scen == 'fixed':
            if open(fl, 'rb').read() != img_in:
                fail('a plain power-on wrote the flash')
            ref = ref_image(os.path.join(d, 'flash.bin'), 0, tmp)
            if hr[0x200000:0x208000] != ref or hr[0x400000:0x408000] != ref:
                fail('card 0 in the HyperRAM (working copy / shadow) differs from fcpu-ref --image 0')
        else:
            rc, sel, ids, txt = ref_view(fl)
            # the other slots: blank, or prepared by the format (clean: the erase signature) or the next record's
            # slot opened (the format goes on behind PROGRESS 81H; the run ends there)
            sl = [ln for ln in ref_slots(fl) if not re.match(r'slot\s+\d+\s+\S+\s+(blank|clean|opened)\s*$', ln)]
            if list(ids) != [0] or ids[0]['label'] != 'CARD 00         ' or ids[0]['flags'] != 'w' or len(sl) != 1:
                fail("the format's first record: fcpu-ref sees %s, slots %s" % (ids, sl))
            ref = ref_image(fl, 0, tmp)
            if ref != b'\xff' * 0x8000 or hr[0x200000:0x208000] != ref or hr[0x400000:0x408000] != ref:
                fail('card 0 (the empty card) in the flash or the HyperRAM is not all FFH')
        return dict(loaded=[int(pr[1])], stack=st, end=int(end[0][0]))
    loaded = get('LOADED')
    for h in get('HOLD'):
        if h[0] != "'0'":
            fail('the main CPU is still held in reset 2 ms after "loaded"')
    for l in loaded:
        if int(l[2], 16) & 0x40 or int(l[3], 16):
            fail('power-on %s: STATUS %s RESULT %s' % (l[0], l[2], l[3]))
    rc, sel, ids, txt = ref_view(fl)
    if rc != 0:
        fail('fcpu-ref: the store after the run has no valid header')
    if len(ids) != 65:
        fail('fcpu-ref: %d counted ids, not 65' % len(ids))
    # the working copies, shadows, labels (the HyperRAM map: fw/flash/fcpu.h)
    tmp = os.path.join(d, 'img.tmp')
    bad = []
    for idx in range(65):
        ref = ref_image(fl, idx, tmp)
        wk = 0x100000 if idx == 64 else 0x200000 + idx * 0x8000
        shd = 0x120000 if idx == 64 else 0x400000 + idx * 0x8000
        if ref is None:
            bad.append('%d: no image' % idx)
            continue
        if hr[wk:wk + 0x8000] != ref:
            bad.append('%d working copy' % idx)
        if hr[shd:shd + 0x8000] != ref:
            bad.append('%d shadow' % idx)
        lab = hr[0x138000 + 16 * idx:0x138000 + 16 * idx + 16].decode('latin-1')
        if idx in ids and lab != ids[idx]['label']:
            bad.append('%d label %r / %r' % (idx, lab, ids[idx]['label']))
    if bad:
        fail('the HyperRAM against fcpu-ref: ' + ', '.join(bad[:8]) + (' ...' if len(bad) > 8 else ''))
    card = get('CARD')[0]
    if sel is not None and sel != 0xFF:
        want = "'1''%s'" % ('1' if ids.get(sel, {}).get('flags') == 'w' else '0')
        if int(card[0]) != sel or card[1] != want:
            fail('card base / register %s %s, the store says %02X %s' % (card[0], card[1], sel, want))
    # the scenario's own statement
    for c in get('CMD'):
        if int(c[1], 16) != 0:
            fail('command %s: RESULT %s' % (c[0], c[1]))
    if any(ln.startswith('STAGE_RD BAD') for ln in lines):
        fail('STAGE_RD: the page buffer does not hold the page')
    if scen == 'entry':
        ref = ref_image(fl, 64, tmp)
        if ref is None or ref[0x7F10] != 0x2A:
            fail('the entry: the tone RAM image at 7F10 is not 2AH in the flash')
    if scen in ('record', 'cut'):
        ref = ref_image(fl, sel if sel is not None else 0, tmp) or b''
        new = all(len(ref) > 0x100 + 64 * i and ref[0x100 + 64 * i] == 0xC0 + i for i in range(8))
        old = all(len(ref) > 0x100 + 64 * i and ref[0x100 + 64 * i] == img_card_old(img_in, d, i) for i in range(8))
        if scen == 'record' and not new:
            fail('the record: the card image does not hold the eight stores')
        if scen == 'cut' and not (new or old):
            fail('the cut: the card image is neither the old one nor the new one')
        if scen == 'cut':
            print('  cut: the card holds the %s image' % ('new' if new else 'old'))
    if scen == 'cmds':
        if ids.get(3, {}).get('label') is None or sel != 3:
            fail('cmds: card 3 not selected (selection %s)' % sel)
        if ids.get(5, {}).get('label') != 'abcdefghijklmnop':
            fail('cmds: card 5 label %r' % ids.get(5, {}).get('label'))
        if ids.get(6, {}).get('flags') != 'ro':
            fail('cmds: card 6 not read-only')
        ref = ref_image(fl, 3, tmp)
        if ref is None or ref[0x10] != 0x77:
            fail('cmds: the entry in card 3 (10H = 77H) is not in the flash')
        if get('SETTINGS')[0][0] != '02':
            fail('cmds: SETTINGS %s, not 02' % get('SETTINGS')[0][0])
        # LOADER: "loader requested" (STATUS bit 1) in the poll that ends the command, cleared by that read; the reboot
        ld = [c for c in get('CMD') if c[0] == '20']
        sts = get('STATUS')
        if not ld or not int(ld[0][2], 16) & 2 or not sts or int(sts[0][0], 16) & 2:
            fail('cmds: LOADER: "loader requested" not set once and cleared by its read (%s, %s)' % (ld, sts))
        if int(steps[9]) != 1:
            fail('cmds: LOADER: %s reboots of the main CPU, not 1' % steps[9])
    # every slot that is not counted has a blank header after the clean-up (7.4.2 R-erase-after; fcpu-judge's S4). A cut
    # record's pages under a blank header ('blank-header-bits') stay: a plain power-on writes nothing, it marks the slot
    # suspect and the next record erases it first (7.4.2 "A half-written slot")
    for ln in ref_slots(fl):
        if ('valid' in ln and 'not counted' in ln) or 'garbage' in ln:
            fail('a slot left behind: ' + ln.strip())
    # the longest gap between two reads of one write counter while the instrument runs: per command, then to the end
    gaps = [(int(c[5]), 'CMD ' + c[0]) for c in get('CMD') if len(c) > 5] + \
           [(int(g[0]), 'the end') for g in get('CNTGAP')]
    gap = max(gaps) if gaps else None
    if gap and gap[0] > CLK * 10e-3:
        fail('the counters unread for %.2f ms (up to %s), bound 10 ms' % (gap[0] / CLK * 1e3, gap[1]))
    return dict(loaded=[int(l[1]) for l in loaded], stack=st, end=int(end[0][0]), ids=ids, sel=sel, txt=txt,
                gap=gap)


def img_card_old(img_in, d, i):
    """the card's byte at 100H + 64 i in the image before the run (fcpu-ref on the input image)"""
    if not hasattr(img_card_old, 'ref'):
        img_card_old.ref = ref_image(os.path.join(d, 'flash.bin'), 0, os.path.join(d, 'old.tmp')) or b''
    r = img_card_old.ref
    return r[0x100 + 64 * i] if len(r) > 0x100 + 64 * i else -1


# the cycle bench (fw/flash/bench/bench.c) on the block: the cycle benches' counts (a, a2, b, c) and (d), the load's log loop
# with the real CRC unit; the slot store's worst case from them (as fcpu-judge --scenario boot-full-logs counts it)
N_AB, N_CMP, N_ENT = 4096, 16384, 64
RECORDS = 65 * 32768
FULL_BYTES, FULL_ENTRIES = 4688860, 66040


def bench_image(path):
    f = bytearray(b'\xff' * FLASH)
    for k in range(N_ENT):
        e = bytearray(b'\x00' * 32)
        e[0], e[1] = 1, 5
        for j in range(5):
            e[2 + 3 * j], e[3 + 3 * j], e[4 + 3 * j] = 0x10 * j, 0x7F, k
        struct.pack_into('<I', e, 0x1C, zlib.crc32(bytes(e[:0x1C])))
        f[0x300100 + 32 * k:0x300100 + 32 * k + 32] = e
    open(path, 'wb').write(f)


def bench(a):
    lib = os.path.join(W, 'libbench') if a.no_build else build('bench')
    res = {}
    for pcm in (False, True):
        d = os.path.join(W, 'bench-pcm' if pcm else 'bench')
        os.makedirs(d, exist_ok=True)
        bench_image(os.path.join(d, 'flash.bin'))
        g = ['-gSCEN=bench', '-gIMG=flash.bin', '-gPCM=%s' % str(pcm).lower(), '-gLIMIT=20000000']
        t0 = time.time()
        r = subprocess.run([os.path.join(lib, 'tb_flash_cpu')] + g + ['--ieee-asserts=disable'], cwd=d,
                           capture_output=True, text=True, timeout=a.timeout, preexec_fn=nostack)
        secs = time.time() - t0
        open(os.path.join(d, 'run.log'), 'w').write(r.stdout + r.stderr)
        m = {}
        for ln in r.stdout.splitlines():
            x = re.match(r'MARK (\d+) (\d+)', ln)
            if x:
                m[int(x.group(1)) & 0xFF] = (int(x.group(1)) >> 8, int(x.group(2)))
        if 9 not in m or m[9][0] != 0 or 11 not in m:
            print('bench%s FAIL (marks %s)' % (' pcm' if pcm else '', m))
            return 1
        t = lambda x, y: m[y][1] - m[x][1]
        res[pcm] = v = dict(a=t(1, 2) / N_AB, a2=t(3, 4) / N_AB, b=t(5, 6) / N_CMP, c=t(7, 8) / N_ENT,
                            d=t(10, 11) / N_ENT, secs=secs)
        rec = RECORDS * v['a2'] / CLK
        print('bench pcm %-3s a %.1f a2 %.1f b %.1f c %.1f d %.1f (an entry read, its CRC, its work) %.0f s GHDL' % (
            'on' if pcm else 'off', v['a'], v['a2'], v['b'], v['c'], v['d'], secs))
        print('  slot store, every log full (%d records\' bytes, %d entries): %.2f s as the host judge counts '
              '(records at a2 + entries at d); all %d bytes read: %.2f s' % (
                  RECORDS, FULL_ENTRIES, rec + FULL_ENTRIES * v['d'] / CLK, FULL_BYTES,
                  ((FULL_BYTES - 32 * FULL_ENTRIES) * v['a2'] + FULL_ENTRIES * v['d']) / CLK))
        allb = ((FULL_BYTES - 32 * FULL_ENTRIES) * v['a2'] + FULL_ENTRIES * v['d']) / CLK
        cmp_ = N_CMP * v['b'] / CLK
        print('  32 KiB compare %.1f ms' % (cmp_ * 1e3))
        if allb > 3.5 or cmp_ > 0.025:
            print('bench FAIL: a bound of 7.4.2 (the slot store 3.5 s, the compare 25 ms)')
            return 1
    print('bench PASS')
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('scen')
    ap.add_argument('--store', default='formatted')
    ap.add_argument('--cut', type=int, default=0)
    ap.add_argument('--res', type=int, default=0)
    ap.add_argument('--micron', action='store_true')
    ap.add_argument('--pcm', action='store_true')
    ap.add_argument('--timeout', type=int, default=900)
    ap.add_argument('--no-build', action='store_true')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--judge-only', action='store_true')   # judge the last run's dumps again (no simulation)
    a = ap.parse_args()
    if a.scen == 'bench':
        return bench(a)
    lib = os.path.join(W, 'lib') if a.no_build else build()
    if a.scen == 'format1':
        a.store = 'blank'
    name = a.scen + ('-blank' if a.store == 'blank' else '') + ('-cut%d-%d' % (a.cut, a.res) if a.cut else '')
    d = os.path.join(W, name)
    os.makedirs(d, exist_ok=True)
    g = ['-gSCEN=' + a.scen, '-gIMG=flash.bin', '-gCUT_AT=%d' % a.cut, '-gRES=%d' % a.res,
         '-gSTACK_LO=%d' % elf_sym('__bss_end')]
    if a.limit:
        g.append('-gLIMIT=%d' % a.limit)
    if a.micron:
        g.append('-gMICRON=true')
    if a.pcm:
        g.append('-gPCM=true')
    if a.judge_only:
        img_in = open(os.path.join(d, 'flash.bin'), 'rb').read()
        out = open(os.path.join(d, 'run.log')).read()
        secs = float(re.search(r'WALL (\S+)', out).group(1)) if 'WALL ' in out else 0.0
    else:
        img_in = make_image(a.store, os.path.join(d, 'flash.bin'))
        t0 = time.time()
        r = subprocess.run([os.path.join(lib, 'tb_flash_cpu')] + g + ['--ieee-asserts=disable'], cwd=d,
                           capture_output=True, text=True, timeout=a.timeout, preexec_fn=nostack)
        secs = time.time() - t0
        out = r.stdout + r.stderr
        out += 'WALL %.1f\nTOP %x %x\n' % (secs, elf_sym('__stack_top'), elf_sym('__bss_end'))   # the build run
        open(os.path.join(d, 'run.log'), 'w').write(out)
    fails = []
    res = judge(a.scen, d, out, img_in, fails)
    for ln in out.splitlines():
        if re.match(r'(PROGRESS|LOADED|HOLD|CNTGAP|STAGE_RD|CMD|CARD|SETTINGS|STACK|STEPS|STATUS|CUT|END) ', ln):
            print('  ' + ln)
    if res:
        m = re.search(r'TOP (\S+) (\S+)', out)
        top, be = (int(m.group(1), 16), int(m.group(2), 16)) if m else (elf_sym('__stack_top'), elf_sym('__bss_end'))
        print('  stack: deepest store at %04X, %d bytes below the top %04X (room %d, __bss_end %04X)' % (
            res['stack'], top - res['stack'], top, top - be, be))
        if res.get('gap') is not None:
            print('  the longest gap between two reads of a write counter while the instrument runs: %d clocks = %.2f ms'
                  ' (up to %s; bound 10 ms)' % (res['gap'][0], res['gap'][0] / CLK * 1e3, res['gap'][1]))
        for i, c in enumerate(res['loaded']):
            print('  power-on %d: loaded (or the partial end) after %d clocks = %.1f ms' % (i + 1, c, c / CLK * 1e3))
        print('  simulated %.1f ms in %.0f s of GHDL (%.0f clocks/s)' % (res['end'] / CLK * 1e3, secs, res['end'] / secs))
    for f in fails:
        print('FAIL ' + f)
    print('%s %s' % (name, 'PASS' if not fails else 'FAIL (%d)' % len(fails)))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
