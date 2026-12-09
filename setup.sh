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
# 3. Pick a course directory
# ------------------------------------------------------------
echo
bold "3. Course directory"
dim "Each course lives in its own directory OUTSIDE this public repo."
dim "The toolkit reads from whichever path you give to --course."
echo
DEFAULT_COURSE_DIR="$HOME/classes/my-course/canvas-data"
read -r -p "  Where should your course data live? [${DEFAULT_COURSE_DIR}] " COURSE_DIR
COURSE_DIR="${COURSE_DIR:-$DEFAULT_COURSE_DIR}"
COURSE_DIR="$(python3 -c "import os,sys; print(os.path.expanduser(sys.argv[1]))" "$COURSE_DIR")"

if [ -f "$COURSE_DIR/class.yaml" ]; then
    ok "Using existing course at $COURSE_DIR"
else
    mkdir -p "$COURSE_DIR"
    EXAMPLE="$ROOT/course-info.examples/cs270"
    if [ -d "$EXAMPLE" ]; then
        cp -R "$EXAMPLE/." "$COURSE_DIR/"
        ok "Seeded $COURSE_DIR from course-info.examples/cs270/"
        warn "Edit $COURSE_DIR/class.yaml and replace every REPLACE_ME / 0 TODO."
    else
        warn "No example to seed from. Create $COURSE_DIR/class.yaml yourself."
    fi
fi

# ------------------------------------------------------------
# 4. Canvas access token → <course>/.env
# ------------------------------------------------------------
echo
bold "4. Canvas access token"
ENV_FILE="$COURSE_DIR/.env"
if [ -f "$ENV_FILE" ] && grep -q '^CANVAS_TOKEN=' "$ENV_FILE" && ! grep -q 'paste_your_token_here' "$ENV_FILE"; then
    ok "$ENV_FILE already has a CANVAS_TOKEN — leaving it alone."
else
    dim "Generate one in Canvas: Account → Settings → + New Access Token."
    dim "Treat it like a password — one semester expiry is fine."
    echo
    read -r -s -p "  Paste your Canvas token (hidden): " TOKEN
    echo
    if [ -z "$TOKEN" ]; then
        warn "No token entered. Skipping .env write."
    else
        printf 'CANVAS_TOKEN=%s\n' "$TOKEN" > "$ENV_FILE"
        chmod 600 "$ENV_FILE"
        ok "Wrote $ENV_FILE (mode 600)"
    fi
fi

# ------------------------------------------------------------
# 5. Verify the server imports
# ------------------------------------------------------------
echo
bold "5. Verify the MCP server loads"
if python3 -c "import sys; sys.path.insert(0, 'canvas_mcp'); import server" 2>/dev/null; then
    ok "canvas_mcp/server.py imports cleanly"
else
    err "canvas_mcp/server.py failed to import. Run:"
    err "    python3 canvas_mcp/server.py"
    err "and read the error. Deps may need installing."
fi

# ------------------------------------------------------------
# 6. Claude Desktop config snippet
# ------------------------------------------------------------
echo
bold "6. Point Claude Desktop at this MCP server"
case "$(uname -s)" in
    Darwin*) CFG='~/Library/Application Support/Claude/claude_desktop_config.json' ;;
    *)       CFG='~/.config/Claude/claude_desktop_config.json or %APPDATA%\\Claude\\claude_desktop_config.json' ;;
esac
SERVER_NAME="canvas-$(basename "$(dirname "$COURSE_DIR")")"
cat <<EOF

  Add this to the "mcpServers" section of:
      $CFG

  ───────────────────────────────────────────────────────────────
  "$SERVER_NAME": {
    "command": "python3",
    "args": ["$ROOT/canvas_mcp/server.py"],
    "env": { "COURSE_DIR": "$COURSE_DIR" }
  }
  ───────────────────────────────────────────────────────────────

  Restart Claude Desktop. The server should appear in the tool list.
  For additional courses, add another server entry with its own
  COURSE_DIR.

EOF

# ------------------------------------------------------------
# 7. Next step for a taking-over instructor
# ------------------------------------------------------------
bold "7. Smoke-test"
cat <<EOF

  From the toolkit directory:

      python3 scripts/list_assignments.py --course "$COURSE_DIR"

  If you see your Canvas assignments listed, the wiring works.

  See README.md for the full walkthrough.

EOF
