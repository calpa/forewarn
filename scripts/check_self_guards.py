"""Run every confirmed guard of the committed self store with the same code `forewarn check` uses.

    python scripts/check_self_guards.py

Exit status 1 when one guarding test fails. Continuous integration runs this, so a change that breaks a test
this repository's own lessons rely on is red even when the lesson itself is not part of a test module's name.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from forewarn.actions import check_lesson, format_check  # noqa: E402
from forewarn.gitutil import remote_url  # noqa: E402
from forewarn.ids import repo_id  # noqa: E402
from forewarn.store import close_store, open_store, rows  # noqa: E402


def main() -> int:
    repo = repo_id(remote_url(ROOT), ROOT.name)
    conn = open_store(ROOT / "store" / "forewarn-self.rl", read_only=True)
    try:
        lessons = rows(
            conn,
            "MATCH (t:Test)-[g:GUARDS {status: 'confirmed'}]->(l:Lesson) RETURN DISTINCT l.id AS id ORDER BY id",
        )
        checked = [check_lesson(conn, repo, ROOT, lesson["id"]) for lesson in lessons]
    finally:
        close_store(conn)
    for item in checked:
        print(format_check(item))
    failing = sum(1 for item in checked if item["failed"])
    print(f"lessons with a confirmed guard: {len(checked)}; with a failing guard: {failing}")
    return 1 if failing else 0


if __name__ == "__main__":
    raise SystemExit(main())
