"""Back-test Forewarn by replaying later fix commits against an older graph."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .gitutil import CommitInfo, ensure_repo, git
from .ids import norm_path
from .ingest import ingest_repo
from .query import baseline_matches, find_lessons
from .store import close_store, open_store, rows

_FIX_SUBJECT = re.compile(r"^(fix|bugfix|hotfix)(\s|\(|:|$)", re.IGNORECASE)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _commit_header(repo: Path, sha: str) -> dict:
    out = git(repo, "show", "-s", "--date=short", "--format=%H%x1f%ad%x1f%s", sha).strip()
    full, date, subject = out.split("\x1f", 2)
    return {"sha": full, "date": date, "subject": subject}


def resolve_anchor(repo: Path, until: str) -> dict:
    """Resolve a date (the whole day) or a commit-ish to the anchor commit."""
    if _DATE.match(until):
        sha = git(repo, "rev-list", "-1", "--before", f"{until}T23:59:59", "HEAD").strip()
        if not sha:
            raise RuntimeError(f"no commit exists on or before {until}")
        return _commit_header(repo, sha)
    sha = git(repo, "rev-parse", "--verify", f"{until}^{{commit}}").strip()
    return _commit_header(repo, sha)


def _ensure_ancestor(repo: Path, sha: str) -> None:
    proc = subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", sha, "HEAD"],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"anchor {sha} is not an ancestor of HEAD")


def commits_after(repo: Path, anchor_sha: str) -> list[CommitInfo]:
    """Non-merge commits after the anchor, newest first, with their changed files."""
    fmt = "%x1e%H%x1f%ad%x1f%s"
    raw = git(
        repo,
        "log",
        "--no-merges",
        "--no-renames",
        "--date=short",
        f"--format={fmt}",
        "--name-only",
        f"{anchor_sha}..HEAD",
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
        files = tuple(dict.fromkeys(norm_path(line.strip()) for line in lines[1:] if line.strip()))
        commits.append(CommitInfo(sha=sha, date=date, subject=subject, files=files))
    return commits


@contextmanager
def detached_worktree(repo: Path, sha: str):
    """A temporary detached worktree, removed even when the caller fails."""
    base = Path(tempfile.mkdtemp(prefix="forewarn-replay-worktree-"))
    path = base / repo.name
    created = False
    try:
        git(repo, "worktree", "add", "--detach", str(path), sha)
        created = True
        yield path
    finally:
        if created:
            try:
                git(repo, "worktree", "remove", "--force", str(path))
            except Exception:  # noqa: BLE001 - stale worktree metadata must not hide the original error
                shutil.rmtree(path, ignore_errors=True)
                git(repo, "worktree", "prune", check=False)
        shutil.rmtree(base, ignore_errors=True)


@contextmanager
def _replay_store(store_path: str | Path | None):
    if store_path:
        yield Path(store_path)
        return
    with tempfile.TemporaryDirectory(prefix="forewarn-replay-store-") as tmp:
        yield Path(tmp) / "replay.rl"


def _mention_map(conn, lesson_ids: list[str]) -> dict[str, set[str]]:
    if not lesson_ids:
        return {}
    found = rows(
        conn,
        """
        MATCH (l:Lesson)-[:MENTIONS]->(f:File)
        WHERE l.id IN $ids
        RETURN l.id AS lesson_id, f.path AS path
        """,
        {"ids": lesson_ids},
    )
    out: dict[str, set[str]] = {lesson_id: set() for lesson_id in lesson_ids}
    for row in found:
        out.setdefault(row["lesson_id"], set()).add(row["path"])
    return out


def _kind(entry: dict) -> str:
    return "direct" if entry["direct"] else "indirect"


def _example_row(commit: CommitInfo, entries: list[dict], relevant: set[str]) -> dict | None:
    if not entries:
        return None
    ordered = sorted(enumerate(entries), key=lambda item: (item[1]["lesson_id"] not in relevant, item[0]))
    for _, entry in ordered:
        for path in commit.files:
            if path in entry["matched_files"]:
                direct = any(item["file"] == path for item in entry["direct"])
                return {
                    "sha": commit.sha[:9],
                    "subject": commit.subject,
                    "file": path,
                    "lesson_id": entry["lesson_id"],
                    "lesson_title": entry["title"],
                    "kind": "direct" if direct else "indirect",
                    "relevant": entry["lesson_id"] in relevant,
                }
        if entry["matched_files"]:
            path = entry["matched_files"][0]
            return {
                "sha": commit.sha[:9],
                "subject": commit.subject,
                "file": path,
                "lesson_id": entry["lesson_id"],
                "lesson_title": entry["title"],
                "kind": _kind(entry),
                "relevant": entry["lesson_id"] in relevant,
            }
    return None


def replay_repo(repo_path: str | Path, until: str, *, limit: int = 100, store_path: str | Path | None = None, history: int | None = None) -> dict:
    """Build the graph at `until` and classify later fix commits against it."""
    root = ensure_repo(repo_path)
    anchor = resolve_anchor(root, until)
    _ensure_ancestor(root, anchor["sha"])
    fixes = [
        commit for commit in commits_after(root, anchor["sha"])
        if _FIX_SUBJECT.search(commit.subject)
    ][: max(0, int(limit))]

    table: list[dict] = []
    examples: list[dict] = []
    with _replay_store(store_path) as actual_store:
        conn = open_store(actual_store)
        try:
            with detached_worktree(root, anchor["sha"]) as worktree:
                if history is None:
                    history = int(git(worktree, "rev-list", "--count", "HEAD").strip())
                summary = ingest_repo(conn, worktree, history=history, store_path=actual_store)
                repo = summary.repo
                for commit in fixes:
                    touched = set(commit.files)
                    entries = find_lessons(conn, repo, worktree, list(commit.files), limit=20)
                    baseline = baseline_matches(conn, repo, list(commit.files), worktree)
                    lesson_ids = [entry["lesson_id"] for entry in entries]
                    baseline_ids = [entry["lesson_id"] for entry in baseline]
                    mentions = _mention_map(conn, sorted(set(lesson_ids + baseline_ids)))
                    graph_relevant = {lid for lid in lesson_ids if mentions.get(lid, set()) & touched}
                    baseline_relevant = {lid for lid in baseline_ids if mentions.get(lid, set()) & touched}
                    row = {
                        "sha": commit.sha,
                        "short_sha": commit.sha[:9],
                        "date": commit.date,
                        "subject": commit.subject,
                        "files": list(commit.files),
                        "graph_warned": bool(entries),
                        "graph_relevant": bool(graph_relevant),
                        "baseline_warned": bool(baseline),
                        "baseline_relevant": bool(baseline_relevant),
                        "graph_lessons": [
                            {
                                "lesson_id": entry["lesson_id"],
                                "title": entry["title"],
                                "strength": entry["strength"],
                                "kind": _kind(entry),
                                "relevant": entry["lesson_id"] in graph_relevant,
                            }
                            for entry in entries
                        ],
                        "baseline_lessons": [
                            {
                                "lesson_id": entry["lesson_id"],
                                "title": entry["title"],
                                "relevant": entry["lesson_id"] in baseline_relevant,
                            }
                            for entry in baseline
                        ],
                    }
                    table.append(row)
                    example = _example_row(commit, entries, graph_relevant)
                    if example is not None:
                        examples.append(example)
        finally:
            close_store(conn)

    counts = {
        "fixes": len(table),
        "graph_only_relevant": sum(row["graph_relevant"] and not row["baseline_relevant"] for row in table),
        "both_relevant": sum(row["graph_relevant"] and row["baseline_relevant"] for row in table),
        "graph_false_alarms": sum(row["graph_warned"] and not row["graph_relevant"] for row in table),
        "unwarned": sum(not row["graph_warned"] and not row["baseline_warned"] for row in table),
        "graph_warned": sum(row["graph_warned"] for row in table),
        "graph_relevant": sum(row["graph_relevant"] for row in table),
        "baseline_warned": sum(row["baseline_warned"] for row in table),
        "baseline_relevant": sum(row["baseline_relevant"] for row in table),
        "baseline_only_relevant": sum(row["baseline_relevant"] and not row["graph_relevant"] for row in table),
    }
    examples = sorted(examples, key=lambda row: not row["relevant"])[:10]
    return {
        "repo": repo,
        "anchor": {**anchor, "until": until},
        "limit": limit,
        "counts": counts,
        "examples": examples,
        "commits": table,
    }


def format_replay(result: dict) -> str:
    counts = result["counts"]
    anchor = result["anchor"]
    lines = [
        f"Replay anchor {anchor['sha'][:9]} ({anchor['date']}): {counts['fixes']} later fix commits; "
        f"graph-only relevant {counts['graph_only_relevant']}, both relevant {counts['both_relevant']}, "
        f"graph false alarms {counts['graph_false_alarms']}, unwarned {counts['unwarned']}."
    ]
    if result["examples"]:
        lines.append("Examples:")
        for row in result["examples"]:
            lines.append(f"  {row['sha']} {row['subject']} — {row['file']} — {row['lesson_title']} ({row['kind']})")
    else:
        lines.append("Examples: none")
    return "\n".join(lines)
