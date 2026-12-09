# What to look at first

Written for a judge with two minutes, and for whoever records the demo video. Everything below runs from a clone of this repository after `pip install -e '.[dev]'`. Each block is the real output of the command above it; the full transcripts are in [transcripts/](transcripts).

## Screen 1: the loop on the example repository

```bash
forewarn demo --fixture-dir /tmp/forewarn-video
```

The example repository is left in `/tmp/forewarn-video/repo` for showing on screen: `legacy.py`, `api.py`, `tests/test_legacy.py`, `AGENTS.md`, three commits.

What to point at, in this order:

1. **`2. before editing api.py`**: the text search alone finds 0 lessons, because the lesson names `legacy.py` and the test, never `api.py`. The graph finds it through the fix commit that changed both files, and prints the path.
2. **`5. check`**: the old rounding is put back and the guarding test fails (`invoice_total_cents`); with the fix in place, 2 of 2 pass. This is the proof that the guard is real, not just a link.
3. **`6. audit`**: one lesson, one confirmed guard, nothing stale.

`tests/test_legacy.py` before the fix only had `test_format_invoice`, which passes on both versions of the code; the fix commit added `test_invoice_total_cents`, which returns 14 on the old rounding where the rule says 16.

## Screen 2: a real repository, with and without the graph

No clone of Relate is needed; the store is committed here.

```bash
forewarn before --store store/relate.rl --files relate/relate-executor/src/exec/match_chain.rs --baseline
forewarn before --store store/relate.rl --files relate/relate-executor/src/exec/match_chain.rs --ablate fix_commit,co_changed
forewarn before --store store/relate.rl --files relate/relate-storage/src/codec/markdown.rs --baseline
```

- The first prints one lesson with a confirmed guard and the path through fix `cb76a0368`; the text search alone finds 0.
- The second prints `No lesson is connected to these files.`: with the two indirect relationships switched off, the warning is gone. That difference is what the graph adds.
- The third also prints silence, for a file that is connected only through a file most fixes touch. A tool that never stays silent is not a warning system.

## Screen 3: the path itself

The whole project is one four-hop path: a test, the lesson it guards, the file the lesson names, the fix that changed that file together with another one, and that other file.

```bash
python - <<'PY'
import relate
conn = relate.connect('store/relate.rl', read_only=True)
query = """
MATCH (t:Test)-[g:GUARDS {status: 'confirmed'}]->(l:Lesson)-[:MENTIONS]->(named:File)
      <-[:TOUCHED]-(c:Commit {is_fix: true})-[:TOUCHED]->(f:File)
RETURN t.name AS test, l.title AS lesson, named.path AS lesson_names,
       c.subject AS fix_commit, f.path AS also_changed
LIMIT 5
"""
for row in conn.execute(query):
    print(row['test'], '|', row['lesson'][:40], '|', row['lesson_names'], '|', row['also_changed'])
conn.close()
PY
```

Five rows come back, and one of the `also_changed` files is `relate/relate-executor/src/exec/match_chain.rs`: the file from screen 2, reached without ever being named by the lesson. A drawn version of the same path is in the Remotion composition `Forewarn` in `calpa/motion-lab` (`miku/src/forewarn/`), scene "Why this lesson, for this file".

## Forewarn on itself (if there is time)

```bash
forewarn audit --repo . --store store/forewarn-self.rl
```

20 lessons from this repository's own `AGENTS.md`, 18 with a confirmed guard, 2 process notes without one; all 18 guards pass when `python scripts/check_self_guards.py` runs them (the numbers are those of the store committed with this document). Most of the lessons were learned while building Forewarn, and each names the test that keeps the lesson from coming back.

## Three sentences to say

1. Teams write lessons down, but the lesson that matters often names a different file from the one an agent is about to edit.
2. Forewarn puts lessons, files, tests, incidents and fixes into one Relate graph, so it can answer with the path: this lesson, through that fix, to your file, and here is the test that guards it.
3. It is honest about its limits: the README reports where the back-test warns, where it is wrong, and how rarely it warns at all.

## What not to claim

- That Forewarn prevented a regression. It surfaces connected lessons and can run a guarding test; nothing measures prevented bugs.
- That a confirmed guard is verified by Forewarn. Confirmation is a person's or an agent's assertion; `forewarn check` runs the guarding tests (Python tests, through pytest when they need fixtures), which shows whether a test fails, not whether it checks what the lesson says.
- That three cases are three separate proofs. The three positive cases on Relate are two lesson-and-fix chains.
- That the graph beats text search by the replay numbers. Replay shows precision on a small sample and about 2% recall; say both.
