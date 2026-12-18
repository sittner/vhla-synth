#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The edited trees behind fwann.py's test patches and patch plants (make check-fw-patches, make check-fw-ann-plants).

  fwann_test.py TAG OUT     write the edited copy TAG of fw/d550 to OUT

Each tree is fw/d550 with an edit made by text, anchored on our own names, so that the test follows the source:
  insert   (a) a routine of our own in the middle of main.asm (in front of key_is_down's header) and a call to it from
               power_on; main.asm's last fill block gives up the bytes, so everything behind the routine moves
  entry    (c) the first instruction behind a label that other instructions name (name_limits) replaced by a literal
               of the same size: the label keeps its original address (a hook at a routine's entry)
  operand  (b) one operand of bank6.asm inside the PHASE area written in another form (B6_8017, #0000H -> #0) with a
               comment, and a comment line of irom.asm edited
  copy6    six instructions of an original routine (no branches) copied as literal text into main.asm
  copy6b   the same six, each line with a comment of its own (not text-equal: the leak guard refuses them)
  lk33 / lkdbcode / lkdbtab / lkcmt   the leak guard's other plants (leak_tree: called by fwann.py plants)
  touch1 / touch2  two edits of the same line (B6_8017): two patches on one base that touch one item
  rb1      the rebase test patch (fwann.py rebase): a routine of our own that calls the original delay_120, placed in
           front of key_is_down's header, a call to it from power_on, B6_8017's operand form (as operand), a comment
           line of ours directly in front of DB_LABEL's second db line; main.asm's last fill gives up the bytes
  rb2      rb1 and one more line in rb1's routine (a patch based on rb1: the chain)

  fwann_test.py a1 TAG OUT [RB1_PATCH]   write the changed source A1 TAG (a copy of fw/d550, the images unchanged):
  a1a      comments edited away from the patch (irom.asm's first line, bank4.asm's first line) and delay_120 renamed
           to fwann_rb_delay with fwsrc.py rename (names.map records it)
  a1b      a comment line added in front of the text line that rb1's routine is anchored on (its NEXT/k moves)
  a1c      DB_LABEL's second db line re-read as code (default rendering): the partition changes beside rb1's comment line
  a1d      a comment added to B6_8017's line, which rb1 replaces
  fwann_test.py rebase-tests WORK      the rebase cases (a)-(e) on annotations made from these trees (make check-fw-patches)
"""
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
SRC = os.path.join(ROOT, 'fw', 'd550')
sys.path.insert(0, HERE)


def _read(d, name):
    return open(os.path.join(d, name), encoding='utf-8').read()


def _write(d, name, text):
    open(os.path.join(d, name), 'w', encoding='utf-8').write(text)


def _once(text, old, new, what):
    if text.count(old) != 1:
        raise SystemExit(f'fwann_test: {what}: the anchor is found {text.count(old)} times')
    return text.replace(old, new)


def _shrink_fill(text, n):
    """Take n bytes out of the last fill block of a file (where code that grows takes its bytes from)."""
    ms = list(re.finditer(r'^\tdb\t([0-9]+) dup \(0ffh\)', text, re.M))
    m = ms[-1]
    return text[:m.start(1)] + str(int(m.group(1)) - n) + text[m.end(1):]


def _seven():
    """Seven consecutive instruction lines of main.asm without a branch, a label or a comment between them, their
    sizes and the CPU address of the first (from the listing of make check-fw)."""
    import fwsrc
    import fwtrace
    lines = _read(SRC, 'main.asm').split('\n')
    addr = dict(fwsrc.listing_lines(os.path.join(ROOT, 'build', 'fw', 'd550.lst'))['main.asm'])
    for i in range(len(lines) // 2, len(lines) - 7):
        run = lines[i:i + 8]
        if all(re.match(r'^\t([a-z0-9]+)\t[^;]*$', t) and re.match(r'^\t([a-z0-9]+)', t).group(1).upper()
               not in fwtrace.FLOW and not t.startswith(('\tdb', '\tdw')) for t in run):
            return run[:7], [addr[i + 2 + k] - addr[i + 1 + k] for k in range(7)], addr[i + 1]
    raise SystemExit('fwann_test: no seven plain instructions found')


def _six():
    """Six consecutive instruction lines of main.asm without a branch, a label or a comment between them, and
    their size from the listing of make check-fw."""
    run, sizes, _ = _seven()
    return run[:6], sum(sizes[:6])


def _db_of(data):
    return '\n'.join('\tdb\t' + ','.join('%d' % b for b in data[k:k + 4]) for k in range(0, len(data), 4))


def leak_tree(tag, out, image):
    """The leak guard's plants (make check-fw-ann-plants): original material inserted in front of key_is_down's header
    in main.asm, the bytes taken from its last fill. image(addr, n) = the original bytes at a main.asm CPU address.
      lk33      three copied instructions, a nop of ours, the next three copied (the 3 + 3 pattern)
      lkdbcode  six instructions copied as their bytes in db lines
      lkdbtab   16 bytes of an original table (main.asm's first db line of 8 bytes or more) as db lines
      lkcmt     six instructions copied as a comment block"""
    if os.path.exists(out):
        shutil.rmtree(out)
    shutil.copytree(SRC, out)
    seven, sizes, a0 = _seven()
    if tag == 'lk33':
        block, n = ('fwann_lk:\n' + '\n'.join(seven[:3]) + '\n\tnop\n' + '\n'.join(seven[4:7]) + '\n\tret\n\n',
                    sum(sizes[:3]) + 1 + sum(sizes[4:7]) + 1)
    elif tag == 'lkdbcode':
        data = image(a0, sum(sizes[:6]))
        block, n = 'fwann_lk:\n' + _db_of(data) + '\n\tret\n\n', len(data) + 1
    elif tag == 'lkdbtab':
        import fwsrc
        lines = _read(SRC, 'main.asm').split('\n')
        addr = dict(fwsrc.listing_lines(os.path.join(ROOT, 'build', 'fw', 'd550.lst'))['main.asm'])
        k = next(k for k, t in enumerate(lines) if re.match(r'^\tdb\t[^;]*,.*,.*,.*,.*,.*,.*,', t) and 'dup' not in t
                 and k + 2 in addr and addr[k + 2] - addr[k + 1] >= 8 and len(set(image(addr[k + 1], 8))) > 1)
        data = image(addr[k + 1], 16)
        block, n = 'fwann_lk:\n' + _db_of(data) + '\n\n', len(data)
    elif tag == 'lkcmt':
        block, n = 'fwann_lk:\n' + '\n'.join(';' + t for t in seven[:6]) + '\n\tret\n\n', 1
    else:
        raise SystemExit(f'fwann_test: no leak tree {tag}')
    m = _read(out, 'main.asm')
    head = re.search(r'^; -+\n; key_is_down  \(L:', m, re.M)
    m = m[:head.start()] + block + m[head.start():]
    _write(out, 'main.asm', _shrink_fill(m, n))
    return out


def edited_tree(tag, out):
    if os.path.exists(out):
        shutil.rmtree(out)
    shutil.copytree(SRC, out)
    if tag == 'insert':
        m = _read(out, 'main.asm')
        head = re.search(r'^; -+\n; key_is_down  \(L:', m, re.M)
        routine = ('; ' + '-' * 116 + '\n'
                   '; fwann_test_routine  a routine of our own (fwann.py test patch (a)): does nothing and returns\n'
                   ';   In       -\n;   Out      -\n;   Changes  -\n;   Callers  power_on\n'
                   'fwann_test_routine:\n\tnop\n\tret\n\n')
        m = m[:head.start()] + routine + m[head.start():]
        m = _once(m, '\tcall\t!sfr_init\n', '\tcall\t!sfr_init\n\tcall\t!fwann_test_routine\t; test patch (a)\n',
                  'power_on')
        _write(out, 'main.asm', _shrink_fill(m, 2 + 3))
    elif tag in ('operand', 'touch1'):
        b = _read(out, 'bank6.asm')
        _write(out, 'bank6.asm', _once(b, 'B6_8017:\n\tmovw\tRP0,#0000H\n',
                                       'B6_8017:\n\tmovw\tRP0,#0\t; the voice number starts at 0\n', 'B6_8017'))
        if tag == 'operand':
            r = _read(out, 'irom.asm')
            first = r.split('\n', 1)[0]
            _write(out, 'irom.asm', _once(r, first + '\n', first + ' (comment edited by the test patch (b))\n',
                                          'irom.asm first line'))
    elif tag == 'entry':
        m = _read(out, 'main.asm')
        _write(out, 'main.asm', _once(m, 'name_limits:\n\tbt\tpage_flags.7,$L_36F1\n',
                                      'name_limits:\n\tbr\t!L_36F1\t; test patch (c): a routine\'s first instruction\n',
                                      'name_limits'))
    elif tag == 'touch2':
        b = _read(out, 'bank6.asm')
        _write(out, 'bank6.asm', _once(b, 'B6_8017:\n\tmovw\tRP0,#0000H\n',
                                       'B6_8017:\n\tmovw\tRP0,#0000H\t; another comment\n', 'B6_8017'))
    elif tag in ('copy6', 'copy6b'):
        six, n = _six()
        if tag == 'copy6b':
            six = [t + '\t; our comment' for t in six]
        m = _read(out, 'main.asm')
        head = re.search(r'^; -+\n; key_is_down  \(L:', m, re.M)
        block = 'fwann_copied:\n' + '\n'.join(six) + '\n\tret\n\n'
        m = m[:head.start()] + block + m[head.start():]
        _write(out, 'main.asm', _shrink_fill(m, n + 1))
    elif tag in ('rb1', 'rb2'):
        m = _read(out, 'main.asm')
        head = re.search(r'^; -+\n; key_is_down  \(L:', m, re.M)
        routine = ('; ' + '-' * 116 + '\n'
                   '; fwann_rb_routine  a routine of our own (fwann.py rebase test patch rb1): waits and returns\n'
                   ';   Callers  power_on\n'
                   'fwann_rb_routine:\n\tcall\t!delay_120\t; the patch calls an original routine (the rename case)\n'
                   + ('\tcall\t!delay_120\t; rb2: once more\n' if tag == 'rb2' else '') + '\tret\n\n')
        m = m[:head.start()] + routine + m[head.start():]
        m = _once(m, '\tcall\t!ram_init\n', '\tcall\t!ram_init\n\tcall\t!fwann_rb_routine\t; rebase test patch rb1\n',
                  'power_on')
        g = _db_line(m)
        m = m[:g.start(1)] + '; fwann rebase test rb1: a line of ours directly in front of a data line\n' + m[g.start(1):]
        _write(out, 'main.asm', _shrink_fill(m, 3 + 3 + 1 + (3 if tag == 'rb2' else 0)))
        b = _read(out, 'bank6.asm')
        _write(out, 'bank6.asm', _once(b, 'B6_8017:\n\tmovw\tRP0,#0000H\n',
                                       'B6_8017:\n\tmovw\tRP0,#0\t; the voice number starts at 0\n', 'B6_8017'))
    else:
        raise SystemExit(f'fwann_test: no tree {tag}')
    return out


# the data line that A1 c re-reads as code (the second db line behind card_header's comment): its bytes read as whole
# instructions without a branch, and the vendored assembler encodes their default rendering back to the same bytes
# (not every data block does: lcd_glyphs' bit operand and sysex_end_keys' addressing mode assemble otherwise)
DB_LABEL, DB_LINE = 'card_header', 1


def _db_line(m):
    g = re.search(r'^' + DB_LABEL + r':\n(?:;.*\n)*' + r'\tdb\t[^\n]*\n' * DB_LINE + r'(\tdb\t[^;\n]*\n)', m, re.M)
    if not g:
        raise SystemExit(f'fwann_test: {DB_LABEL}: no db line {DB_LINE + 1} without a comment behind its comment lines')
    return g


def _first_line(d, name, suffix):
    r = _read(d, name)
    first = r.split('\n', 1)[0]
    _write(d, name, _once(r, first + '\n', first + suffix + '\n', name + ' first line'))


def a1_tree(tag, out, rb1_patch=None):
    """A changed fw/d550 (A1) in out: the images stay the same; see the module's doc."""
    import argparse
    import fwann
    import fwsrc
    if os.path.exists(out):
        shutil.rmtree(out)
    shutil.copytree(SRC, out)
    if tag == 'a1a':
        _first_line(out, 'irom.asm', ' (A1: comment edited)')
        _first_line(out, 'bank4.asm', ' (A1: comment edited)')
        fwsrc.rename(argparse.Namespace(fw2='delay_120', names=['fwann_rb_delay'], src=out))
    elif tag == 'a1b':
        p = fwann.Patch(rb1_patch)
        op = next((o for o in p.ops if any(it.kind == 'lit' and it.text == 'fwann_rb_routine:' for it in o[4])), None)
        if op is None or not op[1].startswith('insert') or '/' not in op[2]:
            raise SystemExit(f'fwann_test: a1b: rb1\'s routine is not inserted at a text line ({op and op[1:3]})')
        prof, files = fwann.load_ann(os.path.join(ROOT, 'fw', 'ann'))
        k = next(i for i, it in enumerate(files[op[0]]) if it.id == op[2])
        lines = _read(out, op[0]).split('\n')
        lines[k:k] = ['; a comment line of A1 in front of the patch\'s anchor (rebase test b)']
        _write(out, op[0], '\n'.join(lines))
    elif tag == 'a1c':
        prof, files = fwann.load_ann(os.path.join(ROOT, 'fw', 'ann'))
        imgs = fwann.load_images(prof, {'eprom': os.path.join(ROOT, 'roms', 'firmware', prof['images']['eprom']['name']),
                                        'irom': os.path.join(ROOT, 'roms', 'firmware', prof['images']['irom']['name'])})
        views = fwann.make_views(prof, imgs)
        m = _read(out, 'main.asm')
        g = _db_line(m)
        its = files['main.asm']
        k = next(i for i, it in enumerate(its) if it.kind == 'lit' and it.text == DB_LABEL + ':')
        db = [it for it in its[k:] if it.kind != 'lit'][DB_LINE]
        v, a, code = views[db.view], db.addr, []
        while a < db.addr + db.n:
            n, mn, _ = fwann.mame_insn(v, a)
            if mn in fwtrace_flow():
                raise SystemExit(f'fwann_test: a1c: {db.ref} does not read as code without a branch')
            code.append(fwann.render(fwann.Item('code', db.view, a, n), views, {}))
            a += n
        if a != db.addr + db.n:
            raise SystemExit(f'fwann_test: a1c: {db.ref} does not read as whole instructions')
        _write(out, 'main.asm', m[:g.start(1)] + '\n'.join(code) + '\n' + m[g.end(1):])
    elif tag == 'a1d':
        b = _read(out, 'bank6.asm')
        _write(out, 'bank6.asm', _once(b, 'B6_8017:\n\tmovw\tRP0,#0000H\n',
                                       'B6_8017:\n\tmovw\tRP0,#0000H\t; A1: a comment of its own (rebase test d)\n',
                                       'B6_8017'))
    else:
        raise SystemExit(f'fwann_test: no A1 {tag}')
    return out


def fwtrace_flow():
    import fwtrace
    return fwtrace.FLOW


def make_ann(tree, out, work):
    """Assemble tree (it must give the original images), unbake it with its listing -> the annotation in out."""
    import argparse
    import fwann
    prof = fwann.d550_profile()
    imgs, lst = fwann.assemble(prof, tree, work)
    for key, data in imgs.items():
        if fwann.sha(data) != prof['images'][key]['sha256']:
            raise SystemExit(f'fwann_test: {tree} does not assemble to the image {key}')
    if os.path.exists(out):
        shutil.rmtree(out)
    fwann.cmd_unbake(argparse.Namespace(src=tree, listing=lst, o=out))
    return out



def rebase_merge_rule():
    """The conflict rule of fwann.merge3 on a few lines of our own: the anchor of an insertion is the line in front of
    it, at the top of a file (make-patch's insert before) the line behind it; the line beside is no conflict."""
    import fwann
    base = ['a', 'b', 'c']
    cases = [  # (A1, patched, conflict expected)
        (['a', 'B', 'c'], ['a', 'X', 'b', 'c'], False),     # insert after a; A1 changes b, the line behind: no conflict
        (['A', 'b', 'c'], ['a', 'X', 'b', 'c'], True),      # A1 changes the anchor a
        (['a', 'Y', 'b', 'c'], ['a', 'X', 'b', 'c'], True),  # both insert at one place
        (['A', 'b', 'c'], ['X', 'a', 'b', 'c'], True),      # insert before a (top of the file); A1 changes a, its anchor
        (['a', 'B', 'c'], ['X', 'a', 'b', 'c'], False),     # A1 changes b: beside
        (['Y', 'a', 'b', 'c'], ['X', 'a', 'b', 'c'], True),  # both insert at the top
        (['a', 'b', 'C'], ['a', 'X', 'c'], False),          # the patch replaces b; A1 changes c beside it
        (['a', 'B', 'c'], ['a', 'X', 'c'], True),           # A1 changes b, which the patch replaces
    ]
    for k, (a1, pt, want) in enumerate(cases):
        merged, conf = fwann.merge3(base, a1, pt)
        if bool(conf) != want:
            raise SystemExit(f'fwann_test: merge rule case {k + 1}: conflict {bool(conf)}, want {want}')
    print(f'fwann_test: the merge rule: {len(cases)} cases as expected')


def rebase_tests(work):
    """The rebase cases (a)-(e): rb1 / rb2 made against fw/ann (A0), rebased onto the annotations of a1a-a1d."""
    import fwann
    rebase_merge_rule()
    if os.path.exists(work):
        shutil.rmtree(work)
    os.makedirs(os.path.join(work, 'patches'))
    prof = fwann.d550_profile()
    img = {k: os.path.join(ROOT, 'roms', 'firmware', v['name']) for k, v in prof['images'].items()}
    a0 = os.path.join(ROOT, 'fw', 'ann')
    pd = os.path.join(work, 'patches')

    def make(tag, base=None):
        import argparse
        tree = edited_tree(tag, os.path.join(work, tag + '-tree'))
        return fwann.cmd_make_patch(argparse.Namespace(ann=a0, eprom=img['eprom'], irom=img['irom'], edited=tree,
                                                       name=tag, base=base, o=os.path.join(pd, tag + '.patch'),
                                                       work=work))[0]
    rb1 = make('rb1')
    rb2 = make('rb2', rb1)
    anns = {}
    for tag in ('a1a', 'a1b', 'a1c', 'a1d'):
        tree = a1_tree(tag, os.path.join(work, tag + '-tree'), rb1)
        anns[tag] = make_ann(tree, os.path.join(work, 'ann-' + tag), os.path.join(work, tag + '-asm'))

    def run(case, a1, paths, **kw):
        out = os.path.join(work, 'out-' + case)
        try:
            rep = fwann.rebase(paths, anns[a1], img, os.path.join(work, 'w-' + case), out_dir=out, **kw)
        except fwann.Fault as e:
            return None, str(e), out
        for ln in rep:
            print(f'  ({case}) {ln}')
        import argparse
        fwann.cmd_check_patches(argparse.Namespace(ann=anns[a1], eprom=img['eprom'], irom=img['irom'], dirs=[out],
                                                   work=os.path.join(work, 'w-' + case)))
        return [fwann.Patch(os.path.join(out, os.path.basename(p))) for p in paths], None, out

    def fail(case, why):
        raise SystemExit(f'fwann_test: rebase case ({case}): {why}')
    # (a) comments elsewhere and a rename of the symbol the patch's own code calls (A0 found without --old-ann)
    ps, err, _ = run('a', 'a1a', [rb1])
    if err:
        fail('a', err)
    lits = [it.text for o in ps[0].ops for it in o[4] if it.kind == 'lit']
    if not any('!fwann_rb_delay' in x for x in lits) or any('delay_120' in x for x in lits):
        fail('a', 'the rename is not applied to the patch\'s own line')
    # (b) a comment line in front of the anchor: NEXT/k -> NEXT/k+1
    old = fwann.Patch(rb1)
    ps, err, _ = run('b', 'a1b', [rb1], old_ann=a0)
    if err:
        fail('b', err)
    k = next(i for i, o in enumerate(old.ops) if any(it.kind == 'lit' and it.text == 'fwann_rb_routine:' for it in o[4]))
    nxt, n = old.ops[k][2].split('/')
    if ps[0].ops[k][2] != f'{nxt}/{int(n) + 1}':
        fail('b', f'the anchor {old.ops[k][2]} became {ps[0].ops[k][2]}, want {nxt}/{int(n) + 1}')
    # (c) the data line behind the patch's comment line re-read as code: the partition changes beside the insertion
    ps, err, _ = run('c', 'a1c', [rb1], old_ann=a0)
    if err:
        fail('c', err)
    if [o[1:4] for o in ps[0].ops] != [o[1:4] for o in old.ops]:
        fail('c', 'the anchors changed')
    # (d) A1 changes the comment of a line the patch replaces: a conflict, nothing written
    ps, err, out = run('d', 'a1d', [rb1], old_ann=a0)
    if err is None or 'conflict bank6.asm B6:8017' not in err or os.path.exists(out):
        fail('d', f'want the conflict at B6:8017 and nothing written, got {err!r:.300}')
    tree = err.split('conflict markers: ')[1].split(';')[0]
    if '<<<<<<< A1' not in _read(tree, 'bank6.asm'):
        fail('d', 'no conflict markers in the merged tree')
    print('  (d) ' + err.split('\n')[0])
    # (e) the chain rb1 <- rb2 over (a): both rebased, in order
    ps, err, _ = run('e', 'a1a', [rb2, rb1])
    if err:
        fail('e', err)
    if ps[0].base != ('patch', 'rb1', ps[1].hash) or not any('!fwann_rb_delay' in it.text for o in ps[0].ops
                                                             for it in o[4] if it.kind == 'lit'):
        fail('e', 'rb2 is not based on the rebased rb1, or the rename is missing')
    print('fwann_test: rebase cases (a)-(e) as expected')

if __name__ == '__main__':
    if sys.argv[1] == 'a1':
        a1_tree(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)
        print(f'fwann_test: {sys.argv[3]}: the A1 tree {sys.argv[2]}')
    elif sys.argv[1] == 'rebase-tests':
        rebase_tests(sys.argv[2])
    else:
        edited_tree(sys.argv[1], sys.argv[2])
        print(f'fwann_test: {sys.argv[2]}: the tree {sys.argv[1]}')
