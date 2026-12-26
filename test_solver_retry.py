"""Headless checks for the solver's transient browser-disconnect detection.

nodriver is optional for this test, so stub it when it is not installed.
"""
import os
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


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\n{len(tests)} passed")
