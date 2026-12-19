#!/bin/sh
# Copyright (C) 2026 Sascha Ittner
# SPDX-License-Identifier: GPL-3.0-or-later
# version.sh OUT.tex [VERSION]: what main.tex reads for the title page's date line. VERSION: a release's tag (v0.1.0);
# without one the file is empty and the title page says "Draft". Written only when it changes (latexmk and make look at it).
set -e
out=$1; v=${2#v}
case $v in *[!0-9a-z.-]*) echo "version.sh: not a version: $2" >&2; exit 1;; esac
new=
[ -z "$v" ] || new="\\renewcommand{\\paperdate}{Version $v, \\today}"
mkdir -p "$(dirname "$out")"
[ -f "$out" ] && [ "$(cat "$out")" = "$new" ] || printf '%s\n' "$new" > "$out"
