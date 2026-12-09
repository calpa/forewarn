# Python skill lesson reaches `plan_metrics_wire.rs`

Target file: `relate/relate-model/src/plan_metrics_wire.rs` in `relatedb/relate` at `e68503b8517a8210e3489eaad72ad7592a66df8e`.

## Command

```bash
forewarn before --store store/relate.rl --files relate/relate-model/src/plan_metrics_wire.rs --baseline
```

No clone of Relate is needed for this one: the committed store answers on its own.

## Output

```text
Text search alone: 0 lesson(s)
Connected lessons: 1 of 2 (1 more below the evidence floor of 0.2 not shown)
  L-9ba30b612e. The Python wheel bundles a library skill
     evidence: fix_commit, 0.45 · candidate · AGENTS.md:86-89
     lesson:   The Python wheel bundles a library skill
     lesson:   (`surfaces/relate-python/python/relate/.agents/skills/relate/SKILL.md`, library-skills.io / Agent Skills
     lesson:   format); Python API change → update it same change. Same rule for any other surface bundling a library skill
     path:     relate/relate-model/src/plan_metrics_wire.rs <-TOUCHED- 4aeb10a27 (fix(model): the relate.plan/v1 document carries
               the vector-scan, ExpandInto and HashJoin counters (#1114)) -TOUCHED->
               surfaces/relate-python/python/relate/.agents/skills/relate/SKILL.md <-MENTIONS- lesson
               1 fix commit(s) through a file that 2 of the fix commits in the window touch (specificity 0.746)
     also:     1 more evidence row(s), strongest first in the JSON output
     guards:   none recorded
Guard status is an assertion by a person or an agent; `forewarn check` runs a lesson's guarding tests.
```

## Why it matters

The lesson at `AGENTS.md:86-89` requires the bundled Python library skill to be updated whenever the Python API changes. `plan_metrics_wire.rs` defines the wire representation behind the public `relate.plan/v1` document: at the pinned commit, `relate/relate-model/src/plan_metrics_wire.rs:183-191` carries the ExpandInto, HashJoin, and vector-scan groups, while `relate/relate-model/src/plan_metrics_wire.rs:212-224` defines the vector-scan presence rule. I checked fix commit `4aeb10a27b7d17e85d4e96eb360f0a08f0b41b8d`; it added these counter groups and their `ran()` gates here, changed the serializer in `agent_plan.rs`, updated the bundled Python skill, and added Python plan tests in one commit. Editing this wire structure can therefore change what Python users see even though no `.py` file is the primary implementation file.

## No guarding test

None is recorded, and none of Relate's tests enforces this lesson: it is about keeping a document in step with an API. The same fix commit added two tests of the behaviour it changed, ``surfaces/relate-python/python/tests/test_plan.py::test_an_operator_that_ran_no_vector_scan_carries_no_group` (lines 120-126)` and ``surfaces/relate-python/python/tests/test_plan.py::test_profile_names_the_path_that_served_a_vector_search` (lines 95-117)`. They check the counters in the plan document, not the bundled skill file, so confirming them as guards of this lesson would claim more than Forewarn knows. They stay out of `store/relate-guards.json`.

A second lesson is connected to this file only through a file that most fix commits touch; it stays below the evidence floor of 0.2, and the output says so.

## Text search alone

```text
Text search alone: 0 lesson(s)
```
