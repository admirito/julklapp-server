#!/bin/bash
# Draw what the installer puts on a Kindle: the offline card pack (cards/ with index.json), the
# picture for the Library (icon.png), and the gift card of each gift Kindle (sleep-original.png and
# sleep-zweitschrift.png).
#
#   tools/build.sh [OUTDIR]      default local/prototype/build/
set -euo pipefail

TOOLS="$(dirname "$(realpath "$0")")"
OUT="$(realpath -m "${1:-$TOOLS/../local/prototype/build}")"
cd "$TOOLS/../server"
uv sync --quiet
.venv/bin/python -m jana build "$OUT"
