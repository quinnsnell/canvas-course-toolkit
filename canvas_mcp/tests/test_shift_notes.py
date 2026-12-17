"""shift_due_dates moves Class Planner notes along with the assignments."""
from __future__ import annotations

import pytest

SCHED = {
    "setup": {"startDate": "2027-01-04", "endDate": "2027-04-20",
              "classDays": ["MO", "WE"]},
    "items": {
        "a1": {"type": "assign", "canvasId": 501, "title": "Lab 1"},
        "a2": {"type": "assign", "canvasId": 502, "title": "Lab 2"},
        "n1": {"type": "rich", "html": "<p><strong>Read</strong> chapter 3</p>"},
        "n2": {"type": "rich", "html": "<ul><li>Bring laptops</li><li>See <a href=\"https://x.org\">x</a></li></ul>"},
        "n3": {"type": "rich", "html": "<p>Stays put</p>"},
    },
    "schedule": {
        "2027-01-11": ["n1", "a1", "n2"],
        "2027-01-13": ["a2", "n3"],
    },
    "inboxApplied": ["old"],
}

ASSNS = [
    {"id": 501, "name": "Lab 1", "due_at": "2027-01-12T06:59:00Z"},
    {"id": 502, "name": "Lab 2", "due_at": "2027-01-14T06:59:00Z"},
]


@pytest.fixture
def planner(server, monkeypatch):
    state = {"inbox": {"version": 1, "notes": [
        {"id": "old", "date": "2027-01-11", "text": "already placed"},
        {"id": "q1", "date": "2027-01-11", "text": "queued note", "position": "end"},
    ]}, "uploads": []}
    monkeypatch.setattr(server, "paginate", lambda path, host=None, token=None: ASSNS)
    monkeypatch.setattr(server, "_planner_download_json",
                        lambda cid, name: SCHED if name == server.PLANNER_SCHEDULE_FILE else state["inbox"])
    monkeypatch.setattr(server, "_planner_upload_json",
                        lambda cid, name, data: state["uploads"].append((name, data)) or {})
    return state


def test_dry_run_lists_notes_on_shifted_days(server, planner):
    out = server.shift_due_dates(days=2, assignment_ids=[501], course_id=38965)
    moves = out["planner_notes"]["would_move"]
    assert [(m.get("note_id") or m.get("queued_id"), m["from"], m["to"]) for m in moves] == [
        ("n1", "2027-01-11", "2027-01-13"),
        ("n2", "2027-01-11", "2027-01-13"),
        ("q1", "2027-01-11", "2027-01-13"),
    ]
    assert planner["uploads"] == []


def test_apply_queues_delete_and_copy(server, planner):
    out = server.shift_due_dates(days=2, assignment_ids=[501], course_id=38965, confirm=True)
    assert out["success_count"] == 1
    assert len(out["planner_notes"]["moved"]) == 3
    [(name, inbox)] = planner["uploads"]
    assert name == server.PLANNER_INBOX_FILE
    notes = inbox["notes"]
    assert all(n["id"] != "old" for n in notes)          # applied ones pruned
    assert next(n for n in notes if n["id"] == "q1")["date"] == "2027-01-13"
    deletes = [n for n in notes if n.get("op") == "delete"]
    assert {d["item_id"] for d in deletes} == {"n1", "n2"}
    assert deletes[0]["expect_html"] == SCHED["items"]["n1"]["html"]
    adds = [n for n in notes if n.get("op", "add") == "add" and n["id"] != "q1"]
    assert [(a["date"], a["position"], a["text"]) for a in adds] == [
        ("2027-01-13", "start", "**Read** chapter 3"),
        ("2027-01-13", "end", "- Bring laptops\n- See [x](https://x.org)"),
    ]


def test_whole_course_shift_moves_notes_on_every_assignment_day(server, planner):
    out = server.shift_due_dates(days=-1, course_id=38965)
    ids = {m.get("note_id") or m.get("queued_id") for m in out["planner_notes"]["would_move"]}
    assert ids == {"n1", "n2", "n3", "q1"}


def test_move_notes_false_leaves_planner_alone(server, planner):
    out = server.shift_due_dates(days=2, course_id=38965, confirm=True, move_notes=False)
    assert "planner_notes" not in out
    assert planner["uploads"] == []


def test_no_planner_does_not_block_shift(server, monkeypatch):
    monkeypatch.setattr(server, "paginate", lambda path, host=None, token=None: ASSNS)
    monkeypatch.setattr(server, "_planner_download_json", lambda cid, name: None)
    out = server.shift_due_dates(days=2, course_id=38965, confirm=True)
    assert out["success_count"] == 2
    assert "skipped" in out["planner_notes"]


def test_planner_error_does_not_block_shift(server, monkeypatch):
    def boom(cid, name):
        raise RuntimeError("files API down")
    monkeypatch.setattr(server, "paginate", lambda path, host=None, token=None: ASSNS)
    monkeypatch.setattr(server, "_planner_download_json", boom)
    out = server.shift_due_dates(days=2, course_id=38965, confirm=True)
    assert out["success_count"] == 2
    assert "files API down" in out["planner_notes"]["skipped"]
