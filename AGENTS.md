# Forewarn project notes

## Verification

- Run `.venv/bin/pytest -q` after changing ingestion, querying, or CLI behavior. The end-to-end tests build the deterministic fixture and check indirect graph evidence, deterministic incident IDs, guard preservation across re-ingest, and audit output.
- Run `.venv/bin/python -m compileall -q src scripts` and `.venv/bin/forewarn demo --store /tmp/forewarn-demo-check.rl` before considering a user-facing change complete. The demo must show zero baseline text matches for `api.py` but a graph match through `legacy.py` and the fix commit.

## Pitfalls

- **Keep store opens short and explicit.** `src/forewarn/store.py` treats the single-file `.rl` store as a shared resource that should be opened, used, and closed by each command. Do not keep a long-lived writer in the CLI or MCP server, because a `.rl` bundle admits only one process at a time and users should not see avoidable `storage locked` errors.
- **Do not treat fix commits as lessons.** `src/forewarn/ingest.py` may use a fix commit as evidence when it touches both a lesson-mentioned file and the target file, but the commit itself is not a lesson. Lessons must come explicitly from `AGENTS.md`, `CLAUDE.md`, or files passed with `--lessons-from`; changing this boundary makes warnings less explainable.
- **Preserve confirmed guards across re-ingest.** `src/forewarn/ingest.py` rebuilds candidate `GUARDS` relationships during ingestion, but a relationship confirmed through `forewarn guard` must never be downgraded or deleted merely because heuristic candidate generation changed. Use `tests/test_end_to_end.py` as the regression guard.
