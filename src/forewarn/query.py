"""The core query: `before`, the text baseline, and `audit`.

Traversal and filtering run inside Relate (Cypher). Python only scores the small candidate
set and formats it. Every lesson comes back with the evidence that connected it, so a reader
can ask "why is this one about my change?" and get a path made of nodes and relationships.

Scoring in one paragraph. A lesson that names the file directly has evidence 1.0. Otherwise
the evidence is the strongest of two indirect connections: a fix commit that touched both the
file and a file the lesson names (0.6, more when several fixes do, discounted when the
connecting file is a hub that most fixes touch), or co-change history (at most 0.3, scaled by
the pair's share of the connecting file's co-change). Below 0.2 a connection is noise and is
not shown unless the lesson names the file. Guards never add to the score: whether a test
exists says nothing about whether the lesson applies to this file.
"""

from __future__ import annotations

import math
import textwrap
from pathlib import Path

from . import store
from .ids import file_id, norm_path

DIRECT = 1.0
FIX_COMMIT = 0.6
FIX_COMMIT_STEP = 0.1
FIX_COMMIT_MAX = 0.9
CO_CHANGED = 0.3
CO_CHANGED_SATURATE = 5

KIND_ORDER = {"direct": 0, "fix_commit": 1, "co_changed": 2}

# Evidence below this strength is noise unless the lesson mentions the file directly. On a real
# repository a few hub files (a spec every fix must update, a changelog) sit next to half of the
# code base; without this floor they would attach one lesson to hundreds of files.
MIN_STRENGTH = 0.2

_LESSON_SELECT = (
    "l.id AS lesson_id, l.title AS title, l.text AS text, l.section AS section, l.source AS source, "
    "l.source_ref AS source_ref, l.confidence AS confidence, l.symbols AS symbols"
)


def normalize_input_path(repo_root: str | Path | None, value: str) -> str:
    """Make a user-supplied path relative to the repository root when it is inside it."""
    text = str(value).strip()
    if repo_root is not None:
        root = Path(repo_root).resolve()
        given = Path(text)
        try:
            # A relative path is taken from the repository root; an absolute one is kept only
            # if it is inside the repository, as a path relative to its root. Node ids are
            # repository-relative, so a checkout elsewhere never creates a second node.
            candidate = (given if given.is_absolute() else root / given).resolve()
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
        RETURN {_LESSON_SELECT}, f.path AS file, g.id AS via_id, g.path AS lesson_file,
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
        RETURN {_LESSON_SELECT}, f.path AS file, g.id AS via_id, g.path AS lesson_file,
               cc.count AS count, cc.first AS first, cc.last AS last
        """,
        {"ids": ids},
    )


def _fix_specificity(conn, repo: str, via_ids: list[str]) -> tuple[dict[str, float], int, dict[str, int]]:
    """How specific each connecting file is as fix-commit evidence.

    A file that almost every fix commit touches says nothing about the file next to it; a file
    that two fix commits touched says a lot. The weight is a normalised inverse document
    frequency over the repository's fix commits: 1.0 for a file touched once, towards 0 for a hub.
    """
    if not via_ids:
        return {}, 0, {}
    total = store.rows(conn, "MATCH (c:Commit {repo: $repo, is_fix: true}) RETURN count(c) AS n", {"repo": repo})[0]["n"]
    if total <= 1:
        return {via: 1.0 for via in via_ids}, total, {via: 1 for via in via_ids}
    counts = store.rows(
        conn,
        "MATCH (g:File)<-[:TOUCHED]-(c:Commit {is_fix: true}) WHERE g.id IN $ids RETURN g.id AS id, count(c) AS n",
        {"ids": via_ids},
    )
    # Normalised inverse document frequency, squared: a file touched by 14 of 163 fix commits
    # weighs 0.23, one touched twice weighs 0.74, one touched once weighs 1.0.
    weights = {row["id"]: max(0.0, min(1.0, math.log(total / row["n"]) / math.log(total))) ** 2 for row in counts}
    return weights, total, {row["id"]: row["n"] for row in counts}


def _co_share(conn, via_ids: list[str]) -> dict[str, int]:
    """Total co-change weight of each connecting file; a pair's `count` divided by it is the pair's share."""
    rows = store.rows(
        conn,
        "MATCH (g:File)-[cc:CO_CHANGED]-() WHERE g.id IN $ids RETURN g.id AS id, sum(cc.count) AS total",
        {"ids": via_ids},
    )
    return {row["id"]: row["total"] for row in rows}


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
        "fix_strength": 0.0,
        "co_strength": 0.0,
        "fix_specificity": None,
        "fix_commits_count": 0,
        "guard_status": "none",
        "matched_files": [],
    }


def _fix_strength(n_commits: int, weight: float) -> float:
    return min(FIX_COMMIT_MAX, FIX_COMMIT + FIX_COMMIT_STEP * (n_commits - 1)) * weight


def before(conn, repo: str, repo_root: str | Path | None, file_args, limit: int = 5, ablate=()) -> dict:
    """Lessons connected to `file_args`, with the evidence that connected each one.

    Returns a dict: `lessons` (ranked, at most `limit`), `unknown` (files not in the graph),
    `connected` (lessons connected before the evidence floor) and `below_floor` (how many of
    those were too weak to show).
    """
    ablate = set(ablate or ())
    files = list(file_args or [])
    report: dict = {"repo": repo, "files": files, "unknown": list(files), "lessons": [], "connected": 0, "below_floor": 0}
    if not files:
        return report
    ids = _ids(conn, repo, repo_root, files)
    known = {row["id"] for row in store.rows(conn, "MATCH (f:File) WHERE f.id IN $ids RETURN f.id AS id", {"ids": ids})}
    report["unknown"] = [value for value, fid in zip(files, ids) if fid not in known]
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
                "via_id": row["via_id"],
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
                "via_id": row["via_id"],
                "count": row["count"],
                "first": row["first"],
                "last": row["last"],
            }
            if item not in entry["co_changed"]:
                entry["co_changed"].append(item)

    if not entries:
        return report

    via_ids = sorted({item["via_id"] for entry in entries.values() for key in ("fix_commits", "co_changed") for item in entry[key]})
    specificity, total_fix, via_counts = _fix_specificity(conn, repo, via_ids)
    share = _co_share(conn, via_ids)

    for entry in entries.values():
        # Support is counted per (target file, connecting file): a batch query must not borrow
        # strength from another file in the batch.
        pairs: dict[tuple[str, str], dict] = {}
        for item in entry["fix_commits"]:
            info = pairs.setdefault((item["file"], item["lesson_file"]), {
                "shas": set(), "weight": specificity.get(item["via_id"], 1.0),
                "via_fix": via_counts.get(item["via_id"], total_fix)})
            info["shas"].add(item["sha"])
        for item in entry["fix_commits"]:
            info = pairs[(item["file"], item["lesson_file"])]
            item["support"] = len(info["shas"])
            item["via_fix_commits"] = info["via_fix"]
            item["contribution"] = round(_fix_strength(len(info["shas"]), info["weight"]), 3)
        if pairs:
            # The strongest connection carries the lesson: the highest weighted contribution,
            # and only then the number of fix commits behind it.
            # Ties go to the connecting file that sorts first, so the same store always tells the same story.
            best_key, best = sorted(pairs.items(), key=lambda kv: (-_fix_strength(len(kv[1]["shas"]), kv[1]["weight"]), -len(kv[1]["shas"]), kv[0][1]))[0]
            entry["fix_strength"] = round(_fix_strength(len(best["shas"]), best["weight"]), 3)
            entry["fix_commits_count"] = len(best["shas"])
            entry["fix_specificity"] = round(best["weight"], 3)
            entry["fix_commits"].sort(key=lambda item: ((item["file"], item["lesson_file"]) != best_key, item["sha"]))
        co_strength = 0.0
        for item in entry["co_changed"]:
            total = share.get(item["via_id"], 0) or item["count"]
            item["share"] = round(item["count"] / total, 3) if total else 0.0
            item["contribution"] = round(CO_CHANGED * min(1.0, item["count"] / CO_CHANGED_SATURATE) * item["share"], 3)
            co_strength = max(co_strength, item["contribution"])
        entry["co_strength"] = round(co_strength, 3)
        entry["co_changed"].sort(key=lambda item: -item["contribution"])

    for row in _guard_rows(conn, sorted(entries)):
        entries[row["lesson_id"]]["guards"].append(
            {key: row[key] for key in (
                "test_id", "test_path", "test_name", "framework", "test_exists",
                "status", "how", "verified_at", "verified_by", "note",
            )}
        )

    for entry in entries.values():
        entry["strength"] = round(max(DIRECT if entry["direct"] else 0.0, entry["fix_strength"], entry["co_strength"]), 3)
        entry["guards"].sort(key=lambda guard: (guard["status"] != "confirmed", not guard["test_exists"], guard["test_name"] or ""))
        entry["guard_status"] = "confirmed" if any(g["status"] == "confirmed" for g in entry["guards"]) else "candidate" if entry["guards"] else "none"
        entry["matched_files"] = sorted({
            item["file"] for key in ("direct", "fix_commits", "co_changed") for item in entry[key]
        })

    everything = list(entries.values())
    kept = [item for item in everything if item["direct"] or item["strength"] >= MIN_STRENGTH]
    kept.sort(key=lambda item: (KIND_ORDER[_kind(item)], -item["strength"], item["title"]))
    report["lessons"] = kept[: max(0, int(limit))]
    report["connected"] = len(everything)
    report["below_floor"] = len(everything) - len(kept)
    return report


def find_lessons(conn, repo: str, repo_root: str | Path | None, file_args, limit: int = 5, ablate=()) -> list[dict]:
    """The ranked lessons only; see `before` for the full report."""
    return before(conn, repo, repo_root, file_args, limit=limit, ablate=ablate)["lessons"]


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


def _wrap(text: str, width: int = 108, max_lines: int = 3) -> list[str]:
    words = (text or "").split()
    out: list[str] = []
    line = ""
    for word in words:
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
            if len(out) >= max_lines:
                break
        else:
            line = f"{line} {word}".strip()
    if line and len(out) < max_lines:
        out.append(line)
    return out


def _fold(line: str, indent: str = "               ") -> list[str]:
    """Wrap a long evidence path at word boundaries, keeping it one logical line."""
    if len(line) <= 132:
        return [line]
    return textwrap.wrap(line, width=132, subsequent_indent=indent, break_long_words=False, break_on_hyphens=False) or [line]


def format_report(report: dict, baseline: list[dict] | None = None) -> str:
    lines: list[str] = []
    if baseline is not None:
        lines.append(f"Text search alone: {len(baseline)} lesson(s)")
        for item in baseline:
            lines.append(f"  - {item['lesson_id']} {item['title']} (matched {', '.join(item['matched'])})")
    lessons = report.get("lessons", [])
    if report.get("unknown"):
        lines.append(f"not in the graph (new or untracked): {', '.join(report['unknown'])}")
    below = report.get("below_floor", 0)
    if not lessons:
        note = f" {below} weak connection{'' if below == 1 else 's'} below the evidence floor of {MIN_STRENGTH:g} {'was' if below == 1 else 'were'} not shown." if below else ""
        lines.append(f"No lesson is connected to these files.{note}")
        return "\n".join(lines)
    total = report.get("connected", len(lessons))
    # Two different reasons hide a lesson: it was too weak, or the limit cut it off while it ranked.
    cut = total - below - len(lessons)
    hidden = [f"{cut} more not shown because of the limit" for cut in [cut] if cut > 0]
    hidden += [f"{below} below the evidence floor of {MIN_STRENGTH:g}"] if below else []
    lines.append(f"Connected lessons: {len(lessons)} of {total}" + (f" ({'; '.join(hidden)})" if hidden else ""))
    for entry in lessons:
        kind = _kind(entry)
        lines.append(f"  {entry['lesson_id']}. {entry['title']}")
        lines.append(f"     evidence: {kind}, {entry['strength']:.2f} · {entry['confidence']} · {entry['source_ref']}")
        for piece in _wrap(entry["text"]):
            lines.append(f"     lesson:   {piece}")
        if kind == "direct":
            item = entry["direct"][0]
            lines.append(f"     path:     {item['file']} <-MENTIONS({item['via']})- lesson")
        elif kind == "fix_commit":
            item = entry["fix_commits"][0]
            lines.extend(_fold(f"     path:     {item['file']} <-TOUCHED- {item['sha'][:9]} ({item['subject']}) -TOUCHED-> "
                               f"{item['lesson_file']} <-MENTIONS- lesson"))
            lines.append(f"               {item['support']} fix commit(s) through a file that {item['via_fix_commits']} "
                         f"of the fix commits in the window touch (specificity {entry['fix_specificity']})")
        else:
            item = entry["co_changed"][0]
            lines.append(f"     path:     {item['file']} -CO_CHANGED(count={item['count']}, share={item['share']})- "
                         f"{item['lesson_file']} <-MENTIONS- lesson")
        more = (len(entry["direct"]) + len(entry["fix_commits"]) + len(entry["co_changed"])) - 1
        if more > 0:
            lines.append(f"     also:     {more} more evidence row(s), strongest first in the JSON output")
        confirmed = [g for g in entry["guards"] if g["status"] == "confirmed"]
        candidates = [g for g in entry["guards"] if g["status"] != "confirmed"]
        parts = []
        if confirmed:
            parts.append("confirmed: " + "; ".join(f"{g['test_name']} ({'exists' if g['test_exists'] else 'MISSING'})" for g in confirmed))
        if candidates:
            parts.append("candidate: " + "; ".join(g["test_name"] for g in candidates))
        lines.append("     guards:   " + (" | ".join(parts) if parts else "none recorded"))
    lines.append("Guard status is an assertion by a person or an agent; `forewarn check` runs a lesson's guarding tests.")
    return "\n".join(lines)


def format_before(entries: list[dict], baseline: list[dict] | None = None) -> str:
    """Format a list of lessons the way `before` returned it."""
    return format_report({"lessons": entries, "connected": len(entries), "below_floor": 0, "unknown": []}, baseline)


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
    titles = {item["lesson_id"]: item for item in lessons}
    confirmed_rows = store.rows(
        conn,
        """
        MATCH (t:Test)-[g:GUARDS {status: 'confirmed'}]->(l:Lesson {repo: $repo})
        RETURN l.id AS lesson_id, t.exists AS test_exists, t.name AS test_name
        """,
        {"repo": repo},
    )
    # A confirmed guard only counts while the test it names still exists in the repository.
    guarded = {row["lesson_id"] for row in confirmed_rows if row["test_exists"]}
    broken: dict[tuple[str, str], dict] = {}
    for row in confirmed_rows:
        if not row["test_exists"]:
            broken.setdefault((row["lesson_id"], row["test_name"]), {
                "lesson_id": row["lesson_id"], "title": titles.get(row["lesson_id"], {}).get("title", ""),
                "source_ref": titles.get(row["lesson_id"], {}).get("source_ref", ""), "test_name": row["test_name"]})
    unguarded = [item for item in lessons if item["lesson_id"] not in guarded]
    return {
        "lesson_count": len(lessons),
        "stale": sorted(stale.values(), key=lambda item: item["lesson_id"]),
        "unguarded": sorted(unguarded, key=lambda item: item["lesson_id"]),
        "broken_guards": sorted(broken.values(), key=lambda item: (item["lesson_id"], item["test_name"])),
    }


def format_audit(data: dict) -> str:
    lines = [f"Lessons audited: {data['lesson_count']}"]
    lines.append("Stale paths:")
    if data["stale"]:
        for item in data["stale"]:
            lines.append(f"  - [{item['lesson_id']}] {item['title']} ({item['source_ref']}): {', '.join(item['missing_files'])}")
    else:
        lines.append("  none")
    lines.append("Confirmed guards whose test no longer exists:")
    for item in data.get("broken_guards", []):
        lines.append(f"  - [{item['lesson_id']}] {item['title']} ({item['source_ref']}) — {item['test_name']} is gone")
    if not data.get("broken_guards"):
        lines.append("  none")
    lines.append("Lessons without a confirmed guard:")
    for item in data["unguarded"]:
        lines.append(f"  - [{item['lesson_id']}] {item['title']} ({item['source_ref']}) — no recorded guard")
    if not data["unguarded"]:
        lines.append("  none")
    return "\n".join(lines)
