"""Shared helpers for the Canvas operations scripts.

Course directory resolution (priority order):
  1. `--course <path>` argument parsed by the script
  2. `$COURSE_DIR` environment variable
  3. `./course-info/` next to the toolkit (backward-compat; empty/absent is fine)

Credential split:
  - CANVAS_TOKEN comes from the first real token in: `<course_dir>/.env`
    (a per-course override), then `<courses_root>/.env` (one token for all
    of an instructor's courses, which is what install.sh writes), then
    the legacy `.env` at the toolkit root.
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


TOKEN_PLACEHOLDER = 'paste_your_token_here'
DEFAULT_COURSES_ROOT = Path('~/classes')


def courses_root():
    """The folder holding every course (and the shared token).

    $CANVAS_COURSES_ROOT if set. Otherwise, for a git checkout, the
    folder above it (toolkit at ~/classes/canvas-course-toolkit means
    courses in ~/classes); for an installed copy, ~/classes."""
    env = os.environ.get('CANVAS_COURSES_ROOT')
    if env:
        return Path(env).expanduser().resolve()
    if (ROOT / '.git').exists() or (ROOT / 'pyproject.toml').exists():
        return ROOT.parent
    return DEFAULT_COURSES_ROOT.expanduser().resolve()


def shared_env_path():
    """The instructor-wide token file: <courses_root>/.env."""
    return courses_root() / '.env'


def _token_in(path):
    """The real CANVAS_TOKEN in a .env file, or None (missing file,
    no line, empty, or the placeholder create_course_dir used to write)."""
    try:
        text = Path(path).read_text(encoding='utf-8')
    except OSError:
        return None
    for raw in text.splitlines():
        k, sep, v = raw.strip().partition('=')
        if sep and k.strip() == 'CANVAS_TOKEN':
            v = v.strip().strip('"\'')
            if v and v != TOKEN_PLACEHOLDER:
                return v
    return None


def env_candidates():
    """.env files to read, most specific first."""
    out = []
    for cand in (get_course_dir() / '.env', shared_env_path(), ROOT / '.env'):
        if cand not in out:
            out.append(cand)
    return out


def env_path():
    """The .env file the token comes from: the first candidate holding a
    real token, else the shared one (where set_token.py writes)."""
    for cand in env_candidates():
        if _token_in(cand):
            return cand
    return shared_env_path()


def has_token():
    return any(_token_in(c) for c in env_candidates())


def add_course_arg(parser, help='Path to the course directory (class.yaml, .env, pages/).'):
    """argparse helper — every script that touches a course should call
    this and then set_course_dir(args.course) before load_env()."""
    parser.add_argument('--course', metavar='PATH', help=help)


def _load_dotenv():
    """Populate os.environ from the .env candidates (course, shared,
    legacy). Never overwrites a variable already set in the shell, and a
    more specific file wins over a less specific one. A placeholder
    token is skipped, so a stub course .env can't hide the shared token."""
    for path in env_candidates():
        if not path.exists():
            continue
        for raw in path.read_text(encoding='utf-8').splitlines():
            line = raw.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, _, v = line.partition('=')
            k, v = k.strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            if k == 'CANVAS_TOKEN' and (not v or v == TOKEN_PLACEHOLDER):
                continue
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
            f'Missing {", ".join(missing)}. No Canvas token is saved yet. Run '
            f'`canvas-toolkit token` in Terminal (or re-run the installer) to '
            f'save one in {shared_env_path()}. Never paste it into a chat.'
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


# ------------------------------------------------------------
# Placeholder guard — students must never see REPLACE_ME or a link to
# course/assignment 0. Used by push_to_canvas.py and the MCP server.
# ------------------------------------------------------------
PLACEHOLDER = 'REPLACE_ME'
_PAGE_PLACEHOLDER_RE = re.compile(
    r'[^\s"\'<>]*REPLACE_ME[^\s"\'<>]*'
    r'|(?:/courses/\d+)?/(?:courses|assignments)/(?:0|None)(?=["\'/#?&<\s)]|$)'
)


def scan_text_placeholders(text, filename):
    """Placeholder hits in one page's HTML: [{file, line, text}, ...]."""
    return [
        {'file': filename, 'line': n, 'text': m.group(0)}
        for n, line in enumerate((text or '').splitlines(), 1)
        for m in _PAGE_PLACEHOLDER_RE.finditer(line)
    ]


def scan_page_placeholders(pages_dir, filenames=None):
    """Scan rendered pages (all *.html, or just `filenames`). Files that
    don't exist are skipped; the caller reports those its own way."""
    pages_dir = Path(pages_dir)
    if filenames is None:
        paths = sorted(pages_dir.glob('*.html'))
    else:
        paths = [pages_dir / f for f in filenames]
    out = []
    for p in paths:
        if p.is_file():
            out += scan_text_placeholders(p.read_text(encoding='utf-8'), p.name)
    return out


def scan_yaml_placeholders(cfg):
    """Unfilled values in a parsed class.yaml: [{file, path, text, fix}, ...].
    Works on parsed values, so a comment mentioning REPLACE_ME is fine."""
    out = []

    def hit(path, value, fix):
        out.append({'file': 'class.yaml', 'path': path, 'text': str(value), 'fix': fix})

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f'{path}.{k}' if path else str(k))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f'{path}[{i}]')
        elif isinstance(node, str) and PLACEHOLDER in node:
            hit(path, node, f'Replace {path} with the real value.')

    walk(cfg, '')
    cid = ((cfg.get('course') or {}).get('canvas') or {}).get('course_id')
    if not cid or str(cid).strip() == '0':
        hit('course.canvas.course_id', cid,
            'Set it to the number in the Canvas course URL (set_canvas).')
    for sym, aid in (cfg.get('canvas_assignment_ids') or {}).items():
        if not aid or str(aid).strip() == '0':
            hit(f'canvas_assignment_ids.{sym}', aid,
                f'Run map_assignment_ids, or set_canvas_assignment_id({sym!r}, <id>). '
                f'If the course has no such assignment, delete the entry.')
    return out


def format_placeholders(hits):
    """One readable line per hit."""
    return '\n'.join(
        f"  {h['file']}{':' + str(h['line']) if 'line' in h else ''}  "
        f"{h['path'] + ' = ' if 'path' in h else ''}{h['text']}"
        for h in hits
    )


# ------------------------------------------------------------
# Class time
# ------------------------------------------------------------
DEFAULT_CLASS_TZ = 'America/Denver'
CLASS_TIME_HELP = (
    'Ask the instructor what time this class meets (do not guess), then pass '
    'class_time="HH:MM-HH:MM" (24-hour), or store it once with '
    'set_course(class_time=..., confirm=True).'
)


def parse_class_time(class_time):
    """'HH:MM-HH:MM' → (start, end) as datetime.time. Raises ValueError."""
    from datetime import datetime
    parts = str(class_time).split('-')
    if len(parts) != 2:
        raise ValueError(f'class_time must look like "09:30-10:45", got {class_time!r}')
    start, end = (datetime.strptime(p.strip(), '%H:%M').time() for p in parts)
    if end <= start:
        raise ValueError(f'class_time must end after it starts (24-hour clock), got {class_time!r}')
    return start, end


def resolve_class_time(cfg, class_time=None, class_tz=None):
    """Explicit argument, else class.yaml's course.class_time / class_tz.
    class_time comes back None when neither is set: never assume one."""
    course = (cfg or {}).get('course') or {}
    return (class_time or course.get('class_time') or None,
            class_tz or course.get('class_tz') or DEFAULT_CLASS_TZ)


# ------------------------------------------------------------
# Token file
# ------------------------------------------------------------
def write_token(folder, token):
    """Set CANVAS_TOKEN in <folder>/.env at mode 600, keeping every
    other line. `folder` is a course dir (per-course token) or the
    courses root (shared token). Returns the .env path."""
    path = Path(folder) / '.env'
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = []
    if path.exists():
        kept = [ln for ln in path.read_text(encoding='utf-8').splitlines()
                if not ln.strip().startswith('CANVAS_TOKEN=')]
        os.chmod(path, 0o600)      # tighten before the token goes in
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write('\n'.join(kept + [f'CANVAS_TOKEN={token}']) + '\n')
    return path
