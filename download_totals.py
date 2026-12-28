"""Persistent desktop download counters. No file names or links are stored."""
import json
import logging
import os
from pathlib import Path
import tempfile
import threading


class DownloadTotals:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.count = self.size = 0
        self.saved = True
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            count, size = data["completed_downloads"], data["total_downloaded_bytes"]
            if any(type(n) is not int or n < 0 for n in (count, size)):
                raise ValueError
            self.count, self.size = count, size
        except FileNotFoundError:
            pass
        except (OSError, KeyError, ValueError, TypeError):
            logging.warning("Could not read download totals")
            self.saved = False

    def snapshot(self):
        with self.lock:
            return self.count, self.size, self.saved

    def record(self, size):
        # Workers finish concurrently. Saving totals must never fail a download.
        with self.lock:
            self.count += 1
            self.size += size
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent,
                                                 delete=False, encoding="utf-8") as out:
                    tmp = Path(out.name)
                    json.dump({"completed_downloads": self.count,
                               "total_downloaded_bytes": self.size}, out)
                os.replace(tmp, self.path)
                self.saved = True
            except OSError:
                self.saved = False
                logging.warning("Could not save download totals")
                if tmp:
                    try:
                        tmp.unlink()
                    except OSError:
                        pass


def format_size(size):
    for exponent, unit in enumerate(("B", "KiB", "MiB", "GiB", "TiB", "PiB")):
        if size < 1024 ** (exponent + 1) or unit == "PiB":
            return f"{size} B" if not exponent else f"{size / 1024 ** exponent:,.2f} {unit}"
