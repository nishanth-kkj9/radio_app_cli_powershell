"""
services/station_service.py
─────────────────────────────
Station fetching, caching, background preload, and periodic refresh.

Key behaviours:
• Station liveness comes from Radio Browser's own checks (hidebroken=true);
  the client does not probe stream URLs, so ICY-style streams are not dropped
• cache is NEVER overwritten with zero results (stale data preserved on network glitches)
• refresh timer uses exponential back-off on repeated failures
• Background jobs use daemon threads so quitting never hangs
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time

from radio_ps.core.api import search_stations
from radio_ps.core.config import (
    MAX_RESULTS,
    MAX_RESULTS_LARGE,
    MAX_WORKERS,
    CATEGORY_QUERIES,
    LARGE_QUERY_CATEGORIES,
    PRELOAD_CATEGORIES,
    CACHE_TTL,
    REFRESH_INTERVAL,
)
from radio_ps.utils.logger import log
from radio_ps.utils.paths import get_app_data_dir

# ── In-memory cache: category → (timestamp, [station, …]) ─────────────────────
_cache: dict[str, tuple[float, list[dict]]] = {}
_cache_lock = threading.Lock()

# ── Preload status ─────────────────────────────────────────────────────────────
_preload_status: dict[str, bool] = {cat: False for cat in PRELOAD_CATEGORIES}
_preload_status_lock = threading.Lock()

_refresh_stop_event = threading.Event()
_consecutive_zero_alive = 0
_consecutive_zero_alive_lock = threading.Lock()


def _run_on_daemons(items: list, fn, max_workers: int = MAX_WORKERS) -> queue.Queue:
    """Run fn(item) on daemon threads; queue emits (item, result, error) triples.

    Daemon workers let the process exit immediately on quit even when an API
    request is still blocked in the background.
    """
    work: queue.Queue = queue.Queue()
    done: queue.Queue = queue.Queue()
    for item in items:
        work.put(item)

    def worker() -> None:
        while True:
            try:
                item = work.get_nowait()
            except queue.Empty:
                return
            try:
                done.put((item, fn(item), None))
            except Exception as e:
                done.put((item, None, e))

    for _ in range(min(max_workers, len(items))):
        threading.Thread(target=worker, daemon=True, name="station-worker").start()
    return done


# ── Disk persistence ───────────────────────────────────────────────────────────
# Category caches survive restarts: written atomically after every successful
# fetch/refresh, loaded lazily on the first cache lookup. Fail-soft throughout.

_disk_loaded = False


def _cache_file() -> str:
    return os.path.join(get_app_data_dir(), "cache", "stations.json")


def _save_cache_disk() -> None:
    """Persist the in-memory category cache to disk (atomic write, fail-soft)."""
    try:
        path = _cache_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with _cache_lock:
            payload = {cat: {"t": ts, "stations": sts} for cat, (ts, sts) in _cache.items()}
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp, path)
    except (OSError, TypeError, ValueError) as e:
        log(f"Station cache save failed: {e}", "debug")


def _load_cache_disk() -> None:
    """Load the persisted cache once per process (fail-soft)."""
    global _disk_loaded
    if _disk_loaded:
        return
    _disk_loaded = True
    try:
        path = _cache_file()
        if not os.path.exists(path):
            return
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        if not isinstance(payload, dict):
            return
        with _cache_lock:
            for cat, entry in payload.items():
                try:
                    ts = float(entry["t"])
                    stations = [
                        s for s in entry["stations"] if isinstance(s, dict) and s.get("url")
                    ]
                except (KeyError, TypeError, ValueError):
                    continue
                # setdefault: never clobber fresher in-memory entries
                if stations:
                    _cache.setdefault(cat, (ts, stations))
        log("Loaded persisted station cache", "info")
    except (OSError, ValueError) as e:
        log(f"Station cache load failed: {e}", "debug")


# ── Category fetching ──────────────────────────────────────────────────────────


def _normalized_url_key(url: str) -> str:
    """Dedupe key for a stream URL.

    Scheme is ignored (http and https to the same host are the same station),
    host/port are lower-cased, a trailing '/' or ';' is dropped, and the query
    string is kept because it is often what tells two stations apart.
    """
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = (parts.hostname or "").lower()
    port_num = parts.port
    default_ports = {"http": 80, "https": 443}
    if port_num and port_num == default_ports.get(parts.scheme.lower()):
        port_num = None
    port = f":{port_num}" if port_num else ""
    path = parts.path.rstrip("/;").lower()
    query = f"?{parts.query}" if parts.query else ""
    return f"{host}{port}{path}{query}"


def _fetch_fresh(category: str) -> list[dict]:
    """Fetch stations for a category from Radio Browser API and dedup.

    Queries are merged in CATEGORY_QUERIES order. Duplicates are detected by
    `stationuuid` (falling back to the normalised stream URL); when the same
    station is seen twice the https copy is preferred.
    """
    queries = CATEGORY_QUERIES.get(category, [{"name": category}])
    large = category in LARGE_QUERY_CATEGORIES
    limit = MAX_RESULTS_LARGE if large else MAX_RESULTS
    raw: list[dict] = []
    by_uuid: dict[str, int] = {}
    by_url: dict[str, int] = {}

    def _identity(s: dict) -> tuple[str, str]:
        return (s.get("stationuuid") or "", _normalized_url_key(s.get("url", "")))

    for query in queries:
        try:
            batch = search_stations(limit=limit, **query)
        except Exception as e:
            log(f"Fetch error for '{query}': {e}", "error")
            continue
        for s in batch:
            url = s.get("url", "")
            if not url:
                continue
            uuid, url_key = _identity(s)
            existing_idx = None
            if uuid and uuid in by_uuid:
                existing_idx = by_uuid[uuid]
            elif url_key in by_url:
                existing_idx = by_url[url_key]
            if existing_idx is not None:
                # Prefer an https copy over http for the same station.
                if url.startswith("https://") and not raw[existing_idx]["url"].startswith("https://"):
                    raw[existing_idx] = s
                continue
            raw.append(s)
            idx = len(raw) - 1
            if uuid:
                by_uuid[uuid] = idx
            by_url[url_key] = idx

    if large:
        raw.sort(key=lambda s: 0 if (s.get("countrycode") or "").upper() == "IN" else 1)

    log(f"'{category}': {len(raw)} stations", "info")
    return raw


def fetch_category(category: str, use_cache: bool = True) -> list[dict]:
    """Fetch a category, using cache if available and fresh."""
    if use_cache:
        _load_cache_disk()
        with _cache_lock:
            if category in _cache:
                ts, cached = _cache[category]
                if time.time() - ts < CACHE_TTL:
                    log(f"Cache hit '{category}' ({len(cached)} stations)", "debug")
                    return cached.copy()

    fresh = _fetch_fresh(category)

    if fresh:
        with _cache_lock:
            _cache[category] = (time.time(), fresh.copy())
        if category in PRELOAD_CATEGORIES:
            with _preload_status_lock:
                _preload_status[category] = True
        _save_cache_disk()
    else:
        log(f"Got 0 results for '{category}' — preserving old cache", "warning")
        with _cache_lock:
            entry = _cache.get(category)
            if entry is not None:
                return entry[1].copy()

    return fresh


# ── Preload ────────────────────────────────────────────────────────────────────


def preload_categories() -> None:
    """Load all preload categories in parallel (called once at startup)."""
    log("Background preload starting…", "info")
    _load_cache_disk()

    def _load_one(cat: str) -> tuple[str, int]:
        try:
            stations = fetch_category(cat, use_cache=True)
            if stations:
                with _preload_status_lock:
                    if cat in _preload_status:
                        _preload_status[cat] = True
            log(f"Preloaded '{cat}': {len(stations)} alive stations", "info")
            return cat, len(stations)
        except Exception as e:
            log(f"Preload failed for '{cat}': {e}", "warning")
            return cat, 0

    done_q = _run_on_daemons(PRELOAD_CATEGORIES, _load_one)
    for _ in PRELOAD_CATEGORIES:
        cat, outcome, exc = done_q.get()
        if exc is not None:
            log(f"Preload failed for '{cat}': {exc}", "warning")
            continue
        n = outcome[1]
        if n == 0:
            log(f"Preload: 0 stations returned for '{cat}'", "warning")

    log("Background preload complete.", "info")


def get_preload_status() -> dict[str, bool]:
    with _preload_status_lock:
        return _preload_status.copy()


# ── Periodic refresh ───────────────────────────────────────────────────────────


def refresh_categories() -> None:
    global _consecutive_zero_alive

    log("Periodic refresh starting…", "info")
    all_cats = ["top"] + PRELOAD_CATEGORIES
    total_alive = 0

    def _refresh_one(cat: str) -> tuple[str, int]:
        try:
            fresh = _fetch_fresh(cat)
            if fresh:
                with _cache_lock:
                    _cache[cat] = (time.time(), fresh.copy())
                if cat in PRELOAD_CATEGORIES:
                    with _preload_status_lock:
                        _preload_status[cat] = True
                log(f"Refreshed '{cat}': {len(fresh)} alive stations", "info")
            else:
                log(f"Refresh got 0 for '{cat}' — keeping old cache", "warning")
            return cat, len(fresh)
        except Exception as e:
            log(f"Refresh failed for '{cat}': {e}", "warning")
            return cat, 0

    done_q = _run_on_daemons(all_cats, _refresh_one)
    for _ in all_cats:
        cat, outcome, exc = done_q.get()
        if exc is not None:
            log(f"Refresh failed for '{cat}': {exc}", "warning")
            continue
        total_alive += outcome[1]

    with _consecutive_zero_alive_lock:
        if total_alive == 0:
            _consecutive_zero_alive += 1
            log(f"Refresh: 0 total alive (streak: {_consecutive_zero_alive})", "warning")
        else:
            _consecutive_zero_alive = 0

    if total_alive:
        _save_cache_disk()

    log("Periodic refresh complete.", "info")


def _next_refresh_interval(streak: int) -> float:
    """Exponential back-off when full refreshes keep returning nothing.

    Doubles per consecutive empty refresh, capped at 1 hour — the docstring
    always promised back-off; now it actually happens.
    """
    return min(float(REFRESH_INTERVAL) * (2 ** min(max(streak, 0), 5)), 3600.0)


def _refresh_loop() -> None:
    interval = REFRESH_INTERVAL
    while not _refresh_stop_event.wait(interval):
        try:
            refresh_categories()
        except Exception as e:
            log(f"Refresh loop error: {e}", "error")
        finally:
            with _consecutive_zero_alive_lock:
                streak = _consecutive_zero_alive
            interval = _next_refresh_interval(streak)
            if streak:
                log(
                    f"Next refresh in {int(interval)}s (failure streak: {streak})",
                    "warning",
                )


def start_refresh_timer() -> None:
    if any(t.name == "refresh-loop" for t in threading.enumerate()):
        return
    _refresh_stop_event.clear()
    t = threading.Thread(target=_refresh_loop, daemon=True, name="refresh-loop")
    t.start()
    log(f"Refresh timer started (every {REFRESH_INTERVAL}s)", "info")


def stop_refresh_timer() -> None:
    _refresh_stop_event.set()
    log("Refresh timer stopped", "info")
