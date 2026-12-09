"""Index Forewarn with itself and confirm the guards its own AGENTS.md names.

    python scripts/build_self_store.py

Every lesson in AGENTS.md ends with the test that guards it. The script ingests this
repository into `store/forewarn-self.rl`, then marks each test a lesson mentions as the
confirmed guard of that lesson, so `forewarn before --store store/forewarn-self.rl` shows
this project's own lessons together with the regression tests that hold them.
"""

import re
import sys
from pathlib import Path

from forewarn.actions import confirm_guard
from forewarn.ids import repo_id
from forewarn.ingest import ingest_repo
from forewarn.store import close_store, open_store, rows

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "store" / "forewarn-self.rl"
TEST_REF = re.compile(r"`(tests/[\w/.\-]+\.py)(?:::([\w\-]+))?`")


def main() -> int:
    conn = open_store(STORE)
    try:
        summary = ingest_repo(conn, ROOT, history=300, store_path=STORE)
        repo = summary.repo
        lessons = rows(conn, "MATCH (l:Lesson {repo: $repo}) RETURN l.id AS id, l.title AS title, l.text AS text", {"repo": repo})
        confirmed = 0
        for lesson in lessons:
            for path, name in TEST_REF.findall(lesson["text"] or ""):
                ref = f"{path}::{name}" if name else path
                try:
                    confirm_guard(conn, repo, ROOT, lesson_ref=lesson["id"], test_ref=ref, by="forewarn build_self_store",
                                  note="AGENTS.md names this test as the guard of the lesson")
                    confirmed += 1
                except Exception as error:  # noqa: BLE001 - a lesson may name a test the parser cannot resolve
                    print(f"  not confirmed: {lesson['title'][:50]} -> {ref}: {error}", file=sys.stderr)
        unguarded = rows(conn, """
            MATCH (l:Lesson {repo: $repo}) WHERE NOT (:Test)-[:GUARDS {status: 'confirmed'}]->(l)
            RETURN l.title AS title""", {"repo": repo})
    finally:
        close_store(conn)
    print(f"repo={repo} lessons={summary.lessons} tests={summary.tests} confirmed_guards={confirmed} "
          f"still_without_confirmed_guard={len(unguarded)} store={STORE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
