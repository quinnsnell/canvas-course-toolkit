#!/usr/bin/env bash
# For a git clone of the toolkit: install this clone (editable, so your
# edits take effect without reinstalling) with the same installer new
# instructors use, then run `canvas-toolkit setup`.
#
# Usage:
#   ./setup.sh                 # asks for courses folder, token, apps
#   ./setup.sh --no-token      # any `canvas-toolkit setup` flags pass through
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CCT_SOURCE="$ROOT" exec bash "$ROOT/install.sh" "$@"
