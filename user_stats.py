"""Lifetime download statistics and portable settings/statistics backups.

Kept Qt-free so the logic can be unit-tested headlessly. The statistics are
cumulative and survive task/file deletion: a completed download adds its full
size to ``total_downloaded_bytes`` once, and the counter is persisted
immediately.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time

BACKUP_FORMAT = "silverspoon-state-backup"
BACKUP_VERSION = 1


def empty_stats():
    return {
        "total_downloaded_bytes": 0,
        "completed_downloads": 0,
        "first_download_at": 0.0,
        "last_download_at": 0.0,
    }


def _non_negative_int(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _timestamp(value):
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0


def normalize_stats(raw):
    raw = raw if isinstance(raw, dict) else {}
    return {
        "total_downloaded_bytes": _non_negative_int(
            raw.get("total_downloaded_bytes", 0)),
        "completed_downloads": _non_negative_int(
            raw.get("completed_downloads", 0)),
        "first_download_at": _timestamp(raw.get("first_download_at", 0.0)),
        "last_download_at": _timestamp(raw.get("last_download_at", 0.0)),
    }


def load_stats(path):
    """Load statistics from ``path``; a missing/corrupt file starts at zero."""
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return normalize_stats(json.load(f))
    except Exception:
        logging.warning("Could not read statistics file %s", path, exc_info=True)
    return empty_stats()


def _atomic_write_json(path, payload):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        prefix=".silverspoon-state-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=4)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


def save_stats(stats, path):
    try:
        _atomic_write_json(path, normalize_stats(stats))
        return True
    except Exception:
        logging.exception("Failed to save statistics to %s", path)
        return False


def record_completed(stats, total_bytes, timestamp=None):
    """Return new stats with one completed download added."""
    result = normalize_stats(stats)
    size = _non_negative_int(total_bytes)
    now = time.time() if timestamp is None else _timestamp(timestamp)
    if now <= 0:
        now = time.time()
    result["total_downloaded_bytes"] += size
    result["completed_downloads"] += 1
    if not result["first_download_at"] or now < result["first_download_at"]:
        result["first_download_at"] = now
    result["last_download_at"] = max(result["last_download_at"], now)
    return result


def seed_from_completed(stats, downloads):
    """Seed stats from ``(bytes, timestamp)`` pairs, e.g. existing history."""
    result = normalize_stats(stats)
    for total_bytes, timestamp in downloads:
        result = record_completed(result, total_bytes, timestamp)
    return result


def build_backup(settings, stats, app_version=None):
    return {
        "format": BACKUP_FORMAT,
        "version": BACKUP_VERSION,
        "app_version": app_version or "",
        "exported_at": time.time(),
        "settings": dict(settings),
        "stats": normalize_stats(stats),
    }


def write_backup(path, settings, stats, app_version=None):
    _atomic_write_json(
        path, build_backup(settings, stats, app_version=app_version))


def read_backup(path):
    """Read and validate a backup, returning ``(settings, stats)``."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except OSError as e:
        raise ValueError(f"Could not read the backup file: {e}") from e
    except json.JSONDecodeError as e:
        raise ValueError("The file is not valid JSON.") from e

    if not isinstance(raw, dict) or raw.get("format") != BACKUP_FORMAT:
        raise ValueError(
            "This is not a SilverSpoon settings and statistics backup.")
    version = raw.get("version")
    if not isinstance(version, int) or version < 1 or version > BACKUP_VERSION:
        raise ValueError(
            "This backup was created by a newer or unsupported version.")
    settings = raw.get("settings")
    if not isinstance(settings, dict):
        raise ValueError("The backup does not contain valid settings.")
    return dict(settings), normalize_stats(raw.get("stats"))
