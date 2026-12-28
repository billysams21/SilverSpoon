"""Headless checks for cumulative download totals."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
from unittest.mock import patch

from download_totals import DownloadTotals, format_size


def test_concurrent_completions_and_restart():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "stats.json"
        totals = DownloadTotals(path)
        assert totals.snapshot() == (0, 0, True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(totals.record, range(1, 21)))
        assert DownloadTotals(path).snapshot() == (20, 210, True)
        assert format_size(1023) == "1023 B"
        assert format_size(2**30) == "1.00 GiB"


def test_failed_write_preserves_previous_totals():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "stats.json"
        path.write_text("{")
        totals = DownloadTotals(path)
        assert totals.snapshot() == (0, 0, False)
        totals.record(100)
        with patch("download_totals.os.replace", side_effect=OSError):
            totals.record(200)
        assert totals.snapshot() == (2, 300, False)
        assert DownloadTotals(path).snapshot() == (1, 100, True)
        assert list(path.parent.iterdir()) == [path]
        totals.record(300)
        assert DownloadTotals(path).snapshot() == (3, 600, True)


if __name__ == "__main__":
    for test in (test_concurrent_completions_and_restart, test_failed_write_preserves_previous_totals):
        test()
        print("ok", test.__name__)
