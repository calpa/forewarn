# `UNWIND` streaming reaches `match_chain.rs`

Target file: `relate/relate-executor/src/exec/match_chain.rs` in `relatedb/relate` at `e68503b8517a8210e3489eaad72ad7592a66df8e`.

## Command

```bash
.venv/bin/forewarn before --repo /tmp/fw-devin-2/relate --store store/relate.rl --files relate/relate-executor/src/exec/match_chain.rs --baseline
```

## Output

```text
Baseline text search: 0 lesson(s)
Connected lessons: 1
  L-f5a86f6c51. `UNWIND` never materializes into a consumer that can fold. [fix_commit] (strength=0.80 confidence=candidate source=AGENTS.md:334-345)
     matched files: relate/relate-executor/src/exec/match_chain.rs
     fix evidence: Lesson -MENTIONS-> relate/relate/tests/integration/order_by_top_k_bounds.rs <-TOUCHED- cb76a0368 (fix(executor): per-clause ClassSlots and direct TopKWindow streaming on multi-MATCH chains (#1365)) -TOUCHED-> relate/relate-executor/src/exec/match_chain.rs
       (1 fix commit(s) through a file that 1 of the fix commits in the window touch; specificity 1.0)
     co-change evidence: Lesson -MENTIONS-> relate/relate/tests/integration/order_by_top_k_bounds.rs -CO_CHANGED(count=2, share=0.125)- relate/relate-executor/src/exec/match_chain.rs
     guards:
       - order_by_top_k_bounds.rs (confirmed, mentioned, exists): relatedb/relate:relate/relate/tests/integration/order_by_top_k_bounds.rs
```

## Why it matters

The lesson at `AGENTS.md:334-345` says that a generated `UNWIND` feed must stream into any consumer that can fold, and explicitly names the regression test that fails when the input is held. `match_chain.rs` is the executor pipeline for exactly that shape: at the pinned commit, `relate/relate-executor/src/exec/match_chain.rs:445-450` describes pushing raw matched rows straight into the bounded sink with no per-batch `Vec<Row>` accumulation, and `relate/relate-executor/src/exec/match_chain.rs:436-442` opens the following clause's fold. I checked fix commit `cb76a0368b4352669534d3ef2547ca455169fe16`; it rewrote this file's `ClassSlots`/chain handling and changed `relate/relate/tests/integration/order_by_top_k_bounds.rs` in the same commit. The hunk in `match_chain.rs` changed the terminal consumer so a last `MATCH` stage can stream into `TopKWindow` instead of materializing an intermediate batch, which is the behaviour the lesson warns about.

## Guarding test

Confirmed guard: `relate/relate/tests/integration/order_by_top_k_bounds.rs`.

The pinned file explains the invariant at `relate/relate/tests/integration/order_by_top_k_bounds.rs:46-53` in `an_unwind_feed_streams_into_the_window_whatever_the_input_count`. The same fix commit also added the multi-`MATCH` window regression tests, including `multi_match_chains_stream_last_stage_directly_into_top_k_window` at `relate/relate/tests/integration/order_by_top_k_bounds.rs:403-448`. Forewarn does not model individual Rust `#[test]` functions as separate `Test` nodes, so the confirmed guard uses the test file path rather than `path::name`; the case-verification note in the store says this.

## Text baseline

```text
Baseline text search: 0 lesson(s)
```
