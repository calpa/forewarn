# Replay on Relate at 2026-11-20

Subject repository: `relatedb/relate`, checked out at `e68503b8517a8210e3489eaad72ad7592a66df8e`. The replay anchor was `c96bdee8f051158c5d71c2524f63ef15bffc3d79` (`2026-11-20`, `fix(cli): scope the post-upgrade skill refresh to installed agents (REL8-1875, ADR-0632) (#578)`). I chose 2026-11-20 because the `UNWIND` streaming lesson had entered `AGENTS.md` by then, while hundreds of later commits remained available to replay; trial runs at 2026-11-15 and 2026-11-25 gave the same broad picture.

## Command

```bash
.venv/bin/forewarn replay --repo /tmp/fw-devin-3/relate --until 2026-11-20 --limit 100
```

## Output

```text
Replay anchor c96bdee8f (2026-11-20): 100 later fix commits; graph-only relevant 0, both relevant 8, graph false alarms 12, unwarned 77.
Examples:
  ae864412f fix(cypher): EXPLAIN/PROFILE name a POINT-index seek and price it at its window (REL8-3080, ADR-0838) (#1511) — docs/api/bolt/spec.md — positional commands (indirect)
  56acd9561 fix(cli): the run discovery error names verbs, never availability (REL8-1215, ADR-0840) (#1498) — docs/api/cli/spec.md — positional commands (direct)
  681cf1a71 fix(splitter): strip a single leading UTF-8 byte-order mark from script input (REL8-3054) (#1457) — docs/api/cli/spec.md — positional commands (direct)
  1245868ab fix(planner): classify a CALL subquery by its body so a read-only one reports r (ADR-0820) (#1434) — docs/api/bolt/spec.md — positional commands (indirect)
  4df2d6d60 fix(cypher): LOAD CSV fails on a quoted field left open at the end of the file (#1363) — docs/api/cli/spec.md — positional commands (direct)
  f634d3236 fix(cli): lifecycle riders refuse or redirect instead of silently dropping (REL8-2959) — docs/api/cli/spec.md — positional commands (direct)
  f89a41593 fix(executor): the vector companion reranks every row its bound admits (ADR-0784) (#1318) — docs/api/cli/spec.md — positional commands (direct)
  30c83087a fix(python): years outside 1..=9999 cross as ISO strings (REL8-2858) (#1291) — docs/api/python/description.md — The Python wheel bundles a library skill (surfaces/relate-python/python/relate/. (indirect)
  6ee684ab6 fix(markdown): a learned label key is an implicit uniqueness constraint (ADR-0841) (#1504) — relate/relate-storage/src/codec/markdown.rs — A user-facing change lands its changelog fragment in the same PR — a new .change (indirect)
  c98340031 fix(ontology): the capability row follows the reference entry's final name (ADR-0741) (#1458) — docs/reference/ontology-procedures.md — The Python wheel bundles a library skill (surfaces/relate-python/python/relate/. (indirect)
```

## What the four numbers mean

- `graph-only relevant 0`: none of the 100 replayed fixes had a mechanically relevant graph warning that the text baseline did not also mark relevant.
- `both relevant 8`: eight fixes had at least one overlapping lesson from both the graph and the text baseline.
- `graph false alarms 12`: twelve fixes had a graph warning, but no returned lesson had a `MENTIONS` edge to a file the fix touched.
- `unwarned 77`: seventy-seven fixes had no warning from either the graph or the baseline.

The four requested numbers are not a complete partition: they sum to 97 here. The remaining three commits had no graph warning and a baseline warning that was not relevant under the file-overlap rule. The run's JSON also counted 20 graph-warned fixes, 8 graph-relevant fixes, 17 baseline-warned fixes, and 8 baseline-relevant fixes.

## Checked example rows

### `f634d3236` — a real positive

The row connects the `positional commands` lesson directly through `docs/api/cli/spec.md`. Reading `f634d32364cf101bf2caab0571e5b52af332eaea` shows that this is not just file overlap: the fix explicitly changes pre-verb rider handling. Its `docs/api/cli/spec.md` hunk says a pre-verb store flag is redirected to the post-verb spelling, a pre-verb access flag or query is refused, and the same rule is documented for lifecycle verbs. That is the command-versus-flag shape the lesson at anchor lines 93-109 describes. Both the graph and the baseline were mechanically relevant here, and manual inspection agrees.

### `f89a41593` — a mechanically relevant warning that is not really about the fix

The same `positional commands` lesson is direct because this commit touched `docs/api/cli/spec.md`. Reading `f89a4159380008fa877d5621b85b2f0bdf09bba1` shows a vector-execution fix: the code rewrites the companion reranker so every row whose upper bound reaches the window is rescored, while the CLI-spec hunk documents that vector-search behavior and its `PROFILE` counters. It does not change positional commands, lifecycle verbs, or flag placement. File-overlap relevance therefore counts this as relevant, but the lesson is not materially about the bug being fixed. This inflates the `both relevant 8` number.

### `6ee684ab6` — a false alarm by the rule, but a useful process reminder

This row is counted in `graph false alarms` because the changelog lesson does not mention a path the fix touched. Reading `6ee684ab6428663716db21c3c3b01ada1248c9ff` shows that the markdown fix did add `.changes/1504-markdown-key-implicit-uniqueness.md`, exactly the kind of fragment the lesson requires for a user-facing change. The mechanical rule misses that relationship because the lesson mentions `.changes/README.md` and the pattern `.changes/<PR-number>-<slug>.md`, not the new fragment's literal path. So the false-alarm count is also not a human judgement.

## Limits

- This is one repository and only the newest 100 fix commits after the anchor, not the whole later history.
- Relevance is file overlap, not semantic judgement: the two checked positional-command rows receive the same `relevant=True` label even though one is about flag placement and the other is about vector-index execution.
- The first number is structurally hard to win: if relevance comes from a literal path mention, the baseline's path-or-basename text search often sees the same string. Indirect graph value can still appear in warnings, but the current relevance definition rarely credits it as graph-only.
- The replay graph is built only from information available at the anchor. That is the point of the test, but it also means lessons or tests introduced after the anchor cannot help; for example the multi-`MATCH` `UNWIND` fix `cb76a0368` was not graph-warned in this run.
- `direct` and `indirect` in an example row describe the evidence for the displayed file/lesson pair. A commit can also touch another file that gives the same lesson direct evidence.
