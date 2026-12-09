"""Tests that guard Forewarn's own lessons.

Each test here is named from AGENTS.md's "Pitfalls" list, so the repository can index itself
and confirm, in its own committed store, which test guards which lesson.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from forewarn import fixture, query, store
from forewarn.actions import confirm_guard
from forewarn.ingest import ingest_repo
from forewarn.ids import repo_id


def _git(root: Path, message: str, when: str) -> None:
    fixture._commit(root, message, when)


def _write(root: Path, path: str, content: str) -> None:
    fixture._write(root, path, content)


def _lesson_ids(conn, repo: str, root: Path, files: list[str]) -> list[str]:
    return sorted(entry["lesson_id"] for entry in query.find_lessons(conn, repo, root, files))


def _lesson(conn, title_prefix: str) -> dict:
    rows = store.rows(
        conn,
        "MATCH (l:Lesson) WHERE l.title STARTS WITH $p RETURN l.id AS id, l.title AS title",
        {"p": title_prefix},
    )
    assert len(rows) == 1, rows
    return rows[0]


def test_only_one_writer_holds_a_store(tmp_path):
    path = tmp_path / "two-writers.rl"
    first = store.open_store(path)
    try:
        with pytest.raises(store.StoreLocked):
            store.open_store(path)
        assert store.rows(first, "MATCH (m:Meta) RETURN count(m) AS n")[0]["n"] == 1
    finally:
        store.close_store(first)
    third = store.open_store(path)  # released: the next writer gets in
    store.close_store(third)


def test_a_demo_starts_from_a_fresh_store(tmp_path, capsys):
    target = tmp_path / "demo.rl"
    outputs = []
    for name in ("first", "second"):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            fixture.run_demo(target, tmp_path / name)
        outputs.append(buffer.getvalue())
    assert outputs[0] == outputs[1]
    assert "Text search alone: 0 lesson(s)" in outputs[0]
    assert "status=confirmed" in outputs[0]
    # The demo proves that its guard is real: the test fails on the old code and passes on the fix.
    assert "tests/test_legacy.py::test_invoice_total_cents — failed" in outputs[0]
    assert "2 of 2 guarding test(s) passed" in outputs[0]
    conn = store.open_store(target, read_only=True)
    try:
        assert store.rows(conn, "MATCH (i:Incident) RETURN count(i) AS n")[0]["n"] == 1
    finally:
        store.close_store(conn)


def test_a_hub_file_does_not_carry_a_lesson(tmp_path):
    root = tmp_path / "hub"
    root.mkdir()
    fixture._git(root, "init", "-q", when="2026-02-01T09:00:00+00:00")
    files = {"spec.md": "# spec\n", "specific_test.rs": "fn streams() {}\n", "real_target.rs": "fn real() {}\n"}
    files.update({f"hub_{i}.rs": f"fn hub{i}() {{}}\n" for i in range(12)})
    for name, content in files.items():
        _write(root, name, content)
    _git(root, "initial", "2026-02-01T09:00:00+00:00")
    day = 2
    for i in range(12):  # twelve fixes that, like every fix here, also touch the spec
        _write(root, "spec.md", f"# spec\n\nchange {i}\n")
        _write(root, f"hub_{i}.rs", f"fn hub{i}() {{ {i} }}\n")
        _git(root, f"fix: tweak {i}", f"2026-02-{day:02d}T09:00:00+00:00")
        day += 1
    _write(root, "spec.md", "# spec\n\nchange real\n")
    _write(root, "specific_test.rs", "fn streams() { assert!(true); }\n")
    _write(root, "real_target.rs", "fn real() { fixed(); }\n")
    _git(root, "fix: stream the window instead of buffering", f"2026-02-{day:02d}T09:00:00+00:00")
    _write(root, "AGENTS.md", (
        "# Notes\n\n## Pitfalls\n\n"
        "- **Update the spec with every change.** `spec.md` lists each command; keep it in the same commit as the code it describes.\n"
        "- **The window must stream.** `specific_test.rs` fails when the input is held in a buffer instead of folded as it arrives.\n"
    ))
    _git(root, "docs: lessons", f"2026-02-{day + 1:02d}T09:00:00+00:00")

    repo = repo_id(None, root.name)
    conn = store.open_store(tmp_path / "hub.rl")
    try:
        ingest_repo(conn, root, history=100, store_path=tmp_path / "hub.rl")
        hub = _lesson(conn, "Update the spec")
        specific = _lesson(conn, "The window must stream")
        # The real target is connected to both lessons; only the specific one survives.
        assert _lesson_ids(conn, repo, root, ["real_target.rs"]) == [specific["id"]]
        # A file that only ever moved with the spec gets no lesson at all.
        assert _lesson_ids(conn, repo, root, ["hub_3.rs"]) == []
        # A confirmed guard must not rescue it: whether a test exists says nothing about relevance.
        confirm_guard(conn, repo, root, lesson_ref=hub["id"], test_ref="specific_test.rs", by="test")
        assert _lesson_ids(conn, repo, root, ["real_target.rs"]) == [specific["id"]]
        assert _lesson_ids(conn, repo, root, ["hub_3.rs"]) == []
        # Ablating the weighting is not a feature; saying so is: the raw evidence is still in the graph.
        raw = store.rows(conn, """
            MATCH (l:Lesson {id: $hub})-[:MENTIONS]->(g:File)<-[:TOUCHED]-(c:Commit {is_fix: true})-[:TOUCHED]->(f:File {path: 'real_target.rs'})
            RETURN count(c) AS n""", {"hub": hub["id"]})
        assert raw[0]["n"] == 1
    finally:
        store.close_store(conn)


def test_user_paths_are_relative_to_the_repo_root(tmp_path):
    root = tmp_path / "repo"
    (root / "src" / "pkg").mkdir(parents=True)
    assert query.normalize_input_path(root, str(root / "src" / "pkg" / "mod.py")) == "src/pkg/mod.py"
    assert query.normalize_input_path(root, "./src/pkg/mod.py") == "src/pkg/mod.py"
    assert query.normalize_input_path(None, "./a/b.py") == "a/b.py"
    # A path outside the repository is never collapsed to a bare file name: that could match a different file.
    outside = query.normalize_input_path(root, str(tmp_path / "outside.py"))
    assert outside.endswith("/outside.py") and outside != "outside.py"


def test_the_mcp_server_answers_over_stdio():
    root = Path(__file__).resolve().parents[1]
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "forewarn_before", "arguments": {"files": ["api.py"]}}},
    ]
    done = subprocess.run(
        [sys.executable, "-m", "forewarn", "mcp", "--store", "store/forewarn-demo.rl"],
        input="\n".join(json.dumps(item) for item in requests) + "\n",
        capture_output=True, text=True, cwd=root, timeout=120,
    )
    assert done.returncode == 0, done.stderr[-400:]
    replies = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
    by_id = {reply["id"]: reply for reply in replies if "id" in reply}
    assert by_id[1]["result"]["serverInfo"]["name"] == "forewarn"
    assert "forewarn_before" in [tool["name"] for tool in by_id[2]["result"]["tools"]]
    text = by_id[3]["result"]["content"][0]["text"]
    assert re.search(r"L-[0-9a-f]{10}\. Do not round invoice totals twice", text) and "Text search alone" not in text


def _fixture_store(tmp_path):
    root = fixture.make_fixture(tmp_path / "repo")
    store_path = tmp_path / "forewarn-self.rl"
    conn = store.open_store(store_path)
    ingest_repo(conn, root, history=300, store_path=store_path)
    return conn, repo_id(None, root.name), root, store_path


def test_a_test_file_mention_is_not_every_test_in_the_file(tmp_path):
    conn, repo, root, _ = _fixture_store(tmp_path)
    try:
        lesson = _lesson(conn, "Do not round invoice totals twice")
        guards = store.rows(conn, """
            MATCH (t:Test)-[g:GUARDS]->(l:Lesson {id: $id}) RETURN t.id AS id, g.how AS how, t.name AS name""",
            {"id": lesson["id"]})
        # The lesson names tests/test_legacy.py, which holds two test functions: one candidate, the file.
        assert [(g["name"], g["how"]) for g in guards] == [("test_legacy.py", "mentioned")]
        assert store.rows(conn, "MATCH (t:Test) RETURN count(t) AS n")[0]["n"] == 3
    finally:
        store.close_store(conn)


def test_a_function_reference_never_falls_back_to_the_file(tmp_path):
    from forewarn.actions import confirm_guard, resolve_test

    conn, repo, root, _ = _fixture_store(tmp_path)
    try:
        lesson = _lesson(conn, "Do not round invoice totals twice")
        function = f"{repo}:tests/test_legacy.py::test_format_invoice"
        assert resolve_test(conn, repo, root, "tests/test_legacy.py::test_format_invoice") == function
        assert resolve_test(conn, repo, root, "tests/test_legacy.py::test_missing") is None
        assert resolve_test(conn, repo, root, "tests/test_legacy.py") == f"{repo}:tests/test_legacy.py"
        guard = confirm_guard(conn, repo, root, lesson_ref=lesson["id"], test_ref="tests/test_legacy.py::test_format_invoice", by="test")
        assert guard["test_id"] == function
        # Re-ingesting must not resurrect a bogus node, and the real test keeps its own path.
        ingest_repo(conn, root, history=300, store_path=tmp_path / "forewarn-self.rl")
        node = store.rows(conn, "MATCH (t:Test {id: $id}) RETURN t.path AS path, t.exists AS e", {"id": function})
        assert node == [{"path": "tests/test_legacy.py", "e": True}]
        assert store.rows(conn, "MATCH (t:Test) RETURN count(t) AS n")[0]["n"] == 3
    finally:
        store.close_store(conn)


def test_a_fix_commit_is_evidence_not_a_lesson(tmp_path):
    conn, repo, root, _ = _fixture_store(tmp_path)
    try:
        # The fixture has one fix commit that touches both legacy.py and api.py: evidence, not a lesson.
        assert store.rows(conn, "MATCH (l:Lesson) RETURN count(l) AS n")[0]["n"] == 1
        assert store.rows(conn, "MATCH (c:Commit {is_fix: true}) RETURN count(c) AS n")[0]["n"] == 1
        lessons = store.rows(conn, "MATCH (l:Lesson) RETURN l.source AS source")
        assert all(row["source"] == "AGENTS.md" for row in lessons)
    finally:
        store.close_store(conn)
