"""A small, time-fixed example repository so the demo needs no external service.

The fixture is deliberately tiny and honest: three commits with fixed authors and dates, one
explicit lesson, one fix that ships its regression test. The test added by the fix fails on the
code before the fix and passes after it, which the demo shows by putting the bug back.
Everything Forewarn shows in its demo and tests comes from here, so the graph built from it is
identical on every machine.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

README = "# Fixture\n\nA tiny invoice service used by the Forewarn demo.\n"

LEGACY_V1 = (
    "def line_cents(unit_price, quantity):\n"
    "    return round(unit_price * quantity * 100)\n"
    "\n\n"
    "def invoice_total_cents(lines):\n"
    "    return sum(line_cents(price, quantity) for price, quantity in lines)\n"
    "\n\n"
    "def format_invoice(total_cents):\n"
    '    return f"${total_cents / 100:.2f}"\n'
)

LEGACY_V2 = (
    "def line_cents(unit_price, quantity):\n"
    "    cents = round(unit_price * 100)\n"
    "    return cents * quantity\n"
    "\n\n"
    "def invoice_total_cents(lines):\n"
    "    return sum(line_cents(price, quantity) for price, quantity in lines)\n"
    "\n\n"
    "def format_invoice(total_cents):\n"
    '    return f"${total_cents / 100:.2f}"\n'
)

API_V1 = (
    "from legacy import format_invoice, invoice_total_cents\n"
    "\n\n"
    "def invoice_response(lines):\n"
    "    total = invoice_total_cents(lines)\n"
    '    return {"total_cents": total, "display": format_invoice(total)}\n'
)

API_V2 = (
    "from legacy import format_invoice, invoice_total_cents\n"
    "\n\n"
    "def invoice_response(lines):\n"
    "    # Keep the public API in integer cents; formatting happens only at the edge.\n"
    "    total = invoice_total_cents(lines)\n"
    '    return {"total_cents": total, "display": format_invoice(total)}\n'
)

# The test file before the fix: it passed on the buggy code, so it never caught the drift.
TEST_LEGACY_BEFORE = (
    "from legacy import format_invoice\n"
    "\n\n"
    "def test_format_invoice():\n"
    '    assert format_invoice(1234) == "$12.34"\n'
)

# 0.035 times 4: the old code rounds 14.0 to 14, the rule below rounds 3.5 cents once to 4, times 4 is 16.
TEST_LEGACY = (
    TEST_LEGACY_BEFORE.replace("from legacy import format_invoice\n", "from legacy import format_invoice, invoice_total_cents\n")
    + "\n\n"
    "def test_invoice_total_cents():\n"
    "    # Each unit price is rounded to whole cents once, then multiplied by the quantity.\n"
    "    assert invoice_total_cents([(0.035, 4)]) == 16, \"a unit price is rounded once, before it is multiplied\"\n"
)

AGENTS = (
    "# Agent notes\n\n## Pitfalls\n\n"
    "- **Do not round invoice totals twice.** `legacy.py` keeps money in integer cents until "
    "the presentation boundary: each unit price is rounded to whole cents once, then multiplied "
    "by the quantity. Intermediate rounding used to drift by a cent when quantities were "
    "multiplied. Keep calculations in cents, and use `tests/test_legacy.py` as the regression "
    "guard whenever invoice formatting or total calculation changes.\n"
)


def _git(root: Path, *args: str, when: str) -> None:
    env = {
        "GIT_AUTHOR_NAME": "Forewarn Demo",
        "GIT_AUTHOR_EMAIL": "demo@example.com",
        "GIT_COMMITTER_NAME": "Forewarn Demo",
        "GIT_COMMITTER_EMAIL": "demo@example.com",
        "GIT_AUTHOR_DATE": when,
        "GIT_COMMITTER_DATE": when,
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "HOME": str(root.parent),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    }
    subprocess.run(
        ["git", "-C", str(root), "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
        check=True, env=env, capture_output=True,
    )


def _write(root: Path, path: str, content: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _commit(root: Path, message: str, when: str) -> None:
    _git(root, "add", "-A", when=when)
    _git(root, "commit", "-q", "-m", message, when=when)


def make_fixture(root: Path | str) -> Path:
    """Create the example repository at `root`. Refuses a directory that already has content."""
    root = Path(root)
    if root.exists() and any(root.iterdir()):
        raise RuntimeError(f"fixture directory is not empty: {root}")
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q", when="2026-01-01T09:00:00+00:00")
    _write(root, "README.md", README)
    _write(root, "legacy.py", LEGACY_V1)
    _write(root, "api.py", API_V1)
    _write(root, "tests/test_legacy.py", TEST_LEGACY_BEFORE)
    _commit(root, "initial invoice service", "2026-01-01T09:00:00+00:00")
    _write(root, "legacy.py", LEGACY_V2)
    _write(root, "api.py", API_V2)
    _write(root, "tests/test_legacy.py", TEST_LEGACY)
    _commit(root, "fix: keep invoice rounding in cents", "2026-01-08T09:00:00+00:00")
    _write(root, "AGENTS.md", AGENTS)
    _commit(root, "docs: record invoice rounding lesson", "2026-01-09T09:00:00+00:00")
    return root


def run_demo(store_path: Path | str, fixture_dir: Path | str | None = None) -> Path:
    """Run the whole loop on the fixture and print what a judge can reproduce."""
    from .actions import check_lesson, confirm_guard, format_check, record_incident
    from .ingest import ingest_repo
    from .query import audit_data, baseline_matches, before, format_audit, format_report
    from .store import close_store, open_store

    store_path = Path(store_path)
    # The demo must show the same thing every time: a store left by an earlier run would keep
    # its confirmed guards and incidents (re-ingest preserves those on purpose).
    store_path.unlink(missing_ok=True)
    temp = None
    if fixture_dir is None:
        temp = tempfile.mkdtemp(prefix="forewarn-demo-")
        fixture_dir = Path(temp)
    # The example repository always lives in a directory called `repo`: without a remote its
    # repository id is its directory name, and that id is part of every lesson and incident id.
    # A different directory would make the "same" demo print different ids.
    root = make_fixture(Path(fixture_dir) / "repo")

    print("1. ingest")
    conn = open_store(store_path)
    try:
        summary = ingest_repo(conn, root, history=300, store_path=store_path)
        print(f"   repo={summary.repo} files={summary.files} lessons={summary.lessons} tests={summary.tests}")
        print(f"   fix_commits={summary.fix_commits} co_changed_edges={summary.co_changed}")
        print(f"   store={store_path}")

        print("\n2. before editing api.py")
        report = before(conn, summary.repo, root, ["api.py"], limit=5)
        print(indent(format_report(report, baseline_matches(conn, summary.repo, ["api.py"], root))))
        lesson_id = report["lessons"][0]["lesson_id"]

        print("\n3. record")
        incident = record_incident(
            conn, summary.repo, root,
            lesson_ref=lesson_id,
            summary="Demo incident: an API invoice response drifted by one cent after intermediate rounding.",
            files=["api.py"],
        )
        print(f"   incident={incident['incident_id']} lesson={incident['lesson_id']}")

        print("\n4. guard")
        guard = confirm_guard(conn, summary.repo, root, lesson_ref=lesson_id,
                              test_ref="tests/test_legacy.py", by="forewarn demo")
        print(f"   {guard['test_id']} -> {guard['lesson_id']} status={guard['status']}")

        print("\n5. check: does the guard catch the bug? Put the old rounding back and run the tests")
        _write(root, "legacy.py", LEGACY_V1)
        try:
            print(indent(format_check(check_lesson(conn, summary.repo, root, lesson_id))))
        finally:
            _write(root, "legacy.py", LEGACY_V2)
        print("   with the fix in place:")
        print(indent(format_check(check_lesson(conn, summary.repo, root, lesson_id))))

        print("\n6. audit")
        print(indent(format_audit(audit_data(conn, summary.repo))))
    finally:
        close_store(conn)
    print(f"\nPersistent Relate store: {store_path}")
    if temp is not None:
        shutil.rmtree(temp, ignore_errors=True)
    return store_path


def default_demo_store() -> Path:
    """A store in a new temporary directory: the demo's default, so that running it never changes a clone."""
    return Path(tempfile.mkdtemp(prefix="forewarn-demo-")) / "forewarn-demo.rl"


def indent(text: str) -> str:
    return "\n".join(f"   {line}" if line else line for line in text.splitlines())


if __name__ == "__main__":
    import sys

    run_demo(sys.argv[1] if len(sys.argv) > 1 else default_demo_store())
