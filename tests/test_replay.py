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
    _write(root, "tests/test_legacy.py", "from src.legacy import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n")
    _commit(root, "initial invoice service", "2026-03-01T09:00:00+00:00")

    _write(root, "src/legacy.py", "def total(values):\n    return sum(round(value) for value in values)\n")
    _write(root, "src/api.py", "from src.legacy import total\n\n\ndef response(values):\n    return {'total': total(values)}\n")
    _commit(root, "fix: keep invoice rounding in cents", "2026-03-05T09:00:00+00:00")

    _write(root, "AGENTS.md", (
        "# Notes\n\n## Pitfalls\n\n"
        "- **Do not round invoice totals twice.** `src/legacy.py` keeps invoice arithmetic in integer cents; "
        "use `tests/test_legacy.py` as the regression guard whenever invoice totals or formatting change.\n"
        "- **Keep the experimental flag explicit.** `src/other.py` is temporary experiment plumbing; do not make it "
        "part of a public code path without replacing the experiment contract first.\n"
    ))
    _commit(root, "docs: record invoice lessons", "2026-03-10T09:00:00+00:00")

    _write(root, "src/legacy.py", "def total(values):\n    return sum(int(value) for value in values)\n")
    _write(root, "src/api.py", "from src.legacy import total\n\n\ndef response(values):\n    return {'total': total(values), 'kind': 'invoice'}\n")
    _write(root, "tests/test_legacy.py", "from src.legacy import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n\n\ndef test_integer_total():\n    assert total([1.2]) == 1\n")
    _commit(root, "fix: preserve invoice rounding", "2026-03-12T09:00:00+00:00")

    _write(root, "src/api.py", "from src.legacy import total\n\n\ndef response(values):\n    assert isinstance(values, list)\n    return {'total': total(values), 'kind': 'invoice'}\n")
    _commit(root, "fix: tighten API validation", "2026-03-14T09:00:00+00:00")

    _write(root, "src/unrelated.py", "def cache_key(name):\n    return name.strip().lower()\n")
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

    assert histories == [3]
    assert result["repo"] == "repo"
    assert result["counts"]["fixes"] == 3
    assert result["counts"]["graph_only_relevant"] == 0
    assert result["counts"]["both_relevant"] == 1
    assert result["counts"]["graph_false_alarms"] == 1
    assert result["counts"]["unwarned"] == 1

    rows = {row["subject"]: row for row in result["commits"]}
    assert rows["fix: preserve invoice rounding"]["graph_relevant"] is True
    assert rows["fix: tighten API validation"]["graph_warned"] is True
    assert rows["fix: tighten API validation"]["graph_relevant"] is False
    assert rows["fix: normalize cache keys"]["graph_warned"] is False
    assert rows["fix: normalize cache keys"]["baseline_warned"] is False

    example = next(row for row in result["examples"] if row["subject"] == "fix: preserve invoice rounding")
    assert example["file"] == "src/api.py"
    assert example["kind"] == "indirect"
    assert "Do not round invoice totals twice" in example["lesson_title"]

    summary = format_replay(result)
    assert "graph-only relevant 0, both relevant 1, graph false alarms 1, unwarned 1" in summary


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
