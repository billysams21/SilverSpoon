"""One-at-a-time mode: download an archive, extract it, delete it, then go on
to the next link.

Standalone archives are simple. Split sets (name.part1.rar, name.part2.rar...)
are one archive cut into pieces, so a single unrar process is kept open for the
whole set: `-vp` makes it pause before every volume, and while it is paused the
volumes it has finished with can be deleted and the next one downloaded.

Kept Qt-free (stdlib only) so it can be unit-tested headlessly.
"""
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import zipfile
import zlib

from extraction import ExtractionCancelled, run_with_progress
from segmented import state_path

_CREATIONFLAGS = 0x08000000 if sys.platform == "win32" else 0
_PART_RE = re.compile(r"^(.*)\.part(\d+)\.rar$", re.IGNORECASE)
_NEXT_VOLUME_RE = re.compile(rb"\[C\]ontinue, \[Q\]uit\s*$")
# Any other question (disk full, write error...) would wait forever.
_QUESTION_RE = re.compile(rb"\[[A-Za-z]\][A-Za-z]+[^\n]*\s$")
# unrar skips a file it can't extract and carries on with the next volume, so
# trouble has to be spotted in its messages before that volume is deleted.
_TROUBLE_RE = re.compile(
    rb"checksum error|CRC failed|corrupt|password|cannot |write error|unexpected end|total errors",
    re.IGNORECASE)
_PROGRESS_PREFIXES = (b"Extracting ", b"Creating ", b"...", b"Insert disk", b"UNRAR ")

ACTIVE = ("Downloading", "Starting...", "Pausing...", "Solving CAPTCHA...",
          "Waiting for you to solve CAPTCHA", "Extracting...")


class StepError(Exception):
    """Extraction failed; the archive is left on disk."""


class DiskFull(StepError):
    """Not enough room. Nothing was touched, so it can simply be retried."""


class BadVolume(StepError):
    """The downloaded file is damaged and has to be downloaded again."""


def find_unrar():
    """Path of unrar, or None. Apps started from Finder don't get Homebrew's
    PATH, so its usual folders are checked too."""
    if sys.platform == "win32":
        for path in (r"C:\Program Files\WinRAR\UnRAR.exe",
                     r"C:\Program Files (x86)\WinRAR\UnRAR.exe"):
            if os.path.exists(path):
                return path
        return shutil.which("unrar")
    search = os.pathsep.join([os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin"])
    return shutil.which("unrar", path=search)


def split_part(filename):
    """("name", 3) for name.part03.rar, or None if it isn't part of a set."""
    m = _PART_RE.match(filename)
    return (m.group(1), int(m.group(2))) if m else None


def is_single_archive(filename):
    return filename.lower().endswith((".rar", ".zip")) and not split_part(filename)


def _read_vint(f):
    value = shift = 0
    while True:
        b = f.read(1)
        if not b or shift > 63:
            raise BadVolume("The archive is cut short.")
        value |= (b[0] & 0x7F) << shift
        shift += 7
        if not b[0] & 0x80:
            return value


def _vint(data, pos):
    value = shift = 0
    while True:
        b = data[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            return value, pos


def check_rar(path):
    """Raise BadVolume if a downloaded .rar is damaged. A bad part has to be
    caught before unrar sees it: a failure halfway through a set would cost all
    the parts that were already deleted. RAR5 only; older archives
    just get their signature checked. Encrypted ones raise StepError."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        magic = f.read(8)
        if not magic.startswith(b"Rar!\x1a\x07"):
            raise BadVolume("The downloaded file is not a RAR archive (the host may have sent an error page).")
        if magic != b"Rar!\x1a\x07\x01\x00":
            return
        while True:
            stored_crc = f.read(4)
            if len(stored_crc) < 4:
                raise BadVolume("The archive is cut short.")
            start = f.tell()
            length = _read_vint(f)
            prefix_len = f.tell() - start
            if length > 2 * 1024 * 1024:
                raise BadVolume("The archive is damaged.")
            f.seek(start)
            raw = f.read(prefix_len + length)
            if len(raw) < prefix_len + length or zlib.crc32(raw) != int.from_bytes(stored_crc, "little"):
                raise BadVolume("The archive is damaged.")
            try:
                kind, pos = _vint(raw, prefix_len)
                flags, pos = _vint(raw, pos)
                extra = data_size = 0
                if flags & 1:
                    extra, pos = _vint(raw, pos)
                if flags & 2:
                    data_size, pos = _vint(raw, pos)
                expected = None
                if kind == 2:
                    expected = _packed_crc(raw, pos, flags, extra)
            except IndexError:
                raise BadVolume("The archive is damaged.") from None
            if kind == 5:
                return
            if kind == 4:
                raise StepError(_PASSWORD)  # encrypted headers
            end = f.tell() + data_size
            if end > size:
                raise BadVolume("The archive is cut short.")
            if expected is not None:
                crc, left = 0, data_size
                while left:
                    chunk = f.read(min(left, 1 << 20))
                    if not chunk:
                        raise BadVolume("The archive is cut short.")
                    crc = zlib.crc32(chunk, crc)
                    left -= len(chunk)
                if crc != expected:
                    raise BadVolume("The archive is damaged (checksum mismatch).")
            f.seek(end)


def _packed_crc(raw, pos, flags, extra):
    """CRC32 of a file's data in this volume, or None if it can't be checked."""
    # Encrypted files have an extra record of type 1.
    at = len(raw) - extra
    while extra and at < len(raw):
        size, at = _vint(raw, at)
        record, _ = _vint(raw, at)
        if record == 1:
            raise StepError(_PASSWORD)
        at += size
    file_flags, pos = _vint(raw, pos)
    _, pos = _vint(raw, pos)  # unpacked size
    _, pos = _vint(raw, pos)  # attributes
    if file_flags & 2:
        pos += 4  # mtime
    if not file_flags & 4:
        return None
    crc = int.from_bytes(raw[pos:pos + 4], "little")
    pos += 4
    method, pos = _vint(raw, pos)
    # A part that continues in the next volume stores the CRC of its own packed
    # data. Otherwise the CRC covers the whole unpacked file, which is the same
    # thing only for a file that is stored uncompressed and entirely in here.
    if flags & 0x10 or (not flags & 8 and not (method >> 7) & 7):
        return crc
    return None


def _check_space(path, dest):
    if shutil.disk_usage(dest).free < os.path.getsize(path):
        raise DiskFull("Not enough free disk space to extract this file. Free some space, then click Retry.")


_PASSWORD = "This archive needs a password, which this mode doesn't support. Extract it yourself."


class SplitSet:
    """One unrar process working through a split archive, a volume at a time."""

    def __init__(self, unrar):
        self.unrar = unrar
        self.next_part = 1
        self._proc = None
        self._out = b""
        self._cond = threading.Condition()
        self._eof = False

    def feed(self, path):
        """Extract the next volume. Returns True once the set is finished, or
        False if unrar wants another volume. Either way it is done with `path`."""
        dest = os.path.dirname(path)
        _check_space(path, dest)
        if self._proc is None:
            # -p- fails instead of asking for a password. -y is left out: it
            # would also answer the next-volume question.
            self._proc = subprocess.Popen(
                [self.unrar, "x", "-o+", "-p-", "-vp", path, dest + os.sep],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, creationflags=_CREATIONFLAGS)
            threading.Thread(target=self._read, daemon=True).start()
        else:
            with self._cond:
                self._out = b""
            try:
                self._proc.stdin.write(b"C\n")
                self._proc.stdin.flush()
            except OSError:
                pass  # it exited; reported below
        finished = self._wait()
        self.next_part += 1
        return finished

    def _read(self):
        while True:
            chunk = self._proc.stdout.read1(4096)
            with self._cond:
                self._out = (self._out + chunk)[-8000:]
                self._eof = not chunk
                self._cond.notify_all()
            if not chunk:
                return

    def _wait(self):
        with self._cond:
            while True:
                # Lines that merely name a file could contain any words.
                lines = self._out.replace(b"\r", b"").split(b"\n")
                if any(_TROUBLE_RE.search(line) for line in lines
                       if not line.startswith(_PROGRESS_PREFIXES)):
                    break
                if self._eof:
                    if self._proc.wait() == 0:
                        return True
                    break
                if _NEXT_VOLUME_RE.search(self._out):
                    return False
                if (not lines[-1].startswith(_PROGRESS_PREFIXES)
                        and _QUESTION_RE.search(lines[-1])):
                    break
                self._cond.wait()
            text = self._out.decode("utf-8", "replace").replace("\x08", "")
        self.close()
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        raise StepError("unrar stopped: " + " ".join(lines[-3:])[-300:])

    def close(self):
        if self._proc and self._proc.poll() is None:
            self._proc.kill()
            self._proc.wait()


def extract_single(path, unrar, seven_zip, on_progress, should_stop):
    """Extract a standalone .rar or .zip next to itself."""
    dest = os.path.dirname(path)
    _check_space(path, dest)
    is_rar = path.lower().endswith(".rar")
    if is_rar:
        check_rar(path)
    if is_rar and unrar:
        cmd = [unrar, "x", "-o+", "-y", "-p-", path, dest + os.sep]
    elif seven_zip:
        cmd = [seven_zip, "x", path, f"-o{dest}", "-y", "-p", "-bsp1", "-bso0"]
    elif is_rar:
        raise StepError("No RAR extractor was found. Install unrar or 7-Zip.")
    else:
        try:
            with zipfile.ZipFile(path) as z:
                names = z.infolist()
                for i, name in enumerate(names):
                    if should_stop():
                        raise ExtractionCancelled()
                    z.extract(name, dest)
                    on_progress((i + 1) * 100 / len(names))
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error) as e:
            raise StepError(f"Could not extract the zip: {e}") from e
        return
    code, output = run_with_progress(cmd, on_progress, should_stop)
    if code != 0:
        lines = [line.strip() for line in output.replace("\x08", "").splitlines() if line.strip()]
        raise StepError(f"The extractor failed (exit code {code}): " + " ".join(lines[-3:])[-300:])


class StepRunner:
    """Decides what the queue does next in one-at-a-time mode.

    Tasks are DownloadTask objects (anything with the same attributes works).
    `tools()` returns (unrar, seven_zip), either of which may be None."""

    def __init__(self, tools, save=lambda: None, auto_retry=lambda: False):
        self.tools = tools
        self.save = save
        self.auto_retry = auto_retry
        self.sessions = {}
        self.finished = set()
        self.lock = threading.RLock()

    @staticmethod
    def handles(task):
        return not getattr(task, "is_update", False) and bool(
            split_part(task.filename) or is_single_archive(task.filename))

    @staticmethod
    def _key(task):
        part = None if getattr(task, "is_update", False) else split_part(task.filename)
        return (task.save_dir, part[0].lower()) if part else None

    def _expected(self, key):
        session = self.sessions.get(key)
        return session.next_part if session else 1

    def _set_tasks(self, tasks, key):
        return [t for t in tasks if self._key(t) == key]

    def _broken(self, tasks, key):
        """True if earlier parts were extracted and deleted, but the unrar
        process that knew about them is gone (app closed, extraction failed)."""
        return key not in self.sessions and any(
            split_part(t.filename)[1] == 1 and t.status == "Extracted"
            and not os.path.exists(t.filepath) for t in self._set_tasks(tasks, key))

    @staticmethod
    def _fail(task, message, status="Extract Error"):
        task.status = status
        task.error_message = message
        task.extract_progress = None

    def open_sets(self):
        """Names of split sets that would be lost if the app closed now."""
        with self.lock:
            return [name for _, name in self.sessions]

    def next_action(self, tasks):
        """("extract", task), ("download", task) or None (busy or nothing to do)."""
        with self.lock:
            tasks = list(tasks)
            if any(t.status in ACTIVE for t in tasks):
                return None
            for task in tasks:
                if task.status == "Completed" and task.stepwise and self._ready(tasks, task):
                    return "extract", task
            for task in tasks:
                if task.status != "Pending":
                    continue
                chosen = self._choose(tasks, task)
                if chosen is None:
                    continue
                if self._on_disk(chosen):
                    # e.g. a retry after the disk was full: only extract again.
                    chosen.stepwise = True
                    chosen.status = "Completed"
                    chosen.progress = 100
                    return self.next_action(tasks)
                return "download", chosen
            return None

    def _ready(self, tasks, task):
        if not self.handles(task):
            return False
        key = self._key(task)
        if key is None:
            return True
        if self._broken(tasks, key):
            self._fail(task, self._interrupted())
            return False
        return split_part(task.filename)[1] == self._expected(key)

    def _choose(self, tasks, task):
        """The task to download when `task` is first in line: for a split set,
        the part unrar needs next. None if that one isn't available."""
        key = self._key(task)
        if key is None:
            return task
        number = split_part(task.filename)[1]
        expected = self._expected(key)
        if key in self.finished or number < expected:
            # A second mirror of a part that has already been extracted.
            task.status = "Extracted"
            task.error_message = ""
            return None
        if self._broken(tasks, key):
            self._fail(task, self._interrupted())
            return None
        wanted = [t for t in self._set_tasks(tasks, key) if split_part(t.filename)[1] == expected]
        for t in wanted:
            if t.status == "Pending":
                return t
        for t in wanted:
            if t.status == "Completed":
                # Downloaded before this mode was switched on.
                t.stepwise = True
                return None
        if wanted:
            task.error_message = f"Waiting for part {expected}, which has to be extracted first."
        else:
            self._fail(task, f"Part {expected} has to be extracted first, but it isn't in the queue. "
                             "Add its link, then click Retry.")
        return None

    @staticmethod
    def _interrupted():
        return ("Extraction of this set was interrupted after its first parts were deleted. "
                "Select every part and click Force Redownload to start it again.")

    @staticmethod
    def _on_disk(task):
        try:
            return (task.total_bytes > 0 and os.path.getsize(task.filepath) == task.total_bytes
                    and not os.path.exists(state_path(task.filepath)))
        except OSError:
            return False

    def extract(self, task):
        """Extract a finished download and delete it. Blocks; run in a thread
        after setting the task's status to "Extracting..."."""
        key = self._key(task)
        try:
            unrar, seven_zip = self.tools()
            if not os.path.exists(task.filepath):
                raise StepError("The downloaded file is missing.")
            if key is None:
                def progress(percent):
                    task.extract_progress = percent
                extract_single(task.filepath, unrar, seven_zip, progress, lambda: task.cancel_flag)
            else:
                if not unrar:
                    raise StepError("Split archives need unrar for this mode. Install it, then click Retry.")
                self._extract_part(task, key, unrar)
            # The contents are out, so a file that can't be deleted (e.g. held
            # open by a virus scanner) isn't an extraction error.
            note = ""
            try:
                os.remove(task.filepath)
            except OSError as e:
                logging.error("Could not delete %s: %s", task.filepath, e)
                note = f"Extracted, but the archive could not be deleted: {e}"
            task.error_message = note
            task.status = "Extracted"
        except ExtractionCancelled:
            task.status = "Extract Cancelled"
        except BadVolume as e:
            self._redownload(task, str(e))
        except Exception as e:
            logging.error("Extraction failed for %s: %s", task.filepath, e)
            self._fail(task, str(e), "Extract Error (Disk full)" if isinstance(e, DiskFull) else "Extract Error")
        finally:
            task.extract_progress = None
            task.cancel_flag = False
            self.save()

    def _extract_part(self, task, key, unrar):
        check_rar(task.filepath)
        with self.lock:
            session = self.sessions.setdefault(key, SplitSet(unrar))
        try:
            done = session.feed(task.filepath)
        except DiskFull:
            if session.next_part == 1:
                self._close(key)
            raise
        except Exception:
            self._close(key)
            raise
        if done:
            self._close(key)
            with self.lock:
                self.finished.add(key)

    def _redownload(self, task, why):
        """The file itself is bad: delete it so that a retry fetches it again."""
        try:
            os.remove(task.filepath)
        except OSError:
            pass
        task.downloaded_bytes = task.total_bytes = 0
        task.progress = 0.0
        if self.auto_retry() and task.retry_count < 3:
            task.retry_count += 1
            task.error_message = ""
            task.status = "Pending"
        else:
            self._fail(task, f"{why} It was deleted; click Retry to download it again.")

    def _close(self, key):
        with self.lock:
            session = self.sessions.pop(key, None)
        if session:
            session.close()

    def restart(self, task):
        """The user asked to download this task again from scratch."""
        key = self._key(task)
        with self.lock:
            self.finished.discard(key)
            if key in self.sessions and split_part(task.filename)[1] < self.sessions[key].next_part:
                self._close(key)

    def drop_missing(self, tasks):
        """Stop extracting sets whose tasks were all deleted from the queue."""
        with self.lock:
            for key in set(self.sessions) - {self._key(t) for t in tasks}:
                self._close(key)

    def close(self):
        with self.lock:
            for key in list(self.sessions):
                self._close(key)
