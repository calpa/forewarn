"""Minimal stdio MCP server: one JSON-RPC message per line; open and close the store for each tool call."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import __version__
from .actions import record_incident
from .gitutil import ensure_repo
from .query import audit_data, before, format_audit, format_report
from .store import close_store, open_store, rows

TOOLS = [
    {
        "name": "forewarn_before",
        "description": "Before editing files, return connected lessons and regression tests.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "files": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["files"],
        },
    },
    {
        "name": "forewarn_lesson",
        "description": "Fetch one lesson and its guards by exact id or unique prefix.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "required": ["id"],
        },
    },
    {
        "name": "forewarn_record",
        "description": "Record an incident connected to a lesson and files.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "lesson": {"type": "string"},
                "summary": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["lesson", "summary"],
        },
    },
    {
        "name": "forewarn_audit",
        "description": "Audit stale lessons and lessons without confirmed guards.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _send(message: dict) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _result(request_id, result: dict) -> None:
    _send({"jsonrpc": "2.0", "id": request_id, "result": result})


def _error(request_id, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}})


def _text_result(text: str) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": False}


def _repo_and_root(conn, cwd: str | Path) -> tuple[str, Path]:
    try:
        root = ensure_repo(cwd)
    except Exception:
        root = Path(cwd).resolve()
    found = rows(conn, "MATCH (r:Repo) RETURN r.id AS id LIMIT 1")
    if not found:
        raise RuntimeError("No repository in the store; run forewarn ingest first")
    return found[0]["id"], root


def serve(store_path: str | Path, cwd: str | Path) -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = request.get("method")
        request_id = request.get("id")
        if method == "initialize":
            _result(
                request_id,
                {
                    "protocolVersion": request.get("params", {}).get("protocolVersion", "2024-11-05"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "forewarn", "version": __version__},
                },
            )
            continue
        if method in ("notifications/initialized", "initialized"):
            continue
        if method == "tools/list":
            _result(request_id, {"tools": TOOLS})
            continue
        if method != "tools/call":
            if request_id is not None:
                _error(request_id, -32601, f"method not found: {method}")
            continue

        params = request.get("params", {})
        name = params.get("name")
        args = params.get("arguments") or {}
        read_only = name in {"forewarn_before", "forewarn_lesson", "forewarn_audit"}
        conn = None
        try:
            conn = open_store(store_path, read_only=read_only)
            repo, root = _repo_and_root(conn, cwd)
            if name == "forewarn_before":
                report = before(conn, repo, root, list(args.get("files") or []), limit=int(args.get("limit") or 5))
                payload = format_report(report)
            elif name == "forewarn_lesson":
                ref = str(args.get("id") or "")
                found = rows(
                    conn,
                    """
                    MATCH (l:Lesson {repo: $repo})
                    WHERE l.id = $ref OR l.id STARTS WITH $ref
                    RETURN l.id AS id, l.title AS title, l.text AS text, l.source_ref AS source_ref,
                           l.confidence AS confidence, l.section AS section
                    """,
                    {"repo": repo, "ref": ref},
                )
                if len(found) != 1:
                    raise RuntimeError(f"Lesson is missing or ambiguous: {ref}")
                payload = json.dumps(found[0], ensure_ascii=False, indent=2)
            elif name == "forewarn_audit":
                payload = format_audit(audit_data(conn, repo))
            elif name == "forewarn_record":
                result = record_incident(
                    conn,
                    repo,
                    root,
                    lesson_ref=str(args.get("lesson")),
                    summary=str(args.get("summary") or ""),
                    files=list(args.get("files") or []),
                )
                payload = json.dumps(result, ensure_ascii=False, indent=2)
            else:
                raise RuntimeError(f"unknown tool: {name}")
            _result(request_id, _text_result(payload))
        except Exception as error:  # MCP tool errors belong in the tool result, not a server crash.
            if request_id is not None:
                _result(request_id, {"content": [{"type": "text", "text": str(error)}], "isError": True})
        finally:
            if conn is not None:
                close_store(conn)
    return 0
