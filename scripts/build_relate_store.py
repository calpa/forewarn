#!/usr/bin/env python3
"""Rebuild `store/relate.rl` from Relate's repository at the pinned commit and confirm the curated guards.

    python scripts/build_relate_store.py /path/to/a/clone/of/relatedb/relate

The clone must sit at `PINNED_COMMIT`. Node, lesson and commit ids derive from content, so a
rebuild reproduces the committed store's contents; only the `ingested_at` time differs. The
confirmed guards are not derived from the repository: they are a person's reading, kept in
`store/relate-guards.json` so the committed store can be rebuilt and checked.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from forewarn.actions import confirm_guard  # noqa: E402
from forewarn.gitutil import ensure_repo, head_sha  # noqa: E402
from forewarn.ingest import ingest_repo  # noqa: E402
from forewarn.store import close_store, open_store  # noqa: E402

PINNED_COMMIT = "e68503b8517a8210e3489eaad72ad7592a66df8e"
STORE = ROOT / "store" / "relate.rl"
GUARDS = ROOT / "store" / "relate-guards.json"
HISTORY = 400


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    repo = ensure_repo(sys.argv[1])
    at = head_sha(repo)
    if at != PINNED_COMMIT:
        print(f"the clone is at {at[:12]}, not the pinned commit {PINNED_COMMIT[:12]}")
        return 1
    STORE.unlink(missing_ok=True)
    conn = open_store(STORE)
    try:
        summary = ingest_repo(conn, repo, history=HISTORY, store_path=STORE)
        for guard in json.loads(GUARDS.read_text(encoding="utf-8")):
            done = confirm_guard(conn, summary.repo, repo, lesson_ref=guard["lesson"], test_ref=guard["test"], note=guard["note"], by=guard["by"])
            print(f"confirmed guard {done['test_id']} -> {done['lesson_id']}")
    finally:
        close_store(conn)
    print(f"repo: {summary.repo}")
    print(f"files: {summary.files}  lessons: {summary.lessons}  tests: {summary.tests}")
    print(f"fix commits: {summary.fix_commits}  co-changed edges: {summary.co_changed}")
    print(f"store: {STORE}  ({STORE.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
