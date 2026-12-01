"""Work out the next release version from what reached main since the last one.

Used by .github/workflows/release.yml. Each pull request counts by its title, which GitHub keeps in the merge
commit; a commit that is not a pull request merge counts by its own message. Titles follow Conventional Commits:

    type!: ... or a "BREAKING CHANGE:" line   -> major   (v1.4.2 -> v2.0.0)
    feat: ...                                 -> minor   (v0.0.1 -> v0.1.0)
    anything else                             -> patch   (v0.1.0 -> v0.1.1)

v1.0.0 marks the finished project and is only ever tagged by hand: before it, a breaking change is a minor step
(v0.4.2 -> v0.5.0). When several changes are released together, the biggest one decides.

    python scripts/next_version.py --since v0.0.1 --until HEAD
"""

import argparse
import re
import subprocess
import sys

PATCH, MINOR, MAJOR = 0, 1, 2
NAMES = ("patch", "minor", "major")
VERSION = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
TITLE = re.compile(r"^(?P<type>[a-z]+)(?:\([^()]*\))?(?P<breaking>!)?: ?\S", re.IGNORECASE)
BREAKING_LINE = re.compile(r"^BREAKING[ -]CHANGE: \S", re.MULTILINE)
PULL_REQUEST_MERGE = re.compile(r"^Merge pull request #\d+ ")


def level_of(title: str, body: str = "") -> int:
    """How big a step one change asks for."""
    match = TITLE.match(title.strip())
    if (match and match["breaking"]) or BREAKING_LINE.search(body):
        return MAJOR
    if match and match["type"].lower() == "feat":
        return MINOR
    return PATCH


def title_and_body(subject: str, body: str) -> tuple[str, str]:
    """For a pull request merge the title is the first line of the commit body; otherwise it is the subject."""
    if PULL_REQUEST_MERGE.match(subject):
        lines = body.strip().splitlines()
        return (lines[0], "\n".join(lines[1:])) if lines else ("", "")
    return subject, body


def bump(version: str, level: int) -> str:
    match = VERSION.match(version)
    if not match:
        raise ValueError(f"{version!r} is not a vX.Y.Z version")
    major, minor, patch = (int(part) for part in match.groups())
    if level == MAJOR and major == 0:
        level = MINOR  # v1.0.0 is tagged by hand
    if level == MAJOR:
        return f"v{major + 1}.0.0"
    if level == MINOR:
        return f"v{major}.{minor + 1}.0"
    return f"v{major}.{minor}.{patch + 1}"


def changes_between(since: str, until: str) -> list[tuple[str, str]]:
    """(title, body) of each step main took after `since`, up to `until`.

    Only first parents are read, so the commits inside a pull request do not count: its title does.
    """
    log = subprocess.run(
        ["git", "log", "--first-parent", "--format=%s%x1f%b%x1e", f"{since}..{until}", "--"],
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout
    changes = []
    for record in log.split("\x1e"):
        if record.strip():
            subject, _, body = record.strip("\n").partition("\x1f")
            changes.append(title_and_body(subject, body))
    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the next release version.")
    parser.add_argument("--since", required=True, help="the latest released tag, vX.Y.Z")
    parser.add_argument("--until", default="HEAD", help="the commit being released")
    args = parser.parse_args(argv)

    level = PATCH
    for title, body in changes_between(args.since, args.until):
        step = level_of(title, body)
        level = max(level, step)
        # The reasons go to stderr, so stdout holds only the version.
        print(f"{NAMES[step]:5}  {title}", file=sys.stderr)
    version = bump(args.since, level)
    print(f"{NAMES[level]} change: {args.since} -> {version}", file=sys.stderr)
    print(version)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(errors="replace")
    sys.exit(main())
