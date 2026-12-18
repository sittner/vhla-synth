#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Planted faults for the checks of the RAM map, the routines and the scan (part of make check-fw-tools;
docs/firmware.md, "Tools").
Each check must fail on a copy with one fault, with the message that names it; the scan must find the one piece of
uncalled code the project knows (L:408D) in a copy where it is `db` again.

  ram    a row taken out of the document; a writer changed in the document; a description taken out of d550.inc for
         a cell of a range that is marked done; the size field of rx_ring taken out, and made too large;
         a symbol defined as another one + n has its own sites in its row
  interface  a renamed interface cell keeps its hand-written column through --update,
         also at a second rename
  docs   an address in a document that is the middle of an instruction
  routines  a `db` block behind `; end rigid` with its own comment lines blanked: listed as not yet read
         a range that begins inside the routine in front of it (L:4C00-51F8) passes; the
         1949 block without its `; continues` line is still in no routine; a handler behind a slot of
         the EPROM's low image (copied to RAM) is entered through it, and the slot missing in its Callers fails;
         ram: the low image's unreached copy of the mask ROM is listed by its own labels
  scan   L:408D-4098 written as twelve bytes "data, not yet read": the scan reports them as code; the
         same for the three bytes L:2EBA, an entry that a jump skips (the scan's rule C)
  fragment  a range that begins inside an instruction; a range read as code with --entry
  images  a run with a fw/cov/NAME.nvram that its options in runs.txt do not name; an option that names
         an image without a description; a description without a run; the image "factory" against the run bulkload
The copies live in build/fw-tooltest3; the caller runs `make check-fw` afterwards (the scan's copy has its own listing).
"""
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = os.path.join(ROOT, 'build', 'fw-tooltest3')
FWSRC = [sys.executable, os.path.join(ROOT, 'model', 'tools', 'fwsrc.py')]


def run(args, want_rc):
    r = subprocess.run(FWSRC + args, cwd=ROOT, capture_output=True, text=True)
    out = r.stdout + r.stderr
    if (r.returncode != 0) != want_rc:
        sys.exit('fwtooltest: FAILED: fwsrc.py %s: exit status %d\n%s' % (' '.join(args), r.returncode, out[-1500:]))
    return out


def need(cond, what, out=''):
    if not cond:
        sys.exit('fwtooltest: FAILED: ' + what + ('\n' + out[-1500:] if out else ''))
    print('  ok: ' + what)


def main():
    shutil.rmtree(D, ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, 'fw', 'd550'), D)
    src = ['--src', os.path.join(ROOT, 'fw', 'd550')]
    doc = os.path.join(ROOT, 'docs', 'firmware-ram.md')
    text = open(doc).read()
    run(['ram', '--check', doc] + src, False)
    # ram 1: a row removed
    row = next(ln for ln in text.split('\n') if ln.startswith('| `IR_FE68` |'))
    open(os.path.join(D, 'ram1.md'), 'w').write(text.replace(row + '\n', ''))
    out = run(['ram', '--check', os.path.join(D, 'ram1.md')] + src, True)
    need('the tool has, the document does not: | `IR_FE68` |' in out, 'ram: a row missing in the document is a difference', out)
    # ram 2: a writer changed
    cells = row.split('|')
    need(cells[3].strip() != '-', 'ram: the row of IR_FE68 has writers')
    cells[3] = ' `somebody_else` '
    open(os.path.join(D, 'ram2.md'), 'w').write(text.replace(row, '|'.join(cells)))
    out = run(['ram', '--check', os.path.join(D, 'ram2.md')] + src, True)
    need('the document has, the tool does not: | `IR_FE68` |' in out and 'the tool has, the document does not: | `IR_FE68` |' in out,
         'ram: a changed writer is a difference in both directions', out)
    # ram 3: a description removed from d550.inc (the copy of the source; the listing does not change with a comment)
    inc = open(os.path.join(D, 'd550.inc')).read()
    new = re.sub(r'^(IR_FE68\s+equ\s+\S+)\s*;.*$', r'\1', inc, count=1, flags=re.M)
    need(new != inc, 'ram: IR_FE68 has a description in d550.inc')
    open(os.path.join(D, 'd550.inc'), 'w').write(new)
    out = run(['ram', '--check', doc, '--src', D], True)
    need('`IR_FE68` (FE68) has sites in a range that is marked done' in out, 'ram: a cell of a finished range without a description is an error', out)
    open(os.path.join(D, 'd550.inc'), 'w').write(inc)
    # ram 4 / 5 (the size field `{N}` at the head of a symbol's comment): without its size the receive
    # ring is one byte and the accesses of the runs behind it belong to no symbol: the row and the list change; with
    # a size that reaches into the transmit ring the two extents cross
    need('; {512} ' in inc and re.search(r'^rx_ring\s+equ\s+0c000h\s*; \{512\} ', inc, re.M) is not None,
         'ram: rx_ring has the size field {512} in d550.inc')
    open(os.path.join(D, 'd550.inc'), 'w').write(re.sub(r'^(rx_ring\s+equ\s+0c000h\s*; )\{512\} ', r'\1', inc, count=1, flags=re.M))
    out = run(['ram', '--check', doc, '--src', D], True)
    need('the tool has, the document does not: | `rx_ring` | C000 |' in out
         and 'the tool has, the document does not: Addresses the runs access that no symbol covers' in out,
         'ram: a size taken out changes the row (one byte) and puts the ring into the list of addresses no symbol covers', out)
    open(os.path.join(D, 'd550.inc'), 'w').write(re.sub(r'^(rx_ring\s+equ\s+0c000h\s*; )\{512\} ', r'\1{600} ', inc, count=1, flags=re.M))
    out = run(['ram', '--check', doc, '--src', D], True)
    need('`rx_ring` (C000-C257) and `tx_ring` (C200-C2FF) cross: a size in d550.inc is wrong' in out,
         'ram: a size that reaches into the next array is an error', out)
    open(os.path.join(D, 'd550.inc'), 'w').write(inc)
    # ram 6: a symbol defined as another one + n (a named part: a setting, a parameter of the temporary
    # area) is counted with that one and keeps the sites that name it in its own row; written with its plain address
    # it has the same writers, readers and sessions
    row = next(ln for ln in text.split('\n') if ln.startswith('| `set_exclusive` |'))
    cells = [c.strip() for c in row.strip().strip('|').split(' | ')]
    need(re.search(r'^set_exclusive\s+equ\s+settings\+9\b', inc, re.M) is not None and 'also counted there' in cells[7]
         and cells[3] != '-' and cells[6] != '-', 'ram: set_exclusive (settings+9) has its own readers and sessions in its row: ' + cells[3])
    open(os.path.join(D, 'd550.inc'), 'w').write(re.sub(r'^(set_exclusive\s+equ\s+)settings\+9\b', r'\g<1>0c5c9h', inc, count=1, flags=re.M))
    shutil.copy(doc, os.path.join(D, 'ram6.md'))
    run(['ram', '--update', os.path.join(D, 'ram6.md'), '--src', D], False)
    row2 = next(ln for ln in open(os.path.join(D, 'ram6.md')).read().split('\n') if ln.startswith('| `set_exclusive` |'))
    cells2 = [c.strip() for c in row2.strip().strip('|').split(' | ')]
    need(cells2[2:5] == cells[2:5] and cells2[6] == cells[6] and 'counted there' not in cells2[7],
         'ram: with its plain address the same writers, readers and sessions', row2)
    open(os.path.join(D, 'd550.inc'), 'w').write(inc)
    # ram 7: an expression with a product is evaluated as the assembler does (not as a sum of its tokens:
    # `rev_word2+2*10h` is DD20, not DD12), and an expression the reader
    # does not know is an error, not a wrong address
    need(re.search(r'^s10_word2\s+equ\s+rev_word2\+2\*10h\b', inc, re.M) is not None
         and '| `s10_word2` | DD20 |' in text, 'ram: s10_word2 (rev_word2+2*10h) is at DD20 in the map')
    row = next(ln for ln in text.split('\n') if ln.startswith('| `s10_word2` |'))
    need('also counted there' in row, 'ram: s10_word2 is a named part of rev_word2 (its sites are counted there too)', row)
    open(os.path.join(D, 'd550.inc'), 'w').write(re.sub(r'^(s10_word2\s+equ\s+)rev_word2\+2\*10h', r'\g<1>rev_word2+(2<<4)', inc, count=1, flags=re.M))
    out = run(['ram', '--check', doc, '--src', D], True)
    need('an expression fwsrc.py does not evaluate' in out, 'ram: an expression the reader does not know is refused', out)
    open(os.path.join(D, 'd550.inc'), 'w').write(inc)
    # interface: --update keeps the hand-written column of a row whose symbol was
    # renamed, the first time (a name -> A) and the second (A -> B: names.map keeps the earlier names as `# was ...`)
    D2 = os.path.join(D, 'if')
    shutil.copytree(os.path.join(ROOT, 'fw', 'd550'), D2)
    fm0 = open(os.path.join(ROOT, 'docs', 'firmware.md')).read()
    ifdoc = os.path.join(D, 'interface.md')
    open(ifdoc, 'w').write(fm0)
    hand = lambda path, sym: next(ln for ln in open(path).read().split('\n') if ln.startswith('| `%s` | CD84 |' % sym)).strip().strip('|').split(' | ')[-1].strip()
    # (the cell CD84 is structure_lower_now after one rename by hand: the two renames here are its second and third)
    col = hand(ifdoc, 'structure_lower_now')
    need(len(col) > 10, 'interface: the row of structure_lower_now has a hand-written column')
    for old, new in (('structure_lower_now', 'tooltest_cell_a'), ('tooltest_cell_a', 'tooltest_cell_b')):
        run(['rename', old, new, '--src', D2], False)
        out = run(['interface', '--check', ifdoc, '--src', D2], True)
        need('the document has no row `%s`' % new in out, 'interface: after rename %s -> %s the document differs' % (old, new), out)
        run(['interface', '--update', ifdoc, '--src', D2], False)
        run(['interface', '--check', ifdoc, '--src', D2], False)
        need(hand(ifdoc, new) == col, 'interface: --update kept the hand-written column of the renamed row %s' % new)
    need(re.search(r'^W_CD84 tooltest_cell_b # was structure_lower_now tooltest_cell_a$', open(os.path.join(D2, 'names.map')).read(), re.M) is not None,
         'rename: names.map keeps the earlier hand-given name (`# was`)')
    # docs: an address that is the middle of an instruction (L:2110 is `br !...`, three bytes)
    fm = open(os.path.join(ROOT, 'docs', 'firmware.md')).read()
    need('\n## Tools\n' in fm, 'docs: firmware.md has the section Tools (the fault is planted there: a dated section would be skipped)')
    open(os.path.join(D, 'firmware.md'), 'w').write(fm.replace('\n## Tools\n', '\n## Tools\nA planted fault: the jump at L:2111.\n', 1))
    out = run(['docs', os.path.join(D, 'firmware.md')] + src, True)
    need('L:2111 is not the start of a statement' in out, 'docs: an address inside an instruction is reported', out)
    run(['docs'] + src, False)
    print('  ok: docs: the living documents pass')
    # scan: L:408D as bytes again
    main_asm = open(os.path.join(D, 'main.asm')).read()
    m = re.search(r'; unreached: a message setter of the form of [^\n]*\n(?:;[^\n]*\n)*L_408D:\n(?:\t[^\n]*\n)*; end unreached\n', main_asm)
    need(m is not None, 'scan: the unreached setter L_408D is in main.asm as instructions')
    ep = open(os.path.join(ROOT, 'roms', 'firmware', 'D550-V1.02.bin'), 'rb').read()
    db = 'L_408D:\n; data, not yet read\n\tdb\t' + ','.join('0%02xh' % b for b in ep[0x408d:0x4099]) + '\n'
    main_asm = main_asm[:m.start()] + db + main_asm[m.end():]
    # scan, rule C: the second entry of line2_show, L:2EBA, one instruction that a `br` skips and that
    # runs on into traced code, as three bytes "data, not yet read" again
    m = re.search(r'; unreached: a second entry of line2_show [^\n]*\n(?:;[^\n]*\n)*\tmov\ttext_col,#00H\n; end unreached\n', main_asm)
    need(m is not None, 'scan: the unreached entry L:2EBA is in main.asm as an instruction')
    main_asm = main_asm[:m.start()] + '; data, not yet read\n\tdb\t03ah,03dh,000h\n' + main_asm[m.end():]
    open(os.path.join(D, 'main.asm'), 'w').write(main_asm)
    r = subprocess.run(['make', 'check-fw', 'FW_SRC=' + os.path.relpath(D, ROOT)], cwd=ROOT, capture_output=True, text=True)
    need(r.returncode == 0 and '0 differ' in r.stdout, 'scan: the copy with L:408D as bytes assembles to the images', r.stdout + r.stderr)
    out = run(['scan', '--src', D], False)
    need(re.search(r'code\? L:408D-4098, 4 instructions: MOVW 0?FEA0H,#1D18H', out) is not None,
         'scan: L:408D-4098 found as four instructions', out)
    need('code? L:2EBA-2EBC, 1 instruction that the jump at L:2EB8 skips and that runs on into L:2EBD: MOV 0FE3DH,#00H' in out,
         'scan: L:2EBA found as the instruction a jump skips (rule C)', out)
    # runfields: a wrong run list in a header of a copy is put right, and nothing else changes
    good = open(os.path.join(ROOT, 'fw', 'd550', 'main.asm')).read()
    m = re.search(r'^; battery_low  \(L:2E92\)[^\n]*\n(?:;[^\n]*\n)*?;   Runs     (all \d+)', good, re.M)
    need(m is not None, 'runfields: battery_low has a Runs field "all N"')
    open(os.path.join(D, 'main.asm'), 'w').write(good[:m.start(1)] + 'boot, play' + good[m.end(1):])
    out = run(['runfields', 'L:2E08-3207', '--src', D], False)
    need('1 Runs fields rewritten' in out and open(os.path.join(D, 'main.asm')).read() == good,
         'runfields: a wrong run list is rewritten from the coverage, the file is the original again', out)
    # routines: a block behind `; end rigid` that has no comment of its own is not explained by that line.
    # The byte B4:ADD4 stands behind cho_work_image's end mark with three comment lines; with those blanked (the line
    # numbers stay, so the listing still fits) the list must call it open, and the range must fail
    b4 = open(os.path.join(ROOT, 'fw', 'd550', 'bank4.asm')).read()
    m = re.search(r'(; end rigid\n\n)((?:; [^\n]*\n)+)(\tdb\t056h\n\n; -+\n; reverb_init )', b4)
    need(m is not None, 'routines: the byte behind cho_work_image has its own comment lines in bank4.asm')
    open(os.path.join(D, 'bank4.asm'), 'w').write(b4[:m.start(2)] + '\n' * m.group(2).count('\n') + b4[m.end(2):])
    out = run(['routines', 'B4:AA00-B0F8', '--src', D], True)
    need(re.search(r'ADD4 .*<-- open', out) is not None and 'data blocks still "not yet read": 1' in out,
         'routines: a block whose only comment in front is `; end rigid` is listed as not yet read', out)
    open(os.path.join(D, 'bank4.asm'), 'w').write(b4)
    # routines: a range that begins inside the routine in front of it (sessions.map's
    # L:4C00-51F8 begins in midi_status, entry L:4BE8) names that tail and passes; a block that the routine in front
    # does not reach is still in no routine: the 1949 block with its `; continues` line taken away
    r = subprocess.run(['make', 'check-fw'], cwd=ROOT, capture_output=True, text=True)   # the scan's copy left its listing
    need(r.returncode == 0 and '0 differ' in r.stdout, 'routines: fw/d550 assembled again for its own listing', r.stdout + r.stderr)
    out = run(['routines', 'L:4C00-51F8'] + src, False)
    need('instructions of the routine at L:4BE8 (in front of the range) that run on into it: 4C00 4C03 4C06 4C08 4C0B' in out,
         'routines: the tail of the routine in front of a range is that routine\'s', out)
    irom = open(os.path.join(ROOT, 'fw', 'd550', 'irom.asm')).read()
    need(irom.count('; continues voice_start  (L:1949)') == 1, 'routines: irom.asm declares the 1949 block a continuation')
    open(os.path.join(D, 'irom.asm'), 'w').write(irom.replace('; continues voice_start  (L:1949)', '; (planted) voice_start  (L:1949)'))
    out = run(['routines', 'L:1949-1A25', '--src', D], True)
    need('instructions in no routine of the list: 1949 194C' in out,
         'routines: a block that the routine in front of the range does not reach stays in no routine', out)
    open(os.path.join(D, 'irom.asm'), 'w').write(irom)
    # routines: the EPROM's low image has its slots in ROM and its vectors on their RAM copies; the
    # handler behind such a slot is named with the slot and the vector, and the slots need no header. With the
    # handler's header without the slot's address (each line kept, so the listing still fits) the range must fail on
    # the missing call site E:0046
    out = run(['routines', 'E:0000-1FFF'] + src, False)
    need(re.search(r'E:0779 +ctest_la32_int .*E:0046 \(slot of vector 04\)', out) is not None and
         'without a complete header or otherwise failing: 0' in out,
         'routines: a handler behind a slot copied to RAM is entered through the slot and its vector', out)
    low = open(os.path.join(ROOT, 'fw', 'd550', 'eprom_low.asm')).read()
    m = re.search(r'^; ctest_la32_int  \(E:0779\).*?^ctest_la32_int:', low, re.M | re.S)
    need(m is not None and 'E:0046' in m.group(0), 'routines: ctest_la32_int names its slot in its header')
    open(os.path.join(D, 'eprom_low.asm'), 'w').write(low[:m.start()] + m.group(0).replace('E:0046', 'the slot') + low[m.end():])
    out = run(['routines', 'E:0000-1FFF', '--src', D], True)
    need(re.search(r'E:0779 +ctest_la32_int .*call sites not in the header: E:0046', out) is not None,
         'routines: a missing slot in the Callers of a handler behind a RAM copy is a fault', out)
    open(os.path.join(D, 'eprom_low.asm'), 'w').write(low)
    # ram: the sites of the low image's copy of the mask ROM (unreached, behind ctest_la32_int's last
    # reached instruction) belong to the copy's own labels, not to ctest_la32_int; the views' dead tails elsewhere
    # stay with their routine (voice_loop*)
    shutil.copy(doc, os.path.join(D, 'ram16.md'))
    run(['ram', '--update', os.path.join(D, 'ram16.md')] + src, False)
    rows = {ln.split('|')[1].strip(): ln for ln in open(os.path.join(D, 'ram16.md')) if ln.startswith('| `')}
    need('`E_0BD3`*' in rows.get('`la32_int_ptr`', '') and 'ctest_la32_int' not in rows.get('`la32_int_ptr`', '')
         and '`voice_loop`*' in rows.get('`cur_velocity`', ''),
         'ram: unreached code in view E behind its entry belongs to its own label; elsewhere to the routine in front',
         rows.get('`la32_int_ptr`', '') + rows.get('`cur_velocity`', ''))
    # fragment: `fragment L:61D2-61E6` takes long (it makes a full trace of the images first, 45 s to a minute),
    # but it comes back. Both cases: a range that begins inside an instruction (the
    # bytes come back as the tracer has them, the tail of the routine in front and the unreached block), and a range
    # read as code on the caller's word (--entry: the uncalled writer of the card test's pattern at L:429D)
    out = run(['fragment', 'L:61D2-61E6'], False)
    need(re.search(r'\tret\n\n; data, not yet read\n\tdb\t028h,0e7h,061h,0bdh', out) is not None,
         'fragment: a range that begins inside an instruction (L:61D2) comes back', out)
    out = run(['fragment', 'L:429D-42C2', '--entry', 'L:429D'], False)
    need(re.search(r'L_429D:\n\tcall\t!\w+\n\tbt\tA\.7,\$L_42C2\n', out) is not None and out.rstrip().endswith('ret'),
         'fragment: --entry reads the 38 bytes at L:429D as a routine', out)
    print('fwtooltest: the RAM map check, the document check and the scan pass their planted faults')
    # images: fwcov.py image_problems on a made-up directory and run list
    sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
    import fwcov
    cov = os.path.join(D, 'cov')
    os.makedirs(cov)
    open(os.path.join(cov, 'a.nvram'), 'w').write('7F00 00\n')
    open(os.path.join(cov, 'a.card'), 'w').write('header\n')
    good = [('a', '8', ['--adcr', '0x90', '--nvram-in', 'build/fw-cov/a.nv', '--card', 'build/fw-cov/a.crd']), ('b', '8', [])]
    need(fwcov.image_problems(cov, good) == [], 'images: a run that names its tone RAM image and its card has no problem')
    bad = fwcov.image_problems(cov, [('a', '8', ['--card', 'build/fw-cov/a.crd']), ('b', '8', [])])
    need(len(bad) == 1 and 'a.nvram' in bad[0] and '--nvram-in build/fw-cov/a.nv' in bad[0], 'images: a run with a .nvram its options do not name is an error')
    bad = fwcov.image_problems(cov, good + [('c', '8', ['--card', 'build/fw-cov/c.crd'])])
    need(len(bad) == 1 and 'run c' in bad[0] and 'c.card' in bad[0], 'images: an option that names an image without a description is an error')
    bad = fwcov.image_problems(cov, [('b', '8', [])])
    need(len(bad) == 2 and all('no run a' in b for b in bad), 'images: a description without a run is an error')
    need(fwcov.image_problems() == [], 'images: fw/cov and runs.txt as they are have no problem')
    # the factory bank in the memory's layout = what the firmware's own handshake load stored (run bulkload)
    img = bytearray(b'\xff' * 0x8000)
    for off, b in fwcov.factory_memory().items():
        img[off:off + len(b)] = b
    stored = {}
    for ln in open(os.path.join(ROOT, 'build', 'fw-cov', 'bulkload.nvlog')):
        q = ln.split()
        v, a = q[2].split(':')
        if v in ('T0', 'T1') and q[4] == 'L:5346':
            stored[(0x4000 if v == 'T1' else 0) + int(a, 16) - 0x8000] = int(q[3], 16)
    need(len(stored) == 31680 and all(img[o] == b for o, b in stored.items()),
         'images: "factory" is byte for byte what the firmware\'s bulk load stored (31680 bytes; the reverb nibbles low half first)')
    print('fwtooltest: the RAM map check, the document check, the scan and the image check pass their planted faults')


if __name__ == '__main__':
    main()
