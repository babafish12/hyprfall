"""Deleting everything and running a download are refused, ordinary work is not.

The lines are only read as text: nothing here runs a command. The Rust gate
reads the same list (clients/brain/gate/tests/shell_text.rs).
"""

import json
from pathlib import Path

import pytest

from freefall.safety import gate as g
from freefall.safety import shell_text

CASES = json.loads(
    (Path(__file__).parents[1] / "clients/brain/gate/tests/fixtures/shell_text_cases.json").read_text(encoding="utf-8")
)


def refused(text: str) -> bool:
    v = g.SafetyGate(platform="linux").text_rules(text)
    return v is not None and v.action == "deny"


@pytest.mark.parametrize("text", CASES["deny"])
def test_it_is_refused(text):
    assert refused(text)


@pytest.mark.parametrize("text", CASES["allow"])
def test_ordinary_work_is_not_refused(text):
    assert not refused(text)


def test_a_line_typed_in_pieces_is_read_as_one():
    gate = g.SafetyGate(platform="linux")
    gate.typed_line = "rm -r "
    assert refused(gate.typed_line + "~")


@pytest.mark.parametrize(
    "piece", ["$(", "`rm`", "rm -r ~/{a,b}", "{a,b}", "cd ..;", "| xargs rm -r ", "curl -o a x;", "$HOME", "0", "$(("]
)
def test_long_lines_are_read_quickly(piece):
    import time

    text = (piece * 20_000)[:20_000]
    start = time.perf_counter()
    shell_text.deletes_everything(text)
    shell_text.runs_downloaded_file(text)
    assert time.perf_counter() - start < 1


def test_mixed_lines_keep_their_verdict():
    """Made of random parts, for the Rust gate to agree on."""
    changed = [t for t, v in CASES["mixed"] if g.dangerous_text(g.normalize_for_deny(t)) != bool(v)]
    assert not changed, changed[:5]
