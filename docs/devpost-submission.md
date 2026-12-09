# Devpost submission draft — Forewarn

## Project name

Forewarn

## One-line pitch

Before your agent edits, recover the lessons and regression tests connected to its changes.

## Project description draft

Coding agents are often told to "read AGENTS.md first", but real agent notes grow into long lists of hard-won lessons. The agent may read the document and still miss the one warning that matters for the two files it is about to edit.

Forewarn turns those explicit lessons into a persistent graph using Relate by Neo4j. It connects lessons to the files they mention, tests that guard them, incidents that confirmed them, fix commits that touched related files, and files that repeatedly change together.

Before an edit, a developer or agent can run:

```bash
forewarn before --files api.py
```

Forewarn answers not only *which* lesson applies, but *why* it applies:

- direct: the lesson mentions this exact file;
- indirect through a fix commit: the lesson mentions `legacy.py`, and a fix commit touched both `legacy.py` and `api.py`;
- indirect through co-change history: the lesson-mentioned file and target file often change together;
- guard status: which regression test protects the lesson and whether a human or agent confirmed it.

The demo deliberately shows a case where plain text search finds nothing for `api.py`, while the graph finds the correct invoice-rounding lesson through connected context. The workflow then closes the loop: `record` captures an incident, `guard` confirms the regression test, and `audit` reports stale or unguarded lessons.

## What connects to what

- `Lesson -MENTIONS-> File`
- `Test -GUARDS-> Lesson`
- `Incident -HIT-> Lesson`
- `Incident -TOUCHED-> File`
- `Commit -TOUCHED-> File`
- `File -CO_CHANGED-> File`

## How Relate is used

Relate runs embedded in the Python CLI. There is no server. The graph is persisted as a single `.rl` file so judges can inspect it directly and repositories can carry their own agent memory.

The important part is graph traversal, not just storage: `forewarn before` traverses `MENTIONS`, `TOUCHED`, `CO_CHANGED`, and `GUARDS` relationships in Cypher and returns explainable evidence paths.

## Setup instructions for judges

```bash
git clone https://github.com/calpa/forewarn.git
cd forewarn
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
forewarn demo
```

Inspect the included persistent store:

```bash
python - <<'PY'
import relate
conn = relate.connect('store/forewarn-demo.rl', read_only=True)
for row in conn.execute('MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n'):
    print(row['type'], row['n'])
conn.close()
PY
```

## Demo video script (about 100 seconds)

1. **0–10 sec — problem**  
   "Agents are told to read AGENTS.md, but the relevant warning is often indirect. Forewarn answers: which lessons apply to the files I am about to edit, and which tests prove them?"

2. **10–25 sec — graph model**  
   Show the README diagram/list: lessons, files, tests, incidents, fix commits, co-change edges.

3. **25–55 sec — run demo**  
   Run `forewarn demo`. Emphasize:
   - baseline text search: 0 lessons for `api.py`;
   - graph result: invoice-rounding lesson found;
   - evidence path through `legacy.py` and the fix commit;
   - candidate guard test.

4. **55–75 sec — close the loop**  
   Point to `record`, `guard`, and `audit` output in the same demo. Explain deterministic IDs and re-runnability.

5. **75–95 sec — inspect Relate store**  
   Run one Relate CLI or Python query against `store/forewarn-demo.rl` and show the relationships.

6. **95–100 sec — conclusion**  
   "Forewarn is a single-file, inspectable, agent-ready memory graph. It uses connected context to stop repeated mistakes before the edit happens."

## Submission checklist

- [x] Project description explains the use case and what connects to what
- [x] Public GitHub repo README explains setup and use
- [x] GitHub topic `relate` added
- [x] GitHub topic `relate-neo4j-hackathon` added (recommended)
- [x] Persistent Relate store: `store/forewarn-demo.rl`
- [x] Working code with Relate actually running
- [ ] 1–2 minute demo video recorded and uploaded
- [ ] Devpost project submitted before deadline
