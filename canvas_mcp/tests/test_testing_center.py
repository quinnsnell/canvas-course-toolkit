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
    "\"Knuth, Don\",222222222,dknuth,001,abs,,",                # invalid score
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
    {"id": 900, "name": "Final", "points_possible": 100, "published": True},
    {"id": 901, "name": "Final Project", "points_possible": 50, "published": True},
    {"id": 902, "name": "Midterm Exam", "points_possible": 100, "published": True},
    {"id": 903, "name": "Midterm Exam Retake", "points_possible": 100, "published": True},
    {"id": 904, "name": "Quiz 3", "points_possible": 60, "published": True},
]


@pytest.fixture
def canvas(server, monkeypatch, tmp_path):
    state = {"subs": [], "posts": []}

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
        return {"id": 7, "workflow_state": "completed"}, {}

    monkeypatch.setattr(server, "paginate", fake_paginate)
    monkeypatch.setattr(server, "api", fake_api)
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)
    csv = tmp_path / "CS270 Final Exam.csv"
    csv.write_text(HEADER + "\n".join(ROWS) + "\n", encoding="utf-8")
    state["csv"] = str(csv)
    state["dir"] = tmp_path
    return state


def write(dirpath, name, body):
    p = dirpath / name
    p.write_text(HEADER + body, encoding="utf-8")
    return str(p)


# --- assignment choice -------------------------------------------------

def test_assignment_is_required_not_inferred(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="")
    assert out["mode"] == "choose assignment" and canvas["posts"] == []


def test_ambiguous_name_lists_candidates_with_ids_and_points(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="midterm",
                                              confirm=True)
    assert out["mode"] == "choose assignment"
    assert out["candidates"] == [
        {"id": 902, "name": "Midterm Exam", "points_possible": 100, "published": True},
        {"id": 903, "name": "Midterm Exam Retake", "points_possible": 100, "published": True},
    ]
    assert canvas["posts"] == []


def test_no_match_suggests_close_names(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"],
                                              assignment="CS 270 Final Exam")
    assert out["mode"] == "choose assignment"
    assert 900 in [c["id"] for c in out["candidates"]]


def test_exact_name_wins_and_notes_look_alikes(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="final")
    assert out["assignment"]["id"] == 900
    assert out["assignment"]["matched"] == "exact name"
    assert out["assignment"]["also_contains_the_name"] == ["Final Project"]


def test_assignment_by_id(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="902")
    assert out["assignment"]["name"] == "Midterm Exam"


# --- file ----------------------------------------------------------------

def test_missing_file_suggests_similar_and_uses_none(server, canvas):
    missing = canvas["dir"] / "CS270 Final.csv"
    with pytest.raises(RuntimeError) as e:
        server.upload_testing_center_scores(csv_path=str(missing), assignment="900")
    msg = str(e.value)
    assert str(missing) in msg and "CS270 Final Exam.csv" in msg
    assert canvas["posts"] == []


# --- preview -------------------------------------------------------------

def test_dry_run_preview_contents(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="900")
    assert out["mode"] == "dry-run"
    assert out["file"] == canvas["csv"]
    assert out["score_column"]["used"] == "CS 270 Final Exam - Score (0)"
    assert out["rows"] == {"in_file": 6, "with_score": 4, "blank_score": 1, "invalid_score": 1}
    assert out["matching"]["by"] == {"net_id": 1, "byu_id": 1, "name": 1}
    assert out["matching"]["unmatched_rows"] == 1
    assert out["matching"]["roster_students_without_score"] == 2
    assert out["would_post"] == 3
    assert out["score_summary"]["n"] == 3 and out["score_summary"]["max"] == 92.5
    assert "details" not in out                    # no PII by default
    assert canvas["posts"] == []


def test_score_zero_header_with_matching_percent_on_100_pt(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="Final")
    chk = out["score_check"]
    assert chk["header_points"] == 0 and chk["finding"] == "consistent"
    assert any("map directly to points" in n for n in chk["notes"])
    assert any("not a real point value" in n for n in chk["notes"])


def test_percentages_on_non_100_pt_assignment_warn(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="Quiz 3")
    assert out["score_check"]["finding"] == "scores are percentages"
    assert any("out of 60" in w for w in out["warnings"])


def test_several_score_columns_must_be_chosen(server, canvas):
    p = canvas["dir"] / "two.csv"
    p.write_text("Name,Net ID,Raw Score,Scaled Score,Percent\n\"A, B\",cosmo1,1,2,3\n")
    with pytest.raises(RuntimeError, match="2 score columns"):
        server.upload_testing_center_scores(csv_path=str(p), assignment="900")
    out = server.upload_testing_center_scores(csv_path=str(p), assignment="900",
                                              score_column="Scaled Score")
    assert out["score_column"]["chosen_by"] == "score_column argument"


def test_include_names_lists_who_did_not_match(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="900",
                                              include_names=True)
    d = out["details"]
    assert [u["name"] for u in d["unmatched"]] == ["Nobody, Mystery"]
    assert [b["name"] for b in d["invalid_scores"]] == ["Knuth, Don"]
    assert [m["canvas_name"] for m in d["matched_by_name"]] == ["Hopper, Grace Brewster"]
    assert sorted(d["roster_without_score"]) == ["Knuth, Don", "Turing, Alan"]


# --- posting -------------------------------------------------------------

def test_confirm_posts_and_reports_counts(server, canvas):
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="900",
                                              confirm=True)
    assert out["mode"] == "posted"
    r = out["result"]
    assert r["posted"] == 3 and r["skipped"] == 3
    assert r["skipped_by_reason"]["unmatched_rows"] == 1
    [(path, body)] = canvas["posts"]
    assert path.endswith("/assignments/900/submissions/update_grades")
    assert body == {"grade_data": {
        "1": {"posted_grade": "88"},
        "2": {"posted_grade": "92.5"},
        "3": {"posted_grade": "75"},
    }}


def test_existing_grades_kept_unless_overwrite(server, canvas):
    canvas["subs"] = [{"user_id": 1, "score": 88.0}, {"user_id": 2, "score": 50.0}]
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="900",
                                              confirm=True)
    assert out["existing_grades"]["already_same"] == 1
    assert out["existing_grades"]["kept_different"] == 1
    assert canvas["posts"][0][1]["grade_data"] == {"3": {"posted_grade": "75"}}

    canvas["posts"].clear()
    out = server.upload_testing_center_scores(csv_path=canvas["csv"], assignment="900",
                                              confirm=True, overwrite=True)
    assert set(canvas["posts"][0][1]["grade_data"]) == {"2", "3"}
    assert out["result"]["replaced_existing"] == 1


def test_duplicates(server, canvas):
    p = write(canvas["dir"], "dup.csv",
              "\"Cougar, Cosmo\",,cosmo1,001,88,,\n\"Cougar, Cosmo\",,cosmo1,001,91,,\n"
              "\"Lovelace, Ada\",,ada,001,70,,\n\"Lovelace, Ada\",,ada,001,70,,\n")
    out = server.upload_testing_center_scores(csv_path=p, assignment="900", confirm=True)
    assert out["matching"]["duplicate_rows_conflicting"] == 2
    assert out["matching"]["duplicate_rows_same_score"] == 1
    assert canvas["posts"][0][1]["grade_data"] == {"2": {"posted_grade": "70"}}


def test_scores_above_points_possible_warn(server, canvas):
    p = write(canvas["dir"], "hi.csv", "\"Cougar, Cosmo\",,cosmo1,001,105,105%,\n")
    out = server.upload_testing_center_scores(csv_path=p, assignment="900")
    assert out["above_points_possible"] == 1
    assert any("exceed" in w for w in out["warnings"])
