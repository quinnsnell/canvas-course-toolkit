"""Command-line entry points for an installed toolkit.

  canvas-mcp                 run the MCP server over stdio (what ChatGPT
                             and Claude launch; you never run it yourself)
  canvas-toolkit setup       one-time setup: courses folder, Canvas token,
                             and the server entry in ChatGPT and/or Claude
  canvas-toolkit token       save (or replace) your Canvas token
  canvas-toolkit register    add or update the server entry in an app
  canvas-toolkit check       check that ChatGPT and Claude can start the
                             server and see its tools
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
import subprocess
import sys
import threading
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


def _app_dirs() -> list[Path]:
    """Where macOS apps live: /Applications and ~/Applications (where an
    app lands when it's installed without an admin password)."""
    return [Path("/Applications"), Path.home() / "Applications"]


def _has_app(*names: str) -> bool:
    return any((d / n).exists() for d in _app_dirs() for n in names)


def detect_apps() -> dict[str, bool]:
    return {
        "chatgpt": codex_config_path().parent.is_dir()
                   or _has_app("ChatGPT.app", "Codex.app"),
        "claude": claude_config_path().parent.is_dir() or _has_app("Claude.app"),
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
LABEL = {"chatgpt": "ChatGPT", "claude": "Claude"}
RELOAD = {
    "chatgpt": ("ChatGPT: quit it fully (⌘Q) and reopen it, then start a new chat. "
                "Settings → MCP servers should list 'canvas'."),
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
    if a.apps:
        apps = [x.strip() for x in a.apps.split(",") if x.strip()]
    else:
        # Ask about both apps every time. Detection can miss an app (one
        # opened for the first time after setup, or kept somewhere else),
        # and a missed app used to be skipped without a word.
        apps = [k for k in ("chatgpt", "claude")
                if yes(f"Connect the toolkit to {LABEL[k]}?"
                       + ("" if found[k] else " (didn't find it on this computer)"),
                       found[k])]
    done = []
    for app in apps:
        try:
            print("  " + REGISTER[app](root))
            done.append(app)
        except SystemExit as e:
            print(f"  {e}")

    if done:
        print("\nChecking that the apps can start the server…")
        if not check_apps(done):
            print("\nSetup finished, but fix the problem above first. "
                  "`canvas-toolkit check` runs this check again.")
    print("\nDone. Next:")
    for app in done:
        print("  • " + RELOAD[app])
    print("  • Then ask it, for example: \"I imported CS 270 into Canvas course 12345.\n"
          "    Use the course folder cs270. Onboard me, as a dry run first.\"")
    print("  Full guide: https://github.com/quinnsnell/canvas-course-toolkit/blob/main/"
          "docs/TAKING-OVER-A-COURSE.md\n")
    return 0


# ------------------------------------------------------------------ check

def _read_config(app: str) -> dict | None:
    """The app's config as a dict, or None when the file is missing."""
    path = codex_config_path() if app == "chatgpt" else claude_config_path()
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    if app == "claude":
        return json.loads(text) if text.strip() else {}
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10: good enough to find our entry
        return _scrape_toml_entry(text)
    return tomllib.loads(text)


def _scrape_toml_entry(text: str) -> dict:
    out: dict = {}
    m = re.search(r"^\[mcp_servers\.%s\]\s*$(.*?)(?=^\[(?!mcp_servers\.%s\.env\]))"
                  % (SERVER_NAME, SERVER_NAME), text + "\n[", re.M | re.S)
    if m:
        entry: dict = {}
        cm = re.search(r'^command\s*=\s*(".*")\s*$', m.group(1), re.M)
        if cm:
            entry["command"] = json.loads(cm.group(1))
        out = {"mcp_servers": {SERVER_NAME: entry}}
    return out


def config_entry(app: str) -> dict | None:
    data = _read_config(app) or {}
    key = "mcp_servers" if app == "chatgpt" else "mcpServers"
    return (data.get(key) or {}).get(SERVER_NAME)


# A Mac app starts the server with a bare PATH, not your terminal's, so
# probe it that way: a command that only works from your shell fails here.
GUI_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


def probe_server(command: str, args: list[str], env: dict[str, str] | None = None,
                 timeout: float = 30.0) -> tuple[bool, str]:
    """Start the server the way an app does and ask for its tools.
    Returns (ok, detail): the number of tools, or what went wrong."""
    run_env = {"HOME": str(Path.home()), "PATH": GUI_PATH}
    run_env.update(env or {})
    try:
        proc = subprocess.Popen([command, *args], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=run_env, text=True)
    except OSError as e:
        return False, f"couldn't start {command}: {e.strerror or e}"

    replies: dict[int, dict] = {}
    got = threading.Event()

    def reader() -> None:
        for line in proc.stdout:  # type: ignore[union-attr]
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict) and msg.get("id") in (1, 2):
                replies[msg["id"]] = msg
                if 2 in replies:
                    got.set()
        got.set()

    threading.Thread(target=reader, daemon=True).start()

    def send(obj: dict) -> None:
        proc.stdin.write(json.dumps(obj) + "\n")  # type: ignore[union-attr]
        proc.stdin.flush()  # type: ignore[union-attr]

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                         "clientInfo": {"name": "canvas-toolkit-check", "version": "1"}}})
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        got.wait(timeout)
    except (BrokenPipeError, OSError):
        pass
    finally:
        try:
            proc.kill()
        except OSError:
            pass
        _, err = proc.communicate()

    tools = (replies.get(2) or {}).get("result", {}).get("tools")
    if tools:
        return True, f"{len(tools)} tools"
    last = (err or "").strip().splitlines()[-3:]
    why = " / ".join(last) if last else (
        "no answer in time" if proc.returncode in (None, -9) else f"exited ({proc.returncode})")
    return False, f"the server didn't list its tools: {why}"


def managed_mcp_rules() -> list[tuple[str, str]]:
    """IT rules (Codex requirements) that limit ChatGPT's MCP servers:
    (where, problem). Empty when nothing local blocks `canvas`."""
    sources: list[tuple[str, str]] = []
    sys_file = Path("/etc/codex/requirements.toml")
    if sys_file.is_file():
        try:
            sources.append((str(sys_file), sys_file.read_text(encoding="utf-8")))
        except OSError:
            pass
    if platform.system() == "Darwin":
        import base64
        try:
            b64 = subprocess.run(["defaults", "read", "com.openai.codex",
                                  "requirements_toml_base64"], capture_output=True,
                                 text=True, timeout=5).stdout.strip()
            if b64:
                sources.append(("your Mac's managed settings (com.openai.codex)",
                                base64.b64decode(b64).decode("utf-8", "replace")))
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    try:
        import tomllib
    except ModuleNotFoundError:
        tomllib = None
    problems = []
    for where, text in sources:
        if tomllib is None:
            if re.search(r"^\s*\[?mcp_servers", text, re.M):
                problems.append((where, "limits which MCP servers ChatGPT may run"))
            continue
        try:
            rules = tomllib.loads(text)
        except Exception:  # noqa: BLE001
            continue
        if "mcp_servers" not in rules:
            continue
        allowed = rules["mcp_servers"] or {}
        if SERVER_NAME not in allowed:
            problems.append((where, f"allows only these MCP servers: "
                                    f"{', '.join(allowed) or 'none'}"))
    return problems


def check_apps(apps: list[str]) -> bool:
    ok_all = True
    for app in apps:
        label = LABEL[app]
        path = codex_config_path() if app == "chatgpt" else claude_config_path()
        try:
            entry = config_entry(app)
        except Exception as e:  # noqa: BLE001
            print(f"  ✗ {label}: can't read {path} ({e})")
            ok_all = False
            continue
        if not entry:
            print(f"  ✗ {label}: no '{SERVER_NAME}' entry in {path}. "
                  f"Run: canvas-toolkit register {app}")
            ok_all = False
            continue
        command = entry.get("command", "")
        args = list(entry.get("args") or [])
        ok, detail = probe_server(command, args, dict(entry.get("env") or {}))
        if ok:
            print(f"  ✓ {label}: '{SERVER_NAME}' starts and lists {detail}")
        else:
            print(f"  ✗ {label}: {detail}")
            ok_all = False
        if app == "chatgpt":
            for where, problem in managed_mcp_rules():
                print(f"  ✗ ChatGPT: {where} {problem}, so ChatGPT won't load "
                      f"'{SERVER_NAME}'. Ask IT to allow a local MCP server named "
                      f"'{SERVER_NAME}' with command {command}.")
                ok_all = False
    return ok_all


def cmd_check(a) -> int:
    apps = a.apps or [k for k in ("chatgpt", "claude") if config_entry_or_none(k)]
    if not apps:
        print(f"Neither ChatGPT nor Claude has a '{SERVER_NAME}' entry. "
              "Run: canvas-toolkit register chatgpt   (or claude)")
        return 1
    ok = check_apps(apps)
    if ok and "chatgpt" in apps:
        print(CHATGPT_HINT)
    return 0 if ok else 1


def config_entry_or_none(app: str) -> dict | None:
    try:
        return config_entry(app)
    except Exception:  # noqa: BLE001
        return {"broken": True}   # let check_apps report the broken file


CHATGPT_HINT = (
    "\nIf ChatGPT still doesn't show the Canvas tools: quit it (⌘Q) and reopen it,\n"
    f"then open Settings → MCP servers. '{SERVER_NAME}' should be listed and turned on;\n"
    "press Restart next to it. A school or work ChatGPT account can have local MCP\n"
    "servers turned off by IT, which nothing on this computer can show.")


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

    c = sub.add_parser("check", help="check that the apps can start the server and see its tools")
    c.add_argument("apps", nargs="*", choices=sorted(REGISTER),
                   help="apps to check (default: every app with a canvas entry)")
    c.set_defaults(fn=cmd_check)

    u = sub.add_parser("run", help="run one of the toolkit's scripts, e.g. at_risk_report")
    u.add_argument("script")
    u.add_argument("args", nargs=argparse.REMAINDER)
    u.set_defaults(fn=cmd_run)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
