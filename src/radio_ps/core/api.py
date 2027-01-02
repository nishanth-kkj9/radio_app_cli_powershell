"""
core/api.py — Radio Browser API client (multi-mirror, retry, Windows-compatible)
"""

from __future__ import annotations

import os
import random
import re
import threading

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from urllib.parse import urlparse

from radio_ps.core.config import API_TIMEOUT, ALLOWED_STREAM_SCHEMES
from radio_ps.utils.logger import log

# Last-resort Radio Browser mirrors, used when discovery fails.
FALLBACK_HOSTS = [
    "https://de1.api.radio-browser.info",
    "https://fi1.api.radio-browser.info",
    "https://at1.api.radio-browser.info",
]

# Discovery endpoint: returns the cluster's member servers.
_DISCOVERY_URL = "https://all.api.radio-browser.info/json/servers"
_DOMAIN_SUFFIX = ".api.radio-browser.info"
_BARE_LABEL = re.compile(r"^[a-z0-9-]+$")

USER_AGENT = "PowerShellRadioPro/2.0 (Windows; python-vlc)"

_BAD_FAVICON = {"", "null", "none", "undefined", "false", "0"}

_session: requests.Session | None = None

# Discovered mirrors are cached per process (thread-safe).
_api_hosts_cache: list[str] | None = None
_api_hosts_lock = threading.Lock()


def _map_station(s: dict) -> dict | None:
    """Convert a raw Radio Browser record into the app's station dict.

    Returns None when the stream URL is missing or uses a disallowed scheme,
    so unsafe records never reach the player.
    """
    stream_url = s.get("url_resolved") or s.get("url", "")
    if not stream_url or not is_safe_url(stream_url):
        return None

    def _text(key: str) -> str:
        value = s.get(key, "")
        return value.strip() if isinstance(value, str) else ""

    def _int(key: str) -> int:
        try:
            return int(s.get(key, 0) or 0)
        except (TypeError, ValueError, OverflowError):
            return 0

    return {
        "name": _text("name") or "Unknown",
        "url": stream_url,
        "logo": _clean_favicon(s.get("favicon", "")),
        "country": _text("country"),
        "tags": _text("tags"),
        "bitrate": _int("bitrate"),
        "votes": _int("votes"),
        "codec": _text("codec"),
        "stationuuid": _text("stationuuid"),
        "countrycode": _text("countrycode"),
        "language": _text("language"),
        "homepage": _text("homepage"),
    }


def _get_session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers.update({"User-Agent": USER_AGENT})
        retry = Retry(
            total=3,
            backoff_factor=0.5,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
        )
        adapter = HTTPAdapter(max_retries=retry)
        _session.mount("http://", adapter)
        _session.mount("https://", adapter)
    return _session


def _normalize_host(name: object) -> str | None:
    """Turn a discovery record's name into an HTTPS mirror host, or None."""
    if not isinstance(name, str):
        return None
    label = name.strip().lower().strip(".")
    for scheme in ("https://", "http://"):
        if label.startswith(scheme):
            label = label[len(scheme) :].strip("/")
    if not label:
        return None
    if _BARE_LABEL.match(label):
        label = f"{label}{_DOMAIN_SUFFIX}"
    elif not label.endswith(_DOMAIN_SUFFIX):
        return None
    if not label[: -len(_DOMAIN_SUFFIX)]:
        return None  # bare suffix, no server label
    return f"https://{label}"


def get_api_hosts(force: bool = False) -> list[str]:
    """Return the Radio Browser mirror list, discovered once and cached.

    The mirrors are shuffled so load is spread across the cluster and a dead
    mirror is not always tried first. Any failure falls back to
    ``FALLBACK_HOSTS`` (also shuffled).
    """
    global _api_hosts_cache
    with _api_hosts_lock:
        if _api_hosts_cache is not None and not force:
            return list(_api_hosts_cache)

    hosts: list[str] = []
    try:
        r = _get_session().get(_DISCOVERY_URL, timeout=(4, 4), verify=True)
        r.raise_for_status()
        data = r.json()
        if isinstance(data, list):
            seen: set[str] = set()
            for record in data:
                if not isinstance(record, dict):
                    continue
                host = _normalize_host(record.get("name"))
                if host and host not in seen:
                    seen.add(host)
                    hosts.append(host)
    except Exception as e:
        log(f"API mirror discovery failed: {e}", "debug")
        hosts = []

    if not hosts:
        hosts = list(FALLBACK_HOSTS)
    random.shuffle(hosts)

    with _api_hosts_lock:
        _api_hosts_cache = list(hosts)
    return hosts


def is_safe_url(url: str) -> bool:
    """Return True only if URL uses an allowed streaming scheme with a real host."""
    try:
        p = urlparse(url)
        return p.scheme in ALLOWED_STREAM_SCHEMES and bool(p.netloc)
    except Exception:
        return False


def _clean_favicon(raw: str) -> str:
    """Sanitize a favicon URL from Radio Browser API."""
    if not isinstance(raw, str) or not raw:
        return ""
    url = raw.strip()
    if url.lower() in _BAD_FAVICON:
        return ""
    # Fix doubled URLs: e.g., "https://...https://..."
    last_https = url.rfind("https://", 1)
    last_http = url.rfind("http://", 1)
    last_pos = max(last_https, last_http)
    if last_pos > 0:
        url = url[last_pos:]
    try:
        p = urlparse(url)
        if p.scheme in ("http", "https") and p.netloc:
            return url
    except Exception:
        pass
    return ""


class RadioBrowserError(RuntimeError):
    """Raised when no Radio Browser mirror could be reached.

    An empty result list from the API means "no matches"; this error means
    "could not ask" — callers show a connection problem instead.
    """


def _get(path: str, params: dict, timeout: int = API_TIMEOUT) -> list:
    """Try each API mirror; return parsed JSON list, raise if all fail."""
    last_err = None
    hosts = get_api_hosts()
    for host in hosts:
        try:
            r = _get_session().get(
                f"{host}{path}",
                params=params,
                timeout=(4, timeout),
                verify=True,
            )
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, list):
                last_err = ValueError(f"unexpected JSON type {type(data).__name__}")
                continue
            return data
        except (requests.exceptions.RequestException, ValueError) as e:
            last_err = e
            continue
    log(f"API failed on all mirrors: {last_err}", "error")
    raise RadioBrowserError(f"Radio Browser unreachable: {last_err}")


_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def register_click(stationuuid: str) -> None:
    """Report a play click to Radio Browser (`/json/url/<uuid>`).

    Radio Browser uses clicks to rank stations. The endpoint replies with an
    object, not a list, so it does not go through ``_get``. Never raises: a
    click is a nice-to-have and playback must not depend on it. Set
    ``RADIO_PS_NO_CLICKS=1`` to turn reporting off.
    """
    if not isinstance(stationuuid, str) or not _UUID_RE.match(stationuuid):
        return
    if os.environ.get("RADIO_PS_NO_CLICKS", "").strip() not in ("", "0"):
        return
    try:
        for host in get_api_hosts():
            try:
                r = _get_session().get(
                    f"{host}/json/url/{stationuuid}",
                    timeout=(4, API_TIMEOUT),
                    verify=True,
                )
                r.raise_for_status()
                return
            except Exception as e:
                log(f"Click register failed on {host}: {e}", "debug")
                continue
    except Exception as e:
        log(f"Click register error: {e}", "debug")


def search_stations(
    *,
    name: str = "",
    language: str = "",
    tag: str = "",
    countrycode: str = "",
    order: str = "clickcount",
    limit: int = 30,
) -> list[dict]:
    """Search Radio Browser with real filters (name, language, tag, country).

    Empty parameters are omitted. Dead stations are always excluded via
    ``hidebroken=true``; results are ordered by clicks (descending) unless
    ``order="random"``. Raises RadioBrowserError when no mirror is reachable;
    an empty list means the search succeeded and matched nothing.
    """
    params: dict[str, object] = {"limit": limit, "hidebroken": "true", "order": order}
    for key, value in (
        ("name", name),
        ("language", language),
        ("tag", tag),
        ("countrycode", countrycode),
    ):
        value = (value or "").strip()
        if value:
            params[key] = value
    if order != "random":
        params["reverse"] = "true"
    data = _get("/json/stations/search", params)
    stations = []
    for s in data:
        if not isinstance(s, dict):
            continue
        try:
            mapped = _map_station(s)
        except Exception as e:
            log(f"API map error: {e}", "debug")
            continue
        if mapped:
            stations.append(mapped)
    return stations


def stations_by_uuid(uuids: list[str]) -> list[dict]:
    """Look up stations by their Radio Browser uuids (for `fav refresh`).

    Returns mapped station dicts for the uuids that still exist; missing ones
    are simply absent from the result. Raises RadioBrowserError when no mirror
    is reachable.
    """
    clean = [u for u in (uuids or []) if isinstance(u, str) and u]
    if not clean:
        return []
    data = _get("/json/stations/byuuid", {"uuids": ",".join(clean), "hidebroken": "true"})
    out = []
    for s in data:
        if not isinstance(s, dict):
            continue
        mapped = _map_station(s)
        if mapped:
            out.append(mapped)
    return out


def fetch_stations(query: str, limit: int = 30) -> list[dict]:
    """Search stations by name; return sanitized list of station dicts.

    Raises RadioBrowserError when no mirror is reachable; an empty list means
    the search succeeded and matched nothing.
    """
    try:
        return search_stations(name=query, limit=limit)
    except RadioBrowserError:
        raise
    except Exception as e:
        log(f"API fetch error for '{query}': {e}", "error")
        return []
