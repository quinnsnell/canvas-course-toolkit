"""Shared helpers for the Canvas operations scripts.

Course directory resolution (priority order):
  1. `--course <path>` argument parsed by the script
  2. `$COURSE_DIR` environment variable
  3. `./course-info/` next to the toolkit (backward-compat; empty/absent is fine)

Credential split:
  - CANVAS_TOKEN comes from `<course_dir>/.env` (git-ignored; one secret
    per course). Legacy `.env` at the toolkit root is still honored.
  - CANVAS_HOST and CANVAS_COURSE come from `<course_dir>/class.yaml`
    (course.canvas.host and course.canvas.course_id).
  - Shell environment variables still override either source.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                                # Canvas toolkit root
LEGACY_COURSE_INFO = ROOT / 'course-info'         # pre-refactor location


def set_course_dir(explicit=None):
    """Resolve and lock in the course directory for this process.

    Mutates $COURSE_DIR so later imports and subprocesses see the same
    value. Returns the resolved Path.

    Priority: explicit arg > $COURSE_DIR > legacy ./course-info/
    """
    if explicit:
        cd = Path(explicit).expanduser().resolve()
    elif os.environ.get('COURSE_DIR'):
        cd = Path(os.environ['COURSE_DIR']).expanduser().resolve()
    else:
        cd = LEGACY_COURSE_INFO
    os.environ['COURSE_DIR'] = str(cd)
    return cd


def get_course_dir():
    """Return the resolved course directory. Call set_course_dir() first
    if the script accepts --course; otherwise this falls back through
    $COURSE_DIR → legacy ./course-info/."""
    return set_course_dir()


def class_yaml_path():
    return get_course_dir() / 'class.yaml'


def env_path():
    """Prefer <course_dir>/.env; fall back to toolkit-root .env for
    legacy single-course setups where the token lived next to the
    toolkit itself."""
    cand = get_course_dir() / '.env'
    if cand.exists():
        return cand
    return ROOT / '.env'


def add_course_arg(parser, help='Path to the course directory (class.yaml, .env, pages/).'):
    """argparse helper — every script that touches a course should call
    this and then set_course_dir(args.course) before load_env()."""
    parser.add_argument('--course', metavar='PATH', help=help)


def _load_dotenv():
    """Populate os.environ from the resolved .env (if present). Does not
    overwrite variables already set in the shell."""
    path = env_path()
    if not path.exists():
        return
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, _, v = line.partition('=')
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        os.environ.setdefault(k, v)


_YAML_HOST_RE = re.compile(r'^\s+host:\s*["\']?([^"\'\s#]+)', re.M)
_YAML_CID_RE  = re.compile(r'^\s+course_id:\s*(\d+)', re.M)


def _canvas_block(text):
    """Return the text of the `canvas:` mapping nested under the
    top-level `course:` key, or '' if there isn't one. Used only when
    ruamel.yaml is unavailable, so the regexes below can't match a
    `host:` / `course_id:` key elsewhere in the file."""
    course = re.search(r'^course:[^\n]*\n((?:[ \t]+.*\n|[ \t]*\n|#.*\n)*)', text + '\n', re.M)
    if not course:
        return ''
    body = course.group(1)
    canvas = re.search(r'^([ \t]+)canvas:[^\n]*\n', body, re.M)
    if not canvas:
        return ''
    indent = len(canvas.group(1))
    lines = []
    for line in body[canvas.end():].splitlines():
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        lines.append(line)
    return '\n'.join(lines) + '\n'


def _course_from_yaml():
    """Pull course.canvas.{host, course_id} from class.yaml.
    Returns (host, course_id) as strings, or None for each one missing.

    Parses with ruamel.yaml when it's installed (it is a toolkit
    requirement); otherwise falls back to regexes scoped to the
    course.canvas block, so scripts still run without a yaml library."""
    path = class_yaml_path()
    if not path.exists():
        return None, None
    try:
        text = path.read_text(encoding='utf-8')
    except Exception:
        return None, None
    try:
        from ruamel.yaml import YAML
    except ImportError:
        YAML = None
    if YAML is not None:
        try:
            doc = YAML(typ='safe').load(text) or {}
            canvas = ((doc.get('course') or {}).get('canvas') or {})
            host, cid = canvas.get('host'), canvas.get('course_id')
            return (str(host) if host else None,
                    str(cid) if cid is not None else None)
        except Exception:
            pass  # malformed yaml: fall through to the regexes
    block = _canvas_block(text)
    host_m = _YAML_HOST_RE.search(block)
    cid_m  = _YAML_CID_RE.search(block)
    return (host_m.group(1) if host_m else None,
            cid_m.group(1)  if cid_m  else None)


def load_env():
    """Resolve (CANVAS_HOST, CANVAS_COURSE, CANVAS_TOKEN).

    Course identity (CANVAS_HOST, CANVAS_COURSE) is AUTHORITATIVE in
    class.yaml — if it's present there, it wins over anything in .env
    or the shell. This prevents cross-course mis-routing when an old
    .env file carries another course's id. If you truly need to point
    a run at a different course for testing, edit class.yaml (or add
    a --course arg).

    Secrets (CANVAS_TOKEN) always come from shell env or .env.

    Exits with a helpful error if CANVAS_TOKEN is missing.
    """
    _load_dotenv()
    yhost, ycid = _course_from_yaml()
    if yhost:
        prev = os.environ.get('CANVAS_HOST')
        if prev and prev != yhost:
            print(
                f"[canvas-toolkit] note: CANVAS_HOST={prev!r} in env ignored; "
                f"class.yaml value {yhost!r} wins. Remove CANVAS_HOST from .env.",
                file=sys.stderr,
            )
        os.environ['CANVAS_HOST'] = yhost
    if ycid:
        prev = os.environ.get('CANVAS_COURSE')
        if prev and prev != ycid:
            print(
                f"[canvas-toolkit] note: CANVAS_COURSE={prev!r} in env ignored; "
                f"class.yaml value {ycid!r} wins. Remove CANVAS_COURSE from .env.",
                file=sys.stderr,
            )
        os.environ['CANVAS_COURSE'] = ycid

    missing = [n for n in ('CANVAS_TOKEN',) if not os.environ.get(n)]
    if missing:
        sys.exit(
            f'Missing {", ".join(missing)}. Create {env_path()} and paste '
            f'your Canvas access token, or export CANVAS_TOKEN.'
        )
    if not os.environ.get('CANVAS_HOST') or not os.environ.get('CANVAS_COURSE'):
        sys.exit(
            f'Missing CANVAS_HOST / CANVAS_COURSE. Set course.canvas.host and '
            f'course.canvas.course_id in {class_yaml_path()}, '
            f'or export them as shell variables.'
        )
    return os.environ['CANVAS_HOST'], os.environ['CANVAS_COURSE'], os.environ['CANVAS_TOKEN']


def api(method, path, body=None, host=None, token=None):
    """Make a Canvas API request. `path` is either an /api/v1-relative path
    or a full URL (used when following a Progress or Link header)."""
    host = host or os.environ['CANVAS_HOST']
    token = token or os.environ['CANVAS_TOKEN']
    url = path if path.startswith('http') else f'https://{host}/api/v1{path}'
    headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/json'}
    data = None
    if body is not None:
        data = json.dumps(body).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read()
            hdrs = dict(resp.headers)
            return json.loads(raw.decode('utf-8')) if raw else None, hdrs
    except urllib.error.HTTPError as e:
        detail = e.read().decode('utf-8', errors='replace')
        sys.exit(f'Canvas API {method} {url} failed: {e.code} {e.reason}\n{detail}')


def paginate(path, host=None, token=None):
    """GET a list endpoint and follow rel=\"next\" until exhausted."""
    out = []
    next_path = path
    while next_path:
        page, hdrs = api('GET', next_path, host=host, token=token)
        out.extend(page)
        next_path = None
        for part in hdrs.get('Link', '').split(','):
            if 'rel="next"' in part:
                next_path = part[part.find('<') + 1:part.find('>')]
                if '/api/v1' in next_path:
                    next_path = next_path.split('/api/v1', 1)[1]
                break
    return out


def active_student_ids(course):
    """Return a sorted list of unique user_ids for active student enrollments."""
    enrolls = paginate(
        f'/courses/{course}/enrollments'
        f'?type[]=StudentEnrollment&state[]=active&per_page=100'
    )
    return sorted({e['user_id'] for e in enrolls})


def find_assignment(course, name_or_id):
    """Look up an assignment by numeric id or by name substring.
    Errors out if the name matches zero or more than one assignment."""
    try:
        aid = int(name_or_id)
        a, _ = api('GET', f'/courses/{course}/assignments/{aid}')
        return a
    except ValueError:
        pass
    matches = [
        a for a in paginate(f'/courses/{course}/assignments?per_page=100')
        if name_or_id.lower() in a['name'].lower()
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        sys.exit(f'No assignment matches {name_or_id!r}.')
    sys.exit(
        f'{len(matches)} assignments match {name_or_id!r}: '
        f'{[m["name"] for m in matches]}. Use --assignment-id.'
    )
