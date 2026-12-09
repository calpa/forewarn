"""節點 id 的算法。全部是確定的：同樣的輸入永遠得到同樣的 id，重新匯入或重送事件才不會多出重複的節點。"""

from __future__ import annotations

import hashlib
import re
from pathlib import PurePosixPath
from urllib.parse import urlparse

_SCP_LIKE = re.compile(r"^(?:[^@/]+@)?([^:/]+):(.+?)(?:\.git)?/?$")
_HOST_PATH = re.compile(r"^(?:https?|ssh|git)://(?:[^@/]+@)?([^/]+)/(.+?)(?:\.git)?/?$")


def _h(prefix: str, *parts: str) -> str:
    h = hashlib.sha1("\x1f".join(parts).encode("utf-8")).hexdigest()[:10]
    return f"{prefix}{h}"


def repo_id(remote_url: str | None, fallback: str) -> str:
    """`owner/name`：git@github.com:o/n.git、https://github.com/o/n.git、ssh://… 都算得出來；沒有遠端或認不出來就用資料夾名。"""
    if not remote_url:
        return fallback
    url = remote_url.strip()
    for pattern in (_HOST_PATH, _SCP_LIKE):
        m = pattern.match(url)
        if m:
            tail = m.group(2).strip("/")
            if "/" in tail:
                return tail
    return fallback


def norm_path(path: str) -> str:
    """相對 repo 根目錄的 POSIX 路徑（去掉開頭的 ./ 與 /）。"""
    p = PurePosixPath(str(path).replace("\\", "/").strip())
    parts = [part for part in p.parts if part not in (".", "", "/")]
    return "/".join(parts)


def file_id(repo: str, path: str) -> str:
    return f"{repo}:{norm_path(path)}"


def test_id(repo: str, path: str, name: str | None = None) -> str:
    base = file_id(repo, path)
    return base if not name or name == norm_path(path).rsplit("/", 1)[-1] else f"{base}::{name}"


def norm_text(text: str) -> str:
    """給 id 用的文字：去掉頭尾空白、把空白壓成一個。"""
    return " ".join(str(text).split())


def lesson_id(repo: str, source: str, text: str) -> str:
    return _h("L-", repo, norm_path(source), norm_text(text))


def incident_id(lesson: str, summary: str, files: list[str] | tuple[str, ...] = ()) -> str:
    return _h("I-", lesson, norm_text(summary), "\x1e".join(sorted(norm_path(f) for f in files)))


def commit_id(repo: str, sha: str) -> str:
    return f"{repo}:{sha}"
