#!/usr/bin/env bash
# One-shot bootstrap for a new clone of the Canvas Course Toolkit.
#
# Keeps itself minimal — Python deps, MCP server sanity check, and the
# blank Claude Desktop entry you paste before everything else happens
# through conversation (create_course_dir, set_canvas, etc. are MCP
# tools). Your Canvas token is saved separately with scripts/set_token.py
# so it never goes through a chat.
#
# Usage:
#   ./setup.sh
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

bold()  { printf '\033[1m%s\033[0m\n' "$*"; }
dim()   { printf '\033[2m%s\033[0m\n' "$*"; }
ok()    { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn()  { printf '  \033[33m!\033[0m %s\n' "$*"; }
err()   { printf '  \033[31m✗\033[0m %s\n' "$*" >&2; }

echo
bold "Canvas Course Toolkit — bootstrap"
dim  "Toolkit location: $ROOT"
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
dim  "To use a venv instead, press Ctrl-C and run:"
dim  "    python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt"
echo
read -r -p "  Install now? [Y/n] " yn
yn="${yn:-y}"
if [[ "$yn" =~ ^[Yy] ]]; then
    python3 -m pip install --user --quiet -r requirements.txt
    ok "requirements.txt installed"
else
    warn "Skipped. The MCP server won't run until deps are installed."
fi

# ------------------------------------------------------------
# 3. Verify the MCP server loads
# ------------------------------------------------------------
echo
bold "3. Verify the MCP server loads"
if python3 -c "import sys; sys.path.insert(0, 'canvas_mcp'); sys.path.insert(0, 'scripts'); import server" 2>/dev/null; then
    ok "canvas_mcp/server.py imports cleanly"
else
    err "canvas_mcp/server.py failed to import. Run:"
    err "    python3 canvas_mcp/server.py"
    err "and read the error. Deps may need installing."
fi

# ------------------------------------------------------------
# 4. Register a blank MCP entry in Claude Desktop
# ------------------------------------------------------------
echo
bold "4. Register with Claude Desktop"
case "$(uname -s)" in
    Darwin*) CFG='~/Library/Application Support/Claude/claude_desktop_config.json' ;;
    *)       CFG='~/.config/Claude/claude_desktop_config.json or %APPDATA%\\Claude\\claude_desktop_config.json' ;;
esac
cat <<EOF

  Add this bare entry to the "mcpServers" section of:
      $CFG

  ───────────────────────────────────────────────────────────────
  "canvas-toolkit": {
    "command": "python3",
    "args": ["$ROOT/canvas_mcp/server.py"]
  }
  ───────────────────────────────────────────────────────────────

  Restart Claude Desktop.

  Note: no COURSE_DIR yet — the server starts without one. You'll use
  it to CREATE the first course directory, then reconfigure this entry
  (or add per-course entries) with a COURSE_DIR pointing at it.

EOF

# ------------------------------------------------------------
# 5. Next conversation
# ------------------------------------------------------------
bold "5. Create your first course through conversation"
cat <<'EOF'

  In Claude Desktop, prompt:

      "Create a new course directory at ~/classes/cs574/canvas-data from
       the cs270 example. Course id is 40584. I'm Jane Smith
       <jsmith@byu.edu>. Class meets 09:30-10:45. Give me the Claude
       Desktop entry I need to re-register the server with that course."

  Once the folder exists, save your Canvas token here in Terminal.
  Don't paste it into the chat:

      python3 scripts/set_token.py --course ~/classes/cs574/canvas-data

  The order is:
     1. create_course_dir(dest=..., from_example='cs270')
     2. You run scripts/set_token.py (above)
     3. claude_desktop_mcp_entry(server_name=..., course_dir=...)
     4. You paste the returned snippet into Claude Desktop config,
        restart, and the server now operates on that course
     5. set_canvas(course_id=..., host=...)
     6. set_instructor(name=..., email=...)
     7. set_course(class_time=...) and the other set_* / add_* tools
     8. health_check, which must show no errors before you push pages

  For a brand-new course, call start_new_course() instead of using the
  cs270 example. If you are taking over a course from a previous
  instructor, follow docs/TAKING-OVER-A-COURSE.md.

  See README.md for more.

EOF
