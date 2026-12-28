"""Headless checks for the solver's transient browser-disconnect detection.

nodriver is optional for this test, so stub it when it is not installed.
"""
import asyncio
import os
from unittest.mock import AsyncMock, patch
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import nodriver  # noqa: F401
except ModuleNotFoundError:
    nodriver = types.ModuleType("nodriver")
    cdp = types.ModuleType("nodriver.cdp")
    nodriver.cdp = cdp
    sys.modules["nodriver"] = nodriver
    sys.modules["nodriver.cdp"] = cdp

import cf_turnstile


def test_transient_browser_errors_are_detected():
    for message in (
        "no close frame received or sent",
        "Event loop is closed",
        "Target closed",
        "Browser closed unexpectedly",
        "WebSocket connection closed",
        "Tab crashed",
    ):
        assert cf_turnstile._is_transient_browser_error(
            RuntimeError(message)), message

    for message in (
        "CAPTCHA Timeout",
        "Could not resolve direct link. POST /go returned HTTP 500.",
        "HTTP 403",
        "CAPTCHA was not solved after 10 seconds",
    ):
        assert not cf_turnstile._is_transient_browser_error(
            RuntimeError(message)), message


def test_retry_once_and_stop_on_non_transient_failure():
    async def check():
        for responses, calls, closes in (
            ([RuntimeError("Tab crashed"), "ok"], 2, 1),
            ([RuntimeError("Tab crashed"), RuntimeError("Target closed")], 2, 2),
            ([RuntimeError("CAPTCHA Timeout")], 1, 1),
        ):
            solver = cf_turnstile.TurnstileSolver()
            solver._browser_lock = asyncio.Lock()
            solver._resolve_direct_link_async = AsyncMock(side_effect=responses)
            solver._close_browser = AsyncMock()
            with patch("asyncio.sleep", new_callable=AsyncMock):
                try:
                    result = await solver._resolve_with_cleanup("https://example.invalid/file")
                except RuntimeError as exc:
                    assert exc is responses[-1]
                else:
                    assert result == "ok" and responses[-1] == "ok"
            assert solver._resolve_direct_link_async.await_count == calls
            assert solver._close_browser.await_count == closes

    asyncio.run(check())


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\n{len(tests)} passed")
