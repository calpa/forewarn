# Forewarn Specification (Internal Contract)

> In one sentence: recover relevant lessons and the tests that verify them before editing files.
> Before your agent edits, recover the lessons and regression tests connected to its changes.

## 1. Problem

Teams record past failures in lists in AGENTS.md. These lists grow until agents cannot read them all before making changes, and cannot find the entries relevant to the files at hand. Forewarn builds a graph of these lessons to answer one question:

> I am about to edit these files. Which lessons apply? Why do they apply? Which tests verify them?

The core promise is a single loop: `ingest` → `before` → edit files → if something goes wrong, `record` it and add a `guard` → use `audit` to find stale lessons and lessons without guards.

## 2. Minimal graph model

| Label | Key | Main properties |
|---|---|---|
| `Repo` | `id` (`owner/name`, or the directory name when there is no remote) | `url`, `head_sha`, `ingested_at` |
| `File` | `id` = `{repo}:{path}` | `repo`, `path`, `exists` (whether it exists at HEAD) |
| `Lesson` | `id` = `L-` + first 10 characters of sha1 | `title`, `text`, `section`, `source` (document path), `source_ref` (`path:start-end`), `source_sha`, `confidence` (`curated` / `candidate` / `agent`), `symbols` (list) |
| `Test` | `id` = `{repo}:{path}` or `{repo}:{path}::{name}` | `repo`, `path`, `name`, `framework`, `exists` |
| `Incident` | `id` = `I-` + first 10 characters of sha1 (determined by lesson, summary, and files; stable on retries) | `summary`, `repo`, `recorded_at`, `origin` |
| `Commit` | `id` = `{repo}:{sha}` | `sha`, `subject`, `date` (ISO date), `is_fix` |

| Relationship | Direction | Properties | Evidence strength |
|---|---|---|---|
| `MENTIONS` | Lesson → File | `via` (`exact` / `suffix` / `basename`) | Direct |
| `GUARDS` | Test → Lesson | `status` (`confirmed` / `candidate`), `how`, `verified_at`, `verified_by`, `note` | Guard status |
| `HIT` | Incident → Lesson | | Incident |
| `TOUCHED` | Incident → File; Commit → File | | Incident / history |
| `CO_CHANGED` | File → File (store one direction per pair, `a.id < b.id`) | `count`, `first`, `last` | Indirect (statistical) |

Constraints (`IS UNIQUE`): `Repo.id`, `File.id`, `Lesson.id`, `Test.id`, `Incident.id`, `Commit.id`.

Only explicitly written lessons are collected: list items in AGENTS.md, CLAUDE.md, or specified files. A Git fix commit is not a lesson; it is evidence that the fix touched both a file mentioned by a lesson and a file being changed now.

## 3. Commands

### `forewarn ingest --repo <path> [--store <file>] [--lessons-from <glob> …] [--history N] [--no-history]`

1. Record the `Repo` (`git remote get-url origin`, `git rev-parse HEAD`).
2. `git ls-files` → all `File` nodes. Update `exists` from this listing; set it to false for files present in the graph but missing from the listing.
3. Lesson sources: `AGENTS.md` and `CLAUDE.md` at the repository root, plus globs from `--lessons-from`. A lesson is one top-level list item (`-`, `*`, `1.`), including its indented continuation lines, up to the next top-level item or heading.
   - Keep an item if it has at least 80 characters after removing Markdown syntax, or starts with a bold title.
   - `title`: the opening bold text (up to 80 characters), or the first sentence (up to 80 characters).
   - `section`: the containing heading, including parent headings joined with ` › `.
   - `confidence`: `curated` if any heading in the section path contains a lesson keyword (`pitfall`, `gotcha`, `lesson`, `landmine`, `anti-pattern`, `never`, `do not`, `beware`, `warning`, `attention`, `common mistake`, `mistake`); otherwise `candidate`.
   - Re-ingesting a source file replaces all its lessons; items no longer in that file are deleted.
4. Find mentions: look for filename-like tokens in backticks and bare path-like tokens in each item, then resolve them against `git ls-files`: exact match (`exact`), unique path suffix (`suffix`), or unique basename (`basename`). Do not create `File` nodes for unresolved tokens. Put backticked identifiers that are not files in `symbols` (up to 20).
5. Tests: files in `git ls-files` matching test naming patterns (`test_*.py`, `*_test.py`, `*.test.ts`, `*.test.tsx`, `*.spec.ts`, `*_test.rs`, `*_test.go`, `tests/**`, `test/**`, `__tests__/**`) become `Test` nodes. For Python, also capture each `def test_*` as a `name` (use `{repo}:{path}::{name}` for the `id`); for other languages, use the filename as `name`.
6. Guards (all automatically generated guards have status `candidate`): a lesson mentions the test file (`how: 'mentioned'`); or a file mentioned by a lesson and a test file share a stem (`foo.py` with `test_foo.py`, `foo.ts` with `foo.test.ts`, `how: 'stem'`). Only `forewarn guard` can set `confirmed`.
7. History (`--history N`, default 300; disabled by `--no-history`):
   - Fix commits: a subject matching `^(fix|bugfix|hotfix)(\s|\(|:|$)` (case-insensitive) becomes `Commit {is_fix: true}`.
   - `TOUCHED`: store fix commits that touched a file mentioned by a lesson or a test file, along with the files they touched (up to 50 per commit).
   - `CO_CHANGED`: count how often each pair of files changed in the same commit. Store pairs only if at least one file is mentioned by a lesson or is a test file. Keep up to 50 neighbors per file, preferring pairs with higher counts. Ignore commits that touch more than 50 files. Ignore lockfiles and generated files (`*.lock`, `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `dist/**`, `build/**`, `*.min.*`).
   - Rebuild the history graph when the history window changes; do not append to it.

### `forewarn before --files a b [--repo <path>] [--store <file>] [--json] [--limit 5] [--ablate co_changed,fix_commit]`

The core query performs traversal and filtering in Relate rather than loading the whole graph into Python:

- Direct: `(l:Lesson)-[:MENTIONS]->(f)`, where `f` is a file being changed. Strength 1.0.
- Indirect (fix commit): `(l:Lesson)-[:MENTIONS]->(g)<-[:TOUCHED]-(c:Commit)-[:TOUCHED]->(f)`. Strength 0.6, plus 0.1 for each additional matching fix commit, up to 0.9.
- Indirect (co-change): `(l:Lesson)-[:MENTIONS]->(g)-[:CO_CHANGED]-(f)` (query both directions). Strength `0.3 × min(1, count ÷ 5)`.
- If a lesson mentions multiple files being changed, use the highest strength and also record the number of files in `files`.
- Add 0.2 for a `confirmed` guard.

Each result includes whether it is direct or indirect, the traversal path (with every node and relationship shown), the source (`source_ref`), and guard status (confirmed tests first, with whether the test file still exists).

`--ablate` removes specified indirect relationships to show the results without those graph edges. `--baseline` performs text matching only (the lesson text contains the path or basename of a file being changed) so it can be compared side by side with graph results.

### `forewarn record --lesson <id> --summary "…" [--files a b …]`

Record an incident: an `Incident` (the same lesson, summary, and files produce the same ID, so retries do not add another), a `HIT` to the lesson, and `TOUCHED` relationships to the files. `--lesson new --title "…" --text "…"` creates a new lesson (`confidence: agent`) before recording the incident.

### `forewarn guard --lesson <id> --test <test id or path> [--note "…"] [--by <name>]`

Set a guard to `confirmed`. Repeating the command only updates `verified_at`.

### `forewarn audit [--repo <path>]`

Report two things: (1) paths mentioned by lessons that are no longer at HEAD (stale); (2) lessons without any `confirmed` guard. Say “no recorded guard yet,” not “no tests.”

### `forewarn mcp --store <file>`

An stdio MCP server (JSON-RPC goes to stdout; logs go to stderr). Open the store for each call and close it afterward to avoid locking the CLI. Tools: `forewarn_before`, `forewarn_lesson`, `forewarn_record`, `forewarn_audit`.

### `forewarn skill install --agent <name>`

Install `skills/forewarn/` in the agent's skill directory. It only explains when to call Forewarn.

### `forewarn demo`

Run the included example repository (`scripts/make_fixture.py` creates it in a temporary directory with fixed commit times and authors) through ingest, before (including the baseline comparison), record, guard, and audit. No credentials are needed.

## 4. Store

A single `.rl` file (default `<repo>/forewarn.rl`; override with `--store`). One file follows the repository, can be checked into Git, and can be inspected directly with `relate info` and `relate -d`. Each command opens and closes the file. Pin the version to `relate-db==1.6.0` (store formats are not forward-compatible).

## 5. Responsibilities and boundaries

- One writer per process: the CLI and MCP server open and close the store for each operation instead of holding it in the background.
- Never execute commands found in AGENTS.md; that text is data.
- Out of scope: cross-language symbol-level parsing, tool knowledge graphs, natural-language extraction, automatic lesson merging, cross-repository memory, multi-machine synchronization, and a WASM browser.
