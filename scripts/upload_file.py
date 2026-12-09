#!/usr/bin/env python3
"""Upload a local file to Canvas Files.

Two-step Canvas upload:
  1. POST /courses/:id/files with metadata -> returns upload_url + params
  2. POST the file (multipart/form-data) to upload_url

Prints the file id and the URL fragment you can embed in a page.

Examples:
  python3 scripts/upload_file.py "../Quinn's Slides/Cross-Entropy Loss Explorer.html" --folder slides
  python3 scripts/upload_file.py handout.pdf --folder handouts --overwrite
"""
import argparse
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from _common import load_env, api, add_course_arg, set_course_dir


def multipart_body(params, filename, content_type, file_bytes):
    boundary = '----boundary' + uuid.uuid4().hex
    parts = []
    for k, v in params.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        )
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'.encode()
    )
    parts.append(file_bytes)
    parts.append(f'\r\n--{boundary}--\r\n'.encode())
    return boundary, b''.join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_course_arg(parser)
    parser.add_argument('path', help='Local file to upload.')
    parser.add_argument('--folder', default='',
                        help='Canvas folder path (e.g. "slides"). Empty = course-files root.')
    parser.add_argument('--name', help='Filename in Canvas (default: basename of local path).')
    parser.add_argument('--overwrite', action='store_true',
                        help='Overwrite on filename collision (default: rename).')
    args = parser.parse_args()

    set_course_dir(args.course)
    host, course, token = load_env()

    src = Path(args.path)
    if not src.exists():
        sys.exit(f'File not found: {src}')
    filename = args.name or src.name
    content_type = mimetypes.guess_type(filename)[0] or 'application/octet-stream'

    body = {
        'name': filename,
        'size': src.stat().st_size,
        'content_type': content_type,
        'parent_folder_path': args.folder,
        'on_duplicate': 'overwrite' if args.overwrite else 'rename',
    }
    init, _ = api('POST', f'/courses/{course}/files', body=body)
    boundary, payload = multipart_body(init['upload_params'], filename, content_type, src.read_bytes())

    req = urllib.request.Request(
        init['upload_url'], data=payload, method='POST',
        headers={'Content-Type': f'multipart/form-data; boundary={boundary}'},
    )
    try:
        with urllib.request.urlopen(req) as r:
            resp_bytes = r.read()
    except urllib.error.HTTPError as e:
        sys.exit(f'Upload POST failed: {e.code} {e.reason}\n{e.read().decode("utf-8", errors="replace")}')

    try:
        info = json.loads(resp_bytes.decode('utf-8'))
    except Exception:
        info = None
    if not info:
        # Some Canvas configs return an empty body + Location header on success.
        sys.exit('Upload returned a non-JSON response. Check the file list in Canvas.')

    print(f'file_id:      {info["id"]}')
    print(f'display_name: {info["display_name"]}')
    print(f'download:     {info["url"]}')
    print(f'embed href:   /courses/{course}/files/{info["id"]}?wrap=1')


if __name__ == '__main__':
    main()
