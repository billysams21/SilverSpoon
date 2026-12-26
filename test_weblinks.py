"""Headless checks for web-page link extraction. Run: python test_weblinks.py"""
import weblinks as W


def test_extracts_absolute_links():
    html = (
        "<a href='https://fuckingfast.co/abc#file.rar'>x</a> "
        "<a href=\"http://example.com/file.zip\">y</a>"
    )
    assert W.extract_urls(html) == [
        "https://fuckingfast.co/abc#file.rar",
        "http://example.com/file.zip",
    ]


def test_unescapes_html_and_json_links():
    html = (
        "<a href='http://example.com/a.zip?x=1&amp;y=2'>x</a>"
        '<script>var u = "https:\\/\\/example.com\\/files\\/b.rar";</script>'
    )
    assert W.extract_urls(html) == [
        "http://example.com/a.zip?x=1&y=2",
        "https://example.com/files/b.rar",
    ]


def test_strips_trailing_punctuation_and_dedupes():
    html = (
        "<a href='https://example.com/a.zip'>a</a> "
        "<a href='https://example.com/a.zip'>a</a> "
        "<p>See https://example.com/b.rar.</p>"
    )
    assert W.extract_urls(html) == [
        "https://example.com/a.zip",
        "https://example.com/b.rar",
    ]


def test_keeps_supported_hosts_and_direct_files():
    html = (
        "<a href='https://fuckingfast.co/abc'>ff</a>"
        "<a href='https://datanodes.to/abc'>dn</a>"
        "<a href='https://filekeeper.net/abc'>fk</a>"
        "<a href='https://bzzhr.to/abc'>bz</a>"
        "<a href='https://example.com/files/Game.part1.rar'>rar</a>"
        "<a href='https://example.com/files/Game.part2.rar?token=1'>rar2</a>"
        "<a href='https://example.com/files/Game.part3.zip#inner'>zip</a>"
        "<a href='https://example.com/docs/index.html'>page</a>"
        "<a href='https://example.com/'>home</a>"
    )
    assert W.supported_links_from_html(html) == [
        "https://fuckingfast.co/abc",
        "https://datanodes.to/abc",
        "https://filekeeper.net/abc",
        "https://bzzhr.to/abc",
        "https://example.com/files/Game.part1.rar",
        "https://example.com/files/Game.part2.rar?token=1",
        "https://example.com/files/Game.part3.zip#inner",
    ]


def test_direct_download_extensions():
    assert W.looks_like_download("https://example.com/x/Game.part1.rar") is True
    assert W.looks_like_download("https://example.com/x/file.7z") is True
    assert W.looks_like_download("https://fuckingfast.co/abc#file.001") is True
    assert W.looks_like_download("https://example.com/package") is False
    assert W.looks_like_download("not a url") is False


def test_malformed_and_empty_input_never_crash():
    assert W.extract_urls("") == []
    assert W.extract_urls(None) == []
    assert W.supported_links_from_html(
        "<a href='http://'>x</a> <a href='https://'>y</a>") == []
    assert W.supported_links_from_html("http://[bad") == []


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\n{len(tests)} passed")
