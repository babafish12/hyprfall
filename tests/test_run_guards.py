"""A hung test stops the run with a traceback (tests/hang_guard.py)."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path


import hang_guard


def _pytest(tmp_path, test: str, **env) -> tuple[subprocess.CompletedProcess, float]:
    """Run `test` in its own pytest with tests/hang_guard.py loaded."""
    (tmp_path / "test_case.py").write_text(textwrap.dedent(test))
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    started = time.monotonic()
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "hang_guard", str(tmp_path)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=90,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).parent), **env},
    )
    return out, time.monotonic() - started


def test_a_hung_test_stops_the_run_with_its_traceback(tmp_path):
    test = """
        import time

        def test_waits_forever():
            time.sleep(60)
        """
    out, took = _pytest(tmp_path, test, FREEFALL_TEST_TIMEOUT_S="1")
    assert took < 40
    assert out.returncode != 0
    assert "Timeout" in out.stderr and "test_waits_forever" in out.stderr, out.stderr[-2000:]


def test_a_test_marked_for_longer_gets_its_time(tmp_path):
    test = """
        import time

        import pytest

        @pytest.mark.timeout_s(30)
        def test_takes_two_seconds():
            time.sleep(2)
        """
    out, _ = _pytest(tmp_path, test, FREEFALL_TEST_TIMEOUT_S="1")
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]
    assert "Timeout" not in out.stderr


def test_this_run_has_the_two_minute_limit(request, monkeypatch):
    monkeypatch.delenv("FREEFALL_TEST_TIMEOUT_S", raising=False)
    assert hang_guard.TIMEOUT_S == 120
    assert hang_guard.timeout_s(request.node) == 120
    assert hang_guard._stderr_fd is not None  # tests/conftest.py loaded it
