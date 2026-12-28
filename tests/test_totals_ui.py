"""Run with desktop dependencies: python tests/test_totals_ui.py"""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_worker_totals():
    with tempfile.TemporaryDirectory() as home:
        os.environ.update(HOME=home, USERPROFILE=home, QT_QPA_PLATFORM="offscreen",
                          XDG_CONFIG_HOME=home, XDG_CACHE_HOME=home)
        import pyqt_downloader as app

        qt = app.QApplication([])
        app.save_settings(dict(app.load_settings(), show_warning_dialog=False, max_connections=1))
        with patch.object(app.MainWindow, "download_manager"), patch.object(
                app.MainWindow, "_refresh_wake_task"):
            win = app.MainWindow()
        win.timer.stop()
        win.sched_timer.stop()
        demo = app.DownloadTask("https://example.invalid/file.zip", home, "folder")
        win.add_task_to_ui(demo)
        path = Path(demo.filepath)
        path.parent.mkdir()
        path.write_bytes(b"abc")
        from io import BytesIO
        response = BytesIO(b"de")
        response.status = 206
        response.headers = {"Content-Range": "bytes 3-4/5"}
        with patch("urllib.request.urlopen", return_value=response):
            win.download_worker(demo)
        assert demo.status == "Completed" and path.read_bytes() == b"abcde"
        win.update_ui()
        win.update_ui()
        win.clear_finished()
        assert not win.tasks and win.download_totals.snapshot() == (1, 5, True)
        demo.is_update = True
        path.unlink()
        response = BytesIO(b"update")
        response.status = 200
        response.headers = {"Content-Length": "6"}
        with patch("urllib.request.urlopen", return_value=response):
            win.download_worker(demo)
        assert demo.status == "Completed"
        assert win.download_totals.snapshot() == (1, 5, True)
        win.dl_session.close()
        qt.quit()


if __name__ == "__main__":
    test_worker_totals()
    print("ok test_worker_totals")
