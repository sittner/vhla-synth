#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""One way for a check to say "a private input is missing" (docs/checks.md "Inputs outside the public tree").

A check that needs something the public tree does not hold (the stored captures in assets/ or captures/, the chip's
function-test data in build/itest, a superproject's own inputs) tests for it before it starts and, when it is missing, ends with
one line

    SKIP <target>: needs <what> (<where it comes from>)

and the exit status SKIP (77). make turns a recipe's 77 into its own "Error 77" (make's exit status is 2); the
level-2 aggregate (model/tools/level2.py) reports such a target as "not run", never as a pass or a fail.

As a command (the Makefile's need/<target> prerequisite):  need.py TARGET PATH...
As a module:  from need import need; need([need.path('captures', SET)])   (target: $NEED_TARGET, which the
Makefile exports as the recipe's target, else the tool's own name)

The places of the inputs (INPUTS below; docs/checks.md "Inputs outside the public tree" lists them): a tool names an
input by its key, never by its path:  need.path('captures', '2026-11-28/periph') -> 'assets/captures/2026-11-28/periph'
(relative to the tree's root).  A shell script: need.py --path KEY [SUB].

Every input has a class (klass(path); CLASSES below): own (made by this repository from its sources: never a need
line's input, make builds it), chip (a measurement of a real uPD78312: the stored captures and results), rom (a real
chip's mask ROM image or another ROM image: never an input of the CPU repository's targets), clone (a file of a
superproject or of a private tree). With $NEED_REPORT set, need() appends one line per missing input to that file:
TARGET <tab> CLASS <tab> PATH (the CPU repository's stand-alone test reads it).
"""
import os
import re
import sys

SKIP = 77
ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))

# where each kind of input comes from: the first prefix (relative to the tree) that matches; specific before general
WHERE = [
    ('assets', 'the stored bench captures', 'assets/, not in git; a worktree: make wt-setup links it'),
    ('captures', 'the stored captures', 'captures/, not in git'),
    ('build/itest', 'the chip\'s function-test data', 'build/itest, git-ignored: the results of the runs on the chip (fw/itest/README.md)'),
]

# the input classes (docstring): the first prefix (relative to the tree) that matches gives the class; a path no row
# matches is of class clone (a file this tree does not hold)
CLASSES = ('own', 'chip', 'rom', 'clone')
CLASS = [
    ('assets', 'chip'),
    ('captures', 'chip'),
    ('build/itest', 'chip'),
    ('roms', 'rom'),
]


# the places of the inputs outside the public tree, by key (relative to the tree's root); documented once, in
# docs/checks.md "Inputs outside the public tree"
INPUTS = {
    'assets': 'assets',                                      # the stored bench captures (a capture set's folder below)
    'captures': 'assets/captures',                           # the capture sets DATE/NAME (docs/upd78312/marks.md)
}

# a tree's own inputs beside these (model/tools/cpuroot.py tree_data: NEED_WHERE in front, the specific first; NEED_INPUTS)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cpuroot  # noqa: E402
_more = cpuroot.tree_data()
if _more:
    WHERE[:0] = getattr(_more, 'NEED_WHERE', [])
    CLASS[:0] = getattr(_more, 'NEED_CLASS', [])
    INPUTS.update(getattr(_more, 'NEED_INPUTS', {}))


def path(key, *sub):
    """the place of an input by its key (INPUTS), relative to the tree's root, with sub-paths joined"""
    return os.path.join(INPUTS[key], *sub)


def _rel(path):
    """a path relative to the tree's root (one outside the tree: from its build/itest on, the chip data's folder)"""
    p = os.path.abspath(path)
    rel = os.path.relpath(p, ROOT)
    if rel.startswith('..'):                       # outside the tree: the main checkout's build/itest (triage chip:)
        i = p.find('/build/itest')
        rel = p[i + 1:] if i >= 0 else rel
    return rel


def klass(path):
    """the input class of a path (CLASSES): own, chip, rom or clone"""
    rel = _rel(path)
    for pre, c in CLASS:
        if rel.startswith(pre):
            return c
    return 'clone'


def describe(path):
    """(what, where) for a path"""
    rel = _rel(path)
    for pre, what, where in WHERE:
        if rel.startswith(pre):
            if not os.path.exists(os.path.join(ROOT, 'mk', 'private.mk')):     # a public tree: no wt-setup there
                where = re.sub(r'(; | \()a worktree: [^)]*\)?$', '', where)
            return what, where
    return 'a file outside the public tree', 'not in git'


def missing(paths):
    return [p for p in paths if not os.path.exists(p)]


def line(target, paths):
    """the SKIP line for the missing paths (one line; paths of one kind are grouped)"""
    groups = {}
    for p in paths:
        groups.setdefault(describe(p), []).append(p)
    parts = [f'{what} {", ".join(ps)} ({where})' for (what, where), ps in groups.items()]
    return f'SKIP {target}: needs ' + '; '.join(parts)


def need(paths, target=None):
    """end the program with the SKIP line and status 77 if any of paths is missing"""
    gone = missing(paths)
    if gone:
        target = target or os.environ.get('NEED_TARGET') or os.path.basename(sys.argv[0])
        rep = os.environ.get('NEED_REPORT')
        if rep:
            with open(rep, 'a') as f:
                f.write(''.join(f'{target}\t{klass(p)}\t{p}\n' for p in gone))
        sys.stdout.flush()
        print(line(target, gone), flush=True)
        sys.exit(SKIP)


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ('-h', '--help'):
        sys.exit(__doc__)
    if sys.argv[1] == '--path':
        print(path(*sys.argv[2:]))
        return
    if len(sys.argv) < 3:
        sys.exit(f'need.py: no inputs named for {sys.argv[1]} (the Makefile\'s NEED_{sys.argv[1]} is empty or misspelt)')
    need(sys.argv[2:], sys.argv[1])


if __name__ == '__main__':
    main()
