# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
"""The name a figure's extract gives its input in its first line: a stored capture by its capture set's name
(docs/marks.md "Capture sets"), never by the folder it was read from on the machine that ran the script."""
import os


def capture_set(path):
    """'.../captures/2026-11-12/combo' -> '2026-11-12/combo'; '.../cpubus_bench_2026-11-26/q18r/test_0.npz' ->
    'cpubus_bench_2026-11-26/q18r/test_0.npz'; anything else: its last two parts"""
    parts = [p for p in os.path.normpath(path).split(os.sep) if p]
    if 'captures' in parts:
        i = len(parts) - 1 - parts[::-1].index('captures')
        return '/'.join(parts[i + 1:])
    for i, p in enumerate(parts):
        if p.startswith('cpubus'):
            return '/'.join(parts[i:])
    return '/'.join(parts[-2:])
