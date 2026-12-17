"""Tests for the one-command install: one token shared by every course,
the onboarding call making the course folder, and `canvas-toolkit`
writing the ChatGPT and Claude entries without disturbing other ones.

Nothing here touches the network or the real home directory.
"""
from __future__ import annotations

import io
import json
import stat
import urllib.error

import pytest

import _common
import set_token
from canvas_mcp import cli


# ------------------------------------------------------------ shared token

def _course(root, name):
    d = root / name
    d.mkdir(parents=True)
    (d / "class.yaml").write_text('course:\n  canvas:\n    host: "h.example"\n    course_id: 7\n')
    return d


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = tmp_path / "classes"
    r.mkdir()
    monkeypatch.setenv("CANVAS_COURSES_ROOT", str(r))
    for k in ("CANVAS_TOKEN", "CANVAS_HOST", "CANVAS_COURSE", "COURSE_DIR"):
        monkeypatch.delenv(k, raising=False)
    return r


def test_course_without_env_uses_shared_token(root, monkeypatch):
    d = _course(root, "cs270")
    _common.write_token(root, "SHARED")
    monkeypatch.setenv("COURSE_DIR", str(d))
    assert _common.load_env()[2] == "SHARED"


def test_placeholder_course_env_does_not_hide_shared_token(root, monkeypatch):
    d = _course(root, "cs270")
    (d / ".env").write_text("CANVAS_TOKEN=paste_your_token_here\n")
    _common.write_token(root, "SHARED")
    monkeypatch.setenv("COURSE_DIR", str(d))
    assert _common.load_env()[2] == "SHARED"


def test_course_token_overrides_shared(root, monkeypatch):
    d = _course(root, "cs270")
    _common.write_token(d, "MINE")
    _common.write_token(root, "SHARED")
    monkeypatch.setenv("COURSE_DIR", str(d))
    assert _common.load_env()[2] == "MINE"


def test_missing_token_points_at_terminal_command(root, monkeypatch):
    monkeypatch.setenv("COURSE_DIR", str(_course(root, "cs270")))
    with pytest.raises(SystemExit) as e:
        _common.load_env()
    assert "canvas-toolkit token" in str(e.value)


def test_set_token_defaults_to_shared_file(root, monkeypatch):
    monkeypatch.setattr(set_token.getpass, "getpass", lambda prompt: "new-secret")
    seen = {}
    monkeypatch.setattr(set_token, "whoami",
                        lambda host, token: seen.setdefault("host", host) and "Jane")
    set_token.main([])
    env = root / ".env"
    assert env.read_text() == "CANVAS_TOKEN=new-secret\n"
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert seen["host"] == set_token.DEFAULT_HOST


def _paste(monkeypatch, *pasted):
    """Answer the hidden token prompt with each of `pasted` in turn."""
    answers = iter(pasted)
    monkeypatch.setattr(set_token.getpass, "getpass", lambda prompt: next(answers))


def _http_error(code):
    return urllib.error.HTTPError("u", code, "no", {}, io.BytesIO())


def test_paste_markers_are_removed(root, monkeypatch):
    _paste(monkeypatch, "\x1b[200~1~abc\x1b[201~")
    seen = []
    monkeypatch.setattr(set_token, "whoami", lambda host, token: seen.append(token) or "Jane")
    set_token.main([])
    assert seen == ["1~abc"]
    assert (root / ".env").read_text() == "CANVAS_TOKEN=1~abc\n"


@pytest.mark.parametrize("pasted", ["1~a\x1b[Dbc", "1~abc\x7f", "\x001~abc", "1~a\u200bbc"])
def test_hidden_characters_are_refused(root, monkeypatch, capsys, pasted):
    _paste(monkeypatch, pasted)
    monkeypatch.setattr(set_token, "whoami", lambda *a: pytest.fail("sent to Canvas"))
    with pytest.raises(SystemExit, match="paste it again") as e:
        set_token.main([])
    assert pasted not in str(e.value) + capsys.readouterr().out
    assert not (root / ".env").exists()


@pytest.mark.parametrize("code", [400, 401, 403, 404, 500, 503])
def test_any_http_error_writes_nothing(root, monkeypatch, code):
    _common.write_token(root, "OLD")
    _paste(monkeypatch, "1~abc")

    def refuse(host, token):
        raise _http_error(code)
    monkeypatch.setattr(set_token, "whoami", refuse)
    with pytest.raises(SystemExit, match=str(code)):
        set_token.main([])
    assert (root / ".env").read_text() == "CANVAS_TOKEN=OLD\n"


def test_answer_that_is_not_canvas_writes_nothing(root, monkeypatch):
    _paste(monkeypatch, "1~abc")
    monkeypatch.setattr(set_token, "whoami", lambda host, token: json.loads("<html>"))
    with pytest.raises(SystemExit, match="Canvas address"):
        set_token.main([])
    assert not (root / ".env").exists()


def test_unreachable_canvas_still_saves(root, monkeypatch, capsys):
    _paste(monkeypatch, "1~abc")

    def offline(host, token):
        raise urllib.error.URLError("offline")
    monkeypatch.setattr(set_token, "whoami", offline)
    set_token.main([])
    assert "saving it anyway" in capsys.readouterr().out
    assert (root / ".env").read_text() == "CANVAS_TOKEN=1~abc\n"


def _canvas_accepting(monkeypatch, good):
    def whoami(host, token):
        if token != good:
            raise _http_error(400)
        return "Jane"
    monkeypatch.setattr(set_token, "whoami", whoami)


def test_setup_asks_again_after_refused_tokens(root, monkeypatch):
    _canvas_accepting(monkeypatch, "1~good")
    _paste(monkeypatch, "1~bad", "1~a\x7f", "1~good")
    assert cli.save_token(root, "h.example") is True
    assert (root / ".env").read_text() == "CANVAS_TOKEN=1~good\n"


def test_setup_gives_up_after_three_refused_tokens(root, monkeypatch):
    _canvas_accepting(monkeypatch, "1~good")
    _paste(monkeypatch, "1~bad", "1~bad", "1~bad", "1~good")
    assert cli.save_token(root, "h.example") is False
    assert not (root / ".env").exists()


# --------------------------------------------- onboarding makes the folder

def test_onboard_creates_missing_course_folder(server, courses_root):
    out = server.onboard_after_canvas_import(
        course="cs270-fall", course_id=1, instructor_name="Jane",
        instructor_email="j@example.edu", term="Winter 2027")
    assert out["created_course_folder"]["from_example"] == "cs270"
    assert (courses_root / "cs270-fall" / "class.yaml").is_file()
    assert not (courses_root / "cs270-fall" / ".env").exists()
    assert out["mode"].startswith("dry-run")


@pytest.mark.parametrize("name", ["cs999", "12345", "CS 270x"])
def test_onboard_does_not_create_for_typos_ids_or_loose_names(server, courses_root, name):
    with pytest.raises(RuntimeError):
        server.onboard_after_canvas_import(
            course=name, course_id=1, instructor_name="J",
            instructor_email="j@example.edu", term="T")
    assert not (courses_root / name).exists()


def test_onboard_existing_course_creates_nothing(server):
    out = server.onboard_after_canvas_import(
        course="cs270", course_id=1, instructor_name="J",
        instructor_email="j@example.edu", term="T")
    assert "created_course_folder" not in out


def test_list_courses_sees_shared_token(server, courses_root):
    _course(courses_root, "cs300")
    _common.write_token(courses_root, "SHARED")
    by = {c["folder"]: c for c in server.list_courses()}
    assert by["cs300"]["has_token"] is True


# ------------------------------------------------------- app registration

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setattr(cli.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(cli, "server_command", lambda: ("/u/bin/canvas-mcp", []))
    return tmp_path


def test_register_chatgpt_replaces_only_its_own_tables(home):
    cfg = home / ".codex" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text('model = "x"\n\n[mcp_servers.other]\ncommand = "o"\n\n'
                   '[mcp_servers.canvas]\ncommand = "old"\n\n'
                   '[mcp_servers.canvas.env]\nCOURSE_DIR = "/old"\n\n'
                   '[profiles.p]\nmodel = "y"\n')
    cli.register_chatgpt(home / "classes")
    cli.register_chatgpt(home / "classes")          # twice: still one entry
    tomllib = pytest.importorskip("tomllib")
    doc = tomllib.loads(cfg.read_text())
    assert doc["model"] == "x" and doc["profiles"]["p"]["model"] == "y"
    assert doc["mcp_servers"]["other"]["command"] == "o"
    assert doc["mcp_servers"]["canvas"] == {
        "command": "/u/bin/canvas-mcp", "args": [],
        "env": {"CANVAS_COURSES_ROOT": str(home / "classes")}}
    assert (cfg.parent / "config.toml.bak").exists()


def test_register_chatgpt_creates_missing_file(home):
    cli.register_chatgpt(home / "classes")
    assert "[mcp_servers.canvas]" in (home / ".codex" / "config.toml").read_text()


def test_register_claude_keeps_other_servers(home):
    cfg = home / "Library/Application Support/Claude/claude_desktop_config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "o"}}, "x": 1}))
    cli.register_claude(home / "classes")
    doc = json.loads(cfg.read_text())
    assert doc["x"] == 1 and doc["mcpServers"]["other"] == {"command": "o"}
    assert doc["mcpServers"]["canvas"]["command"] == "/u/bin/canvas-mcp"


def test_register_claude_refuses_broken_json(home):
    cfg = home / "Library/Application Support/Claude/claude_desktop_config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("{not json")
    with pytest.raises(SystemExit):
        cli.register_claude(home / "classes")
    assert cfg.read_text() == "{not json"


def test_entry_snippets_are_valid(server):
    snip = server.chatgpt_desktop_mcp_entry(server_name="canvas", course_dir="/tmp/x y")["snippet"]
    tomllib = pytest.importorskip("tomllib")
    doc = tomllib.loads(snip)
    assert doc["mcp_servers"]["canvas"]["env"]["COURSE_DIR"].endswith("x y")
    entry = json.loads(server.claude_desktop_mcp_entry(server_name="canvas", course_dir="/tmp/x")["snippet"])
    assert entry["canvas"]["command"]


# -------------------------------------------- finding and checking the apps

def test_chatgpt_in_user_applications_is_found(home):
    (home / "Applications" / "ChatGPT.app").mkdir(parents=True)
    assert home / "Applications" in cli._app_dirs()
    assert cli.detect_apps()["chatgpt"] is True


def test_setup_offers_an_app_it_did_not_find(home, monkeypatch):
    """Claude found, ChatGPT not: setup used to skip ChatGPT without asking."""
    monkeypatch.setattr(cli, "detect_apps", lambda: {"chatgpt": False, "claude": True})
    monkeypatch.setattr(cli, "check_apps", lambda apps: True)
    asked = []

    def fake_yes(prompt, default=True):
        asked.append((prompt, default))
        return "ChatGPT" in prompt
    monkeypatch.setattr(cli, "yes", fake_yes)
    a = cli.argparse.Namespace(root=str(home / "classes"), host=None, apps=None, no_token=True)
    cli.cmd_setup(a)
    assert ("Connect the toolkit to ChatGPT? (didn't find it on this computer)", False) in asked
    assert any("Claude" in p and d is True for p, d in asked)
    assert "[mcp_servers.canvas]" in (home / ".codex" / "config.toml").read_text()


def _fake_server(tmp_path, body):
    exe = tmp_path / "fake-mcp"
    exe.write_text("#!" + cli.sys.executable + "\n" + body)
    exe.chmod(0o755)
    return str(exe)


ANSWERS = r'''
import json, sys
for line in sys.stdin:
    m = json.loads(line)
    if m.get("id") == 1:
        print(json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}), flush=True)
    if m.get("id") == 2:
        print(json.dumps({"jsonrpc": "2.0", "id": 2,
                          "result": {"tools": [{"name": "a"}, {"name": "b"}]}}), flush=True)
'''


def test_probe_counts_tools(tmp_path):
    ok, detail = cli.probe_server(_fake_server(tmp_path, ANSWERS), [], timeout=10)
    assert ok and detail == "2 tools"


def test_probe_reports_a_crash(tmp_path):
    exe = _fake_server(tmp_path, "import sys\nsys.exit('no module named mcp')\n")
    ok, detail = cli.probe_server(exe, [], timeout=10)
    assert not ok and "no module named mcp" in detail


def test_probe_reports_missing_command(tmp_path):
    ok, detail = cli.probe_server(str(tmp_path / "nope"), [], timeout=5)
    assert not ok and "couldn't start" in detail


def test_check_flags_missing_chatgpt_entry(home, capsys):
    assert cli.check_apps(["chatgpt"]) is False
    assert "canvas-toolkit register chatgpt" in capsys.readouterr().out


def test_check_flags_it_allowlist_without_canvas(home, monkeypatch, capsys):
    pytest.importorskip("tomllib")
    cli.register_chatgpt(home / "classes")
    monkeypatch.setattr(cli, "probe_server", lambda *a, **k: (True, "35 tools"))
    monkeypatch.setattr(cli, "managed_mcp_rules",
                        lambda: [("/etc/codex/requirements.toml",
                                  "allows only these MCP servers: other")])
    assert cli.check_apps(["chatgpt"]) is False
    out = capsys.readouterr().out
    assert "35 tools" in out and "Ask IT" in out
