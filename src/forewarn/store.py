"""store 的開關與 schema。

store 是單一個 .rl 檔，由 Relate 的嵌入式引擎在行程裡面開。一個檔案同一時間只有一個寫入者，
所以每一個指令都是「開、做完、關」，MCP server 也是每次呼叫才開，不背景持有。
"""

from __future__ import annotations

from pathlib import Path

import relate

SCHEMA_VERSION = 1

#: 節點的鍵都是唯一約束；違反時引擎丟 IntegrityError（ConstraintValidationFailed）。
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
    """別的行程正在寫這個 store。"""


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
    """開一個 store。可寫的時候順便確認 schema 在；唯讀的時候檔案一定要已經存在。"""
    p = Path(path)
    if not p.exists():
        if read_only or not create:
            raise FileNotFoundError(f"找不到 store：{p}（先跑 forewarn ingest）")
        p.parent.mkdir(parents=True, exist_ok=True)
    try:
        conn = relate.connect(str(p), read_only=read_only)
    except relate.OperationalError as error:
        if is_locked(error):
            raise StoreLocked(f"{p} 正被別的行程使用中（另一個 forewarn 或 relate 還開著它），關掉再試") from error
        raise
    if not read_only:
        ensure_schema(conn)
    return conn


def close_store(conn) -> None:
    try:
        conn.close()
    except Exception:  # noqa: BLE001 - 關檔失敗不蓋過原本的結果
        pass


def rows(conn, statement: str, params: dict | None = None) -> list[dict]:
    """跑一個查詢，回傳 dict 的清單（引擎給的是 Record，這裡轉成一般 dict）。"""
    return [dict(record) for record in conn.execute(statement, params or {})]
