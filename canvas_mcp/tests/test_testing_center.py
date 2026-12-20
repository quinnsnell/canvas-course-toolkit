"""upload_testing_center_scores: parse a Testing Center report, match the
roster, preview, and post only with confirm=True. No real Canvas calls."""
from __future__ import annotations

import pytest

HEADER = "Name,BYU ID,Net ID,Section #,CS 270 Final Exam - Score (0),Percent,Elapsed Time (mins)\n"

ROWS = [
    "\"Cougar, Cosmo\",123-45-6789,cosmo1,001,88,88%,95",       # Net ID match
    "\"Lovelace, Ada\",987654321,wrongnet,001,92.5,92.5%,80",   # BYU ID fallback
    "\"Hopper, Grace B\",,,002,75,75%,110",                     # name fallback
    "\"Nobody, Mystery\",,ghost,002,60,60%,30",                 # unmatched
    "\"Turing, Alan\",111111111,aturing,001,,,",                # no score
    "\"Knuth, Don\",222222222,dknuth,001,abs,,",                # bad score
]

ENROLLMENTS = [
    {"user_id": 1, "user": {"name": "Cosmo Cougar", "sortable_name": "Cougar, Cosmo",
                            "login_id": "Cosmo1", "sis_user_id": "123456789"}},
    {"user_id": 2, "user": {"name": "Ada Lovelace", "sortable_name": "Lovelace, Ada",
                            "login_id": "ada", "sis_user_id": "987654321"}},
    {"user_id": 3, "user": {"name": "Grace Brewster Hopper", "sortable_name": "Hopper, Grace Brewster",
                            "login_id": "ghopper", "sis_user_id": "333333333"}},
    {"user_id": 4, "user": {"name": "Alan Turing", "sortable_name": "Turing, Alan",
                            "login_id": "aturing", "sis_user_id": "111111111"}},
    {"user_id": 5, "user": {"name": "Don Knuth", "sortable_name": "Knuth, Don",
                            "login_id": "dknuth", "sis_user_id": "222222222"}},
]

ASSIGNMENTS = [
    {"id": 900, "name": "Final Exam", "points_possible": 100, "published": True},
    {"id": 901, "name": "Midterm Exam", "points_possible": 100, "published": True},
]


@pytest.fixture
def canvas(server, monkeypatch, tmp_path):
    state = {"subs": [], "posts": [], "gets": 0}

    def fake_paginate(path, host=None, token=None):
        if "/enrollments" in path:
            return ENROLLMENTS
        if "/submissions" in path:
            return state["subs"]
        if "/assignments" in path:
            return ASSIGNMENTS
        raise AssertionError(path)

    def fake_api(method, path, body=None, host=None, token=None):
        if method == "POST":
            state["posts"].append((path, body))
            return {"id": 7, "workflow_state": "queued",
                    "url": "https://byu.instructure.com/api/v1/progress/7"}, {}
        state["gets"] += 1
        return {"id": 7, "workflow_state": "completed"}, {}

    monkeypatch.setattr(server, "paginate", fake_paginate)
    monkeypatch.setattr(server, "api", fake_api)
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)
    csv = tmp_path / "final.csv"
    csv.write_text(HEADER + "\n".join(ROWS) + "\n", encoding="utf-8")
    state["csv"] = str(csv)
    return state


def test_dry_run_matches_and_posts_nothing(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"])
    assert out["mode"] == "dry-run"
    assert out["assignment"]["id"] == 900          # found from "CS 270 Final Exam"
    assert out["matched_by"] == {"net_id": 1, "byu_id": 1, "name": 1}
    assert out["unmatched"] == 1
    assert out["rows_without_score"] == 1
    assert out["rows_with_bad_score"] == 1
    assert out["would_post"] == 3
    assert out["roster_students_without_score"] == 2
    assert "details" not in out                    # no PII by default
    assert canvas["posts"] == []


def test_include_names_lists_who_did_not_match(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], include_names=True)
    d = out["details"]
    assert [u["name"] for u in d["unmatched"]] == ["Nobody, Mystery"]
    assert [b["name"] for b in d["bad_scores"]] == ["Knuth, Don"]
    assert [m["canvas_name"] for m in d["matched_by_name"]] == ["Hopper, Grace Brewster"]
    assert sorted(d["roster_without_score"]) == ["Knuth, Don", "Turing, Alan"]


def test_confirm_posts_matched_scores_only(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], confirm=True)
    assert out["mode"] == "posted" and out["posted"] == 3
    assert out["progress"]["state"] == "completed"
    [(path, body)] = canvas["posts"]
    assert path.endswith("/assignments/900/submissions/update_grades")
    assert body == {"grade_data": {
        "1": {"posted_grade": "88"},
        "2": {"posted_grade": "92.5"},
        "3": {"posted_grade": "75"},
    }}


def test_existing_grades_kept_unless_overwrite(server, canvas):
    canvas["subs"] = [{"user_id": 1, "score": 88.0}, {"user_id": 2, "score": 50.0}]
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], confirm=True)
    assert out["already_same"] == 1 and out["kept_existing_grade"] == 1
    assert canvas["posts"][0][1]["grade_data"] == {"3": {"posted_grade": "75"}}

    canvas["posts"].clear()
    server.upload_testing_center_scores(csv_path=canvas["csv"], confirm=True, overwrite=True)
    assert set(canvas["posts"][0][1]["grade_data"]) == {"2", "3"}


def test_explicit_assignment_and_ambiguous_name(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="901")
    assert out["assignment"]["name"] == "Midterm Exam"
    with pytest.raises(RuntimeError, match="2 assignments match"):
        server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="Exam")


def test_conflicting_duplicate_rows_are_not_posted(server, canvas, tmp_path):
    csv = tmp_path / "dup.csv"
    csv.write_text(HEADER + "\"Cougar, Cosmo\",,cosmo1,001,88,,\n"
                   "\"Cougar, Cosmo\",,cosmo1,001,91,,\n", encoding="utf-8")
    out = server.upload_testing_center_scores(csv_path=str(csv), confirm=True)
    assert out["conflicting_duplicates"] == 2
    assert out["mode"] == "nothing to post" and canvas["posts"] == []


def test_scores_above_points_possible_warn(server, canvas, tmp_path):
    csv = tmp_path / "hi.csv"
    csv.write_text(HEADER + "\"Cougar, Cosmo\",,cosmo1,001,105,,\n", encoding="utf-8")
    out = server.upload_testing_center_scores(csv_path=str(csv))
    assert out["above_points_possible"] == 1
    assert any("exceed" in w for w in out["warnings"])
