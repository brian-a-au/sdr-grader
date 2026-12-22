"""A stopped live run must stop its exporter and remove the snapshot folder."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time

import pytest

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
