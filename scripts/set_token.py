#!/usr/bin/env python3
"""Save your Canvas access token, without it passing through an AI chat.

Run this yourself in Terminal. It asks for the token (nothing shows as
you paste), checks it against Canvas, and writes it to a .env file at
mode 600. Other lines in .env are kept. Stdlib only.

By default the token goes in <courses root>/.env (~/classes/.env), where
every course folder under it finds it, so one token covers all of your
courses and sections. --course saves it for one course only instead.

  canvas-toolkit token                    # installed copy
  python3 scripts/set_token.py            # from a git clone
  python3 scripts/set_token.py --course ~/classes/cs270
  python3 scripts/set_token.py --host canvas.example.edu --no-verify

Create a token in Canvas: Account -> Settings -> + New Access Token.
"""
import argparse
import getpass
import json
import sys
import urllib.error
import urllib.request
import warnings

import os
from pathlib import Path

from _common import (add_course_arg, set_course_dir, class_yaml_path,
                     _course_from_yaml, write_token, courses_root)

DEFAULT_HOST = "byu.instructure.com"

# Terminals can wrap pasted text in these ("bracketed paste"). getpass
# hides what it reads, so nobody would see that they came along.
PASTE_MARKERS = ("\x1b[200~", "\x1b[201~")


def read_token():
    # getpass falls back to echoing when there is no terminal; refuse instead.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            token = getpass.getpass("Paste your Canvas token (it won't show), then press Return: ")
        except getpass.GetPassWarning:
            sys.exit("Can't hide the token here. Run this in a Terminal window.")
    for marker in PASTE_MARKERS:
        token = token.replace(marker, "")
    token = token.strip()
    if not token.isprintable():
        sys.exit("Hidden characters came along with that token. Nothing was written. "
                 "Copy it from Canvas and paste it again.")
    if not token or token == "paste_your_token_here" or any(c.isspace() for c in token):
        sys.exit("That doesn't look like a token. Nothing was written.")
    return token


def whoami(host, token):
    """Return the token owner's name. Raises HTTPError / URLError."""
    req = urllib.request.Request(
        f"https://{host}/api/v1/users/self",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8")).get("name")


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Save your Canvas token, outside any AI chat. By default it "
                    "is shared by every course under your courses folder.")
    add_course_arg(p, help="Save the token for this one course folder only.")
    p.add_argument("--root", metavar="PATH",
                   help="Courses folder to save the shared token in "
                        "(default: $CANVAS_COURSES_ROOT or ~/classes).")
    p.add_argument("--host", help=f"Canvas address to check the token against "
                                  f"(default: the course's, else {DEFAULT_HOST}).")
    p.add_argument("--no-verify", action="store_true",
                   help="Save without checking the token against Canvas.")
    args = p.parse_args(argv)

    if args.course:
        folder = set_course_dir(args.course)
        if not class_yaml_path().is_file():
            sys.exit(f"No class.yaml in {folder}. Create the course directory first "
                     f"(create_course_dir), or check the --course path.")
        host = args.host or _course_from_yaml()[0]
    else:
        if args.root:
            os.environ["CANVAS_COURSES_ROOT"] = str(Path(args.root).expanduser())
        folder = courses_root()
        host = args.host or DEFAULT_HOST

    token = read_token()

    if args.no_verify:
        print("Skipped the Canvas check.")
    elif not host:
        print("class.yaml has no course.canvas.host, so the token wasn't checked.")
    else:
        try:
            print(f"Canvas accepted the token for: {whoami(host, token)}")
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                sys.exit(f"Canvas rejected that token ({e.code}). Nothing was written.")
            sys.exit(f"Canvas couldn't check the token (it answered {e.code}). "
                     f"Nothing was written. Check the address {host}, or try again later.")
        except ValueError:      # a 200 that isn't Canvas's JSON, e.g. a web page
            sys.exit(f"{host} didn't answer like Canvas. Nothing was written. "
                     f"Check the Canvas address.")
        except OSError as e:
            print(f"Couldn't reach {host} to check the token ({e}); saving it anyway.")

    print(f"Saved to {write_token(folder, token)} (readable only by you).")


if __name__ == "__main__":
    main()
