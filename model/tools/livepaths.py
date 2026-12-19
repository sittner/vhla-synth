#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The live set of the tree and its check (make check-live-paths; docs/checks.md level 2).

    livepaths.py check                    every path a live target or a live script names exists; docs/checks.md names
                                          no target that does not exist (outside its "Retired" section)
    livepaths.py dead DIR ... [--exclude TARGET ...] [--why]
                                          the tracked files under DIR that nothing live reads, each with the files that
                                          name it (all of them dead, or none)
    livepaths.py live [--exclude TARGET ...]   the live set, one path per line
    livepaths.py needs [TARGET ...] [--deep] [--table]   the need lines of the public targets (make check-need-lines)
    livepaths.py imports [--selftest]     no public program imports or runs a private one, no CPU program one of the
                                          side clone (the map's other public side)
                                          (make check-public-imports; below "the imports of the public files")

How the live set is derived (nothing private is read; seconds):
  - the roots are the Makefile's targets without a '/' in their name (the gates, builds, board and flash targets; the
    build products are reached through them), minus --exclude;
  - `make -n -B -k ROOTS` prints every recipe line of their whole dependency tree, expanded (recursive makes descend
    with -n), and `make -p` gives every rule's prerequisites; each path named there is live;
  - a live script names further files: a path or a bare file name in its text (shell / Tcl variables substituted, the
    literals of Python's os.path.join joined), a Python import. A bare name that several tracked files share resolves
    to the one in the script's own folder, else to those whose folder the script names, else to all of them (the safe
    side: kept);
  - repeated until nothing new is reached. Paths under build/, ext-storage/, assets/, captures/, roms/ and absolute
    paths outside the tree are inputs or products, not checked for existence.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
# the Makefiles are read through make itself (their recipes as make runs them), never as text
READ_EXT = {'.py', '.sh', '.tcl', '.cpp', '.c', '.h', '.hpp', '.vhd', '.asm', '.inc', '.xdc', '.S', '.ld', '.txt',
            '.cfg', '.json'}
READ_NAMES = set()
MAX_DATA_JSON = 100_000
# a comment names a file, it does not read it
COMMENT = {'.py': r'#', '.sh': r'#', '.tcl': r'#', '.xdc': r'#', '.txt': r'#', '.vhd': r'--', '.asm': r';', '.inc': r';',
           '.cpp': r'//', '.c': r'//', '.h': r'//', '.hpp': r'//', '.S': r'#'}
NOT_CHECKED = ('build/', 'ext-storage/', 'assets/', 'captures/', 'roms/', 'sim/')
CHECKED_TOPS = ('hdl/', 'fw/', 'model/', 'asm/', 'ref/', 'docs/')
MAX_READ = 2_000_000
# known missing paths: reported (KNOWN), not failed; each entry says what the reference is. Remove an entry
# when its reference is fixed.
KNOWN = {}
# a tree's own entries for the tables of this file (model/tools/cpuroot.py tree_data: LIVE_*), added below each table
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cpuroot  # noqa: E402
_MORE = cpuroot.tree_data()


def _more(name, default):
    return getattr(_MORE, 'LIVE_' + name, default) if _MORE else default


KNOWN.update(_more('KNOWN', {}))


def git_files():
    out = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, capture_output=True, check=True).stdout
    files = [f for f in out.decode().split('\0') if f]
    # submodules are listed as one path; their files are not tracked here
    return [f for f in files if os.path.isfile(os.path.join(ROOT, f))]


def cpu_sub():
    """the CPU tree's folder in this tree when it is this tree's submodule (a superproject: model/tools/cpuroot.py),
    else None (this tree holds the CPU side's files itself)"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cpuroot
    cpu = os.path.normpath(cpuroot.CPU)
    return os.path.relpath(cpu, ROOT) if cpu.startswith(ROOT + os.sep) else None


def sub_files(sub):
    """the CPU tree's files, under its folder: they exist for every path check, but they are the CPU repository's (its
    own checks read them), so no script there is followed"""
    if not sub:
        return []
    out = subprocess.run(['git', 'ls-files', '-z'], cwd=os.path.join(ROOT, sub), capture_output=True).stdout
    return [f'{sub}/{f}' for f in out.decode().split('\0') if f and os.path.isfile(os.path.join(ROOT, sub, f))]


class Tree:
    def __init__(self):
        self.files = set(git_files())
        # a superproject: the CPU tree in its submodule; a path a program names through cpuroot.cpu() is
        # relative to it (tried after the tree's root and the reader's folder)
        self.sub = cpu_sub()
        self.foreign = set(sub_files(self.sub))
        self.files |= self.foreign
        self.by_base = {}
        for f in self.files:
            self.by_base.setdefault(os.path.basename(f), []).append(f)
        self.dirs = set()
        for f in self.files:
            d = os.path.dirname(f)
            while d:
                self.dirs.add(d)
                d = os.path.dirname(d)
        exts = {os.path.splitext(f)[1][1:] for f in self.files if os.path.splitext(f)[1]}
        exts = sorted((e for e in exts if re.fullmatch(r'[A-Za-z0-9]{1,6}', e)), key=len, reverse=True)
        # a path, or a glob a shell loop runs over (tools/data-*.sh)
        self.tok = re.compile(r'[\w.$/{}()+\-*]*[\w+\-*]\.(?:%s)(?![\w])' % '|'.join(map(re.escape, exts)))

    def is_reader(self, f):
        return (os.path.splitext(f)[1] in READ_EXT or os.path.basename(f) in READ_NAMES) and '/history/' not in '/' + f \
            and f not in self.foreign

    def bases(self, here):
        return ('', here) + ((self.sub,) if self.sub else ())


def substitute(text):
    """Shell / Tcl / make-style variables of the file itself, and Python's os.path.join literals."""
    var = {}
    for m in re.finditer(r'^\s*(?:export\s+)?([A-Za-z_]\w*)=("?)([^"\s;#]*)\2', text, re.M):
        var[m.group(1)] = m.group(3)
    for m in re.finditer(r'^\s*set\s+([A-Za-z_]\w*)\s+("?)([^"\s;\]]+)\2', text, re.M):
        var[m.group(1)] = m.group(3)
    for m in re.finditer(r'^\s*([A-Z_][A-Z0-9_]*)\s*:?=\s*(\S+)\s*$', text, re.M):
        var.setdefault(m.group(1), m.group(2))
    # the tree's root as the scripts name it ($R / $ROOT from `cd "$(dirname "$0")/../../.." && pwd`, make's
    # $(CURDIR), Tcl's $hdl = the hdl folder): left unresolved, a path behind it would count as a bare name
    for k in ('R', 'ROOT', 'CURDIR'):
        var[k] = '.'
    var['hdl'] = 'hdl'
    for _ in range(4):
        for k, v in var.items():
            var[k] = re.sub(r'\$\{?(\w+)\}?', lambda m: var.get(m.group(1), m.group(0)) if m.group(1) != k else m.group(0), v)
    text2 = re.sub(r'\$\{(\w+)\}|\$(\w+)|\$\((\w+)\)', lambda m: var.get(m.group(1) or m.group(2) or m.group(3), m.group(0)), text)
    # os.path.join(d, 'fw', 'boot.c') with d not the tree's root: the path is relative to d, so it keeps a '$'
    # (a pattern for the existence check; its file name still counts for what is live)
    text2 = re.sub(r"""os\.path\.join\(\s*(?!ROOT\b|R\b)([A-Za-z_]\w*)\s*,\s*(['"])""", r'os.path.join($\1/\2', text2)
    # 'hdl', 'upd78312', 'tools' -> hdl/upd78312/tools (os.path.join's literals)
    joined = re.sub(r"""(['"])([\w.\-]+)\1(?:\s*,\s*(['"])([\w.\-/*]+)\3)+""",
                    lambda m: '/'.join(re.findall(r"""['"]([\w.\-/*]+)['"]""", m.group(0))), text2)
    return text2 + '\n' + joined


class Live:
    def __init__(self, tree):
        self.t = tree
        self.edges = {}          # reader -> set of files it names
        self.missing = {}        # reader -> set of explicit paths that do not exist

    def resolve(self, tok, ref, text, hints):
        tok = tok.strip('()"\'{}')
        tok = re.sub(r'^.*\$[\w{}()]*/', '', tok)          # an unresolved variable in front: keep what follows it
        if tok.startswith(ROOT + '/'):
            tok = tok[len(ROOT) + 1:]
        tok = re.sub(r'^(\./)+', '', tok)
        if not tok or tok.startswith('/'):
            return set(), None
        if '/' in tok:
            for base in self.t.bases(os.path.dirname(ref)):
                p = os.path.normpath(os.path.join(base, tok))
                if p in self.t.files:
                    return {p}, None
                if '*' in p:
                    rx = re.compile('^' + re.escape(p).replace(r'\*', '[^/]*') + '$')
                    hit = {f for f in self.t.files if rx.match(f)}
                    if hit:
                        return hit, None
            p = os.path.normpath(tok)
            tops = CHECKED_TOPS + ((self.t.sub + '/',) if self.t.sub else ())
            explicit = p if p.startswith(tops) and not p.startswith(NOT_CHECKED) and '*' not in p else None
            if explicit and (os.path.exists(os.path.join(ROOT, p)) or
                             (self.t.sub and os.path.exists(os.path.join(ROOT, self.t.sub, p)))):
                explicit = None
            got = self.by_name(os.path.basename(tok), ref, hints)
            return got, (explicit if not got or explicit else None)
        return self.by_name(tok, ref, hints), None

    def by_name(self, name, ref, hints):
        cand = [c for c in self.t.by_base.get(name, []) if '/history/' not in '/' + c] or self.t.by_base.get(name, [])
        if len(cand) <= 1:
            return set(cand)
        same = [c for c in cand if os.path.dirname(c) == os.path.dirname(ref)]
        if same:
            return set(same)
        named = [c for c in cand if os.path.dirname(c) in hints]
        if named:
            return set(named)
        return set(cand)

    def scan_text(self, ref, text):
        # the existence check reads code only: a Python docstring is prose (it may name a private brief or a
        # placeholder such as fw/cov/NAME.txt); for what is live it still counts (the safe side)
        code = re.sub(r'("""|\'\'\')(.|\n)*?\1', '', text) if ref.endswith('.py') else text
        code_toks = {m.group(0) for m in self.t.tok.finditer(substitute(code))}
        text = substitute(text)
        hints = {d for d in self.t.dirs if '/' in d and d in text} | ({os.path.dirname(ref)} if ref != 'Makefile' else set())
        got, miss = set(), set()
        for m in self.t.tok.finditer(text):
            r, x = self.resolve(m.group(0), ref, text, hints)
            got |= r
            # a token still holding shell syntax ($f, ${X:-...}) is a pattern, not a path
            if x and m.group(0) in code_toks and not re.search(r'[${}]', m.group(0)):
                miss.add(x)
        if ref.endswith('.py') or ref == '<make>':
            for m in re.finditer(r'^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))', text, re.M):
                mods = [m.group(1)] if m.group(1) else [s.split()[0] for s in m.group(2).split(',') if s.strip()]
                for mod in mods:
                    got |= self.by_name(mod.split('.')[0] + '.py', ref, hints)
        # a script started as "python3 -c '...import fcpu_rtl'" from a folder put on sys.path
        got.discard(ref)
        return got, miss

    def scan_file(self, f):
        if f not in self.edges:
            p = os.path.join(ROOT, f)
            try:
                # a large JSON file is stored data (packed tests, results), not a file that names others
                if os.path.getsize(p) > (MAX_DATA_JSON if f.endswith('.json') else MAX_READ):
                    raise OSError
                text = open(p, encoding='utf-8', errors='replace').read()
                c = COMMENT.get(os.path.splitext(f)[1])
                if c:
                    # whole-line comments and trailing ones after white space (a '#' inside a string stays)
                    text = re.sub(r'(^|\s)%s.*$' % re.escape(c), r'\1', text, flags=re.M)
            except OSError:
                self.edges[f], self.missing[f] = set(), set()
                return self.edges[f]
            self.edges[f], self.missing[f] = self.scan_text(f, text)
        return self.edges[f]


def PUBLIC_ENV():
    """make's environment for reading the tree: not the calling make's flags, make's texts in English ('# Not a
    target'), and no local.mk (a machine's own output places: the checks judge the public tree; also not the values
    the calling make exported from it)"""
    env = dict(os.environ, MAKEFLAGS='', MAKELEVEL='', LC_ALL='C', LOCAL_MK='/dev/null')
    for v in ('OUT_ROOT', 'VIVADO_TMP', 'S1_OUT', 'S5_OUT'):
        env.pop(v, None)
    return env


def make_db(sub=''):
    env = PUBLIC_ENV()   # called from make: not its flags
    out = subprocess.run(['make', '-pnq', '-R', '__livepaths_none__'], cwd=os.path.join(ROOT, sub), capture_output=True,
                         text=True, errors='replace', env=env).stdout
    rules, phony, notarget = {}, set(), False
    for line in out.splitlines():
        if line.startswith('# Not a target'):
            notarget = True
            continue
        if not line or line.startswith('#') or line.startswith('\t'):
            if not line:
                notarget = False
            continue
        m = re.match(r'^([^\s:=#][^:=]*?):(?!=)\s*(.*)$', line)
        if not m or notarget:
            continue
        if re.match(r'^(export\s+|override\s+|private\s+)*[^\s=:]+\s*(\?|\+|!|:{1,3})?=', m.group(2)):
            continue                                # a target-specific variable (TARGET: VAR = value): no prerequisites
        tgt, pre = m.group(1).strip(), m.group(2).replace('|', ' ').split()
        if tgt == '.PHONY':
            phony |= set(pre)
            continue
        for t in tgt.split():
            rules.setdefault(t, []).extend(pre)
    return rules, phony


def makefile_list():
    """the makefiles make reads (the top Makefile and the parts it includes: MAKEFILE_LIST), relative to the tree"""
    out = subprocess.run(['make', '-pnq', '-R', '__livepaths_none__'], cwd=ROOT, capture_output=True, text=True,
                         errors='replace', env=PUBLIC_ENV()).stdout
    m = re.search(r'^MAKEFILE_LIST :?= *(.*)$', out, re.M)
    return {os.path.relpath(os.path.join(ROOT, f), ROOT) for f in (m.group(1).split() if m else [])}


def roots_of(rules, exclude):
    return sorted(t for t in rules if '/' not in t and not t.startswith('.') and '%' not in t and t not in exclude
                  and not t.startswith('need/') and t != '__livepaths_none__')


def dry_run(roots):
    env = PUBLIC_ENV()
    r = subprocess.run(['make', '-n', '-B', '-k'] + roots, cwd=ROOT, capture_output=True, text=True, errors='replace',
                       env=env, timeout=600)
    return r.stdout + '\n' + r.stderr


def prereq_closure(rules, roots):
    pats = [(t, p) for t, p in rules.items() if '%' in t]
    seen, todo = set(), list(roots)
    while todo:
        t = todo.pop()
        if t in seen:
            continue
        seen.add(t)
        pre = list(rules.get(t, []))
        if not pre and t not in rules:
            for pt, pp in pats:
                rx = '^' + re.escape(pt).replace('%', '(.+)') + '$'
                m = re.match(rx, t)
                if m:
                    pre += [x.replace('%', m.group(1)) for x in pp]
                    break
        todo += pre
    return seen


def derive(exclude):
    tree = Tree()
    live = Live(tree)
    rules, phony = make_db()
    roots = roots_of(rules, set(exclude))
    names = prereq_closure(rules, roots)
    text = dry_run(roots) + '\n' + '\n'.join(names)
    mk, mk_miss = live.scan_text('<make>', text)
    # a usage message a recipe echoes names placeholders, not files
    _, mk_miss = live.scan_text('<make>', '\n'.join(l for l in text.splitlines() if 'usage:' not in l))
    mk |= {'Makefile'} | (makefile_list() & tree.files)
    seen, todo = set(), sorted(mk)
    live.parent = {f: '<make>' for f in mk}
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        if tree.is_reader(f):
            for g in sorted(live.scan_file(f) - seen):
                live.parent.setdefault(g, f)
                todo.append(g)
    needs = {p for m in NEED_CMD.finditer(text) for p in m.group(2).split()}
    return tree, live, seen, roots, mk_miss, needs


def public_tree():
    """True in a public tree: its map (docs/split-map.txt, the tree's own sides' rules) sends nothing private"""
    import splitmap
    try:
        return not any(r.side == 'private' for r in splitmap.load(splitmap.MAP))
    except Exception:
        return False


# in a public tree, the files that name paths outside it by design: the input tables (need.py's INPUTS, a tree's
# treedata.py: each input's default place), the split map and the text check's rest list (they name the other trees'
# paths) and the tools whose job is to tell private places from public ones. Their names of a missing path are inputs or
# the other trees', not missing files
NAMES_ELSEWHERE = {'model/tools/need.py', 'model/tools/splitmap.py', 'model/tools/pubscan.py', 'model/tools/livepaths.py',
                   'model/tools/headers.py', 'model/tools/treedata.py',
                   'docs/split-map.txt', 'docs/public-text-rest.txt'} | set(_more('NAMES_ELSEWHERE', ()))
# in a public tree: a tree's private sources, which its tools' private-direction commands read (their targets are the
# private repository's; docs/public-text-rest.txt lists the names as a decided rest)
PRIVATE_SOURCE = tuple(_more('PRIVATE_SOURCE', ()))
# in a public tree: a public file's name of a private input it guards itself (it says SKIP without it): (file, path) -> why
PUBLIC_KNOWN = {
    ('fw/periph/sfrmap.py', 'docs/upd78312/manual/registers.md'):
        'the private register summary; its part prints a need line without it and the rest runs',
    ('hdl/upd78312/tb/tb_adc.vhd', 'docs/system.md'):
        'WORKAROUND: two report strings of the A/D bench cite docs/system.md 9.1 (a document of the side clone) for the '
        'outside rules of busy; the rules are README 17 now, and the strings change with the bench\'s next code change',
}


# the Makefile's target prefixes that docs/checks.md names (a tree adds its own: LIVE_TARGET_PREFIXES)
TARGET_PREFIXES = '|'.join(('check', 'hdl', 'fw') + tuple(_more('TARGET_PREFIXES', ())))


def referrers(tree, live, target):
    out = []
    for f in sorted(tree.files):
        if tree.is_reader(f) and target in live.scan_file(f):
            out.append(f)
    return out


def checks_md_targets(rules):
    text = open(os.path.join(ROOT, 'docs', 'checks.md'), encoding='utf-8').read()
    text = re.split(r'^## Retired.*$', text, flags=re.M)[0]
    bad = []
    for m in re.finditer(r'`(make )?((?:' + TARGET_PREFIXES + r')-[a-z0-9/-]+)', text):
        name = m.group(2)
        if '/' in name:
            stem, alts = re.match(r'^(.*?)(\w+(?:/\w+)+)$', name).groups()
            first = re.match(r'^(.*?)(\d*)$', alts.split('/')[0])
            names = [stem + alts.split('/')[0]] + [stem + first.group(1) + a if a.isdigit() else stem + a
                                                   for a in alts.split('/')[1:]]
        else:
            names = [name]
        known = set(rules) | {os.path.basename(t) for t in rules}     # a sub-make's ../../build/... targets
        bad += [n for n in names if n not in known and not n.endswith('-')]
    return sorted(set(bad))


# ---- the need lines of the public targets (make check-need-lines) -------------------------------------------------
# a path outside the public tree: the reader's own dumps and captures, a tree's private sources, the big-data disk,
# the chip data in the main checkout's build/itest (docs/checks.md "Inputs outside the public tree"). A submodule's
# files are no such input: a public tree gets them from git (the need line N_NEO only says when one is not checked out)
PRIV_RX = re.compile(r'(?<![\w.-])(?:(?:assets|roms|captures|ext-storage)(?:/[\w.*{}$()+-]*)*'
                     + ('|' + _more('PRIVATE_RX', '') if _more('PRIVATE_RX', '') else '') + r')'
                     r'|(?:/[\w./-]*?/|(?<![\w./-]))build/itest(?:/[\w.*-]*)*')
# a line that guards its input: a tool's need(...) call, the Makefile's need.py line
GUARD_RX = re.compile(r'\bneed\(|model/tools/need\.py\b|\bNEED_')
# need.py's call: the target and its paths, up to the end of the shell command (`;`, `&&`, `||`, `|`, `)`)
NEED_CMD = re.compile(r'(?:^|\s)python3 model/tools/need\.py (\S+)((?: [^\s;&|)]+)*)')


# a path a program the recipe runs names in its code that the target's own path through that program never reads
# (a module's constant for another subcommand): (target, path, program) -> why. Remove an entry when the program
# changes; a new one is a review, not a habit.
NOT_READ = {
    ('check-periph-parts', 'build/itest', 'a recipe line'):
        'the recipe makes the CPU machine\'s cache folder (m2.monitor_state keeps its pickles there); nothing is read from it',
}
NOT_READ.update(_more('NOT_READ', {}))
# the targets whose rule another session owns at this moment (the need line it lacks, for the merge): listed, not
# failed. Empty this table when the rule has its need line.
ELSEWHERE = {}


def public_targets(rules):
    """The targets docs/checks.md names outside its "Retired" section (as checks_md_targets reads them; a name with
    a trailing `*`, `check-cycle-*`, stands for every target it matches), in the order of the page"""
    text = open(os.path.join(ROOT, 'docs', 'checks.md'), encoding='utf-8').read()
    text = re.split(r'^## Retired.*$', text, flags=re.M)[0]
    out = []
    for m in re.finditer(r'`(make )?((?:' + TARGET_PREFIXES + r')-[a-z0-9/-]+\*?)', text):
        name = m.group(2)
        if name.endswith('*'):
            names = sorted(t for t in rules if t.startswith(name[:-1]) and '/' not in t)
        elif '/' in name:
            stem, alts = re.match(r'^(.*?)(\w+(?:/\w+)+)$', name).groups()
            first = re.match(r'^(.*?)(\d*)$', alts.split('/')[0])
            names = [stem + alts.split('/')[0]] + [stem + first.group(1) + a if a.isdigit() else stem + a
                                                   for a in alts.split('/')[1:]]
        else:
            names = [name]
        out += [n for n in names if n in rules and n not in out and not n.endswith('-')]
    return out


def private_tokens(text):
    """the paths outside the public tree a text names, on lines that do not guard them"""
    out = set()
    for ln in text.splitlines():
        if GUARD_RX.search(ln):
            continue
        for m in PRIV_RX.finditer(ln):
            t = m.group(0).rstrip('.,;:)}\'"')
            if t.rstrip('/') in ('roms', 'assets', 'captures', 'ext-storage'):
                continue                                   # the folder's bare name (a wt-setup link, a help text)
            out.add(t)
    return out


def covered(tok, needs):
    """a path is covered by a need path when one is the other or holds it (a folder); a token with a variable or a
    glob in it is compared up to that point"""
    lit = re.split(r'[$*{(]', tok, maxsplit=1)[0].rstrip('/')
    for n in needs:
        n = n.rstrip('/')
        if lit == n or lit.startswith(n + '/') or (n.startswith(lit + '/') and lit.count('/') >= 1):
            return True
    return False


_CODE_TOKS = {}
_READS = {}
GLOB_PRIVATE = set()          # need_lines() fills it with the private files
# the tools that name private places by design and the lists they read (the need mechanism's table of where each input
# comes from, the split map and its reader, the text scanner and its rest list, this tool; the CPU repository's
# captures.py, which every need line runs and which fills its own capture sets from its archive): not followed
NEED_TOOLS = {'model/tools/need.py', 'model/tools/splitmap.py', 'model/tools/pubscan.py', 'model/tools/livepaths.py',
              'model/tools/treedata.py', 'docs/split-map.txt', 'docs/public-text-rest.txt',
              'vhdl78312/model/tools/captures.py'}
CODE_EXT = ('.py', '.sh', '.tcl')


def reads(tree, f, text=None):
    """the tracked files a reader names by a path (from the tree's root or its own folder), the scripts it names by a
    bare name in its own folder or one it names, the Python modules it imports (the same rule)"""
    if text is None and f in _READS:
        return _READS[f]
    code = substitute(code_text(f) if text is None else text)
    here = '' if f == '<make>' else os.path.dirname(f)
    hints = {d for d in tree.dirs if '/' in d and d in code} | ({here} if here else set())

    def by_name(name, unique_ok):
        cand = [c for c in tree.by_base.get(name, []) if '/history/' not in '/' + c]
        if unique_ok and len(cand) == 1:
            return set(cand)
        return {c for c in cand if os.path.dirname(c) in hints}
    got = set()
    for m in tree.tok.finditer(code):
        tok = re.sub(r'^(\./)+', '', re.sub(r'^.*\$[\w{}()]*/', '', m.group(0).strip('()"\'{}')))
        if tok.startswith(ROOT + '/'):
            tok = tok[len(ROOT) + 1:]
        if '/' in tok:
            for base in tree.bases(here):
                p = os.path.normpath(os.path.join(base, tok))
                if p in tree.files:
                    got.add(p)
                    break
                if '*' in p:
                    # a glob reads what is there: the public files it matches (a private one is no requirement)
                    rx = re.compile('^' + re.escape(p).replace(r'\*', '[^/]*') + '$')
                    hit = {x for x in tree.files if rx.match(x)}
                    if hit:
                        got |= hit - GLOB_PRIVATE
                        break
        elif tok.endswith(CODE_EXT):
            got |= by_name(tok, f == '<make>')
    if f.endswith('.py') or f == '<make>':
        for m in re.finditer(r'^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))', code, re.M):
            mods = [m.group(1)] if m.group(1) else [x.split()[0] for x in m.group(2).split(',') if x.strip()]
            for mod in mods:
                got |= by_name(mod.split('.')[0] + '.py', False)   # `import serial` is pyserial
    got.discard(f)
    if text is None:
        _READS[f] = got
    return got


# a tool names an input by its key (need.path('pcm_a'), need.py --path pcm_a): the key's place counts as named
KEY_RX = re.compile(r"""\bpath\(\s*['"](\w+)['"]\s*(?:,\s*['"]([\w./*-]+)['"])?|need\.py --path (\w+)(?: ([\w./*-]+))?""")


def code_tokens(f):
    """the private paths a live file's code names, also by an input's key (cached)"""
    if f not in _CODE_TOKS:
        sys.path.insert(0, os.path.join(ROOT, 'model', 'tools'))
        import need
        text = code_text(f)
        toks = private_tokens(text)
        for ln in text.splitlines():
            if re.search(r'\bneed\(', ln):                     # a guard: need([need.path(...)])
                continue
            for m in KEY_RX.finditer(ln):
                key, sub = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
                if key in need.INPUTS:
                    toks.add(need.path(key, *([sub] if sub else [])))
        _CODE_TOKS[f] = toks
    return _CODE_TOKS[f]


def code_text(f):
    """a live file's code: comments out (as scan_file), a Python file's docstrings out"""
    p = os.path.join(ROOT, f)
    try:
        if os.path.getsize(p) > MAX_READ:
            return ''
        text = open(p, encoding='utf-8', errors='replace').read()
    except OSError:
        return ''
    c = COMMENT.get(os.path.splitext(f)[1])
    if c:
        text = re.sub(r'(^|\s)%s.*$' % re.escape(c), r'\1', text, flags=re.M)
    if f.endswith('.py'):
        text = re.sub(r'("""|\'\'\')(.|\n)*?\1', '', text)
    return text


def need_lines(targets=None, make_args=(), deep=False):
    """For each public target: what its recipes and prerequisites name outside the public tree, and whether a need line
    of its tree covers it; deep: also the paths in the code of the programs the recipes run and of what those read or
    import (a static over-approximation: a module's default that the target's path never reads counts too; a list for
    the work, not the check). -> (rows, fails, later); a row = (target, needs, uncovered, sources)"""
    import splitmap
    rules, _ = make_db()
    tree = Tree()
    live = Live(tree)
    smap = splitmap.place(splitmap.load(splitmap.MAP), sorted(tree.files))[0]
    private_files = {p for p, r in smap.items() if r.side == 'private' and p not in ('Makefile', 'README.md', '.gitmodules')}
    GLOB_PRIVATE.update(private_files)
    public = targets or public_targets(rules)
    env = PUBLIC_ENV()
    rows, fails, later = [], [], {}
    # every NEED_ target takes need/<target> as its FIRST prerequisite (else make builds before it skips)
    for t, pre in sorted(rules.items()):
        if 'need/' + t in pre and pre[0] != 'need/' + t:
            fails.append(f'{t}: need/{t} is not its first prerequisite')
    for t in public:
        r = subprocess.run(['make', '-n', '-B', '-k', t] + list(make_args), cwd=ROOT, capture_output=True, text=True,
                           errors='replace', env=env, timeout=600)
        out = r.stdout + '\n' + r.stderr
        for top in {ROOT, os.path.realpath(ROOT)}:    # the tree's own place (make's CURDIR is the resolved one)
            out = out.replace(top + '/', '')
        needs, need_of = [], {}
        for m in NEED_CMD.finditer(out):
            for p in m.group(2).split():
                needs.append(p)
                need_of.setdefault(p, m.group(1))
        src = {}
        # (1) the recipe lines of the target's whole tree (make -n -B), need.py's own lines out
        for tok in private_tokens('\n'.join(l for l in out.splitlines() if 'model/tools/need.py' not in l
                                            and not l.startswith(('make[', 'make:')))):
            src.setdefault(tok, 'a recipe line')
        # (2) the prerequisites of the target's tree that are private files (no rule makes them, the map sends
        # them private or they lie outside the public tree)
        for p in prereq_closure(rules, [t]):
            if p in rules or p.startswith('need/'):
                continue
            rel = os.path.relpath(p, ROOT) if os.path.isabs(p) else p
            if rel in private_files or private_tokens(p):
                src.setdefault(rel if rel in private_files else p, 'a prerequisite')
            elif rel.endswith(('.c', '.cpp', '.h')) and rel in tree.files:
                # a program built from a source that names a private path reads it by default (the emulator's PCM
                # images: its source stays as it is)
                for tok in code_tokens(rel):
                    src.setdefault(tok, 'the default of ' + rel)
        # (3) deep: the files the target's recipes run or read, the files those name by path and the modules they
        # import (narrower than the live set: a bare name several files share counts only in the reader's own folder
        # or one the reader names): private paths in their code
        # the programs the recipes run themselves (not what they import; that is --deep): paths in their code
        top = reads(tree, '<make>', out)
        for f in sorted(top):
            if f.endswith(CODE_EXT) and f not in NEED_TOOLS and f not in private_files:
                for tok in code_tokens(f):
                    src.setdefault(tok, f)
        seen, todo = set(), sorted(top) if deep else []
        parent = {g: None for g in todo}

        def chain(g):
            c = []
            while g and len(c) < 8:
                c.append(g)
                g = parent.get(g)
            return ' <- '.join(c)
        while todo:
            f = todo.pop()
            if f in seen:
                continue
            seen.add(f)
            if f in private_files:
                # a private program a public tool imports or runs: the later piece for the imports of private code
                # (not followed; listed, not failed); a private data file: a need line
                if f in VENDOR:
                    continue                    # a third-party program the reader supplies (check-public-imports)
                if f.endswith(CODE_EXT + ('.c', '.cpp', '.h')):
                    later.setdefault((t, f), chain(parent.get(f)))
                else:
                    src.setdefault(f, 'read by ' + (chain(parent.get(f)) or 'a recipe'))
                continue
            if tree.is_reader(f) and f not in NEED_TOOLS:
                for tok in code_tokens(f):
                    src.setdefault(tok, chain(f))
                for g in sorted(reads(tree, f) - seen):
                    parent.setdefault(g, f)
                    todo.append(g)
        unc = {k: v for k, v in src.items() if not covered(k, needs) and (t, k, v) not in NOT_READ}
        rows.append((t, needs, unc, src))
        if unc and t in ELSEWHERE:
            later.setdefault((t, '(its need line)'), ELSEWHERE[t])
            continue
        for k, v in sorted(unc.items()):
            fails.append(f'{t}: {k} ({v}) is in no need line of its tree')
    return rows, fails, later



# ---- the imports of the public files (make check-public-imports) ---------------------------------------------------
# A public tree must import nothing it does not hold: a public file (map side cpu, clone, both) imports or runs no
# private program, and a file of the CPU repository none of the side clone's. "Imports or runs": a Python import (also one
# inside a function), resolved to a tracked module (the file's own folder, a folder the file names, else the one
# tracked module of that name); a path to a tracked program (.py, .sh, .tcl) in the code (comments and docstrings
# out). In a tree without the private files (the split's dry trees) an import that resolves to no file of the tree,
# no module of the standard library and none of THIRD_PARTY_PY fails too: the module is missing from that tree.
THIRD_PARTY_PY = {'numpy', 'scipy', 'matplotlib', 'serial', 'PIL', 'mido', 'rtmidi', 'usb', 'spidev', 'smbus',
                  'RPi', 'gpiozero', 'gpiod', 'lgpio', 'cocotb', 'vunit', 'pytest', 'yaml', 'PySimpleGUI', 'sounddevice', 'soundfile'}
# programs a CPU file runs that are built from another side's sources: listed (NOTE), not failed; their make targets
# are that side's, the file stays a CPU tool whose emulator mode needs that binary (a tree's LIVE_PRODUCTS)
PRODUCTS = dict(_more('PRODUCTS', {}))
# a third-party program a public tool names by its own name and the reader supplies (not ours, not in the trees):
# listed (NOTE), not failed
VENDOR = {'model/tools/eprom-emu.py': 'the EPROM emulator\'s loader as its vendor ships it (benchhost.py copies it '
          'to the bench host when it is there)'}
# a public file another piece owns whose import of a private program waits for its owner: listed (LATER), not
# failed. Empty this table when the file is changed; a new entry is a review, not a habit.
IMPORTS_ELSEWHERE = dict(_more('IMPORTS_ELSEWHERE', {}))


def py_imports(text):
    """[(line, top-level module)] of a Python text (ast; a file that does not parse: the regular expression)"""
    import ast
    out = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        for no, ln in enumerate(text.split('\n'), 1):
            m = re.match(r'^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))', ln)
            if m:
                mods = [m.group(1)] if m.group(1) else [x.split()[0] for x in m.group(2).split(',') if x.strip()]
                out += [(no, x.split('.')[0]) for x in mods]
        return out
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out += [(n.lineno, a.name.split('.')[0]) for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            out.append((n.lineno, n.module.split('.')[0]))
    return out


def resolve_module(tree, f, mod, code):
    """the tracked file a module name of f resolves to, or None"""
    cand = [c for c in tree.by_base.get(mod + '.py', []) + tree.by_base.get('__init__.py', [])
            if (c.endswith('/' + mod + '.py') or c == mod + '.py' or c.endswith('/' + mod + '/__init__.py'))
            and '/history/' not in '/' + c]
    if not cand:
        return None
    here = os.path.dirname(f)
    for c in cand:
        if os.path.dirname(c) == here or os.path.dirname(c) == os.path.join(here, mod):
            return c
    named = [c for c in cand if (os.path.dirname(c) in code or '/'.join(os.path.dirname(c).split('/')[-2:]) in code
                                 or "'" + "', '".join(os.path.dirname(c).split('/')) + "'" in code)]
    if len(named) == 1:
        return named[0]
    return cand[0] if len(cand) == 1 else (named or cand)[0]


def public_imports(sides=None, files=None, texts=None):
    """-> (fails, notes, n_files): the public files' imports of private programs, the CPU files' of the side clone's.
    sides: {path: side} (default: the map); texts: {path: text} in place of a file's own (the self-test's plants)"""
    import splitmap
    tree = Tree()
    texts = texts or {}
    if sides is None:
        got = splitmap.place(splitmap.load(splitmap.MAP), sorted(tree.files))[0]
        sides = {p: r.side for p, r in got.items()}
    stripped = not any(s == 'private' for s in sides.values())
    std = set(getattr(sys, 'stdlib_module_names', ())) | set(sys.builtin_module_names)
    fails, notes, later, n = [], [], [], 0
    for f in sorted(files or tree.files):
        side = sides.get(f)
        if side not in ('cpu', 'clone', 'both') or not f.endswith(CODE_EXT) or f in NEED_TOOLS:
            continue
        n += 1
        if f in texts:
            raw = texts[f]
            code = re.sub(r'(^|\s)#.*$', r'\1', raw, flags=re.M)
            named = reads(tree, f, code)
        else:
            raw = open(os.path.join(ROOT, f), encoding='utf-8', errors='replace').read()
            code = code_text(f)
            named = reads(tree, f)

        def judge(g, how):
            gs = sides.get(g)
            if g in VENDOR:
                notes.append(f'{f} ({side}) names {os.path.basename(g)}: {VENDOR[g]}')
            elif f in IMPORTS_ELSEWHERE and gs == 'private':
                later.append(f'{f} ({side}) {how} the private {g}: {IMPORTS_ELSEWHERE[f]}')
            elif gs == 'private':
                fails.append(f'{f} ({side}) {how} the private {g}')
            elif side == 'cpu' and gs == 'clone':
                fails.append(f'{f} (cpu) {how} {g} of the side clone')
        if f.endswith('.py'):
            for no, mod in py_imports(raw):
                g = resolve_module(tree, f, mod, code)
                if g:
                    judge(g, f'imports {mod} (line {no}):')
                elif stripped and mod not in std and mod not in THIRD_PARTY_PY and mod != '__future__':
                    (later if f in IMPORTS_ELSEWHERE else fails).append(
                        f'{f} ({side}) imports {mod} (line {no}), which is in no file of this tree, not in the '
                        'standard library and not in THIRD_PARTY_PY' + (f': {IMPORTS_ELSEWHERE[f]}' if f in IMPORTS_ELSEWHERE else ''))
        for g in sorted(named):
            if g.endswith(CODE_EXT) and g != f:
                judge(g, 'runs or names')
        if side == 'cpu':
            for prod, src in PRODUCTS.items():
                if prod in substitute(code):
                    notes.append(f'{f} (cpu) runs {prod}, built from {src} of the side clone: its targets are that '
                                 'side\'s')
    return sorted(set(fails)), sorted(set(notes)) + sorted(set(later)), n


def imports_selftest():
    """plants: a cpu file that imports a private module, one that imports a module of the side clone, one that runs a
    private script; each must be found. The clean forms (a cpu module, the standard library) must not."""
    # in a superproject the CPU tree's files lie in its submodule's folder: the plants name them there
    sub = Tree().sub
    pre = sub + '/' if sub else ''
    pub = pre + 'model/tools/cpubus.py'
    # modules both public trees hold, given other sides here: the test runs the same in the dry trees
    sides = {pub: 'cpu', pre + 'model/tools/benchhost.py': 'private', pre + 'model/tools/need.py': 'clone',
             pre + 'model/tools/scope.py': 'cpu'}
    cases = [('import os\nimport benchhost\n', f'the private {pre}model/tools/benchhost.py'),
             ('def f():\n    from need import need\n', f"{pre}model/tools/need.py of the side clone"),
             ("import subprocess\nsubprocess.run(['python3', 'model/tools/benchhost.py', 'host'])\n",
              f'runs or names the private {pre}model/tools/benchhost.py')]
    fails = []
    for text, want in cases:
        got, _, _ = public_imports(sides, [pub], {pub: text})
        if not any(want in x for x in got):
            fails.append(f'the plant {text!r} is not found ({want}): {got}')
    got, _, _ = public_imports(sides, [pub], {pub: 'import os, sys\nfrom scope import Scope\n'})
    if got:
        fails.append(f'a clean file fails: {got}')
    for x in fails:
        print('imports selftest FAIL: ' + x)
    print(f'imports selftest: {"FAIL" if fails else "PASS"} ({len(cases)} plants, 1 clean file)')
    return 1 if fails else 0


def main():
    a = sys.argv[1:]
    if a and a[0] == 'needs':
        make_args = [x for x in a[1:] if '=' in x]
        targets = [x for x in a[1:] if '=' not in x and not x.startswith('--')]
        rows, fails, later = need_lines(targets or None, make_args, deep='--deep' in a)
        if '--table' in a:
            for t, needs, unc, src in rows:
                state = 'UNCOVERED' if unc else ('need' if needs else 'runs')
                print(f'{t}\t{state}\tneeds: {" ".join(sorted(set(needs))) or "-"}')
        for (t, f), c in sorted(later.items()):
            if f == '(its need line)':
                print(f'LATER {t}: {c}')
            else:
                print(f'LATER {t}: imports or runs the private program {f} ({c}): the piece for the imports of private code')
        for x in fails:
            print('FAIL ' + x)
        print(f'check-need-lines: {len(rows)} public targets, {sum(1 for r in rows if r[1])} with a need line, '
              f'{len(fails)} fault(s)')
        if not rows:
            print('check-need-lines: FAIL: no public target found in docs/checks.md')
            return 1
        return 1 if fails else 0
    if a and a[0] == 'imports':
        if '--selftest' in a:
            return imports_selftest()
        fails, notes, n = public_imports()
        for x in notes:
            print(('LATER ' if 'piece' in x and x.split(' ')[0] in IMPORTS_ELSEWHERE else 'NOTE ') + x)
        for x in fails:
            print('FAIL ' + x)
        print(f'check-public-imports: {n} public programs, {len(fails)} fault(s)')
        if not n:
            print('check-public-imports: FAIL: no public program found')
            return 1
        return 1 if fails else 0
    if not a or a[0] not in ('check', 'dead', 'live'):
        print(__doc__)
        return 2
    cmd, a = a[0], a[1:]
    exclude, why, dirs = [], False, []
    while a:
        x = a.pop(0)
        if x == '--exclude':
            while a and not a[0].startswith('--'):
                exclude.append(a.pop(0))
        elif x == '--why':
            why = True
        else:
            dirs.append(x.rstrip('/'))
    tree, live, seen, roots, mk_miss, needs = derive(exclude)
    pub = public_tree()
    if cmd == 'live':
        for f in sorted(seen):
            if not dirs or any(f.startswith(d + '/') for d in dirs):
                chain, g = [], f
                while g in live.parent and g != '<make>' and len(chain) < 12:
                    g = live.parent[g]
                    chain.append(g)
                print(f + ('\t<- ' + ' <- '.join(chain) if why else ''))
        return 0
    if cmd == 'dead':
        for d in dirs:
            for f in sorted(x for x in tree.files if x.startswith(d + '/') and x not in seen):
                size = os.path.getsize(os.path.join(ROOT, f))
                line = f'{f}\t{size}'
                if why:
                    line += '\tnamed by: ' + (', '.join(referrers(tree, live, f)) or 'nothing')
                print(line)
        return 0
    fails = []
    for m in sorted(mk_miss):
        if pub and covered(m, needs):
            print(f'INPUT the Makefile names {m}: an input of a need line, not in this tree')
            continue
        fails.append(f'the Makefile names {m}, which does not exist')
    me = os.path.relpath(os.path.abspath(__file__), ROOT)
    data = os.path.join(os.path.dirname(me), 'treedata.py')  # and a tree's entries for that table (cpuroot.tree_data)
    for f in sorted(seen - {me, data}):                 # this tool's own KNOWN table names the missing paths
        for m in sorted(live.missing.get(f, ())):
            if (f, m) in KNOWN:
                print(f'KNOWN {f} names {m}, which does not exist: {KNOWN[f, m]}')
            elif pub and (f in NAMES_ELSEWHERE or (f, m) in PUBLIC_KNOWN or covered(m, needs)
                          or m.startswith(PRIVATE_SOURCE)):
                print(f'INPUT {f} names {m}: ' + (PUBLIC_KNOWN.get((f, m)) or ('an input of a need line, not in this tree'
                      if covered(m, needs) else 'the private firmware source (a private-direction command\'s input)'
                      if m.startswith(PRIVATE_SOURCE) else 'it names paths outside this tree by design')))
            else:
                fails.append(f'{f} names {m}, which does not exist')
    rules, _ = make_db()
    for sub in _more('SUB_MAKES', ()):              # a folder's own targets (make -C DIR ...; a tree's LIVE_SUB_MAKES)
        if os.path.isdir(os.path.join(ROOT, sub)):
            rules.update(make_db(sub)[0])
    for n in checks_md_targets(rules):
        fails.append(f'docs/checks.md names the target {n}, which the Makefile does not have')
    for x in fails:
        print('FAIL ' + x)
    print(f'check-live-paths: {len(roots)} targets, {len(seen)} live files, {len(fails)} missing')
    if not seen or not roots:
        print('check-live-paths: FAIL: nothing live (the derivation found no target or no file)')
        return 1
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
