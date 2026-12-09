"""The record and guard write actions. IDs are deterministic, so retries do not duplicate incidents."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from .ids import file_id, incident_id, lesson_id, norm_path, test_id
from .lessons import test_framework
from .query import normalize_input_path
from .store import rows


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def find_lesson(conn, repo: str, ref: str) -> dict | None:
    exact = rows(
        conn,
        "MATCH (l:Lesson {repo: $repo, id: $id}) RETURN l.id AS id, l.title AS title, l.text AS text, l.confidence AS confidence",
        {"repo": repo, "id": ref},
    )
    if exact:
        return exact[0]
    matches = rows(
        conn,
        "MATCH (l:Lesson {repo: $repo}) WHERE l.id STARTS WITH $prefix RETURN l.id AS id, l.title AS title, l.text AS text, l.confidence AS confidence",
        {"repo": repo, "prefix": ref},
    )
    return matches[0] if len(matches) == 1 else None


def _atomic(conn, operation):
    conn.autocommit = False
    try:
        result = operation()
        conn.commit()
    except Exception:
        conn.rollback()
        conn.autocommit = True
        raise
    conn.autocommit = True
    return result


def record_incident(
    conn,
    repo: str,
    repo_root: str | Path,
    *,
    lesson_ref: str,
    summary: str,
    files: list[str] | tuple[str, ...] = (),
    title: str | None = None,
    text: str | None = None,
) -> dict:
    def operation() -> dict:
        if lesson_ref == "new":
            if not title or not text:
                raise ValueError("--lesson new requires both --title and --text")
            lid = lesson_id(repo, "agent", text)
            conn.execute(
                """
                MERGE (l:Lesson {id: $id})
                SET l += $props
                """,
                {
                    "id": lid,
                    "props": {
                        "id": lid,
                        "repo": repo,
                        "title": title[:80],
                        "text": text,
                        "section": "agent",
                        "source": "agent",
                        "source_ref": "agent",
                        "source_sha": "",
                        "confidence": "agent",
                        "symbols": [],
                    },
                },
            )
        else:
            lesson = find_lesson(conn, repo, lesson_ref)
            if not lesson:
                raise ValueError(f"Lesson not found: {lesson_ref}")
            lid = lesson["id"]

        paths = [normalize_input_path(repo_root, value) for value in files]
        iid = incident_id(lid, summary, paths)
        recorded_at = _now()
        conn.execute(
            "MERGE (i:Incident {id: $id}) SET i += $props",
            {"id": iid, "props": {"id": iid, "summary": summary, "repo": repo, "recorded_at": recorded_at, "origin": "cli"}},
        )
        conn.execute("MATCH (i:Incident {id: $iid}), (l:Lesson {id: $lid}) MERGE (i)-[:HIT]->(l)", {"iid": iid, "lid": lid})
        for path in paths:
            fid = file_id(repo, path)
            exists = (Path(repo_root) / path).is_file()
            conn.execute(
                "MERGE (f:File {id: $id}) SET f.repo = $repo, f.path = $path, f.exists = $exists",
                {"id": fid, "repo": repo, "path": path, "exists": exists},
            )
            conn.execute("MATCH (i:Incident {id: $iid}), (f:File {id: $fid}) MERGE (i)-[:TOUCHED]->(f)", {"iid": iid, "fid": fid})
        return {"incident_id": iid, "lesson_id": lid, "files": paths, "recorded_at": recorded_at}

    return _atomic(conn, operation)


def resolve_test(conn, repo: str, repo_root: str | Path, test_ref: str) -> str | None:
    """The id of the test a reference names, creating nothing.

    A reference is a test id, `path::name` (one test function), a test file path (the file's
    own node), or a bare test name. A function reference must never fall back to the file:
    that used to overwrite the function's node with a bogus path.
    """
    ref = test_ref.strip()
    for candidate in (ref, f"{repo}:{ref}"):
        exact = rows(conn, "MATCH (t:Test {repo: $repo, id: $id}) RETURN t.id AS id", {"repo": repo, "id": candidate})
        if exact:
            return exact[0]["id"]
    path, _, name = normalize_input_path(repo_root, ref).partition("::")
    if name:
        hit = rows(conn, "MATCH (t:Test {repo: $repo, path: $path, name: $name}) RETURN t.id AS id", {"repo": repo, "path": path, "name": name})
        return hit[0]["id"] if len(hit) == 1 else None
    hits = rows(conn, "MATCH (t:Test {repo: $repo, path: $path}) RETURN t.id AS id", {"repo": repo, "path": path})
    if len(hits) == 1:
        return hits[0]["id"]
    if len(hits) > 1:
        # Several test functions share the file and the reference is the file: use a node for the file itself.
        file_node = test_id(repo, path, PurePosixPath(path).name)
        return file_node if any(row["id"] == file_node for row in hits) else sorted(row["id"] for row in hits)[0]
    by_name = rows(conn, "MATCH (t:Test {repo: $repo, name: $name}) RETURN t.id AS id", {"repo": repo, "name": ref})
    if len(by_name) == 1:
        return by_name[0]["id"]
    return None


def confirm_guard(
    conn,
    repo: str,
    repo_root: str | Path,
    *,
    lesson_ref: str,
    test_ref: str,
    note: str | None = None,
    by: str | None = None,
) -> dict:
    def operation() -> dict:
        lesson = find_lesson(conn, repo, lesson_ref)
        if not lesson:
            raise ValueError(f"Lesson not found: {lesson_ref}")

        tid = resolve_test(conn, repo, repo_root, test_ref)
        if tid is None:
            raise ValueError(f"No test matches {test_ref!r}")

        verified_at = _now()
        conn.execute(
            """
            MATCH (t:Test {id: $tid}), (l:Lesson {id: $lid})
            MERGE (t)-[g:GUARDS]->(l)
            SET g.status = 'confirmed', g.verified_at = $verified_at, g.verified_by = $by, g.note = $note,
                g.how = coalesce(g.how, 'named')
            """,
            {"tid": tid, "lid": lesson["id"], "verified_at": verified_at, "by": by, "note": note},
        )
        return {"lesson_id": lesson["id"], "test_id": tid, "status": "confirmed", "verified_at": verified_at}

    return _atomic(conn, operation)
