"""A stopped live run must stop its exporter and remove the snapshot folder."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from sdr_grader.core import interrupts
from sdr_grader.core.interrupts import hold_interrupts, interrupt_on_termination
from sdr_grader.input import shell_out

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX signals")

EXPORTER = f"""#!{sys.executable}
import os, pathlib, sys, time
home = pathlib.Path(__file__).parent.parent
if "--output-dir" in sys.argv:
    folder = pathlib.Path(sys.argv[sys.argv.index("--output-dir") + 1])
    (folder / "snapshot.json").write_text("{{}}")
(home / "pid.tmp").write_text(str(os.getpid()))
(home / "pid.tmp").rename(home / "pid")
time.sleep(60)
"""


def _wait_until(condition, seconds=20):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def _running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
@pytest.mark.parametrize(
    ("tool", "option"), [("cja_auto_sdr", "--dataview"), ("aa_auto_sdr", "--rsid")]
)
def test_signal_during_a_live_run_stops_the_exporter(tool, option, number, tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    exporter = folder / tool
    exporter.write_text(EXPORTER, encoding="utf-8")
    exporter.chmod(0o755)
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    output = tmp_path / "out.html"
    environment = {
        **os.environ,
        "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
        "TMPDIR": str(temporary),
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "sdr_grader", option, "example_id", "--output", str(output)],
        env=environment,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        _wait_until((tmp_path / "pid").exists)
        exporter_pid = int((tmp_path / "pid").read_text())
        process.send_signal(number)
        _, err = process.communicate(timeout=20)
        _wait_until(lambda: not _running(exporter_pid))
    finally:
        process.kill()
        if (tmp_path / "pid").exists():
            with contextlib.suppress(OSError):
                os.kill(int((tmp_path / "pid").read_text()), signal.SIGKILL)
    assert process.returncode == 1
    assert "interrupted" in err
    assert "Traceback" not in err
    assert list(temporary.iterdir()) == []
    assert not output.exists()


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_signal_while_the_exporter_starts_still_stops_it(number, monkeypatch):
    """The signal lands before Popen returns, when no caller knows the child yet."""
    real_popen = subprocess.Popen
    started = []

    def popen(*args, **kwargs):
        started.append(real_popen(*args, **kwargs))
        os.kill(os.getpid(), number)
        time.sleep(0)
        return started[0]

    before = signal.getsignal(number)
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(shell_out.shutil, "which", lambda _tool: sys.executable)
    try:
        with pytest.raises(KeyboardInterrupt), interrupt_on_termination():
            shell_out._shell_out(  # noqa: SLF001 - exercise the process boundary
                "fake", ["-c", "import time; time.sleep(60)"], flag="--fake"
            )
        assert started[0].wait(timeout=5) != 0
    finally:
        for process in started:
            process.kill()
            process.wait()
    assert signal.getsignal(number) is before


def test_signal_routing_does_nothing_outside_the_main_thread():
    def run():
        with interrupt_on_termination(), hold_interrupts():
            return signal.getsignal(signal.SIGTERM)

    before = signal.getsignal(signal.SIGTERM)
    with ThreadPoolExecutor(1) as pool:
        assert pool.submit(run).result() is before


def test_an_ignored_signal_stays_ignored():
    previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        with interrupt_on_termination(), hold_interrupts():
            assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, previous)


def _sleeping_exporter(folder):
    exporter = folder / "cja_auto_sdr"
    exporter.write_text(EXPORTER, encoding="utf-8")
    exporter.chmod(0o755)
    return str(exporter)


@pytest.mark.parametrize("second", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_second_signal_during_cleanup_does_not_stop_the_cleanup(second, tmp_path, monkeypatch):
    real_popen = subprocess.Popen
    real_terminate = shell_out._terminate_process_tree  # noqa: SLF001
    started = []

    def popen(*args, **kwargs):
        started.append(real_popen(*args, **kwargs))
        os.kill(os.getpid(), signal.SIGTERM)
        return started[0]

    def terminate(process):
        os.kill(os.getpid(), second)
        time.sleep(0)
        real_terminate(process)

    exporter = _sleeping_exporter(tmp_path)
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    monkeypatch.setattr(shell_out.tempfile, "tempdir", str(temporary))
    monkeypatch.setattr(shell_out.shutil, "which", lambda _tool: exporter)
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(shell_out, "_terminate_process_tree", terminate)
    try:
        with pytest.raises(KeyboardInterrupt), interrupt_on_termination():
            shell_out.shell_cja("example_id")
        assert started[0].poll() is not None
        assert list(temporary.iterdir()) == []
    finally:
        for process in started:
            process.kill()
            process.wait()


def test_a_signal_while_the_temporary_folder_is_created_leaves_no_folder(tmp_path, monkeypatch):
    real_mkdtemp = shell_out.tempfile.mkdtemp

    def mkdtemp(*args, **kwargs):
        folder = real_mkdtemp(*args, **kwargs)
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(0)
        return folder

    temporary = tmp_path / "tmp"
    temporary.mkdir()
    monkeypatch.setattr(shell_out.tempfile, "tempdir", str(temporary))
    monkeypatch.setattr(shell_out.tempfile, "mkdtemp", mkdtemp)
    with pytest.raises(KeyboardInterrupt), interrupt_on_termination():
        shell_out.shell_cja("example_id")
    assert list(temporary.iterdir()) == []


def test_a_signal_after_the_cleanup_time_interrupts_again(monkeypatch):
    # An interruption can get lost, e.g., in a destructor. The next one must work.
    monkeypatch.setattr(interrupts, "CLEANUP_SECONDS", 0)
    with interrupt_on_termination():
        for _ in range(2):
            with pytest.raises(KeyboardInterrupt):
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(1)
