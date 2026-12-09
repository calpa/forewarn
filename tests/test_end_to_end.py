from forewarn.actions import confirm_guard, record_incident
from forewarn.fixture import make_fixture
from forewarn.ingest import ingest_repo
from forewarn.query import audit_data, baseline_matches, find_lessons
from forewarn.store import close_store, open_store, rows


def test_fixture_ingest_before_record_guard_audit(tmp_path):
    root = make_fixture(tmp_path / "repo")
    store = tmp_path / "forewarn.rl"
    conn = open_store(store)
    try:
        summary = ingest_repo(conn, root, history=300, store_path=store)
        assert summary.lessons == 1
        assert summary.tests == 3  # the test file and its two test functions
        assert summary.fix_commits == 1
        assert summary.co_changed > 0

        entries = find_lessons(conn, summary.repo, root, ["api.py"])
        assert len(entries) == 1
        entry = entries[0]
        assert entry["fix_commits"], "graph should connect api.py through the fix commit"
        assert entry["co_changed"], "graph should connect api.py through co-change evidence"
        assert baseline_matches(conn, summary.repo, ["api.py"], root) == []

        guard_pairs = rows(
            conn,
            """
            MATCH (t:Test)-[g:GUARDS]->(l:Lesson)
            RETURN t.id AS test_id, l.id AS lesson_id, g.status AS status
            """,
        )
        assert len({(row["test_id"], row["lesson_id"]) for row in guard_pairs}) == len(guard_pairs)

        lesson_id = entry["lesson_id"]
        incident_args = {
            "lesson_ref": lesson_id,
            "summary": "invoice drifted by one cent",
            "files": ["api.py"],
        }
        first = record_incident(conn, summary.repo, root, **incident_args)
        second = record_incident(conn, summary.repo, root, **incident_args)
        assert first["incident_id"] == second["incident_id"]
        assert rows(conn, "MATCH (i:Incident) RETURN count(i) AS n")[0]["n"] == 1

        guard = confirm_guard(conn, summary.repo, root, lesson_ref=lesson_id, test_ref="tests/test_legacy.py", by="test")
        assert guard["status"] == "confirmed"

        # Re-ingest rebuilds candidate edges but must not downgrade the confirmed guard.
        ingest_repo(conn, root, history=300, store_path=store)
        confirmed = rows(
            conn,
            """
            MATCH (t:Test)-[g:GUARDS]->(l:Lesson)
            WHERE g.status = 'confirmed'
            RETURN count(g) AS n
            """,
        )[0]["n"]
        assert confirmed >= 1

        data = audit_data(conn, summary.repo)
        assert data["stale"] == []
        assert data["unguarded"] == []
    finally:
        close_store(conn)


def test_direct_mention_strength_is_one(tmp_path):
    root = make_fixture(tmp_path / "repo")
    conn = open_store(tmp_path / "forewarn.rl")
    try:
        summary = ingest_repo(conn, root, history=300, store_path=tmp_path / "forewarn.rl")
        entries = find_lessons(conn, summary.repo, root, ["legacy.py"])
        assert entries[0]["strength"] >= 1.0
        assert entries[0]["direct"]
    finally:
        close_store(conn)


def test_ingest_git_repo_without_commits(tmp_path):
    import subprocess

    root = tmp_path / "empty-repo"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    (root / "AGENTS.md").write_text(
        "# Notes\n\n## Pitfalls\n\n- **Keep the first import simple.** `new.py` is not committed yet, but this explicit lesson is long enough to parse and should still be ingestible when the repository has no commits.\n",
        encoding="utf-8",
    )
    (root / "new.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "AGENTS.md", "new.py"], check=True, capture_output=True)

    conn = open_store(tmp_path / "new.rl")
    try:
        summary = ingest_repo(conn, root, history=300, store_path=tmp_path / "new.rl")
        assert summary.lessons == 1
        assert summary.fix_commits == 0
    finally:
        close_store(conn)
