"""Store lifecycle and schema.

The store is a single .rl file opened in-process by Relate's embedded engine. Only one
process can write to a file at a time, so each command opens it, does its work, and
closes it. The MCP server also opens it per call instead of holding it in the background.
"""

from __future__ import annotations

from pathlib import Path

import relate

SCHEMA_VERSION = 1

#: Node keys have unique constraints. Violations raise IntegrityError (ConstraintValidationFailed).
CONSTRAINTS = (
    "CREATE CONSTRAINT repo_id IF NOT EXISTS FOR (r:Repo) REQUIRE r.id IS UNIQUE",
    "CREATE CONSTRAINT file_id IF NOT EXISTS FOR (f:File) REQUIRE f.id IS UNIQUE",
    "CREATE CONSTRAINT lesson_id IF NOT EXISTS FOR (l:Lesson) REQUIRE l.id IS UNIQUE",
    "CREATE CONSTRAINT test_id IF NOT EXISTS FOR (t:Test) REQUIRE t.id IS UNIQUE",
    "CREATE CONSTRAINT incident_id IF NOT EXISTS FOR (i:Incident) REQUIRE i.id IS UNIQUE",
    "CREATE CONSTRAINT commit_id IF NOT EXISTS FOR (c:Commit) REQUIRE c.id IS UNIQUE",
    "CREATE CONSTRAINT meta_key IF NOT EXISTS FOR (m:Meta) REQUIRE m.key IS UNIQUE",
)


class StoreLocked(RuntimeError):
    """Another process is writing to this store."""


def is_locked(error: Exception) -> bool:
    return isinstance(error, relate.OperationalError) and "storage locked" in str(error)


def ensure_schema(conn) -> None:
    conn.autocommit = False
    try:
        for statement in CONSTRAINTS:
            conn.execute(statement)
        conn.execute("MERGE (m:Meta {key: 'schema_version'}) SET m.value = $v", {"v": SCHEMA_VERSION})
        conn.commit()
    except Exception:
        conn.rollback()
        conn.autocommit = True
        raise
    conn.autocommit = True


def open_store(path: str | Path, *, read_only: bool = False, create: bool = True):
    """Open a store. Ensure the schema when writable; require an existing file when read-only."""
    p = Path(path)
    if not p.exists():
        if read_only or not create:
            raise FileNotFoundError(f"Store not found: {p} (run forewarn ingest first)")
        p.parent.mkdir(parents=True, exist_ok=True)
    try:
        conn = relate.connect(str(p), read_only=read_only)
    except relate.OperationalError as error:
        if is_locked(error):
            raise StoreLocked(f"{p} is in use by another process (another forewarn or relate command may still have it open); close it and try again") from error
        raise
    if not read_only:
        ensure_schema(conn)
    return conn


def close_store(conn) -> None:
    try:
        conn.close()
    except Exception:  # noqa: BLE001 - A close failure must not hide the original result.
        pass


def rows(conn, statement: str, params: dict | None = None) -> list[dict]:
    """Run a query and return a list of dicts; convert engine Records to regular dicts."""
    return [dict(record) for record in conn.execute(statement, params or {})]
