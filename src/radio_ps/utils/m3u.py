"""utils/m3u.py — read and write M3U/M3U8 station playlists.

Only URLs that pass ``core.api.is_safe_url`` are kept, so a hostile playlist
cannot smuggle a ``javascript:`` or ``file:`` URL into the player. Names are
written on a single line (control characters and newlines stripped) so a
station name can never inject extra playlist entries.
"""

from __future__ import annotations

import unicodedata
from urllib.parse import urlparse

from radio_ps.core.api import is_safe_url


def _one_line(value: object) -> str:
    text = "".join(ch for ch in str(value or "") if unicodedata.category(ch) != "Cc")
    return " ".join(text.split())


def dump_m3u(stations: list[dict]) -> str:
    """Render stations as an extended M3U playlist."""
    lines = ["#EXTM3U"]
    for s in stations:
        url = str(s.get("url") or "").strip()
        if not url:
            continue
        name = _one_line(s.get("name") or url)
        lines.append(f"#EXTINF:-1,{name}")
        lines.append(url)
    return "\n".join(lines) + "\n"


def parse_m3u(text: str) -> list[dict]:
    """Parse M3U text into station dicts, dropping unsafe URLs.

    Supports `#EXTINF:-1,Name` titles followed by a URL, and bare URL lines
    (the station name then defaults to the URL's host).
    """
    stations: list[dict] = []
    pending_name: str | None = None
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            if line.upper().startswith("#EXTINF"):
                _, _, rest = line.partition(",")
                pending_name = _one_line(rest) or None
            continue
        url = line
        if not is_safe_url(url):
            pending_name = None
            continue
        name = pending_name or _one_line(urlparse(url).hostname or url)
        stations.append({"name": name or "Unknown Station", "url": url})
        pending_name = None
    return stations
