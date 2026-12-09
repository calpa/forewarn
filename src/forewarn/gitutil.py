"""只包住 Forewarn 需要的 git 讀取；一律不修改使用者的 repo。"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .ids import norm_path


class GitError(RuntimeError):
    """git 指令失敗，或這個資料夾不是 git repo。"""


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
    """接受 repo 裡的任何一層，回傳真正的 worktree 根目錄。"""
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
    """讀最近 N 個提交的標題、日期、動到的檔案。

    用 ASCII record/unit separator 切 commit 與欄位，避免提交主旨裡的一般標點影響解析。
    檔名含換行的極端情況不在 hackathon 的 MVP 範圍內。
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
