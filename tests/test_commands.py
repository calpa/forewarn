"""The public commands, run the way a person or an agent runs them."""

from __future__ import annotations

import json
import subprocess
import sys

from forewarn.actions import check_lesson, confirm_guard, record_incident
from forewarn.fixture import LEGACY_V1, LEGACY_V2, _commit, _write, make_fixture
from forewarn.ingest import ingest_repo
from forewarn.query import audit_data, before, format_audit, format_report
from forewarn.store import close_store, open_store, rows


def _forewarn(*args: str, cwd) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "forewarn", *args], cwd=cwd, capture_output=True, text=True)


def _ingested(tmp_path):
    """The fixture repository and a store that already holds it. The store is closed on return."""
    root = make_fixture(tmp_path / "repo")
    store = tmp_path / "forewarn.rl"
    conn = open_store(store)
    try:
        summary = ingest_repo(conn, root, history=300, store_path=store)
    finally:
        close_store(conn)
    return root, store, summary.repo


def _command(root, store, *args: str) -> subprocess.CompletedProcess:
    return _forewarn(*args, "--repo", str(root), "--store", str(store), cwd=root.parent)


def test_record_from_the_command_line_connects_the_files(tmp_path):
    root, store, repo = _ingested(tmp_path)
    args = (
        "record", "--lesson", "new", "--title", "Keep totals in cents in the response too",
        "--text", "An API response must keep the total in cents.", "--summary", "the response rounded twice",
        "--files", "api.py", "tests/test_legacy.py",
    )
    first = _command(root, store, *args)
    second = _command(root, store, *args)
    assert first.returncode == 0, first.stderr
    assert first.stdout == second.stdout  # the same incident recorded twice is one incident
    lesson_id = next(line.split(": ", 1)[1] for line in first.stdout.splitlines() if line.startswith("lesson: "))

    queried = _command(root, store, "before", "--files", "api.py", "--json")
    assert queried.returncode == 0, queried.stderr
    report = json.loads(queried.stdout)
    # The new lesson is about the files of its incident, so `before` finds it for them.
    assert [entry["lesson_id"] for entry in report["lessons"] if entry["direct"]] == [lesson_id]
    assert report["lessons"][0]["direct"] == [{"file": "api.py", "via": "recorded"}]
    assert len(report["store"]["head_sha"]) == 40 and report["store"]["ingested_at"]

    conn = open_store(store)
    try:
        touched = rows(conn, "MATCH (i:Incident)-[:TOUCHED]->(f:File) RETURN f.path AS path ORDER BY path")
        assert [row["path"] for row in touched] == ["api.py", "tests/test_legacy.py"]
        assert rows(conn, "MATCH (i:Incident) RETURN count(i) AS n")[0]["n"] == 1
        assert rows(conn, "MATCH (l:Lesson {id: $id}) RETURN l.repo AS repo", {"id": lesson_id})[0]["repo"] == repo
    finally:
        close_store(conn)


def test_check_fails_on_the_old_code_and_passes_on_the_fix(tmp_path):
    root, store, repo = _ingested(tmp_path)
    conn = open_store(store)
    try:
        lesson_id = before(conn, repo, root, ["api.py"])["lessons"][0]["lesson_id"]
        confirm_guard(conn, repo, root, lesson_ref=lesson_id, test_ref="tests/test_legacy.py", by="test")
    finally:
        close_store(conn)

    _write(root, "legacy.py", LEGACY_V1)
    broken = _command(root, store, "check", "--lesson", lesson_id)
    assert broken.returncode == 1
    assert "tests/test_legacy.py::test_invoice_total_cents — failed" in broken.stdout
    assert "tests/test_legacy.py::test_format_invoice — passed" in broken.stdout

    _write(root, "legacy.py", LEGACY_V2)
    fixed = _command(root, store, "check", "--lesson", lesson_id)
    assert fixed.returncode == 0, fixed.stdout
    assert "2 of 2 guarding test(s) passed" in fixed.stdout

    conn = open_store(store)
    try:
        # A function named as an extra guard adds nothing while the whole file is already a guard.
        confirm_guard(conn, repo, root, lesson_ref=lesson_id, test_ref="tests/test_legacy.py::test_format_invoice", by="test")
        assert len(check_lesson(conn, repo, root, lesson_id)["results"]) == 2
        # With only that one function recorded as the guard, only it runs.
        conn.execute("MATCH (t:Test {name: 'test_legacy.py'})-[g:GUARDS]->(:Lesson {id: $lid}) DELETE g", {"lid": lesson_id})
        conn.commit()
        only = check_lesson(conn, repo, root, lesson_id)
        assert [(item["test_name"], item["status"]) for item in only["results"]] == [("test_format_invoice", "passed")]
    finally:
        close_store(conn)


def test_audit_names_a_deleted_file_and_a_deleted_guard(tmp_path):
    root, store, repo = _ingested(tmp_path)
    conn = open_store(store)
    try:
        lesson_id = before(conn, repo, root, ["api.py"])["lessons"][0]["lesson_id"]
        confirm_guard(conn, repo, root, lesson_ref=lesson_id, test_ref="tests/test_legacy.py", by="test")
        assert audit_data(conn, repo)["unguarded"] == []

        # The lesson still names legacy.py and its guard, but both are deleted from the working tree.
        (root / "legacy.py").unlink()
        (root / "tests" / "test_legacy.py").unlink()
        ingest_repo(conn, root, history=300, store_path=store)

        data = audit_data(conn, repo)
        assert [(item["lesson_id"], sorted(item["missing_files"])) for item in data["stale"]] == [
            (lesson_id, ["legacy.py", "tests/test_legacy.py"])
        ]
        assert [(item["lesson_id"], item["test_name"]) for item in data["broken_guards"]] == [(lesson_id, "test_legacy.py")]
        assert [item["lesson_id"] for item in data["unguarded"]] == [lesson_id]
        assert "test_legacy.py is gone" in format_audit(data)
    finally:
        close_store(conn)


def test_before_says_which_files_it_does_not_know_and_what_it_left_out(tmp_path):
    root, store, repo = _ingested(tmp_path)
    conn = open_store(store)
    try:
        report = before(conn, repo, root, ["api.py", "brand_new.py"])
        assert report["unknown"] == ["brand_new.py"]
        assert "not in the graph (new or untracked): brand_new.py" in format_report(report)
        assert "Connected lessons: 1 of 1" in format_report(report)

        assert "No lesson is connected to these files." in format_report(before(conn, repo, root, ["README.md"]))

        # With the fix commit switched off, only weak co-change evidence is left: it stays below the floor.
        report = before(conn, repo, root, ["api.py"], ablate=("fix_commit",))
        assert report["lessons"] == [] and report["below_floor"] == 1
        assert "1 weak connection below the evidence floor of 0.2 was not shown" in format_report(report)
    finally:
        close_store(conn)


def _store_with_a_guard_that_needs_a_fixture(tmp_path):
    """The fixture, a test file whose tests take `tmp_path`, and a confirmed guard on that file."""
    root, store, repo = _ingested(tmp_path)
    _write(root, "tests/test_with_fixture.py", (
        "import pytest\n\n\n"
        "def test_a_directory_starts_empty(tmp_path):\n"
        "    assert not (tmp_path / \"report.txt\").exists()\n\n\n"
        "def test_a_missing_file_is_missing(tmp_path):\n"
        "    assert (tmp_path / \"missing.txt\").exists()\n"
    ))
    conn = open_store(store)
    try:
        ingest_repo(conn, root, history=300, store_path=store)
        lesson_id = before(conn, repo, root, ["api.py"])["lessons"][0]["lesson_id"]
        confirm_guard(conn, repo, root, lesson_ref=lesson_id, test_ref="tests/test_with_fixture.py", by="test")
    finally:
        close_store(conn)
    return root, store, repo, lesson_id


def test_check_runs_a_guard_that_needs_a_fixture_through_pytest(tmp_path):
    import hashlib

    root, store, repo, lesson_id = _store_with_a_guard_that_needs_a_fixture(tmp_path)
    before_check = hashlib.sha256(store.read_bytes()).hexdigest()

    checked = _command(root, store, "check", "--lesson", lesson_id)

    assert checked.returncode == 1, checked.stderr
    # Both tests need pytest's `tmp_path`; one passes and one fails, and the failure is a real assertion.
    assert "tests/test_with_fixture.py::test_a_directory_starts_empty — passed" in checked.stdout
    assert "tests/test_with_fixture.py::test_a_missing_file_is_missing — failed: AssertionError" in checked.stdout
    assert "3 of 4 guarding test(s) passed" in checked.stdout
    # Running the guards leaves nothing behind, in the repository or in the store.
    assert not (root / ".pytest_cache").exists() and not (root / "tests" / "__pycache__").exists()
    assert hashlib.sha256(store.read_bytes()).hexdigest() == before_check


def test_check_keeps_the_whole_failure_on_an_80_column_terminal(tmp_path, monkeypatch):
    # Off CI and on an 80-column terminal, pytest shortens its text summary, so this failure used to read
    # `failed: Assert…`. The result comes from pytest's XML report now.
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setenv("COLUMNS", "80")
    root, store, repo, lesson_id = _store_with_a_guard_that_needs_a_fixture(tmp_path)

    checked = _command(root, store, "check", "--lesson", lesson_id)

    assert checked.returncode == 1, checked.stderr
    assert "tests/test_with_fixture.py::test_a_missing_file_is_missing — failed: AssertionError: assert False" in checked.stdout


def test_a_guard_that_needs_a_fixture_is_not_run_without_pytest(tmp_path, monkeypatch):
    from forewarn import actions

    _write(tmp_path, "test_needs.py", "def test_needs_a_directory(tmp_path):\n    assert True\n")
    monkeypatch.setattr(actions, "pytest_available", lambda: False)

    results = actions.run_test_file(tmp_path, "test_needs.py")

    assert [(item["status"], item["test_name"]) for item in results] == [("skipped", "test_needs_a_directory")]
    assert "pytest is not installed" in results[0]["detail"]


def _guarded_lesson_with_an_incident(tmp_path):
    """The fixture with one confirmed guard and one incident on its only lesson; the store is closed on return."""
    root, store, repo = _ingested(tmp_path)
    conn = open_store(store)
    try:
        lesson_id = before(conn, repo, root, ["api.py"])["lessons"][0]["lesson_id"]
        confirm_guard(conn, repo, root, lesson_ref=lesson_id, test_ref="tests/test_legacy.py::test_invoice_total_cents", by="test")
        record_incident(conn, repo, root, lesson_ref=lesson_id, summary="the total was off by a cent", files=["api.py"])
    finally:
        close_store(conn)
    return root, store, repo, lesson_id


def _change_the_lesson_document(root, old: str, new: str) -> None:
    _write(root, "AGENTS.md", (root / "AGENTS.md").read_text(encoding="utf-8").replace(old, new))
    _commit(root, "docs: change a lesson", "2026-02-01T09:00:00+00:00")


def test_editing_a_lesson_keeps_its_confirmed_guard_and_incidents(tmp_path):
    root, store, repo, lesson_id = _guarded_lesson_with_an_incident(tmp_path)

    # The same lesson in other words: the title is unchanged, so the id changes and the history follows it.
    _change_the_lesson_document(root, "Keep calculations in cents", "Always keep calculations in cents")
    conn = open_store(store)
    try:
        ingest_repo(conn, root, history=300, store_path=store)
        new_id = before(conn, repo, root, ["api.py"])["lessons"][0]["lesson_id"]
        assert new_id != lesson_id
        assert rows(conn, "MATCH (l:Lesson) RETURN count(l) AS n")[0]["n"] == 1
        confirmed = rows(
            conn,
            "MATCH (t:Test)-[g:GUARDS {status: 'confirmed'}]->(l:Lesson {id: $id}) RETURN g.verified_by AS by, g.how AS how",
            {"id": new_id},
        )
        assert [(row["by"], row["how"]) for row in confirmed] == [("test", "named")]
        assert rows(conn, "MATCH (i:Incident)-[:HIT]->(l:Lesson {id: $id}) RETURN count(i) AS n", {"id": new_id})[0]["n"] == 1
    finally:
        close_store(conn)


def test_retitling_a_lesson_starts_a_new_one_and_the_audit_says_so(tmp_path):
    root, store, repo, lesson_id = _guarded_lesson_with_an_incident(tmp_path)

    # A new title is a new lesson: nothing is carried over, and the audit reports it as unguarded.
    _change_the_lesson_document(root, "Do not round invoice totals twice.", "Never round invoice totals twice.")
    conn = open_store(store)
    try:
        ingest_repo(conn, root, history=300, store_path=store)
        new_id = before(conn, repo, root, ["api.py"])["lessons"][0]["lesson_id"]
        assert new_id != lesson_id
        assert rows(conn, "MATCH (l:Lesson) RETURN count(l) AS n")[0]["n"] == 1
        assert rows(conn, "MATCH (t:Test)-[g:GUARDS {status: 'confirmed'}]->(l:Lesson) RETURN count(g) AS n")[0]["n"] == 0
        assert rows(conn, "MATCH (i:Incident)-[:HIT]->(l:Lesson) RETURN count(i) AS n")[0]["n"] == 0
        assert any(row.get("lesson_id") == new_id for row in audit_data(conn, repo)["unguarded"])
    finally:
        close_store(conn)


def test_the_demo_leaves_the_working_directory_unchanged(tmp_path):
    # `forewarn demo` used to rewrite store/forewarn-demo.rl inside the clone, with different bytes every
    # time, so a judge who ran it saw a committed file as modified.
    (tmp_path / "store").mkdir()
    committed = tmp_path / "store" / "forewarn-demo.rl"
    committed.write_bytes(b"the committed store")
    scratch = tmp_path / "cwd"
    scratch.mkdir()

    demo = _forewarn("demo", cwd=scratch)

    assert demo.returncode == 0, demo.stderr
    assert committed.read_bytes() == b"the committed store"
    assert list(scratch.iterdir()) == []
    kept = scratch / "kept.rl"
    assert _forewarn("demo", "--store", str(kept), cwd=scratch).returncode == 0
    assert kept.exists() and list(scratch.iterdir()) == [kept]


def test_two_lessons_with_the_same_title_do_not_take_over_a_history(tmp_path):
    root, store, repo, lesson_id = _guarded_lesson_with_an_incident(tmp_path)
    # The lesson is reworded and a second lesson with the same title appears: the two cannot be told apart, so
    # nothing is carried to either of them, and the audit says so.
    _change_the_lesson_document(root, "Keep calculations in cents", "Always keep calculations in cents")
    _write(root, "AGENTS.md", (root / "AGENTS.md").read_text(encoding="utf-8") + (
        "\n- **Do not round invoice totals twice.** A second lesson with the same title, long enough to be kept "
        "because it has well over eighty characters once the Markdown is removed.\n"
    ))
    _commit(root, "docs: add a lesson with the same title", "2026-02-02T09:00:00+00:00")

    conn = open_store(store)
    try:
        ingest_repo(conn, root, history=300, store_path=store)
        assert rows(conn, "MATCH (l:Lesson) RETURN count(l) AS n")[0]["n"] == 2
        assert rows(conn, "MATCH (t:Test)-[g:GUARDS {status: 'confirmed'}]->(l:Lesson) RETURN count(g) AS n")[0]["n"] == 0
        assert rows(conn, "MATCH (i:Incident)-[:HIT]->(l:Lesson) RETURN count(i) AS n")[0]["n"] == 0
        assert len(audit_data(conn, repo)["unguarded"]) == 2
    finally:
        close_store(conn)
