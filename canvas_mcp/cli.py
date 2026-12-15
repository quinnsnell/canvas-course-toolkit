"""Command-line entry points for an installed toolkit.

  canvas-mcp                 run the MCP server over stdio (what ChatGPT
                             and Claude launch; you never run it yourself)
  canvas-toolkit setup       one-time setup: courses folder, Canvas token,
                             and the server entry in ChatGPT and/or Claude
  canvas-toolkit token       save (or replace) your Canvas token
  canvas-toolkit register    add or update the server entry in an app
  canvas-toolkit run NAME    run scripts/NAME.py (e.g. at_risk_report)

install.sh installs the toolkit with uv and then runs `canvas-toolkit
setup`. Everything here is stdlib apart from the server itself.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))

SERVER_NAME = "canvas"
DEFAULT_ROOT = "~/classes"
DEFAULT_HOST = "byu.instructure.com"


# ------------------------------------------------------------------ server

def serve() -> None:
    sys.path.insert(0, str(HERE))
    import server  # canvas_mcp/server.py, imported the way the tests do
    server.main()


# ------------------------------------------------------------- the command

def server_command() -> tuple[str, list[str]]:
    """(command, args) for an app's config. Prefer the `canvas-mcp`
    launcher next to this one (uv puts both in ~/.local/bin), which
    survives upgrades; fall back to this Python running server.py."""
    here = Path(sys.argv[0]).absolute().parent
    for name in ("canvas-mcp", "canvas-mcp.exe"):
        cand = here / name
        if cand.is_file():
            return str(cand), []
    found = shutil.which("canvas-mcp")
    if found:
        return str(Path(found).absolute()), []
    return sys.executable, [str(ROOT / "canvas_mcp" / "server.py")]


# ------------------------------------------------------------ app configs

def claude_config_path() -> Path:
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"
    if system == "Windows":
        return Path(os.environ.get("APPDATA", Path.home())) / "Claude/claude_desktop_config.json"
    return Path.home() / ".config/Claude/claude_desktop_config.json"


def codex_config_path() -> Path:
    home = os.environ.get("CODEX_HOME")
    return (Path(home).expanduser() if home else Path.home() / ".codex") / "config.toml"


def detect_apps() -> dict[str, bool]:
    apps = Path("/Applications")
    return {
        "chatgpt": codex_config_path().parent.is_dir()
                   or (apps / "ChatGPT.app").exists() or (apps / "Codex.app").exists(),
        "claude": claude_config_path().parent.is_dir() or (apps / "Claude.app").exists(),
    }


def _backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    bak = path.with_name(path.name + ".bak")
    shutil.copy2(path, bak)
    return bak


def register_claude(root: Path, name: str = SERVER_NAME) -> str:
    path = claude_config_path()
    data: dict = {}
    if path.exists() and path.read_text(encoding="utf-8").strip():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise SystemExit(f"{path} isn't valid JSON ({e}); fix it and run "
                             f"`canvas-toolkit register claude` again. Nothing was changed.")
    command, args = server_command()
    servers = data.setdefault("mcpServers", {})
    replaced = name in servers
    servers[name] = {"command": command, "args": args,
                     "env": {"CANVAS_COURSES_ROOT": str(root)}}
    bak = _backup(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return (f"{'Updated' if replaced else 'Added'} '{name}' in {path}"
            + (f" (old copy: {bak.name})" if bak else ""))


_TABLE_RE = re.compile(r"^\s*\[")


def _drop_tables(text: str, name: str) -> str:
    """Remove [mcp_servers.<name>] and its [mcp_servers.<name>.*] tables."""
    mine = re.compile(r"^\s*\[\s*mcp_servers\.(?:%s|\"%s\")(?:\.[^\]]*)?\s*\]\s*(#.*)?$"
                      % (re.escape(name), re.escape(name)))
    out, skipping = [], False
    for line in text.splitlines():
        if _TABLE_RE.match(line) and not line.lstrip().startswith("[["):
            skipping = bool(mine.match(line))
        elif line.lstrip().startswith("[["):
            skipping = False
        if not skipping:
            out.append(line)
    return "\n".join(out).rstrip() + "\n" if out else ""


def _toml_str(s: str) -> str:
    return json.dumps(s)   # a JSON string is a valid TOML basic string


def register_chatgpt(root: Path, name: str = SERVER_NAME) -> str:
    path = codex_config_path()
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    command, args = server_command()
    block = "\n".join([
        f"[mcp_servers.{name}]",
        f"command = {_toml_str(command)}",
        f"args = [{', '.join(_toml_str(a) for a in args)}]",
        "",
        f"[mcp_servers.{name}.env]",
        f"CANVAS_COURSES_ROOT = {_toml_str(str(root))}",
        "",
    ])
    kept = _drop_tables(old, name)
    new = (kept + "\n" if kept else "") + block
    try:
        import tomllib  # Python 3.11+
    except ModuleNotFoundError:
        tomllib = None
    if tomllib is not None:
        try:
            parsed = tomllib.loads(new)
            assert parsed["mcp_servers"][name]["command"] == command
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"Couldn't update {path} safely ({e}). Nothing was changed. "
                             f"Add the server in ChatGPT: Settings → MCP servers → Add "
                             f"server, STDIO, command {command}, env "
                             f"CANVAS_COURSES_ROOT={root}.")
    replaced = f"mcp_servers.{name}" in old
    bak = _backup(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")
    return (f"{'Updated' if replaced else 'Added'} '{name}' in {path}"
            + (f" (old copy: {bak.name})" if bak else ""))


REGISTER = {"chatgpt": register_chatgpt, "claude": register_claude}
RELOAD = {
    "chatgpt": "ChatGPT: start a new chat (if the tools don't show, quit and reopen the app).",
    "claude": "Claude: quit it fully (⌘Q, not just the window) and reopen it.",
}


# ------------------------------------------------------------------ prompts

def ask(prompt: str, default: str = "") -> str:
    shown = f"{prompt} [{default}] " if default else f"{prompt} "
    try:
        ans = input(shown).strip()
    except EOFError:
        ans = ""
    return ans or default


def yes(prompt: str, default: bool = True) -> bool:
    ans = ask(f"{prompt} ({'Y/n' if default else 'y/N'})").lower()
    return default if not ans else ans.startswith("y")


def ask_host() -> str:
    """The Canvas address, as a bare host name (byu.instructure.com)."""
    while True:
        raw = ask("Canvas address:", DEFAULT_HOST)
        host = re.sub(r"^https?://", "", raw.strip()).split("/")[0]
        if "." in host and " " not in host:
            return host
        print("  That doesn't look like a Canvas address, such as byu.instructure.com.")


def _shared_token(root: Path) -> bool:
    os.environ["CANVAS_COURSES_ROOT"] = str(root)
    from _common import _token_in, shared_env_path
    return bool(_token_in(shared_env_path()))


def save_token(root: Path, host: str | None, tries: int = 3) -> bool:
    import set_token
    argv = ["--root", str(root)] + (["--host", host] if host else [])
    for _ in range(tries):
        try:
            set_token.main(argv)
            return True
        except SystemExit as e:
            print(f"  {e}")
    return False


# ------------------------------------------------------------------ commands

def cmd_setup(a) -> int:
    print("\nCanvas Course Toolkit setup\n")
    root = Path(a.root or ask("Folder for your courses:", DEFAULT_ROOT)).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    print(f"  Courses go in {root}\n")

    if a.no_token:
        pass
    elif _shared_token(root) and not yes("A Canvas token is already saved. Replace it?", False):
        print("  Keeping the saved token.\n")
    else:
        print("Your Canvas token: in Canvas, open Account → Settings → + New Access Token,\n"
              "set it to expire at the end of the semester, and copy it.")
        host = a.host or ask_host()
        if not save_token(root, host):
            print("  No token saved. Run `canvas-toolkit token` when you have one.")
        print()

    found = detect_apps()
    apps = a.apps.split(",") if a.apps else [k for k, v in found.items() if v]
    if not a.apps and not apps:
        print("Didn't find ChatGPT or Claude on this computer.")
        apps = [k for k in ("chatgpt", "claude")
                if yes(f"Set up {'ChatGPT' if k == 'chatgpt' else 'Claude'} anyway?", False)]
    done = []
    for app in apps:
        label = "ChatGPT" if app == "chatgpt" else "Claude"
        if not a.apps and not yes(f"Connect the toolkit to {label}?"):
            continue
        try:
            print("  " + REGISTER[app](root))
            done.append(app)
        except SystemExit as e:
            print(f"  {e}")

    print("\nDone. Next:")
    for app in done:
        print("  • " + RELOAD[app])
    print("  • Then ask it, for example: \"I imported CS 270 into Canvas course 12345.\n"
          "    Use the course folder cs270. Onboard me, as a dry run first.\"")
    print("  Full guide: https://github.com/quinnsnell/canvas-course-toolkit/blob/main/"
          "docs/TAKING-OVER-A-COURSE.md\n")
    return 0


def cmd_token(a) -> int:
    import set_token
    argv = []
    if a.course:
        argv += ["--course", a.course]
    if a.root:
        argv += ["--root", a.root]
    if a.host:
        argv += ["--host", a.host]
    if a.no_verify:
        argv.append("--no-verify")
    set_token.main(argv)
    return 0


def cmd_register(a) -> int:
    root = Path(a.root or os.environ.get("CANVAS_COURSES_ROOT") or DEFAULT_ROOT).expanduser().resolve()
    for app in a.apps:
        print(REGISTER[app](root))
        print("  " + RELOAD[app])
    return 0


def cmd_run(a) -> int:
    import subprocess
    script = ROOT / "scripts" / f"{a.script.removesuffix('.py')}.py"
    if not script.is_file() or script.name.startswith("_"):
        names = sorted(p.stem for p in (ROOT / "scripts").glob("*.py")
                       if not p.name.startswith("_"))
        raise SystemExit(f"No script {a.script!r}. Choices: {', '.join(names)}")
    return subprocess.call([sys.executable, str(script), *a.args])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="canvas-toolkit", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("setup", help="courses folder, Canvas token, and app connection")
    s.add_argument("--root", help=f"courses folder (default: ask, suggesting {DEFAULT_ROOT})")
    s.add_argument("--host", help=f"Canvas address (default: ask, suggesting {DEFAULT_HOST})")
    s.add_argument("--apps", help="comma list of apps to connect without asking: chatgpt,claude")
    s.add_argument("--no-token", action="store_true", help="skip the token step")
    s.set_defaults(fn=cmd_setup)

    t = sub.add_parser("token", help="save or replace your Canvas token")
    t.add_argument("--course", help="save for this one course folder only")
    t.add_argument("--root", help="courses folder for the shared token")
    t.add_argument("--host", help="Canvas address to check the token against")
    t.add_argument("--no-verify", action="store_true")
    t.set_defaults(fn=cmd_token)

    r = sub.add_parser("register", help="add or update the server entry in ChatGPT or Claude")
    r.add_argument("apps", nargs="+", choices=sorted(REGISTER))
    r.add_argument("--root", help="courses folder (default: $CANVAS_COURSES_ROOT or ~/classes)")
    r.set_defaults(fn=cmd_register)

    u = sub.add_parser("run", help="run one of the toolkit's scripts, e.g. at_risk_report")
    u.add_argument("script")
    u.add_argument("args", nargs=argparse.REMAINDER)
    u.set_defaults(fn=cmd_run)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
