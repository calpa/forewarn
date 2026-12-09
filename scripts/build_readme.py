"""Rewrite README.md from a template and from real runs. Run from the repository root.

    python scripts/build_readme.py [--replay-repo PATH]

Every command and number inside an output block comes from a run: the three questions about Relate from
`store/relate.rl`, Forewarn on itself from `store/forewarn-self.rl`, the guards from
`scripts/check_self_guards.py`, and the demo from a fresh run. The replay block needs a clone of Relate's
repository (`--replay-repo`); without one, the block already in README.md is kept.
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str) -> str:
    environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "-m", "forewarn", *args], cwd=ROOT, capture_output=True, text=True, env=environment)
    if done.returncode:
        raise SystemExit(f"forewarn {' '.join(args)} failed: {done.stderr[-400:]}")
    return done.stdout.rstrip("\n")


def first_lesson_block(text: str) -> str:
    """The header line and the first lesson of a `before` report, without the closing note."""
    lines = text.splitlines()
    end = next(index for index in range(2, len(lines)) if lines[index].startswith("  L-"))
    return "\n".join(lines[:end])


def replay_summary(clone: str | None) -> list[str]:
    """The first lines of the replay at the 2026-11-20 anchor, from a clone of Relate; without one, what README already holds."""
    anchor = re.compile(r"(On Relate, anchored at `2026-11-20`:\n\n```text\n)(.*?)(\n```)", re.S)
    if clone:
        return run("replay", "--repo", clone, "--until", "2026-11-20", "--limit", "100").splitlines()[:4]
    held = anchor.search((ROOT / "README.md").read_text(encoding="utf-8"))
    if not held:
        raise SystemExit("README.md has no replay block to keep; pass --replay-repo with a clone of relatedb/relate")
    return held.group(2).splitlines()


def self_guards() -> dict[str, int]:
    """Every confirmed guard of the self store, run the way `forewarn check` runs it."""
    done = subprocess.run([sys.executable, "scripts/check_self_guards.py"], cwd=ROOT, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"a confirmed guard of the self store fails; fix it before rebuilding the README:\n{done.stdout[-600:]}")
    last = done.stdout.rstrip("\n").splitlines()[-1]
    found = re.search(r"lessons with a confirmed guard: (\d+); with a failing guard: (\d+)", last)
    return {"lessons": int(found.group(1)), "tests": sum(1 for line in done.stdout.splitlines() if "— passed" in line)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--replay-repo", help="a clone of relatedb/relate, for the replay block")
    args = parser.parse_args()
    target = "relate/relate-executor/src/exec/match_chain.rs"
    ablated = run("before", "--store", "store/relate.rl", "--files", target, "--ablate", "fix_commit,co_changed")
    negative = run("before", "--store", "store/relate.rl", "--files", "relate/relate-storage/src/codec/markdown.rs", "--baseline")
    itself = first_lesson_block(run("before", "--repo", ".", "--store", "store/forewarn-self.rl", "--files", "src/forewarn/query.py"))
    audit = run("audit", "--repo", ".", "--store", "store/forewarn-self.rl")
    replay_doc = (ROOT / "cases" / "replay-relate.md").read_text(encoding="utf-8")
    table = "\n".join(line for line in replay_doc.splitlines() if line.startswith("| `2026-"))
    unguarded = [line for line in audit.splitlines() if line.startswith("  - [L-")]
    audited = re.search(r"Lessons audited: (\d+)", audit).group(1)
    guards = self_guards()
    summary = replay_summary(args.replay_repo)
    demo = run("demo", "--store", "/tmp/forewarn-readme-demo.rl")
    Path("/tmp/forewarn-readme-demo.rl").unlink(missing_ok=True)
    demo_steps = "\n".join(line for line in demo.splitlines() if re.match(r"\d\. ", line))
    check_failed = next(line for line in demo.splitlines() if "test_invoice_total_cents — failed" in line).strip()
    check_passed = next(line for line in demo.splitlines() if "2 of 2 guarding" in line).strip()

    readme = f"""# Forewarn

[![ci](https://github.com/calpa/forewarn/actions/workflows/ci.yml/badge.svg)](https://github.com/calpa/forewarn/actions/workflows/ci.yml)

**Before your agent edits, recover the lessons and regression tests connected to its changes.**

改檔之前，沿著關係找回適用的教訓，以及驗證它的測試。

## Try it in two minutes

From a clone of this repository, with Python 3.10 or newer and git:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
forewarn demo
```

`forewarn demo` builds a small example repository and runs the whole loop on it: ingest, ask before an edit, record an incident, confirm a guard, **run the guard with the bug put back**, audit. The last part matters. With the old rounding put back the guard fails, and with the fix in place it passes:

```text
{check_failed}
{check_passed}
```

No clone is needed for the next three questions. They are answered by a store committed in this repository, built from Relate's own code (see below):

```bash
# 1. A lesson reaches a file it never mentions, through a fix commit that changed both.
forewarn before --store store/relate.rl --files {target} --baseline

# 2. The same question with the two indirect relationships switched off.
forewarn before --store store/relate.rl --files {target} --ablate fix_commit,co_changed

# 3. An unrelated file: Forewarn stays silent.
forewarn before --store store/relate.rl --files relate/relate-storage/src/codec/markdown.rs --baseline
```

Question 1 prints one lesson with the path that produced it; question 2 prints `{ablated}`; question 3 prints `{negative.splitlines()[-1]}`. [docs/judge-path.md](docs/judge-path.md) lists the three screens worth looking at first, and [docs/transcripts/](docs/transcripts) holds the full output of each command.

With [uv](https://docs.astral.sh/uv/) installed, the demo alone also runs without a clone. The first run downloads and builds the package and its pinned `relate-db` wheel:

```bash
uvx --from git+https://github.com/calpa/forewarn@main forewarn demo
```

## Use case

Teams write down what went wrong: "do not round this twice", "update the skill when the API changes", "this needs a regression test". The lesson that matters for the files an agent is about to edit often does not name those files. It names another file, and the two change together.

Forewarn turns those explicit lessons into a small persistent graph and answers one question before an edit:

> I am about to change these files. Which lessons are connected to them, along which path, and which test guards each lesson?

What connects to what:

- `Lesson -MENTIONS-> File`: the lesson names the file.
- `Commit -TOUCHED-> File`: a fix commit changed the file.
- `File -CO_CHANGED-> File`: the two files changed together, with a count.
- `Test -GUARDS-> Lesson`: a test recorded as a candidate or a confirmed guard of the lesson.
- `Incident -HIT-> Lesson` and `Incident -TOUCHED-> File`: something went wrong, and it was recorded against a lesson and the files involved.

Every answer carries the path that produced it, so a reader can check the reasoning instead of trusting a score.

## How it uses Relate

- **Mode:** single file. Each repository has one store, such as `forewarn.rl`; the demo and the two real examples are committed under `store/`.
- **Why this mode:** the graph travels with the repository, can be committed and inspected, and needs no server. A command opens the store, runs its traversal in Cypher inside the `relate-db` engine, and closes it.
- **What the graph models:** files (also those deleted since the last ingest), tests, explicit lessons, fix commits, co-change edges, guard relationships, and recorded incidents.

The traversals are Cypher: a lesson that mentions the file; a lesson that mentions a file a fix commit touched together with the file; a lesson that mentions a file that repeatedly changed with the file; the tests guarding each lesson. Python then ranks the small candidate set:

- A lesson that names the file has evidence **1.0**.
- Through a fix commit: **0.6**, more when several fixes connect the two, discounted by how specific the connecting file is (a normalised inverse document frequency over the repository's fix commits, squared). A file that most fixes touch says nothing about any one of them.
- Through co-change history: at most **0.3**, scaled by the pair's share of the connecting file's co-change.
- Below **0.2** a connection is not shown unless the lesson names the file. The output says how many were left out.

A guard's status never adds to the score: whether a test exists says nothing about whether the lesson applies to this file.

**What a guard is.** A candidate guard is a test a lesson names. A confirmed guard is a person's or an agent's assertion that the test checks the lesson, recorded with `forewarn guard`; `forewarn check` then runs a lesson's guarding tests and reports which fail. A `test_*` function that takes no arguments is called directly; one that needs a fixture runs through pytest when pytest is installed, and is reported as not run otherwise. Forewarn does not read Rust `#[test]` functions, and linking a test is not proof that it enforces the lesson: [`cases/relate-plan-agent-plan.md`](cases/relate-plan-agent-plan.md) says why two real tests were *not* confirmed.

## Use it on your own repository

```bash
forewarn ingest --repo /path/to/repo
forewarn before --repo /path/to/repo --files src/example.py --baseline
```

`ingest` reads the files (tracked or new), the test files, the lessons in `AGENTS.md` and `CLAUDE.md`, and the recent history. `--lessons-from 'docs/agent-notes/**/*.md'` adds lesson documents, `--history 500` sets how many commits are read, `--no-history` skips them.

After something went wrong, record it against a lesson and the files involved. `--lesson new` records a new lesson and connects it to those files, so the next `before` finds it:

```bash
forewarn record --repo /path/to/repo --lesson <lesson-id> \\
  --summary "invoice total drifted by one cent" --files api.py tests/test_invoice.py
```

Name the test that guards a lesson, run it, and audit what is missing:

```bash
forewarn guard --repo /path/to/repo --lesson <lesson-id> --test tests/test_invoice.py --by your-name
forewarn check --repo /path/to/repo --lesson <lesson-id>
forewarn audit --repo /path/to/repo
```

`audit` lists lessons that name a file that no longer exists, confirmed guards whose test is gone, and lessons without a confirmed guard.

`--baseline` adds what a text search for the file names alone finds. `--ablate fix_commit,co_changed` switches indirect evidence off, which is how the graphs below show what each relationship adds.

## Forewarn on itself

Each pitfall in this repository's own `AGENTS.md` ends with the test that guards it. `python scripts/build_self_store.py` indexes the repository into `store/forewarn-self.rl` and confirms those guards: {audited} lessons, {guards["lessons"]} with a confirmed guard. All of them pass under `forewarn check` ({guards["tests"]} tests; `scripts/check_self_guards.py` runs them, and so does continuous integration). Asking about the module that ranks the evidence:

```bash
forewarn before --repo . --store store/forewarn-self.rl --files src/forewarn/query.py
```

```text
{itself}
```

`forewarn audit --repo . --store store/forewarn-self.rl` reports the {int(audited) - guards["lessons"]} lessons without a confirmed guard, process notes rather than code:

```text
{unguarded[0]}
{unguarded[1]}
```

Most of these lessons were learned while building Forewarn, and each fix came with its test: a demo that reused its store showed an earlier run's guards; a lesson that named a test file listed every test in that file as its guard; a `path::name` reference overwrote the real test node; a bonus for confirmed guards lifted six irrelevant lessons over the noise floor.

## A real repository: Relate itself

`store/relate.rl` was built from `relatedb/relate` at `e68503b8517a8210e3489eaad72ad7592a66df8e`: 5,390 files, 85 lessons from its `AGENTS.md`, 2,545 test nodes, 163 fix commits and 7,654 co-change edges, in 8.2 MiB.

Three hand-checked cases show a lesson reaching a file that a text search cannot connect it to, and one case shows Forewarn staying silent:

| Asked about | Found | Text search alone | Write-up |
|---|---|---|---|
| `relate/relate-executor/src/exec/match_chain.rs` | the `UNWIND` streaming lesson, through fix `cb76a0368` | 0 | [case](cases/relate-unwind-match-chain.md) |
| `relate/relate-model/src/agent_plan.rs` | the bundled-skill lesson, through fix `4aeb10a2` | 0 | [case](cases/relate-plan-agent-plan.md) |
| `relate/relate-model/src/plan_metrics_wire.rs` | the same lesson, through the same fix | 0 | [case](cases/relate-plan-metrics-wire.md) |
| `relate/relate-storage/src/codec/markdown.rs` | nothing: the only path runs through a file 14 of the 163 fixes touch | 0 | [negative case](cases/relate-negative-cli-hub.md) |

Each write-up gives the command, its exact output, and what was checked by reading the commit. The three positives are two distinct lesson-and-fix chains, since two files share one fix; they are retrieval examples, not evidence that a regression was prevented. For `match_chain.rs` the write-up also shows the graph as it stood twelve days before that fix, at the `2026-11-25` anchor, already returning the same lesson for the same file through an earlier fix.

The committed store can be rebuilt: `store/relate-guards.json` holds the one confirmed guard and the reading behind it, and `python scripts/build_relate_store.py /path/to/a/clone` ingests the pinned commit and applies it. Ids derive from the text of each lesson and from the repository's `owner/name`, read from its `origin` remote, so rebuild from a git clone; a rebuilt store then differs only in timestamps (`ingested_at` and each guard's `verified_at`). `exists` on a test or file means it was present when the store was built, not that it is there now.

## Does it warn before the fix?

`forewarn replay` rebuilds the graph as it was at an earlier commit and asks it about the files of each later fix, one file at a time. On Relate, anchored at `2026-11-20`:

```text
{chr(10).join(summary)}
```

An indirect warning counts as useful when the lesson names another file the same fix changed (a path template such as `.changes/<PR-number>-<slug>.md` counts as naming every file it matches), so the fix itself confirms the connection. The anchor moves the answer:

| Anchor | Changes warned | Indirect warnings | Useful | False alarms | No warning | New since the anchor |
|---|---:|---:|---:|---:|---:|---:|
{table}

What this shows is precision on a small sample: 8 of 10 indirect warnings were on point at one anchor, 8 of 29 at another. What it does not show is recall (about 2% of the file changes whose file existed at the anchor got a warning) or prevention (nothing records whether an agent would have acted). The two false alarms at `2026-11-20` were read by hand and are described in [`cases/replay-relate.md`](cases/replay-relate.md), with an earlier, wrong way of measuring that could only ever report zero.

## Where the data lives

```text
store/forewarn-demo.rl     the example repository, with one incident and one confirmed guard
store/forewarn-self.rl     Forewarn's own repository
store/relate.rl            Relate's own repository at the pinned commit
store/relate-guards.json   the confirmed guard of store/relate.rl, with the reading behind it
```

`forewarn demo` builds its store in a temporary directory and starts from a fresh one on every run, so it always shows the same thing and leaves the clone unchanged. `store/forewarn-demo.rl` is that store, committed so that it can be inspected without running the demo (`forewarn demo --store store/forewarn-demo.rl` writes it again). For a repository you index yourself the default store is `<repo>/forewarn.rl`.

Inspect a store with the same pinned engine Forewarn uses:

```bash
python - <<'PY'
import relate
conn = relate.connect('store/forewarn-demo.rl', read_only=True)
for row in conn.execute('MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n'):
    print(row['label'], row['n'])
conn.close()
PY
```

The query the whole project comes down to: a test, the lesson it guards, the file the lesson names, the fix that changed that file together with another one, and that other file.

```cypher
MATCH (t:Test)-[g:GUARDS {{status: 'confirmed'}}]->(l:Lesson)-[:MENTIONS]->(named:File)
      <-[:TOUCHED]-(c:Commit {{is_fix: true}})-[:TOUCHED]->(f:File)
RETURN t.name AS test, l.title AS lesson, named.path AS lesson_names,
       c.subject AS fix_commit, f.path AS also_changed
LIMIT 5
```

## MCP and agent integration

A stdio MCP server exposes the same graph to coding agents:

```bash
forewarn mcp --store store/forewarn-demo.rl
```

- `forewarn_before`: the lessons connected to files about to change, with their paths.
- `forewarn_lesson`: one lesson in full.
- `forewarn_record`: record an incident against a lesson and files.
- `forewarn_audit`: stale paths, missing guards.

`skills/forewarn/SKILL.md` tells an agent when to ask and what to record afterwards. `forewarn skill install --agent claude` installs it (also `codex`, `copilot`, `devin`, `cursor` and others; `--dest` picks the directory).

## Development and verification

```bash
pytest -q
python -m compileall -q src scripts
forewarn demo
python scripts/build_self_store.py
python scripts/check_self_guards.py
```

`python scripts/build_readme.py` rewrites this file's output blocks from real runs; run it after changing what a command prints. {len(list((ROOT / 'tests').glob('test_*.py')))} test files cover lesson parsing, file mention resolution, Git reading, graph ingestion, indirect evidence and its ranking, deterministic incident IDs, confirmed guards and `check`, re-ingest behavior, the MCP server, the demo's reproducibility, audit output, the replay back-test, and the three Relate cases against the committed store. `tests/test_dogfood.py`, `tests/test_ranking.py`, `tests/test_commands.py` and `tests/test_gitutil.py` are also what this repository's own lessons point at. Continuous integration runs pytest, the demo, a fresh self-ingest, a query against the committed self store, and every confirmed guard of the self store under `forewarn check`, on Ubuntu and macOS with Python 3.10 and 3.13.

## Current boundaries

- Lessons come only from what a team wrote down: `AGENTS.md`, `CLAUDE.md`, or files passed with `--lessons-from`. Forewarn does not infer lessons from prose, and a fix commit is evidence, never a lesson.
- It knows files, not symbols: a lesson is connected to a file by its path or name, and to a test function by `path::name`. It does not read call graphs or Rust `#[test]` functions.
- A lesson is identified by its text. Reword it and it is still the same lesson as long as its title is unchanged: its guards and incidents carry over. Give it a new title, or remove it, and they are gone; the audit then reports the new lesson as unguarded.
- A connection is not a judgement. Forewarn reports what is connected and how strongly; whether a lesson applies is for the reader.
- One repository, one store file, one writer at a time. Cross-repository memory and synchronising between machines are not built.

## Hackathon context

Forewarn is the entry for the **Relate by Neo4j Hackathon 2026** ("Context, Connected"), and the first working module of a larger idea called **KIZUNA**: a local-first knowledge graph for a team of agents and people, connecting opportunities, resources, tasks and dependencies, documents, runs and their outputs, bugs and fixes, and retrospectives. Forewarn is the part of that graph that is finished and tested: lessons, files, tests, incidents and fixes. The other modules are planned after the hackathon and are not in this repository.

How it was built, which tools were used for what, and which third-party components it depends on are stated in [NOTICE](NOTICE) and in the hackathon submission notes in [docs/devpost-submission.md](docs/devpost-submission.md).
"""
    (ROOT / "README.md").write_text(readme, encoding="utf-8")
    print(f"README.md: {len(readme.splitlines())} lines")
    print("demo steps:", demo_steps.replace("\n", " | "))


if __name__ == "__main__":
    main()
