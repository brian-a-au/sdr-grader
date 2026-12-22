"""Privacy and lifecycle tests for upstream snapshot-tool execution."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from _process_helpers import assert_process_gone, popen_after
from sdr_grader.core.exceptions import InvalidSnapshotError
from sdr_grader.input import shell_out

STDOUT_CANARY = "PRIVATE-STDOUT-CANARY"
STDERR_CANARY = "PRIVATE-STDERR-CANARY"
ARGV_CANARY = "PRIVATE-ARGV-CANARY"
PATH_CANARY = "/private/customer/PRIVATE-PATH-CANARY.json"
CONTROL_CANARY = "\x1b]8;;file:///private/customer\x07PRIVATE-CONTROL-CANARY\x1b]8;;\x07"


def _run_python(monkeypatch: pytest.MonkeyPatch, code: str) -> tuple[dict, str]:
    monkeypatch.setattr(shell_out.shutil, "which", lambda _tool: sys.executable)
    return shell_out._shell_out(  # noqa: SLF001 - exercise the process boundary
        "fake_snapshot_tool",
        ["-c", code, ARGV_CANARY],
        flag="--fake",
    )


def _assert_private_values_absent(text: str) -> None:
    for canary in (
        STDOUT_CANARY,
        STDERR_CANARY,
        ARGV_CANARY,
        PATH_CANARY,
        "PRIVATE-CONTROL-CANARY",
        "\x1b",
        "\x07",
    ):
        assert canary not in text


def test_shell_out_returns_object_without_private_provenance(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    snapshot, source = _run_python(
        monkeypatch,
        (
            "import json,sys;"
            f"sys.stderr.write({(STDERR_CANARY + CONTROL_CANARY + PATH_CANARY)!r});"
            "print(json.dumps({'metadata': {'Data View ID': 'dv'}}))"
        ),
    )

    assert snapshot == {"metadata": {"Data View ID": "dv"}}
    assert source == "shell-out:fake_snapshot_tool"
    diagnostics = capsys.readouterr().err
    assert diagnostics == (
        "warning [shell-child-diagnostics]: "
        "fake_snapshot_tool emitted diagnostics; content suppressed\n"
    )
    _assert_private_values_absent(diagnostics + source)


def test_shell_out_nonzero_is_structural_and_value_free(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = (
        "import sys;"
        f"sys.stdout.write({STDOUT_CANARY!r});"
        f"sys.stderr.write({(STDERR_CANARY + CONTROL_CANARY + PATH_CANARY)!r});"
        "sys.exit(7)"
    )

    with pytest.raises(InvalidSnapshotError) as raised:
        _run_python(monkeypatch, code)

    visible = str(raised.value) + capsys.readouterr().err
    assert "shell error [child-exit]" in visible
    assert "status 7" in visible
    _assert_private_values_absent(visible)


def test_shell_out_invalid_json_hides_parser_and_child_output(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = (
        "import sys;"
        f"sys.stdout.write({(STDOUT_CANARY + ' {not-json')!r});"
        f"sys.stderr.write({STDERR_CANARY!r})"
    )

    with pytest.raises(InvalidSnapshotError) as raised:
        _run_python(monkeypatch, code)

    visible = str(raised.value) + capsys.readouterr().err
    assert "shell error [invalid-json]" in visible
    assert "line 1 column" not in visible
    _assert_private_values_absent(visible)


def test_shell_out_rejects_non_object_json(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(InvalidSnapshotError, match=r"shell error \[invalid-shape\]"):
        _run_python(monkeypatch, "print('[]')")


def test_shell_out_duplicate_keys_are_value_free(monkeypatch, capsys):
    key = json.dumps(STDOUT_CANARY + CONTROL_CANARY + "x" * 10000)
    payload = '{"nested": {' + key + ": 1, " + key + ": 2}}"
    with pytest.raises(InvalidSnapshotError, match="duplicate object keys") as raised:
        _run_python(monkeypatch, f"print({payload!r})")
    visible = str(raised.value) + capsys.readouterr().err
    _assert_private_values_absent(visible)
    assert len(visible) < 200


@pytest.mark.parametrize(
    ("limit_name", "code", "stream_name"),
    [
        ("MAX_STDOUT_BYTES", "import sys;sys.stdout.write('x' * 4096)", "stdout"),
        (
            "MAX_STDERR_BYTES",
            "import json,sys;sys.stderr.write('x' * 4096);print(json.dumps({}))",
            "stderr",
        ),
    ],
)
def test_shell_out_caps_child_streams(
    monkeypatch: pytest.MonkeyPatch,
    limit_name: str,
    code: str,
    stream_name: str,
) -> None:
    monkeypatch.setattr(shell_out, limit_name, 128)

    with pytest.raises(InvalidSnapshotError) as raised:
        _run_python(monkeypatch, code)

    message = str(raised.value)
    assert "shell error [output-limit]" in message
    assert stream_name in message
    assert "x" * 20 not in message


def test_shell_out_stops_child_when_stream_limit_is_crossed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shell_out, "MAX_STDOUT_BYTES", 128)
    started = time.monotonic()

    with pytest.raises(InvalidSnapshotError, match=r"shell error \[output-limit\]"):
        _run_python(
            monkeypatch,
            "import sys,time;sys.stdout.write('x' * 4096);sys.stdout.flush();time.sleep(1)",
        )

    assert time.monotonic() - started < 0.5


def test_bounded_capture_requires_both_binary_pipes() -> None:
    process = subprocess.Popen(
        [sys.executable, "-c", "import time;time.sleep(1)"],
        start_new_session=True,
    )

    with pytest.raises(InvalidSnapshotError, match=r"shell error \[io-failed\]"):
        shell_out._communicate_bounded(  # noqa: SLF001 - boundary failure proof
            process,
            tool="fake_snapshot_tool",
        )

    process.wait(timeout=1)


def test_shell_out_timeout_terminates_direct_child(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shell_out, "SHELL_OUT_TIMEOUT_SECONDS", 0.05)

    with pytest.raises(InvalidSnapshotError, match=r"shell error \[timeout\]"):
        _run_python(monkeypatch, "import time;time.sleep(5)")


@pytest.mark.skipif(os.name != "posix", reason="process-group assertion is POSIX-specific")
def test_shell_out_timeout_terminates_descendant_process_group(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pid_file = tmp_path / "descendant.pid"
    parent_code = (
        "import subprocess,sys,time;from pathlib import Path;"
        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],"
        "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);"
        f"Path({str(pid_file)!r}).write_text(str(p.pid));time.sleep(60)"
    )
    # The deadline starts when the descendant runs, however slow the machine is.
    monkeypatch.setattr(shell_out.subprocess, "Popen", popen_after(pid_file))
    monkeypatch.setattr(shell_out, "SHELL_OUT_TIMEOUT_SECONDS", 0.05)

    with pytest.raises(InvalidSnapshotError, match=r"shell error \[timeout\]"):
        _run_python(monkeypatch, parent_code)

    pid = int(pid_file.read_text())
    try:
        assert_process_gone(pid)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def test_shell_out_invalid_utf8_is_value_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(InvalidSnapshotError) as raised:
        _run_python(monkeypatch, "import os;os.write(1, b'\\xff')")

    assert "shell error [invalid-encoding]" in str(raised.value)
    _assert_private_values_absent(str(raised.value))


def test_windows_process_options_create_a_child_group() -> None:
    options = shell_out._popen_options("nt")  # noqa: SLF001
    assert options["creationflags"] == 0x00000200
    assert "start_new_session" not in options


def test_process_tree_cleanup_falls_back_to_direct_kill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Process:
        pid = 123
        killed = False

        def poll(self):
            return None

        def kill(self):
            self.killed = True

    process = _Process()
    monkeypatch.setattr(shell_out.os, "name", "posix")
    monkeypatch.setattr(
        shell_out.os,
        "killpg",
        lambda *_args: (_ for _ in ()).throw(ProcessLookupError()),
    )

    shell_out._terminate_process_tree(process)  # type: ignore[arg-type]  # noqa: SLF001

    assert process.killed is True


def test_non_posix_process_cleanup_kills_direct_child(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Process:
        killed = False

        def poll(self):
            return None

        def kill(self):
            self.killed = True

    process = _Process()
    monkeypatch.setattr(shell_out.os, "name", "nt")

    shell_out._terminate_process_tree(process)  # type: ignore[arg-type]  # noqa: SLF001

    assert process.killed is True


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group cleanup")
def test_deadline_covers_descendant_pipes_after_leader_exit(tmp_path):
    pid_file = tmp_path / "descendant.pid"
    output = tmp_path / "report.html"
    output.write_text("previous report")
    probe = (
        "import sys; from sdr_grader.input import shell_out; "
        f"sys.path.insert(0, {str(Path(__file__).parent)!r}); "
        "from _process_helpers import popen_after; "
        f"shell_out.subprocess.Popen=popen_after({str(pid_file)!r}); "
        "shell_out.SHELL_OUT_TIMEOUT_SECONDS=.2; "
        "shell_out.shutil.which=lambda _:sys.executable; "
        "from sdr_grader.cli import main as cli; "
        "cli.shell_aa=lambda _:shell_out._shell_out('fake', ['-c', sys.argv[1]], flag='--fake'); "
        "sys.exit(cli.main(['--rsid','synthetic','--output',sys.argv[2]]))"
    )
    child = (
        "import subprocess,sys; from pathlib import Path; "
        "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)']); "
        f"Path({str(pid_file)!r}).write_text(str(p.pid))"
    )
    pid = None
    try:
        result = subprocess.run(
            [sys.executable, "-c", probe, child, str(output)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        pid = int(pid_file.read_text())
        assert result.returncode == 1
        assert "shell error [timeout]" in result.stderr
        assert "Traceback" not in result.stderr
        assert output.read_text() == "previous report"
        assert_process_gone(pid)
    finally:
        if pid is None and pid_file.exists():
            pid = int(pid_file.read_text())
        if pid is not None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


def test_child_stdin_is_devnull():
    for name in ("posix", "nt"):
        assert shell_out._popen_options(name)["stdin"] is subprocess.DEVNULL  # noqa: SLF001


def _kill_pid_file(pid_file: Path) -> int | None:
    if not pid_file.exists() or not pid_file.read_text():
        return None
    pid = int(pid_file.read_text())
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGKILL)
    return pid


@pytest.mark.skipif(os.name != "posix", reason="POSIX session semantics")
def test_timeout_reported_before_pipe_failure(monkeypatch, tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    # The deadline starts when the grandchild holds the pipes, however slow the
    # machine is.
    monkeypatch.setattr(shell_out.subprocess, "Popen", popen_after(pid_file))
    monkeypatch.setattr(shell_out, "SHELL_OUT_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(shell_out, "_READER_JOIN_SECONDS", 0.1)
    code = (
        "import subprocess,sys,time; from pathlib import Path; "
        "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)'],"
        "start_new_session=True); "
        f"Path({str(pid_file)!r}).write_text(str(p.pid)); time.sleep(20)"
    )
    try:
        with pytest.raises(InvalidSnapshotError) as raised:
            _run_python(monkeypatch, code)
        assert "[timeout]" in str(raised.value)
        assert pid_file.exists()
    finally:
        _kill_pid_file(pid_file)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group cleanup")
def test_background_helper_after_exit_fails_fast(monkeypatch, tmp_path):
    pid_file = tmp_path / "helper.pid"
    monkeypatch.setattr(shell_out, "SHELL_OUT_TIMEOUT_SECONDS", 30)
    monkeypatch.setattr(shell_out, "_POST_EXIT_PIPE_GRACE_SECONDS", 0.3)
    code = (
        "import subprocess,sys; from pathlib import Path; "
        "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)']); "
        f"Path({str(pid_file)!r}).write_text(str(p.pid))"
    )
    started = time.monotonic()
    pid = None
    try:
        with pytest.raises(InvalidSnapshotError) as raised:
            _run_python(monkeypatch, code)
        elapsed = time.monotonic() - started
        pid = int(pid_file.read_text())
        assert "[io-failed]" in str(raised.value)
        assert "kept output pipes open after exit" in str(raised.value)
        assert elapsed < 5
        assert_process_gone(pid)
    finally:
        _kill_pid_file(pid_file)


def test_shell_numeric_conversion_is_controlled(monkeypatch):
    with pytest.raises(InvalidSnapshotError, match=r"shell error \[invalid-json\]") as raised:
        _run_python(monkeypatch, "print('{\"PRIVATE\":' + '9' * 5000 + '}')")
    assert "PRIVATE" not in str(raised.value)


@pytest.mark.parametrize(
    ("shell", "flag"),
    [(shell_out.shell_cja, "--dataview"), (shell_out.shell_aa, "--rsid")],
)
@pytest.mark.parametrize("identifier", ["", "--help", "-x", "--output=/tmp/x"])
def test_shell_out_rejects_option_like_or_empty_ids_before_spawning(
    monkeypatch: pytest.MonkeyPatch, shell, flag: str, identifier: str
) -> None:
    def _no_spawn(*_args, **_kwargs):
        raise AssertionError("the upstream tool must not be started")

    monkeypatch.setattr(shell_out.shutil, "which", lambda _tool: sys.executable)
    monkeypatch.setattr(shell_out.subprocess, "Popen", _no_spawn)

    with pytest.raises(InvalidSnapshotError) as exc_info:
        shell(identifier)

    assert (
        str(exc_info.value)
        == f"{flag} requires an ID that is not empty and does not start with '-'"
    )


# ---------------------------------------------------------------------------
# The generator's notice lines
# ---------------------------------------------------------------------------

# The two notice forms of the generators. cja_auto_sdr 3.14.0 prints
# "Notice [code]: text". aa_auto_sdr 1.26.0 prints "notice: text".
CJA_NOTICE = (
    "Notice [partial_source_skipped]: The environment variables set some credential "
    "fields and not SECRET, so they were skipped. Release 3.15 will stop with an error."
)
AA_NOTICE = (
    "notice: config.json set some credential fields and not scopes, so this source "
    "was skipped. Release 1.27.0 will stop with an error in this situation."
)
# The error line of a credential lookup that stops, as cja_auto_sdr 3.15.0 and
# aa_auto_sdr 1.27.0 print it (adobe-credentials-v1, "Lines on stderr").
CJA_ERROR = (
    "Error [partial_source]: The credential in the environment variables is missing: "
    "SECRET, SCOPES. A credential needs org_id, client_id, secret and scopes, and all "
    "four come from one source."
)
AA_ERROR = (
    "Error [no_credential]: No credentials found. Set ORG_ID/CLIENT_ID/SECRET/SCOPES env "
    "vars, create a profile (--profile-add), or place a config.json in the working directory."
)
SUPPRESSED_LINE = "warning [shell-child-diagnostics]: fake_snapshot_tool emitted diagnostics; content suppressed\n"


def _write_stderr(text: str) -> str:
    return f"import sys;sys.stderr.write({text!r});sys.stderr.flush();"


def test_notice_lines_pass_when_the_child_succeeds(monkeypatch, capsys) -> None:
    stderr = (
        f"{STDERR_CANARY} starting\n{CJA_NOTICE}\n{PATH_CANARY}\n{AA_NOTICE}\r\n{CONTROL_CANARY}\n"
    )
    snapshot, _source = _run_python(
        monkeypatch,
        _write_stderr(stderr) + "import json;print(json.dumps({}))",
    )

    assert snapshot == {}
    err = capsys.readouterr().err
    assert err == f"{CJA_NOTICE}\n{AA_NOTICE}\n{SUPPRESSED_LINE}"
    _assert_private_values_absent(err)


def test_notice_lines_pass_when_the_child_fails(monkeypatch, capsys) -> None:
    stderr = f"{STDERR_CANARY}\n{CJA_NOTICE}\nTraceback: {PATH_CANARY}\n"

    with pytest.raises(InvalidSnapshotError) as raised:
        _run_python(monkeypatch, _write_stderr(stderr) + "sys.exit(7)")

    assert "shell error [child-exit]" in str(raised.value)
    err = capsys.readouterr().err
    assert err == f"{CJA_NOTICE}\n"
    _assert_private_values_absent(err + str(raised.value))


def test_notice_lines_pass_when_the_child_output_is_too_long(monkeypatch, capsys) -> None:
    monkeypatch.setattr(shell_out, "MAX_STDERR_BYTES", 1024)
    stderr = f"{CJA_NOTICE}\n" + STDERR_CANARY * 200

    with pytest.raises(InvalidSnapshotError, match=r"shell error \[output-limit\]"):
        _run_python(monkeypatch, _write_stderr(stderr) + "import time;time.sleep(1)")

    err = capsys.readouterr().err
    assert err == f"{CJA_NOTICE}\n"


def test_error_lines_pass_when_the_child_fails(monkeypatch, capsys) -> None:
    stderr = f"{STDERR_CANARY}\n{CJA_ERROR}\nTraceback: {PATH_CANARY}\n{AA_ERROR}\r\n"

    with pytest.raises(InvalidSnapshotError) as raised:
        _run_python(monkeypatch, _write_stderr(stderr) + "sys.exit(1)")

    assert "shell error [child-exit]" in str(raised.value)
    err = capsys.readouterr().err
    assert err == f"{CJA_ERROR}\n{AA_ERROR}\n"
    _assert_private_values_absent(err + str(raised.value))


def test_notice_and_error_lines_pass_in_the_order_the_child_printed_them(
    monkeypatch, capsys
) -> None:
    stderr = f"{CJA_NOTICE}\n{STDERR_CANARY}\n{CJA_ERROR}\n{AA_NOTICE}\n{CJA_ERROR}\n"

    with pytest.raises(InvalidSnapshotError):
        _run_python(monkeypatch, _write_stderr(stderr) + "sys.exit(1)")

    assert capsys.readouterr().err == f"{CJA_NOTICE}\n{CJA_ERROR}\n{AA_NOTICE}\n"


def test_error_lines_lose_control_characters_and_escape_sequences(monkeypatch, capsys) -> None:
    line = "Error [profile_not_found]: Profile \x1b[31mclient\x1b[0m-a\x07 not found\x9b2J"

    with pytest.raises(InvalidSnapshotError):
        _run_python(monkeypatch, _write_stderr(line + "\n") + "sys.exit(1)")

    assert capsys.readouterr().err == "Error [profile_not_found]: Profile client-a not found2J\n"


@pytest.mark.parametrize(
    "line",
    [
        "Notice [Partial]: a code in upper case",
        "Error [Partial_source]: a code in upper case",
        "Error [partial-source]: a code with a hyphen",
        "Error []: no code",
        "Error [no_credential] no colon",
        "Error: no code",
        "error: a lower case error",
        "ERROR [no_credential]: upper case",
        " Error [no_credential]: a leading space",
        "\x1b[1mError [no_credential]: an escape sequence first",
        "Error [no_credential]: \x1b[2K\x07",
        '{"level": "ERROR", "code": "no_credential", "message": "No credential"}',
        "Notice [partial-source]: a code with a hyphen",
        "Notice []: no code",
        "Notice [code] no colon",
        " Notice [partial_source_skipped]: a leading space",
        "\x1b[1mNotice [partial_source_skipped]: an escape sequence first",
        "xNotice [partial_source_skipped]: text before the notice",
        "NOTICE: Both environment variables AND config file detected",
        "Notice: no code",
        "Warning [file_readable_by_others]: a warning is not a notice",
        "warning: a warning is not a notice",
        "notice:no space",
        "Notice [mixed_sources]: \x1b[2K\x07",
        '{"level": "WARNING", "kind": "notice", "code": "partial_source_skipped"}',
    ],
)
def test_lines_that_are_not_notice_lines_stay_hidden(monkeypatch, capsys, line) -> None:
    _run_python(monkeypatch, _write_stderr(line + "\n") + "print('{}')")

    assert capsys.readouterr().err == SUPPRESSED_LINE


def test_a_secret_in_a_line_that_is_not_a_notice_stays_hidden(monkeypatch, capsys) -> None:
    fixtures = Path(__file__).parent / "standard_cases" / "fixtures.json"
    secret = json.loads(fixtures.read_text(encoding="utf-8"))["credentials"]["A"]["secret"]
    stderr = (
        f"ERROR sign-in failed with client_secret={secret}\n"
        f"{CJA_NOTICE}\n"
        f"Notice [partial_source_skipped] {secret}\n"
        f"Error [no_credential] {secret}\n"
        f"secret: {secret}\n"
    )

    with pytest.raises(InvalidSnapshotError):
        _run_python(monkeypatch, _write_stderr(stderr) + "sys.exit(1)")

    err = capsys.readouterr().err
    assert err == f"{CJA_NOTICE}\n"
    assert secret not in err
    windows = {secret[index : index + 4] for index in range(len(secret) - 3)}
    assert not any(window in err.replace(CJA_NOTICE, "") for window in windows)


def test_notice_lines_lose_control_characters_and_escape_sequences(monkeypatch, capsys) -> None:
    line = (
        "Notice [mixed_sources]: \x1b[31mred\x1b[0m \x1b]8;;file:///x\x07link\x1b]8;;\x07 "
        "bell\x07 back\x08 cr\rnul\x00 c1\x9b2J bidi‮ end next"
    )
    _run_python(monkeypatch, _write_stderr(line + "\n") + "print('{}')")

    err = capsys.readouterr().err
    assert err == (
        "Notice [mixed_sources]: red link bell back crnul c12J bidi endnext\n" + SUPPRESSED_LINE
    )


def test_each_distinct_notice_line_is_printed_once(monkeypatch, capsys) -> None:
    stderr = f"{CJA_NOTICE}\n{AA_NOTICE}\n{CJA_NOTICE}\n{CJA_NOTICE}\x07\n{AA_NOTICE}\n"
    _run_python(monkeypatch, _write_stderr(stderr) + "print('{}')")

    assert capsys.readouterr().err == f"{CJA_NOTICE}\n{AA_NOTICE}\n{SUPPRESSED_LINE}"


def test_notice_line_length_and_count_are_limited(monkeypatch, capsys) -> None:
    long_line = "Notice [mixed_sources]: " + "y" * 5000
    many = "".join(
        f"Notice [mixed_sources]: line {number}\n"
        for number in range(shell_out.MAX_CHILD_NOTICE_LINES + 5)
    )
    _run_python(monkeypatch, _write_stderr(long_line + "\n" + many) + "print('{}')")

    lines = capsys.readouterr().err.splitlines()
    limit = shell_out.MAX_CHILD_NOTICE_LINES
    assert lines[0] == long_line[: shell_out.MAX_CHILD_NOTICE_CHARS] + "..."
    assert lines[1:limit] == [f"Notice [mixed_sources]: line {n}" for n in range(limit - 1)]
    assert lines[limit:] == [
        "warning [shell-child-notices]: fake_snapshot_tool printed more notice and error "
        "lines; 6 not shown",
        SUPPRESSED_LINE.rstrip("\n"),
    ]


def test_notice_limits_are_above_real_notices() -> None:
    # A real notice is one sentence or three, with at most one file path, and
    # a generator has fewer than ten notice codes.
    assert shell_out.MAX_CHILD_NOTICE_CHARS >= 2000
    assert shell_out.MAX_CHILD_NOTICE_LINES >= 20
