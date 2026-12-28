"""Run with desktop dependencies: python tests/test_release_page.py"""
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from update_logic import UpdateCheckerThread


def test_platform_updates():
    page = "https://example.invalid/releases/latest"
    asset = {"name": "SilverSpoon-windows.zip", "browser_download_url": page + "/windows.zip"}
    with tempfile.TemporaryDirectory() as home:
        for platform, frozen, assets, expected in (
            ("linux", True, [asset], page),
            ("darwin", True, [asset], page),
            ("win32", False, [asset], page),
            ("win32", True, [], page),
            ("win32", True, [asset], asset["browser_download_url"]),
        ):
            release = dict(tag_name="v2.0.0", html_url=page, assets=assets)
            worker = UpdateCheckerThread("v1.0.0", "example/demo", os.path.join(home, "settings"), force=True)
            results = []
            worker.update_available.connect(lambda version, notes, url: results.append(url))
            with ExitStack() as context:
                context.enter_context(patch.object(sys, "platform", platform))
                if frozen:
                    context.enter_context(patch.object(sys, "frozen", True, create=True))
                context.enter_context(patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(release).encode())))
                worker.run()
            assert results == [expected], (platform, frozen, results)


if __name__ == "__main__":
    test_platform_updates()
    print("ok test_platform_updates")
