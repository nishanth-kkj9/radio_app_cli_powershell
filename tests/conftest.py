"""Shared fixtures: fake vlc module + isolated data dir.

The fake vlc lets us import and drive the full UI/player stack without
libvlc installed (CI runners have no VLC). Only what player.py touches
at import/usage time is implemented.
"""

import sys
import types

import pytest


class _FakeState:
    NothingSpecial = "NothingSpecial"
    Opening = "Opening"
    Buffering = "Buffering"
    Playing = "Playing"
    Paused = "Paused"
    Stopped = "Stopped"
    Ended = "Ended"
    Error = "Error"


class _FakeMeta:
    NowPlaying = "NowPlaying"
    Title = "Title"
    Artist = "Artist"


class _FakeEventType:
    MediaPlayerEncounteredError = "err"
    MediaPlayerEndReached = "end"
    MediaPlayerPlaying = "playing"
    MediaPlayerBuffering = "buffering"


class _FakeEventManager:
    def __init__(self):
        self.handlers = {}

    def event_attach(self, event_type, callback):
        self.handlers[event_type] = callback

    def fire(self, event_type):
        cb = self.handlers.get(event_type)
        if cb is not None:
            cb(None)


class _FakeMedia:
    def __init__(self, *args):
        self._meta = {}
        self.options = list(args)

    def add_option(self, opt):
        self.options.append(opt)

    def get_meta(self, key):
        return self._meta.get(key)


class _FakeMediaPlayer:
    def __init__(self):
        self.media = None
        self.eq = None
        self.volume = -1
        self.state = _FakeState.NothingSpecial
        self._events = _FakeEventManager()
        self.fire_playing = True

    def event_manager(self):
        return self._events

    def set_media(self, media):
        self.media = media

    def play(self):
        self.state = _FakeState.Playing
        if self.fire_playing:
            self._events.fire(_FakeEventType.MediaPlayerPlaying)
        return 0

    def stop(self):
        self.state = _FakeState.Stopped

    def pause(self):
        # libvlc pause() toggles between playing and paused
        self.state = _FakeState.Playing if self.state == _FakeState.Paused else _FakeState.Paused

    def audio_set_volume(self, vol):
        self.volume = vol

    devices = [
        ("Speakers (Realtek)", "speakers_id"),
        ("Headphones (USB)", "headphones_id"),
    ]
    current_device = None

    def audio_output_device_enum(self):
        nodes = [_FakeAudioDevice(name, did) for name, did in self.devices]
        for i in range(len(nodes) - 1):
            nodes[i].next = nodes[i + 1]
        return nodes[0] if nodes else None

    def audio_output_device_set(self, module, device_id):
        if device_id not in {d for _, d in self.devices}:
            raise ValueError(f"unknown device {device_id!r}")
        self.current_device = device_id

    def audio_output_device_get(self):
        return self.current_device

    def get_state(self):
        return self.state

    def set_equalizer(self, eq):
        self.eq = eq

    def release(self):
        pass


class _FakeAudioDevice:
    def __init__(self, name, device_id):
        self.device = name
        self.description = name
        self.device_id = device_id
        self.next = None


class _FakeAudioEqualizer:
    def __init__(self):
        self.preamp = 0.0
        self.bands = {}

    def set_preamp(self, value):
        self.preamp = value

    def set_amp_at_index(self, gain, idx):
        self.bands[idx] = gain


class _FakeInstance:
    def __init__(self, *args):
        pass

    def media_player_new(self):
        return _FakeMediaPlayer()

    def media_new(self, *args):
        return _FakeMedia(*args)

    def release(self):
        pass


def _install_fake_vlc():
    if "vlc" in sys.modules and hasattr(sys.modules["vlc"], "_is_fake"):
        return
    fake = types.ModuleType("vlc")
    fake._is_fake = True
    fake.State = _FakeState
    fake.Meta = _FakeMeta
    fake.EventType = _FakeEventType
    fake.Instance = _FakeInstance
    fake.MediaPlayer = _FakeMediaPlayer
    fake.Media = _FakeMedia
    fake.AudioEqualizer = _FakeAudioEqualizer
    fake.libvlc_get_version = lambda: b"3.0.20 Vetinari"
    sys.modules["vlc"] = fake


_install_fake_vlc()


@pytest.fixture(autouse=True)
def _deterministic_terminal_env(monkeypatch):
    """Keep terminal-sensitive tests independent of the caller's shell env."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("WT_SESSION", raising=False)
    monkeypatch.delenv("WT_PROFILE_ID", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")


@pytest.fixture(autouse=True)
def _stub_api_discovery(monkeypatch):
    """Pre-seed the mirror cache so tests never perform real discovery.

    Tests that exercise discovery call ``get_api_hosts(force=True)`` with a
    stubbed ``_get_session``.
    """
    from radio_ps.core import api

    monkeypatch.setattr(api, "_api_hosts_cache", list(api.FALLBACK_HOSTS))


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    d = tmp_path / "appdata"
    monkeypatch.setenv("RADIO_PS_DATA_DIR", str(d))
    return d


@pytest.fixture()
def cli(data_dir, monkeypatch):
    """RadioCLI wired to a fake VLC player and stubbed network calls."""
    monkeypatch.setattr("radio_ps.ui.cli_ui.search_stations", lambda **kw: [])
    monkeypatch.setattr("radio_ps.ui.cli_ui.fetch_category", lambda c, **kw: [])
    monkeypatch.setattr("radio_ps.ui.cli_ui.preload_categories", lambda: None)
    monkeypatch.setattr("radio_ps.ui.cli_ui.refresh_categories", lambda: None)
    monkeypatch.setattr("radio_ps.ui.cli_ui.start_refresh_timer", lambda: None)
    monkeypatch.setattr("radio_ps.ui.cli_ui.stop_refresh_timer", lambda: None)
    from radio_ps.ui.cli_ui import RadioCLI

    app = RadioCLI()
    app._init_player()
    return app
