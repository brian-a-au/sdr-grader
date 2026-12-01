"""Tests for the bounded retry of GitHub CLI calls in the release workflow."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "retry_gh.py"


def _load():
    spec = importlib.util.spec_from_file_location("retry_gh_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Runner:
    """Return the given results in order and advance the fake clock per call."""

    def __init__(self, results, clock, seconds_per_call=1.0):
        self.results = list(results)
        self.calls = []
        self.clock = clock
        self.seconds_per_call = seconds_per_call

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        code, stderr = self.results.pop(0)
        if code == "hang":
            # A call that hangs runs until its timeout stops it.
            self.clock[0] += kwargs["timeout"]
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        self.clock[0] += self.seconds_per_call
        return subprocess.CompletedProcess(command, code, "out" if code == 0 else "", stderr)


def _run(module, results, seconds_per_call=1.0):
    now = [0.0]
    sleeps = []

    def sleep(delay):
        sleeps.append(delay)
        now[0] += delay

    runner = _Runner(results, now, seconds_per_call)
    result = module.run_with_retry(
        ["gh", "api", "x"], runner=runner, sleep=sleep, clock=lambda: now[0]
    )
    return result, runner, sleeps, now


def test_a_transient_answer_is_retried_with_growing_waits():
    module = _load()
    result, runner, sleeps, _now = _run(
        module,
        [
            (1, "gh: Service Unavailable (HTTP 503)"),
            (1, "HTTP 502: Bad Gateway"),
            (1, "gh: API rate limit (HTTP 429)"),
            (0, ""),
        ],
    )
    assert result.returncode == 0
    assert len(runner.calls) == 4
    assert sleeps == [2, 4, 8]


@pytest.mark.parametrize(
    "stderr",
    [
        "gh: Not Found (HTTP 404)",
        "gh: Bad credentials (HTTP 401)",
        "gh: Resource not accessible by integration (HTTP 403)",
        "Error: verifying with issuer: no matching attestations found",
        "release not found",
    ],
)
def test_a_persistent_failure_fails_at_once(stderr):
    module = _load()
    result, runner, sleeps, _now = _run(module, [(1, stderr)])
    assert result.returncode == 1
    assert result.stderr == stderr
    assert len(runner.calls) == 1
    assert sleeps == []


def test_retries_stop_after_the_attempts_within_the_total_time():
    module = _load()
    result, runner, sleeps, now = _run(
        module, [(1, "HTTP 503") for _ in range(module.MAX_ATTEMPTS)]
    )
    assert result.returncode == 1
    assert len(runner.calls) == module.MAX_ATTEMPTS == 5
    assert sleeps == [2, 4, 8, 16]
    assert now[0] <= module.TOTAL_TIMEOUT_SECONDS == 60


def test_slow_calls_never_run_past_the_total_time():
    module = _load()
    result, runner, _sleeps, now = _run(
        module, [(1, "HTTP 503") for _ in range(module.MAX_ATTEMPTS)], seconds_per_call=25
    )
    assert result.returncode == 1
    assert len(runner.calls) < module.MAX_ATTEMPTS
    timeouts = [kwargs["timeout"] for _command, kwargs in runner.calls]
    assert all(0 < timeout <= module.TOTAL_TIMEOUT_SECONDS for timeout in timeouts)


def test_main_passes_output_and_exit_code_through(monkeypatch, capsys):
    module = _load()
    monkeypatch.setattr(
        module,
        "run_with_retry",
        lambda command: subprocess.CompletedProcess(
            command, 3, "data\n", "gh: Not Found (HTTP 404)\n"
        ),
    )
    assert module.main(["--", "gh", "api", "x"]) == 3
    captured = capsys.readouterr()
    assert captured.out == "data\n"
    assert captured.err == "gh: Not Found (HTTP 404)\n"
    assert module.main(["curl", "x"]) == 2


def test_each_try_has_its_own_limit():
    module = _load()
    result, runner, _sleeps, _now = _run(module, [(0, "")])
    assert result.returncode == 0
    assert runner.calls[0][1]["timeout"] == module.ATTEMPT_TIMEOUT_SECONDS == 15


def test_a_hung_first_try_is_tried_again():
    module = _load()
    result, runner, sleeps, now = _run(module, [("hang", ""), (0, "")])
    assert result.returncode == 0
    assert result.stdout == "out"
    assert len(runner.calls) == 2
    assert [kwargs["timeout"] for _command, kwargs in runner.calls] == [15, 15]
    assert sleeps == [2]
    assert now[0] <= module.TOTAL_TIMEOUT_SECONDS


def test_hung_tries_end_within_the_total_time_with_the_timeout_code():
    module = _load()
    result, runner, _sleeps, now = _run(module, [("hang", "") for _ in range(module.MAX_ATTEMPTS)])
    assert result.returncode == module.TIMEOUT_EXIT_CODE == 124
    assert "timed out" in result.stderr
    assert 2 <= len(runner.calls) < module.MAX_ATTEMPTS
    timeouts = [kwargs["timeout"] for _command, kwargs in runner.calls]
    assert all(0 < timeout <= module.ATTEMPT_TIMEOUT_SECONDS for timeout in timeouts)
    assert timeouts[-1] < module.ATTEMPT_TIMEOUT_SECONDS
    assert now[0] <= module.TOTAL_TIMEOUT_SECONDS


def test_a_not_found_answer_after_a_hang_still_comes_back_unchanged():
    module = _load()
    result, runner, _sleeps, _now = _run(module, [("hang", ""), (1, "release not found")])
    assert result.returncode == 1
    assert result.stderr == "release not found"
    assert len(runner.calls) == 2
