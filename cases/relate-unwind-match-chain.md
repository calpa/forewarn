# `UNWIND` streaming reaches `match_chain.rs`

Target file: `relate/relate-executor/src/exec/match_chain.rs` in `relatedb/relate` at `e68503b8517a8210e3489eaad72ad7592a66df8e`.

## Command

```bash
forewarn before --store store/relate.rl --files relate/relate-executor/src/exec/match_chain.rs --baseline
```

No clone of Relate is needed for this one: the committed store answers on its own.

## Output

```text
Text search alone: 0 lesson(s)
Connected lessons: 1 of 1
  L-f5a86f6c51. `UNWIND` never materializes into a consumer that can fold.
     evidence: fix_commit, 0.60 · candidate · AGENTS.md:334-345
     lesson:   **`UNWIND` never materializes into a consumer that can fold.** The dispatcher parks the generator for every
     lesson:   `WITH`/`RETURN` follower (`projection_follows`, the one predicate `UNWIND`, `LOAD CSV` and `CALL { … }` park
     lesson:   by) and the projection decides fold against collect from its own once-resolved bounds
     path:     relate/relate-executor/src/exec/match_chain.rs <-TOUCHED- cb76a0368 (fix(executor): per-clause ClassSlots and direct
               TopKWindow streaming on multi-MATCH chains (#1365)) -TOUCHED->
               relate/relate/tests/integration/order_by_top_k_bounds.rs <-MENTIONS- lesson
               1 fix commit(s) through a file that 1 of the fix commits in the window touch (specificity 1.0)
     also:     1 more evidence row(s), strongest first in the JSON output
     guards:   confirmed: order_by_top_k_bounds.rs (exists)
Guard status is an assertion by a person or an agent; `forewarn check` runs a lesson's guarding tests.
```

## Why it matters

The lesson at `AGENTS.md:334-345` says that a generated `UNWIND` feed must stream into any consumer that can fold, and explicitly names the regression test that fails when the input is held. `match_chain.rs` is the executor pipeline for exactly that shape: at the pinned commit, `relate/relate-executor/src/exec/match_chain.rs:445-450` describes pushing raw matched rows straight into the bounded sink with no per-batch `Vec<Row>` accumulation, and `relate/relate-executor/src/exec/match_chain.rs:436-442` opens the following clause's fold. I checked fix commit `cb76a0368b4352669534d3ef2547ca455169fe16`; it rewrote this file's `ClassSlots`/chain handling and changed `relate/relate/tests/integration/order_by_top_k_bounds.rs` in the same commit. The hunk in `match_chain.rs` changed the terminal consumer so a last `MATCH` stage can stream into `TopKWindow` instead of materializing an intermediate batch, which is the behaviour the lesson warns about.

## The warning existed before the fix

The path above runs through `cb76a0368`, the fix the lesson is about, which reads as hindsight. It is not the only path. The graph as it stood at `2026-11-25`, twelve days before that fix, already returned this lesson for this file, through an earlier fix that changed the same test file together with `match_chain.rs`:

```bash
forewarn replay --repo /path/to/relate --until 2026-11-25 --store /tmp/relate-at-2026-11-25.rl
forewarn before --store /tmp/relate-at-2026-11-25.rl --files relate/relate-executor/src/exec/match_chain.rs
```

```text
Connected lessons: 1 of 1
  L-e86595374d. `UNWIND` never materializes into a consumer that can fold.
     evidence: fix_commit, 0.60 · candidate · AGENTS.md:306-317
     lesson:   **`UNWIND` never materializes into a consumer that can fold.** The dispatcher parks the generator for every
     lesson:   `WITH`/`RETURN` follower (`projection_follows`, the one predicate `UNWIND`, `LOAD CSV` and `CALL { … }` park
     lesson:   by) and the projection decides fold against collect from its own once-resolved bounds
     path:     relate/relate-executor/src/exec/match_chain.rs <-TOUCHED- b15bfc949 (fix(executor): MATCH-fed ORDER BY-LIMIT and
               DISTINCT fold into their bounded forms (REL8-2032) (#732)) -TOUCHED-> relate/relate/tests/order_by_top_k_bounds.rs
               <-MENTIONS- lesson
               1 fix commit(s) through a file that 1 of the fix commits in the window touch (specificity 1.0)
     also:     1 more evidence row(s), strongest first in the JSON output
     guards:   candidate: order_by_top_k_bounds.rs
Guard status is an assertion by a person or an agent; `forewarn check` runs a lesson's guarding tests.
```

Whether `cb76a0368` was prompted by a warning is not recorded. What this shows is narrower: before that change, the lesson was already connected to the file about to change.

## Guarding test

Confirmed guard: `relate/relate/tests/integration/order_by_top_k_bounds.rs`, the whole file.

The pinned file explains the invariant at `relate/relate/tests/integration/order_by_top_k_bounds.rs:46-53` in `an_unwind_feed_streams_into_the_window_whatever_the_input_count`: an `UNWIND` feed is folded as it arrives, which is what the lesson requires. The same fix commit also added `multi_match_chains_stream_last_stage_directly_into_top_k_window` at lines 403-448. Rust `#[test]` functions are not separate nodes in Forewarn, so the guard is the file. The confirmation is that reading, written down in `store/relate-guards.json`; the lesson names the file, which is why Forewarn linked it. `forewarn check` does not run this test: it runs Python tests, not Rust ones.

## Without the two indirect relationships

```bash
forewarn before --store store/relate.rl --files relate/relate-executor/src/exec/match_chain.rs --ablate fix_commit,co_changed
```

```text
No lesson is connected to these files.
```

## Text search alone

```text
Text search alone: 0 lesson(s)
```
