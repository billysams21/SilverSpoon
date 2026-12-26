"""Headless tests for SilverSpoon lifetime statistics and backup files.

Run: python test_user_stats.py
"""
import json
import os
import tempfile

import user_stats as S


def test_empty_and_normalize():
    assert S.normalize_stats(None) == S.empty_stats()
    raw = {
        "total_downloaded_bytes": "1234",
        "completed_downloads": -5,
        "first_download_at": "not-a-number",
        "last_download_at": 99,
        "ignored": True,
    }
    normalized = S.normalize_stats(raw)
    assert normalized == {
        "total_downloaded_bytes": 1234,
        "completed_downloads": 0,
        "first_download_at": 0.0,
        "last_download_at": 99.0,
    }, normalized


def test_record_completed_accumulates():
    stats = S.empty_stats()
    stats = S.record_completed(stats, 1000, timestamp=100)
    stats = S.record_completed(stats, 2000, timestamp=200)
    assert stats["total_downloaded_bytes"] == 3000
    assert stats["completed_downloads"] == 2
    assert stats["first_download_at"] == 100.0
    assert stats["last_download_at"] == 200.0


def test_seed_from_existing_history():
    stats = S.empty_stats()
    stats = S.seed_from_completed(stats, [(100, 10), (250, 20)])
    assert stats["total_downloaded_bytes"] == 350
    assert stats["completed_downloads"] == 2
    assert stats["first_download_at"] == 10.0
    assert stats["last_download_at"] == 20.0


def test_save_load_roundtrip_and_missing_file():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "stats.json")
        assert S.load_stats(path) == S.empty_stats()
        stats = S.record_completed(S.empty_stats(), 4096, timestamp=123)
        assert S.save_stats(stats, path) is True
        assert S.load_stats(path) == stats
        with open(path, "r", encoding="utf-8") as f:
            assert json.load(f)["total_downloaded_bytes"] == 4096


def test_corrupt_stats_file_is_ignored():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "stats.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write("{not json")
        assert S.load_stats(path) == S.empty_stats()


def test_backup_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "backup.json")
        settings = {"theme": "Dark", "max_workers": 4}
        stats = S.record_completed(S.empty_stats(), 999, timestamp=55)
        S.write_backup(path, settings, stats, app_version="v1.6.0")
        got_settings, got_stats = S.read_backup(path)
        assert got_settings == settings
        assert got_stats == stats


def test_backup_uses_silverspoon_format():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "backup.json")
        S.write_backup(path, {"theme": "Dark"}, S.empty_stats())
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        assert raw["format"] == "silverspoon-state-backup"
        assert raw["version"] == 1
        # No temporary files are left behind by the atomic write.
        assert os.listdir(tmp) == ["backup.json"]


def test_invalid_backup_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        for payload in (
            [],
            {"format": "something-else", "settings": {}},
            {"format": S.BACKUP_FORMAT, "version": 999, "settings": {}},
            {"format": S.BACKUP_FORMAT, "version": 1, "settings": "nope"},
        ):
            path = os.path.join(tmp, "bad.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            try:
                S.read_backup(path)
            except ValueError:
                pass
            else:
                raise AssertionError(f"expected ValueError for {payload!r}")


def test_missing_backup_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        try:
            S.read_backup(os.path.join(tmp, "missing.json"))
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError for a missing backup")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\n{len(tests)} passed")
