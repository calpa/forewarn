# Replay: would it have warned before later fixes?

Subject repository: `relatedb/relate`, checked out at `e68503b8517a8210e3489eaad72ad7592a66df8e`. For each anchor below, the graph is rebuilt as it was at that commit, from a detached worktree of it, so the lessons, files, tests and history are all as they were then. The 100 most recent non-merge fix commits after the anchor are replayed against it. The temporary worktree and the temporary store are deleted afterwards.

## Command

```bash
forewarn replay --repo <a clone of relatedb/relate> --until 2026-11-20 --limit 100
```

## Output

```text
Replay anchor c96bdee8f (2026-11-20): 100 later fix commits, 846 file changes in them, each asked about on its own.
  the graph warned on 10 changes; a text search for the file name alone on 0; the graph only on 10.
  indirect warnings: 10; useful (the lesson names another file the same fix changed): 8; false alarms: 2.
  fixes with a useful warning: 4 of 100; changes with no warning: 469; files that did not exist at the anchor: 367.
Examples, useful first, then false alarms:
  useful: 6ee684ab6 fix(markdown): a learned label key is an implicit uniqueness constraint (ADR-0841) (#1504) — relate/relate-storage/src/codec/markdown.rs — A user-facing change lands its changelog fragment in the same PR — a new .change (fix_commit); the fix also changed .changes/1504-markdown-key-implicit-uniqueness.md
  useful: 6ee684ab6 fix(markdown): a learned label key is an implicit uniqueness constraint (ADR-0841) (#1504) — relate/relate-storage/src/lib.rs — A user-facing change lands its changelog fragment in the same PR — a new .change (fix_commit); the fix also changed .changes/1504-markdown-key-implicit-uniqueness.md
  useful: a42fc67c2 fix(storage): name a non-store directory instead of a migration on open (#1289) (#1426) — relate/relate-storage/src/native_ownership/tests.rs — A user-facing change lands its changelog fragment in the same PR — a new .change (fix_commit); the fix also changed .changes/1426-non-store-directory-open-message.md
  useful: 68f5a0fcb fix(shortest_route): end a self-pair's length ladder when no closed trail exists (#1399) — relate/relate-executor/src/exec/gpm/shortest_route/mod.rs — A user-facing change lands its changelog fragment in the same PR — a new .change (fix_commit); the fix also changed .changes/1399-shortest-self-pair-no-closed-trail.md
  useful: 68f5a0fcb fix(shortest_route): end a self-pair's length ladder when no closed trail exists (#1399) — relate/relate-executor/src/exec/gpm/shortest_route/route.rs — A user-facing change lands its changelog fragment in the same PR — a new .change (fix_commit); the fix also changed .changes/1399-shortest-self-pair-no-closed-trail.md
  useful: 94bd762a3 fix(storage): enforce vault label keys across load, stubs and checkpoint (REL8-2957, ADR-0806) (#1377) — relate/relate-storage/src/codec/markdown.rs — A user-facing change lands its changelog fragment in the same PR — a new .change (fix_commit); the fix also changed .changes/1377-vault-label-keys.md
  useful: 94bd762a3 fix(storage): enforce vault label keys across load, stubs and checkpoint (REL8-2957, ADR-0806) (#1377) — relate/relate-storage/src/codec/markdown/load.rs — A user-facing change lands its changelog fragment in the same PR — a new .change (fix_commit); the fix also changed .changes/1377-vault-label-keys.md
  useful: 94bd762a3 fix(storage): enforce vault label keys across load, stubs and checkpoint (REL8-2957, ADR-0806) (#1377) — relate/relate-storage/src/codec/markdown/tests.rs — A user-facing change lands its changelog fragment in the same PR — a new .change (fix_commit); the fix also changed .changes/1377-vault-label-keys.md
  false alarm: c98340031 fix(ontology): the capability row follows the reference entry's final name (ADR-0741) (#1458) — relate/relate/tests/ontology_procedures.rs — The Python wheel bundles a library skill (fix_commit)
  false alarm: d575a3188 fix(cypher): keep the [UTC] zone id in parsed zoned datetimes (REL8-2615) (#1245) — surfaces/relate-ffi/include/relate.h — The Python wheel bundles a library skill (fix_commit)
```

## How the numbers are made

Each file a later fix changed is asked about on its own, the way an agent is about to edit one file. Documentation, lock files and snapshots are not asked about. For the 100 fixes that gives 846 file changes, 367 of them in files that did not exist at the anchor.

- **warned**: the old graph returned at least one lesson for that file.
- **text search alone**: whether any lesson's text contains the file's name. It is 0 throughout, because a lesson that applies here was reached through another file.
- **useful**: the lesson was reached indirectly and names another file the same fix changed, or names it with a path template such as `.changes/<PR-number>-<slug>.md`, so the fix itself confirms the connection the graph made.
- **false alarm**: an indirect warning whose lesson names nothing the fix changed.

All eight useful warnings at `2026-11-20` are one lesson, "a user-facing change lands its changelog fragment in the same PR", reached through `CHANGELOG.md`; each of those four fixes did add a `.changes/` fragment. The two false alarms were read by hand:

- `c98340031` (the ontology capability row), for `relate/relate/tests/ontology_procedures.rs`. The lesson says that a surface bundling a library skill is updated in the same change as its API. The fix did update the CLI's skill bundle under `surfaces/relate-cli/src/skill/bundle/references/`, which the lesson's last sentence covers; the rule cannot see that, because the lesson names the Python skill file. Defensible, but not counted.
- `d575a3188` (zoned datetime parsing), for `surfaces/relate-ffi/include/relate.h`. A C header and temporal parsing have nothing to do with a bundled skill. Off the mark.

The path-template half of the useful rule was added after a first count. With literal file names only, 0 of the 10 indirect warnings at `2026-11-20` were useful: none of the files those fixes changed is named in the changelog lesson's text. Reading the ten showed that the eight changelog warnings were all on fixes that had added a `.changes/` fragment, which the lesson names by its pattern; the rule was then extended to count a path template as naming the files it matches, and the count became 8 of 10. The rule is mechanical and the same at every anchor, but it was chosen after seeing the first result, and the 8 should be read with that in mind.

## The anchor changes the answer

| Anchor | Changes warned | Indirect warnings | Useful | False alarms | No warning | New since the anchor |
|---|---:|---:|---:|---:|---:|---:|
| `2026-11-15` (`2f2956f6b`) | 2 | 2 | 0 | 2 | 465 | 379 |
| `2026-11-20` (`c96bdee8f`) | 10 | 10 | 8 | 2 | 469 | 367 |
| `2026-11-25` (`94ed30789`) | 29 | 29 | 8 | 21 | 479 | 338 |

The anchor in the command above, `2026-11-20`, is the one the summary quotes: it is where the useful warnings appear. The other two are listed so that this choice can be judged. At `2026-11-15` the graph holds fewer lessons and warns almost never; at `2026-11-25` it has more history and warns almost three times as often, mostly without the lesson naming a file of the fix.

## What it shows and what it does not

It shows precision on a small sample: 8 of 10 indirect warnings were on point by a mechanical rule at one anchor, 8 of 29 at another. It does not show recall: at `2026-11-20`, 10 of the 479 file changes whose file existed at the anchor got any warning, about 2%, because most code files have no lesson that reaches them. And it shows nothing about prevention: nothing here records whether an agent would have acted on a warning.

An earlier version of this back-test asked about every file of a fix at once. It could only ever report zero advantage over a text search, because a lesson that names any file of the fix is also found by searching for that file's name. `tests/test_replay.py` now requires one file per question.
