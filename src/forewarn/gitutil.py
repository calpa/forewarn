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


def _git_bytes(repo: str | Path, *args: str, check: bool = True) -> bytes:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if check and proc.returncode != 0:
        message = (proc.stderr.strip() or proc.stdout.strip()).decode("utf-8", "replace") or "git failed"
        raise GitError(message)
    return proc.stdout


def git(repo: str | Path, *args: str, check: bool = True) -> str:
    return _git_bytes(repo, *args, check=check).decode("utf-8", "replace")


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
    """Tracked files and new ones not yet added; ignored files are left out.

    An agent's new test is worth indexing before it is committed. `-z` gives one NUL-terminated
    path per record, never quoted, whatever characters a name holds.
    """
    out = _git_bytes(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return list(dict.fromkeys(norm_path(path.decode("utf-8", "replace")) for path in out.split(b"\0") if path))


def _split_log(raw: bytes) -> list[CommitInfo]:
    """Split `git log --format=%x00… -z --name-only` output.

    Each record starts with a NUL. A commit's header carries its sha, date and subject around
    unit separators; the records that follow, up to the next NUL-terminated header, are its paths.
    """
    commits: list[CommitInfo] = []
    sha = date = subject = None
    files: list[str] = []

    def flush() -> None:
        if sha is not None:
            commits.append(CommitInfo(sha=sha, date=date, subject=subject, files=tuple(dict.fromkeys(files))))

    for record in raw.split(b"\0"):
        text = record.decode("utf-8", "replace")
        parts = text.split("\x1f", 2)
        if len(parts) == 3 and len(parts[0]) == 40 and all(char in "0123456789abcdef" for char in parts[0]):
            flush()
            sha, date, subject = parts
            files = []
        elif text.strip() and sha is not None:
            files.append(norm_path(text))
    flush()
    return commits


def log_commits(repo: str | Path, limit: int | None = None, *, revision: str = "HEAD") -> list[CommitInfo]:
    """Read the subjects, dates and changed files of recent non-merge commits.

    `revision` is any revision range: `HEAD` for the whole history, `abc..HEAD` for what landed
    after `abc`. Merge commits are left out: a merge lists every file of the merged branch as
    changed, which would make unrelated files look as if they change together.
    """
    args = ["log", "--no-merges", "--no-renames", "--date=short", "--format=%x00%H%x1f%ad%x1f%s", "--name-only", "-z"]
    if limit is not None:
        if limit <= 0 or head_sha(repo) is None:
            return []
        args += ["-n", str(limit)]
    args.append(revision)
    return _split_log(_git_bytes(repo, *args))
