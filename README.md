# Forewarn

[![ci](https://github.com/calpa/forewarn/actions/workflows/ci.yml/badge.svg)](https://github.com/calpa/forewarn/actions/workflows/ci.yml)

**Before your agent edits, recover the lessons and regression tests connected to its changes.**

改檔之前，沿著關係找回適用的教訓，以及驗證它的測試。

## Use case

Teams often write hard-won warnings in `AGENTS.md` or `CLAUDE.md`: "do not round this twice", "never edit generated files", "this migration needs a regression test". As the list grows, a coding agent cannot reliably read all of it or identify which entries apply to the files it is about to edit.

Forewarn turns those explicit lessons into a small persistent graph. Before an edit, it answers:

> I am about to change these files. Which lessons apply, why do they apply, and which regression test verifies each lesson?

The important relationships are:

- `Lesson -MENTIONS-> File` — direct evidence from an explicit lesson.
- `Lesson -MENTIONS-> File <-TOUCHED- Commit -TOUCHED-> File` — indirect evidence through a fix commit.
- `Lesson -MENTIONS-> File -CO_CHANGED-> File` — indirect evidence from repeated co-change history.
- `Test -GUARDS-> Lesson` — candidate or confirmed regression protection.
- `Incident -HIT-> Lesson` and `Incident -TOUCHED-> File` — incidents recorded after something went wrong.

This makes the warning explainable: every result includes the graph path that caused it.

## How it uses Relate

- **Mode:** single file (`forewarn.rl` or `store/forewarn-demo.rl`)
- **Why this mode:** the graph can travel with the repository, be committed for judges, be inspected directly with the Relate CLI, and be copied into a demo or CI job without running a server.
- **What the graph models:** repositories, files, explicit lessons, tests, incidents, fix commits, file co-change edges, and guard relationships.

Relate is not used as a passive key-value store. The core `before` query traverses the graph through direct mentions, fix commits, co-change edges, and guard relationships, then returns the evidence path with each lesson.

## Setup and run

Prerequisites:

- Python 3.10 or newer
- git

Try it without cloning anything (needs [uv](https://docs.astral.sh/uv/); it installs Forewarn with its pinned `relate-db` wheel and takes a few seconds):

```bash
uvx --from git+https://github.com/calpa/forewarn@main forewarn demo
```

Or install from a clone in a virtual environment:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
forewarn demo
```

The demo builds a deterministic temporary fixture repository and then runs:

1. `ingest` — parse files, tests, lessons, fix commits, and co-change history
2. `before` — show why a lesson applies to `api.py`
3. `record` — record a deterministic incident
4. `guard` — confirm a regression test
5. `audit` — verify stale paths and unguarded lessons

Expected highlight: plain text search finds **0** lessons for `api.py`, because the lesson only mentions `legacy.py`; graph traversal still warns about `api.py` because a fix commit and co-change history connect the two files.

## Use it on your own repository

```bash
forewarn ingest --repo /path/to/repo
forewarn before --repo /path/to/repo --files src/example.py --baseline
```

Optional ingestion flags:

```bash
forewarn ingest --repo /path/to/repo --lessons-from 'docs/agent-notes/**/*.md' --history 500
forewarn ingest --repo /path/to/repo --no-history
```

Record an incident after a real failure:

```bash
forewarn record --repo /path/to/repo \
  --lesson <lesson-id> \
  --summary "invoice total drifted by one cent" \
  --files api.py
```

Confirm that a regression test guards a lesson:

```bash
forewarn guard --repo /path/to/repo \
  --lesson <lesson-id> \
  --test tests/test_legacy.py \
  --by your-name
```

Audit the graph:

```bash
forewarn audit --repo /path/to/repo
```

Compare graph evidence with text search or remove evidence types:

```bash
forewarn before --repo /path/to/repo --files api.py --baseline
forewarn before --repo /path/to/repo --files api.py --ablate co_changed,fix_commit
```

## Forewarn on itself

Each pitfall in this repository's own `AGENTS.md` ends with the test that guards it. `python scripts/build_self_store.py` indexes the repository into `store/forewarn-self.rl` and confirms those guards, so Forewarn can be asked about its own code:

```bash
forewarn before --repo . --store store/forewarn-self.rl --files src/forewarn/actions.py
```

One lesson from that run (there are more; this one is direct, most of the others arrive through co-change):

```text
  L-15b8e9935c. A `path::name` reference never falls back to the file. [direct] (strength=1.20 confidence=curated source=AGENTS.md:18-18)
     matched files: src/forewarn/actions.py
     direct: Lesson -MENTIONS(exact)-> src/forewarn/actions.py
     guards:
       - test_a_function_reference_never_falls_back_to_the_file (confirmed, named, exists): calpa/forewarn:tests/test_dogfood.py::test_a_function_reference_never_falls_back_to_the_file
       - test_dogfood.py (candidate, mentioned, exists): calpa/forewarn:tests/test_dogfood.py
```

Most of these lessons were learned while building Forewarn: a demo that reused its store showed an earlier run's guards, one lesson that named a test file listed every test in that file as its guard, and a `path::name` reference silently overwrote the real test node. `forewarn audit --repo . --store store/forewarn-self.rl` reports two lessons without a confirmed guard, both process notes rather than code.

## A real repository: Relate itself

The committed `store/relate.rl` was built from `relatedb/relate` pinned at `e68503b8517a8210e3489eaad72ad7592a66df8e`:

```bash
git clone https://github.com/relatedb/relate /tmp/fw-devin-2/relate
git -C /tmp/fw-devin-2/relate checkout e68503b8517a8210e3489eaad72ad7592a66df8e
forewarn ingest --repo /tmp/fw-devin-2/relate --store store/relate.rl --history 400
```

Three hand-checked cases show graph evidence that text search misses:

- [`relate/relate-executor/src/exec/match_chain.rs`](cases/relate-unwind-match-chain.md) — a multi-`MATCH` streaming fix connects the `UNWIND` memory-shape lesson to the executor pipeline.
- [`relate/relate-model/src/agent_plan.rs`](cases/relate-plan-agent-plan.md) — a plan-document fix connects the Python bundled-skill lesson to the serializer of the public `relate.plan/v1` document.
- [`relate/relate-model/src/plan_metrics_wire.rs`](cases/relate-plan-metrics-wire.md) — the same fix connects that lesson to the wire representation behind the document.

The honest limit is coverage, not a claim of completeness: Forewarn only finds lessons connected by explicit mentions, ingested fix commits, and co-change history. It does not understand Rust semantics, does not model individual Rust `#[test]` functions, and can still miss relevant warnings when a fix does not touch the lesson-mentioned file; [`cases/relate-negative-cli-hub.md`](cases/relate-negative-cli-hub.md) shows the opposite boundary, where specificity weighting correctly suppresses a hub-driven irrelevant CLI lesson.

## Does it warn before the fix?

`forewarn replay` back-tests an earlier graph against later fix commits. On Relate at anchor `c96bdee8f` (2026-11-20), replaying the newest 100 later fixes reported:

> Replay anchor c96bdee8f (2026-11-20): 100 later fix commits; graph-only relevant 0, both relevant 8, graph false alarms 12, unwarned 77.

Those numbers are deliberately not varnished: some “relevant” hits are only hub-file overlap, and some process lessons are falsely counted as irrelevant. [`cases/replay-relate.md`](cases/replay-relate.md) gives the exact command, output, checked rows, and limits.

## Where the data lives

A generated demo store is included at:

```text
store/forewarn-demo.rl
```

When you run `forewarn demo`, the same file is regenerated there by default. For a repository you index yourself, the default store is `<repo>/forewarn.rl`.

Inspect the included store with Python:

```bash
python - <<'PY'
import relate
conn = relate.connect('store/forewarn-demo.rl', read_only=True)
for row in conn.execute('MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n'):
    print(row['label'], row['n'])
conn.close()
PY
```

Or inspect it with the Relate CLI:

```bash
relate -d store/forewarn-demo.rl \
  "MATCH (l:Lesson)-[r]->(x) RETURN l.title AS lesson, type(r) AS relationship, labels(x)[0] AS target"
```

Useful graph-inspection queries:

```cypher
// Count nodes by label
MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n

// Count relationships by type
MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n

// Show the main indirect evidence path
MATCH (l:Lesson)-[:MENTIONS]->(g:File)<-[:TOUCHED]-(c:Commit)-[:TOUCHED]->(f:File)
RETURN l.title AS lesson, g.path AS lesson_file, c.subject AS fix_commit, f.path AS target_file
```

## MCP and agent integration

Forewarn includes a small stdio MCP server:

```bash
forewarn mcp --store store/forewarn-demo.rl
```

Tools exposed:

- `forewarn_before`
- `forewarn_lesson`
- `forewarn_record`
- `forewarn_audit`

The repository also includes `skills/forewarn/SKILL.md`, which teaches coding agents when to call Forewarn. Install it with:

```bash
forewarn skill install --agent claude
# or: codex, copilot, devin
```

## Development and verification

```bash
pytest -q
python -m compileall -q src scripts
forewarn demo
python scripts/build_self_store.py
```

`tests/` covers lesson parsing, file mention resolution, graph ingestion, indirect evidence and its weighting, deterministic incident IDs, confirmed guards, re-ingest behavior, the MCP server, the demo's reproducibility, audit output, and the three Relate cases against the committed store. `tests/test_dogfood.py` is also what this repository's own lessons point at. Continuous integration runs the same steps on Ubuntu and macOS with Python 3.10 and 3.13.

## Current boundaries

Forewarn deliberately ingests only explicit lessons written in `AGENTS.md`, `CLAUDE.md`, or files passed with `--lessons-from`. It does not execute commands found in those files, infer lessons from free-form prose, or treat fix commits as lessons; fix commits are evidence in the graph. Semantic extraction, cross-repository memory, and multi-machine sync are future work.

## Hackathon context

Built for the **Relate by Neo4j Hackathon 2026**, whose theme is **Context, Connected**. Forewarn uses connected context to make coding agents safer: instead of guessing which warning applies, they can follow relationships among lessons, files, tests, incidents, and fixes.
