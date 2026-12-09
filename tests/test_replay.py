"""Deterministic replay back-tests on a small temporary repository."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from forewarn import fixture
from forewarn.replay import format_replay, replay_repo
import forewarn.replay as replay_module


def _write(root: Path, path: str, content: str) -> None:
    fixture._write(root, path, content)


def _commit(root: Path, message: str, when: str) -> None:
    fixture._commit(root, message, when)


def make_replay_repo(root: Path) -> Path:
    root.mkdir()
    fixture._git(root, "init", "-q", when="2026-03-01T09:00:00+00:00")
    _write(root, "src/legacy.py", "def total(values):\n    return sum(values)\n")
    _write(root, "src/api.py", "from src.legacy import total\n")
    _write(root, "src/unrelated.py", "def cache_key(name):\n    return name\n")
    _write(root, "src/other.py", "def other():\n    return True\n")
    _write(root, "src/util.py", "def clamp(value):\n    return max(0, value)\n")
    _write(root, "tests/test_legacy.py", "from src.legacy import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n")
    _commit(root, "initial invoice service", "2026-03-01T09:00:00+00:00")

    _write(root, "src/legacy.py", "def total(values):\n    return sum(round(value) for value in values)\n")
    _write(root, "src/api.py", "from src.legacy import total\n\n\ndef response(values):\n    return {'total': total(values)}\n")
    _commit(root, "fix: keep invoice rounding in cents", "2026-03-05T09:00:00+00:00")

    _write(root, "src/other.py", "def other(flag=None):\n    return flag is not None\n")
    _write(root, "src/unrelated.py", "def cache_key(name):\n    return name.lower()\n")
    _commit(root, "fix: keep the experiment flag explicit", "2026-03-06T09:00:00+00:00")

    _write(root, "AGENTS.md", (
        "# Notes\n\n## Pitfalls\n\n"
        "- **Do not round invoice totals twice.** `src/legacy.py` keeps invoice arithmetic in integer cents; "
        "use `tests/test_legacy.py` as the regression guard whenever invoice totals or formatting change.\n"
        "- **Keep the experimental flag explicit.** `src/other.py` is temporary experiment plumbing; do not make it "
        "part of a public code path without replacing the experiment contract first, and log every change near it "
        "in `notes/<issue>-<slug>.txt`.\n"
    ))
    _commit(root, "docs: record invoice lessons", "2026-03-10T09:00:00+00:00")

    _write(root, "src/legacy.py", "def total(values):\n    return sum(int(value) for value in values)\n")
    _write(root, "src/api.py", "from src.legacy import total\n\n\ndef response(values):\n    return {'total': total(values), 'kind': 'invoice'}\n")
    _write(root, "tests/test_legacy.py", "from src.legacy import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n\n\ndef test_integer_total():\n    assert total([1.2]) == 1\n")
    _commit(root, "fix: preserve invoice rounding", "2026-03-12T09:00:00+00:00")

    _write(root, "src/api.py", "from src.legacy import total\n\n\ndef response(values):\n    assert isinstance(values, list)\n    return {'total': total(values), 'kind': 'invoice'}\n")
    _write(root, "src/util.py", "def clamp(value):\n    return min(100, max(0, value))\n")
    _commit(root, "fix: tighten API validation", "2026-03-14T09:00:00+00:00")

    _write(root, "src/unrelated.py", "def cache_key(name):\n    return name.strip().lower()\n")
    _write(root, "notes/16-cache-keys.txt", "cache keys are normalised\n")
    _commit(root, "fix: normalize cache keys", "2026-03-16T09:00:00+00:00")
    return root


def test_replay_counts_and_an_indirect_example(tmp_path, monkeypatch):
    root = make_replay_repo(tmp_path / "repo")
    histories = []
    real_ingest = replay_module.ingest_repo

    def spy_ingest(*args, **kwargs):
        histories.append(kwargs["history"])
        return real_ingest(*args, **kwargs)

    monkeypatch.setattr(replay_module, "ingest_repo", spy_ingest)
    result = replay_repo(root, "2026-03-10")

    assert histories == [4]
    assert result["repo"] == "repo"
    counts = result["counts"]
    assert counts["fixes"] == 3 and counts["changes"] == 6 and counts["new_files"] == 0
    assert counts["graph_warned"] == 5
    assert counts["indirect_warned"] == 3
    assert counts["useful"] == 2
    assert counts["false_alarms"] == 1
    assert counts["baseline_warned"] == 2
    assert counts["graph_only_warned"] == 3
    assert counts["unwarned"] == 1
    assert counts["commits_useful"] == 2

    rows = {row["subject"]: row for row in result["commits"]}
    assert rows["fix: preserve invoice rounding"]["useful"] == 1
    tighten = rows["fix: tighten API validation"]["changes"][0]
    assert tighten["warned"] is True and tighten["indirect"] is True and tighten["useful"] is False
    assert tighten["baseline_lessons"] == []
    normalize = rows["fix: normalize cache keys"]["changes"][0]
    assert normalize["file"] == "src/unrelated.py" and normalize["useful"] is True
    assert normalize["shared_files"] == ["notes/16-cache-keys.txt"]  # the lesson names it by a path template
    tighten_files = {change["file"]: change for change in rows["fix: tighten API validation"]["changes"]}
    assert tighten_files["src/util.py"]["warned"] is False

    example = next(row for row in result["examples"] if row["subject"] == "fix: preserve invoice rounding")
    assert example["file"] == "src/api.py" and example["useful"] is True and example["kind"] == "fix_commit"
    assert example["shared_files"] == ["src/legacy.py", "tests/test_legacy.py"]
    assert "Do not round invoice totals twice" in example["lesson_title"]

    by_template = next(row for row in result["examples"] if row["subject"] == "fix: normalize cache keys")
    assert by_template["useful"] is True and by_template["shared_files"] == ["notes/16-cache-keys.txt"]

    summary = format_replay(result)
    assert "indirect warnings: 3;" in summary and "false alarms: 1." in summary
    assert "the graph warned on 5 changes" in summary


def test_replay_asks_about_one_file_at_a_time(tmp_path, monkeypatch):
    # Asking about a whole commit at once makes the comparison with text search meaningless: a
    # lesson that names any file of the commit is also found by searching for that file's name.
    root = make_replay_repo(tmp_path / "repo")
    asked = []
    real_before = replay_module.before

    def spy_before(conn, repo, repo_root, file_args, **kwargs):
        asked.append(list(file_args))
        return real_before(conn, repo, repo_root, file_args, **kwargs)

    monkeypatch.setattr(replay_module, "before", spy_before)
    replay_repo(root, "2026-03-10")

    assert asked and all(len(files) == 1 for files in asked)
    assert not any(files[0].endswith(".md") for files in asked)


def test_replay_removes_the_worktree_when_ingest_fails(tmp_path, monkeypatch):
    root = make_replay_repo(tmp_path / "repo")

    def fail(*args, **kwargs):
        raise RuntimeError("ingest failed deliberately")

    monkeypatch.setattr(replay_module, "ingest_repo", fail)
    with pytest.raises(RuntimeError, match="ingest failed deliberately"):
        replay_repo(root, "2026-03-10")

    listed = subprocess.run(
        ["git", "-C", str(root), "worktree", "list", "--porcelain"],
        check=True, capture_output=True, text=True,
    ).stdout
    assert "forewarn-replay-worktree" not in listed
