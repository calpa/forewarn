"""Wrap only the Git reads Forewarn needs; never modify the user's repository."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .ids import norm_path


class GitError(RuntimeError):
    """A Git command failed or this directory is not a Git repository."""


@dataclass(frozen=True)
class CommitInfo:
    sha: str
    date: str
    subject: str
    files: tuple[str, ...]


def git(repo: str | Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        message = proc.stderr.strip() or proc.stdout.strip() or "git failed"
        raise GitError(message)
    return proc.stdout


def ensure_repo(path: str | Path) -> Path:
    """Accept any directory inside a repository and return the worktree root."""
    candidate = Path(path).expanduser().resolve()
    out = git(candidate, "rev-parse", "--show-toplevel")
    return Path(out.strip()).resolve()


def remote_url(repo: str | Path) -> str | None:
    out = git(repo, "remote", "get-url", "origin", check=False).strip()
    return out or None


def head_sha(repo: str | Path) -> str | None:
    out = git(repo, "rev-parse", "--verify", "--quiet", "HEAD", check=False).strip()
    return out or None


def ls_files(repo: str | Path) -> list[str]:
    return [norm_path(line) for line in git(repo, "ls-files").splitlines() if line.strip()]


def log_commits(repo: str | Path, limit: int) -> list[CommitInfo]:
    """Read the subjects, dates, and changed files for the N most recent commits.

    Use ASCII record and unit separators between commits and fields so punctuation in
    commit subjects does not affect parsing. Filenames containing newlines are outside
    the scope of the hackathon MVP.
    """
    if limit <= 0 or head_sha(repo) is None:
        return []
    fmt = "%x1e%H%x1f%ad%x1f%s"
    raw = git(
        repo,
        "log",
        "--no-renames",
        "--date=short",
        f"--format={fmt}",
        "--name-only",
        "-n",
        str(limit),
    )
    commits: list[CommitInfo] = []
    for entry in raw.split("\x1e"):
        lines = entry.strip("\n").splitlines()
        if not lines or not lines[0].strip():
            continue
        parts = lines[0].strip().split("\x1f", 2)
        if len(parts) != 3:
            continue
        sha, date, subject = parts
        files = tuple(dict.fromkeys(norm_path(line) for line in lines[1:] if line.strip()))
        commits.append(CommitInfo(sha=sha, date=date, subject=subject, files=files))
    return commits
