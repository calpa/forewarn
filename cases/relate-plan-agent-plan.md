# Python skill lesson reaches `agent_plan.rs`

Target file: `relate/relate-model/src/agent_plan.rs` in `relatedb/relate` at `e68503b8517a8210e3489eaad72ad7592a66df8e`.

## Command

```bash
.venv/bin/forewarn before --repo /tmp/fw-devin-2/relate --store store/relate.rl --files relate/relate-model/src/agent_plan.rs --baseline
```

## Output

```text
Baseline text search: 0 lesson(s)
Connected lessons: 1
  L-9ba30b612e. The Python wheel bundles a library skill (surfaces/relate-python/python/relate/. [fix_commit] (strength=0.65 confidence=candidate source=AGENTS.md:86-89)
     matched files: relate/relate-model/src/agent_plan.rs
     fix evidence: Lesson -MENTIONS-> surfaces/relate-python/python/relate/.agents/skills/relate/SKILL.md <-TOUCHED- 4aeb10a27 (fix(model): the relate.plan/v1 document carries the vector-scan, ExpandInto and HashJoin counters (#1114)) -TOUCHED-> relate/relate-model/src/agent_plan.rs
       (1 fix commit(s) through a file that 2 of the fix commits in the window touch; specificity 0.746)
     co-change evidence: Lesson -MENTIONS-> surfaces/relate-python/python/relate/.agents/skills/relate/SKILL.md -CO_CHANGED(count=2, share=0.022)- relate/relate-model/src/agent_plan.rs
     guards:
       - test_an_operator_that_ran_no_vector_scan_carries_no_group (confirmed, None, exists): relatedb/relate:surfaces/relate-python/python/tests/test_plan.py::test_an_operator_that_ran_no_vector_scan_carries_no_group
       - test_profile_names_the_path_that_served_a_vector_search (confirmed, None, exists): relatedb/relate:surfaces/relate-python/python/tests/test_plan.py::test_profile_names_the_path_that_served_a_vector_search
```

## Why it matters

The lesson at `AGENTS.md:86-89` says that a Python API change must update the library skill bundled in the Python wheel in the same change. `agent_plan.rs` is not Python code, but it serializes the public `relate.plan/v1` document that the Python surface returns as `summary.plan`: at the pinned commit, `relate/relate-model/src/agent_plan.rs:291` inserts the operator counters and `relate/relate-model/src/agent_plan.rs:372-409` defines the `vector_scan`, `expand_into`, and `hash_join` groups exposed to clients. I checked fix commit `4aeb10a27b7d17e85d4e96eb360f0a08f0b41b8d`; it changed this file and `plan_metrics_wire.rs`, updated `surfaces/relate-python/python/relate/.agents/skills/relate/SKILL.md`, and changed `surfaces/relate-python/python/tests/test_plan.py` in the same commit. That is direct evidence that a model-file change altered a client-visible document and required the bundled Python skill documentation to move with it.

## Guarding test

Confirmed guard: `surfaces/relate-python/python/tests/test_plan.py::test_profile_names_the_path_that_served_a_vector_search`.

The same fix commit added this Python test. At the pinned commit, `surfaces/relate-python/python/tests/test_plan.py:95-117` asserts that the plan document carries the `vector_scan` serving-path counters seen by a Python client, and `surfaces/relate-python/python/tests/test_plan.py:84-92` extracts that group from the returned document. A second confirmed guard, `test_an_operator_that_ran_no_vector_scan_carries_no_group`, covers the presence-only absence rule.

## Text baseline

```text
Baseline text search: 0 lesson(s)
```
