"""Extract explicit lessons from Markdown lists, along with the files and tests they mention."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from .ids import norm_path

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_TOP_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+(.*)$")
_BOLD_START = re.compile(r"^\s*(?:\*\*|__)(.+?)(?:\*\*|__)")
_BOLD_ANYWHERE = re.compile(r"\*\*(.+?)\*\*")
_BACKTICK = re.compile(r"`([^`\n]+)`")
_BARE_PATH = re.compile(
    r"(?<![\w@])(?:\.?(?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]{1,10}|[A-Za-z0-9_.-]+\.(?:py|ts|tsx|js|jsx|rs|go|md|toml|ya?ml|json|java|rb|php|css|html))(?![\w])"
)
_SYMBOL = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{1,79}$")
_SENTENCE_END = re.compile(r"^(.{1,80}?[.!?。！？])(?:\s|$)")

_LESSON_WORDS = (
    "\u5730\u96f7",
    "\u8e29\u5751",
    "\u6559\u8a13",
    "pitfall",
    "gotcha",
    "lesson",
    "landmine",
    "anti-pattern",
    "never",
    "do not",
    "beware",
    "warning",
    "\u6ce8\u610f",
    "\u5e38\u898b\u932f\u8aa4",
    "mistake",
    "\u5751",
)

_TEST_PATTERNS = (
    re.compile(r"(^|/)test_[^/]+\.py$"),
    re.compile(r"(^|/)[^/]+_test\.py$"),
    re.compile(r"\.test\.tsx?$"),
    re.compile(r"\.spec\.ts$"),
    re.compile(r"[^/]+_test\.(?:rs|go)$"),
    re.compile(r"(^|/)(tests|test|__tests__)/"),
)


@dataclass(frozen=True)
class ParsedLesson:
    title: str
    text: str
    section: str
    source: str
    source_ref: str
    confidence: str
    start_line: int
    end_line: int


def strip_markdown(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[`*_#>]", "", text)
    return " ".join(text.split())


def _first_sentence(text: str) -> str:
    compact = " ".join(text.split())
    match = _SENTENCE_END.match(compact)
    sentence = match.group(1) if match else compact[:120]
    # A bold lead anywhere in the first sentence is the author's own title for the item.
    bold = _BOLD_ANYWHERE.search(sentence)
    if bold and bold.group(1).strip():
        return bold.group(1).strip()[:80]
    plain = strip_markdown(sentence)
    # Without a bold lead the first clause is the title; a path or an aside that follows is not.
    clause = re.split(r"\s[(;]", plain, maxsplit=1)[0].strip(" ,:")
    return (clause or plain)[:80]


def parse_lessons(markdown: str, source: str) -> list[ParsedLesson]:
    """Extract top-level list items; indented continuation lines belong to the preceding item."""
    source = norm_path(source)
    lines = markdown.splitlines()
    headings: list[tuple[int, str]] = []
    items: list[tuple[int, int, list[str], str]] = []
    current: list[str] | None = None
    current_start = 0
    current_section = ""

    def section_now() -> str:
        return " › ".join(title for _, title in headings)

    def flush(end_line: int) -> None:
        nonlocal current, current_start, current_section
        if current is not None:
            items.append((current_start, end_line, current, current_section))
        current = None

    for lineno, line in enumerate(lines, start=1):
        heading = _HEADING.match(line)
        if heading:
            flush(lineno - 1)
            level = len(heading.group(1))
            title = strip_markdown(heading.group(2))
            headings = [(n, t) for n, t in headings if n < level]
            headings.append((level, title))
            continue

        item = _TOP_ITEM.match(line)
        if item:
            flush(lineno - 1)
            current = [item.group(1).rstrip()]
            current_start = lineno
            current_section = section_now()
            continue

        if current is not None:
            if line.startswith((" ", "\t")) or not line.strip():
                current.append(line.strip())
            else:
                flush(lineno - 1)

    flush(len(lines))

    parsed: list[ParsedLesson] = []
    for start, end, item_lines, section in items:
        text = "\n".join(line for line in item_lines if line).strip()
        if not text:
            continue
        bold = _BOLD_START.match(text)
        plain_len = len(strip_markdown(text))
        if plain_len < 80 and not bold:
            continue
        title = (bold.group(1).strip() if bold else _first_sentence(text))[:80]
        confidence = "curated" if any(word in section.lower() for word in _LESSON_WORDS) else "candidate"
        parsed.append(
            ParsedLesson(
                title=title,
                text=text,
                section=section,
                source=source,
                source_ref=f"{source}:{start}-{end}",
                confidence=confidence,
                start_line=start,
                end_line=end,
            )
        )
    return parsed


def _clean_candidate(token: str) -> str:
    return norm_path(token.strip().strip("\"'.,;:()[]{}<>"))


def extract_file_mentions(text: str, tracked_files: list[str]) -> tuple[list[dict], list[str]]:
    """Resolve path-like text in an item against tracked files; return (mentions, symbols)."""
    tracked = [norm_path(path) for path in tracked_files]
    tracked_set = set(tracked)
    candidates: list[tuple[str, bool]] = []
    for token in _BACKTICK.findall(text):
        candidates.append((token, True))
    for token in _BARE_PATH.findall(text):
        candidates.append((token, False))

    mentions: dict[str, str] = {}
    symbols: list[str] = []
    for raw, in_backticks in candidates:
        candidate = _clean_candidate(raw)
        if not candidate or candidate.startswith(("http/", "https/")):
            continue
        via = None
        resolved = None
        if candidate in tracked_set:
            resolved, via = candidate, "exact"
        else:
            suffix_matches = [path for path in tracked if path.endswith("/" + candidate)]
            if len(suffix_matches) == 1:
                resolved, via = suffix_matches[0], "suffix"
            elif "/" not in candidate:
                basename_matches = [path for path in tracked if PurePosixPath(path).name == candidate]
                if len(basename_matches) == 1:
                    resolved, via = basename_matches[0], "basename"

        if resolved:
            rank = {"exact": 0, "suffix": 1, "basename": 2}
            if resolved not in mentions or rank[via] < rank[mentions[resolved]]:
                mentions[resolved] = via
        elif in_backticks and _SYMBOL.match(candidate) and candidate not in symbols:
            symbols.append(candidate)

    return (
        [{"path": path, "via": via} for path, via in sorted(mentions.items())],
        symbols[:20],
    )


def is_test_path(path: str) -> bool:
    path = norm_path(path)
    return any(pattern.search(path) for pattern in _TEST_PATTERNS)


def test_framework(path: str) -> str:
    suffix = PurePosixPath(path).suffix.lower()
    return {
        ".py": "pytest",
        ".ts": "jest/vitest",
        ".tsx": "jest/vitest",
        ".js": "jest/vitest",
        ".jsx": "jest/vitest",
        ".rs": "cargo test",
        ".go": "go test",
    }.get(suffix, "unknown")


def python_test_names(source: str) -> list[str]:
    return re.findall(r"^\s*def\s+(test_[A-Za-z0-9_]+)\s*\(", source, flags=re.MULTILINE)


def stem_test_basenames(path: str) -> set[str]:
    """Return matching test basenames, such as `test_foo.py` or `foo_test.py` for `foo.py`."""
    p = PurePosixPath(norm_path(path))
    stem = p.name[: -len(p.suffix)] if p.suffix else p.name
    suffix = p.suffix
    if not stem:
        return set()
    return {
        f"test_{stem}{suffix}",
        f"{stem}_test{suffix}",
        f"{stem}.test{suffix}",
        f"{stem}.spec{suffix}",
    }
