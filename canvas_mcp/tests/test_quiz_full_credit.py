"""full_credit_for_attempted_quizzes: pick quizzes explicitly, preview by
default, raise only attempted scores above 0, each to its own points,
and post only with confirm=True. No real Canvas calls."""
from __future__ import annotations

import pytest

CLASSIC = {"submission_types": ["online_quiz"], "quiz_id": 1}
NEWQ = {"submission_types": ["external_tool"], "is_quiz_assignment": True}

GROUPS = [
    {"id": 10, "name": "Reading Quizzes", "assignments": [
        {"id": 501, "name": "Quiz 1", "points_possible": 10, "published": True, **CLASSIC},
        {"id": 502, "name": "Quiz 2", "points_possible": 25, "published": True, **NEWQ},
        {"id": 503, "name": "Quiz 2 Retake", "points_possible": 5, "published": True, **CLASSIC},
    ]},
    {"id": 11, "name": "Labs", "assignments": [
        {"id": 601, "name": "Lab Quiz Writeup", "points_possible": 50, "published": True,
         "submission_types": ["online_upload"]},
    ]},
    {"id": 12, "name": "Exams", "assignments": [
        {"id": 701, "name": "Midterm", "points_possible": 100, "published": True, **CLASSIC},
    ]},
]

ENROLLMENTS = [{"user_id": i, "user": {"name": n, "sortable_name": n}}
               for i, n in [(1, "Ann"), (2, "Bob"), (3, "Cy"), (4, "Di"),
                            (5, "Ed"), (6, "Flo"), (7, "Gus")]]

T = "2026-11-01T10:00:00Z"
SUBS = {
    501: [
        {"user_id": 1, "score": 7.0, "submitted_at": T, "workflow_state": "graded"},  # raise
        {"user_id": 2, "score": 10.0, "submitted_at": T, "workflow_state": "graded"},  # full
        {"user_id": 3, "score": 0.0, "submitted_at": T, "workflow_state": "graded"},   # zero
        {"user_id": 4, "score": None, "workflow_state": "unsubmitted"},               # missing
        {"user_id": 5, "score": None, "excused": True, "workflow_state": "graded"},   # excused
        {"user_id": 6, "score": 4.0, "submitted_at": None, "workflow_state": "graded"},  # no attempt
        {"user_id": 99, "score": 3.0, "submitted_at": T, "workflow_state": "graded"},  # not active
        # 7: no submission object at all -> did not take
    ],
    502: [
        {"user_id": 1, "score": 0.5, "submitted_at": T, "workflow_state": "graded"},   # raise
        {"user_id": 2, "score": 12.0, "submitted_at": T, "workflow_state": "pending_review"},
        {"user_id": 3, "score": None, "submitted_at": T, "workflow_state": "submitted"},
    ],
    503: [],
    701: [{"user_id": 1, "score": 50.0, "submitted_at": T, "workflow_state": "graded"}],
}


@pytest.fixture
def canvas(server, monkeypatch):
    state = {"posts": [], "subs": {k: list(v) for k, v in SUBS.items()}}

    def fake_paginate(path, host=None, token=None):
        if "/assignment_groups" in path:
            return GROUPS
        if "/enrollments" in path:
            return ENROLLMENTS
        if "/submissions" in path:
            aid = int(path.split("/assignments/")[1].split("/")[0])
            return state["subs"][aid]
        raise AssertionError(path)

    def fake_api(method, path, body=None, host=None, token=None):
        if method == "POST":
            state["posts"].append((path, body))
            return {"id": 7, "workflow_state": "queued",
                    "url": "https://byu.instructure.com/api/v1/progress/7"}, {}
        return {"id": 7, "workflow_state": "completed"}, {}

    monkeypatch.setattr(server, "paginate", fake_paginate)
    monkeypatch.setattr(server, "api", fake_api)
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)
    return state


def run(server, **kw):
    return server.full_credit_for_attempted_quizzes(**kw)


# --- choosing quizzes ----------------------------------------------------

def test_quizzes_are_required_and_candidates_are_quizzes_only(server, canvas):
    out = run(server, confirm=True)
    assert out["mode"] == "choose quizzes"
    assert [c["id"] for c in out["candidates"]] == [501, 502, 503, 701]
    assert canvas["posts"] == []


def test_ambiguous_name_lists_candidates(server, canvas):
    out = run(server, quizzes=["quiz 2 r", "Quiz"], confirm=True)
    assert out["mode"] == "choose quizzes"
    assert out["resolved"][0]["id"] == 503
    [p] = out["problems"]
    assert p["asked_for"] == "Quiz" and {c["id"] for c in p["candidates"]} == {501, 502, 503}
    assert canvas["posts"] == []


def test_exact_name_wins_over_longer_names(server, canvas):
    out = run(server, quizzes=["quiz 2"])
    assert [q["id"] for q in out["quizzes"]] == [502]


def test_non_quiz_id_is_refused(server, canvas):
    out = run(server, quizzes=["601"], confirm=True)
    assert out["mode"] == "choose quizzes"
    assert "not a quiz" in out["problems"][0]["reason"]
    assert canvas["posts"] == []


def test_group_takes_every_quiz_in_it(server, canvas):
    out = run(server, assignment_group="reading")
    assert [q["id"] for q in out["quizzes"]] == [501, 502, 503]


def test_unknown_group_lists_groups(server, canvas):
    out = run(server, assignment_group="Homework")
    assert out["mode"] == "choose quizzes"
    names = [g["name"] for g in out["problems"][0]["group_candidates"]]
    assert names == ["Reading Quizzes", "Labs", "Exams"]


# --- preview -------------------------------------------------------------

def test_preview_is_default_and_counts_per_quiz(server, canvas):
    out = run(server, quizzes=["501", "Quiz 2"])
    assert out["mode"] == "preview" and canvas["posts"] == []
    q1, q2 = out["quizzes"]
    assert q1["points_possible"] == 10 and q2["points_possible"] == 25
    assert q1["would_raise_to_full"] == 1
    assert q1["already_full"] == 1
    assert q1["scored_zero"] == 1
    assert q1["did_not_take"] == 2            # user 4 unsubmitted, user 7 no submission
    assert q1["excused"] == 1
    assert q1["grade_without_attempt"] == 1   # left alone
    assert q2["would_raise_to_full"] == 2     # 0.5 and a pending_review 12
    assert q2["submitted_not_scored_yet"] == 1
    assert q2["raised_with_questions_still_to_grade"] == 1
    assert out["totals"] == {"quizzes": 2, "grades_to_raise": 3, "students_affected": 2}
    assert "details" not in out


def test_include_names(server, canvas):
    out = run(server, quizzes=["501"], include_names=True)
    d = out["details"]["Quiz 1"]
    assert d["would_raise"] == [{"name": "Ann", "current": 7.0, "new": 10.0}]
    assert d["scored_zero"] == ["Cy"]
    assert sorted(d["did_not_take"]) == ["Di", "Gus"]


def test_nothing_to_change(server, canvas):
    out = run(server, quizzes=["503"], confirm=True)
    assert out["mode"] == "nothing to change" and canvas["posts"] == []


# --- posting -------------------------------------------------------------

def test_confirm_posts_each_quiz_at_its_own_points(server, canvas):
    out = run(server, quizzes=["Quiz 1", "502", "Midterm"], confirm=True)
    assert out["mode"] == "posted"
    posts = dict(canvas["posts"])
    assert posts["/courses/38965/assignments/501/submissions/update_grades"] == {
        "grade_data": {"1": {"posted_grade": "10"}}}
    assert posts["/courses/38965/assignments/502/submissions/update_grades"] == {
        "grade_data": {"1": {"posted_grade": "25"}, "2": {"posted_grade": "25"}}}
    assert posts["/courses/38965/assignments/701/submissions/update_grades"] == {
        "grade_data": {"1": {"posted_grade": "100"}}}
    assert out["result"]["posted"] == 4
    # zero, missing, excused, no-attempt and inactive students never posted
    for _, body in canvas["posts"]:
        assert set(body["grade_data"]) <= {"1", "2"}


def test_late_deduction_and_entered_score(server, canvas):
    canvas["subs"][501] = [
        {"user_id": 1, "score": 9.0, "entered_score": 10.0, "points_deducted": 1.0,
         "submitted_at": T, "workflow_state": "graded"},           # already entered full
        {"user_id": 2, "score": 5.0, "entered_score": 6.0, "points_deducted": 1.0,
         "submitted_at": T, "workflow_state": "graded"},           # raised, warn late
    ]
    out = run(server, quizzes=["501"])
    q = out["quizzes"][0]
    assert q["already_full"] == 1 and q["would_raise_to_full"] == 1
    assert any("late" in w for w in out["warnings"])


def test_open_quiz_warns(server, canvas, monkeypatch):
    import copy
    g = copy.deepcopy(GROUPS)
    g[0]["assignments"][0]["due_at"] = "2999-01-01T00:00:00Z"
    real = server.paginate
    monkeypatch.setattr(server, "paginate",
                        lambda p, **k: g if "/assignment_groups" in p else real(p, **k))
    out = run(server, quizzes=["501"])
    assert any("still open" in w for w in out["warnings"])
