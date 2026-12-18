"""A CI run fails on a skipped test and lists it; elsewhere a skip stays one."""

from __future__ import annotations

import pytest

_CONFTEST = "from apps.conftest import pytest_sessionfinish, pytest_terminal_summary\n"

_TESTS = """
import pytest

def test_runs():
    pass

def test_skips():
    pytest.skip("Ghostscript is not installed")
"""


def _run(pytester: pytest.Pytester, tests: str) -> pytest.RunResult:
    pytester.makeconftest(_CONFTEST)
    pytester.makepyfile(tests)
    return pytester.runpytest(
        "-p", "no:django", "-p", "no:randomly", "-p", "no:cacheprovider"
    )


class TestCiSkipGate:
    def test_a_skip_fails_a_ci_run_and_is_listed(self, pytester, monkeypatch):
        monkeypatch.setenv("CI", "true")
        result = _run(pytester, _TESTS)
        assert result.ret == pytest.ExitCode.TESTS_FAILED
        result.stdout.fnmatch_lines(
            ["*skipped in CI*", "*test_skips: Ghostscript is not installed"]
        )

    def test_a_ci_run_without_a_skip_passes(self, pytester, monkeypatch):
        monkeypatch.setenv("CI", "true")
        result = _run(pytester, "def test_runs():\n    pass\n")
        assert result.ret == pytest.ExitCode.OK
        result.stdout.no_fnmatch_line("*skipped in CI*")

    def test_a_skip_passes_outside_ci(self, pytester, monkeypatch):
        monkeypatch.delenv("CI", raising=False)
        result = _run(pytester, _TESTS)
        assert result.ret == pytest.ExitCode.OK
        result.stdout.no_fnmatch_line("*skipped in CI*")
