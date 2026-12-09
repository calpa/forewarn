"""Regression checks for the committed hand-verified Relate cases."""

from pathlib import Path

import pytest

from forewarn.query import baseline_matches, find_lessons
from forewarn.store import close_store, open_store

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "store" / "relate.rl"
REPO = "relatedb/relate"

POSITIVE_CASES = [
    ("relate/relate-executor/src/exec/match_chain.rs", "L-f5a86f6c51"),
    ("relate/relate-model/src/agent_plan.rs", "L-9ba30b612e"),
    ("relate/relate-model/src/plan_metrics_wire.rs", "L-9ba30b612e"),
]
NEGATIVE_CASE = "relate/relate-storage/src/codec/markdown.rs"


@pytest.fixture()
def relate_conn():
    conn = open_store(STORE, read_only=True, create=False)
    try:
        yield conn
    finally:
        close_store(conn)


@pytest.mark.parametrize(("target", "lesson_id"), POSITIVE_CASES)
def test_positive_case_is_graph_only(relate_conn, target, lesson_id):
    entries = find_lessons(relate_conn, REPO, None, [target], limit=10)
    assert lesson_id in {entry["lesson_id"] for entry in entries}
    assert lesson_id not in {entry["lesson_id"] for entry in baseline_matches(relate_conn, REPO, [target], None)}


def test_negative_case_stays_silent(relate_conn):
    assert find_lessons(relate_conn, REPO, None, [NEGATIVE_CASE], limit=10) == []
