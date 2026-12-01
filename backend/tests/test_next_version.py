"""Unit tests for scripts/next_version.py (release versioning). No database needed."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from next_version import MAJOR, MINOR, PATCH, bump, level_of, main, title_and_body


@pytest.mark.parametrize(
    ("title", "level"),
    [
        ("feat: add shelters", MINOR),
        ("feat(field): share team position", MINOR),
        ("Feat(field): share team position", MINOR),
        ("fix(ai-workers): stop report text closing the prompt block", PATCH),
        ("docs: update the readme", PATCH),
        ("test(quality): add unit coverage suites", PATCH),
        ("feat!: rename the report status field", MAJOR),
        ("refactor(api)!: drop the old login route", MAJOR),
        ("Feature/disaster classifier", PATCH),  # not a Conventional Commit title
        ("add a feature", PATCH),
        ("", PATCH),
    ],
)
def test_the_title_decides_the_step(title, level):
    assert level_of(title) == level


def test_a_breaking_change_line_is_major():
    assert level_of("fix: tighten validation", "Details.\n\nBREAKING CHANGE: old clients are refused") == MAJOR
    assert level_of("fix: tighten validation", "This is not a breaking change.") == PATCH


def test_a_pull_request_merge_counts_by_its_title():
    subject = "Merge pull request #205 from owner/branch"
    assert title_and_body(subject, "feat(field): share team position\n") == ("feat(field): share team position", "")
    assert title_and_body(subject, "") == ("", "")
    assert title_and_body("fix: direct change", "why") == ("fix: direct change", "why")


@pytest.mark.parametrize(
    ("version", "level", "expected"),
    [
        ("v0.0.1", PATCH, "v0.0.2"),
        ("v0.0.9", PATCH, "v0.0.10"),
        ("v0.0.1", MINOR, "v0.1.0"),
        ("v0.4.7", MINOR, "v0.5.0"),
        ("v0.0.1", MAJOR, "v0.1.0"),  # before 1.0.0 a breaking change never creates 1.0.0
        ("v0.4.7", MAJOR, "v0.5.0"),
        ("v1.0.0", PATCH, "v1.0.1"),
        ("v1.2.3", MAJOR, "v2.0.0"),
    ],
)
def test_bumping_resets_the_smaller_numbers(version, level, expected):
    assert bump(version, level) == expected


def test_a_tag_that_is_not_a_version_is_refused():
    with pytest.raises(ValueError):
        bump("sprint-1", PATCH)


def test_the_biggest_change_since_the_last_release_wins(tmp_path, monkeypatch, capsys):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    def commit(message):
        git("commit", "--allow-empty", "-q", "-m", message)

    git("init", "-q")
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.invalid")
    git("config", "commit.gpgsign", "false")
    commit("chore: start")
    git("tag", "v0.0.1")
    git("checkout", "-q", "-b", "work")
    commit("feat!: a commit inside the pull request, which does not count")
    git("checkout", "-q", "-")
    git("merge", "-q", "--no-ff", "work", "-m", "Merge pull request #1 from owner/work", "-m", "feat: add shelters")
    commit("fix: a later fix")
    monkeypatch.chdir(tmp_path)

    assert main(["--since", "v0.0.1"]) == 0
    assert capsys.readouterr().out.strip() == "v0.1.0"
