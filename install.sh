#!/usr/bin/env bash
# Canvas Course Toolkit installer (macOS and Linux).
#
#   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/quinnsnell/canvas-course-toolkit/main/install.sh)"
#
# What it does, in order:
#   1. Installs uv (https://docs.astral.sh/uv/) if you don't have it. uv
#      fetches a suitable Python by itself, so your Mac's Python doesn't matter.
#   2. Installs the toolkit as a uv tool: no git clone, no venv to manage.
#      Its commands land in ~/.local/bin (canvas-mcp, canvas-toolkit).
#   3. Runs `canvas-toolkit setup`, which asks for your courses folder
#      (default ~/classes) and your Canvas token (hidden as you paste),
#      and adds the server to ChatGPT and/or Claude, keeping a .bak copy
#      of any config file it changes.
#
# Run it again any time to update the toolkit; it keeps your token and
# asks before replacing it.
#
# Environment overrides:
#   CCT_SOURCE   what to install (default: the GitHub repo's main branch;
#                a local clone path installs that clone in editable mode)
set -euo pipefail

SOURCE="${CCT_SOURCE:-git+https://github.com/quinnsnell/canvas-course-toolkit@main}"

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
err()  { printf '  \033[31m✗\033[0m %s\n' "$*" >&2; }

echo
bold "Canvas Course Toolkit installer"
echo

# 1. uv --------------------------------------------------------------
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if command -v uv >/dev/null 2>&1; then
    ok "uv $(uv --version | awk '{print $2}') is already installed"
else
    bold "Installing uv (the Python tool installer)…"
    if command -v curl >/dev/null 2>&1; then
        curl -LsSf https://astral.sh/uv/install.sh | sh
    else
        wget -qO- https://astral.sh/uv/install.sh | sh
    fi
    export PATH="$HOME/.local/bin:$PATH"
    command -v uv >/dev/null 2>&1 || { err "uv didn't install. See https://docs.astral.sh/uv/"; exit 1; }
    ok "uv installed"
fi

# 2. the toolkit -----------------------------------------------------
echo
bold "Installing the toolkit…"
if [ -d "$SOURCE" ]; then
    uv tool install --force --editable "$SOURCE"
else
    uv tool install --force --reinstall "$SOURCE"
fi
BIN="$(uv tool dir --bin)"
[ -x "$BIN/canvas-toolkit" ] || { err "canvas-toolkit is missing from $BIN"; exit 1; }
ok "Installed into $BIN"

# 3. setup -----------------------------------------------------------
# Read answers from the terminal even when this script arrives on a pipe.
if [ -t 0 ]; then
    "$BIN/canvas-toolkit" setup "$@"
elif (exec </dev/tty) 2>/dev/null; then
    "$BIN/canvas-toolkit" setup "$@" </dev/tty
else
    err "No terminal to ask questions on. Run: $BIN/canvas-toolkit setup"
    exit 1
fi
