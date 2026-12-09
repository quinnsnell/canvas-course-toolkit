#!/usr/bin/env bash
# One-shot setup for a new clone of the Canvas Course Toolkit.
#
# Checks Python, installs the dependencies, prompts for a Canvas access
# token and writes .env, then prints the Claude Desktop MCP server
# snippet. Safe to re-run.
#
# Usage:
#   ./setup.sh
set -euo pipefail

# ------------------------------------------------------------
# Resolve paths
# ------------------------------------------------------------
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

# Pretty-print helpers.
bold()  { printf '\033[1m%s\033[0m\n' "$*"; }
dim()   { printf '\033[2m%s\033[0m\n' "$*"; }
ok()    { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn()  { printf '  \033[33m!\033[0m %s\n' "$*"; }
err()   { printf '  \033[31m✗\033[0m %s\n' "$*" >&2; }

echo
bold "Canvas Course Toolkit — setup"
dim  "Working directory: $ROOT"
echo

# ------------------------------------------------------------
# 1. Python version
# ------------------------------------------------------------
bold "1. Python check"
if ! command -v python3 >/dev/null 2>&1; then
    err "python3 not found on PATH. Install Python 3.10 or newer, then re-run."
    exit 1
fi
PYTHON_VER="$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:3])))')"
PYTHON_MAJOR="$(python3 -c 'import sys; print(sys.version_info[0])')"
PYTHON_MINOR="$(python3 -c 'import sys; print(sys.version_info[1])')"
if [ "$PYTHON_MAJOR" -lt 3 ] || { [ "$PYTHON_MAJOR" -eq 3 ] && [ "$PYTHON_MINOR" -lt 10 ]; }; then
    err "Python $PYTHON_VER found; need 3.10 or newer."
    exit 1
fi
ok "python3 $PYTHON_VER"

# ------------------------------------------------------------
# 2. Dependencies
# ------------------------------------------------------------
echo
bold "2. Install Python dependencies"
dim  "Installing from requirements.txt into your user site-packages."
dim  "If you'd rather use a venv, press Ctrl-C and run:"
dim  "    python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt"
echo
read -r -p "  Install now? [Y/n] " yn
yn="${yn:-y}"
if [[ "$yn" =~ ^[Yy] ]]; then
    python3 -m pip install --user --quiet -r requirements.txt
    ok "requirements.txt installed"
else
    warn "Skipped dependency install. The MCP server won't run until deps are installed."
fi

# ------------------------------------------------------------
# 3. Canvas access token → .env
# ------------------------------------------------------------
echo
bold "3. Canvas access token"
if [ -f .env ] && grep -q '^CANVAS_TOKEN=' .env && ! grep -q 'paste_your_token_here' .env; then
    ok ".env already has a CANVAS_TOKEN — leaving it alone."
    dim "  Edit .env by hand if you need to change the token."
else
    dim "Generate one in Canvas: Account → Settings → + New Access Token."
    dim "Treat it like a password — one semester expiry is fine."
    echo
    read -r -s -p "  Paste your Canvas token (hidden): " TOKEN
    echo
    if [ -z "$TOKEN" ]; then
        warn "No token entered. Skipping .env write."
    else
        printf 'CANVAS_TOKEN=%s\n' "$TOKEN" > .env
        chmod 600 .env
        ok "Wrote .env (mode 600, git-ignored)"
    fi
fi

# ------------------------------------------------------------
# 4. Verify the server imports
# ------------------------------------------------------------
echo
bold "4. Verify the MCP server loads"
if python3 -c "import sys; sys.path.insert(0, 'canvas_mcp'); import server" 2>/dev/null; then
    ok "canvas_mcp/server.py imports cleanly"
else
    err "canvas_mcp/server.py failed to import. Run:"
    err "    python3 canvas_mcp/server.py"
    err "and read the error. Deps may need installing."
fi

# ------------------------------------------------------------
# 5. Claude Desktop config snippet
# ------------------------------------------------------------
echo
bold "5. Point Claude Desktop at this MCP server"
case "$(uname -s)" in
    Darwin*) CFG='~/Library/Application Support/Claude/claude_desktop_config.json' ;;
    *)       CFG='~/.config/Claude/claude_desktop_config.json or %APPDATA%\\Claude\\claude_desktop_config.json' ;;
esac
cat <<EOF

  Add this to the "mcpServers" section of:
      $CFG

  ───────────────────────────────────────────────────────────────
  "canvas-$(basename "$(dirname "$ROOT")")": {
    "command": "python3",
    "args": ["$ROOT/canvas_mcp/server.py"]
  }
  ───────────────────────────────────────────────────────────────

  Restart Claude Desktop. The server should appear in the tool list.

EOF

# ------------------------------------------------------------
# 6. Next step for a taking-over instructor
# ------------------------------------------------------------
bold "6. Onboard this clone to your Canvas course"
cat <<'EOF'

  If you just imported the original course via Canvas's native Export /
  Import, open Claude Desktop and prompt:

      "I just imported CS 270 from Quinn for Winter 2027.
       My new course id is <X>. I'm <name> <<email>>.
       Onboard me."

  The agent will run onboard_after_canvas_import, which:
     1. forks class.yaml (term, course_id, instructor)
     2. maps your new Canvas assignment ids
     3. re-renders the pages
     4. pushes the 2 yaml-rendered pages (home + syllabus)
     5. runs health_check

  Done. See README.md for the full walkthrough.

EOF
