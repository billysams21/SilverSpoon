"""Read independent queue entries and replace a history file only after writing it."""
import json
import logging
import math
import os
import tempfile


def read_tasks(path, restore):
    try:
        with open(path, encoding="utf-8") as stream:
            rows = json.load(stream)
    except (OSError, ValueError):
        return []
    if not isinstance(rows, list):
        return []

    tasks = []
    for index, row in enumerate(rows):
        try:
            if not isinstance(row, dict):
                raise ValueError
            for key in ("link", "base_save_dir", "status"):
                if not isinstance(row.get(key), str) or not row[key].strip() or "\0" in row[key]:
                    raise ValueError
            for key in ("uid", "filename", "folder_name", "error_message"):
                value = row.get(key, "")
                if not isinstance(value, str) or "\0" in value:
                    raise ValueError
            for key in ("downloaded_bytes", "total_bytes", "progress"):
                value = row.get(key, 0)
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ValueError
            tasks.append(restore(row))
        except (KeyError, ValueError, TypeError, OverflowError):
            # Avoid logging links, file names or exception text from a saved row.
            logging.warning("Skipped invalid queue entry %d", index + 1)
    return tasks


def write_tasks(path, tasks):
    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                      dir=os.path.dirname(path))
    try:
        with tmp:
            json.dump([task.to_dict() for task in tasks], tmp, indent=4)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    except Exception:
        os.unlink(tmp.name)
        raise
