"""Run with the desktop dependencies: python tests/test_batch_paths.py"""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_batch_paths():
    with tempfile.TemporaryDirectory() as home:
        os.environ.update(HOME=home, USERPROFILE=home, QT_QPA_PLATFORM="offscreen",
                          XDG_CONFIG_HOME=home, XDG_CACHE_HOME=home)
        import pyqt_downloader as app
        qt = app.QApplication([])
        app.apply_theme(qt, "Dark")
        app.save_settings(dict(app.load_settings(), show_warning_dialog=False))
        with patch.object(app.MainWindow, "download_manager"), patch.object(
                app.MainWindow, "_refresh_wake_task"):
            win = app.MainWindow()
        win.timer.stop()
        win.sched_timer.stop()
        for i, (folder, filename) in enumerate([
                ("Downloads", "Coast.zip"), ("Downloads", "Forest.zip"), ("Backup", "Lakes.zip")]):
            task = app.DownloadTask("https://example.invalid/" + filename,
                                    os.path.join(home, folder), "Photos")
            task.status = "Completed" if i < 2 else "Paused"
            task.total_bytes = (i + 1) * 104857600
            task.downloaded_bytes = task.total_bytes if i < 2 else 0
            task.progress = 100 if i < 2 else 0
            win.add_task_to_ui(task)
        win.update_ui()
        first, second, third = win.tasks
        assert first.tree_item.parent() is second.tree_item.parent()
        assert first.tree_item.parent() is not third.tree_item.parent()
        assert first.tree_item.parent().text(0) != third.tree_item.parent().text(0)
        with patch.object(app.threading, "Thread") as thread:
            win.check_extraction()
            assert thread.call_args.kwargs["args"][0] == [first, second]
            assert win.extracted_folders == {first.save_dir}
            with patch.object(win, "get_selected_tasks", return_value=[second]), \
                    patch.object(win, "_already_extracted", return_value=False):
                win.manual_extract_selected()
                assert thread.call_args.kwargs["args"][0] == [first, second]
        app.save_history(win.tasks)
        win.tree.clear()
        win.tasks.clear()
        win.load_tasks_from_history()
        assert win.tree.topLevelItemCount() == 2
        assert not win.tree.topLevelItem(0).isExpanded()
        assert win.tree.topLevelItem(1).isExpanded()
        win.dl_session.close()


if __name__ == "__main__":
    test_batch_paths()
    print("ok test_batch_paths")
