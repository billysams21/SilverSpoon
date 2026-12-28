"""Standalone, Qt-free checks for history recovery."""
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from queue_history import read_tasks, write_tasks


class Task:
    def __init__(self, row):
        self.folder = row["folder_name"]
        self.row = row

    def to_dict(self):
        return self.row


def test_recovery():
    with tempfile.TemporaryDirectory() as home:
        path = Path(home) / "history.json"
        row = dict(link="https://example.invalid/a", base_save_dir=home, status="Paused")
        first, last = dict(row, folder_name="a"), dict(row, folder_name="b")
        path.write_text(json.dumps([first, row, None, dict(first, total_bytes="bad"), last]))
        tasks = read_tasks(path, Task)
        assert [t.folder for t in tasks] == ["a", "b"]
        write_tasks(path, tasks)
        assert json.loads(path.read_text()) == [first, last]
        path.write_text("{")
        assert read_tasks(path, Task) == []


def test_failed_save():
    with tempfile.TemporaryDirectory() as home:
        path = Path(home) / "history.json"
        path.write_text("[{}]")
        with patch("queue_history.os.replace", side_effect=OSError):
            try:
                write_tasks(path, [])
            except OSError:
                pass
            else:
                raise AssertionError("Expected failed replace")
        assert path.read_text() == "[{}]" and list(path.parent.iterdir()) == [path]


if __name__ == "__main__":
    for test in (test_recovery, test_failed_save):
        test()
        print("ok", test.__name__)
