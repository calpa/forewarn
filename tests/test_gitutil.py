"""Git is read without relying on line breaks or on quoting."""

from __future__ import annotations

from forewarn import fixture
from forewarn.gitutil import log_commits, ls_files

ODD = 'docs/空白 "quoted" (v2).md'
SPACED = "notes/a file with spaces.txt"


def _repo(root) -> None:
    fixture._git(root, "init", "-q", when="2026-04-01T09:00:00+00:00")
    fixture._write(root, ".gitignore", "__pycache__/\n")
    fixture._write(root, "src/api.py", "x = 1\n")
    fixture._commit(root, "initial", "2026-04-01T09:00:00+00:00")
    fixture._write(root, ODD, "# odd\n")
    fixture._write(root, SPACED, "spaced\n")
    fixture._commit(root, "fix: add notes", "2026-04-02T09:00:00+00:00")
    fixture._write(root, "src/api.py", "x = 2\n")
    fixture._commit(root, "fix: bump api", "2026-04-03T09:00:00+00:00")


def test_file_names_keep_their_characters(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _repo(root)

    fixture._write(root, "tests/test_new.py", "def test_new():\n    assert True\n")
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "x.cpython-313.pyc").write_bytes(b"")
    # A file not added yet counts; an ignored one does not.
    assert sorted(ls_files(root)) == sorted([".gitignore", "src/api.py", ODD, SPACED, "tests/test_new.py"])

    commits = log_commits(root, 10)
    assert [commit.subject for commit in commits] == ["fix: bump api", "fix: add notes", "initial"]
    assert commits[1].files == (ODD, SPACED) or sorted(commits[1].files) == sorted([ODD, SPACED])

    # A revision range reads only what landed after the given commit.
    initial = commits[-1].sha
    later = log_commits(root, None, revision=f"{initial}..HEAD")
    assert [commit.subject for commit in later] == ["fix: bump api", "fix: add notes"]
    assert log_commits(root, 0) == []


def test_merge_commits_are_left_out_of_the_history(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    fixture._git(root, "init", "-q", when="2026-04-01T09:00:00+00:00")
    fixture._write(root, "a.py", "a = 1\n")
    fixture._commit(root, "initial", "2026-04-01T09:00:00+00:00")
    fixture._git(root, "checkout", "-q", "-b", "side", when="2026-04-01T09:00:00+00:00")
    fixture._write(root, "b.py", "b = 1\n")
    fixture._commit(root, "fix: add b on a branch", "2026-04-02T09:00:00+00:00")
    fixture._git(root, "checkout", "-q", "main", when="2026-04-01T09:00:00+00:00")
    fixture._write(root, "a.py", "a = 2\n")
    fixture._commit(root, "fix: change a on main", "2026-04-03T09:00:00+00:00")
    fixture._git(root, "merge", "-q", "--no-ff", "-m", "merge side", "side", when="2026-04-04T09:00:00+00:00")

    commits = log_commits(root, 10)
    # A merge lists every file of the merged branch; counting it would pair files that never changed together.
    assert [commit.subject for commit in commits] == ["fix: change a on main", "fix: add b on a branch", "initial"]
    assert commits[0].files == ("a.py",)
