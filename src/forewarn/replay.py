"""Back-test Forewarn by replaying later fix commits against an older graph."""

from __future__ import annotations

import re
import shutil
from fnmatch import fnmatchcase
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .gitutil import CommitInfo, ensure_repo, git, log_commits
from .ingest import ingest_repo
from .query import baseline_matches, before
from .store import close_store, open_store, rows

_FIX_SUBJECT = re.compile(r"^(fix|bugfix|hotfix)(\s|\(|:|$)", re.IGNORECASE)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# A fix commit is asked about one file at a time, the way an agent is about to edit one file.
# Documentation, lock files and snapshots are left out: the question is whether the graph warns
# before a code change, not whether it notices that the changelog changed again.
_NOT_ASKED_SUFFIXES = (".md", ".txt", ".rst", ".lock")
_NOT_ASKED_PREFIXES = ("docs/", ".changes/", ".github/")

# A lesson may name a kind of file rather than one file: `.changes/<PR-number>-<slug>.md`.
_TEMPLATE = re.compile(r"([A-Za-z0-9_.-]*/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]*<(?:[A-Za-z0-9_-]+)>[A-Za-z0-9_./<>-]*)")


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
    return log_commits(repo, None, revision=f"{anchor_sha}..HEAD")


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


def _templates(entry: dict) -> list[str]:
    """Path templates quoted in a lesson, turned into glob patterns for this comparison only."""
    out = []
    for match in _TEMPLATE.finditer(entry["text"] or ""):
        out.append(re.sub(r"<[^/<>]*>", "*", match.group(1)))
    return out


def _evidence(entry: dict) -> str:
    if entry["direct"]:
        return "direct"
    return "fix_commit" if entry["fix_commits"] else "co_changed"


def _asked(path: str) -> bool:
    return not path.startswith(_NOT_ASKED_PREFIXES) and not path.endswith(_NOT_ASKED_SUFFIXES) and "/__snapshots__/" not in path


def _example(commit: CommitInfo, change: dict) -> dict | None:
    lessons = change["graph_lessons"]
    if not lessons:
        return None
    # A useful warning is shown first; a false alarm shows the lesson that was off the mark.
    lesson = next((item for item in lessons if item["useful"]), lessons[0])
    return {
        "sha": commit.sha[:9],
        "subject": commit.subject,
        "file": change["file"],
        "lesson_id": lesson["lesson_id"],
        "lesson_title": lesson["title"],
        "kind": lesson["kind"],
        "useful": lesson["useful"],
        "shared_files": change["shared_files"],
    }


def replay_repo(repo_path: str | Path, until: str, *, limit: int = 100, store_path: str | Path | None = None, history: int | None = None) -> dict:
    """Build the graph as it was at `until` and ask it about later fixes, one file at a time.

    For every file a later fix commit changed, the old graph is asked about that file alone.
    An indirect warning counts as *useful* when the lesson it reached names another file that the
    same fix changed (a path template in the lesson, such as `.changes/<PR-number>-<slug>.md`,
    names every file that matches it): the fix itself confirms the connection the graph made.
    Asking about the whole commit at once would make the comparison with text search meaningless,
    because a lesson that names any file of the commit is also found by searching for that name.
    """
    root = ensure_repo(repo_path)
    anchor = resolve_anchor(root, until)
    _ensure_ancestor(root, anchor["sha"])
    fixes = [
        commit for commit in commits_after(root, anchor["sha"])
        if _FIX_SUBJECT.search(commit.subject)
    ][: max(0, int(limit))]

    table: list[dict] = []
    with _replay_store(store_path) as actual_store:
        conn = open_store(actual_store)
        try:
            with detached_worktree(root, anchor["sha"]) as worktree:
                if history is None:
                    history = int(git(worktree, "rev-list", "--count", "HEAD").strip())
                summary = ingest_repo(conn, worktree, history=history, store_path=actual_store)
                repo = summary.repo
                for commit in fixes:
                    changes: list[dict] = []
                    for path in commit.files:
                        if not _asked(path):
                            continue
                        report = before(conn, repo, worktree, [path], limit=20)
                        baseline = baseline_matches(conn, repo, [path], worktree)
                        lessons = report["lessons"]
                        mentions = _mention_map(conn, sorted({entry["lesson_id"] for entry in lessons}))
                        others = set(commit.files) - {path}
                        shared: dict[str, set[str]] = {}
                        for entry in lessons:
                            if entry["direct"]:
                                continue
                            patterns = _templates(entry)
                            shared[entry["lesson_id"]] = (mentions.get(entry["lesson_id"], set()) & others) | {
                                file for file in others if any(fnmatchcase(file, pattern) for pattern in patterns)}
                        useful = [lesson_id for lesson_id, files in shared.items() if files]
                        changes.append({
                            "file": path,
                            "unknown": path in report["unknown"],
                            "warned": bool(lessons),
                            "direct": any(entry["direct"] for entry in lessons),
                            "indirect": any(not entry["direct"] for entry in lessons),
                            "useful": bool(useful),
                            "shared_files": sorted(set().union(*(shared[lesson_id] for lesson_id in useful))) if useful else [],
                            "graph_lessons": [
                                {
                                    "lesson_id": entry["lesson_id"],
                                    "title": entry["title"],
                                    "strength": entry["strength"],
                                    "kind": _evidence(entry),
                                    "useful": entry["lesson_id"] in useful,
                                }
                                for entry in lessons
                            ],
                            "baseline_lessons": [entry["lesson_id"] for entry in baseline],
                        })
                    table.append({
                        "sha": commit.sha,
                        "short_sha": commit.sha[:9],
                        "date": commit.date,
                        "subject": commit.subject,
                        "files": list(commit.files),
                        "changes": changes,
                        "warned": sum(change["warned"] for change in changes),
                        "useful": sum(change["useful"] for change in changes),
                    })
        finally:
            close_store(conn)

    asked = [change for row in table for change in row["changes"]]
    known = [change for change in asked if not change["unknown"]]
    counts = {
        "fixes": len(table),
        "changes": len(asked),
        "new_files": len(asked) - len(known),
        "graph_warned": sum(change["warned"] for change in known),
        "direct_warned": sum(change["direct"] for change in known),
        "indirect_warned": sum(change["indirect"] for change in known),
        "useful": sum(change["useful"] for change in known),
        "false_alarms": sum(change["indirect"] and not change["useful"] for change in known),
        "baseline_warned": sum(bool(change["baseline_lessons"]) for change in known),
        "graph_only_warned": sum(change["warned"] and not change["baseline_lessons"] for change in known),
        "unwarned": sum(not change["warned"] for change in known),
        "commits_warned": sum(row["warned"] > 0 for row in table),
        "commits_useful": sum(row["useful"] > 0 for row in table),
    }
    hits, misses = [], []
    for row, commit in zip(table, fixes):
        for change in row["changes"]:
            example = _example(commit, change)
            if example is None:
                continue
            (hits if example["useful"] else misses).append(example)
    return {
        "repo": repo,
        "anchor": {**anchor, "until": until},
        "limit": limit,
        "counts": counts,
        "examples": hits[:8] + misses[:8],
        "commits": table,
    }


def format_replay(result: dict) -> str:
    counts = result["counts"]
    anchor = result["anchor"]
    lines = [
        f"Replay anchor {anchor['sha'][:9]} ({anchor['date']}): {counts['fixes']} later fix commits, "
        f"{counts['changes']} file changes in them, each asked about on its own.",
        f"  the graph warned on {counts['graph_warned']} changes; a text search for the file name alone on "
        f"{counts['baseline_warned']}; the graph only on {counts['graph_only_warned']}.",
        f"  indirect warnings: {counts['indirect_warned']}; useful (the lesson names another file the same fix changed): "
        f"{counts['useful']}; false alarms: {counts['false_alarms']}.",
        f"  fixes with a useful warning: {counts['commits_useful']} of {counts['fixes']}; changes with no warning: "
        f"{counts['unwarned']}; files that did not exist at the anchor: {counts['new_files']}.",
    ]
    if result["examples"]:
        lines.append("Examples, useful first, then false alarms:")
        for row in result["examples"]:
            shared = f"; the fix also changed {', '.join(row['shared_files'])}" if row["useful"] else ""
            lines.append(f"  {'useful' if row['useful'] else 'false alarm'}: {row['sha']} {row['subject']} — "
                         f"{row['file']} — {row['lesson_title']} ({row['kind']}){shared}")
    else:
        lines.append("Examples: none")
    return "\n".join(lines)
