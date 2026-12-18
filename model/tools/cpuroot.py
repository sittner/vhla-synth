#!/usr/bin/env python3
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the CPU side's files are and where the work tree is: one answer for every program, in each of the three
layouts (the CPU repository alone; a superproject, a repository that holds the CPU repository as its submodule in
the folder SUB; a tree that holds both sides' files in one).

    CPU    the CPU tree's root: its sources (hdl/upd78312, fw/itest, fw/periph, fw/remon, model/emu's CPU, ...)
           = $CPU_ROOT (the Makefile exports it), else SUB under this tree's root when the CPU tree is there (a
           superproject), else this tree's root
    WORK   the work tree's root: build/, the inputs (docs/checks.md), the chip's function-test data
           = $CPU_WORK (the Makefile exports it: the folder make runs in), else the tree that holds this one as its
           submodule SUB (a CPU program in a superproject), else this tree's root

    from cpuroot import CPU, WORK, cpu, work
    cpu('hdl', 'upd78312', 'rtl')       a path in the CPU tree
    work('build', 'remon', 'remon.bin') a path in the work tree
    irom()                              the internal mask ROM image the benches load from reset (below)
    sys_emu()                           the system emulator binary (below)
    tree_data()                         this tree's own entries for the shared check helpers, or None
    cpuroot.py cpu | work | irom | emu  prints the root, the ROM image or the emulator (for shell scripts)

A superproject's program names a CPU file through cpu(); a CPU program names its build products and inputs through
work() and its own sources by its own place. Nothing else is read: no git, no configuration.

The internal mask ROM: every bench, gate and emulator run that starts the chip from reset with /EA high loads one
image into 0000H - 1FFFH: $CPU_IROM (the Makefile exports it from its variable IROM), by default the test ROM
build/irom-test/irom.bin, assembled from fw/irom-test/irom.asm (fw/irom-test/README.md: the vectors' hand-over to the
external memory, nothing else).

The system emulator: a program that runs the emulator's CPU (model/emu/cpu78k3*) with a memory map around it, given as
$SYS_EMU (a superproject's Makefile exports it; options as the monitor's host tool uses them: --irom IMAGE --eprom
IMAGE --seconds S, MIDI in and out on its serial port). This repository holds the CPU, not such a program: the tools
that run the monitor in an emulator (fw/remon/remon.py --emu, fw/itest, fw/periph) need one and say so.
"""
import os
import sys

# the submodule's folder in a superproject (its top Makefile sets CPU to the same name)
SUB = 'vhdl78312'
ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))


def _is_cpu_tree(d):
    return os.path.isfile(os.path.join(d, 'mk', 'cpu.mk'))


def _cpu_root():
    env = os.environ.get('CPU_ROOT')
    if env:
        return os.path.normpath(env)
    sub = os.path.join(ROOT, SUB)
    return sub if _is_cpu_tree(sub) else ROOT


def _held_as_submodule(d):
    """the tree that holds d as its submodule SUB (its .gitmodules names the path), or None"""
    up = os.path.dirname(d)
    if os.path.basename(d) != SUB:
        return None
    try:
        text = open(os.path.join(up, '.gitmodules'), encoding='utf-8').read()
    except OSError:
        return None
    paths = [ln.split('=', 1)[1].strip() for ln in text.split('\n') if ln.strip().startswith('path') and '=' in ln]
    return up if SUB in paths else None


def _work_root():
    env = os.environ.get('CPU_WORK')
    if env:
        return os.path.normpath(env)
    return _held_as_submodule(ROOT) or ROOT


CPU = _cpu_root()
WORK = _work_root()


def cpu(*p):
    """a path in the CPU tree"""
    return os.path.join(CPU, *p)


def work(*p):
    """a path in the work tree (build/, the inputs)"""
    return os.path.join(WORK, *p)


def name(path):
    """the name a file has in its own tree, the same in every layout: a file of the CPU tree relative to the CPU tree's
    root, any other relative to this tree's root (a hash over names and contents, such as the stage-5 build's identity,
    then does not depend on where the CPU tree lies)"""
    p = os.path.abspath(path)
    if CPU != ROOT and (p + os.sep).startswith(os.path.join(CPU, '')):
        return os.path.relpath(p, CPU)
    return os.path.relpath(p, ROOT)


def tree_data():
    """this tree's own entries for the shared check helpers (need.py's inputs, livepaths.py's exceptions, headers.py's
    tables, pubscan.py's image names): the module model/tools/treedata.py beside this file, loaded by its path, in a
    tree that has one (the CPU repository has none: the helpers' own tables are its whole set), else None"""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'treedata.py')
    if not os.path.isfile(p):
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location('treedata', p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def irom():
    """the internal mask ROM image ($CPU_IROM, else the test ROM); ends the program with a message when it is not there"""
    p = os.environ.get('CPU_IROM') or work('build', 'irom-test', 'irom.bin')
    if not os.path.isfile(p):
        sys.exit(f'the internal ROM image {p} is not there (make build/irom-test/irom.bin; model/tools/cpuroot.py)')
    return p


def sys_emu():
    """the system emulator's binary ($SYS_EMU); ends the program with a message when it is not set or not there"""
    p = os.environ.get('SYS_EMU')
    if not p or not os.path.isfile(p):
        sys.exit('the emulator mode needs a system emulator around the emulator\'s CPU: set SYS_EMU to its binary'
                 + (f' ({p} is not there)' if p else '') + ' (model/tools/cpuroot.py)')
    return p


if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] not in ('cpu', 'work', 'irom', 'emu'):
        sys.exit(__doc__)
    print(CPU if sys.argv[1] == 'cpu' else WORK if sys.argv[1] == 'work' else irom() if sys.argv[1] == 'irom' else sys_emu())
