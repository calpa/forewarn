"""Ingest repository files, lessons, tests, and Git history into Relate."""

from __future__ import annotations

import glob
import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path, PurePosixPath

from .gitutil import ensure_repo, head_sha, log_commits, ls_files, remote_url
from .ids import commit_id, file_id, lesson_id, norm_path, repo_id, test_id
from .lessons import extract_file_mentions, is_test_path, parse_lessons, python_test_names, stem_test_basenames, test_framework
from .store import rows

_FIX_SUBJECT = re.compile(r"^(fix|bugfix|hotfix)(\s|\(|:|$)", re.IGNORECASE)
_GENERATED = re.compile(r"(^|/)(dist|build)/|(^|/)[^/]*\.min\.[^/]+$|(^|/)(package-lock\.json|pnpm-lock\.yaml|yarn\.lock)$|\.lock$")


@dataclass(frozen=True)
class IngestSummary:
    repo: str
    store: str
    files: int
    lessons: int
    tests: int
    mentions: int
    candidate_guards: int
    fix_commits: int
    touched: int
    co_changed: int
    head_sha: str | None


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _inside_repo(root: Path, path: Path) -> str | None:
    try:
        return norm_path(str(path.resolve().relative_to(root)))
    except ValueError:
        return None


def lesson_sources(root: Path, extra_globs: list[str] | tuple[str, ...]) -> list[str]:
    sources: list[str] = []
    for name in ("AGENTS.md", "CLAUDE.md"):
        if (root / name).is_file():
            sources.append(name)
    for pattern in extra_globs:
        matches = glob.glob(str(root / pattern), recursive=True)
        for match in sorted(matches):
            path = Path(match)
            if path.is_file():
                rel = _inside_repo(root, path)
                if rel:
                    sources.append(rel)
    return list(dict.fromkeys(sources))


def collect_repo_model(root: Path, extra_globs: list[str] | tuple[str, ...], history_limit: int | None) -> dict:
    remote = remote_url(root)
    head = head_sha(root)
    repo = repo_id(remote, root.name)
    tracked = ls_files(root)
    ingested_at = _utc_now()

    # A file deleted from the working tree but still in the index counts as gone: that is what
    # an agent working in the checkout sees.
    tracked = [path for path in tracked if (root / path).is_file()]
    file_rows: dict[str, dict] = {}
    for path in tracked:
        fid = file_id(repo, path)
        file_rows[fid] = {
            "id": fid,
            "repo": repo,
            "path": path,
            "exists": True,
        }

    sources = lesson_sources(root, extra_globs)
    lessons: list[dict] = []
    mentions: list[dict] = []
    mentioned_paths: set[str] = set()
    for source in sources:
        content = (root / source).read_text(encoding="utf-8", errors="replace")
        source_sha = hashlib.sha1(content.encode("utf-8")).hexdigest()
        for parsed in parse_lessons(content, source):
            found, symbols = extract_file_mentions(parsed.text, tracked)
            lid = lesson_id(repo, source, parsed.text)
            lessons.append(
                {
                    "id": lid,
                    "repo": repo,
                    "title": parsed.title,
                    "text": parsed.text,
                    "section": parsed.section,
                    "source": source,
                    "source_ref": parsed.source_ref,
                    "source_sha": source_sha,
                    "confidence": parsed.confidence,
                    "symbols": symbols,
                }
            )
            for mention in found:
                mentioned_paths.add(mention["path"])
                mentions.append(
                    {
                        "lesson_id": lid,
                        "file_id": file_id(repo, mention["path"]),
                        "path": mention["path"],
                        "via": mention["via"],
                    }
                )

    tests: list[dict] = []
    tests_by_path: dict[str, list[dict]] = defaultdict(list)
    test_paths = [path for path in tracked if is_test_path(path)]
    for path in test_paths:
        framework = test_framework(path)
        # Every test file is one Test node of its own. A lesson that names the file is
        # connected to that node, not to every test function inside it.
        file_row = {
            "id": file_id(repo, path),
            "repo": repo,
            "path": path,
            "name": PurePosixPath(path).name,
            "framework": framework,
            "exists": True,
        }
        tests.append(file_row)
        tests_by_path[path].append(file_row)
        names: list[str] = []
        if path.endswith(".py"):
            content = (root / path).read_text(encoding="utf-8", errors="replace")
            names = python_test_names(content)
        for name in names:
            tid = test_id(repo, path, name)
            tests.append({
                "id": tid,
                "repo": repo,
                "path": path,
                "name": name,
                "framework": framework,
                "exists": True,
            })

    guards_by_pair: dict[tuple[str, str], dict] = {}
    for mention in mentions:
        path = mention["path"]
        candidates: list[tuple[dict, str]] = []
        if path in tests_by_path:
            candidates.extend((test, "mentioned") for test in tests_by_path[path])
        variants = stem_test_basenames(path)
        if variants:
            for test_path, test_rows in tests_by_path.items():
                if PurePosixPath(test_path).name in variants:
                    candidates.extend((test, "stem") for test in test_rows)
        for test, how in candidates:
            key = (test["id"], mention["lesson_id"])
            previous = guards_by_pair.get(key)
            if previous is None or (previous["how"] != "mentioned" and how == "mentioned"):
                guards_by_pair[key] = {"test_id": test["id"], "lesson_id": mention["lesson_id"], "how": how}
    guards = list(guards_by_pair.values())

    commits = log_commits(root, history_limit or 0) if history_limit else []
    anchors = set(mentioned_paths) | set(test_paths)
    fix_rows: list[dict] = []
    touched: list[dict] = []
    pair_stats: dict[tuple[str, str], dict] = {}
    historical_paths: set[str] = set()

    for commit in commits:
        files = list(dict.fromkeys(commit.files))
        useful_files = [path for path in files if not _GENERATED.search(path)]
        anchor_hit = any(path in anchors for path in files)
        if _FIX_SUBJECT.search(commit.subject) and anchor_hit:
            cid = commit_id(repo, commit.sha)
            fix_rows.append(
                {
                    "id": cid,
                    "repo": repo,
                    "sha": commit.sha,
                    "subject": commit.subject,
                    "date": commit.date,
                    "is_fix": True,
                }
            )
            for path in files[:50]:
                historical_paths.add(path)
                touched.append({"commit_id": cid, "file_id": file_id(repo, path), "path": path})

        if 1 < len(useful_files) <= 50:
            for a, b in combinations(sorted(set(useful_files)), 2):
                if a not in anchors and b not in anchors:
                    continue
                ida, idb = file_id(repo, a), file_id(repo, b)
                left, right = (ida, idb) if ida < idb else (idb, ida)
                key = (left, right)
                stat = pair_stats.setdefault(
                    key,
                    {"count": 0, "first": commit.date, "last": commit.date, "a_path": a, "b_path": b},
                )
                stat["count"] += 1
                stat["first"] = min(stat["first"], commit.date)
                stat["last"] = max(stat["last"], commit.date)

    # Keep at most 50 co-change neighbors per file, preferring edges with higher counts.
    degrees: defaultdict[str, int] = defaultdict(int)
    co_rows: list[dict] = []
    ordered = sorted(pair_stats.items(), key=lambda item: (-item[1]["count"], item[0]))
    for (left, right), stat in ordered:
        if degrees[left] >= 50 or degrees[right] >= 50:
            continue
        degrees[left] += 1
        degrees[right] += 1
        co_rows.append(
            {
                "a_id": left,
                "b_id": right,
                "count": stat["count"],
                "first": stat["first"],
                "last": stat["last"],
            }
        )

    for path in sorted(historical_paths - set(tracked)):
        fid = file_id(repo, path)
        file_rows.setdefault(fid, {"id": fid, "repo": repo, "path": path, "exists": False})

    return {
        "repo": repo,
        "remote": remote,
        "head": head,
        "ingested_at": ingested_at,
        "sources": sources,
        "files": list(file_rows.values()),
        "tracked": tracked,
        "lessons": lessons,
        "mentions": mentions,
        "tests": tests,
        "guards": guards,
        "fix_commits": fix_rows,
        "touched": touched,
        "co_changed": co_rows,
    }


def _unwind_props(rows_: list[dict], label: str, key: str = "id") -> str:
    return f"UNWIND $rows AS row MERGE (n:{label} {{{key}: row.id}}) SET n += row.props"


def _carry_over_history(conn, old_ids: list[str], new_lessons: list[dict]) -> None:
    """A lesson whose wording changed has a new id, because ids hash the text. When its title and its source
    are unchanged, and exactly one new lesson has that title and source, it is the same lesson: the confirmed
    guards and the incidents recorded against it move to the new node. Two new lessons with one title cannot be
    told apart, so nothing moves; a lesson whose title changed, or that was removed, takes its history with it.
    The audit then reports the lesson as unguarded."""
    same_key: dict[tuple[str, str], list[str]] = defaultdict(list)
    for row in new_lessons:
        same_key[(row["title"], row["source"])].append(row["id"])
    by_key = {key: ids[0] for key, ids in same_key.items() if len(ids) == 1}
    for old_id in old_ids:
        old = rows(conn, "MATCH (l:Lesson {id: $id}) RETURN l.title AS title, l.source AS source", {"id": old_id})
        if not old:
            continue
        new_id = by_key.get((old[0]["title"], old[0]["source"]))
        if not new_id:
            continue
        guards = rows(
            conn,
            """
            MATCH (t:Test)-[g:GUARDS]->(l:Lesson {id: $id})
            RETURN t.id AS test_id, g.status AS status, g.how AS how, g.verified_at AS verified_at,
                   g.verified_by AS verified_by, g.note AS note
            """,
            {"id": old_id},
        )
        for guard in guards:
            conn.execute(
                """
                MATCH (t:Test {id: $test_id}), (n:Lesson {id: $new_id})
                MERGE (t)-[g:GUARDS]->(n)
                SET g.status = $status, g.how = $how, g.verified_at = $verified_at, g.verified_by = $verified_by,
                    g.note = $note
                """,
                {**guard, "new_id": new_id},
            )
        incidents = rows(conn, "MATCH (i:Incident)-[:HIT]->(l:Lesson {id: $id}) RETURN i.id AS id", {"id": old_id})
        if incidents:
            conn.execute(
                "UNWIND $ids AS iid MATCH (i:Incident {id: iid}), (n:Lesson {id: $new_id}) MERGE (i)-[:HIT]->(n)",
                {"ids": [row["id"] for row in incidents], "new_id": new_id},
            )


def write_model(conn, model: dict) -> None:
    """Upsert the full model. Rebuild the history window and candidate guards; preserve confirmed guards and incidents."""
    repo = model["repo"]
    conn.autocommit = False
    try:
        conn.execute(
            "MERGE (r:Repo {id: $id}) SET r += $props",
            {
                "id": repo,
                "props": {
                    "id": repo,
                    "url": model["remote"],
                    "head_sha": model["head"],
                    "ingested_at": model["ingested_at"],
                },
            },
        )

        file_rows = [{"id": row["id"], "props": row} for row in model["files"]]
        if file_rows:
            conn.execute(_unwind_props(file_rows, "File"), {"rows": file_rows})
        current_paths = set(model["tracked"])
        existing_files = rows(conn, "MATCH (f:File {repo: $repo}) RETURN f.path AS path", {"repo": repo})
        missing = [row["path"] for row in existing_files if row["path"] not in current_paths]
        if missing:
            conn.execute(
                "UNWIND $paths AS path MATCH (f:File {repo: $repo, path: path}) SET f.exists = false",
                {"repo": repo, "paths": missing},
            )

        sources = list(dict.fromkeys([*model["sources"], "AGENTS.md", "CLAUDE.md"]))
        existing_lessons = []
        if sources:
            existing_lessons = rows(
                conn,
                "MATCH (l:Lesson {repo: $repo}) WHERE l.source IN $sources RETURN l.id AS id",
                {"repo": repo, "sources": sources},
            )
        current_lesson_ids = {row["id"] for row in model["lessons"]}
        kept_stale: list[dict] = []
        obsolete = [row["id"] for row in existing_lessons if row["id"] not in current_lesson_ids]

        lesson_rows = [{"id": row["id"], "props": row} for row in model["lessons"]]
        if lesson_rows:
            conn.execute(_unwind_props(lesson_rows, "Lesson"), {"rows": lesson_rows})
            # 先把舊節點的守衛跟事件接到同一則教訓的新節點，再刪舊的
            if obsolete:
                existing_ids = {row["id"] for row in existing_lessons}
                _carry_over_history(conn, obsolete, [row for row in model["lessons"] if row["id"] not in existing_ids])
                conn.execute("UNWIND $ids AS id MATCH (l:Lesson {id: id}) DETACH DELETE l", {"ids": obsolete})
            # A lesson whose text is unchanged (its id hashes the text) still names a file that
            # has since been deleted. That mention is kept, pointing at the missing file, so the
            # audit can report the stale path instead of silently calling the lesson clean.
            kept_stale = rows(
                conn,
                """
                MATCH (l:Lesson)-[m:MENTIONS]->(f:File {exists: false})
                WHERE l.id IN $ids
                RETURN l.id AS lesson_id, f.id AS file_id, m.via AS via
                """,
                {"ids": sorted(current_lesson_ids)},
            )
            conn.execute(
                "UNWIND $ids AS id MATCH (l:Lesson {id: id})-[m:MENTIONS]->() DELETE m",
                {"ids": sorted(current_lesson_ids)},
            )
        mentions = [*model["mentions"], *kept_stale]
        if mentions:
            conn.execute(
                """
                UNWIND $rows AS row
                MATCH (l:Lesson {id: row.lesson_id}), (f:File {id: row.file_id})
                MERGE (l)-[m:MENTIONS]->(f)
                SET m.via = row.via
                """,
                {"rows": mentions},
            )

        test_rows = [{"id": row["id"], "props": row} for row in model["tests"]]
        if test_rows:
            conn.execute(_unwind_props(test_rows, "Test"), {"rows": test_rows})
        current_test_ids = {row["id"] for row in model["tests"]}
        existing_tests = rows(conn, "MATCH (t:Test {repo: $repo}) RETURN t.id AS id", {"repo": repo})
        missing_tests = [row["id"] for row in existing_tests if row["id"] not in current_test_ids]
        if missing_tests:
            conn.execute("UNWIND $ids AS id MATCH (t:Test {id: id}) SET t.exists = false", {"ids": missing_tests})

        conn.execute(
            "MATCH (t:Test {repo: $repo})-[g:GUARDS]->(l:Lesson {repo: $repo}) WHERE g.status = 'candidate' DELETE g",
            {"repo": repo},
        )
        existing_pairs = {
            (row["test_id"], row["lesson_id"])
            for row in rows(
                conn,
                """
                MATCH (t:Test {repo: $repo})-[g:GUARDS]->(l:Lesson {repo: $repo})
                RETURN t.id AS test_id, l.id AS lesson_id
                """,
                {"repo": repo},
            )
        }
        new_guards = [row for row in model["guards"] if (row["test_id"], row["lesson_id"]) not in existing_pairs]
        if new_guards:
            conn.execute(
                """
                UNWIND $rows AS row
                MATCH (t:Test {id: row.test_id}), (l:Lesson {id: row.lesson_id})
                CREATE (t)-[:GUARDS {status: 'candidate', how: row.how}]->(l)
                """,
                {"rows": new_guards},
            )

        conn.execute("MATCH (c:Commit {repo: $repo}) DETACH DELETE c", {"repo": repo})
        conn.execute("MATCH (a:File {repo: $repo})-[cc:CO_CHANGED]->(:File) DELETE cc", {"repo": repo})
        commit_rows = [{"id": row["id"], "props": row} for row in model["fix_commits"]]
        if commit_rows:
            conn.execute(_unwind_props(commit_rows, "Commit"), {"rows": commit_rows})
        if model["touched"]:
            conn.execute(
                """
                UNWIND $rows AS row
                MATCH (c:Commit {id: row.commit_id}), (f:File {id: row.file_id})
                MERGE (c)-[:TOUCHED]->(f)
                """,
                {"rows": model["touched"]},
            )
        if model["co_changed"]:
            conn.execute(
                """
                UNWIND $rows AS row
                MATCH (a:File {id: row.a_id}), (b:File {id: row.b_id})
                MERGE (a)-[cc:CO_CHANGED]->(b)
                SET cc.count = row.count, cc.first = row.first, cc.last = row.last
                """,
                {"rows": model["co_changed"]},
            )
        conn.commit()
    except Exception:
        conn.rollback()
        conn.autocommit = True
        raise
    conn.autocommit = True


def ingest_repo(conn, repo_path: str | Path, *, lessons_from: list[str] | tuple[str, ...] = (), history: int | None = 300, store_path: str | Path = "") -> IngestSummary:
    root = ensure_repo(repo_path)
    model = collect_repo_model(root, list(lessons_from), history)
    write_model(conn, model)
    return IngestSummary(
        repo=model["repo"],
        store=str(store_path),
        files=len(model["files"]),
        lessons=len(model["lessons"]),
        tests=len(model["tests"]),
        mentions=len(model["mentions"]),
        candidate_guards=len(model["guards"]),
        fix_commits=len(model["fix_commits"]),
        touched=len(model["touched"]),
        co_changed=len(model["co_changed"]),
        head_sha=model["head"],
    )
