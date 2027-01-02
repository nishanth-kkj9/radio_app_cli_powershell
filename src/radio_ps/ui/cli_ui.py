"""
ui/cli_ui.py — PowerShell Radio Pro — Rich terminal UI
Windows-native: uses python-vlc, no cava, no WSL2, no Linux tools.

Overlap fix (v3.1):
  • Live object is re-created each REPL iteration — no stale cursor-position resume
  • _sep() helper enforces one blank line before and after every table/panel
  • Rule separator anchors Now Playing panel so it never collides with output above
"""

from __future__ import annotations

import difflib
import os
import re
import subprocess
import sys
import time
from typing import Callable
from urllib.parse import urlparse

import requests
import threading
import random as _random
import datetime
import unicodedata

try:
    # Availability probe: importing readline enables line editing on POSIX.
    import readline  # noqa: F401
except ImportError:
    pass

from rich.cells import cell_len
from rich.console import Console
from rich.markup import escape
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich.rule import Rule
from rich import box

from radio_ps import __version__
from radio_ps.core.config import CATEGORIES
from radio_ps.core.player import RadioPlayer
from radio_ps.core.api import is_safe_url, register_click, search_stations, stations_by_uuid
from radio_ps.services.station_service import (
    fetch_category,
    preload_categories,
    get_preload_status,
    start_refresh_timer,
    stop_refresh_timer,
    refresh_categories,
)
from radio_ps.utils.storage import (
    load_favorites,
    save_favorites,
    load_recent,
    save_recent,
    load_history,
    save_history,
    load_blocked,
    save_blocked,
    load_session,
    save_session,
    pop_recovery_warnings,
    get_data_dir,
)
from radio_ps.utils.logger import log, get_log_path
from radio_ps.utils.m3u import dump_m3u, parse_m3u
from radio_ps.utils.power import keep_awake, shutdown_keep_awake
from radio_ps.utils import paths
from radio_ps.ui.art import render_logo, render_sixel, volume_bar, art_mode


# ── Constants ──────────────────────────────────────────────────────────────────

_SPINNER = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
_MAX_MARQUEE = 60
PAGE_SIZE = 20
_SEARCH_LIMIT = 100
_M3U_MAX_BYTES = 512 * 1024
_APP_NAME = "PowerShell Radio Pro"
_APP_VER = __version__  # single source of truth: radio_ps.__init__
_NO_STATIONS_MSG = "[yellow]No stations loaded[/yellow] [dim]— try 'cat top' or 'ls'[/dim]"

# ── Startup logo ───────────────────────────────────────────────────────────────

_LOGO_ART = [
    "  ____  ____     ____          _ _ ",
    " |  _ \\/ ___|   |  _ \\ __ _ __| (_) ___",
    " | |_) \\___ \\   | |_) / _` / _` | |/ _ \\",
    " |  __/ ___) |  |  _ < (_| | (_| | | (_) |",
    " |_|   |____/   |_|\\_\\__,_|\\__,_|_|\\___/",
]

_GRAD_FROM = (56, 224, 255)  # bright cyan
_GRAD_TO = (255, 94, 190)  # hot pink


def _gradient_logo() -> Text:
    """Render the startup ASCII logo with a horizontal cyan→pink gradient."""
    t = Text()
    for line in _LOGO_ART:
        n = max(1, len(line) - 1)
        for i, ch in enumerate(line):
            f = i / n
            r = int(_GRAD_FROM[0] + (_GRAD_TO[0] - _GRAD_FROM[0]) * f)
            g = int(_GRAD_FROM[1] + (_GRAD_TO[1] - _GRAD_FROM[1]) * f)
            b = int(_GRAD_FROM[2] + (_GRAD_TO[2] - _GRAD_FROM[2]) * f)
            t.append(ch, style=f"bold #{r:02x}{g:02x}{b:02x}")
        t.append("\n")
    return t


# state label -> (display, style)
_STATE_UI = {
    "idle": ("○ Idle", "cyan"),
    "playing": ("▶ Playing", "bold green"),
    "paused": ("⏸ Paused", "yellow"),
    "opening": ("◌ Connecting…", "yellow"),
    "buffering": ("◌ Buffering…", "yellow"),
    "reconnecting": ("↻ Reconnecting…", "yellow"),
    "stopped": ("■ Stopped", "red"),
    "ended": ("■ Ended", "red"),
    "error": ("✖ Error", "bold red"),
}


# ── Helpers ────────────────────────────────────────────────────────────────────


def _strip_controls(value: object) -> str:
    """Remove C0/C1 control characters before untrusted text reaches a terminal."""
    return "".join(ch for ch in str(value) if unicodedata.category(ch) != "Cc")


def _clean_name(name: str) -> str:
    """Tidy a station name without cutting real information out of it.

    Station names like "Radio City - Hindi" or "(90.4) Community FM" used to
    lose part of their name; only control characters, extra whitespace and
    stray leading/trailing hyphens are removed now.
    """
    if not name:
        return "Unknown Station"
    cleaned = re.sub(r"\s+", " ", _strip_controls(name)).strip()
    cleaned = re.sub(r"^[\s-]+|[\s-]+$", "", cleaned)
    return cleaned or "Unknown Station"


_TITLE_FILE_ENDINGS = (".m3u8", ".mp3", ".aac", ".pls")


def _display_title(raw: str, url: str) -> str:
    """Return a stream's track title, or "" when raw looks like a URL fragment.

    VLC reports the URL's filename (or query string) as Title when a stream
    has no ICY metadata. Those are hidden, but a real title may contain '?'.
    """
    title = _strip_controls(raw or "").strip()
    if not title:
        return ""
    basename = os.path.basename((url or "").split("?")[0])
    if basename and title == basename:
        return ""
    lowered = title.lower()
    looks_like_url = "?" in title or "=" in title or lowered.endswith(_TITLE_FILE_ENDINGS)
    if " " not in title and looks_like_url:
        return ""
    return title


def _quality_badge(bitrate: int, codec: str = "") -> str:
    """Show the real bitrate and codec (e.g. `128k MP3`), with a colour tier.

    Bitrates of 0 or above 320 are treated as unknown (Radio Browser data
    sometimes holds junk there). Codec `UNKNOWN` is omitted, and multi-codec
    strings such as `AAC,H.264` show only the first codec.
    """
    try:
        rate = int(bitrate)
    except (TypeError, ValueError):
        rate = 0
    name = _strip_controls(codec or "").split(",")[0].strip()
    if name.upper() == "UNKNOWN":
        name = ""
    if rate <= 0 or rate > 320:
        return "[dim]—[/dim]"
    label = f"{rate}k {name}".strip()
    if rate >= 256:
        return f"[bold green]{label}[/bold green]"
    if rate >= 128:
        return f"[green]{label}[/green]"
    return f"[dim]{label}[/dim]"


def _fmt_elapsed(s: int) -> str:
    h, r = divmod(s, 3600)
    m, s = divmod(r, 60)
    return f"{h}h {m:02d}m {s:02d}s" if h else f"{m}:{s:02d}"


def _truncate(text: str, max_len: int) -> str:
    """Truncate to `max_len` terminal cells (CJK/emoji count as 2 cells)."""
    if cell_len(text) <= max_len:
        return text
    if max_len <= 0:
        return ""
    limit = max_len - 1 if max_len >= 2 else max_len
    out = []
    used = 0
    for ch in text:
        w = cell_len(ch)
        if used + w > limit:
            break
        out.append(ch)
        used += w
    return "".join(out) + ("…" if max_len >= 2 else "")


def _esc(value: object) -> str:
    """Escape untrusted text before it is parsed as Rich markup."""
    return escape(_strip_controls(value))


_COUNTRY_ALIASES = {
    "united states of america": "USA",
    "united states": "USA",
    "usa": "USA",
    "united kingdom of great britain and northern ireland": "UK",
    "united kingdom": "UK",
    "russian federation": "Russia",
    "netherlands (kingdom of the)": "Netherlands",
    "kingdom of the netherlands": "Netherlands",
}


def _short_country(name: str, max_len: int = 14) -> str:
    """Compact a country name for the table: drop 'The', alias long names."""
    name = _strip_controls(name)
    if not name:
        return ""
    n = name.strip()
    n = re.sub(r"^the\s+", "", n, flags=re.IGNORECASE)
    n = n.split(",")[0].split("(")[0].strip()
    n = _COUNTRY_ALIASES.get(n.lower(), n)
    return _truncate(n, max_len)


_COMMAND_NAMES = (
    "h",
    "help",
    "ls",
    "list",
    "now",
    "playing",
    "p",
    "play",
    "n",
    "next",
    "b",
    "prev",
    "r",
    "rand",
    "random",
    "s",
    "cat",
    "sort",
    "page",
    "v",
    "m",
    "buffer",
    "f",
    "fav",
    "eq",
    "history",
    "like",
    "copy",
    "add",
    "export",
    "import",
    "lucky",
    "block",
    "blocked",
    "unblock",
    "undo",
    "devices",
    "device",
    "record",
    "stoprec",
    "stop",
    "stopplay",
    "pause",
    "pp",
    "sleep",
    "info",
    "refresh",
    "vlcinfo",
    "datadir",
    "log",
    "preload_status",
    "clean",
    "cls",
    "clear",
    "q",
    "quit",
    "exit",
)


# Full words users often type for short commands (`serach` -> `s`).
_COMMAND_WORDS = {
    "search": "s",
    "volume": "v",
    "mute": "m",
    "favorite": "f",
    "favourite": "f",
    "equalizer": "eq",
    "category": "cat",
    "categories": "cat",
    "quit": "q",
    "help": "h",
    "pause": "pp",
    "random": "r",
    "next": "n",
    "previous": "b",
    "record": "record",
    "stoprec": "stoprec",
    "clean": "clean",
}


def _copy_to_clipboard(text: str) -> bool:
    """Put `text` on the Windows clipboard as UTF-16 so Indic text survives."""
    if sys.platform != "win32":
        return False
    try:
        payload = b"\xff\xfe" + text.encode("utf-16-le")
        result = subprocess.run(
            ["clip.exe"],
            input=payload,
            timeout=2,
            check=False,
        )
        return result.returncode == 0
    except Exception as e:
        log(f"Clipboard copy failed: {e}", "debug")
        return False


def _suggest_command(cmd: str) -> str | None:
    """Closest known command for a typo, or None when nothing is close."""
    lowered = cmd.lower()
    matches = difflib.get_close_matches(lowered, _COMMAND_NAMES, n=1, cutoff=0.6)
    if matches:
        return matches[0]
    # Try descriptive words too, so `serach` suggests `s`.
    word_matches = difflib.get_close_matches(lowered, _COMMAND_WORDS, n=1, cutoff=0.6)
    if word_matches:
        return _COMMAND_WORDS[word_matches[0]]
    # Transpositions like `stpo` do not always clear the cutoff.
    if len(lowered) >= 3:
        sorted_cmd = sorted(lowered)
        for name in _COMMAND_NAMES:
            if len(name) >= 2 and sorted(name) == sorted_cmd:
                return name
    return None


_SEARCH_FILTER_KEYS = {
    "country": "countrycode",
    "countrycode": "countrycode",
    "lang": "language",
    "language": "language",
    "tag": "tag",
}


def parse_search(args: list[str]) -> dict[str, str]:
    """Turn `s` arguments into Radio Browser search filters.

    Recognised `key:value` words become filters (`country:IN` -> countrycode,
    `lang:hindi` -> language, `tag:news` -> tag); every other word stays part
    of the station-name query (so `Radio 1: Hits` keeps the colon word).
    """
    filters: dict[str, str] = {}
    name_words: list[str] = []
    for word in args:
        key, sep, value = word.partition(":")
        mapped = _SEARCH_FILTER_KEYS.get(key.lower()) if sep else None
        if mapped and value:
            filters[mapped] = value
        else:
            name_words.append(word)
    return {"name": " ".join(name_words), **filters}


def _match_preset(token: str, presets: dict) -> str | None:
    """
    Resolve user input to an EQ preset key.
    Exact (case-insensitive) → unique prefix → unique substring → None.
    """
    lowered = token.strip().lower()
    keys = list(presets.keys())
    for k in keys:
        if k.lower() == lowered:
            return k
    starts = [k for k in keys if k.lower().startswith(lowered)]
    if len(starts) == 1:
        return starts[0]
    contains = [k for k in keys if lowered in k.lower()]
    if len(contains) == 1:
        return contains[0]
    return None


# ── RadioCLI ───────────────────────────────────────────────────────────────────


def _stdout_is_tty() -> bool:
    try:
        return bool(sys.stdout.isatty())
    except Exception:
        return False


class RadioCLI:
    def __init__(self, force_terminal: bool | None = None):
        # Only force terminal mode on a real terminal: when output is piped
        # (tests, `radio | file`, scripts) Rich must not write ANSI escapes.
        if force_terminal is None:
            force_terminal = _stdout_is_tty()
        self._console = Console(
            force_terminal=force_terminal,
            color_system="truecolor" if force_terminal else None,
        )
        self._player = None
        self._stations: list[dict] = []
        self._current: int | None = 0
        self._last_url: str | None = None
        self._last_station: dict | None = None
        self._confirmed_station: dict | None = None
        self._page = 0
        self._reader: Callable[[], str] | None = None
        self._category = "top"
        self._favorites: list[dict] = []
        self._recent: list[dict] = []
        self._history: list[dict] = []
        self._history_loaded = False
        self._blocked: list[str] = []
        self._fav_undo: list[tuple] = []
        self._click_reported_url: str | None = None
        self._recording = False
        self._recording_path = None
        self._recording_timer: threading.Thread | None = None
        self._sleep_thread: threading.Thread | None = None
        self._sleep_cancel = threading.Event()
        self._sleep_target: float | None = None  # time.monotonic() deadline
        self._start_time: float | None = None
        self._paused_at: float | None = None

    def run(self, start_category: str | None = None, resume: bool = True) -> None:
        self._init_player()
        self._load_data()
        requested = start_category or "top"
        cat = requested if requested in self._category_keys() else "top"
        self._category = cat
        self._show_welcome()
        self._show_data_warnings()
        if cat != requested:
            self._console.print(
                f"[yellow]Unknown category '{_esc(requested)}' — starting with top[/yellow]"
            )
        self._fetch_initial(cat)
        if resume:
            self._resume_session()
        self._cmd_loop()

    # ── Init ────────────────────────────────────────────────────────────────────

    def _init_player(self) -> None:
        self._player = RadioPlayer(
            on_permanent_failure=self._on_permanent_failure,
            on_playing=self._on_playing,
        )
        session = load_session()
        vol = session.get("volume", 70)
        self._player.set_volume(vol)
        self._confirmed_station = session.get("last_station")
        self._restore_audio_state(session)
        log("Player initialized", "info")

    def _restore_audio_state(self, session: dict) -> None:
        """Apply saved EQ preset and mute state from the session."""
        custom = session.get("eq_custom")
        if custom and len(custom) == 10:
            self._player.equalizer.set_custom_bands(list(custom))
        preset = session.get("eq_preset")
        if preset and preset != "None":
            try:
                self._player.toggle_equalizer(True)
                self._player.set_equalizer_preset(preset)
            except Exception as e:
                log(f"Could not restore EQ preset {preset!r}: {e}", "warning")
        if session.get("muted"):
            self._player.toggle_mute()
        buffer = session.get("buffer")
        if isinstance(buffer, int) and 1 <= buffer <= 30:
            try:
                self._player.set_buffer(buffer)
            except Exception as e:
                log(f"Could not restore buffer {buffer}: {e}", "warning")
        device = session.get("device")
        if isinstance(device, str) and device:
            if not self._player.set_output_device(device):
                log(f"Saved audio device {device!r} not available; using default", "warning")

    def _resume_session(self) -> None:
        """Re-play the last station from session.json once the list is loaded.

        Must run after the station list is fetched: the previous code played it
        during ``_init_player()`` before anything was loaded, which left the UI
        showing station 1 while an unrelated stream was actually playing.
        """
        session = load_session()
        last = session.get("last_station")
        if not last:
            return
        url = last.get("url")
        if not url:
            return
        seen = {s.get("url") for s in self._stations}
        if url in seen:
            idx = next(i for i, s in enumerate(self._stations) if s.get("url") == url)
        else:
            # Last station may not be in this category — keep it as station 0.
            self._stations.insert(0, last)
            idx = 0
        self._current = idx
        self._last_url = url
        prev_station = self._last_station
        self._last_station = last
        self._click_reported_url = None
        if self._player.play(url):
            self._start_time = time.time()
            self._paused_at = None
            name = _clean_name(last.get("name") or url)
            self._console.print(
                f"[green]Resumed: {_esc(name)}[/green]  [dim](type 'stop' to stop)[/dim]"
            )
        else:
            self._last_station = prev_station
            log(f"Could not resume last station: {url}", "warning")

    def _load_data(self) -> None:
        self._favorites = load_favorites()
        self._recent = load_recent()
        self._history = load_history()
        self._history_loaded = True
        self._blocked = load_blocked()
        log(f"Loaded {len(self._favorites)} favorites, {len(self._recent)} recent", "info")

    def _save_session(self) -> None:
        if not self._player:
            return
        eq = self._player.equalizer
        preset = eq.current_preset if eq.enabled else "None"
        custom = eq.get_custom_bands() if eq.current_preset == "Custom" else None
        save_session(
            self._player.get_volume(),
            self._confirmed_station,
            eq_preset=preset,
            eq_custom=custom,
            muted=self._player.is_muted(),
            buffer=self._player.get_buffer(),
            device=self._player.get_output_device(),
        )

    def _on_playing(self, url: str) -> None:
        """Playback confirmed by VLC (called on a VLC thread — no libvlc here).

        Only a confirmation for the station currently selected counts, so a
        stale event for the previous stream is ignored. Recent/session are
        written once the stream really started, not when play was requested.
        """
        station = self._last_station
        if not station or station.get("url") != url:
            return
        self._confirmed_station = station
        keep_awake(True)
        self._add_recent(station)
        self._save_session()
        # Report the play once per user-initiated play (reconnects also emit
        # Playing, but they are not new listens).
        if self._click_reported_url != url:
            self._click_reported_url = url
            token = station.get("stationuuid") or ""
            if token:
                threading.Thread(
                    target=register_click,
                    args=(token,),
                    daemon=True,
                    name="click-register",
                ).start()

    def _show_data_warnings(self) -> None:
        for warning in pop_recovery_warnings():
            self._console.print(f"[yellow]Warning: {_esc(warning)}[/yellow]")

    def _print_banner(self, show_hints: bool = True) -> None:
        """Render the startup header responsively so narrow consoles don't shred it."""
        width = self._console.width or 80
        if width >= 46:
            self._console.print(_gradient_logo())
        name = Text("  ")
        name.append("♪ ", style="bold magenta")
        name.append(_APP_NAME, style="bold cyan")
        name.append(f" v{_APP_VER}", style="dim")
        subtitle = "Internet radio for Windows PowerShell"
        if len(name.plain) + 5 + len(subtitle) <= width:
            name.append("  ·  ", style="dim")
            name.append(subtitle, style="italic dim")
            self._console.print(name)
        else:
            self._console.print(name)
            self._console.print(Text("    " + subtitle, style="italic dim"))
        if show_hints:
            tokens = [
                ("p <n>", "play"),
                ("cat hindi", "categories"),
                ("s", "search"),
                ("v", "volume"),
                ("stop", "stop"),
                ("eq", "audio"),
                ("record", "rec"),
                ("h", "help"),
                ("q", "quit"),
            ]
            line = Text("    ")
            line_len = 4
            limit = max(20, width - 1)
            for keys, desc in tokens:
                token_len = len(keys) + 1 + len(desc)
                sep_len = 0 if line_len == 4 else 3
                if line_len > 4 and line_len + sep_len + token_len > limit:
                    self._console.print(line)
                    line = Text("    ")
                    line_len = 4
                    sep_len = 0
                if sep_len:
                    line.append("   ", style="dim")
                    line_len += sep_len
                line.append(keys, style="bold cyan")
                line.append(f" {desc}", style="dim")
                line_len += token_len
            self._console.print(line)
        self._console.print(Rule(style="dim cyan"))

    def _show_welcome(self) -> None:
        self._console.print()
        self._print_banner(show_hints=True)

    def _fetch_initial(self, category: str) -> None:
        try:
            with self._console.status(f"[cyan]Loading {_esc(category)}…[/cyan]", spinner="dots"):
                self._load_category(category)
        except Exception as e:
            self._console.print(
                f"[red]Could not load '{_esc(category)}': {_esc(e)}[/red] "
                "[dim]Try 'refresh' or another category.[/dim]"
            )
        self._list_stations()
        threading.Thread(target=preload_categories, daemon=True, name="preload").start()
        start_refresh_timer()
        self._sep()

    # ── Core ───────────────────────────────────────────────────────────────────

    def _load_category(self, category: str) -> None:
        if category == "favorites":
            self._stations = self._favorites.copy()
        elif category == "recent":
            self._stations = self._recent.copy()
        else:
            self._stations = fetch_category(category)
        self._stations = self._filter_blocked(self._stations)
        self._category = category
        self._page = 0
        self._sync_current()

    def _current_index(self) -> int | None:
        """Resolve the playing (or last selected) station by URL."""
        url = self._player.get_current_url() if self._player else None
        if not url:
            url = self._last_url
        if url:
            for i, s in enumerate(self._stations):
                if s.get("url") == url:
                    return i
            return None
        if self._current is not None and 0 <= self._current < len(self._stations):
            return self._current
        return None

    def _sync_current(self) -> None:
        url = self._player.get_current_url() if self._player else None
        if not url:
            url = self._last_url
        if not url:
            return
        self._current = next(
            (i for i, s in enumerate(self._stations) if s.get("url") == url),
            None,
        )

    def _current_station(self) -> dict | None:
        """Station dict for the current/last playback, even in another category."""
        idx = self._current_index()
        if idx is not None:
            return self._stations[idx]
        url = self._player.get_current_url() if self._player else None
        if not url:
            url = self._last_url
        if url and self._last_station and self._last_station.get("url") == url:
            return self._last_station
        return None

    @staticmethod
    def _station_key(s: dict) -> str:
        """Block-list key for a station: its uuid when known, else its URL."""
        return s.get("stationuuid") or s.get("url") or ""

    def _is_blocked(self, s: dict) -> bool:
        if not self._blocked:
            return False
        blocked = set(self._blocked)
        return any(
            k and k in blocked for k in (s.get("stationuuid"), s.get("url"))
        )

    def _filter_blocked(self, stations: list[dict] | None = None) -> list[dict]:
        """Drop blocked stations from the current list (or a given list)."""
        items = self._stations if stations is None else stations
        if not self._blocked:
            return list(items)
        return [s for s in items if not self._is_blocked(s)]

    def _cmd_block(self, args: list[str]) -> None:
        if args:
            try:
                idx = int(args[0]) - 1
            except ValueError:
                self._console.print("[red]Invalid number[/red] [dim]Usage: block [n][/dim]")
                return
            if not 0 <= idx < len(self._stations):
                hint = f"1-{len(self._stations)}" if self._stations else "load stations first"
                self._console.print(f"[red]Invalid station number[/red] [dim]Use {hint}.[/dim]")
                return
            s = self._stations[idx]
        else:
            s = self._current_station()
            if s is None:
                self._console.print(
                    "[yellow]No station selected[/yellow] [dim]— use block <n>[/dim]"
                )
                return
        key = self._station_key(s)
        if not key:
            self._console.print("[red]This station has no id or URL to block[/red]")
            return
        if key not in self._blocked:
            self._blocked.append(key)
        save_blocked(self._blocked)
        self._stations = [x for x in self._stations if not self._is_blocked(x)]
        self._sync_current()
        label = _esc(s.get("name") or s.get("url") or "station")
        self._console.print(f"[yellow]Blocked: {label}[/yellow]")
        self._list_stations()

    def _cmd_blocked(self) -> None:
        if not self._blocked:
            self._console.print("[dim]No blocked stations.[/dim]")
            return
        for i, key in enumerate(self._blocked, 1):
            self._console.print(f"[dim]{i}.[/dim] {_esc(key)}")

    def _cmd_unblock(self, args: list[str]) -> None:
        if not args:
            self._console.print("[red]Usage: unblock <n>[/red]")
            return
        try:
            idx = int(args[0]) - 1
        except ValueError:
            self._console.print("[red]Usage: unblock <n>[/red]")
            return
        if not 0 <= idx < len(self._blocked):
            hint = f"1-{len(self._blocked)}" if self._blocked else "nothing is blocked"
            self._console.print(f"[red]Invalid number[/red] [dim]Use {hint}.[/dim]")
            return
        removed = self._blocked.pop(idx)
        save_blocked(self._blocked)
        self._console.print(f"[green]Unblocked: {_esc(removed)}[/green]")

    def _cmd_lucky(self, args: list[str]) -> None:
        tag = args[0] if args else ""
        attempts = 3
        for _ in range(attempts):
            try:
                with self._console.status("[cyan]Finding a station…[/cyan]", spinner="dots"):
                    results = search_stations(tag=tag, order="random", limit=20)
            except Exception as e:
                log(f"Lucky search failed: {e}", "warning")
                results = []
            results = [s for s in results if not self._is_blocked(s)]
            if not results:
                self._console.print("[yellow]No playable stations found[/yellow]")
                return
            pick = _random.choice(results)
            before = self._stations
            self._stations = [pick]
            self._category = "lucky"
            self._page = 0
            if self._play_station(0):
                return
            self._stations = before
            label = _esc(pick.get("name") or pick.get("url", ""))
            self._console.print(
                f"[yellow]'{label}' did not start — trying another…[/yellow]"
            )
        self._console.print(
            "[red]Could not start a lucky station[/red] [dim]Try again later.[/dim]"
        )

    def _page_count(self) -> int:
        return max(1, (len(self._stations) + PAGE_SIZE - 1) // PAGE_SIZE)

    def _goto_page(self, page: int) -> None:
        """Switch to a 0-based page (clamped) and redraw the list."""
        self._page = max(0, min(page, self._page_count() - 1))
        self._list_stations()

    def _cmd_page(self, args: list[str]) -> None:
        if not self._stations:
            self._console.print(_NO_STATIONS_MSG)
            return
        if not args:
            self._list_stations()
            return
        try:
            num = int(args[0])
        except ValueError:
            self._console.print("[red]Invalid page number[/red] [dim]Usage: page <n>[/dim]")
            return
        if num < 1 or num > self._page_count():
            self._console.print(
                f"[red]Page must be 1-{self._page_count()}.[/red] "
                "[dim]Use ] and [ to turn pages.[/dim]"
            )
            return
        self._goto_page(num - 1)

    def _list_stations(self) -> None:
        if not self._stations:
            if self._category == "favorites":
                self._console.print(
                    "[yellow]No favorites yet.[/yellow] "
                    "[dim]Add one with f <n> or f while playing.[/dim]"
                )
            elif self._category == "recent":
                self._console.print(
                    "[yellow]No recent stations yet.[/yellow] [dim]Play one with p <n>.[/dim]"
                )
            else:
                self._console.print(
                    "[yellow]No stations found.[/yellow] "
                    "[dim]Try 'refresh' or another category (cat).[/dim]"
                )
            return
        total = len(self._stations)
        pages = self._page_count()
        self._page = max(0, min(self._page, pages - 1))
        current_url = self._player.get_current_url() if self._player else None
        current_index = self._current_index()
        state = self._player.get_state_label() if self._player else "idle"
        fav_urls = {f.get("url") for f in self._favorites}
        # Cap the table like other panels so wide terminals don't stretch the
        # Station column into a gulf of empty space.
        width = self._fit_width(84)
        show_country = width >= 56

        start = self._page * PAGE_SIZE
        end = start + PAGE_SIZE
        t = Table(
            show_header=True,
            header_style="bold cyan",
            box=box.ROUNDED,
            border_style="dim cyan",
            row_styles=["", "dim"],
            expand=False,
            caption=(
                f"[dim]Page {self._page + 1}/{pages}"
                f"  ·  {total} station{'s' if total != 1 else ''}"
                f"  ·  [cyan]{_esc(self._category)}[/cyan][/dim]"
            ),
        )
        # Drop the Country column on narrow consoles instead of truncating the
        # header and squeezing station names into unreadable stubs.
        if show_country:
            country_w = max(7, min(14, width - 44))
            station_w = max(16, width - 25 - country_w)
        else:
            country_w = 0
            station_w = max(14, width - 22)
        t.add_column("#", width=4, justify="right")
        t.add_column("Station", width=station_w)
        if show_country:
            t.add_column("Country", width=country_w, style="dim")
        t.add_column("Quality", width=8, justify="center")

        state_icons = {
            "playing": ("▶ ", "bold green"),
            "paused": ("⏸ ", "yellow"),
            "opening": ("◌ ", "yellow"),
            "buffering": ("◌ ", "yellow"),
            "reconnecting": ("↻ ", "yellow"),
        }
        for i, s in enumerate(self._stations[start:end], start + 1):
            is_current = (
                current_url is not None and current_index is not None and i == current_index + 1
            )
            name = _strip_controls(s.get("name", "?"))
            if s.get("url") in fav_urls:
                name += " ★"
            marker, style = "", ""
            if is_current:
                marker, style = state_icons.get(state, ("▸ ", "cyan"))
                if state in ("stopped", "ended", "error", "idle"):
                    style = "cyan"
                name = marker + name
            row = [
                Text(str(i), style="bold yellow" if i <= 3 else "cyan"),
                Text(_truncate(name, max(1, station_w - 1)), style=style or None),
            ]
            if show_country:
                row.append(_truncate(_short_country(s.get("country", "")), country_w))
            row.append(_quality_badge(s.get("bitrate", 0), s.get("codec", "")))
            t.add_row(*row)
        self._console.print(t)

    def _clear_screen(self) -> None:
        """Reliably clear the terminal.

        Rich's Console.clear() only emits ANSI ``\\x1b[2J``, which classic
        conhost under Windows PowerShell 5.1 mishandles - leaving the old
        screen content visible. Using the native clear command (``cls`` on
        Windows / ``clear`` elsewhere) guarantees a fully blank screen in the
        terminal the app is attached to. Skipped when stdout is not a real
        terminal (tests, scripts, pipes).
        """
        if not getattr(self._console, "is_terminal", False):
            return
        try:
            if os.name == "nt":
                os.system("cls")
            else:
                os.system("clear")
        except Exception:
            pass

    def _redraw(self) -> None:
        """Clear the terminal and redraw the current view.

        Used by the `clean`/`cls`/`clear` command so the screen is actually
        reset to a fresh, useful state (welcome header + playback status +
        station list) instead of going blank.
        """
        self._clear_screen()
        self._print_banner(show_hints=True)
        if self._player and self._player.is_playing():
            self._show_now_playing()
            self._sep()
        self._list_stations()

    def _play_station(self, index: int | None = None) -> bool:
        if self._recording:
            self._console.print("[yellow]Stop the recording first (stoprec)[/yellow]")
            return False
        if index is None:
            index = self._current_index()
        if not self._stations:
            self._console.print(_NO_STATIONS_MSG)
            return False
        if index is None:
            self._console.print("[yellow]No station selected[/yellow] [dim]— use p <n>[/dim]")
            return False
        if not (0 <= index < len(self._stations)):
            self._console.print(
                f"[red]Invalid station number[/red] [dim]Use 1-{len(self._stations)}[/dim]"
            )
            return False
        s = self._stations[index]
        prev_station = self._last_station
        self._last_station = s
        self._click_reported_url = None  # a new play may register a click
        station_volume = self._saved_volume_for(s)
        self._player.set_station_volume(station_volume)
        if self._player.play(s["url"]):
            self._current = index
            self._last_url = s["url"]
            self._start_time = time.time()
            self._paused_at = None
            self._sep()
            self._show_now_playing(s)
            self._sep()
            return True
        self._player.set_station_volume(None)
        self._last_station = prev_station
        self._console.print(
            f"[red]Could not play '{_esc(s.get('name') or s.get('url', ''))}'[/red] "
            "[dim]Try another station or run 'refresh'.[/dim]"
        )
        return False

    def _saved_volume_for(self, s: dict | None) -> int | None:
        """The per-station volume saved with a favorite (None when none)."""
        if not s:
            return None
        url = s.get("url")
        for fav in self._favorites:
            if fav.get("url") == url:
                vol = fav.get("volume")
                if isinstance(vol, int) and not isinstance(vol, bool) and 0 <= vol <= 100:
                    return vol
                return None
        return None

    def _show_now_playing(self, s: dict | None = None) -> None:
        if s is None:
            s = self._current_station()
            if s is None:
                if not self._stations:
                    self._console.print(_NO_STATIONS_MSG)
                else:
                    self._console.print(
                        "[yellow]No station selected[/yellow] [dim]— play one with p <n>[/dim]"
                    )
                return
        meta = self._player.get_current_metadata()
        url = self._player.get_current_url() or self._last_url or ""
        title = _display_title(meta.get("title") or "", url)
        state = self._player.get_state_label()

        content = Text()
        content.append(_clean_name(s.get("name", "?")), style="bold cyan")
        if s.get("country"):
            content.append(f"\n{_strip_controls(s['country'])}", style="dim")
        if title:
            content.append(f"\n♪ {title}", style="green")
        label, style = _STATE_UI.get(state, ("• " + state, "cyan"))
        line = f"{label}"
        if state == "playing" and self._start_time is not None:
            line += f"  ·  {_fmt_elapsed(self._elapsed())}"
        content.append("\n" + line, style=style)
        if self._recording and self._recording_path:
            content.append(
                f"\n● REC  {_esc(os.path.basename(self._recording_path))}",
                style="bold red",
            )

        # Sixel mode: true bitmap above a borderless info block. Rich mangles
        # ESC sequences, so the sixel payload goes straight to stdout.
        if art_mode() == "sixel":
            sixel_art = render_sixel(s.get("logo", ""))
            if sixel_art:
                content.append("\nvol ", style="dim")
                content.append_text(volume_bar(self._player.get_volume()))
                self._console.file.write(sixel_art + "\n")
                self._console.file.flush()
                self._console.print(content)
                return

        # Status row: volume gauge + EQ preset
        content.append("\n")
        status = Text()
        status.append("vol ", style="dim")
        status.append(volume_bar(self._player.get_volume()))
        eq = self._player.equalizer
        if eq.enabled and eq.current_preset != "None":
            status.append("   eq ", style="dim")
            status.append(eq.current_preset, style="bold magenta")
            status.append(" on", style="dim")
        content.append_text(status)

        if state == "playing":
            border = "green"
        elif state in ("opening", "buffering", "reconnecting"):
            border = "yellow"
        else:
            border = "red" if state in ("stopped", "ended", "error") else "cyan"
        width = self._console.width or 80
        panel_width = self._fit_width(84)
        if width < 64:
            # Narrow terminal: metadata matters more than the 24-column art block.
            body = content
        else:
            grid = Table.grid(padding=(0, 2))
            grid.add_column(vertical="middle")
            grid.add_column(vertical="middle")
            art = render_logo(s.get("logo", ""), s.get("name", "?"))
            grid.add_row(art, content)
            body = grid
        p = Panel(
            body,
            title="♪ Now Playing",
            title_align="left",
            border_style=border,
            box=box.ROUNDED,
            padding=(0, 2),
            width=panel_width,
        )
        self._console.print(p)

    def _toolbar_text(self, width: int | None = None, record: bool = True) -> str:
        """One-line live status for the prompt's bottom toolbar.

        e.g. `▶ Jazz FM · ♪ Track title · 12:03 · vol 70 · ● REC · ☾ 14m`.
        Empty when nothing is playing. Control characters are stripped and the
        text is truncated to the console width by terminal cells.
        """
        url = self._player.get_current_url() if self._player else None
        if not url or not self._player.is_playing():
            return ""
        station = self._current_station() or self._last_station or {}
        name = _clean_name(station.get("name") or url)
        parts = [f"▶ {name}"]
        meta = self._player.get_current_metadata()
        title = _display_title(meta.get("title") or "", url)
        if title:
            parts.append(f"♪ {title}")
            if record:
                self._record_track(name, title)
        if self._start_time is not None:
            parts.append(_fmt_elapsed(self._elapsed()))
        parts.append(f"vol {self._player.get_volume()}")
        if self._recording:
            parts.append("● REC")
        if self._sleep_thread and self._sleep_thread.is_alive():
            parts.append("☾ sleep")
        text = _strip_controls(" · ".join(parts))
        limit = width if width is not None else (self._console.width or 80)
        return _truncate(text, max(1, limit))

    def _elapsed(self) -> int:
        """Seconds listened on the current station, excluding time paused."""
        if self._start_time is None:
            return 0
        end = self._paused_at if self._paused_at is not None else time.time()
        return max(0, int(end - self._start_time))

    def _record_track(self, station: str, title: str) -> None:
        """Append a heard song title to the history (skips empty/duplicates).

        Fed by the toolbar poll, so titles are captured only while the app is
        sitting at the prompt (nothing is recorded while a command runs).
        """
        title = _strip_controls(title or "").strip()
        station = _strip_controls(station or "").strip()
        if not title:
            return
        if not self._history_loaded:
            self._history = load_history()
            self._history_loaded = True
        last = self._history[-1] if self._history else None
        if last and last.get("title") == title and last.get("station") == station:
            return
        self._history.append(
            {
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "station": station,
                "title": title,
            }
        )
        self._history = self._history[-200:]
        save_history(self._history)

    def _current_title(self) -> str:
        """Track title currently reported by VLC (or empty)."""
        if not self._player:
            return ""
        url = self._player.get_current_url() or ""
        if not url:
            return ""
        meta = self._player.get_current_metadata()
        return _display_title(meta.get("title") or "", url)

    def _cmd_add(self, args: list[str]) -> None:
        if not args:
            self._console.print("[red]Usage: add <url> [name][/red]")
            return
        url = args[0].strip()
        if not is_safe_url(url):
            self._console.print(
                f"[red]Unsafe URL scheme[/red] [dim]Use http/https/rtsp/rtmp/mms: {_esc(url)}[/dim]"
            )
            return
        name = " ".join(args[1:]).strip() or urlparse(url).hostname or url
        station = {"name": _strip_controls(name), "url": url}
        self._stations = [s for s in self._stations if s.get("url") != url]
        self._stations.append(station)
        self._page = 0
        self._console.print(f"[green]Added: {_esc(station['name'])}[/green]")
        self._list_stations()

    def _cmd_export(self, args: list[str]) -> None:
        if not self._stations:
            self._console.print(_NO_STATIONS_MSG)
            return
        raw_name = " ".join(args).strip() if args else "stations"
        name = os.path.basename(raw_name)
        if not name.lower().endswith(".m3u") and not name.lower().endswith(".m3u8"):
            name += ".m3u"
        name = "".join(ch for ch in name if ch in "_.-" or unicodedata.category(ch)[0] in "LMN")
        if not name or name in (".", ".."):
            self._console.print("[red]Invalid file name[/red] [dim]Usage: export [filename][/dim]")
            return
        path = os.path.join(get_data_dir(), name)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(dump_m3u(self._stations))
        except OSError as e:
            self._console.print(f"[red]Export failed: {_esc(e)}[/red]")
            return
        self._console.print(
            f"[green]Exported {len(self._stations)} stations → {_esc(path)}[/green]"
        )

    def _cmd_import(self, args: list[str]) -> None:
        if not args:
            self._console.print("[red]Usage: import <path|https-url>[/red]")
            return
        source = " ".join(args).strip()
        if source.lower().startswith(("http://", "https://")):
            if not is_safe_url(source):
                self._console.print("[red]Unsafe URL[/red]")
                return
            try:
                with requests.get(source, timeout=8, stream=True) as r:
                    r.raise_for_status()
                    chunks = []
                    size = 0
                    for chunk in r.iter_content(chunk_size=8192):
                        if not chunk:
                            continue
                        chunks.append(chunk)
                        size += len(chunk)
                        if size > _M3U_MAX_BYTES:
                            self._console.print(
                                "[red]Playlist too large[/red] [dim](limit 512 KB)[/dim]"
                            )
                            return
                    text = b"".join(chunks).decode("utf-8", errors="replace")
            except Exception as e:
                self._console.print(f"[red]Import failed: {_esc(e)}[/red]")
                return
        else:
            try:
                with open(source, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read(_M3U_MAX_BYTES + 1)
            except OSError as e:
                self._console.print(f"[red]Import failed: {_esc(e)}[/red]")
                return
            if len(text.encode("utf-8", errors="ignore")) > _M3U_MAX_BYTES:
                self._console.print("[red]Playlist too large[/red] [dim](limit 512 KB)[/dim]")
                return
        stations = parse_m3u(text)
        if not stations:
            self._console.print("[yellow]No playable stations found in that playlist[/yellow]")
            return
        existing = {s.get("url") for s in self._stations}
        added = [s for s in stations if s["url"] not in existing]
        self._stations = list(self._stations) + added
        self._page = 0
        self._category = "import"
        self._sync_current()
        self._console.print(
            f"[green]Imported {len(added)} station{'s' if len(added) != 1 else ''}[/green]"
        )
        self._list_stations()

    def _cmd_history(self, args: list[str]) -> None:
        if not self._history_loaded:
            self._history = load_history()
            self._history_loaded = True
        limit = 10
        if args:
            try:
                limit = max(1, int(args[0]))
            except ValueError:
                self._console.print("[red]Usage: history [N][/red]")
                return
        if not self._history:
            self._console.print("[dim]No track history yet.[/dim]")
            return
        for item in self._history[-limit:]:
            t = _esc(item.get("time", ""))
            st = _esc(item.get("station", ""))
            ti = _esc(item.get("title", ""))
            self._console.print(f"[dim]{t}[/dim] [cyan]{st}[/cyan] — {ti}")

    def _cmd_like(self) -> None:
        title = self._current_title()
        if not title:
            self._console.print(
                "[yellow]No track title to save[/yellow] "
                "[dim]— the stream is not sending ICY titles right now.[/dim]"
            )
            return
        station = (self._current_station() or self._last_station or {}).get("name", "")
        if not self._history_loaded:
            self._history = load_history()
            self._history_loaded = True
        self._history.append(
            {
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "station": _strip_controls(station).strip(),
                "title": title,
            }
        )
        self._history = self._history[-200:]
        save_history(self._history)
        self._console.print(f"[green]Saved: {_esc(title)}[/green]")

    def _cmd_copy(self) -> None:
        title = self._current_title()
        if not title:
            self._console.print("[yellow]No track title to copy[/yellow]")
            return
        if _copy_to_clipboard(title):
            self._console.print(f"[green]Copied: {_esc(title)}[/green]")
        else:
            self._console.print(
                "[red]Could not copy to clipboard[/red] [dim]— clipboard needs clip.exe "
                "(Windows).[/dim]"
            )

    def _add_recent(self, s: dict) -> None:
        self._recent = [x for x in self._recent if x.get("url") != s.get("url")]
        self._recent.insert(0, s)
        self._recent = self._recent[:20]
        save_recent(self._recent)

    # ── Commands ────────────────────────────────────────────────────────────

    def _end_recording(self) -> str | None:
        """Stop the recorder and clear recording state; returns the saved path or None.

        Used by stop, the sleep timer, permanent failure and the prompt check so
        all paths leave `_recording` / `_recording_path` / `_start_time` consistent.
        """
        path = self._player.stop_recording() if self._player else None
        self._recording = False
        self._recording_path = None
        self._start_time = None
        return path

    def _prompt(self) -> str:
        if self._recording and self._player and self._player.recording_failed():
            self._end_recording()
            self._console.print(
                "[yellow]Recording failed (the stream recorder stopped)[/yellow] "
                "[dim]— try 'record' again once playback is stable.[/dim]"
            )
        badges = []
        if self._recording:
            badges.append("[bold red]● REC[/bold red]")
        if self._sleep_thread and self._sleep_thread.is_alive():
            badges.append("[yellow]☾ sleep[/yellow]")
        prefix = "".join(f"{badge} " for badge in badges)
        return f"{prefix}[dim cyan]{_esc(self._category)}[/dim cyan] [bold cyan]❯[/bold cyan] "

    def _play_once_wait(self, seconds: int | None) -> bool:
        """Wait for one-shot playback (seam for tests). None = until Ctrl+C."""
        if seconds is None:
            while True:
                time.sleep(3600)
        end = time.monotonic() + seconds
        while True:
            remaining = end - time.monotonic()
            if remaining <= 0:
                return True
            time.sleep(min(1.0, remaining))

    def run_play_once(self, search: str, duration: int | None = None) -> None:
        """`radio --play "<search>" [--duration <minutes>]`: play, then exit."""
        self._init_player()
        self._load_data()
        self._show_data_warnings()
        try:
            with self._console.status(
                f"[cyan]Searching for '{_esc(search)}'…[/cyan]", spinner="dots"
            ):
                results = self._filter_blocked(search_stations(name=search, limit=10))
        except Exception as e:
            self._console.print(f"[red]Search failed: {_esc(e)}[/red]")
            self._player.shutdown()
            return
        if not results:
            self._console.print(f"[yellow]No results for '{_esc(search)}'[/yellow]")
            self._player.shutdown()
            return
        self._stations = results
        self._category = "play"
        self._page = 0
        if not self._play_station(0):
            self._player.shutdown()
            return
        try:
            self._play_once_wait(None if duration is None else duration * 60)
        except KeyboardInterrupt:
            self._console.print("[yellow]Stopped[/yellow]")
        finally:
            self._recording_timer = None
            if self._recording:
                self._end_recording()
            keep_awake(False)
            self._player.stop()
            self._player.shutdown()
            shutdown_keep_awake()

    def _cmd_loop(self) -> None:
        if self._reader is None:
            from radio_ps.ui.prompt import make_reader

            self._reader = make_reader(self)
        while True:
            try:
                line = self._reader().strip()
            except (KeyboardInterrupt, EOFError):
                break
            if not line:
                continue
            try:
                if self._dispatch(line):
                    break
            except KeyboardInterrupt:
                self._console.print("[yellow]Cancelled[/yellow]")
                log("Command cancelled by user (Ctrl+C)", "info")
            except Exception as e:
                self._console.print(f"[red]Error: {_esc(e)}[/red]")
                log(f"Command error: {e}", "error")
        self._shutdown()

    def _dispatch(self, line: str) -> bool:
        parts = line.split()
        cmd = parts[0].lower()
        args = parts[1:]

        if cmd in ("q", "quit", "exit"):
            return True

        if cmd in ("h", "help", "?"):
            self._show_help()
        elif cmd in ("ls", "list"):
            self._list_stations()
        elif cmd == "]":
            if self._stations:
                self._goto_page(self._page + 1)
        elif cmd == "[":
            if self._stations:
                self._goto_page(self._page - 1)
        elif cmd == "page":
            self._cmd_page(args)
        elif cmd in ("now", "playing"):
            self._show_now_playing()
        elif cmd in ("vlcinfo", "vlc"):
            self._show_vlc_info()
        elif cmd in ("datadir", "dir"):
            self._console.print(f"[cyan]{_esc(get_data_dir())}[/cyan]")
        elif cmd in ("log",):
            self._show_log(args)
        elif cmd in ("clean", "cls", "clear"):
            self._redraw()
        elif cmd in ("preload_status",):
            self._show_preload_status()
        elif cmd in ("refresh",):
            with self._console.status("[cyan]Refreshing all categories…[/cyan]", spinner="dots"):
                refresh_categories()
            if self._category in self._category_keys():
                self._load_category(self._category)
            self._list_stations()
        elif cmd in ("info",):
            self._show_station_info()
        elif cmd in ("p", "play"):
            self._cmd_play(args)
        elif cmd in ("n", "next"):
            self._cmd_next()
        elif cmd in ("b", "prev"):
            self._cmd_prev()
        elif cmd in ("r", "rand", "random"):
            self._cmd_rand()
        elif cmd == "s" and args:
            self._cmd_search(args)
        elif cmd == "s":
            self._console.print("[red]Usage: s <query>[/red]")
        elif cmd == "cat" and args:
            self._cmd_category(args)
        elif cmd == "cat":
            self._show_categories()
        elif cmd == "sort":
            self._cmd_sort(args)
        elif cmd == "v":
            self._cmd_volume(args)
        elif cmd == "m":
            self._cmd_mute()
        elif cmd == "buffer":
            self._cmd_buffer(args)
        elif cmd == "devices":
            self._cmd_devices()
        elif cmd == "device":
            self._cmd_device(args)
        elif cmd in ("f", "fav") and args:
            self._cmd_fav(args)
        elif cmd in ("f", "fav"):
            self._toggle_fav()
        elif cmd == "eq" and args:
            self._cmd_eq(args)
        elif cmd == "eq":
            self._show_eq()
        elif cmd == "add":
            self._cmd_add(args)
        elif cmd == "export":
            self._cmd_export(args)
        elif cmd == "import":
            self._cmd_import(args)
        elif cmd == "history":
            self._cmd_history(args)
        elif cmd == "undo":
            self._cmd_undo()
        elif cmd == "block":
            self._cmd_block(args)
        elif cmd == "blocked":
            self._cmd_blocked()
        elif cmd == "unblock":
            self._cmd_unblock(args)
        elif cmd == "lucky":
            self._cmd_lucky(args)
        elif cmd == "like":
            self._cmd_like()
        elif cmd == "copy":
            self._cmd_copy()
        elif cmd == "record" and args:
            self._cmd_record(args)
        elif cmd == "record":
            self._cmd_record([])
        elif cmd == "stoprec":
            self._cmd_stop_rec()
        elif cmd in ("stop", "stopplay"):
            self._player.stop()
            keep_awake(False)
            self._start_time = None
            self._paused_at = None
            if self._recording:
                # The stream is gone; close the recorder so the MP3 is flushed.
                saved = self._end_recording()
                if saved:
                    self._console.print(
                        f"[yellow]Stopped (recording ended) — saved {_esc(saved)}[/yellow]"
                    )
                else:
                    self._console.print("[yellow]Stopped (recording ended)[/yellow]")
            else:
                self._console.print("[yellow]Stopped[/yellow]")
        elif cmd in ("pause", "pp"):
            self._cmd_pause()
        elif cmd == "sleep":
            self._cmd_sleep(args)
        elif cmd.isdigit():
            self._cmd_play([cmd])
        else:
            suggestion = _suggest_command(cmd)
            hint = (
                f"Did you mean '{_esc(suggestion)}'? "
                if suggestion
                else ""
            )
            self._console.print(
                f"[red]Unknown command: {_esc(cmd)}[/red] "
                f"[dim]{hint}Type 'h' for help.[/dim]"
            )

        self._sep()
        return False

    def _cmd_play(self, args: list[str]) -> None:
        if args:
            try:
                idx = int(args[0]) - 1
            except ValueError:
                self._console.print("[red]Invalid number[/red] [dim]Usage: p <n>[/dim]")
                return
        else:
            idx = self._current_index()
        self._play_station(idx)

    def _cmd_next(self) -> None:
        if not self._stations:
            self._console.print(_NO_STATIONS_MSG)
            return
        idx = self._current_index()
        base = -1 if idx is None else idx
        self._play_station((base + 1) % len(self._stations))

    def _cmd_prev(self) -> None:
        if not self._stations:
            self._console.print(_NO_STATIONS_MSG)
            return
        idx = self._current_index()
        base = 0 if idx is None else idx
        self._play_station((base - 1) % len(self._stations))

    def _cmd_rand(self) -> None:
        if not self._stations:
            self._console.print(_NO_STATIONS_MSG)
            return
        self._play_station(_random.randint(0, len(self._stations) - 1))

    def _cmd_search(self, args: list[str]) -> None:
        query = " ".join(args)
        filters = parse_search(args)
        try:
            with self._console.status(
                f"[cyan]Searching for '{_esc(query)}'…[/cyan]", spinner="dots"
            ):
                results = search_stations(limit=_SEARCH_LIMIT, **filters)
        except Exception as e:
            log(f"Search failed: {e}", "warning")
            self._console.print(
                "[red]Search failed[/red] [dim]— check your connection and try again.[/dim]"
            )
            return
        results = self._filter_blocked(results)
        if results:
            self._stations = results
            self._category = "search"
            self._page = 0
            self._sync_current()
            self._list_stations()
        else:
            self._console.print(
                f"[yellow]No results for '{_esc(query)}'[/yellow] "
                "[dim]Try a shorter or different query.[/dim]"
            )

    def _cmd_category(self, args: list[str]) -> None:
        cat = args[0].lower()
        if cat.isdigit():
            idx = int(cat) - 1
            if not (0 <= idx < len(CATEGORIES)):
                self._console.print(
                    f"[red]Invalid category number.[/red] [dim]1-{len(CATEGORIES)}: "
                    + ", ".join(f"{i + 1}={key}" for i, (_, key) in enumerate(CATEGORIES))
                    + "[/dim]"
                )
                return
            cat = CATEGORIES[idx][1]
        elif cat not in self._category_keys():
            # Only numeric input was validated before: `cat zzz` used to trigger a
            # live Radio Browser query for a category that cannot exist.
            self._console.print(f"[red]Unknown category: {_esc(cat)}[/red]")
            self._show_categories()
            return
        try:
            with self._console.status(f"[cyan]Loading {_esc(cat)}…[/cyan]", spinner="dots"):
                self._load_category(cat)
        except Exception as e:
            self._console.print(
                f"[red]Could not load '{_esc(cat)}': {_esc(e)}[/red] "
                "[dim]Try 'refresh' or another category.[/dim]"
            )
            return
        self._list_stations()

    @staticmethod
    def _category_keys() -> list[str]:
        return [key for _, key in CATEGORIES]

    def _show_categories(self) -> None:
        self._console.print(
            "[dim]Categories: "
            + ", ".join(f"{i + 1}={key}" for i, (_, key) in enumerate(CATEGORIES))
            + "[/dim]"
        )

    def _cmd_sort(self, args: list[str]) -> None:
        if not args:
            self._console.print("[red]Usage: sort <name|bitrate|votes|country>[/red]")
            return
        key = args[0].lower()
        if key == "name":
            self._stations.sort(key=lambda s: s.get("name", ""))
        elif key == "bitrate":
            self._stations.sort(key=lambda s: s.get("bitrate", 0), reverse=True)
        elif key == "votes":
            self._stations.sort(key=lambda s: s.get("votes", 0), reverse=True)
        elif key == "country":
            self._stations.sort(key=lambda s: s.get("country", ""))
        else:
            self._console.print(
                f"[red]Unknown sort key: {_esc(key)}[/red] "
                "[dim]Use: name, bitrate, votes, or country.[/dim]"
            )
            return
        self._page = 0
        self._sync_current()
        self._list_stations()

    def _cmd_volume(self, args: list[str]) -> None:
        if args and args[0].lower() in ("save", "clear"):
            self._cmd_volume_per_station(args[0].lower())
            return
        try:
            vol = int(args[0])
        except (ValueError, IndexError):
            self._console.print("[red]Usage: v <0-100> | v save | v clear[/red]")
            return
        if not 0 <= vol <= 100:
            self._console.print("[red]Volume must be between 0 and 100.[/red]")
            return
        self._player.set_volume(vol)
        # A manual volume change overrides a per-station saved volume.
        self._player.set_station_volume(None)
        self._save_session()
        self._console.print(Text.assemble(("VOL ", "dim"), volume_bar(vol)))

    def _current_favorite(self) -> dict | None:
        s = self._current_station()
        if s is None:
            return None
        url = s.get("url")
        for fav in self._favorites:
            if fav.get("url") == url:
                return fav
        return None

    def _cmd_volume_per_station(self, action: str) -> None:
        fav = self._current_favorite()
        if fav is None:
            self._console.print(
                "[yellow]This station is not a favorite[/yellow] "
                "[dim]— save it first with f.[/dim]"
            )
            return
        label = _esc(fav.get("name") or fav.get("url") or "station")
        if action == "save":
            vol = self._player.get_station_volume()
            if vol is None:
                vol = self._player.get_volume()
            fav["volume"] = vol
            save_favorites(self._favorites)
            self._console.print(f"[green]Saved volume {vol} for {label}[/green]")
        else:
            if "volume" not in fav:
                self._console.print(f"[yellow]No saved volume for {label}[/yellow]")
                return
            fav.pop("volume", None)
            save_favorites(self._favorites)
            if self._last_url == fav.get("url") or (
                self._player.get_current_url() == fav.get("url")
            ):
                self._player.set_station_volume(None)
            self._console.print(f"[green]Removed saved volume for {label}[/green]")

    def _cmd_devices(self) -> None:
        devices = self._player.list_output_devices()
        if not devices:
            self._console.print(
                "[yellow]No audio output devices listed[/yellow] "
                "[dim]— using the system default.[/dim]"
            )
            return
        current = self._player.get_output_device()
        for i, dev in enumerate(devices, 1):
            mark = "[green]●[/green] " if dev["id"] == current else "[dim]○[/dim] "
            self._console.print(
                f"{mark}[cyan]{i}.[/cyan] {_esc(dev['name'] or dev['id'])}"
            )

    def _cmd_device(self, args: list[str]) -> None:
        if not args:
            self._console.print("[red]Usage: device <n>[/red] [dim]— see 'devices'[/dim]")
            return
        token = args[0].strip().lower()
        if token in ("default", "off", "reset"):
            self._player.set_output_device(None)
            self._save_session()
            self._console.print("[green]Audio output: system default[/green]")
            return
        try:
            idx = int(token) - 1
        except ValueError:
            self._console.print("[red]Usage: device <n>[/red] [dim]— see 'devices'[/dim]")
            return
        devices = self._player.list_output_devices()
        if not 0 <= idx < len(devices):
            hint = f"1-{len(devices)}" if devices else "run 'devices' first"
            self._console.print(f"[red]Invalid device number[/red] [dim]Use {hint}.[/dim]")
            return
        chosen = devices[idx]
        if self._player.set_output_device(chosen["id"]):
            self._save_session()
            label = _esc(chosen["name"] or chosen["id"])
            self._console.print(f"[green]Audio output: {label}[/green]")
        else:
            self._console.print("[red]Could not select that device[/red]")

    def _cmd_buffer(self, args: list[str]) -> None:
        if not args:
            self._console.print(
                f"[dim]Buffer: {self._player.get_buffer()} s[/dim] [dim]·[/dim] "
                "[red]Usage: buffer <1-30>[/red]"
            )
            return
        try:
            seconds = int(args[0])
        except ValueError:
            self._console.print("[red]Usage: buffer <1-30>[/red]")
            return
        if not 1 <= seconds <= 30:
            self._console.print("[red]Buffer must be between 1 and 30 seconds.[/red]")
            return
        self._player.set_buffer(seconds)
        self._save_session()
        self._console.print(
            f"[green]Buffer: {seconds} s[/green] [dim](applies from the next play)[/dim]"
        )

    def _cmd_mute(self) -> None:
        self._player.toggle_mute()
        self._save_session()
        # Echo the player's own state rather than the toggle's return value so
        # the label can never drift from what the audio is actually doing.
        muted = self._player.is_muted() if hasattr(self._player, "is_muted") else None
        if muted is None:
            muted = self._player.get_volume() == 0
        color = "red" if muted else "green"
        self._console.print(f"[{color}]Mute: {'ON' if muted else 'OFF'}[/]")

    def _cmd_pause(self) -> None:
        if not self._player.get_current_url():
            self._console.print(
                "[red]Nothing playing[/red] [dim]— play a station first (p <n>)[/dim]"
            )
            return
        result = self._player.toggle_pause()
        if result is None:
            self._console.print(
                "[yellow]Nothing to pause right now[/yellow] "
                "[dim]— wait for playback to start.[/dim]"
            )
        elif result:
            self._paused_at = time.time()
            keep_awake(False)
            self._console.print("[yellow]⏸ Paused — 'pause' to resume[/yellow]")
        else:
            if self._paused_at is not None and self._start_time is not None:
                self._start_time += time.time() - self._paused_at
            self._paused_at = None
            keep_awake(True)
            self._console.print("[green]▶ Resumed[/green]")

    def _remember_undo(self, action: tuple) -> None:
        """Push an undo record (kept in memory for the session)."""
        self._fav_undo.append(action)
        self._fav_undo = self._fav_undo[-20:]

    def _cmd_fav(self, args: list[str]) -> None:
        if args and args[0].lower() == "refresh":
            self._cmd_fav_refresh()
            return
        if args and args[0].lower() == "move":
            self._cmd_fav_move(args[1:])
            return
        try:
            idx = int(args[0]) - 1
            if 0 <= idx < len(self._stations):
                self._toggle_station_fav(self._stations[idx])
            else:
                hint = f"1-{len(self._stations)}" if self._stations else "load stations first"
                self._console.print(f"[red]Invalid station number[/red] [dim]Use {hint}.[/dim]")
        except ValueError:
            self._console.print(
                "[red]Invalid number[/red] "
                "[dim]Usage: f <n> | fav refresh | fav move <from> <to>[/dim]"
            )

    def _cmd_fav_move(self, args: list[str]) -> None:
        if len(args) < 2:
            self._console.print("[red]Usage: fav move <from> <to>[/red]")
            return
        try:
            src = int(args[0]) - 1
            dst = int(args[1]) - 1
        except ValueError:
            self._console.print("[red]Usage: fav move <from> <to>[/red]")
            return
        favs = self._favorites
        if not (0 <= src < len(favs) and 0 <= dst < len(favs)) or src == dst:
            hint = f"1-{len(favs)}" if favs else "no favorites"
            self._console.print(f"[red]Invalid position[/red] [dim]Use {hint}.[/dim]")
            return
        before = list(favs)
        station = favs.pop(src)
        favs.insert(dst, station)
        save_favorites(favs)
        self._remember_undo(("order", before))
        label = _esc(station.get("name") or station.get("url") or "station")
        self._console.print(f"[green]Moved {label} to position {dst + 1}[/green]")
        if self._category == "favorites":
            self._stations = self._favorites.copy()
            self._sync_current()
            self._list_stations()

    def _cmd_fav_refresh(self) -> None:
        uuids = [f.get("stationuuid") for f in self._favorites]
        ids = [u for u in uuids if u]
        if not self._favorites:
            self._console.print("[dim]No favorites to refresh.[/dim]")
            return
        if not ids:
            self._console.print(
                "[yellow]None of your favorites has a station ID to refresh[/yellow] "
                "[dim](IDs were added in v2; re-add them with f to record one).[/dim]"
            )
            return
        try:
            with self._console.status("[cyan]Refreshing favorites…[/cyan]", spinner="dots"):
                fresh = stations_by_uuid(ids)
        except Exception as e:
            self._console.print(f"[red]Refresh failed: {_esc(e)}[/red]")
            return
        by_uuid = {s.get("stationuuid"): s for s in fresh}
        changed = 0
        marked = []
        for fav in self._favorites:
            uid = fav.get("stationuuid")
            if not uid:
                continue
            new = by_uuid.get(uid)
            if new is None:
                fav["gone"] = True
                marked.append(fav.get("name") or uid)
            else:
                fav.pop("gone", None)
                if new.get("url") and new.get("url") != fav.get("url"):
                    fav["url"] = new["url"]
                    changed += 1
                for key in ("name", "country", "tags", "bitrate", "votes", "codec", "logo"):
                    if key in new and new[key] not in (None, ""):
                        fav[key] = new[key]
        save_favorites(self._favorites)
        self._console.print(
            f"[green]Favorites refreshed: {changed} URL(s) updated[/green]"
            + (f", {len(marked)} marked as gone" if marked else "")
        )
        if marked:
            self._console.print(f"[yellow]Gone: {_esc(', '.join(marked))}[/yellow]")

    def _cmd_undo(self) -> None:
        if not self._fav_undo:
            self._console.print("[dim]Nothing to undo[/dim]")
            return
        record = self._fav_undo.pop()
        kind = record[0]
        if kind == "remove":
            _, station, index = record
            self._favorites.insert(min(index, len(self._favorites)), station)
            save_favorites(self._favorites)
            label = _esc(station.get("name") or station.get("url") or "station")
            self._console.print(f"[green]Restored to favorites: {label}[/green]")
        elif kind == "order":
            self._favorites = list(record[1])
            save_favorites(self._favorites)
            self._console.print("[green]Restored favorite order[/green]")
        if self._category == "favorites":
            self._stations = self._favorites.copy()
            self._sync_current()
            self._list_stations()

    def _toggle_station_fav(self, s: dict) -> None:
        """Add `s` to favorites, or remove it when already saved."""
        url = s.get("url")
        label = _esc(s.get("name") or url or "station")
        for i, x in enumerate(self._favorites):
            if x.get("url") == url:
                removed = self._favorites.pop(i)
                save_favorites(self._favorites)
                self._remember_undo(("remove", removed, i))
                self._console.print(f"[yellow]Removed from favorites: {label}[/yellow]")
                return
        self._add_fav(s)

    def _toggle_fav(self) -> None:
        idx = self._current_index()
        if idx is not None:
            s = self._stations[idx]
        else:
            s = self._current_station()
            if s is None:
                if not self._stations:
                    self._console.print(_NO_STATIONS_MSG)
                else:
                    self._console.print(
                        "[yellow]No station selected[/yellow] [dim]— use f <n>[/dim]"
                    )
                return
        self._toggle_station_fav(s)

    def _add_fav(self, s: dict) -> None:
        url = s.get("url")
        self._favorites = [x for x in self._favorites if x.get("url") != url]
        self._favorites.insert(0, s)
        save_favorites(self._favorites)
        label = _esc(s.get("name") or url or "station")
        self._console.print(f"[green]Added to favorites: {label}[/green]")

    def _show_eq(self) -> None:
        eq = self._player.equalizer
        state = "on" if eq.enabled else "off"

        def _meter(gain: float) -> Text:
            half = 10
            filled = int(round(abs(gain) / 20 * half))
            if gain and filled == 0:
                filled = 1  # ±1 dB still deserves a visible notch
            t = Text()
            if gain < 0:
                t.append("█" * filled, style="bold red")
                t.append("·" * (half - filled), style="dim")
                t.append("┼", style="bold white")
                t.append("·" * half, style="dim")
            else:
                t.append("·" * half, style="dim")
                t.append("┼", style="bold white")
                t.append("█" * filled, style="bold green")
                t.append("·" * (half - filled), style="dim")
            return t

        grid = Table.grid(padding=(0, 2))
        grid.add_column(justify="right", min_width=6)
        grid.add_column()
        grid.add_column(justify="right", width=7)
        for i, label in enumerate(eq.BAND_LABELS):
            gain = eq.get_bands()[i]
            grid.add_row(
                Text(label, style="cyan"),
                _meter(gain),
                Text(f"{gain:+.0f} dB", style="dim"),
            )
        self._console.print(
            Panel(
                grid,
                title=f"EQ · {eq.current_preset} ({state})",
                title_align="left",
                border_style="magenta",
                box=box.ROUNDED,
                padding=(0, 1),
                width=self._fit_width(72),
            )
        )

    def _show_eq_presets(self) -> None:
        """List all available EQ presets, marking the active one."""
        eq = self._player.equalizer
        labels = eq.BAND_LABELS
        # On narrow consoles the 10-band summary cannot share a line with the
        # preset name — fall back to a one-line-per-preset layout that wraps
        # cleanly instead of shredding the table into unreadable columns.
        narrow = (self._console.width or 100) < 76
        t = Table(
            show_header=False,
            box=box.ROUNDED,
            border_style="dim magenta",
            padding=(0, 1 if narrow else 2),
            title="EQ Presets",
            title_justify="left",
            width=self._fit_width(96),
        )
        t.add_column(width=2)  # current marker
        t.add_column(min_width=14, no_wrap=narrow)  # preset name
        t.add_column()  # band summary
        for name, bands in eq.PRESETS.items():
            current = name == eq.current_preset
            if name == "None":
                summary = "EQ off (bypass)"
            elif name == "Flat":
                summary = "all bands 0 dB"
            elif name == "Custom":
                summary = "set via: eq custom <b0…b9>"
            else:
                summary = "  ".join(f"{labels[i]} {g:+.0f}" for i, g in bands)
            t.add_row(
                Text("►" if current else "", style="bold green"),
                Text(name, style="bold magenta" if current else "white"),
                Text(summary, style="dim"),
            )
        self._console.print(t)
        self._console.print(
            "[dim]eq <preset>  apply (partial names ok: eq bass, eq jazz)  ·  "
            "eq custom <b0…b9>  set all 10 bands (-20…+20 dB)[/dim]"
        )

    def _cmd_eq(self, args: list[str]) -> None:

        if not args:
            self._show_eq()
            return
        if args[0].lower() in ("h", "help", "?", "ls", "list", "presets"):
            self._show_eq_presets()
            return
        if args[0].lower() == "custom":
            if len(args) == 1:
                self._console.print("[red]Usage: eq custom <b0…b9>[/red]")
                return
            try:
                bands = [float(x) for x in args[1:]]
            except ValueError:
                self._console.print(
                    "[red]Invalid band values[/red] [dim]Use numbers from -20 to +20 dB.[/dim]"
                )
                return
            if len(bands) != 10:
                self._console.print(
                    f"[red]Need exactly 10 band values (got {len(bands)})[/red] "
                    "[dim]One per band: 60Hz … 16kHz.[/dim]"
                )
                return
            if any(b < -20 or b > 20 for b in bands):
                self._console.print("[red]Band values must be between -20 and +20 dB.[/red]")
                return
            self._player.toggle_equalizer(True)
            self._player.equalizer.set_custom_bands(bands)
            self._save_session()
            self._console.print("[green]Custom EQ set[/green]")
            return
        preset = _match_preset(args[0], self._player.equalizer.PRESETS)
        if preset is None:
            options = ", ".join(self._player.equalizer.PRESETS)
            self._console.print(f"[red]Unknown preset '{_esc(args[0])}'.[/red]")
            self._console.print(f"[dim]Options: {options}[/dim]")
            self._console.print("[dim]Partial names work (e.g. 'eq bass')[/dim]")
            return
        self._player.toggle_equalizer(preset != "None")
        self._player.set_equalizer_preset(preset)
        self._save_session()
        self._console.print(f"[green]EQ: {preset}{' (off)' if preset == 'None' else ''}[/green]")

    def _cmd_record(self, args: list[str]) -> None:
        if self._recording:
            self._console.print(
                "[yellow]Already recording[/yellow] [dim]— stop first with 'stoprec'.[/dim]"
            )
            return
        # `record [name] for <minutes>`: stop the recording automatically.
        minutes: int | None = None
        if len(args) >= 2 and args[-2].lower() == "for":
            try:
                minutes = int(args[-1])
            except ValueError:
                minutes = 0
            if minutes < 1:
                self._console.print(
                    "[red]Usage: record [name] for <minutes>[/red] "
                    "[dim]minutes must be 1 or more.[/dim]"
                )
                return
            args = args[:-2]
        url = self._player.get_current_url()
        if not url:
            self._console.print(
                "[red]Nothing playing[/red] [dim]— play a station first (p <n>).[/dim]"
            )
            return
        audio_dir = paths.get_recordings_dir()
        try:
            os.makedirs(audio_dir, exist_ok=True)
        except OSError as e:
            self._console.print(
                f"[red]Cannot create recording directory {_esc(audio_dir)}: {_esc(e)}[/red]"
            )
            return
        name = " ".join(args) if args else datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        name = os.path.basename(name.strip())
        name = "".join(ch for ch in name if ch in "_ -" or unicodedata.category(ch)[0] in "LMN")[
            :80
        ].strip()
        reserved = {
            "CON",
            "PRN",
            "AUX",
            "NUL",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10)),
        }
        if not name or name.upper() in reserved:
            self._console.print(
                "[red]Invalid recording name[/red] "
                "[dim]Use letters, numbers, spaces, '-' or '_'.[/dim]"
            )
            return
        path = os.path.join(audio_dir, f"{name}.mp3")
        suffix = 2
        while os.path.exists(path):
            path = os.path.join(audio_dir, f"{name}_{suffix}.mp3")
            suffix += 1
        if self._player.record(url, path):
            self._recording = True
            self._recording_path = path
            self._console.print(f"[green]Recording → {_esc(path)}[/green]")
            if minutes:
                self._console.print(
                    f"[dim]Recording will stop automatically after {minutes} min[/dim]"
                )
                timer = threading.Thread(
                    target=self._recording_timer_task,
                    args=(minutes * 60,),
                    daemon=True,
                    name="record-timer",
                )
                self._recording_timer = timer
                timer.start()
        else:
            self._console.print(
                "[red]Recording failed[/red] [dim]— check that the station is playing, "
                "then try 'record' again.[/dim]"
            )

    def _wait_rec(self, seconds: float) -> bool:
        """Sleep for the timed-recording delay (seam for tests)."""
        time.sleep(seconds)
        return True

    def _recording_timer_task(self, seconds: int) -> None:
        """Auto-stop a timed recording; playback keeps running."""
        if not self._wait_rec(seconds):
            return
        if not self._recording:
            return
        path = self._end_recording()
        self._recording_timer = None
        if path:
            try:
                size = os.path.getsize(path) if os.path.exists(path) else 0
            except OSError:
                size = 0
            self._console.print(
                f"[green]Recording finished: {_esc(path)} ({size // 1024} KB)[/green]"
            )
        else:
            self._console.print(
                "[yellow]Recording finished — no audio was captured[/yellow]"
            )

    def _cmd_stop_rec(self) -> None:
        if self._recording_timer is not None:
            self._recording_timer = None
        if not self._recording:
            self._console.print(
                "[yellow]Not recording[/yellow] [dim]— start one with 'record'.[/dim]"
            )
            return
        path = self._end_recording()
        if not path:
            self._console.print(
                "[red]Recording stopped — no audio captured (stream had not started)[/red] "
                "[dim]Wait for playback, then run 'record' again.[/dim]"
            )
            return
        size = os.path.getsize(path) if os.path.exists(path) else 0
        if size <= 0:
            self._console.print(
                f"[red]Recording saved but empty: {_esc(path)}[/red] "
                "[dim]Wait for playback to start before recording.[/dim]"
            )
            return
        self._console.print(f"[green]Saved: {_esc(path)} ({size // 1024} KB)[/green]")

    _SLEEP_FADE_SECONDS = 10.0

    def _wait_cancel(self, cancel: threading.Event, seconds: float) -> bool:
        """Block up to `seconds` on the cancel event (seam for tests)."""
        return cancel.wait(seconds)

    def _sleep_remaining(self) -> int | None:
        if self._sleep_target is None:
            return None
        if self._sleep_thread is not None and not self._sleep_thread.is_alive():
            return None
        return max(0, int(round(self._sleep_target - time.monotonic())))

    def _cancel_sleep(self) -> None:
        """Stop a pending sleep timer, restoring full volume if it was fading."""
        if self._sleep_cancel:
            self._sleep_cancel.set()
        self._sleep_target = None
        if self._player:
            try:
                self._player.set_fade(1.0)
            except Exception:
                pass

    def _cmd_sleep(self, args: list[str]) -> None:
        if not args:
            left = self._sleep_remaining()
            if left is None:
                self._console.print(
                    "[dim]No sleep timer set[/dim] [dim]·[/dim] "
                    "Usage: sleep <minutes | HH:MM | off>"
                )
                return
            mins, secs = divmod(left, 60)
            self._console.print(f"[yellow]☾ Sleep in {mins}m {secs:02d}s[/yellow]")
            return
        token = args[0].strip().lower()
        if token == "off":
            running = self._sleep_thread is not None and self._sleep_thread.is_alive()
            self._cancel_sleep()
            self._sleep_thread = None
            if running:
                self._console.print("[green]Sleep timer cancelled[/green]")
            else:
                self._console.print("[yellow]No sleep timer was set[/yellow]")
            return
        seconds: float | None = None
        label = token
        if ":" in token:
            # Clock time: sleep 23:30 (tomorrow if that time already passed).
            try:
                hh, mm = (int(p) for p in token.split(":", 1))
                if not (0 <= hh < 24 and 0 <= mm < 60):
                    raise ValueError
            except ValueError:
                self._console.print("[red]Usage: sleep <minutes | HH:MM | off>[/red]")
                return
            now = time.localtime()
            target = time.mktime((now[0], now[1], now[2], hh, mm, 0, 0, 0, -1))
            if target <= time.time():
                target += 24 * 3600
            seconds = target - time.time()
            label = f"{hh:02d}:{mm:02d}"
        else:
            try:
                mins = int(token)
            except ValueError:
                self._console.print("[red]Usage: sleep <minutes | HH:MM | off>[/red]")
                return
            if mins < 1:
                self._console.print("[red]Usage: sleep <minutes | HH:MM | off>[/red]")
                return
            seconds = mins * 60.0
            label = f"{mins} min"

        restarted = bool(self._sleep_thread and self._sleep_thread.is_alive())
        self._cancel_sleep()
        cancel = threading.Event()
        self._sleep_cancel = cancel
        target = time.monotonic() + seconds
        self._sleep_target = target

        def _sleep_task():
            try:
                while True:
                    if cancel.is_set():
                        return
                    remaining = target - time.monotonic()
                    if remaining <= 0:
                        break
                    if remaining <= self._SLEEP_FADE_SECONDS:
                        self._player.set_fade(remaining / self._SLEEP_FADE_SECONDS)
                        step = min(0.5, remaining)
                    else:
                        step = min(1.0, remaining - self._SLEEP_FADE_SECONDS)
                    if self._wait_cancel(cancel, step):
                        return
                if cancel.is_set():
                    return
                self._player.stop()
                self._start_time = None
                self._paused_at = None
                if self._recording:
                    self._end_recording()
                    self._console.print(
                        "[cyan]Sleep timer: playback stopped (recording ended)[/cyan]"
                    )
                else:
                    self._console.print("[cyan]Sleep timer: playback stopped[/cyan]")
            finally:
                # Always restore full volume after the timer ends or is cancelled.
                try:
                    if self._player:
                        self._player.set_fade(1.0)
                except Exception:
                    pass

        self._sleep_thread = threading.Thread(target=_sleep_task, daemon=True)
        self._sleep_thread.start()
        action = "restarted" if restarted else "set"
        self._console.print(f"[green]Sleep timer {action}: {label}[/green]")

    def _show_help(self) -> None:
        groups = [
            (
                "Playback",
                [
                    ("<n> / p <n>", "Play station by list number"),
                    ("stop", "Stop playback"),
                    ("pause", "Pause / resume"),
                    ("n / next", "Next station"),
                    ("b / prev", "Previous station"),
                    ("r / rand", "Random station"),
                    ("now", "Current station + track + VLC state"),
                    ("info", "Full station details & codec"),
                    ("like", "Save the current track title to history"),
                    ("copy", "Copy the current track title to the clipboard"),
                    ("history [N]", "Show the last N heard track titles"),
                    ("add <url> [name]", "Add a station of your own to the list"),
                    ("export [file]", "Write the current list to an M3U file in the data dir"),
                    ("import <path|url>", "Import an M3U file or https playlist URL"),
                    ("lucky [tag]", "Play a random stream (optionally by tag)"),
                    ("block [n]", "Hide a station from categories, search and lucky"),
                    ("blocked", "List blocked stations"),
                    ("unblock <n>", "Remove a blocked station"),
                ],
            ),
            (
                "Browse",
                [
                    ("s <query> [filters]", "Search; filters: country:IN lang:hindi tag:news"),
                    ("cat", "List categories"),
                    ("cat <name|#>", "Switch category"),
                    ("ls", "Redraw station list"),
                    ("[ / ]", "Previous / next page of the list"),
                    ("page <n>", "Jump to a page"),
                    ("sort <key>", "Sort: name · bitrate · votes · country"),
                ],
            ),
            (
                "Audio",
                [
                    ("v <0-100>", "Set volume"),
                    ("v save", "Save the volume with the current favorite"),
                    ("v clear", "Remove the favorite's saved volume"),
                    ("m", "Toggle mute"),
                    ("buffer <1-30>", "Network buffer in seconds (applies on next play)"),
                    ("devices", "List audio output devices"),
                    ("device <n>", "Select an audio output device (device default to reset)"),
                    ("f", "Toggle favorite for current station"),
                    ("f <n>", "Toggle favorite for station by number"),
                    ("fav refresh", "Refresh favorite URLs; mark stations that are gone"),
                    ("fav move <from> <to>", "Reorder favorites"),
                    ("undo", "Undo the last removed/reordered favorite"),
                    ("eq [preset]", "Show EQ / apply preset (partial ok)"),
                    ("eq presets", "List EQ presets"),
                    ("eq custom …", "Set all 10 bands (-20…+20 dB)"),
                    ("sleep <min>", "Sleep timer; fades out for 10 s (re-run to restart)"),
                    ("sleep <HH:MM>", "Stop at a clock time (e.g. sleep 23:30)"),
                    ("sleep off", "Cancel the sleep timer"),
                    ("sleep", "Show time left on the sleep timer"),
                ],
            ),
            (
                "Recording",
                [
                    ("record [name]", "Record current stream to MP3"),
                    (
                        "record [name] for <min>",
                        "Timed recording; stops itself, playback continues",
                    ),
                    ("stoprec", "Stop recording, show saved file"),
                ],
            ),
            (
                "System",
                [
                    ("vlcinfo", "Show libvlc version"),
                    ("datadir", "Show config/data directory"),
                    ("log [N]", "Print last N log lines"),
                    ("preload_status", "Background preload progress"),
                    ("refresh", "Force-refresh all category caches"),
                    ("clean / cls", "Clear terminal and redraw"),
                    ("h", "Show this help"),
                    ("Ctrl+C", "Cancel a running command (at the prompt: quit)"),
                    ("q / exit", "Quit and save session"),
                ],
            ),
        ]
        width = self._console.width or 80
        compact = width < 68
        grid = Table.grid(padding=(0, 1 if compact else 2))
        grid.add_column(justify="left", min_width=14 if compact else 16)
        grid.add_column(overflow="fold")
        for title, rows in groups:
            grid.add_row(Text(), Text())  # spacer
            grid.add_row(Text(f"[ {title.upper()} ]", style="bold cyan"), Text())
            for cmd, desc in rows:
                grid.add_row(
                    Text(cmd, style="bold white"),
                    Text(desc, style="dim"),
                )
        if compact:
            self._console.print(Text("Commands", style="bold cyan"))
            self._console.print(Rule(style="dim cyan"))
            self._console.print(grid)
            return
        self._console.print(
            Panel(
                grid,
                title="Commands",
                title_align="left",
                border_style="dim cyan",
                box=box.ROUNDED,
                padding=(0, 2),
                width=self._fit_width(96),
            )
        )

    def _show_vlc_info(self) -> None:
        import vlc

        ver = vlc.libvlc_get_version()
        if isinstance(ver, bytes):
            ver = ver.decode("utf-8")
        self._console.print(f"[green]VLC: {_esc(ver)}[/green]")

    def _show_station_info(self) -> None:
        s = self._current_station()
        if s is None:
            if not self._stations:
                self._console.print("[yellow]No stations loaded — try 'ls' or 'cat top'[/yellow]")
            else:
                self._console.print("[yellow]No station selected — play one first (p <n>)[/yellow]")
            return

        def _show(label: str, key: str) -> None:
            value = s.get(key)
            self._console.print(
                Text.assemble(
                    (f"{label}:", "cyan"),
                    " ",
                    ("—" if value in (None, "") else _strip_controls(value)),
                )
            )

        _show("Name", "name")
        _show("URL", "url")
        _show("Country", "country")
        _show("Tags", "tags")
        _show("Bitrate", "bitrate")
        _show("Codec", "codec")
        _show("Votes", "votes")

    def _show_log(self, args: list[str]) -> None:
        try:
            n = int(args[0]) if args else 30
        except ValueError:
            self._console.print(
                "[red]Usage: log [N][/red] [dim]N must be a number, 1 or more.[/dim]"
            )
            return
        if n <= 0:
            self._console.print("[red]Usage: log [N][/red] [dim]N must be 1 or more[/dim]")
            return
        path = get_log_path()
        if not os.path.exists(path):
            self._console.print("[yellow]No log file[/yellow]")
            return
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        for line in lines[-n:]:
            self._console.print(Text(_strip_controls(line.rstrip())))

    def _show_preload_status(self) -> None:
        status = get_preload_status()
        if not status:
            self._console.print(
                "[yellow]No preload status yet[/yellow] "
                "[dim]— wait a moment or run 'refresh'.[/dim]"
            )
            return
        for cat, done in status.items():
            state = "done" if done else "pending"
            color = "green" if done else "yellow"
            self._console.print(f"[{color}]  {cat}: {state}[/]")

    def _fit_width(self, cap: int) -> int:
        """Panel width clamped to the console width.

        Rich panels default to full terminal width; on ultra-wide windows
        that leaves vast empty space, so every decorative panel gets capped.
        Narrow consoles must not be overflowed by a hard minimum width.
        """
        return min(self._console.width or 80, cap)

    def _sep(self) -> None:
        self._console.print()

    def _on_permanent_failure(self, url: str) -> None:
        keep_awake(False)
        self._console.print(
            f"[red]Failed permanently: {_esc(url)}[/red] "
            "[dim]Try another station or run 'refresh'.[/dim]"
        )
        if self._recording:
            saved = self._end_recording()
            if saved:
                self._console.print(
                    f"[yellow]Recording stopped — partial file saved: {_esc(saved)}[/yellow]"
                )
            else:
                self._console.print("[yellow]Recording stopped — nothing was captured[/yellow]")

    def _shutdown(self) -> None:
        stop_refresh_timer()
        keep_awake(False)
        self._cancel_sleep()
        shutdown_keep_awake()
        if self._player:
            self._save_session()
            self._player.shutdown()
        self._console.print(Rule(style="dim cyan"))
        bye = Text("  ")
        bye.append("♪ ", style="bold magenta")
        bye.append("Thanks for listening", style="bold cyan")
        bye.append(" — session saved", style="dim")
        self._console.print(bye)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("-c", "--category", default=None)
    args = parser.parse_args()
    RadioCLI().run(args.category)
