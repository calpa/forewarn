"""Forewarn's command line."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import __version__
from .actions import check_lesson, confirm_guard, format_check, record_incident
from .gitutil import ensure_repo, remote_url
from .ids import repo_id
from .replay import format_replay, replay_repo
from .store import close_store, open_store, rows

SKILL_NAME = "forewarn"

# Where coding agents keep their skills. `--dest` overrides the table.
SKILL_DEST = {
    "claude": "~/.claude/skills",
    "claude-code": "~/.claude/skills",
    "codex": "~/.codex/skills",
    "copilot": "~/.copilot/skills",
    "devin": "~/.config/devin/skills",
    "cursor": "~/.cursor/skills",
    "gemini-cli": "~/.gemini/skills",
    "windsurf": "~/.codeium/windsurf/skills",
    "opencode": "~/.config/opencode/skills",
    "cline": "~/.cline/skills",
    "pi": "~/.pi/agent/skills",
    "omp": "~/.omp/agent/skills",
}


def _repo_root(value: str | None) -> Path:
    return ensure_repo(Path(value or ".").resolve())


def _context_root(value: str | None) -> Path | None:
    """With --repo the path is strict; without it the cwd is used when it is a repository, so an existing store can still be queried from anywhere."""
    if value:
        return _repo_root(value)
    try:
        return ensure_repo(Path.cwd())
    except Exception:  # noqa: BLE001 - not being inside a repository is fine for store-only commands
        return None


def _store_for(repo_root: Path | None, value: str | None) -> Path:
    if value:
        return Path(value)
    if repo_root is None:
        raise SystemExit("--store is required when the current directory is not a git repository")
    return repo_root / "forewarn.rl"


def _add_repo_store(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--repo", help="path of the git repository (any level inside it); optional when querying an existing store")
    parser.add_argument("--store", help="Relate store file (default <repo>/forewarn.rl)")


def _store_identity(conn, repo: str) -> dict:
    """Which commit of the repository the store was built from, and when."""
    found = rows(conn, "MATCH (r:Repo {id: $repo}) RETURN r.head_sha AS head_sha, r.ingested_at AS ingested_at", {"repo": repo})
    return found[0] if found else {}


def _single_repo(conn) -> str:
    found = rows(conn, "MATCH (r:Repo) RETURN r.id AS id LIMIT 1")
    if not found:
        raise SystemExit("the store holds no repository; run forewarn ingest first")
    return found[0]["id"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="forewarn", description="Before your agent edits, recover the lessons and regression tests connected to its changes.")
    parser.add_argument("--version", action="version", version=f"forewarn {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("ingest", help="import files, lessons, tests and git history into the graph")
    _add_repo_store(p)
    p.add_argument("--lessons-from", action="append", default=[], help="extra glob of lesson documents, relative to the repository root")
    p.add_argument("--history", type=int, default=300, help="how many recent commits to read (default 300)")
    p.add_argument("--no-history", action="store_true", help="skip git history")

    p = sub.add_parser("before", help="before changing these files, find the lessons and tests that apply")
    _add_repo_store(p)
    p.add_argument("--files", nargs="*", default=[], help="the files you are about to change")
    p.add_argument("--json", action="store_true", help="print JSON")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--ablate", default="", help="indirect evidence to switch off: co_changed, fix_commit, direct")
    p.add_argument("--baseline", action="store_true", help="also show what a text search alone finds")

    p = sub.add_parser("record", help="record an incident and connect it to a lesson and files")
    _add_repo_store(p)
    p.add_argument("--lesson", required=True, help="lesson id, a unique prefix, or `new`")
    p.add_argument("--summary", required=True)
    p.add_argument("--title", help="title for --lesson new")
    p.add_argument("--text", help="text for --lesson new")
    p.add_argument("--files", nargs="*", default=[], help="files the incident is about")

    p = sub.add_parser("check", help="run the tests recorded as guards of a lesson")
    _add_repo_store(p)
    p.add_argument("--lesson", required=True, help="lesson id or a unique prefix")
    p.add_argument("--json", action="store_true", help="print JSON")

    p = sub.add_parser("guard", help="mark a test as the confirmed guard of a lesson")
    _add_repo_store(p)
    p.add_argument("--lesson", required=True)
    p.add_argument("--test", required=True, help="test id or test file path")
    p.add_argument("--note")
    p.add_argument("--by", default="agent")

    p = sub.add_parser("replay", help="back-test later fix commits against the graph at an earlier commit")
    p.add_argument("--repo", help="path of the git repository (any level inside it)")
    p.add_argument("--store", help="Relate store file to keep (default: a temporary file deleted at the end)")
    p.add_argument("--until", required=True, help="anchor date (YYYY-MM-DD) or commit")
    p.add_argument("--limit", type=int, default=100, help="maximum later fix commits to replay (default 100)")
    p.add_argument("--json", action="store_true", help="print the full per-commit table as JSON")

    p = sub.add_parser("audit", help="find stale paths and lessons without a confirmed guard")
    _add_repo_store(p)
    p.add_argument("--json", action="store_true", help="print JSON")

    p = sub.add_parser("mcp", help="serve the store over MCP on stdio")
    p.add_argument("--store", required=True, help="Relate store file")
    p.add_argument("--repo", help="repository used to resolve relative file paths")

    p = sub.add_parser("demo", help="run the whole loop on the fixed example repository")
    p.add_argument("--store", help="where to keep the store; default: a temporary directory, so a clone of this repository is left unchanged")
    p.add_argument("--fixture-dir", help="directory to keep the example repository in (it is created inside, as 'repo'); default: a temporary directory that is deleted afterwards")

    p = sub.add_parser("skill", help="install the note that tells agents when to call Forewarn")
    p.add_argument("skill_command", choices=["install"])
    p.add_argument("--agent", help="claude, codex, copilot, devin, cursor, gemini-cli, windsurf, opencode, cline, pi, omp")
    p.add_argument("--dest", help="an explicit skills directory")
    return parser


def _skill_source() -> Path:
    here = Path(__file__).resolve().parent
    for candidate in (here / "skills" / SKILL_NAME, here.parents[1] / "skills" / SKILL_NAME):
        if (candidate / "SKILL.md").is_file():
            return candidate
    raise SystemExit("skill source not found; run from a checkout of the repository")


def _skill_dest(agent: str | None, dest: str | None) -> Path:
    if dest:
        return Path(dest).expanduser() / SKILL_NAME
    if not agent or agent not in SKILL_DEST:
        raise SystemExit(f"unknown agent {agent!r}; pass --agent one of {', '.join(sorted(SKILL_DEST))} or --dest")
    return Path(SKILL_DEST[agent]).expanduser() / SKILL_NAME


def run(args: argparse.Namespace) -> int:
    if args.command == "demo":
        from .fixture import default_demo_store, run_demo

        store = Path(args.store) if args.store else default_demo_store()
        store.parent.mkdir(parents=True, exist_ok=True)
        run_demo(store, args.fixture_dir)
        return 0
    if args.command == "mcp":
        from .mcp import serve

        if not Path(args.store).is_file():
            raise SystemExit(f"{args.store} does not exist; run forewarn ingest first")
        return serve(args.store, args.repo or ".")
    if args.command == "skill":
        target = _skill_dest(args.agent, args.dest)
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(_skill_source(), target)
        print(f"installed forewarn skill to {target}")
        return 0

    from .query import audit_data, baseline_matches, before, format_audit, format_report

    root = _context_root(args.repo)

    if args.command == "replay":
        if root is None:
            raise SystemExit("--repo is required")
        result = replay_repo(root, args.until, limit=args.limit, store_path=args.store)
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            print(format_replay(result))
        return 0

    if args.command == "ingest":
        from .ingest import ingest_repo

        if root is None:
            raise SystemExit("--repo is required")
        store = _store_for(root, args.store)
        store.parent.mkdir(parents=True, exist_ok=True)
        conn = open_store(store)
        try:
            summary = ingest_repo(conn, root, lessons_from=args.lessons_from,
                                  history=None if args.no_history else args.history, store_path=store)
        finally:
            close_store(conn)
        print(f"repo: {summary.repo}")
        print(f"store: {store}")
        print(f"files: {summary.files}")
        print(f"lessons: {summary.lessons}")
        print(f"tests: {summary.tests}")
        print(f"mentions: {summary.mentions}")
        print(f"candidate guards: {summary.candidate_guards}")
        print(f"fix commits: {summary.fix_commits}")
        print(f"touched edges: {summary.touched}")
        print(f"co-changed edges: {summary.co_changed}")
        return 0

    store = _store_for(root, args.store)
    conn = open_store(store, read_only=args.command in {"before", "audit", "check"}, create=False)
    try:
        repo = repo_id(remote_url(root), root.name) if root is not None and args.repo else _single_repo(conn)
        if args.command == "before":
            ablate = [part.strip() for part in (args.ablate or "").split(",") if part.strip()]
            unknown = sorted(set(ablate) - {"co_changed", "fix_commit", "direct"})
            if unknown:
                raise SystemExit(f"unknown --ablate {', '.join(unknown)}; use co_changed, fix_commit, direct")
            report = before(conn, repo, root, args.files, limit=args.limit, ablate=ablate)
            baseline = baseline_matches(conn, repo, args.files, root) if args.baseline else None
            if args.json:
                print(json.dumps({**report, "baseline": baseline, "store": _store_identity(conn, repo)}, indent=2, ensure_ascii=False))
            else:
                print(format_report(report, baseline))
        elif args.command == "record":
            incident = record_incident(conn, repo, root, lesson_ref=args.lesson, summary=args.summary,
                                       files=args.files, title=args.title, text=args.text)
            print(f"incident: {incident['incident_id']}")
            print(f"lesson: {incident['lesson_id']}")
            print(f"files: {', '.join(incident['files']) or '-'}")
        elif args.command == "check":
            checked = check_lesson(conn, repo, root, lesson_ref=args.lesson)
            if args.json:
                print(json.dumps(checked, indent=2, ensure_ascii=False))
            else:
                print(format_check(checked))
            return 1 if checked["failed"] else 0
        elif args.command == "guard":
            guard = confirm_guard(conn, repo, root, lesson_ref=args.lesson, test_ref=args.test, note=args.note, by=args.by)
            print(f"{guard['test_id']} -> {guard['lesson_id']} status={guard['status']} verified_at={guard['verified_at']}")
        elif args.command == "audit":
            data = audit_data(conn, repo)
            if args.json:
                print(json.dumps(data, indent=2, ensure_ascii=False))
            else:
                print(format_audit(data))
        else:
            raise SystemExit(f"unhandled command: {args.command}")
    finally:
        close_store(conn)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 - the CLI reports, it does not traceback
        print(f"forewarn: error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
