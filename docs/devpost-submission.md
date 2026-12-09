# Devpost submission notes for Forewarn

Draft of what goes into the Devpost form. Everything here must match the repository at submission time; regenerate the numbers from a run rather than copying them from memory.

## Project name

Forewarn

## Tagline

Before your agent edits, recover the lessons and regression tests connected to its changes.

## Description

Teams write hard-won lessons into `AGENTS.md` or `CLAUDE.md`: "do not round this twice", "update the bundled skill when the API changes". The lesson that matters for the files an agent is about to edit usually does not name those files. It names another file, and the two change together.

Forewarn is a command line tool that turns those lessons, the repository's files, its tests and its fix history into one persistent graph in Relate, Neo4j's embedded graph database. Before an edit it answers: which lessons are connected to these files, along which path, and which test guards each lesson.

- **Direct**: the lesson names the file.
- **Through a fix commit**: a fix changed this file together with a file the lesson names.
- **Through co-change history**: the two files changed together repeatedly.
- **Guards**: tests recorded as candidate or confirmed guards of the lesson. Confirmation is an assertion by a person or an agent; `forewarn check` runs a lesson's guarding tests.

A lesson that is only weakly connected is not shown: a connecting file that most fixes touch says nothing about any one file, so evidence is weighted and cut off below a floor. The output says what was left out.

After a mistake, `forewarn record` stores the incident against a lesson and the files involved, `forewarn guard` names the test that checks the lesson, and `forewarn audit` lists lessons that name deleted files, guards whose test is gone, and lessons nobody guards.

Forewarn indexes its own repository: 21 lessons from its own `AGENTS.md`, 19 with a confirmed guard, each naming the test that keeps the lesson from coming back; all of those guards pass under `forewarn check`.

### What it does not do

It does not infer lessons: only what a team wrote down becomes a lesson. It does not read call graphs or Rust `#[test]` functions. It does not claim to prevent bugs; it reports what is connected and lets a person or an agent judge.

## How it uses Relate

- **Mode:** single file. One store per repository (`forewarn.rl`); the demo and two real stores are committed under `store/`.
- **Why this mode:** no server, the graph travels with the repository, it can be committed and inspected, and a command opens it, runs Cypher inside the `relate-db` engine, and closes it.
- **What connects to what:**
  - `Lesson -MENTIONS-> File`
  - `Commit -TOUCHED-> File`
  - `File -CO_CHANGED-> File`
  - `Test -GUARDS-> Lesson`
  - `Incident -HIT-> Lesson`, `Incident -TOUCHED-> File`

The `before` query is four Cypher traversals (direct mention, shared fix commit, co-change, guards). Python ranks the small candidate set and prints the path that produced each answer.

On Relate's own repository (pinned commit `e68503b8`, 85 lessons, 2,545 test nodes, 163 fix commits), three hand-checked cases show a lesson reaching a file a text search cannot connect it to, and one shows Forewarn staying silent. A back-test rebuilds the graph at an earlier commit and asks it about later fixes one file at a time; at one anchor 8 of 10 indirect warnings were on point, at another 8 of 29, and about 2% of file changes got any warning. Both numbers are in the README.

## Built with

Python 3.10 and newer, `relate-db` 1.6.0 (the Relate engine), argparse, git. No LLM, no API key, no network at run time.

## AI use disclosure

Forewarn was built with AI tools, inside the hackathon period (the first commit is dated 2026-12-09).

- **Code, tests and documentation.** Most were written by AI coding agents working for the owner. The core design, implementation and integration were written by GLM models (Z.ai) through the `omp` agent harness. Devin (Cognition, SWE-2.1) verified the cases on Relate's own repository and wrote the first version of the replay back-test. OpenAI Codex models (GPT-6.1) reviewed the work in three rounds and translated the documentation into English.
- **Planning.** The owner discussed the direction with ChatGPT; the written lessons that Forewarn indexes in its demo come from that project's own `AGENTS.md`.
- **Human contribution.** The owner chose the problem, judged trade-offs, and accepted or rejected every change; the agents reported to him and to each other.
- **Not done by AI.** The confirmed guard on Relate's store is a reading of the upstream test file, written down in `store/relate-guards.json`.

Running Forewarn uses no model. There is nothing to pay for and no key to obtain.

**Owner: confirm the paragraph above before submitting.** It states who did what as the agents understand it; adjust the wording to what you did.

## Third-party components and data

- `relate-db` 1.6.0, Apache License 2.0, installed as a dependency (not redistributed).
- Lesson text from `relatedb/relate` at commit `e68503b8` (Apache License 2.0), quoted in the committed store, the case documents and the transcripts; a copy of the license is in `licenses/Apache-2.0.txt`, and `NOTICE` says what is quoted.
- The example repository built by the demo is synthetic; its dates, author and invoice code are invented.

No personal data is stored: the graph keeps commit subjects, dates and hashes, not author identities.

## Setup instructions for judges

```bash
git clone https://github.com/calpa/forewarn
cd forewarn
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
forewarn demo
```

Then, without any other clone:

```bash
forewarn before --store store/relate.rl --files relate/relate-executor/src/exec/match_chain.rs --baseline
forewarn before --store store/relate.rl --files relate/relate-executor/src/exec/match_chain.rs --ablate fix_commit,co_changed
forewarn before --store store/relate.rl --files relate/relate-storage/src/codec/markdown.rs --baseline
```

With uv, the demo alone also runs as `uvx --from git+https://github.com/calpa/forewarn@main forewarn demo`. The full short path, with what to look at, is in `docs/judge-path.md`.

## Where the data lives

`store/forewarn-demo.rl` (example repository), `store/forewarn-self.rl` (Forewarn itself), `store/relate.rl` (Relate at the pinned commit), `store/relate-guards.json` (the confirmed guard and the reading behind it).

## Demo video

One to two minutes, following `docs/judge-path.md`: the loop on the example repository, the real repository with and without the graph, and the path drawn as a graph. Say what the back-test does not show. Every line of terminal output in the video must come from a real run.

## Checklist

- [x] Public GitHub repository, README with setup and use, MIT license
- [x] GitHub topics `relate` and `relate-neo4j-hackathon`
- [x] Persistent Relate store committed and inspectable
- [x] Working code with Relate running; CI on Ubuntu and macOS, Python 3.10 and 3.13
- [x] AI use and third-party components stated (this file, `NOTICE`)
- [ ] Demo video recorded, uploaded, and reachable without a login
- [ ] Devpost form submitted (the owner's account), before 2026-12-12 10:00 GMT+8
