# Negative case: the CLI-spec hub stays silent for the markdown codec

Target file: `relate/relate-storage/src/codec/markdown.rs` in `relatedb/relate` at `e68503b8517a8210e3489eaad72ad7592a66df8e`.

## Command

```bash
forewarn before --store store/relate.rl --files relate/relate-storage/src/codec/markdown.rs --baseline
```

No clone of Relate is needed for this one: the committed store answers on its own.

## Output

```text
Text search alone: 0 lesson(s)
No lesson is connected to these files. 1 weak connection below the evidence floor of 0.2 was not shown.
```

## Why it matters

This is a true negative for the weighted evidence, not a missing graph edge. The graph contains a raw path from lesson `L-7d0b050e48` (`positional commands`, `AGENTS.md:112-119`) through the hub file `docs/api/cli/spec.md` to `relate/relate-storage/src/codec/markdown.rs`. The connecting fix commit is `36e1d98c17746b5bcf7af8d9046b696a672d1efa`, a storage/frontmatter fix that changed `relate/relate-storage/src/codec/markdown.rs` and made a two-line documentation update in `docs/api/cli/spec.md`. The lesson itself is about positional commands and flags in the user-facing CLI; it does not govern the markdown vault codec.

Before evidence weighting, that one shared fix commit would have attached the CLI lesson with strength 0.60. In this store `docs/api/cli/spec.md` is touched by 14 of the 163 fix commits in the history window, so its specificity is about 0.232 and the weighted fix-commit strength is about 0.139, below the 0.20 minimum. Forewarn therefore stays silent, which is the desired behaviour for this hub-driven false positive. The text baseline is also empty.

## Guarding test

None is recorded for this negative case, because no lesson is returned.
