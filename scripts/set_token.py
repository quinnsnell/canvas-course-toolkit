#!/usr/bin/env python3
"""Save your Canvas access token for one course, without it passing
through an AI chat.

Run this yourself in Terminal. It asks for the token (nothing shows as
you paste), checks it against Canvas, and writes it to <course>/.env at
mode 600. Other lines in .env are kept. Stdlib only.

  python3 scripts/set_token.py --course ~/classes/cs270/canvas-data
  python3 scripts/set_token.py --course ~/classes/cs270/canvas-data --no-verify

Create a token in Canvas: Account -> Settings -> + New Access Token.
"""
import argparse
import getpass
import json
import sys
import urllib.error
import urllib.request
import warnings

from _common import (add_course_arg, set_course_dir, class_yaml_path,
                     _course_from_yaml, write_token)


def read_token():
    # getpass falls back to echoing when there is no terminal; refuse instead.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            token = getpass.getpass("Paste your Canvas token (it won't show), then press Return: ")
        except getpass.GetPassWarning:
            sys.exit("Can't hide the token here. Run this in a Terminal window.")
    token = token.strip()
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
        description="Save your Canvas token to <course>/.env, outside any AI chat.")
    add_course_arg(p)
    p.add_argument("--no-verify", action="store_true",
                   help="Save without checking the token against Canvas.")
    args = p.parse_args(argv)

    course_dir = set_course_dir(args.course)
    if not class_yaml_path().is_file():
        sys.exit(f"No class.yaml in {course_dir}. Create the course directory first "
                 f"(create_course_dir), or check the --course path.")

    token = read_token()

    host, _ = _course_from_yaml()
    if args.no_verify:
        print("Skipped the Canvas check.")
    elif not host:
        print("class.yaml has no course.canvas.host, so the token wasn't checked.")
    else:
        try:
            print(f"Canvas accepted the token for: {whoami(host, token)}")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                sys.exit(f"Canvas rejected that token ({e.code}). Nothing was written.")
            print(f"Couldn't check the token (Canvas said {e.code}); saving it anyway.")
        except OSError as e:
            print(f"Couldn't reach {host} to check the token ({e}); saving it anyway.")

    print(f"Saved to {write_token(course_dir, token)} (readable only by you).")


if __name__ == "__main__":
    main()
