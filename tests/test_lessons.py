from forewarn.lessons import extract_file_mentions, is_test_path, parse_lessons


def test_parse_curated_lesson_from_top_level_item():
    text = """# Notes

## Pitfalls

- **Keep money in cents.** `legacy.py` must keep invoice arithmetic in integer cents until the final presentation boundary because rounding intermediate values caused user-visible one-cent drift.
  Continued detail stays with the item.
- short
"""
    lessons = parse_lessons(text, "AGENTS.md")
    assert len(lessons) == 1
    assert lessons[0].title == "Keep money in cents."
    assert lessons[0].section == "Notes › Pitfalls"
    assert lessons[0].confidence == "curated"
    assert lessons[0].source_ref.startswith("AGENTS.md:")
    assert "Continued detail" in lessons[0].text


def test_extract_mentions_exact_suffix_basename_and_symbols():
    files = ["src/legacy.py", "tests/test_legacy.py", "docs/other.py"]
    mentions, symbols = extract_file_mentions(
        "Change `src/legacy.py` and test_legacy.py, but do not call `round_total`. Also see docs/other.py.",
        files,
    )
    by_path = {item["path"]: item["via"] for item in mentions}
    assert by_path["src/legacy.py"] == "exact"
    assert by_path["tests/test_legacy.py"] == "suffix"
    assert by_path["docs/other.py"] == "exact"
    assert "round_total" in symbols


def test_test_path_detection():
    assert is_test_path("tests/test_legacy.py")
    assert is_test_path("src/foo.test.ts")
    assert is_test_path("src/__tests__/foo.js")
    assert not is_test_path("src/legacy.py")


def test_a_title_stops_at_the_first_clause():
    # Without a bold lead the first clause is the title; a path that follows is not part of it.
    text = """# Notes

## Pitfalls

- The Python wheel bundles a library skill (`surfaces/relate-python/relate/SKILL.md`, library-skills.io format); a Python API change updates it in the same change.
"""
    [lesson] = parse_lessons(text, "AGENTS.md")
    assert lesson.title == "The Python wheel bundles a library skill"
