"""
utils/storage.py - Persistent JSON storage (favorites, recent, session).
All data files stored in %APPDATA%\\PowerShellRadioPro (override with
RADIO_PS_DATA_DIR). All writes are atomic (tmp + os.replace) to prevent
corruption. Legacy data written into the old in-package location is
migrated once on first load.
"""

from __future__ import annotations

import json
import os
import shutil

from radio_ps.utils.logger import log
from radio_ps.utils.paths import get_app_data_dir

MAX_RECENT = 20


def get_data_dir() -> str:
    return get_app_data_dir()


def _file(name: str) -> str:
    d = get_app_data_dir()
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, name)


def fav_file() -> str:
    return _file("favorites.json")


def recent_file() -> str:
    return _file("recent.json")


def session_file() -> str:
    return _file("session.json")


_migrated = False
_recovery_warnings: list[str] = []


def pop_recovery_warnings() -> list[str]:
    """Return and clear data-recovery warnings since the last call."""
    global _recovery_warnings
    warnings = _recovery_warnings
    _recovery_warnings = []
    return warnings


def _warn_recovery(message: str) -> None:
    if message in _recovery_warnings:
        return
    _recovery_warnings.append(message)
    log(message, "warning")


def _ensure_migrated() -> None:
    """One-time migration of JSON data from the legacy in-package location."""
    global _migrated
    if _migrated:
        return
    _migrated = True
    # Legacy dir was <pkg>/radio_ps derived from this file's old parents.
    here = os.path.dirname(os.path.abspath(__file__))
    legacy = os.path.normpath(os.path.join(here, "..", "..", "radio_ps"))
    for name in ("favorites.json", "recent.json", "session.json", "blocked.json"):
        dst = _file(name)
        src = os.path.join(legacy, name)
        try:
            if os.path.exists(src) and not os.path.exists(dst):
                shutil.copyfile(src, dst)
                log(f"Migrated {name} from {legacy}", "info")
        except OSError as e:
            log(f"Migration of {name} failed: {e}", "warning")


# Atomic write + read helpers


def _json_is_valid(path: str) -> bool:
    try:
        with open(path, "r", encoding="utf-8") as f:
            json.load(f)
        return True
    except (OSError, ValueError):
        return False


def _backup_existing(path: str) -> None:
    if not os.path.exists(path) or not _json_is_valid(path):
        return
    bak_tmp = path + ".bak.tmp"
    try:
        shutil.copyfile(path, bak_tmp)
        os.replace(bak_tmp, path + ".bak")
    except OSError as e:
        log(f"Failed to back up {path}: {e}", "warning")
        try:
            os.remove(bak_tmp)
        except OSError:
            pass


def _atomic_write(path: str, data, *, keep_backup: bool = True) -> bool:
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        if keep_backup:
            _backup_existing(path)
        os.replace(tmp, path)
        return True
    except OSError as e:
        log(f"Failed to write {path}: {e}", "error")
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _read_json(path: str, expected_type: type):
    """Return (data, error); a missing file returns (None, None)."""
    if not os.path.exists(path):
        return None, None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, expected_type):
            return None, ValueError(f"expected {expected_type.__name__}")
        return data, None
    except (OSError, ValueError) as e:
        return None, e


def _load_json_with_recovery(path: str, expected_type: type):
    data, err = _read_json(path, expected_type)
    if err is None:
        return data
    name = os.path.basename(path)
    backup_data, backup_err = _read_json(path + ".bak", expected_type)
    if backup_data is not None and backup_err is None:
        _atomic_write(path, backup_data, keep_backup=False)
        _warn_recovery(f"Recovered {name} from backup")
        return backup_data
    _warn_recovery(f"Could not read {name}: {err}")
    return None


# Station record sanitation for hand-edited / corrupt JSON files


_TEXT_FIELDS = (
    "name",
    "country",
    "tags",
    "codec",
    "logo",
    "stationuuid",
    "countrycode",
    "language",
    "homepage",
)
_INT_FIELDS = ("bitrate", "votes")


def _clean_station(d: object) -> dict | None:
    """Return a UI-safe station dict, or None when the record is unusable.

    Missing keys stay missing so save/load round-trips stay byte-identical;
    present keys with malformed types are normalized to safe defaults.
    """
    if not isinstance(d, dict):
        return None
    url = d.get("url")
    if not isinstance(url, str) or not url:
        return None
    out = dict(d)
    for key in _TEXT_FIELDS:
        if key in out and not isinstance(out[key], str):
            out[key] = "Unknown" if key == "name" else ""
    for key in _INT_FIELDS:
        if key in out:
            try:
                out[key] = int(out[key])
            except (TypeError, ValueError, OverflowError):
                out[key] = 0
    if "volume" in out:
        # Per-station volume (from `v save`): keep only a valid 0-100 int.
        vol = out["volume"]
        ok = isinstance(vol, int) and not isinstance(vol, bool) and 0 <= vol <= 100
        if not ok:
            out.pop("volume", None)
    return out


# Favorites


def load_favorites() -> list[dict]:
    _ensure_migrated()
    data = _load_json_with_recovery(fav_file(), list)
    if data is None:
        return []
    if data and isinstance(data[0], str):
        return [
            {
                "name": "Saved Station",
                "url": u,
                "logo": "",
                "country": "",
                "tags": "",
                "bitrate": 0,
                "votes": 0,
            }
            for u in data
            if isinstance(u, str) and u
        ]
    cleaned = (_clean_station(d) for d in data)
    return [s for s in cleaned if s is not None]


def save_favorites(data: list[dict]) -> bool:
    return _atomic_write(fav_file(), data)


# Recently Played


def load_recent() -> list[dict]:
    _ensure_migrated()
    data = _load_json_with_recovery(recent_file(), list)
    if data is None:
        return []
    cleaned = (_clean_station(d) for d in data)
    return [s for s in cleaned if s is not None][:MAX_RECENT]


def save_recent(data: list[dict]) -> bool:
    return _atomic_write(recent_file(), data[:MAX_RECENT])


# Blocked stations (by stationuuid or URL)


def blocked_file() -> str:
    return _file("blocked.json")


def load_blocked() -> list[str]:
    data = _load_json_with_recovery(blocked_file(), list)
    if data is None:
        return []
    return [k for k in data if isinstance(k, str) and k]


def save_blocked(items: list[str]) -> bool:
    return _atomic_write(blocked_file(), [k for k in items if isinstance(k, str) and k])


# Track history (song titles heard, newest last)

MAX_HISTORY = 200


def history_file() -> str:
    return _file("history.json")


def _clean_history_entry(d: object) -> dict | None:
    """Keep only usable history records; missing fields become empty strings."""
    if not isinstance(d, dict):
        return None
    out = {}
    for key in ("time", "station", "title"):
        value = d.get(key, "")
        out[key] = value if isinstance(value, str) else ""
    return out


def load_history() -> list[dict]:
    data = _load_json_with_recovery(history_file(), list)
    if data is None:
        return []
    cleaned = (_clean_history_entry(d) for d in data)
    return [h for h in cleaned if h is not None][-MAX_HISTORY:]


def save_history(items: list[dict]) -> bool:
    cleaned = [h for h in (_clean_history_entry(d) for d in items) if h is not None]
    return _atomic_write(history_file(), cleaned[-MAX_HISTORY:])


# Session


def _valid_eq_preset(value: object) -> str | None:
    """Return a known EQ preset name, or None when the value is unusable."""
    if not isinstance(value, str):
        return None
    from radio_ps.core.equalizer import Equalizer

    if value in Equalizer.PRESETS:
        return value
    return None


def _valid_eq_custom(value: object) -> list[float] | None:
    if not isinstance(value, list) or len(value) != 10:
        return None
    try:
        bands = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    if any(b != b or b < -20.0 or b > 20.0 for b in bands):  # NaN or out of range
        return None
    return bands


def load_session() -> dict:
    _ensure_migrated()
    defaults = {"volume": 70, "last_station": None}
    data = _load_json_with_recovery(session_file(), dict)
    if data is None:
        return defaults
    try:
        volume = max(0, min(100, int(data.get("volume", 70))))
    except (TypeError, ValueError):
        volume = 70
    last = _clean_station(data.get("last_station"))
    session: dict = {"volume": volume, "last_station": last}
    # Optional keys are included only when present and valid, so old session
    # files (and the existing equality tests) are unchanged.
    preset = _valid_eq_preset(data.get("eq_preset"))
    if preset is not None:
        session["eq_preset"] = preset
    custom = _valid_eq_custom(data.get("eq_custom"))
    if custom is not None:
        session["eq_custom"] = custom
    muted = data.get("muted")
    if isinstance(muted, bool):
        session["muted"] = muted
    buffer = data.get("buffer")
    if isinstance(buffer, int) and not isinstance(buffer, bool) and 1 <= buffer <= 30:
        session["buffer"] = buffer
    device = data.get("device")
    if isinstance(device, str) and device:
        session["device"] = device
    return session


def save_session(
    volume: int,
    last_station: dict | None,
    *,
    eq_preset: str = "None",
    eq_custom: list[float] | None = None,
    muted: bool = False,
    buffer: int | None = None,
    device: str | None = None,
) -> bool:
    payload: dict = {"volume": volume, "last_station": last_station}
    if eq_preset and eq_preset != "None":
        payload["eq_preset"] = eq_preset
    if eq_custom is not None:
        payload["eq_custom"] = list(eq_custom)
    if muted:
        payload["muted"] = True
    if buffer is not None and buffer != 3:
        payload["buffer"] = int(buffer)
    if device:
        payload["device"] = device
    return _atomic_write(session_file(), payload)
