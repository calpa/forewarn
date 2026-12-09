"""The record and guard write actions. IDs are deterministic, so retries do not duplicate incidents."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

from .ids import file_id, incident_id, lesson_id, test_id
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
            if lesson_ref == "new":
                # A lesson recorded from an incident is about the files of that incident: say so,
                # or `before` would never find it for those files.
                conn.execute(
                    "MATCH (l:Lesson {id: $lid}), (f:File {id: $fid}) MERGE (l)-[m:MENTIONS {via: 'recorded'}]->(f)",
                    {"lid": lid, "fid": fid},
                )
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


# Runs the plain `test_*` functions of one file in a fresh interpreter. pytest is used only for
# its assertion rewriting when it is installed, so a failure says what the values were.
_PLAIN_TEST_RUNNER = """
import importlib.util, inspect, pathlib, sys
target = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(target.parent))
try:
    import pytest
    pytest.register_assert_rewrite(target.stem)
except ImportError:
    pass
spec = importlib.util.find_spec(target.stem)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
only = sys.argv[2]
for name in sorted(n for n in vars(module) if n.startswith("test_")):
    if only and name != only:
        continue
    test = getattr(module, name)
    if not callable(test):
        continue
    # A test that needs a fixture cannot be called by hand. It is reported here and run through pytest instead.
    needed = [parameter.name for parameter in inspect.signature(test).parameters.values()
              if parameter.default is inspect.Parameter.empty
              and parameter.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    if needed:
        print("fixture\t" + name + "\t" + ",".join(needed))
        continue
    try:
        test()
        print("passed\t" + name)
    except AssertionError as error:
        print("failed\t" + name + "\t" + (" ".join(str(error).split()) or "assertion failed"))
    except Exception as error:
        print("error\t" + name + "\t" + type(error).__name__ + ": " + " ".join(str(error).split()))
"""


def pytest_available() -> bool:
    return importlib.util.find_spec("pytest") is not None


def _child_environment() -> dict[str, str]:
    """The current environment with bytecode writing off: running a guard must leave nothing in the repository."""
    return {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}


def _run_with_pytest(root: Path, node_ids: list[str]) -> list[dict]:
    """Run test node ids through pytest, which provides the fixtures. Nothing is written into the repository.

    Results come from pytest's XML report, written to a temporary directory outside the repository. Its text
    summary is not read: pytest shortens those lines to the terminal width, so on an 80-column terminal the
    same failure read `failed: Assert…` where it read `failed: AssertionError` on CI (pytest does not shorten
    lines there). A review found this on 2026-12-09.
    """
    environment = _child_environment()
    results = []
    with tempfile.TemporaryDirectory(prefix="forewarn-check-") as scratch:
        report = Path(scratch) / "pytest.xml"
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", "--no-header", f"--junitxml={report}", *node_ids],
            cwd=root, capture_output=True, text=True, env=environment,
        )
        if report.exists():
            for case in ElementTree.parse(report).iter("testcase"):
                status, detail = "passed", ""
                for child in case:
                    if child.tag in ("failure", "error", "skipped"):
                        status = "failed" if child.tag == "failure" else child.tag
                        detail = child.get("message") or ""
                first_line = next(iter(detail.splitlines()), "")
                results.append({"test_name": case.get("name"), "status": status, "detail": " ".join(first_line.split())})
    ran = {item["test_name"] for item in results}
    for node_id in node_ids:
        if node_id.split("::")[-1] not in ran:
            tail = " ".join((proc.stderr.strip() or proc.stdout.strip()).split())[-200:]
            results.append({"test_name": node_id.split("::")[-1], "status": "error", "detail": tail or f"pytest exit code {proc.returncode}"})
    return results


def run_test_file(repo_root: str | Path, test_path: str, test_name: str | None = None) -> list[dict]:
    """Run the `test_*` functions of one test file; nothing in the repository is modified.

    A test that takes no arguments is called in a fresh interpreter. A test that needs a fixture runs
    through pytest when pytest is installed, and is reported as not run otherwise. One test function
    can be named; otherwise every `test_*` function in the file runs.
    """
    root = Path(repo_root)
    target = root / test_path
    label = test_name or "*"
    if not target.is_file():
        return [{"test_name": label, "status": "missing", "detail": f"{test_path} does not exist"}]
    proc = subprocess.run(
        [sys.executable, "-c", _PLAIN_TEST_RUNNER, str(target), test_name or ""],
        cwd=root, capture_output=True, text=True, env=_child_environment(),
    )
    results = []
    fixtures: list[tuple[str, str]] = []
    for line in proc.stdout.splitlines():
        status, _, rest = line.partition("\t")
        name, _, detail = rest.partition("\t")
        if status == "fixture":
            fixtures.append((name, detail))
        else:
            results.append({"test_name": name, "status": status, "detail": detail})
    if not results and not fixtures:
        detail = " ".join((proc.stderr.strip() or proc.stdout.strip()).split())[-200:]
        results.append({"test_name": label, "status": "error", "detail": detail or f"exit code {proc.returncode}"})
    if fixtures:
        if pytest_available():
            results.extend(_run_with_pytest(root, [f"{test_path}::{name}" for name, _ in fixtures]))
        else:
            results.extend(
                {"test_name": name, "status": "skipped", "detail": f"not run: needs {detail} and pytest is not installed"}
                for name, detail in fixtures
            )
    if test_name and not any(item["test_name"] == test_name for item in results):
        results.append({"test_name": test_name, "status": "missing", "detail": f"no test function called {test_name} in {test_path}"})
    return results

def check_lesson(conn, repo: str, repo_root: str | Path, lesson_ref: str) -> dict:
    """Run the tests recorded as guards of a lesson, confirmed guards first."""
    lesson = find_lesson(conn, repo, lesson_ref)
    if not lesson:
        raise ValueError(f"Lesson not found: {lesson_ref}")
    guards = rows(
        conn,
        """
        MATCH (t:Test)-[g:GUARDS]->(l:Lesson {id: $lid})
        RETURN t.path AS path, t.name AS name, t.exists AS exists, g.status AS status
        ORDER BY (g.status <> 'confirmed'), t.path, t.name
        """,
        {"lid": lesson["id"]},
    )
    results: list[dict] = []
    seen: set[tuple[str, str | None]] = set()
    # When a whole file is a guard, its functions are covered by that run.
    whole_files = {guard["path"] for guard in guards if PurePosixPath(guard["path"]).name == guard["name"]}
    for guard in guards:
        # A node named after the file itself stands for every test function in that file.
        file_level = PurePosixPath(guard["path"]).name == guard["name"]
        name = None if file_level else guard["name"]
        if (guard["path"], name) in seen or (not file_level and guard["path"] in whole_files):
            continue
        seen.add((guard["path"], name))
        common = {"path": guard["path"], "guard": guard["status"]}
        if not guard["exists"]:
            results.append({**common, "test_name": guard["name"], "status": "missing", "detail": "the test file no longer exists"})
            continue
        results.extend({**common, **item} for item in run_test_file(repo_root, guard["path"], name))
    failed = sum(item["status"] not in ("passed", "skipped") for item in results)
    return {"lesson_id": lesson["id"], "title": lesson["title"], "results": results, "failed": failed,
            "skipped": sum(item["status"] == "skipped" for item in results)}

def format_check(checked: dict) -> str:
    lines = [f"{checked['lesson_id']}. {checked['title']}"]
    if not checked["results"]:
        lines.append("  no test is recorded as a guard of this lesson")
    for item in checked["results"]:
        test = item["test_name"]
        where = f"{item['path']}::{test}" if test != "*" else item["path"]
        note = f": {item['detail']}" if item["status"] != "passed" else ""
        lines.append(f"  {where} — {item['status']}{note}")
    if checked["results"]:
        passed = sum(item["status"] == "passed" for item in checked["results"])
        not_run = checked["results"] and any(item["status"] == "skipped" for item in checked["results"])
        lines.append(f"  {passed} of {len(checked['results'])} guarding test(s) passed" + (f", {checked['skipped']} not run" if not_run else ""))
    return "\n".join(lines)
