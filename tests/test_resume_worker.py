"""Run with desktop dependencies: python tests/test_resume_worker.py"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self.send_error(405)

    def do_GET(self):
        status, value, body = self.server.response
        self.send_response(status)
        if value:
            self.send_header("Content-Range", value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run(home, url, server):
    import pyqt_downloader as app
    qt = app.QApplication([])
    app.save_settings(dict(app.load_settings(), show_warning_dialog=False,
                           max_connections=1, auto_retry_errors=False))
    with patch.object(app.MainWindow, "download_manager"), patch.object(
            app.MainWindow, "_refresh_wake_task"):
        win = app.MainWindow()
    win.get_direct_link = lambda task: url
    try:
        for link in (url, "https://fuckingfast.co/example#demo.zip"):
            for status, value, body, expected, content in [
                    (416, "bytes */3", b"", "Completed", b"abc"),
                    (416, "bytes */2", b"", "Error", b"abc"),
                    (416, "", b"", "Error", b"abc"),
                    (206, "bytes 2-4/5", b"cde", "Error", b"abc"),
                    (206, "bytes 3-4/5", b"d", "Error", b"abcd"),
                    (206, "bytes 3-4/5", b"de", "Completed", b"abcde"),
                    (200, "", b"fresh", "Completed", b"fresh")]:
                task = app.DownloadTask(link, home, "batch")
                path = Path(task.filepath)
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b"abc")
                server.response = status, value, body
                win.download_worker(task)
                assert task.status == expected, (link, status, value, task.status)
                assert path.read_bytes() == content
    finally:
        win.dl_session.close()
        qt.quit()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        os.environ.update(HOME=home, USERPROFILE=home, QT_QPA_PLATFORM="offscreen",
                          XDG_CONFIG_HOME=home, XDG_CACHE_HOME=home, NO_PROXY="127.0.0.1")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            run(home, f"http://127.0.0.1:{server.server_port}/demo.zip", server)
        finally:
            server.shutdown()
            thread.join()
    print("ok test_resume_worker")
