# Python skill lesson reaches `plan_metrics_wire.rs`

Target file: `relate/relate-model/src/plan_metrics_wire.rs` in `relatedb/relate` at `e68503b8517a8210e3489eaad72ad7592a66df8e`.

## Command

```bash
.venv/bin/forewarn before --repo /tmp/fw-devin-2/relate --store store/relate.rl --files relate/relate-model/src/plan_metrics_wire.rs --baseline
```

## Output

```text
Baseline text search: 0 lesson(s)
Connected lessons: 1
  L-9ba30b612e. The Python wheel bundles a library skill (surfaces/relate-python/python/relate/. [fix_commit] (strength=0.65 confidence=candidate source=AGENTS.md:86-89)
     matched files: relate/relate-model/src/plan_metrics_wire.rs
     fix evidence: Lesson -MENTIONS-> surfaces/relate-python/python/relate/.agents/skills/relate/SKILL.md <-TOUCHED- 4aeb10a27 (fix(model): the relate.plan/v1 document carries the vector-scan, ExpandInto and HashJoin counters (#1114)) -TOUCHED-> relate/relate-model/src/plan_metrics_wire.rs
       (1 fix commit(s) through a file that 2 of the fix commits in the window touch; specificity 0.746)
     co-change evidence: Lesson -MENTIONS-> surfaces/relate-python/python/relate/.agents/skills/relate/SKILL.md -CO_CHANGED(count=2, share=0.022)- relate/relate-model/src/plan_metrics_wire.rs
     guards:
       - test_an_operator_that_ran_no_vector_scan_carries_no_group (confirmed, None, exists): relatedb/relate:surfaces/relate-python/python/tests/test_plan.py::test_an_operator_that_ran_no_vector_scan_carries_no_group
       - test_profile_names_the_path_that_served_a_vector_search (confirmed, None, exists): relatedb/relate:surfaces/relate-python/python/tests/test_plan.py::test_profile_names_the_path_that_served_a_vector_search
```

## Why it matters

The lesson at `AGENTS.md:86-89` requires the bundled Python library skill to be updated whenever the Python API changes. `plan_metrics_wire.rs` defines the wire representation behind the public `relate.plan/v1` document: at the pinned commit, `relate/relate-model/src/plan_metrics_wire.rs:183-191` carries the ExpandInto, HashJoin, and vector-scan groups, while `relate/relate-model/src/plan_metrics_wire.rs:212-224` defines the vector-scan presence rule. I checked fix commit `4aeb10a27b7d17e85d4e96eb360f0a08f0b41b8d`; it added these counter groups and their `ran()` gates here, changed the serializer in `agent_plan.rs`, updated the bundled Python skill, and added Python plan tests in one commit. Editing this wire structure can therefore change what Python users see even though no `.py` file is the primary implementation file.

## Guarding test

Confirmed guard: `surfaces/relate-python/python/tests/test_plan.py::test_an_operator_that_ran_no_vector_scan_carries_no_group`.

The same fix commit added that test. At the pinned commit, `surfaces/relate-python/python/tests/test_plan.py:120-126` verifies the presence-only contract: operators that ran no vector scan do not carry a `vector_scan` key. The related confirmed guard at `surfaces/relate-python/python/tests/test_plan.py:95-117` verifies the positive path, where the counters do reach the Python plan document.

## Text baseline

```text
Baseline text search: 0 lesson(s)
```
