#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The split map as data (make check-split-map; docs/split-map.md is the prose around it).

    splitmap.py check [--map FILE]        every tracked path is placed by the map's rules, as below; no rule is stale
    splitmap.py list SIDE [--map FILE]    the tracked paths of one side, one per line (cpu, clone, both, fork, private;
                                          "public" = cpu + clone + both)
    splitmap.py counts [--map FILE]       the number of tracked paths per side
    splitmap.py which PATH ...            the rule that places each path
    splitmap.py selftest                  the pattern and placement rules on small made-up maps

The map (docs/split-map.txt): one rule per line, `PATTERN SIDE REASON`; `#` starts a comment line.
  - PATTERN is a path glob: `*` = any characters but `/`, `**` = any characters (also `/`), `?` = one character but
    `/`, `{a,b,c}` = one of the alternatives; a trailing `/` = the folder and everything under it.
  - SIDE is where the path goes when the public repositories are cut from this one:
      cpu      the CPU repository (generic µPD78312 only)
      clone    the other public repository (a superproject: it takes the CPU repository as a submodule)
      both     copied into each public repository (the shared tools every Makefile part calls)
      fork     a third-party tree that reaches the public repositories as a submodule of our fork, not as copied files
      private  stays in this repository only
  - A rule whose pattern starts with `!` is an override (the cross-cutting rules: every history/ folder). A path one
    override matches belongs to it; two overrides on one path are a fault.
  - Every other path is matched by exactly one ordinary rule: none or two are a fault.
  - A rule that places no tracked path is a fault (a stale row).
  - A line `@SIDE FOLDER/ REASON` says where the other public repository reaches a side's files: `@cpu vhdl78312/` = the
    side clone's repository holds the CPU repository as its submodule in that folder, so a cpu path P is FOLDER/P there (one
    line for the side, no row per file). The folder is model/tools/cpuroot.py's SUB (check: they agree).
Nothing private is read; the input is `git ls-files` (or, outside git, every file under the tree but build/).
"""
import os
import re
import subprocess
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
MAP = os.path.join(ROOT, 'docs', 'split-map.txt')
SIDES = ('cpu', 'clone', 'both', 'fork', 'private')
PUBLIC = ('cpu', 'clone', 'both')


class MapError(Exception):
    pass


def glob_rx(pat):
    """A path glob as a regular expression (the syntax above)."""
    if pat.endswith('/'):
        pat += '**'
    out, i = [], 0
    while i < len(pat):
        c = pat[i]
        if pat.startswith('**/', i):
            out.append('(?:.*/)?')            # **/ = no folder or any folders
            i += 3
        elif pat.startswith('**', i):
            out.append('.*')
            i += 2
        elif c == '*':
            out.append('[^/]*')
            i += 1
        elif c == '?':
            out.append('[^/]')
            i += 1
        elif c == '{':
            j = pat.find('}', i)
            if j < 0:
                raise MapError(f'unclosed {{ in {pat!r}')
            out.append('(?:' + '|'.join(glob_rx(a)[1:-1] for a in pat[i + 1:j].split(',')) + ')')
            i = j + 1
        else:
            out.append(re.escape(c))
            i += 1
    return '^' + ''.join(out) + '$'


class Rule:
    def __init__(self, line_no, pattern, side, reason):
        self.line, self.override = line_no, pattern.startswith('!')
        self.pattern = pattern[1:] if self.override else pattern
        self.side, self.reason = side, reason
        self.rx = re.compile(glob_rx(self.pattern))

    def __str__(self):
        return f'line {self.line}: {"!" if self.override else ""}{self.pattern} {self.side}'


def parse(text, name='map'):
    rules = []
    for no, ln in enumerate(text.split('\n'), 1):
        s = ln.strip()
        if not s or s.startswith('#') or s.startswith('@'):
            continue
        f = s.split(None, 2)
        if len(f) < 3 or not f[2].strip():
            raise MapError(f'{name} line {no}: needs PATTERN SIDE REASON: {s!r}')
        if f[1] not in SIDES:
            raise MapError(f'{name} line {no}: side {f[1]!r} is none of {", ".join(SIDES)}')
        rules.append(Rule(no, f[0], f[1], f[2]))
    return rules


def reach(text):
    """{side: folder} from the map's @ lines (where the side clone's repository reaches a side's files)"""
    out = {}
    for no, ln in enumerate(text.split('\n'), 1):
        s = ln.strip()
        if s.startswith('@'):
            f = s[1:].split(None, 2)
            if len(f) < 3 or f[0] not in SIDES or not f[1].endswith('/'):
                raise MapError(f'line {no}: needs @SIDE FOLDER/ REASON: {s!r}')
            out[f[0]] = f[1]
    return out


def place(rules, paths):
    """-> ({path: rule}, faults, stale rules)"""
    over = [r for r in rules if r.override]
    norm = [r for r in rules if not r.override]
    got, faults, used = {}, [], set()
    for p in paths:
        o = [r for r in over if r.rx.match(p)]
        if len(o) > 1:
            faults.append(f'{p}: matched by {len(o)} overrides: ' + '; '.join(map(str, o)))
            continue
        if o:
            got[p] = o[0]
            used.add(id(o[0]))
            continue
        m = [r for r in norm if r.rx.match(p)]
        used.update(id(r) for r in m)
        if not m:
            faults.append(f'{p}: no rule places it')
        elif len(m) > 1:
            faults.append(f'{p}: matched by {len(m)} rules: ' + '; '.join(map(str, m)))
        else:
            got[p] = m[0]
            used.add(id(m[0]))
    stale = [r for r in rules if id(r) not in used]
    return got, faults, stale


def tracked(root=ROOT):
    try:
        out = subprocess.run(['git', 'ls-files', '-z'], cwd=root, capture_output=True, check=True).stdout
        return sorted(f for f in out.decode().split('\0') if f)
    except (subprocess.CalledProcessError, FileNotFoundError):
        files = []
        for d, dirs, fs in os.walk(root):
            dirs[:] = [x for x in dirs if not (d == root and x in ('build', '.git'))]
            files += [os.path.relpath(os.path.join(d, f), root) for f in fs]
        return sorted(files)


def load(path):
    try:
        return parse(open(path, encoding='utf-8').read(), os.path.relpath(path, ROOT))
    except OSError:
        raise MapError(f'the map {path} cannot be read')


def side_of(got, side):
    want = PUBLIC if side == 'public' else (side,)
    return sorted(p for p, r in got.items() if r.side in want)


def selftest():
    fails = []

    def expect(what, cond):
        if not cond:
            fails.append(what)
    # patterns: each with a path it must match and one it must not
    cases = [('t/u78/', 't/u78/rtl/a.vhd', 't/u78x/a.vhd'),
             ('**/history/**', 't/flash/history/x.md', 't/flash/historyx/y.md'),
             ('**/history/**', 'history/a.md', 't/a/history'),
             ('t/brief-*.md', 't/brief-p1.md', 't/sub/brief-p1.md'),
             ('t/tools/{fwann,fwcov}.py', 't/tools/fwcov.py', 't/tools/fwcov2.py'),
             ('t/cov/*.{nvram,card}', 't/cov/a.card', 't/cov/a.cardx'),
             ('t/ab?.py', 't/abx.py', 't/ab/x.py'),
             ('Makefile', 'Makefile', 't/flash/Makefile')]
    for pat, yes, no in cases:
        rx = re.compile(glob_rx(pat))
        expect(f'{pat!r} matches {yes!r}', rx.match(yes))
        expect(f'{pat!r} does not match {no!r}', not rx.match(no))
    m = parse('t/a/ clone the block\n!**/history/** private records\nt/a/x.vhd cpu one file\n'
              'd/*.md clone documents\nd/old.md private stale\nnever/** private placed nothing\n')
    got, faults, stale = place(m, ['t/a/r.vhd', 't/a/history/h.md', 't/a/x.vhd', 'd/a.md', 'd/old.md',
                                   'top.txt'])
    expect('one rule places t/a/r.vhd (clone)', got.get('t/a/r.vhd') and got['t/a/r.vhd'].side == 'clone')
    expect('the override places a history file', got.get('t/a/history/h.md') and got['t/a/history/h.md'].override)
    expect('two ordinary rules on t/a/x.vhd are a fault', any(f.startswith('t/a/x.vhd: matched by 2') for f in faults))
    expect('two ordinary rules on d/old.md are a fault', any(f.startswith('d/old.md: matched by 2') for f in faults))
    expect('a path with no rule is a fault', 'top.txt: no rule places it' in faults)
    expect('a rule that places nothing is stale', [r.pattern for r in stale] == ['never/**'])
    expect('a clean map has no fault', not place(parse('a/ cpu x\nb clone y\n'), ['a/1', 'b'])[1])
    for bad in ('a/ cpu', 'a/ public x', 'a/{b cpu x'):
        try:
            parse(bad)
            fails.append(f'{bad!r} is refused')
        except MapError:
            pass
    try:
        place(parse('!a/** cpu x\n!a/b private y\n'), ['a/b'])[1][0]
    except IndexError:
        fails.append('two overrides on one path are a fault')
    expect('an @ line says where a side is reached', reach('a/ cpu x\n@cpu sub/ the submodule\n') == {'cpu': 'sub/'})
    expect('an @ line is no rule', len(parse('a/ cpu x\n@cpu sub/ the submodule\n')) == 1)
    try:
        reach('@cpu sub the folder without its slash\n')
        fails.append('an @ line without a folder is refused')
    except MapError:
        pass
    for f in fails:
        print('selftest FAIL: ' + f)
    print(f'splitmap selftest: {"FAIL" if fails else "PASS"} ({len(cases) * 2} pattern cases, 13 placement and reach cases)')
    return 1 if fails else 0


def main():
    a = sys.argv[1:]
    mp = MAP
    if '--map' in a:
        i = a.index('--map')
        mp = a[i + 1]
        del a[i:i + 2]
    if not a or a[0] not in ('check', 'list', 'counts', 'which', 'selftest'):
        print(__doc__)
        return 2
    if a[0] == 'selftest':
        return selftest()
    try:
        rules = load(mp)
    except MapError as e:
        print(f'check-split-map: FAIL: {e}')
        return 1
    paths = tracked()
    got, faults, stale = place(rules, paths)
    try:
        reached = reach(open(mp, encoding='utf-8').read())
    except MapError as e:
        print(f'check-split-map: FAIL: {e}')
        return 1
    if a[0] == 'which':
        for p in a[1:]:
            r = got.get(p)
            print(f'{p}\t' + (f'{r.side}\t{r}\t{r.reason}' if r else 'not placed')
                  + (f'\tin the side clone\'s repository: {reached[r.side]}{p}' if r and r.side in reached else ''))
        return 0
    if a[0] == 'list':
        if len(a) < 2 or a[1] not in SIDES + ('public',):
            print('list: name a side: ' + ', '.join(SIDES + ('public',)))
            return 2
        for p in side_of(got, a[1]):
            print(p)
        return 0
    counts = {s: sum(1 for r in got.values() if r.side == s) for s in SIDES}
    if a[0] == 'counts':
        for s in SIDES:
            print(f'{s}\t{counts[s]}')
        return 0
    for f in faults:
        print('FAIL ' + f)
    for r in stale:
        print(f'FAIL {os.path.relpath(mp, ROOT)} {r} places no tracked path ({r.reason})')
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cpuroot
    for side, folder in sorted(reached.items()):
        if side == 'cpu' and folder != cpuroot.SUB + '/':
            faults.append(f'@cpu {folder}: the folder is not model/tools/cpuroot.py\'s SUB ({cpuroot.SUB}/)')
    n = len(faults) + len(stale)
    print(f'check-split-map: {len(paths)} paths, {len(rules)} rules; ' + ', '.join(f'{s} {counts[s]}' for s in SIDES)
          + f'; {n} fault(s)')
    return 1 if n else 0


if __name__ == '__main__':
    sys.exit(main())
