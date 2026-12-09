"""Scoring rules, on small graphs built by hand so every number can be followed."""

from __future__ import annotations

from types import SimpleNamespace

from forewarn import store
from forewarn import ids
from forewarn.query import before, format_report

REPO = "org/demo"


def _graph(path):
    """A store with helpers for adding files, lessons, fix commits and confirmed guards."""
    conn = store.open_store(path / "graph.rl")

    def node(label: str, **props) -> None:
        conn.execute(f"MERGE (n:{label} {{id: $id}}) SET n += $props", {"id": props["id"], "props": props})

    def file(file_path: str) -> None:
        node("File", id=ids.file_id(REPO, file_path), repo=REPO, path=file_path, exists=True)

    def lesson(lesson: str, *paths: str) -> None:
        node("Lesson", id=lesson, repo=REPO, title=f"Lesson {lesson}", text=f"Lesson {lesson} names {', '.join(paths)}",
             section="Pitfalls", source="AGENTS.md", source_ref="AGENTS.md:1-1", confidence="curated", symbols=[])
        for file_path in paths:
            conn.execute(
                "MATCH (l:Lesson {id: $lid}), (f:File {id: $fid}) MERGE (l)-[:MENTIONS {via: 'exact'}]->(f)",
                {"lid": lesson, "fid": ids.file_id(REPO, file_path)},
            )

    def fix(sha: str, *paths: str) -> None:
        node("Commit", id=ids.commit_id(REPO, sha), repo=REPO, sha=sha, subject=f"fix: {sha}", date="2026-01-01", is_fix=True)
        for file_path in paths:
            conn.execute(
                "MATCH (c:Commit {id: $cid}), (f:File {id: $fid}) MERGE (c)-[:TOUCHED]->(f)",
                {"cid": ids.commit_id(REPO, sha), "fid": ids.file_id(REPO, file_path)},
            )

    def guard(test_path: str, name: str, lesson: str) -> None:
        node("Test", id=ids.test_id(REPO, test_path, name), repo=REPO, path=test_path, name=name, framework="pytest", exists=True)
        conn.execute(
            "MATCH (t:Test {id: $tid}), (l:Lesson {id: $lid}) MERGE (t)-[g:GUARDS]->(l) SET g.status = 'confirmed', g.how = 'named'",
            {"tid": ids.test_id(REPO, test_path, name), "lid": lesson},
        )

    return conn, SimpleNamespace(file=file, lesson=lesson, fix=fix, guard=guard)


def _filler(g, count: int = 20) -> None:
    """`count` unrelated fix commits, so the repository has a history to weigh against."""
    for index in range(count):
        g.file(f"m{index}.py")
        g.fix(f"f{index:02d}", f"m{index}.py", f"m{index}.pyd")


def test_a_confirmed_guard_does_not_lift_a_hub_lesson_over_the_floor(tmp_path):
    conn, g = _graph(tmp_path)
    try:
        _filler(g)
        for file_path in ("hub.md", "a.py", "b.py"):
            g.file(file_path)
        g.lesson("L-hub", "hub.md")
        for index in range(20):
            g.fix(f"h{index:02d}", "hub.md", f"m{index}.py", f"m{index}.pyd")
        g.fix("h99", "hub.md", "a.py")
        # A lesson that names only a file every fix touches says nothing about any one file.
        g.guard("tests/test_hub.py", "test_hub.py", "L-hub")

        report = before(conn, REPO, None, ["a.py"])
        assert report["lessons"] == []
        assert (report["connected"], report["below_floor"]) == (1, 1)

        # Naming the file directly is the one thing that always counts.
        g.lesson("L-direct", "b.py", "hub.md")
        assert [entry["lesson_id"] for entry in before(conn, REPO, None, ["b.py"])["lessons"]] == ["L-direct"]
    finally:
        store.close_store(conn)


def test_weak_evidence_never_hides_stronger_evidence(tmp_path):
    conn, g = _graph(tmp_path)
    try:
        _filler(g)
        for file_path in ("hub.md", "legacy.py", "a.py", "b.py", "c.py"):
            g.file(file_path)
        # The lesson names two files: a rare one with one matching fix, and a hub with three.
        g.lesson("L-both", "legacy.py", "hub.md")
        for index in range(20):
            g.fix(f"h{index:02d}", "hub.md", f"m{index}.py", f"m{index}.pyd")
        g.fix("h01", "hub.md", "a.py", "legacy.py")
        g.fix("h02", "hub.md", "a.py", "b.py")
        g.fix("h03", "hub.md", "a.py", "c.py")

        [entry] = before(conn, REPO, None, ["a.py"])["lessons"]
        assert entry["lesson_id"] == "L-both"
        assert (entry["strength"], entry["fix_specificity"], entry["fix_commits_count"]) == (0.6, 1.0, 1)
        # The strongest connection is the one shown, not the one with the most commits behind it.
        assert entry["fix_commits"][0]["lesson_file"] == "legacy.py"
        text = format_report(before(conn, REPO, None, ["a.py"]))
        assert "-TOUCHED-> legacy.py <-MENTIONS- lesson" in text
    finally:
        store.close_store(conn)


def test_support_is_counted_per_file_not_per_batch(tmp_path):
    conn, g = _graph(tmp_path)
    try:
        _filler(g)
        for file_path in ("x.py", "a.py", "b.py"):
            g.file(file_path)
        g.lesson("L-x", "x.py")
        g.fix("h01", "x.py", "a.py")
        g.fix("h02", "x.py", "b.py")

        alone = before(conn, REPO, None, ["a.py"])["lessons"][0]
        together = before(conn, REPO, None, ["a.py", "b.py"])["lessons"][0]
        # Two of the 22 fix commits touched x.py, each together with one of the files asked about.
        # x.py weighs (ln(22/2) / ln(22)) squared, and each file gets credit for one fix, not for both:
        # 0.6 x 0.602 = 0.361. Pooling the batch would have made it 0.7 x 0.602 = 0.421.
        assert alone["fix_commits_count"] == together["fix_commits_count"] == 1
        assert alone["fix_specificity"] == together["fix_specificity"] == 0.602
        assert alone["strength"] == together["strength"] == 0.361
    finally:
        store.close_store(conn)


def test_a_direct_mention_ranks_first_and_guards_do_not_add_to_the_score(tmp_path):
    conn, g = _graph(tmp_path)
    try:
        _filler(g)
        for file_path in ("a.py", "x.py"):
            g.file(file_path)
        g.lesson("L-indirect", "x.py")
        g.fix("h01", "x.py", "a.py")
        g.guard("tests/test_x.py", "test_x.py", "L-indirect")
        g.lesson("L-direct", "a.py")

        report = before(conn, REPO, None, ["a.py"])
        assert [(entry["lesson_id"], entry["strength"], entry["guard_status"]) for entry in report["lessons"]] == [
            ("L-direct", 1.0, "none"),
            ("L-indirect", 0.6, "confirmed"),
        ]
        text = format_report(report)
        assert "L-direct. Lesson L-direct\n     evidence: direct, 1.00" in text
        assert "guards:   none recorded" in text and "confirmed: test_x.py (exists)" in text
    finally:
        store.close_store(conn)
