"""Headless checks for one-by-one extraction. Run: python test_stepwise.py

Split-set extraction needs unrar on PATH; those tests are skipped without it.
"""
import os
import sys
import tempfile
import threading
import zipfile
import zlib

import stepwise as S

UNRAR = S.find_unrar()


# --- a minimal RAR5 writer (stored, split), so no rar binary is needed ---

def vint(n):
    out = b""
    while n > 127:
        out += bytes([n & 127 | 128])
        n >>= 7
    return out + bytes([n])


def block(body):
    raw = vint(len(body)) + body
    return zlib.crc32(raw).to_bytes(4, "little") + raw


def make_set(folder, base, files, volume):
    volumes, room = [b""], volume
    for name, data in files:
        pos, first, last = 0, True, False
        while not last:
            if not room:
                volumes.append(b"")
                room = volume
            piece = data[pos:pos + room]
            pos += len(piece)
            room -= len(piece)
            last = pos == len(data)
            flags = 2 | (0 if first else 8) | (0 if last else 16)
            crc = zlib.crc32(data if last else piece).to_bytes(4, "little")
            volumes[-1] += block(
                vint(2) + vint(flags) + vint(len(piece)) + vint(4) + vint(len(data))
                + vint(0o100644) + crc + vint(0) + vint(1) + vint(len(name)) + name.encode()) + piece
            first = False
    paths = []
    for i, content in enumerate(volumes):
        path = os.path.join(folder, f"{base}.part{i + 1}.rar")
        number = vint(1) if i == 0 else vint(3) + vint(i)
        more = vint(0 if i == len(volumes) - 1 else 1)
        with open(path, "wb") as f:
            f.write(b"Rar!\x1a\x07\x01\x00" + block(vint(1) + vint(0) + number)
                    + content + block(vint(5) + vint(0) + more))
        paths.append(path)
    return paths


class Task:
    def __init__(self, folder, filename, status="Pending"):
        self.save_dir, self.filename = folder, filename
        self.filepath = os.path.join(folder, filename)
        self.status = status
        self.stepwise = False
        self.error_message = ""
        self.extract_progress = None
        self.cancel_flag = False
        self.retry_count = self.downloaded_bytes = self.total_bytes = 0
        self.progress = 0.0


FILES = [("big.bin", os.urandom(250_000)), ("b.bin", os.urandom(90_000)), ("c.txt", b"hi")]


def run_queue(runner, tasks, source, limit=100):
    """Play the app's part: 'download' by copying from source. Returns the log
    and the most archives that were on disk at any one time."""
    log, most = [], 0
    for _ in range(limit):
        action = runner.next_action(tasks)
        if not action:
            break
        kind, task = action
        log.append((kind, task.filename))
        if kind == "download":
            with open(os.path.join(source, task.filename), "rb") as f:
                data = f.read()
            with open(task.filepath, "wb") as f:
                f.write(data)
            task.total_bytes = len(data)
            task.stepwise, task.status = True, "Completed"
        else:
            task.status = "Extracting..."
            runner.extract(task)
        archives = [n for n in os.listdir(task.save_dir) if n.endswith((".rar", ".zip"))]
        most = max(most, len(archives))
    return log, most


def dirs():
    d = tempfile.TemporaryDirectory()
    src, dst = os.path.join(d.name, "src"), os.path.join(d.name, "dst")
    os.makedirs(src)
    os.makedirs(dst)
    return d, src, dst


def check_output(dst):
    for name, data in FILES:
        with open(os.path.join(dst, name), "rb") as f:
            assert f.read() == data, name


def runner(**kw):
    return S.StepRunner(tools=lambda: (UNRAR, None), **kw)


def test_zips_run_strictly_one_at_a_time():
    d, src, dst = dirs()
    with d:
        for n in "ab":
            with zipfile.ZipFile(os.path.join(src, n + ".zip"), "w") as z:
                z.writestr(n + ".txt", n)
        tasks = [Task(dst, "a.zip"), Task(dst, "b.zip")]
        log, most = run_queue(runner(), tasks, src)
        assert log == [("download", "a.zip"), ("extract", "a.zip"),
                       ("download", "b.zip"), ("extract", "b.zip")], log
        assert most == 1
        assert sorted(os.listdir(dst)) == ["a.txt", "b.txt"]
        assert [t.status for t in tasks] == ["Extracted"] * 2


def test_nothing_starts_while_busy():
    r = runner()
    for status in S.ACTIVE:
        assert r.next_action([Task("/x", "a.zip", status), Task("/x", "b.zip")]) is None, status


def test_archives_not_downloaded_in_this_mode_are_left_alone():
    assert runner().next_action([Task("/x", "old.zip", "Completed")]) is None


def test_updates_are_never_extracted():
    t = Task("/x", "SilverSpoon-windows.zip", "Completed")
    t.stepwise = t.is_update = True
    assert runner().next_action([t]) is None


def test_other_files_download_without_extraction():
    d, src, dst = dirs()
    with d:
        with open(os.path.join(src, "readme.pdf"), "wb") as f:
            f.write(b"x")
        t = Task(dst, "readme.pdf")
        assert run_queue(runner(), [t], src)[0] == [("download", "readme.pdf")]
        assert t.status == "Completed" and os.path.exists(t.filepath)


def test_broken_archive_is_kept_or_refetched():
    d, src, dst = dirs()
    with d:
        for name in ("bad.zip", "page.rar"):
            with open(os.path.join(src, name), "wb") as f:
                f.write(b"<html>error</html>")
        bad, page = Task(dst, "bad.zip"), Task(dst, "page.rar")
        run_queue(runner(), [bad, page], src)
        assert bad.status == "Extract Error" and os.path.exists(bad.filepath)
        assert page.status == "Extract Error" and not os.path.exists(page.filepath)
        assert "not a RAR" in page.error_message


def test_set_waits_for_the_part_it_needs():
    r = runner()
    first, second = Task("/x", "g.part1.rar", "Paused"), Task("/x", "g.part2.rar")
    assert r.next_action([first, second]) is None
    assert second.status == "Pending" and "part 1" in second.error_message
    alone = Task("/x", "h.part2.rar")
    assert r.next_action([alone]) is None and alone.status == "Extract Error"


def test_interrupted_set_is_reported_before_downloading_more():
    done, rest = Task("/x", "g.part1.rar", "Extracted"), Task("/x", "g.part2.rar")
    assert runner().next_action([done, rest]) is None
    assert rest.status == "Extract Error" and "Force Redownload" in rest.error_message


def test_check_rar_catches_damage():
    d, src, _ = dirs()
    with d:
        for path in make_set(src, "g", FILES, 100_000):
            S.check_rar(path)
            with open(path, "rb") as f:
                good = f.read()
            for bad in (good[:-10], good[:20]):
                with open(path, "wb") as f:
                    f.write(bad)
                try:
                    S.check_rar(path)
                    raise AssertionError("damage not noticed")
                except S.BadVolume:
                    pass
        first = make_set(src, "g", FILES, 100_000)[0]
        with open(first, "r+b") as f:
            f.seek(5000)
            f.write(b"damaged!")
        try:
            S.check_rar(first)
            raise AssertionError("damage not noticed")
        except S.BadVolume:
            pass


def test_split_set_keeps_one_part_on_disk():
    d, src, dst = dirs()
    with d:
        names = [os.path.basename(p) for p in make_set(src, "g", FILES, 30_000)]
        assert len(names) == 12  # crosses part9 -> part10
        tasks = [Task(dst, n) for n in reversed(names)]  # queue order doesn't matter
        r = runner()
        log, most = run_queue(r, tasks, src)
        assert log == [(k, n) for n in names for k in ("download", "extract")], log
        assert most == 1
        check_output(dst)
        assert len(os.listdir(dst)) == len(FILES)
        assert all(t.status == "Extracted" for t in tasks) and not r.sessions


def test_damaged_part_is_refetched_without_losing_the_set():
    d, src, dst = dirs()
    with d:
        paths = make_set(src, "g", FILES, 100_000)
        with open(paths[1], "rb") as f:
            good = f.read()
        with open(paths[1], "wb") as f:
            f.write(good[:-500])
        tasks = [Task(dst, os.path.basename(p)) for p in paths]
        r = runner()
        run_queue(r, tasks, src)
        assert [t.status for t in tasks][:3] == ["Extracted", "Extract Error", "Pending"]
        assert r.open_sets() == ["g"]
        with open(paths[1], "wb") as f:
            f.write(good)
        tasks[1].status = "Pending"  # Retry
        run_queue(r, tasks, src)
        check_output(dst)


def test_full_disk_can_be_retried_without_downloading_again():
    d, src, dst = dirs()
    with d:
        tasks = [Task(dst, os.path.basename(p)) for p in make_set(src, "g", FILES, 100_000)]
        r = runner()
        real, calls = S._check_space, []

        def full(path, dest):
            calls.append(path)
            if len(calls) == 2:
                raise S.DiskFull("full")
        S._check_space = full
        try:
            run_queue(r, tasks, src)
            assert tasks[1].status == "Extract Error (Disk full)" and os.path.exists(tasks[1].filepath)
            tasks[1].status = "Pending"  # Retry
            log, _ = run_queue(r, tasks, src)
        finally:
            S._check_space = real
        assert log[0] == ("extract", tasks[1].filename), log
        check_output(dst)


def test_second_mirror_of_an_extracted_part_is_skipped():
    d, src, dst = dirs()
    with d:
        names = [os.path.basename(p) for p in make_set(src, "g", FILES, 100_000)]
        tasks = [Task(dst, n) for n in names for _ in range(2)]
        log, _ = run_queue(runner(), tasks, src)
        assert len(log) == 2 * len(names), log
        check_output(dst)


def test_close_and_restart_end_unrar():
    d, src, dst = dirs()
    with d:
        paths = make_set(src, "g", FILES, 100_000)
        tasks = [Task(dst, os.path.basename(p)) for p in paths]
        r = runner()
        run_queue(r, tasks[:1], src)
        proc = next(iter(r.sessions.values()))._proc
        assert proc.poll() is None
        r.restart(tasks[2])  # not extracted yet: the set carries on
        assert r.sessions
        r.restart(tasks[0])
        assert not r.sessions and proc.poll() is not None
        for t in tasks:
            t.status = "Pending"
        run_queue(r, tasks, src)
        check_output(dst)


def test_file_unrar_cannot_write_stops_before_the_part_is_deleted():
    d, src, dst = dirs()
    with d:
        os.makedirs(os.path.join(dst, "big.bin", "in the way"))
        tasks = [Task(dst, os.path.basename(p)) for p in make_set(src, "g", FILES, 100_000)]
        run_queue(runner(), tasks, src)
        assert tasks[0].status == "Extract Error" and os.path.exists(tasks[0].filepath)
        assert not any(t.status == "Extracted" for t in tasks)


def test_file_names_that_look_like_messages():
    d, src, dst = dirs()
    with d:
        name = "checksum error [A]bort .bin"
        paths = make_set(src, "g", [(name, FILES[0][1])], 100_000)
        tasks = [Task(dst, os.path.basename(p)) for p in paths]
        run_queue(runner(), tasks, src)
        assert os.listdir(dst) == [name], [t.error_message for t in tasks]


NEEDS_UNRAR = (test_file_unrar_cannot_write_stops_before_the_part_is_deleted,
               test_file_names_that_look_like_messages,
               test_split_set_keeps_one_part_on_disk,
               test_damaged_part_is_refetched_without_losing_the_set,
               test_full_disk_can_be_retried_without_downloading_again,
               test_second_mirror_of_an_extracted_part_is_skipped,
               test_close_and_restart_end_unrar)

if __name__ == "__main__":
    # unrar waiting for an answer must fail the run, not hang it.
    watchdog = threading.Timer(60, lambda: (print("TIMED OUT"), os._exit(1)))
    watchdog.daemon = True
    watchdog.start()
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            if fn in NEEDS_UNRAR and not UNRAR:
                print(f"skip {name} (no unrar)")
                continue
            fn()
            print(f"ok   {name}")
    sys.exit(0)
