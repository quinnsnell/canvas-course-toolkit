#!/usr/bin/env python3
"""Extract a single quiz from a Learning Suite Canvas Cartridge export
and import it into Canvas via the Content Migrations API.

Learning Suite's export is a Canvas-native cartridge (uses the
canvas.instructure.com/xsd/cccv1p0 schema on assessment_meta.xml and
carries a course_settings/canvas_export.txt marker), so Canvas can
import it directly with migration_type=canvas_cartridge_importer.

The script trims the source cartridge down to a single quiz, uploads
that mini-cartridge to Canvas, and polls until the migration finishes.

Usage:
    python3 push_quiz_to_canvas.py --list
    python3 push_quiz_to_canvas.py --quiz "AI Policy"
    python3 push_quiz_to_canvas.py --quiz YNV1R5K --dry-run
"""

import argparse
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# Learning Suite double-encodes named HTML entities on export
# (`&amp;rsquo;` instead of `&rsquo;`), so the entities show up as literal
# text in Canvas instead of rendering as the intended character.
# We strip one layer of encoding on the way into the mini-cartridge.
DOUBLE_ENCODED_ENTITY = re.compile(rb"&amp;([a-zA-Z]+|#\d+);")


def fix_double_encoded_entities(data):
    return DOUBLE_ENCODED_ENTITY.sub(rb"&\1;", data)

from push_to_canvas import HERE, ROOT, canvas_request
from _common import (load_env, add_course_arg, set_course_dir, class_yaml_path,
                     resolve_class_time)

# Where the Learning Suite cartridge was unzipped. Set from --export-root at
# runtime. Default assumes the archive sits outside the repo:
#   <repo>/../_archive/ls-exports/<cartridge folder>
DEFAULT_EXPORT_ROOT = (
    ROOT.parent / "_archive" / "ls-exports"
    / "LS Course Export (C S 270 - Intro to Machine Learning) - August 28 2026 4_28 pm"
)
EXPORT_ROOT = DEFAULT_EXPORT_ROOT
CCP_NS = "http://www.imsglobal.org/xsd/imsccv1p1/imscp_v1p1"


def list_quizzes():
    """Return a list of (quiz_id, folder_name, display_title) tuples."""
    quizzes = []
    for entry in sorted((EXPORT_ROOT / "exams").iterdir()):
        if not entry.is_dir():
            continue
        parts = entry.name.split("__", 1)
        if len(parts) != 2:
            continue
        quiz_id, name_part = parts
        display_title = name_part.replace("_", " ")
        quizzes.append((quiz_id, entry.name, display_title))
    return quizzes


def read_class_date(quiz_folder, tz_name):
    """Return the date (in tz_name) from the LS export's due_at Unix timestamp,
    or None if not present."""
    meta = EXPORT_ROOT / "exams" / quiz_folder / "assessment_meta.xml"
    m = re.search(r"<due_at>(\d+)</due_at>", meta.read_text())
    if not m:
        return None
    ts = int(m.group(1))
    return datetime.fromtimestamp(ts, tz=ZoneInfo(tz_name)).date()


def build_window(class_date, class_time, tz_name):
    """Return (unlock_iso, lock_iso) UTC-Z timestamps for class_date + class_time."""
    tz = ZoneInfo(tz_name)
    start_str, end_str = class_time.split("-")
    start = datetime.strptime(start_str.strip(), "%H:%M").time()
    end = datetime.strptime(end_str.strip(), "%H:%M").time()
    unlock = datetime.combine(class_date, start, tzinfo=tz).astimezone(timezone.utc)
    lock = datetime.combine(class_date, end, tzinfo=tz).astimezone(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return unlock.strftime(fmt), lock.strftime(fmt)


def find_quiz(query):
    """Match a quiz by id or by case-insensitive substring of the display title."""
    quizzes = list_quizzes()
    q = query.lower()
    exact_id = [row for row in quizzes if row[0] == query]
    if exact_id:
        return exact_id[0]
    exact_title = [row for row in quizzes if row[2].lower() == q]
    if exact_title:
        return exact_title[0]
    partial = [row for row in quizzes if q in row[2].lower()]
    if len(partial) == 1:
        return partial[0]
    if not partial:
        sys.exit(f"No quiz matches '{query}'. Try --list to see available quizzes.")
    matches = ", ".join(f"'{row[2]}'" for row in partial)
    sys.exit(f"Multiple quizzes match '{query}': {matches}. Be more specific.")


def trim_manifest(source_manifest, keep_ids):
    """Load the full imsmanifest.xml and return XML bytes for a manifest
    containing only the resources whose identifier is in keep_ids
    (plus the canvas_export_flag)."""
    for prefix, uri in (
        ("", CCP_NS),
        ("lom", "http://ltsc.ieee.org/xsd/imsccv1p1/LOM/resource"),
        ("lomimscc", "http://ltsc.ieee.org/xsd/imsccv1p1/LOM/manifest"),
        ("xsi", "http://www.w3.org/2001/XMLSchema-instance"),
    ):
        ET.register_namespace(prefix, uri)
    tree = ET.parse(source_manifest)
    root = tree.getroot()
    resources = root.find(f"{{{CCP_NS}}}resources")
    for res in list(resources):
        ident = res.get("identifier")
        if ident == "canvas_export_flag":
            continue
        if ident in keep_ids:
            continue
        resources.remove(res)
    buf = io.BytesIO()
    tree.write(buf, xml_declaration=True, encoding="UTF-8")
    return buf.getvalue()


def _add_file(zf, src, arcname):
    """Write src into the zip, stripping LS double-encoded HTML entities."""
    data = src.read_bytes()
    zf.writestr(arcname, fix_double_encoded_entities(data))


def build_mini_cartridge(quiz_id, quiz_folder, output_zip):
    """Assemble a .imscc zip containing just one quiz."""
    keep_ids = {quiz_id, f"{quiz_id}-dep0"}
    trimmed_manifest = trim_manifest(EXPORT_ROOT / "imsmanifest.xml", keep_ids)

    with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("imsmanifest.xml", fix_double_encoded_entities(trimmed_manifest))
        for name in ("canvas_export.txt", "assignment_groups.xml"):
            _add_file(zf, EXPORT_ROOT / "course_settings" / name, f"course_settings/{name}")
        exam_dir = EXPORT_ROOT / "exams" / quiz_folder
        for src in exam_dir.iterdir():
            if src.is_file():
                _add_file(zf, src, f"exams/{quiz_folder}/{src.name}")
        qti_src = EXPORT_ROOT / "non_cc_assessments" / f"{quiz_id}.xml.qti"
        _add_file(zf, qti_src, f"non_cc_assessments/{qti_src.name}")


def multipart_upload(url, params, file_path):
    """POST a file to Canvas's returned upload URL. This URL is Instructure
    infra, not the REST API — auth is baked into `params`, so we do NOT
    send the Bearer token here."""
    boundary = f"----canvas-upload-{uuid.uuid4().hex}"
    lines = []
    for k, v in params.items():
        lines.append(f"--{boundary}".encode())
        lines.append(f'Content-Disposition: form-data; name="{k}"'.encode())
        lines.append(b"")
        lines.append(str(v).encode())
    file_name = os.path.basename(file_path)
    lines.append(f"--{boundary}".encode())
    lines.append(
        f'Content-Disposition: form-data; name="file"; filename="{file_name}"'.encode()
    )
    lines.append(b"Content-Type: application/zip")
    lines.append(b"")
    with open(file_path, "rb") as f:
        lines.append(f.read())
    lines.append(f"--{boundary}--".encode())
    lines.append(b"")
    body = b"\r\n".join(lines)

    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        sys.exit(f"File upload failed: {e.code} {e.reason}\n{detail}")


def poll_progress(host, token, progress_url, timeout=180):
    """Wait for a Canvas Progress object to reach a terminal state."""
    api_marker = "/api/v1"
    idx = progress_url.find(api_marker)
    if idx < 0:
        sys.exit(f"Cannot parse progress URL: {progress_url}")
    path = progress_url[idx + len(api_marker):]
    started = time.time()
    last_state = None
    while True:
        prog = canvas_request("GET", host, token, path)
        state = prog.get("workflow_state")
        if state != last_state:
            print(f"    migration state: {state}")
            last_state = state
        if state == "completed":
            return prog
        if state == "failed":
            sys.exit(f"Migration failed: {prog.get('message')}")
        if time.time() - started > timeout:
            sys.exit(f"Timed out waiting for migration after {timeout}s (last state: {state})")
        time.sleep(3)


def find_imported_quiz(host, token, course_id, title):
    """Search Canvas for a quiz whose title matches the imported one."""
    path = f"/courses/{course_id}/quizzes?search_term={urllib.parse.quote(title)}"
    hits = canvas_request("GET", host, token, path)
    for row in hits:
        if row.get("title") == title:
            return row
    return hits[0] if hits else None


def find_assignment_group(host, token, course_id, group_name):
    """Return the assignment group whose name matches, or None."""
    groups = canvas_request(
        "GET", host, token, f"/courses/{course_id}/assignment_groups?per_page=100"
    )
    for g in groups:
        if g.get("name") == group_name:
            return g
    return None


def move_assignment_to_group(host, token, course_id, assignment_id, group_id):
    payload = {"assignment": {"assignment_group_id": group_id}}
    return canvas_request(
        "PUT", host, token,
        f"/courses/{course_id}/assignments/{assignment_id}",
        body=payload,
    )


# AI Policy: hand-edited (feedback, Q7 rewritten as MC, expanded FIB answers)
# and lives in Exams — do NOT touch in --all mode.
# Midterm Programming Learning Suite Exam: named after the old LMS, dated on
# a Monday (not a class day); if it's still relevant it should be imported
# individually into Exams, not swept into the in-class Quiz group.
BULK_SKIP_TITLES = {"AI Policy", "Midterm Programming Learning Suite Exam"}


def import_one_quiz(args, quiz_id, quiz_folder, quiz_title, host, token, course_id):
    """Run the full import pipeline for a single quiz. Returns True on success,
    False if the quiz didn't materialize post-migration. May raise SystemExit
    on lower-level errors."""
    print(f"\n=== {quiz_title} ({quiz_id}) ===")

    unlock_at, lock_at = args.unlock_at, args.lock_at
    if args.auto_schedule and not (unlock_at or lock_at):
        class_date = read_class_date(quiz_folder, args.class_tz)
        if class_date:
            unlock_at, lock_at = build_window(class_date, args.class_time, args.class_tz)
            print(f"Auto-scheduled: {class_date} {args.class_time} {args.class_tz}")
            print(f"  unlock_at={unlock_at}  lock_at={lock_at}")
        else:
            print("--auto-schedule requested but export has no due_at; leaving unset.")

    cartridge_path = HERE / f"_mini_cartridge_{quiz_id}.imscc"
    build_mini_cartridge(quiz_id, quiz_folder, cartridge_path)
    print(f"Built mini-cartridge: {cartridge_path.stat().st_size} bytes")

    if args.dry_run:
        print("Dry run: skipping upload.")
        return False

    if args.replace:
        existing = find_imported_quiz(host, token, course_id, quiz_title)
        if existing and existing.get("id"):
            print(f"  --replace: deleting existing quiz id={existing['id']}")
            canvas_request(
                "DELETE", host, token, f"/courses/{course_id}/quizzes/{existing['id']}"
            )

    print(f"Starting content migration...")
    create_payload = {
        "migration_type": "canvas_cartridge_importer",
        "pre_attachment": {
            "name": cartridge_path.name,
            "size": cartridge_path.stat().st_size,
        },
    }
    resp = canvas_request(
        "POST", host, token, f"/courses/{course_id}/content_migrations", body=create_payload
    )
    upload_url = resp["pre_attachment"]["upload_url"]
    upload_params = resp["pre_attachment"]["upload_params"]
    progress_url = resp.get("progress_url")

    print("  uploading...")
    multipart_upload(upload_url, upload_params, cartridge_path)

    if progress_url:
        print("  waiting for import...")
        poll_progress(host, token, progress_url)

    imported = find_imported_quiz(host, token, course_id, quiz_title)
    if not imported:
        print("WARNING: migration completed but quiz not found by search.")
        if not args.keep_cartridge:
            cartridge_path.unlink()
        return False
    print(f"Imported: {imported.get('html_url')}")

    # Wait for Canvas to create the linked Assignment (async, can take >30s
    # under bulk-import load). Skip group move and orphan cleanup if the
    # assignment never appears — safer to leave state alone than to delete
    # something Canvas is still processing.
    real_aid = None
    for _ in range(30):  # up to 90s
        fresh = canvas_request(
            "GET", host, token, f"/courses/{course_id}/quizzes/{imported['id']}"
        )
        real_aid = fresh.get("assignment_id")
        if real_aid:
            break
        time.sleep(3)

    if not real_aid:
        print("WARNING: no linked assignment after 90s. Move to group and orphan "
              "cleanup skipped. Re-run --replace or fix manually.")
    else:
        if args.group:
            target = find_assignment_group(host, token, course_id, args.group)
            if not target:
                print(f"WARNING: assignment group '{args.group}' not found.")
            else:
                move_assignment_to_group(host, token, course_id, real_aid, target["id"])
                print(f"Moved into '{target['name']}'.")

        sibs = canvas_request(
            "GET", host, token,
            f"/courses/{course_id}/assignments"
            f"?search_term={urllib.parse.quote(quiz_title)}&per_page=100",
        )
        for a in sibs:
            if a.get("name") != quiz_title:
                continue
            if a.get("id") == real_aid:
                continue
            if a.get("quiz_id"):
                continue
            canvas_request(
                "DELETE", host, token, f"/courses/{course_id}/assignments/{a['id']}"
            )
            print(f"  cleaned up orphan assignment id={a['id']}")

    access_code = args.access_code
    if access_code == "auto" or (access_code is None and args.auto_access_code):
        access_code = "Q-" + quiz_title.replace(" ", "")

    quiz_updates = {}
    if access_code:
        quiz_updates["access_code"] = access_code
    if unlock_at:
        quiz_updates["unlock_at"] = unlock_at
    if lock_at:
        quiz_updates["lock_at"] = lock_at
        quiz_updates["due_at"] = lock_at

    if quiz_updates:
        canvas_request(
            "PUT", host, token,
            f"/courses/{course_id}/quizzes/{imported['id']}",
            body={"quiz": quiz_updates},
        )
        summary = ", ".join(f"{k}={v!r}" for k, v in quiz_updates.items())
        print(f"Set: {summary}")

    if not args.keep_cartridge:
        cartridge_path.unlink()

    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    add_course_arg(parser)
    parser.add_argument("--list", action="store_true", help="List available quizzes and exit.")
    parser.add_argument("--quiz", help="Quiz id (e.g. YNV1R5K) or a substring of the title.")
    parser.add_argument(
        "--all", action="store_true",
        help=f"Import every quiz in the export except {sorted(BULK_SKIP_TITLES)} "
             "(which are hand-edited and live in different groups). Uses the same "
             "--group, --auto-access-code, --auto-schedule for each."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Build the mini-cartridge zip in the current dir and exit; do not upload."
    )
    parser.add_argument(
        "--keep-cartridge", action="store_true",
        help="Do not delete the mini-cartridge zip after upload."
    )
    parser.add_argument(
        "--replace", action="store_true",
        help="If a quiz with this title already exists in Canvas, delete it "
             "before importing. Useful when re-importing after editing the QTI."
    )
    parser.add_argument(
        "--group", metavar="NAME",
        help="Move the imported quiz's assignment into this Canvas assignment "
             "group (matched by name). Canvas ignores the LS-internal group "
             "reference and drops imports into whatever's first, so this is "
             "how you actually control placement."
    )
    parser.add_argument(
        "--access-code", metavar="CODE",
        help="Set an access code on the imported quiz. Special value 'auto' "
             "(or omit and pass --auto-access-code) derives it as "
             "'Q-<title with spaces removed>' (e.g. 'Q-IntroQuiz')."
    )
    parser.add_argument(
        "--auto-access-code", action="store_true",
        help="Shorthand for --access-code auto."
    )
    parser.add_argument(
        "--unlock-at", metavar="ISO",
        help="ISO-8601 timestamp when the quiz becomes available "
             "(e.g. 2026-09-03T18:30:00Z for 12:30pm MDT). Left unset if omitted."
    )
    parser.add_argument(
        "--lock-at", metavar="ISO",
        help="ISO-8601 timestamp when the quiz locks (e.g. 2026-09-03T21:30:00Z "
             "for 3:30pm MDT). Also used as due_at so the gradebook shows the "
             "right due date. Left unset if omitted."
    )
    parser.add_argument(
        "--auto-schedule", action="store_true",
        help="Pull the class date from the LS export's due_at and set "
             "unlock_at / lock_at to the class-time window on that date. "
             "Ignored if --unlock-at or --lock-at is set explicitly."
    )
    parser.add_argument(
        "--class-time", metavar="HH:MM-HH:MM",
        help="Class time window used with --auto-schedule. "
             "Default: course.class_time in class.yaml."
    )
    parser.add_argument(
        "--class-tz", metavar="TZ",
        help="Timezone for the class-time window. Default: course.class_tz "
             "in class.yaml, else America/Denver."
    )
    parser.add_argument(
        "--export-root", metavar="PATH", default=None,
        help="Path to the unzipped Learning Suite cartridge. "
             f"Default: {DEFAULT_EXPORT_ROOT}"
    )
    args = parser.parse_args()

    global EXPORT_ROOT
    if args.export_root:
        EXPORT_ROOT = Path(args.export_root).expanduser().resolve()
    if not EXPORT_ROOT.is_dir():
        sys.exit(
            f"Export root not found: {EXPORT_ROOT}\n"
            f"Pass --export-root PATH or place the cartridge at the default path."
        )

    if args.list:
        for quiz_id, folder, title in list_quizzes():
            print(f"  {quiz_id}  {title}")
        return

    if not (args.quiz or args.all):
        parser.error("--quiz, --all, or --list is required.")
    if args.quiz and args.all:
        parser.error("--quiz and --all are mutually exclusive.")

    set_course_dir(args.course)
    host, course_id, token = load_env()

    from ruamel.yaml import YAML
    cfg = YAML(typ="safe").load(class_yaml_path().read_text(encoding="utf-8"))
    args.class_time, args.class_tz = resolve_class_time(cfg, args.class_time, args.class_tz)
    if args.auto_schedule and not (args.unlock_at or args.lock_at) and not args.class_time:
        sys.exit("--auto-schedule needs your class time. Pass --class-time HH:MM-HH:MM, "
                 "or set course.class_time in class.yaml.")

    if args.all:
        quizzes = [
            row for row in list_quizzes()
            if row[2] not in BULK_SKIP_TITLES
        ]
        skipped = [t for _, _, t in list_quizzes() if t in BULK_SKIP_TITLES]
        print(f"Bulk import: {len(quizzes)} quizzes")
        if skipped:
            print(f"Skipping (hand-edited elsewhere): {skipped}")
    else:
        quizzes = [find_quiz(args.quiz)]

    succeeded, failed = [], []
    for qid, folder, title in quizzes:
        try:
            ok = import_one_quiz(args, qid, folder, title, host, token, course_id)
            (succeeded if ok else failed).append(title)
        except SystemExit as e:
            print(f"  FAILED: {e}")
            failed.append(title)
        except Exception as e:
            print(f"  FAILED: {e!r}")
            failed.append(title)

    if len(quizzes) > 1:
        print(f"\n=== Summary: {len(succeeded)} imported, {len(failed)} failed ===")
        for t in succeeded:
            print(f"  ok    {t}")
        for t in failed:
            print(f"  FAIL  {t}")


if __name__ == "__main__":
    main()
