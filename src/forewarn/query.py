"""The core query: `before`, the text baseline, and `audit`.

Traversal and filtering run inside Relate (Cypher). Python only scores the small candidate
set and formats it. Every lesson comes back with the evidence that connected it, so a reader
can ask "why is this one about my change?" and get a path made of nodes and relationships.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from . import store
from .ids import file_id, norm_path

# Evidence strength of each way a lesson can be connected to a file.
DIRECT = 1.0
FIX_COMMIT = 0.6
FIX_COMMIT_STEP = 0.1
FIX_COMMIT_MAX = 0.9
CO_CHANGED = 0.3
CO_CHANGED_SATURATE = 5
GUARD_BONUS = 0.2

KINDS = ("direct", "fix_commit", "co_changed")

_LESSON_SELECT = (
    "l.id AS lesson_id, l.title AS title, l.text AS text, l.section AS section, l.source AS source, "
    "l.source_ref AS source_ref, l.confidence AS confidence, l.symbols AS symbols"
)


def normalize_input_path(repo_root: str | Path | None, value: str) -> str:
    """Make a user-supplied path relative to the repository root when it is inside it."""
    text = str(value).strip()
    if repo_root is not None and not PurePosixPath(text).is_absolute():
        root = Path(repo_root).resolve()
        try:
            candidate = (root / text).resolve()
            return norm_path(str(candidate.relative_to(root)))
        except (ValueError, OSError):
            pass
    return norm_path(text)


def _ids(conn, repo: str, repo_root, file_args) -> list[str]:
    return [file_id(repo, normalize_input_path(repo_root, value)) for value in file_args]


def _direct_rows(conn, ids: list[str]) -> list[dict]:
    return store.rows(
        conn,
        f"""
        MATCH (l:Lesson)-[m:MENTIONS]->(f:File)
        WHERE f.id IN $ids
        RETURN {_LESSON_SELECT}, f.path AS file, m.via AS via
        """,
        {"ids": ids},
    )


def _fix_rows(conn, ids: list[str]) -> list[dict]:
    return store.rows(
        conn,
        f"""
        MATCH (l:Lesson)-[:MENTIONS]->(g:File)<-[:TOUCHED]-(c:Commit)-[:TOUCHED]->(f:File)
        WHERE f.id IN $ids AND c.is_fix = true
        RETURN {_LESSON_SELECT}, f.path AS file, g.path AS lesson_file,
               c.sha AS commit_sha, c.subject AS commit_subject, c.date AS commit_date
        """,
        {"ids": ids},
    )


def _co_rows(conn, ids: list[str]) -> list[dict]:
    # CO_CHANGED is stored once per pair; the undirected pattern reads it from either end.
    return store.rows(
        conn,
        f"""
        MATCH (l:Lesson)-[:MENTIONS]->(g:File)-[cc:CO_CHANGED]-(f:File)
        WHERE f.id IN $ids
        RETURN {_LESSON_SELECT}, f.path AS file, g.path AS lesson_file,
               cc.count AS count, cc.first AS first, cc.last AS last
        """,
        {"ids": ids},
    )


def _guard_rows(conn, lesson_ids: list[str]) -> list[dict]:
    return store.rows(
        conn,
        """
        MATCH (t:Test)-[g:GUARDS]->(l:Lesson)
        WHERE l.id IN $ids
        RETURN l.id AS lesson_id, t.id AS test_id, t.path AS test_path, t.name AS test_name,
               t.framework AS framework, t.exists AS test_exists,
               g.status AS status, g.how AS how, g.verified_at AS verified_at,
               g.verified_by AS verified_by, g.note AS note
        """,
        {"ids": lesson_ids},
    )


def _new_entry(row: dict) -> dict:
    return {
        "lesson_id": row["lesson_id"],
        "title": row["title"],
        "text": row["text"],
        "section": row["section"],
        "source": row["source"],
        "source_ref": row["source_ref"],
        "confidence": row["confidence"],
        "symbols": row["symbols"],
        "direct": [],
        "fix_commits": [],
        "co_changed": [],
        "guards": [],
        "strength": 0.0,
        "matched_files": [],
    }


def find_lessons(conn, repo: str, repo_root: str | Path | None, file_args, limit: int = 5, ablate=()) -> list[dict]:
    """Lessons connected to `file_args` by direct mention, a shared fix commit, or co-change."""
    ablate = set(ablate or ())
    files = list(file_args or [])
    if not files:
        return []
    ids = _ids(conn, repo, repo_root, files)
    entries: dict[str, dict] = {}

    def entry_for(row: dict) -> dict:
        return entries.setdefault(row["lesson_id"], _new_entry(row))

    if "direct" not in ablate:
        for row in _direct_rows(conn, ids):
            entry = entry_for(row)
            item = {"file": row["file"], "via": row["via"]}
            if item not in entry["direct"]:
                entry["direct"].append(item)
    if "fix_commit" not in ablate:
        for row in _fix_rows(conn, ids):
            entry = entry_for(row)
            item = {
                "file": row["file"],
                "lesson_file": row["lesson_file"],
                "sha": row["commit_sha"],
                "subject": row["commit_subject"],
                "date": row["commit_date"],
            }
            if item not in entry["fix_commits"]:
                entry["fix_commits"].append(item)
    if "co_changed" not in ablate:
        for row in _co_rows(conn, ids):
            entry = entry_for(row)
            item = {
                "file": row["file"],
                "lesson_file": row["lesson_file"],
                "count": row["count"],
                "first": row["first"],
                "last": row["last"],
            }
            if item not in entry["co_changed"]:
                entry["co_changed"].append(item)

    if not entries:
        return []
    for row in _guard_rows(conn, sorted(entries)):
        entries[row["lesson_id"]]["guards"].append(
            {key: row[key] for key in (
                "test_id", "test_path", "test_name", "framework", "test_exists",
                "status", "how", "verified_at", "verified_by", "note",
            )}
        )

    for entry in entries.values():
        strength = 0.0
        if entry["direct"]:
            strength = DIRECT
        if entry["fix_commits"]:
            distinct = len({item["sha"] for item in entry["fix_commits"]})
            strength = max(strength, min(FIX_COMMIT_MAX, FIX_COMMIT + FIX_COMMIT_STEP * (distinct - 1)))
        if entry["co_changed"]:
            strength = max(strength, CO_CHANGED * min(1.0, max(item["count"] for item in entry["co_changed"]) / CO_CHANGED_SATURATE))
        if any(guard["status"] == "confirmed" for guard in entry["guards"]):
            strength += GUARD_BONUS
        entry["strength"] = round(strength, 3)
        entry["matched_files"] = sorted({
            item["file"] for key in ("direct", "fix_commits", "co_changed") for item in entry[key]
        })
        entry["guards"].sort(key=lambda guard: (guard["status"] != "confirmed", guard["test_name"] or ""))

    ordered = sorted(entries.values(), key=lambda item: (-item["strength"], item["title"]))
    return ordered[: max(0, int(limit))]


def baseline_matches(conn, repo: str, file_args, repo_root: str | Path | None) -> list[dict]:
    """Text-only comparison: a lesson counts when its text contains a path or a file name. No graph."""
    files = list(file_args or [])
    if not files:
        return []
    names = sorted({
        name
        for value in files
        for name in (normalize_input_path(repo_root, value), normalize_input_path(repo_root, value).rsplit("/", 1)[-1])
        if name
    })
    rows = store.rows(conn, "MATCH (l:Lesson {repo: $repo}) RETURN l.id AS lesson_id, l.title AS title, l.text AS text", {"repo": repo})
    out = []
    for row in rows:
        matched = sorted(name for name in names if name in (row["text"] or ""))
        if matched:
            out.append({"lesson_id": row["lesson_id"], "title": row["title"], "matched": matched})
    return out


def _kind(entry: dict) -> str:
    if entry["direct"]:
        return "direct"
    if entry["fix_commits"]:
        return "fix_commit"
    return "co_changed"


def format_before(entries: list[dict], baseline: list[dict] | None = None) -> str:
    lines: list[str] = []
    if baseline is not None:
        lines.append(f"Baseline text search: {len(baseline)} lesson(s)")
        for item in baseline:
            lines.append(f"  - {item['lesson_id']} {item['title']} (matched {', '.join(item['matched'])})")
    if not entries:
        lines.append("No connected lessons found.")
        return "\n".join(lines)
    lines.append(f"Connected lessons: {len(entries)}")
    for entry in entries:
        lines.append(f"  {entry['lesson_id']}. {entry['title']} [{_kind(entry)}] "
                     f"(strength={entry['strength']:.2f} confidence={entry['confidence']} source={entry['source_ref']})")
        lines.append(f"     matched files: {', '.join(entry['matched_files'])}")
        for item in entry["direct"]:
            lines.append(f"     direct: Lesson -MENTIONS({item['via']})-> {item['file']}")
        shown = entry["fix_commits"][:3]
        for item in shown:
            lines.append(f"     fix evidence: Lesson -MENTIONS-> {item['lesson_file']} <-TOUCHED- "
                         f"{item['sha'][:9]} ({item['subject']}) -TOUCHED-> {item['file']}")
        if len(entry["fix_commits"]) > len(shown):
            lines.append(f"     … {len(entry['fix_commits']) - len(shown)} more fix-commit evidence row(s)")
        for item in entry["co_changed"][:3]:
            lines.append(f"     co-change evidence: Lesson -MENTIONS-> {item['lesson_file']} "
                         f"-CO_CHANGED(count={item['count']})- {item['file']}")
        if len(entry["co_changed"]) > 3:
            lines.append(f"     … {len(entry['co_changed']) - 3} more co-change evidence row(s)")
        if entry["guards"]:
            lines.append("     guards:")
            for guard in entry["guards"]:
                mark = "exists" if guard["test_exists"] else "missing"
                lines.append(f"       - {guard['test_name']} ({guard['status']}, {guard['how']}, {mark}): {guard['test_id']}")
        else:
            lines.append("     guards: no recorded guard")
    return "\n".join(lines)


def audit_data(conn, repo: str) -> dict:
    stale_rows = store.rows(
        conn,
        """
        MATCH (l:Lesson {repo: $repo})-[:MENTIONS]->(f:File)
        WHERE f.exists = false
        RETURN l.id AS lesson_id, l.title AS title, l.source_ref AS source_ref, f.path AS path
        """,
        {"repo": repo},
    )
    stale: dict[str, dict] = {}
    for row in stale_rows:
        item = stale.setdefault(row["lesson_id"], {
            "lesson_id": row["lesson_id"], "title": row["title"], "source_ref": row["source_ref"], "missing_files": []})
        if row["path"] not in item["missing_files"]:
            item["missing_files"].append(row["path"])
    lessons = store.rows(conn, "MATCH (l:Lesson {repo: $repo}) RETURN l.id AS lesson_id, l.title AS title, l.source_ref AS source_ref", {"repo": repo})
    confirmed = {
        row["lesson_id"]
        for row in store.rows(
            conn,
            """
            MATCH (:Test)-[g:GUARDS]->(l:Lesson {repo: $repo})
            WHERE g.status = 'confirmed'
            RETURN DISTINCT l.id AS lesson_id
            """,
            {"repo": repo},
        )
    }
    unguarded = [item for item in lessons if item["lesson_id"] not in confirmed]
    return {
        "lesson_count": len(lessons),
        "stale": sorted(stale.values(), key=lambda item: item["lesson_id"]),
        "unguarded": sorted(unguarded, key=lambda item: item["lesson_id"]),
    }


def format_audit(data: dict) -> str:
    lines = [f"Lessons audited: {data['lesson_count']}"]
    lines.append("Stale paths:")
    if data["stale"]:
        for item in data["stale"]:
            lines.append(f"  - [{item['lesson_id']}] {item['title']} ({item['source_ref']}): {', '.join(item['missing_files'])}")
    else:
        lines.append("  none")
    lines.append("Lessons without confirmed guards:")
    for item in data["unguarded"]:
        lines.append(f"  - [{item['lesson_id']}] {item['title']} ({item['source_ref']}) — no recorded guard")
    if not data["unguarded"]:
        lines.append("  none")
    return "\n".join(lines)
