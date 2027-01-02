"""Pure unit tests: equalizer, api sanitizers, storage. No network, no UI, no env mutation."""

import time

import pytest

# ── Equalizer ──────────────────────────────────────────────────────────────


def test_eq_preset_bass_boost():
    from radio_ps.core.equalizer import Equalizer

    eq = Equalizer()
    eq.set_preset("Bass Boost")
    bands = eq.get_bands()
    assert bands[0] == 15 and bands[1] == 12 and bands[2] == 10


def test_eq_case_insensitive_preset():
    from radio_ps.core.equalizer import Equalizer

    eq = Equalizer()
    eq.set_preset("jazz")
    assert eq.current_preset == "Jazz"
    assert eq.get_bands() != [0.0] * 10


def test_eq_unknown_preset_rejected():
    from radio_ps.core.equalizer import Equalizer

    with pytest.raises(ValueError):
        Equalizer().resolve_preset("doesnotexist")


def test_eq_custom_bands_clamped():
    from radio_ps.core.equalizer import Equalizer

    eq = Equalizer()
    eq.set_custom_bands([50.0] + [0.0] * 9)
    assert eq.get_bands()[0] == 20.0


def test_eq_summary_flat():
    from radio_ps.core.equalizer import Equalizer

    assert Equalizer().get_summary() == "(flat)"


# ── api.py sanitizers ──────────────────────────────────────────────────────


def test_is_safe_url_allows_http_https():
    from radio_ps.core.api import is_safe_url

    assert is_safe_url("https://example.com/stream") is True
    assert is_safe_url("http://example.com/stream") is True


def test_is_safe_url_blocks_bad_schemes_and_hosts():
    from radio_ps.core.api import is_safe_url

    assert is_safe_url("ftp://example.com/x") is False
    assert is_safe_url("javascript:alert(1)") is False
    assert is_safe_url("https://") is False
    assert is_safe_url("") is False


def test_clean_favicon_doubled_url():
    from radio_ps.core.api import _clean_favicon

    raw = "https://a.com/icon.pnghttps://b.com/real.ico"
    assert _clean_favicon(raw) == "https://b.com/real.ico"


def test_clean_favicon_junk_values():
    from radio_ps.core.api import _clean_favicon

    for junk in ("", "null", "none", "undefined", "false", "0", "not a url"):
        assert _clean_favicon(junk) == ""


# ── storage round-trips (isolated data dir from fixture) ───────────────────


def test_favorites_round_trip(data_dir):
    from radio_ps.utils.storage import load_favorites, save_favorites

    favs = [{"name": "X", "url": "http://x", "bitrate": 128}]
    assert save_favorites(favs) is True
    assert load_favorites() == favs


def test_storage_sanitizes_malformed_station_fields(data_dir):
    import json
    from pathlib import Path

    from radio_ps.utils.storage import load_favorites, load_recent, load_session

    d = Path(data_dir)
    d.mkdir(parents=True, exist_ok=True)
    bad = {
        "url": "http://x",
        "name": None,
        "country": 5,
        "bitrate": "128",
        "votes": "many",
        "logo": ["x"],
    }
    (d / "favorites.json").write_text(json.dumps([bad, {"url": 3}, "junk"]), encoding="utf-8")
    favs = load_favorites()
    assert len(favs) == 1
    assert favs[0]["name"] == "Unknown"
    assert favs[0]["country"] == "" and favs[0]["logo"] == ""
    assert favs[0]["bitrate"] == 128 and favs[0]["votes"] == 0

    (d / "recent.json").write_text(json.dumps([bad]), encoding="utf-8")
    rec = load_recent()
    assert rec[0]["name"] == "Unknown" and rec[0]["bitrate"] == 128

    (d / "session.json").write_text(
        json.dumps({"volume": 50, "last_station": bad}), encoding="utf-8"
    )
    sess = load_session()
    assert sess["last_station"]["name"] == "Unknown"


def test_legacy_string_list_favorites(data_dir):
    import json
    from pathlib import Path

    from radio_ps.utils import storage

    # Write into the tmp data dir resolved by the fixture, never a stray %APPDATA%.
    path = Path(data_dir) / "favorites.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.write_text(json.dumps(["http://a", "http://b"]), encoding="utf-8")
        favs = storage.load_favorites()
    finally:
        path.unlink(missing_ok=True)
    assert [f["url"] for f in favs] == ["http://a", "http://b"]


def test_session_round_trip(data_dir):
    from radio_ps.utils.storage import load_session, save_session

    save_session(33, {"url": "http://s", "name": "S"})
    session = load_session()
    assert isinstance(session, dict), f"expected persisted session dict, got {session!r}"
    assert session.get("volume") == 33, f"expected volume 33, got {session!r}"
    last = session.get("last_station") or {}
    assert last.get("url") == "http://s", f"expected last_station url, got {session!r}"


def test_session_normalizes_malformed_types(data_dir):
    import json
    from pathlib import Path

    from radio_ps.utils.storage import load_session

    path = Path(data_dir) / "session.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"volume": "loud", "last_station": "not-a-station"}),
        encoding="utf-8",
    )
    assert load_session() == {"volume": 70, "last_station": None}

    path.write_text(
        json.dumps({"volume": None, "last_station": {"url": 123}}),
        encoding="utf-8",
    )
    assert load_session() == {"volume": 70, "last_station": None}

    path.write_text(
        json.dumps({"volume": 500, "last_station": {"url": "http://s", "name": "S"}}),
        encoding="utf-8",
    )
    session = load_session()
    assert session["volume"] == 100
    assert session["last_station"]["url"] == "http://s"


def test_session_remembers_eq_and_mute_when_valid(data_dir):
    from radio_ps.utils.storage import load_session, save_session

    save_session(55, None, eq_preset="Rock", eq_custom=[1.0] * 10, muted=True)
    session = load_session()
    assert session["eq_preset"] == "Rock"
    assert session["eq_custom"] == [1.0] * 10
    assert session["muted"] is True

    # Without the optional keys the result stays minimal (old equality tests).
    save_session(30, None)
    assert load_session() == {"volume": 30, "last_station": None}


def test_session_ignores_invalid_eq_and_mute(data_dir):
    import json
    from pathlib import Path

    from radio_ps.utils.storage import load_session

    path = Path(data_dir) / "session.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "volume": 70,
                "last_station": None,
                "eq_preset": "NoSuchPreset",
                "eq_custom": [1, 2, 3],
                "muted": "yes",
            }
        ),
        encoding="utf-8",
    )
    session = load_session()
    assert "eq_preset" not in session and "eq_custom" not in session
    assert "muted" not in session

    # Non-numeric or out-of-range custom bands are rejected too.
    path.write_text(
        json.dumps({"volume": 70, "last_station": None, "eq_preset": "Custom",
                    "eq_custom": ["x"] * 10, "muted": False}),
        encoding="utf-8",
    )
    session = load_session()
    assert session.get("eq_preset") == "Custom" and "eq_custom" not in session
    assert session["muted"] is False


def test_history_round_trip_and_cap(data_dir):
    from radio_ps.utils.storage import load_history, save_history

    assert load_history() == []
    items = [
        {"time": "2026-01-02T10:00:00", "station": "Jazz FM", "title": "Song A"},
        {"time": "2026-01-02T10:05:00", "station": "Jazz FM", "title": "Song B"},
    ]
    assert save_history(items) is True
    assert load_history() == items

    many = [
        {"time": f"t{i}", "station": "S", "title": f"T{i}"} for i in range(250)
    ]
    save_history(many)
    loaded = load_history()
    assert len(loaded) == 200
    assert loaded[-1]["title"] == "T249"  # newest kept


def test_history_corrupt_file_recovers_with_warning(data_dir):
    from radio_ps.utils import storage

    storage.pop_recovery_warnings()
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "history.json").write_text("{not json!!", encoding="utf-8")
    assert storage.load_history() == []
    warnings = storage.pop_recovery_warnings()
    assert any("history.json" in w for w in warnings)


def test_history_drops_malformed_entries(data_dir):
    import json
    from pathlib import Path

    from radio_ps.utils.storage import load_history

    path = Path(data_dir) / "history.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            [
                {"time": "t", "station": "S", "title": "OK"},
                {"title": 5},
                "junk",
                {"time": "t2", "station": "S"},
            ]
        ),
        encoding="utf-8",
    )
    assert [h["title"] for h in load_history()] == ["OK", "", ""]


def test_blocked_list_round_trip_and_recovery(data_dir):
    from radio_ps.utils import storage

    assert storage.load_blocked() == []
    assert storage.save_blocked(["uuid-1", "https://a.example/s"]) is True
    assert storage.load_blocked() == ["uuid-1", "https://a.example/s"]

    storage.pop_recovery_warnings()
    (data_dir / "blocked.json").write_text("{broken", encoding="utf-8")
    assert storage.load_blocked() == []
    assert any("blocked.json" in w for w in storage.pop_recovery_warnings())


def test_find_vlc_dir_uses_registry_install(monkeypatch, tmp_path):
    from radio_ps.core import vlc_locator

    install = tmp_path / "custom_vlc"
    install.mkdir()
    (install / "libvlc.dll").write_bytes(b"")
    # find_vlc_dir() is Windows-only by design; pretend to be on win32 so the
    # test runs the same on every platform (CI runs on Linux dev machines too).
    monkeypatch.setattr(vlc_locator.sys, "platform", "win32")
    monkeypatch.setattr(vlc_locator, "_registry_vlc_dirs", lambda: [str(install)])
    monkeypatch.setattr(vlc_locator, "_path_vlc_dirs", lambda: [])
    assert vlc_locator.find_vlc_dir() == str(install)


def test_find_vlc_dir_uses_path_entry(monkeypatch, tmp_path):
    from radio_ps.core import vlc_locator

    install = tmp_path / "path_vlc"
    install.mkdir()
    (install / "libvlc.dll").write_bytes(b"")
    monkeypatch.setattr(vlc_locator.sys, "platform", "win32")
    monkeypatch.setattr(vlc_locator, "_registry_vlc_dirs", lambda: [])
    monkeypatch.setattr(vlc_locator, "_path_vlc_dirs", lambda: [str(install)])
    monkeypatch.setattr(vlc_locator, "VLC_DIR_CANDIDATES", [])
    assert vlc_locator.find_vlc_dir() == str(install)


def test_find_vlc_dir_returns_none_off_windows(monkeypatch, tmp_path):
    from radio_ps.core import vlc_locator

    install = tmp_path / "vlc"
    install.mkdir()
    (install / "libvlc.dll").write_bytes(b"")
    monkeypatch.setattr(vlc_locator.sys, "platform", "linux")
    monkeypatch.setattr(vlc_locator, "_registry_vlc_dirs", lambda: [str(install)])
    assert vlc_locator.find_vlc_dir() is None


def test_doctor_checks_storage_and_reports_ready(data_dir, capsys):
    from radio_ps.main import _check_dependencies

    assert _check_dependencies() is True
    out = capsys.readouterr().out
    assert str(data_dir) in out
    assert "Storage" in out


def test_doctor_rejects_corrupt_json(data_dir, capsys):
    from radio_ps.main import _check_dependencies

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "favorites.json").write_text("{not json", encoding="utf-8")
    assert _check_dependencies() is False
    out = capsys.readouterr().out
    assert "favorites.json" in out
    assert "invalid" in out


def test_doctor_rejects_unwritable_data_dir(tmp_path, monkeypatch, capsys):
    from radio_ps.main import _check_dependencies

    blocker = tmp_path / "not-a-dir"
    blocker.write_text("file", encoding="utf-8")
    monkeypatch.setenv("RADIO_PS_DATA_DIR", str(blocker))
    assert _check_dependencies() is False
    out = capsys.readouterr().out
    assert "Data directory" in out
    assert "not writable" in out


def test_doctor_rejects_unwritable_cache(data_dir, capsys):
    from radio_ps.main import _check_dependencies

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "cache").write_text("file", encoding="utf-8")
    assert _check_dependencies() is False
    out = capsys.readouterr().out
    assert "Cache" in out
    assert "not writable" in out


def test_doctor_online_probe_is_opt_in(data_dir, monkeypatch, capsys):
    import radio_ps.main as main

    calls = []

    def fake_probe():
        calls.append(True)
        return None, "offline"

    monkeypatch.setattr(main, "_probe_api", fake_probe)
    assert main._check_dependencies() is True
    assert calls == []
    out = capsys.readouterr().out
    assert "skipped" in out
    assert main._check_dependencies(online=True) is False
    assert calls == [True]
    out = capsys.readouterr().out
    assert "Radio Browser API" in out
    assert "offline" in out

    monkeypatch.setattr(main, "_probe_api", lambda: ("de1.example", ""))
    assert main._check_dependencies(online=True) is True


def test_corrupt_file_restores_backup(data_dir):
    import json

    from radio_ps.utils import storage

    storage.pop_recovery_warnings()
    first = [{"name": "First", "url": "http://first"}]
    second = [{"name": "Second", "url": "http://second"}]
    assert storage.save_favorites(first) is True
    assert storage.save_favorites(second) is True
    path = data_dir / "favorites.json"
    path.write_text("{bad", encoding="utf-8")

    assert storage.load_favorites() == first
    assert json.loads(path.read_text(encoding="utf-8")) == first
    assert storage.pop_recovery_warnings() == ["Recovered favorites.json from backup"]


def test_corrupt_file_without_backup_warns_once(data_dir):
    from radio_ps.utils import storage

    storage.pop_recovery_warnings()
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "session.json").write_text("{bad", encoding="utf-8")
    assert storage.load_session() == {"volume": 70, "last_station": None}
    assert storage.load_session() == {"volume": 70, "last_station": None}
    warnings = storage.pop_recovery_warnings()
    assert len(warnings) == 1
    assert "session.json" in warnings[0]


def test_dependency_check_checks_pillow(monkeypatch, capsys):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "PIL":
            raise ImportError("no PIL")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    from radio_ps.main import _check_dependencies

    assert _check_dependencies() is False
    assert "pillow" in capsys.readouterr().out


def test_main_missing_libvlc_shows_check_hint(monkeypatch, capsys):
    import builtins
    import sys

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "radio_ps.ui.cli_ui":
            raise RuntimeError("Could not load libvlc")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setattr(sys, "argv", ["radio"])
    from radio_ps.main import main

    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert "Startup error" in out
    assert "--check" in out


# ── station_service cache preservation ─────────────────────────────────────


def test_cache_preserved_on_empty_fetch(data_dir, monkeypatch):
    from radio_ps.services import station_service as ss

    cached = [{"url": "http://keep", "name": "Keep"}]
    # Swap the whole dict in so the module-level cache is restored on teardown.
    monkeypatch.setattr(ss, "_cache", {"top": (time.time(), list(cached))})
    monkeypatch.setattr(ss, "_fetch_fresh", lambda cat: [])
    out = ss.fetch_category("top")
    assert out == cached


def test_empty_first_fetch_is_not_cached(data_dir, monkeypatch):
    from radio_ps.core.config import PRELOAD_CATEGORIES
    from radio_ps.services import station_service as ss

    monkeypatch.setattr(ss, "_cache", {})
    monkeypatch.setattr(ss, "_preload_status", {cat: False for cat in PRELOAD_CATEGORIES})
    calls = []

    def fake_fresh(cat):
        calls.append(cat)
        if len(calls) == 1:
            return []
        return [{"url": "http://ok", "name": "OK"}]

    monkeypatch.setattr(ss, "_fetch_fresh", fake_fresh)
    assert ss.fetch_category("jazz") == []
    assert ss.get_preload_status()["jazz"] is False
    assert ss.fetch_category("jazz") == [{"url": "http://ok", "name": "OK"}]
    assert len(calls) == 2
    assert ss.get_preload_status()["jazz"] is True


def test_parallel_cache_saves_are_serialized(data_dir, monkeypatch):
    import json
    import threading

    from radio_ps.services import station_service as ss

    monkeypatch.setattr(ss, "_cache", {"top": (time.time(), [{"url": "http://a", "name": "A"}])})
    barrier = threading.Barrier(4)
    state_lock = threading.Lock()
    active = [0]
    peak = [0]
    orig_dump = ss.json.dump

    def slow_dump(payload, fp, **kwargs):
        with state_lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        orig_dump(payload, fp, **kwargs)
        with state_lock:
            active[0] -= 1

    monkeypatch.setattr(ss.json, "dump", slow_dump)

    def worker():
        barrier.wait(2)
        ss._save_cache_disk()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(3)

    assert not any(t.is_alive() for t in threads)
    assert peak[0] == 1
    with open(ss._cache_file(), encoding="utf-8") as f:
        assert "top" in json.load(f)


def test_preload_does_not_mark_empty_category_done(data_dir, monkeypatch):
    from radio_ps.services import station_service as ss

    monkeypatch.setattr(ss, "_cache", {})
    monkeypatch.setattr(ss, "_disk_loaded", True)
    monkeypatch.setattr(ss, "PRELOAD_CATEGORIES", ["jazz"])
    monkeypatch.setattr(ss, "_preload_status", {"jazz": False})
    monkeypatch.setattr(ss, "fetch_category", lambda cat, **kw: [])
    ss.preload_categories()
    assert ss.get_preload_status()["jazz"] is False


def test_category_load_does_not_probe_streams(data_dir, monkeypatch):
    """B3/D1: category loading relies on Radio Browser's hidebroken, not a probe."""
    import requests

    from radio_ps.services import station_service as ss

    def boom(self, *a, **k):
        raise AssertionError("station stream must not be probed")

    monkeypatch.setattr(requests.Session, "get", boom)
    monkeypatch.setattr(ss, "_cache", {})
    monkeypatch.setattr(ss, "_disk_loaded", True)
    station = {"name": "ICY FM", "url": "http://icy.example/stream"}
    monkeypatch.setattr(ss, "search_stations", lambda **kw: [dict(station)])
    assert ss.fetch_category("jazz", use_cache=False) == [station]


def test_preload_reuses_fresh_cache(data_dir, monkeypatch):
    from radio_ps.services import station_service as ss

    monkeypatch.setattr(
        ss,
        "_cache",
        {
            "jazz": (time.time(), [{"url": "http://jazz", "name": "Jazz"}]),
            "rock": (time.time(), [{"url": "http://rock", "name": "Rock"}]),
        },
    )
    monkeypatch.setattr(ss, "_disk_loaded", True)
    monkeypatch.setattr(ss, "PRELOAD_CATEGORIES", ["jazz", "rock"])
    monkeypatch.setattr(ss, "_preload_status", {"jazz": False, "rock": False})
    fetched = []
    monkeypatch.setattr(ss, "_fetch_fresh", lambda cat: fetched.append(cat) or [])

    ss.preload_categories()

    assert fetched == []
    assert ss.get_preload_status() == {"jazz": True, "rock": True}


# ── UI helpers: country shortening & EQ fuzzy match ─────────────────────────


def test_short_country_aliases_and_truncation():
    from radio_ps.ui.cli_ui import _short_country

    assert _short_country("The United States") == "USA"
    assert _short_country("Russian Federation") == "Russia"
    assert _short_country("Germany") == "Germany"
    assert _short_country("") == ""
    assert len(_short_country("A Very Long Country Name Indeed")) <= 14


def test_match_preset_fuzzy():
    from radio_ps.core.equalizer import Equalizer
    from radio_ps.ui.cli_ui import _match_preset

    presets = Equalizer.PRESETS
    assert _match_preset("bass", presets) == "Bass Boost"
    assert _match_preset("JAZZ", presets) == "Jazz"
    assert _match_preset("treble", presets) == "Treble Boost"
    assert _match_preset("vocal", presets) == "Vocal Boost"
    assert _match_preset("doesnotexist", presets) is None





# ── api.py station mapping ──────────────────────────────────────────────────


def test_map_station_rejects_unsafe_records():
    from radio_ps.core.api import _map_station

    good = {
        "name": "  Test FM ",
        "url_resolved": "http://example.com/stream",
        "favicon": "",
        "country": " Germany ",
        "tags": "pop",
        "bitrate": 128,
        "votes": 5,
        "codec": "MP3",
    }
    st = _map_station(good)
    assert st is not None
    assert st["name"] == "Test FM"
    assert st["country"] == "Germany"
    assert st["url"] == "http://example.com/stream"
    # Missing / unsafe URLs must be dropped entirely
    assert _map_station({"url": ""}) is None
    assert _map_station({"url": "javascript:alert(1)"}) is None
    # Falls back to plain url when url_resolved absent
    assert _map_station({"name": "x", "url": "https://a.y/s"})["url"] == "https://a.y/s"
    # Malformed field types must not poison the whole result set
    malformed = _map_station(
        {
            "name": None,
            "url": "https://a.y/s",
            "favicon": 123,
            "country": ["x"],
            "tags": None,
            "bitrate": "fast",
            "votes": None,
            "codec": 9,
        }
    )
    assert malformed["name"] == "Unknown"
    assert malformed["logo"] == "" and malformed["country"] == ""
    assert malformed["tags"] == "" and malformed["codec"] == ""
    assert malformed["bitrate"] == 0 and malformed["votes"] == 0


def test_discovery_keeps_only_radio_browser_hosts(monkeypatch):
    from radio_ps.core import api

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return [
                {"name": "fi1.api.radio-browser.info"},
                {"name": "at1"},
                {"name": "evil.example"},
                {"name": "https://de1.api.radio-browser.info"},
                {"name": "sub.at1.api.radio-browser.info"},
            ]

    class Sess:
        def get(self, *a, **k):
            return Resp()

    monkeypatch.setattr(api, "_get_session", lambda: Sess())
    hosts = api.get_api_hosts(force=True)
    assert set(hosts) == {
        "https://fi1.api.radio-browser.info",
        "https://at1.api.radio-browser.info",
        "https://de1.api.radio-browser.info",
        "https://sub.at1.api.radio-browser.info",
    }
    assert len(hosts) == 4


def test_discovery_failure_uses_fallback(monkeypatch):
    from radio_ps.core import api

    class BoomSession:
        def get(self, *a, **k):
            raise RuntimeError("offline")

    monkeypatch.setattr(api, "_get_session", lambda: BoomSession())
    result = api.get_api_hosts(force=True)
    assert set(result) == set(api.FALLBACK_HOSTS)


def test_fetch_stations_raises_on_network_failure(monkeypatch):
    from radio_ps.core import api

    class DownSession:
        def get(self, *a, **k):
            raise api.requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(api, "_get_session", lambda: DownSession())
    with pytest.raises(api.RadioBrowserError):
        api.fetch_stations("q")


def test_fetch_category_swallows_network_failure(data_dir, monkeypatch):
    from radio_ps.core import api
    from radio_ps.services import station_service as ss

    class DownSession:
        def get(self, *a, **k):
            raise api.requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(api, "_get_session", lambda: DownSession())
    monkeypatch.setattr(ss, "_cache", {})
    monkeypatch.setattr(ss, "_disk_loaded", True)
    assert ss.fetch_category("jazz", use_cache=False) == []


def test_map_station_keeps_radio_browser_identity_fields():
    from radio_ps.core.api import _map_station

    st = _map_station(
        {
            "stationuuid": " 11111111-2222-3333-4444-555555555555 ",
            "name": "X",
            "url": "https://a.example/s",
            "countrycode": "IN",
            "language": "hindi,english",
            "homepage": "https://a.example/",
        }
    )
    assert st["stationuuid"] == "11111111-2222-3333-4444-555555555555"
    assert st["countrycode"] == "IN"
    assert st["language"] == "hindi,english"
    assert st["homepage"] == "https://a.example/"
    # Missing / malformed values become empty strings, never None.
    bare = _map_station({"name": "X", "url": "https://a.example/s", "stationuuid": None})
    assert bare["stationuuid"] == "" and bare["countrycode"] == ""
    assert bare["language"] == "" and bare["homepage"] == ""


def test_register_click_skips_bad_uuid(monkeypatch):
    from radio_ps.core import api

    calls = []

    class Sess:
        def get(self, url, **kwargs):
            calls.append(url)
            raise AssertionError("no request expected for a bad UUID")

    monkeypatch.setattr(api, "_get_session", lambda: Sess())
    monkeypatch.delenv("RADIO_PS_NO_CLICKS", raising=False)
    for bad in ("", "not-a-uuid", "1234", "zzzzzzzz-zzzz-zzzz-zzzz-zzzzzzzzzzzz"):
        api.register_click(bad)
    assert calls == []


def test_register_click_requests_url_endpoint(monkeypatch):
    from radio_ps.core import api

    calls = []

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"ok": True, "url": "https://a.example/s"}

    class Sess:
        def get(self, url, **kwargs):
            calls.append(url)
            return Resp()

    monkeypatch.setattr(api, "_get_session", lambda: Sess())
    monkeypatch.setattr(api, "get_api_hosts", lambda force=False: ["https://de1.example"])
    monkeypatch.delenv("RADIO_PS_NO_CLICKS", raising=False)
    uuid = "11111111-2222-3333-4444-555555555555"
    api.register_click(uuid)
    assert calls == [f"https://de1.example/json/url/{uuid}"]


def test_register_click_respects_env_and_never_raises(monkeypatch):
    from radio_ps.core import api

    calls = []

    class Sess:
        def get(self, url, **kwargs):
            calls.append(url)
            raise api.requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(api, "_get_session", lambda: Sess())
    monkeypatch.setattr(api, "get_api_hosts", lambda force=False: ["https://de1.example"])
    uuid = "11111111-2222-3333-4444-555555555555"

    monkeypatch.setenv("RADIO_PS_NO_CLICKS", "1")
    api.register_click(uuid)
    assert calls == []

    monkeypatch.delenv("RADIO_PS_NO_CLICKS", raising=False)
    api.register_click(uuid)  # must not raise even though the network is down
    assert calls == [f"https://de1.example/json/url/{uuid}"]


def test_search_stations_builds_radio_browser_params(monkeypatch):
    from radio_ps.core import api

    calls = []

    def fake_get(path, params, timeout=None):
        calls.append((path, dict(params)))
        return []

    monkeypatch.setattr(api, "_get", fake_get)
    api.search_stations(name="jazz", language="hindi", tag="news", countrycode="IN", limit=100)
    path, params = calls[-1]
    assert path == "/json/stations/search"
    assert params == {
        "name": "jazz",
        "language": "hindi",
        "tag": "news",
        "countrycode": "IN",
        "limit": 100,
        "hidebroken": "true",
        "order": "clickcount",
        "reverse": "true",
    }
    api.search_stations(name="jazz", order="random")
    assert calls[-1][1]["order"] == "random"
    assert "reverse" not in calls[-1][1]
    api.search_stations()
    params = calls[-1][1]
    assert "name" not in params and "tag" not in params and "countrycode" not in params
    assert params["hidebroken"] == "true"


def test_category_queries_use_real_filters():
    from radio_ps.core.config import CATEGORY_QUERIES

    assert CATEGORY_QUERIES["top"][0] == {"countrycode": "IN"}
    assert {} in CATEGORY_QUERIES["top"]
    assert {"language": "hindi"} in CATEGORY_QUERIES["hindi"]
    assert {"tag": "bollywood"} in CATEGORY_QUERIES["hindi"]
    assert CATEGORY_QUERIES["kannada"] == [{"language": "kannada"}, {"name": "kannada"}]
    assert CATEGORY_QUERIES["jazz"] == [{"tag": "jazz"}]
    assert CATEGORY_QUERIES["rock"] == [{"tag": "rock"}, {"tag": "classic rock"}]


def test_kannada_category_requests_both_queries_and_dedupes(data_dir, monkeypatch):
    from radio_ps.services import station_service as ss

    seen = []
    base = {"stationuuid": "u1", "name": "Oye", "url": "https://o.example/live"}
    schon = {**base, "language": "kannada"}
    dup = {**base, "language": "kannada"}
    only = {
        "stationuuid": "u2",
        "name": "Shaiva",
        "url": "https://s.example/live",
        "language": "kannada",
    }

    def fake_search(**kwargs):
        seen.append(kwargs)
        if kwargs.get("language") == "kannada":
            return [dict(schon)]
        if kwargs.get("name") == "kannada":
            return [dict(dup), dict(only)]
        return []

    monkeypatch.setattr(ss, "search_stations", fake_search)
    monkeypatch.setattr(ss, "_cache", {})
    monkeypatch.setattr(ss, "_disk_loaded", True)
    out = ss.fetch_category("kannada", use_cache=False)
    assert [c.get("language") for c in seen] == ["kannada", None]
    assert [c.get("name") for c in seen] == [None, "kannada"]
    assert [s["name"] for s in out] == ["Oye", "Shaiva"]


def test_category_dedupes_normalized_urls_and_prefers_https(data_dir, monkeypatch):
    from radio_ps.services import station_service as ss

    def fake_search(**kwargs):
        return [
            {"stationuuid": "a", "name": "One", "url": "http://S.example:80/live/"},
            {"stationuuid": "b", "name": "One https", "url": "https://s.example/live;"},
            {"stationuuid": "c", "name": "Two", "url": "https://s.example/live?sid=2"},
            {"stationuuid": "d", "name": "Same name", "url": "https://other.example/live"},
        ]

    monkeypatch.setattr(ss, "search_stations", fake_search)
    monkeypatch.setattr(ss, "_cache", {})
    monkeypatch.setattr(ss, "_disk_loaded", True)
    out = ss.fetch_category("pop", use_cache=False)
    urls = [s["url"] for s in out]
    assert urls[0].startswith("https://s.example/live")  # https copy wins
    assert "Two" in [s["name"] for s in out]  # query string distinguishes stations
    assert "Same name" in [s["name"] for s in out]  # name alone does not dedupe
    assert len(out) == 3


def test_indian_categories_put_india_first(data_dir, monkeypatch):
    from radio_ps.services import station_service as ss

    def fake_search(**kwargs):
        return [
            {
                "stationuuid": "x",
                "name": "Foreign",
                "url": "https://f.example/live",
                "countrycode": "DE",
            },
            {
                "stationuuid": "y",
                "name": "India FM",
                "url": "https://i.example/live",
                "countrycode": "IN",
            },
        ]

    monkeypatch.setattr(ss, "search_stations", fake_search)
    monkeypatch.setattr(ss, "_cache", {})
    monkeypatch.setattr(ss, "_disk_loaded", True)
    out = ss.fetch_category("hindi", use_cache=False)
    assert [s["name"] for s in out] == ["India FM", "Foreign"]


def test_stations_by_uuid_requests_byuuid_endpoint(monkeypatch):
    from radio_ps.core import api

    calls = []

    def fake_get(path, params, timeout=None):
        calls.append((path, dict(params)))
        return [
            {
                "stationuuid": "u1",
                "name": "One",
                "url": "https://new.example/stream",
            }
        ]

    monkeypatch.setattr(api, "_get", fake_get)
    out = api.stations_by_uuid(["u1", "u2"])
    assert calls[0][0] == "/json/stations/byuuid"
    assert calls[0][1]["uuids"] == "u1,u2"
    assert [s["stationuuid"] for s in out] == ["u1"]
    assert api.stations_by_uuid([]) == []
    assert len(calls) == 1  # empty list performs no request


def test_fetch_stations_skips_non_dict_records(monkeypatch):
    from radio_ps.core import api

    monkeypatch.setattr(
        api,
        "_get",
        lambda *a, **k: ["junk", {"name": "Good", "url": "https://good.example/s"}],
    )
    assert [s["name"] for s in api.fetch_stations("q")] == ["Good"]


def test_get_skips_non_list_json_and_tries_next_mirror(monkeypatch):
    from radio_ps.core import api

    class Resp:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self.payload

    class Sess:
        def __init__(self):
            self.calls = []

        def get(self, url, **kwargs):
            self.calls.append(url)
            if len(self.calls) == 1:
                return Resp({"error": "rate limited"})
            return Resp([{"name": "ok"}])

    sess = Sess()
    monkeypatch.setattr(api, "_get_session", lambda: sess)
    monkeypatch.setattr(api, "get_api_hosts", lambda force=False: ["https://a.example", "https://b.example"])
    assert api._get("/json/stations/search", {}) == [{"name": "ok"}]
    assert len(sess.calls) == 2


def test_map_station_clamps_non_finite_int_fields():
    from radio_ps.core.api import _map_station

    st = _map_station(
        {
            "name": "x",
            "url": "https://a.example/s",
            "bitrate": float("inf"),
            "votes": float("nan"),
        }
    )
    assert st["bitrate"] == 0 and st["votes"] == 0


def test_version_single_source_of_truth():
    import radio_ps
    from radio_ps.main import __version__ as main_ver
    from radio_ps.ui import cli_ui

    assert main_ver == radio_ps.__version__
    assert cli_ui._APP_VER == radio_ps.__version__
    assert isinstance(radio_ps.__version__, str) and radio_ps.__version__


def test_station_cache_survives_restart(data_dir):
    # The category cache must persist to disk and come back on next launch.
    from radio_ps.services import station_service as ss

    ss._cache.clear()
    ss._disk_loaded = False
    cached = [{"url": "http://persist", "name": "Persist FM", "bitrate": 128}]
    ss._cache["top"] = (time.time(), [dict(cached[0])])
    ss._save_cache_disk()

    ss._cache.clear()  # simulate a process restart
    ss._disk_loaded = False
    out = ss.fetch_category("top")  # cache hit → no network
    assert out == cached


def test_refresh_backoff_grows_and_caps():
    from radio_ps.core.config import REFRESH_INTERVAL
    from radio_ps.services.station_service import _next_refresh_interval as nxt

    assert nxt(0) == float(REFRESH_INTERVAL)
    assert nxt(-3) == float(REFRESH_INTERVAL)  # negative streak guarded
    assert nxt(1) == float(REFRESH_INTERVAL) * 2
    assert nxt(99) == 3600.0  # capped at 1 hour
