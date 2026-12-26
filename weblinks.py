"""Find supported download links in a web page's HTML.

Kept Qt-free (stdlib + providers) so it can be unit-tested headlessly. The
scanner behind File -> Import Links from Web Page... uses it to keep links
for supported hosts and links that look like direct downloads.
"""
import html
import re
import urllib.parse

from providers import needs_resolution, needs_form_resolution

# File suffixes that are almost certainly direct downloads, even on a host
# SilverSpoon doesn't know about (mirrors, CDNs, release pages, ...).
DOWNLOAD_EXTENSIONS = (
    ".rar", ".zip", ".7z", ".001", ".iso", ".tar", ".gz", ".xz", ".zst",
    ".bin", ".exe", ".msi", ".dmg", ".apk", ".pdf", ".mkv", ".mp4",
    ".mp3", ".flac", ".torrent",
)

_URL_RE = re.compile(r"""https?://[^\s<>"'`\\^{}|]+""", re.IGNORECASE)
_TRAILING_JUNK = ".,;:!?)]}"


def extract_urls(text):
    """All http(s) links in `text`, in order, without duplicates."""
    text = html.unescape(text or "").replace("\\/", "/")
    seen, urls = set(), []
    for raw in _URL_RE.findall(text):
        url = raw.rstrip(_TRAILING_JUNK)
        if len(url) > len("https://") and url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def looks_like_download(link):
    """True if the link's path or fragment ends with a download extension."""
    try:
        parsed = urllib.parse.urlparse(link)
    except Exception:
        return False
    candidates = [urllib.parse.unquote(parsed.path).lower()]
    if parsed.fragment:
        candidates.append(urllib.parse.unquote(parsed.fragment).lower())
    return any(candidate.endswith(DOWNLOAD_EXTENSIONS) for candidate in candidates)


def is_supported_link(link):
    """True for supported hosts and for links that look like direct downloads."""
    return bool(
        needs_resolution(link)
        or needs_form_resolution(link)
        or looks_like_download(link)
    )


def supported_links_from_html(text):
    """Supported links found in raw HTML, in page order, without duplicates."""
    return [link for link in extract_urls(text) if is_supported_link(link)]
