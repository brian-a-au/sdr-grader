"""A path is a file, is not there, or cannot be judged; the last one is an error."""

import pytest

from sdr_grader.core.paths import entry_mode, is_regular_file


def test_a_file_and_a_folder_are_told_apart(tmp_path):
    file = tmp_path / "a.json"
    file.write_text("{}", encoding="utf-8")
    assert is_regular_file(file)
    assert entry_mode(tmp_path) is not None
    assert not is_regular_file(tmp_path)


def test_nothing_is_at_these_paths(tmp_path):
    (tmp_path / "file").write_text("", encoding="utf-8")
    (tmp_path / "broken").symlink_to(tmp_path / "gone")
    (tmp_path / "loop").symlink_to(tmp_path / "loop")
    for name in ("gone", "file/below", "broken", "loop"):
        assert entry_mode(tmp_path / name) is None, name
        assert not is_regular_file(tmp_path / name), name


def test_a_path_out_of_reach_is_an_error(tmp_path):
    for look in (entry_mode, is_regular_file):
        with pytest.raises(OSError):
            look(tmp_path / ("x" * 300))
