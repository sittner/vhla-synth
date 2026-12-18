#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The licence header of every public source file of ours (make check-headers; pub/*/NOTICE.md says what is under
which licence).

    headers.py check              every public file of ours carries the header of its kind, or REUSE.toml lists it;
                                  no REUSE.toml path and no table entry below is stale
    headers.py apply [--dry-run]  writes the header into every public file of ours that lacks it or has another one;
                                  a second run changes nothing
    headers.py inventory          the public files per kind and side, and the files without a header per reason
    headers.py toml SIDE          REUSE.toml with only the blocks and paths that place a file of SIDE (cpu or clone)
    headers.py selftest           one planted file per kind in a scratch folder: check fails, apply, apply again
                                  changes nothing, check passes; a listed file, a generated file and a required first
                                  line are left as they are

The public set is the split map's cpu, clone and both sides (splitmap.py); in a tree without the map (a public
repository) it is every tracked file. The header is two lines (three for a file transcribed from a third
party), in the file's comment form, after the lines that must stay first (a shebang, a Python coding line, LaTeX
magic comments, an XML declaration):

    # Copyright (C) 2026 <the copyright holder's name>
    # SPDX-License-Identifier: GPL-3.0-or-later         (documents: .md, .tex, .sty, .bib: CC-BY-SA-4.0)

Never touched: files of the fork and private sides, submodules, the licence texts, REUSE.toml, the files REUSE.toml
lists (third-party files, data whose bytes a check reads or hashes, records written by tools: the listing carries
their licence), and the generated sources of the design (GENERATED: their generator writes the header through
text() below; check-*-pkg compares them). Nothing is read from git's configuration or the environment: the result
depends only on the tree.
"""
import os
import re
import shutil
import sys
import tempfile
import tomllib

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import splitmap  # noqa: E402

COPYRIGHT = 'Copyright (C) 2026 Sascha Ittner'
GPL3 = 'GPL-3.0-or-later'
CCBYSA = 'CC-BY-SA-4.0'

# third-party origins of files of ours: the copyright line it adds and the licence the file keeps (NOTICE.md)
ORIGINS = {}
# files of ours transcribed from a third party's code
DERIVED = {}
# generated sources of the design (committed, compared with their generator's output): path -> (generator, origin)
GENERATED = {
    'hdl/upd78312/rtl/upd78312_tab_pkg.vhd': ('hdl/upd78312/tools/gen_core.py', None),
}
# a tree's own entries (model/tools/cpuroot.py tree_data: HEADER_ORIGINS, HEADER_DERIVED, HEADER_GENERATED)
import cpuroot  # noqa: E402
_MORE = cpuroot.tree_data()
if _MORE:
    ORIGINS.update(getattr(_MORE, 'HEADER_ORIGINS', {}))
    DERIVED.update(getattr(_MORE, 'HEADER_DERIVED', {}))
    GENERATED.update(getattr(_MORE, 'HEADER_GENERATED', {}))

# comment form per file kind: (prefix, suffix)
FORMS = {'#': ('# ', ''), '--': ('-- ', ''), '/*': ('/* ', ' */'), ';': ('; ', ''), '%': ('% ', ''),
         '<!--': ('<!-- ', ' -->')}
BY_EXT = {'.py': '#', '.sh': '#', '.mk': '#', '.tcl': '#', '.xdc': '#', '.gitignore': '#', '.yml': '#',
          '.vhd': '--',
          '.c': '/*', '.h': '/*', '.cpp': '/*', '.S': '/*', '.ld': '/*',
          '.asm': ';', '.inc': ';',
          '.tex': '%', '.sty': '%', '.bib': '%',
          '.md': '<!--'}
BY_NAME = {'Makefile': '#', 'latexmkrc': '#', '.gitignore': '#'}
DOCUMENT_FORMS = ('.md', '.tex', '.sty', '.bib')
NEVER = ('LICENSE', 'REUSE.toml', '.gitmodules')      # and LICENSES/ (.gitmodules: git's list of the submodules)

HEADER_LINE = re.compile(r'^(Copyright \(C\) |SPDX-License-Identifier: )')
CODING = re.compile(r'^[ \t\f]*#.*?coding[:=][ \t]*[-_.a-zA-Z0-9]+')
TEX_MAGIC = re.compile(r'^%\s*!\s*tex\b', re.I)


def form_of(path):
    base = os.path.basename(path)
    if base in BY_NAME:
        return BY_NAME[base]
    return BY_EXT.get(os.path.splitext(base)[1])


def licence_of(path):
    if path in DERIVED:
        return ORIGINS[DERIVED[path]][1]
    if path in GENERATED and GENERATED[path][1]:
        return ORIGINS[GENERATED[path][1]][1]
    ext = os.path.splitext(path)[1]
    return CCBYSA if ext in DOCUMENT_FORMS else GPL3


def lines_for(form, origin=None, licence=None):
    pre, suf = FORMS[form]
    body = [COPYRIGHT]
    if origin:
        body.append(ORIGINS[origin][0])
    body.append('SPDX-License-Identifier: ' + (licence or (ORIGINS[origin][1] if origin else GPL3)))
    return [pre + b + suf for b in body]


def text(form, origin=None):
    """the header as its generator writes it into a generated file: form = '--', '/*', '#' ...; origin = a key of ORIGINS or
    None"""
    return '\n'.join(lines_for(form, origin)) + '\n'


def expected(path):
    form = form_of(path)
    origin = DERIVED.get(path) or (GENERATED[path][1] if path in GENERATED else None)
    return lines_for(form, origin, licence_of(path))


# ---- REUSE.toml ------------------------------------------------------------------------------------------------------

def glob_rx(pat):
    out, i = [], 0
    while i < len(pat):
        if pat.startswith('**/', i):
            out.append('(?:.*/)?')
            i += 3
        elif pat.startswith('**', i):
            out.append('.*')
            i += 2
        elif pat[i] == '*':
            out.append('[^/]*')
            i += 1
        else:
            out.append(re.escape(pat[i]))
            i += 1
    return re.compile('^' + ''.join(out) + '$')


class Listing:
    """REUSE.toml's annotations in file order, each with its paths and the reason of the "# reason:" line above it"""

    def __init__(self, path):
        self.path = path
        self.blocks = []
        if not os.path.exists(path):
            return
        raw = open(path, encoding='utf-8').read()
        data = tomllib.loads(raw)
        reasons = [m.group(1) for m in re.finditer(r'(?m)^# reason: (\S+)', raw)]
        ann = data.get('annotations', [])
        if len(reasons) != len(ann):
            raise SystemExit(f'headers: {path}: {len(ann)} annotations but {len(reasons)} "# reason:" lines')
        for a, r in zip(ann, reasons):
            pats = a['path'] if isinstance(a['path'], list) else [a['path']]
            self.blocks.append((r, pats, [glob_rx(p) for p in pats]))

    def reason(self, path):
        """the reason of the last block that lists the path (REUSE: the last matching annotation holds), or None"""
        got = None
        for r, _, rxs in self.blocks:
            if any(x.match(path) for x in rxs):
                got = r
        return got

    def stale(self, paths):
        return [p for _, pats, rxs in self.blocks for p, x in zip(pats, rxs) if not any(x.match(q) for q in paths)]


# ---- the public set and the classes ----------------------------------------------------------------------------------

def public_set(root=ROOT):
    """-> ({path: side}, every tracked path, whether the map was there)"""
    if os.path.exists(os.path.join(root, '.git')):
        files = splitmap.tracked(root)
    else:                                   # not a repository's top (the self-test's scratch tree): every file in it
        files = sorted(os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs)
    mp = os.path.join(root, os.path.relpath(splitmap.MAP, splitmap.ROOT))
    if not os.path.exists(mp):
        return {p: 'public' for p in files}, files, False
    got, _, _ = splitmap.place(splitmap.parse(open(mp, encoding='utf-8').read()), files)
    return {p: r.side for p, r in got.items() if r.side in splitmap.PUBLIC}, files, True


def classify(path, root, listing):
    """-> (kind, reason): kind 'ours' (gets the header), 'generated' (its generator writes it), 'listed', 'submodule',
    'licence', 'unknown'"""
    full = os.path.join(root, path)
    if os.path.islink(full) or not os.path.isfile(full):
        return 'submodule', 'submodule (its own licence)'
    if path in NEVER or path.startswith('LICENSES/'):
        return 'licence', 'licence text or listing'
    if path in GENERATED:
        return 'generated', 'generated source (the generator writes the header)'
    r = listing.reason(path)
    if r:
        return 'listed', r
    if form_of(path):
        if path in DERIVED:
            return 'ours', 'derived (third-party origin: ' + DERIVED[path] + ')'
        return 'ours', 'document' if licence_of(path) == CCBYSA else 'code'
    return 'unknown', 'no comment form and not in REUSE.toml'


def split_keep(lines, path):
    """the number of first lines that must stay first"""
    n = 0
    if lines and (lines[0].startswith('#!') or lines[0].startswith('<?xml')):
        n = 1
    if path.endswith('.py'):
        for i in (0, 1):
            if i < len(lines) and i >= n and CODING.match(lines[i]):
                n = i + 1
    if os.path.splitext(path)[1] in ('.tex', '.sty'):
        while n < len(lines) and TEX_MAGIC.match(lines[n]):
            n += 1
    return n


def header_block(lines, at, form):
    """the end of the header-like lines that start at `at` (our two or three lines, in any licence)"""
    pre, suf = FORMS[form]
    j = at
    while j < len(lines):
        s = lines[j]
        if not (s.startswith(pre) and s.endswith(suf)):
            break
        inner = s[len(pre):len(s) - len(suf)] if suf else s[len(pre):]
        if not HEADER_LINE.match(inner):
            break
        j += 1
    return j


def read(full):
    data = open(full, 'rb').read()
    try:
        s = data.decode('utf-8')
    except UnicodeDecodeError:
        return None, None
    nl = '\r\n' if '\r\n' in s.split('\n', 1)[0] + '\n' else '\n'
    return s, nl


def state(path, root):
    """-> ('ok' | 'missing' | 'wrong' | 'unreadable', new text or None)"""
    full = os.path.join(root, path)
    s, nl = read(full)
    if s is None:
        return 'unreadable', None
    lines = s.split(nl)
    form = form_of(path)
    want = expected(path)
    at = split_keep(lines, path)
    end = header_block(lines, at, form)
    if lines[at:end] == want:
        return 'ok', None
    new = lines[:at] + want + lines[end:]
    if s == '':
        new = want + ['']
    return ('wrong' if end > at else 'missing'), nl.join(new)


def scan(root=ROOT):
    pub, files, mapped = public_set(root)
    listing = Listing(os.path.join(root, 'REUSE.toml'))
    rows = []
    for p in sorted(pub):
        kind, reason = classify(p, root, listing)
        rows.append((p, pub[p], kind, reason))
    return rows, listing, files, mapped


def check(root=ROOT, quiet=False):
    rows, listing, files, mapped = scan(root)
    faults = []
    for p, side, kind, reason in rows:
        if kind == 'unknown':
            faults.append(f'{p}: {reason}')
        elif kind in ('ours', 'generated'):
            st, _ = state(p, root)
            if st != 'ok':
                how = f'make the generator ({GENERATED[p][0]}) write it' if kind == 'generated' else 'headers.py apply'
                faults.append(f'{p}: header {st} ({how})')
    for g in listing.stale(files):
        faults.append(f'REUSE.toml: the path {g} lists no tracked file')
    if mapped:
        # a stale entry: a file this tree's map places (a public tree's map has its own sides' rules only: the other
        # repository's files are no entry of this tree)
        rules = splitmap.parse(open(os.path.join(root, os.path.relpath(splitmap.MAP, splitmap.ROOT)), encoding='utf-8').read())
        for p in list(DERIVED) + list(GENERATED):
            if not os.path.isfile(os.path.join(root, p)) and p in splitmap.place(rules, [p])[0]:
                faults.append(f'headers.py: {p} (DERIVED / GENERATED) is not in the tree')
    for f in faults if not quiet else ():
        print('FAIL', f)
    n = sum(1 for r in rows if r[2] in ('ours', 'generated'))
    if not quiet:
        print(f'check-headers: {len(rows)} public files, {n} with a header, {len(rows) - n} without (listed, '
              f'submodules, licence texts); {len(faults)} fault(s); {"PASS" if not faults else "FAIL"}')
    return 1 if faults else 0


def apply(root=ROOT, dry=False, quiet=False):
    rows, _, _, _ = scan(root)
    changed, bad = [], []
    for p, side, kind, reason in rows:
        if kind != 'ours':
            continue
        st, new = state(p, root)
        if st == 'unreadable':
            bad.append(p)
        elif st != 'ok':
            changed.append((p, st))
            if not dry:
                full = os.path.join(root, p)
                mode = os.stat(full).st_mode
                with open(full, 'w', encoding='utf-8', newline='') as f:
                    f.write(new)
                os.chmod(full, mode)
    if not quiet:
        for p, st in changed:
            print(f'{"would write" if dry else "wrote"} ({st}): {p}')
        for p in bad:
            print(f'FAIL not UTF-8, left alone: {p}')
        print(f'headers apply: {len(changed)} file(s) {"to change" if dry else "changed"}')
    return 1 if bad else 0


def inventory(root=ROOT):
    rows, _, _, _ = scan(root)
    from collections import Counter
    c = Counter()
    for p, side, kind, reason in rows:
        if kind == 'ours':
            k = 'ours ' + reason.split(' ')[0] + ' (' + licence_of(p) + ')'
        elif kind == 'generated':
            k = 'generated source (' + licence_of(p) + ')'
        else:
            k = kind + ': ' + reason
        c[(k, side)] += 1
    sides = sorted({s for _, s in c})
    print('kind'.ljust(60) + ''.join(s.rjust(8) for s in sides) + 'total'.rjust(8))
    for k in sorted({k for k, _ in c}):
        n = [c[(k, s)] for s in sides]
        print(k[:60].ljust(60) + ''.join(str(x).rjust(8) for x in n) + str(sum(n)).rjust(8))
    return 0


def toml_side(side, root=ROOT):
    sides = side.split(',')
    if not sides or any(s not in ('cpu', 'clone') for s in sides):
        print('headers: toml SIDE[,SIDE]: cpu, clone or cpu,clone (a tree that holds both sides\' files)',
              file=sys.stderr)
        return 2
    pub, _, _ = public_set(root)
    mine = [p for p, s in pub.items() if s in sides or s == 'both']
    raw = open(os.path.join(root, 'REUSE.toml'), encoding='utf-8').read()
    parts = re.split(r'(?m)^(?=# reason: )', raw)
    out = [parts[0]]
    for part in parts[1:]:
        m = re.search(r'(?ms)^path = (\[.*?\]|"[^"]*")', part)
        pats = tomllib.loads('path = ' + m.group(1))['path']
        pats = pats if isinstance(pats, list) else [pats]
        keep = [p for p in pats if any(glob_rx(p).match(q) for q in mine)]
        if keep:
            out.append(part[:m.start(1)] + '[' + ', '.join(f'"{p}"' for p in keep) + ']' + part[m.end(1):])
    sys.stdout.write(''.join(out).rstrip('\n') + '\n')
    return 0


# ---- self-test -------------------------------------------------------------------------------------------------------

def selftest():
    fails = []
    tmp = tempfile.mkdtemp(prefix='headers-selftest-')
    try:
        plants = {
            'a/tool.py': '#!/usr/bin/env python3\n# -*- coding: utf-8 -*-\n"""doc"""\nprint(1)\n',
            'a/run.sh': '#!/bin/sh\necho hi\n',
            'a/part.mk': 'x:\n\ttrue\n',
            'a/Makefile': 'all:\n',
            'a/s.tcl': 'puts hi\n', 'a/p.xdc': 'set_property x y [get_ports z]\n',
            'a/e.vhd': '-- e: an entity\nlibrary ieee;\n',
            'a/m.c': 'int main(void) { return 0; }\n', 'a/m.h': '#pragma once\n', 'a/m.cpp': '// x\n',
            'a/s.S': '.text\n', 'a/l.ld': 'SECTIONS { }\n',
            'a/p.asm': '        cpu     78310\n', 'a/i.inc': 'X equ 1\n',
            'a/d.tex': '% !TeX program = lualatex\n\\section{x}\n', 'a/s.sty': '\\ProvidesPackage{s}\n',
            'a/r.bib': '@misc{x, title={y}}\n', 'a/README.md': '# Title\n\ntext\n',
            'a/crlf.py': 'print(1)\r\nprint(2)\r\n', 'a/empty.py': '',
            'a/old.vhd': '-- Copyright (C) 2025 Someone Else\n-- SPDX-License-Identifier: MIT\nentity x is end;\n',
            'a/data.txt': 'payload\n', 'a/vec.json': '{}\n', 'a/gen_pkg.vhd': '-- generated\n',
            'a/plain.xyz': 'what\n',
        }
        for p, s in plants.items():
            os.makedirs(os.path.join(tmp, os.path.dirname(p)), exist_ok=True)
            with open(os.path.join(tmp, p), 'w', newline='') as f:
                f.write(s)
        os.chmod(os.path.join(tmp, 'a/run.sh'), 0o755)
        with open(os.path.join(tmp, 'REUSE.toml'), 'w') as f:
            f.write('version = 1\n# reason: data\n[[annotations]]\npath = ["**/*.txt", "a/*.json"]\n'
                    'precedence = "closest"\nSPDX-FileCopyrightText = "x"\nSPDX-License-Identifier = "GPL-3.0-or-later"\n'
                    '# reason: hashed\n[[annotations]]\npath = "a/plain.xyz"\nprecedence = "override"\n'
                    'SPDX-FileCopyrightText = "x"\nSPDX-License-Identifier = "GPL-3.0-or-later"\n')
        GENERATED['a/gen_pkg.vhd'] = ('a/gen.py', None)
        saved = dict(plants)

        def expect(what, cond):
            if not cond:
                fails.append(what)

        def body(p):
            return open(os.path.join(tmp, p), newline='').read()

        expect('check fails before apply', check(tmp, quiet=True) == 1)
        apply(tmp, quiet=True)
        after = {p: body(p) for p in plants}
        apply(tmp, quiet=True)
        expect('a second apply changes nothing', all(body(p) == after[p] for p in plants))
        # the generated file still lacks its header: check fails on it alone; then the "generator" writes it
        expect('check fails on a generated file without its header', check(tmp, quiet=True) == 1)
        with open(os.path.join(tmp, 'a/gen_pkg.vhd'), 'w') as f:
            f.write(text('--') + saved['a/gen_pkg.vhd'])
        expect('check passes after apply and the generator', check(tmp, quiet=True) == 0)
        expect('listed files untouched', body('a/data.txt') == saved['a/data.txt']
               and body('a/vec.json') == saved['a/vec.json'] and body('a/plain.xyz') == saved['a/plain.xyz'])
        expect('the generated file is not written by apply', after['a/gen_pkg.vhd'] == saved['a/gen_pkg.vhd'])
        t = after['a/tool.py'].split('\n')
        expect('shebang and coding line stay first', t[0].startswith('#!') and 'coding' in t[1]
               and t[2] == '# ' + COPYRIGHT and t[3] == '# SPDX-License-Identifier: GPL-3.0-or-later' and t[4] == '"""doc"""')
        expect('the LaTeX magic comment stays first', after['a/d.tex'].startswith('% !TeX program')
               and '% SPDX-License-Identifier: CC-BY-SA-4.0\n\\section' in after['a/d.tex'])
        expect('markdown: an HTML comment, CC-BY-SA-4.0', after['a/README.md'].startswith('<!-- ' + COPYRIGHT + ' -->\n'
               '<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->\n# Title'))
        expect('C: block comments', after['a/l.ld'].startswith('/* ' + COPYRIGHT + ' */\n'))
        expect('assembly: semicolon', after['a/p.asm'].startswith('; ' + COPYRIGHT + '\n'))
        expect('CRLF kept', after['a/crlf.py'] == '# ' + COPYRIGHT + '\r\n# SPDX-License-Identifier: GPL-3.0-or-later\r\n'
               'print(1)\r\nprint(2)\r\n')
        expect('an empty file gets the header', after['a/empty.py'].count('\n') == 2)
        expect('another header is replaced, not doubled', after['a/old.vhd'] == '-- ' + COPYRIGHT +
               '\n-- SPDX-License-Identifier: GPL-3.0-or-later\nentity x is end;\n')
        expect('the mode is kept', os.stat(os.path.join(tmp, 'a/run.sh')).st_mode & 0o777 == 0o755)
        def unheaded(s, p, old=0):
            ls = s.replace('\r\n', '\n').split('\n')
            at = split_keep(ls, p)
            return ls[:at] + ls[header_block(ls, at, form_of(p)):] if not old else ls[:at] + ls[at + old:]
        expect('only the header changed', all(unheaded(after[p], p) == unheaded(saved[p], p, 2 if p == 'a/old.vhd' else 0)
                                              for p in plants if form_of(p) and p != 'a/gen_pkg.vhd'))
        # an unknown kind fails until it is listed
        with open(os.path.join(tmp, 'a/new.unknownkind'), 'w') as f:
            f.write('x\n')
        expect('a file of no known kind and not listed fails', check(tmp, quiet=True) == 1)
        os.remove(os.path.join(tmp, 'a/new.unknownkind'))
        # a stale REUSE.toml path fails
        os.remove(os.path.join(tmp, 'a/plain.xyz'))
        expect('a REUSE.toml path that lists nothing fails', check(tmp, quiet=True) == 1)
        # toml_side's block filter
        expect('glob ** crosses folders, * does not', glob_rx('**/*.txt').match('a/b/c.txt')
               and glob_rx('**/*.txt').match('c.txt') and not glob_rx('a/*.json').match('a/b/c.json'))
    finally:
        GENERATED.pop('a/gen_pkg.vhd', None)
        shutil.rmtree(tmp)
    for f in fails:
        print('FAIL headers selftest:', f)
    print(f'headers selftest: {"PASS" if not fails else "FAIL"} ({len(fails)} failure(s))')
    return 1 if fails else 0


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == 'check':
        return check()
    if cmd == 'apply':
        return apply(dry='--dry-run' in argv[1:])
    if cmd == 'inventory':
        return inventory()
    if cmd == 'toml' and len(argv) == 2:
        return toml_side(argv[1])
    if cmd == 'selftest':
        return selftest()
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
