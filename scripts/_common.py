"""Shared helpers for the Canvas operations scripts.

Credential split:
  - CANVAS_TOKEN comes from `../.env` (git-ignored; one secret).
  - CANVAS_HOST and CANVAS_COURSE come from `../course-info/class.yaml`
    (course.canvas.host and course.canvas.course_id) so one token
    works for every course you clone this toolkit into.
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
ROOT = HERE.parent                      # Canvas/
ENV_PATH = ROOT / '.env'
CLASS_YAML = ROOT / 'course-info' / 'class.yaml'


def _load_dotenv():
    """Populate os.environ from Canvas/.env (if present). Does not
    overwrite variables already set in the shell."""
    if not ENV_PATH.exists():
        return
    for raw in ENV_PATH.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, _, v = line.partition('=')
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        os.environ.setdefault(k, v)


_YAML_HOST_RE = re.compile(r'^\s*host:\s*["\']?([^"\'\s#]+)', re.M)
_YAML_CID_RE  = re.compile(r'^\s*course_id:\s*(\d+)', re.M)


def _course_from_yaml():
    """Pull course.canvas.{host, course_id} from class.yaml without
    requiring a yaml library (regex-level extraction on known keys).
    Returns (host, course_id) or (None, None) if not found."""
    if not CLASS_YAML.exists():
        return None, None
    try:
        text = CLASS_YAML.read_text(encoding='utf-8')
    except Exception:
        return None, None
    host_m = _YAML_HOST_RE.search(text)
    cid_m  = _YAML_CID_RE.search(text)
    return (host_m.group(1) if host_m else None,
            cid_m.group(1)  if cid_m  else None)


def load_env():
    """Resolve (CANVAS_HOST, CANVAS_COURSE, CANVAS_TOKEN) from any of:
      1. Shell environment variables (highest priority)
      2. Canvas/.env for CANVAS_TOKEN (and for CANVAS_HOST/COURSE in
         legacy setups that still define them here)
      3. course-info/class.yaml for CANVAS_HOST and CANVAS_COURSE
    Exits with a helpful error if CANVAS_TOKEN is missing.
    """
    _load_dotenv()
    # Fill from class.yaml if env var still unset.
    if not os.environ.get('CANVAS_HOST') or not os.environ.get('CANVAS_COURSE'):
        yhost, ycid = _course_from_yaml()
        if yhost and not os.environ.get('CANVAS_HOST'):
            os.environ['CANVAS_HOST'] = yhost
        if ycid and not os.environ.get('CANVAS_COURSE'):
            os.environ['CANVAS_COURSE'] = ycid

    missing = [n for n in ('CANVAS_TOKEN',) if not os.environ.get(n)]
    if missing:
        sys.exit(
            f'Missing {", ".join(missing)}. Copy {ENV_PATH.name}.example to '
            f'{ENV_PATH.name} and paste your Canvas access token.'
        )
    if not os.environ.get('CANVAS_HOST') or not os.environ.get('CANVAS_COURSE'):
        sys.exit(
            f'Missing CANVAS_HOST / CANVAS_COURSE. Set course.canvas.host and '
            f'course.canvas.course_id in {CLASS_YAML.relative_to(ROOT.parent)}, '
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
                # Strip leading https://.../api/v1 so api() can prepend it again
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
