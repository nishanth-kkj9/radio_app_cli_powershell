"""
core/player.py — Windows-native VLC radio player via python-vlc (libvlc).

Advantages over the old cvlc+RC-socket approach:
  • Direct libvlc API — no subprocess, no socket I/O, no banner-draining hacks
  • Native event system: MediaPlayerPlaying / Error / EndReached
  • Native volume control via audio_set_volume()
  • Native 10-band EQ via vlc.AudioEqualizer API
  • ICY/stream metadata via media.get_meta(vlc.Meta.NowPlaying)
  • Reliable state detection: player.get_state() returns vlc.State enum
  • Works everywhere VLC is installed on Windows — no port conflicts
"""

from __future__ import annotations

import os
import sys
import threading
import time
from typing import Callable, Optional

from radio_ps.core.api import is_safe_url
from radio_ps.core.config import (
    VLC_INSTANCE_ARGS,
    HEALTH_INTERVAL,
    MAX_RECONNECT,
    RECONNECT_DELAYS,
    SLOW_RETRY_SECONDS,
    SLOW_RETRY_LIMIT,
)
from radio_ps.core.equalizer import Equalizer
from radio_ps.core.vlc_locator import find_vlc_dir
from radio_ps.utils.logger import log


# ── VLC import with friendly error ────────────────────────────────────────────


def _ensure_vlc_path() -> None:
    """Add VLC's install directory to PATH/DLL search so python-vlc can find libvlc.dll."""
    if sys.platform != "win32":
        return
    path = find_vlc_dir()
    if not path:
        log("VLC not found in registry, PATH, or standard folders", "warning")
        return
    entries = os.environ.get("PATH", "").split(os.pathsep)
    if path not in entries:
        os.environ["PATH"] = path + ";" + os.environ.get("PATH", "")
    # Also needed for Python 3.8+ DLL loading on Windows
    try:
        os.add_dll_directory(path)
    except (AttributeError, OSError):
        pass
    log(f"VLC found at: {path}", "debug")


_ensure_vlc_path()

try:
    import vlc  # python-vlc
except ImportError as _e:
    raise ImportError(
        "\n\n  python-vlc is not installed.\n"
        "  Run:  pip install python-vlc\n"
        "  Also ensure VLC is installed from https://www.videolan.org/vlc/\n"
    ) from _e
except Exception as _e:
    raise RuntimeError(
        f"\n\n  Could not load libvlc: {_e}\n"
        "  Make sure VLC (64-bit) is installed and matches your Python bitness.\n"
        "  Download: https://www.videolan.org/vlc/\n"
    ) from _e


# ── VLC state sets ─────────────────────────────────────────────────────────────

# How long a freshly-started sout recorder may sit in Opening/Buffering before
# we assume the capture never began (used to guard `recording` + `stoprec`).
RECORD_GRACE_SECONDS = 3.0
STALL_TIMEOUT = 30.0

_ACTIVE_STATES = frozenset(
    {
        vlc.State.Opening,
        vlc.State.Buffering,
        vlc.State.Playing,
        vlc.State.Paused,
    }
)

_ERROR_STATES = frozenset(
    {
        vlc.State.Error,
        vlc.State.Ended,
    }
)

_STATE_LABELS = {
    vlc.State.NothingSpecial: "idle",
    vlc.State.Opening: "opening",
    vlc.State.Buffering: "buffering",
    vlc.State.Playing: "playing",
    vlc.State.Paused: "paused",
    vlc.State.Stopped: "stopped",
    vlc.State.Ended: "ended",
    vlc.State.Error: "error",
}


# ── RadioPlayer ────────────────────────────────────────────────────────


class RadioPlayer:
    """
    Thread-safe internet radio player backed by libvlc via python-vlc.

    Public interface (matches cli_ui.py expectations):
      play(url)          → bool
      stop()
      is_playing()       → bool
      set_volume(0-100)
      toggle_mute()      → bool
      get_current_metadata() → {"title": str, "artist": str}
      get_current_url()  → str | None
      set_equalizer_preset(name)
      toggle_equalizer(bool)
      get_state_label()  → str
      record(url, path)  → start recording to file
      stop_recording()
      shutdown()
    """

    def __init__(
        self,
        on_permanent_failure: Optional[Callable[[str], None]] = None,
        on_playing: Optional[Callable[[str], None]] = None,
    ):
        self._on_failure = on_permanent_failure
        self._on_playing_cb = on_playing
        self._volume = 70
        self._muted = False
        self._fade = 1.0  # sleep-timer volume multiplier (1.0 = no fade)
        self._station_volume: int | None = None  # per-station override (None = global)
        self._output_device: str | None = None  # libvlc audio output device id
        self._buffer_seconds = 3  # :network-caching, 1-30 s
        self.equalizer = Equalizer()
        self._eq_obj = None  # Keep VLC EQ object alive (prevent GC)

        self._current_url: str | None = None
        self._intentional_stop = False
        self.reconnecting = False
        self._reconnect_count = 0
        self._play_start = 0.0
        self._play_attempt = 0
        self._played_since_play = False  # stream reached Playing since play()

        self._vlc_lock = threading.RLock()
        self._reconnect_lock = threading.Lock()
        self._monitor_gen = 0

        # Recording
        self._rec_player: vlc.MediaPlayer | None = None
        self._rec_instance: vlc.Instance | None = None
        self._rec_path: str | None = None
        self._rec_started: float = 0.0
        self._rec_ever_playing: bool = False

        # Create VLC instance + player
        self._instance: vlc.Instance = vlc.Instance(*VLC_INSTANCE_ARGS)
        self._player: vlc.MediaPlayer = self._instance.media_player_new()
        self._media: vlc.Media | None = None

        # Attach VLC event callbacks
        em = self._player.event_manager()
        em.event_attach(vlc.EventType.MediaPlayerEncounteredError, self._on_vlc_error)
        em.event_attach(vlc.EventType.MediaPlayerEndReached, self._on_vlc_end)
        em.event_attach(vlc.EventType.MediaPlayerPlaying, self._on_vlc_playing)
        em.event_attach(vlc.EventType.MediaPlayerBuffering, self._on_vlc_buffering)

        # EQ change → re-apply automatically
        self.equalizer.set_on_change_callback(self._apply_eq)

        # Health monitor
        self._health_stop = threading.Event()
        self._health_thread = threading.Thread(
            target=self._health_loop, daemon=True, name="vlc-health"
        )
        self._health_thread.start()

        log("VLC player ready (python-vlc / libvlc)", "info")

    # ── VLC events ────────────────────────────────────────────────────────────

    def _on_vlc_error(self, event):
        if not self._intentional_stop and self._current_url:
            log("VLC error event received", "warning")
            threading.Thread(
                target=self._recover_playback,
                args=("VLC reported error",),
                daemon=True,
                name="recover",
            ).start()

    def _on_vlc_end(self, event):
        if not self._intentional_stop and self._current_url:
            log("VLC stream ended unexpectedly", "warning")
            threading.Thread(
                target=self._recover_playback,
                args=("Stream ended",),
                daemon=True,
                name="recover",
            ).start()

    def _on_vlc_playing(self, event):
        log("VLC: now playing", "debug")
        # Reset reconnect counter on confirmed playback
        if self._reconnect_count > 0:
            log(f"Stream recovered after {self._reconnect_count} attempt(s)", "info")
        self._reconnect_count = 0
        self.reconnecting = False
        self._played_since_play = True
        # Runs on a VLC thread: the callback must not call libvlc.
        if self._on_playing_cb:
            url = self._current_url
            if url:
                try:
                    self._on_playing_cb(url)
                except Exception as e:
                    log(f"on_playing callback error: {e}", "debug")

    def _on_vlc_buffering(self, event):
        log("VLC: buffering…", "debug")

    # ── Play ──────────────────────────────────────────────────────────────────

    def play(self, url: str) -> bool:
        if not is_safe_url(url):
            log(f"Blocked unsafe URL: {url!r}", "warning")
            return False

        with self._vlc_lock:
            # Signal intentional so existing event handlers don't kick in
            self._intentional_stop = True
            self._player.stop()
            self._intentional_stop = False

            self._current_url = url
            self._reconnect_count = 0
            self.reconnecting = False
            self._played_since_play = False
            self._play_start = time.time()
            self._monitor_gen += 1
            self._play_attempt += 1

            # Build media with per-item network options
            media = self._instance.media_new(url)
            media.add_option(f":network-caching={self._buffer_seconds * 1000}")
            media.add_option(f":live-caching={self._buffer_seconds * 1000}")
            media.add_option(":http-reconnect")
            self._player.set_media(media)
            self._media = media

            rc = self._player.play()
            if rc != 0:
                log(f"VLC play() returned {rc}", "error")
                self._current_url = None
                return False

            # Apply volume and EQ right after play()
            self._apply_audible_volume()
            self._apply_eq()
            if self._output_device:
                self._apply_output_device()

        log(f"Playing: {url}", "info")
        return True

    def _apply_output_device(self) -> None:
        """Re-apply the chosen output device after play()."""
        if not self._output_device:
            return
        try:
            self._player.audio_output_device_set(None, self._output_device)
        except Exception as e:
            log(f"Audio output device set failed ({self._output_device}): {e}", "warning")

    # ── Stop ──────────────────────────────────────────────────────────────────

    def stop(self):
        self._intentional_stop = True
        self.reconnecting = False
        with self._vlc_lock:
            self._player.stop()
        self._current_url = None
        self._reconnect_count = 0
        self._played_since_play = False
        self._monitor_gen += 1

    # ── Pause / Resume ────────────────────────────────────────────────────────

    def toggle_pause(self) -> bool | None:
        """
        Toggle pause on the current stream.
        Returns True if now paused, False if resumed,
        or None when there is nothing to pause.
        """
        if not self._current_url or self._intentional_stop or self.reconnecting:
            return None
        with self._vlc_lock:
            state = self._player.get_state()
            if state == vlc.State.Playing:
                self._player.pause()  # libvlc pause() toggles
                return True
            if state == vlc.State.Paused:
                self._player.pause()
                return False
        return None

    def is_paused(self) -> bool:
        return (
            bool(self._current_url)
            and not self._intentional_stop
            and not self.reconnecting
            and self._player.get_state() == vlc.State.Paused
        )

    # ── Health monitor ────────────────────────────────────────────────────────

    def _health_loop(self):
        """Periodic state check; triggers recovery if stream silently stalls."""
        stalled_url = None
        stalled_attempt = -1
        stalled_since = 0.0
        while not self._health_stop.wait(HEALTH_INTERVAL):
            try:
                if self._intentional_stop or not self._current_url:
                    stalled_url = None
                    stalled_since = 0.0
                    continue
                state = self._player.get_state()
                url = self._current_url
                if state in _ERROR_STATES:
                    stalled_url = None
                    stalled_since = 0.0
                    self._recover_playback(f"Health check: state={_STATE_LABELS.get(state, state)}")
                    continue
                if state in (vlc.State.Opening, vlc.State.Buffering):
                    now = time.monotonic()
                    attempt = self._play_attempt
                    if stalled_url != url or stalled_attempt != attempt or not stalled_since:
                        stalled_url = url
                        stalled_attempt = attempt
                        stalled_since = now
                    elif now - stalled_since >= STALL_TIMEOUT:
                        self._recover_playback(
                            f"Health check: stalled in {_STATE_LABELS.get(state, state)}"
                        )
                        stalled_url = None
                        stalled_since = 0.0
                else:
                    stalled_url = None
                    stalled_since = 0.0
            except Exception as e:
                log(f"Health check error: {e}", "debug")

    # ── Recovery ──────────────────────────────────────────────────────────────

    def _wait_interruptible(self, seconds: float, gen: int, url: str) -> bool:
        """Wait in slices of at most 1s; False if the wait was cancelled.

        Slicing lets stop() or a new play() cut a long reconnect wait short:
        the generation changes on stop/play, and the next slice sees it.
        """
        remaining = float(seconds)
        while remaining > 0:
            if self._intentional_stop or self._current_url != url or self._monitor_gen != gen:
                return False
            slice_s = min(1.0, remaining)
            time.sleep(slice_s)
            remaining -= slice_s
        return not (
            self._intentional_stop or self._current_url != url or self._monitor_gen != gen
        )

    def _recover_playback(self, reason: str) -> None:
        if self._intentional_stop or not self._current_url:
            return
        if not self._reconnect_lock.acquire(blocking=False):
            return  # Another recovery is already in progress
        gen = self._monitor_gen
        url = self._current_url
        try:
            with self._vlc_lock:
                url = self._current_url
                gen = self._monitor_gen
                if self._intentional_stop or not url:
                    return
                self.reconnecting = True
                self._reconnect_count += 1
                attempt = self._reconnect_count

            if attempt > MAX_RECONNECT:
                slow_attempt = attempt - MAX_RECONNECT
                # A stream that already played keeps retrying slowly; one that
                # never played is dead and fails as before.
                if not self._played_since_play or slow_attempt > SLOW_RETRY_LIMIT:
                    log(f"{reason} — max reconnect attempts reached", "error")
                    with self._vlc_lock:
                        if self._current_url != url or self._monitor_gen != gen:
                            return
                        self.stop()
                    if self._on_failure and url:
                        self._on_failure(url)
                    return
                delay = SLOW_RETRY_SECONDS
                log(
                    f"{reason} — slow retry in {delay}s "
                    f"(attempt {attempt}/{MAX_RECONNECT + SLOW_RETRY_LIMIT})",
                    "warning",
                )
            else:
                delay = RECONNECT_DELAYS[min(attempt - 1, len(RECONNECT_DELAYS) - 1)]
                log(
                    f"{reason} — reconnecting in {delay}s (attempt {attempt}/{MAX_RECONNECT})",
                    "warning",
                )
            if not self._wait_interruptible(delay, gen, url):
                return

            with self._vlc_lock:
                if self._intentional_stop or self._current_url != url or self._monitor_gen != gen:
                    return
                if not self.reconnecting:
                    return  # Stream recovered on its own during the backoff delay
                try:
                    media = self._instance.media_new(url)
                    media.add_option(f":network-caching={self._buffer_seconds * 1000}")
                    media.add_option(":http-reconnect")
                    self._player.set_media(media)
                    self._media = media
                    self._play_attempt += 1
                    self._player.play()
                    self._apply_audible_volume()
                    self._apply_eq()
                    self._apply_output_device()
                except Exception as e:
                    log(f"Reconnect attempt failed: {e}", "error")
                    self.reconnecting = False

        finally:
            # reconnecting flag is cleared by _on_vlc_playing or if we gave up
            gave_up = self._reconnect_count > MAX_RECONNECT + SLOW_RETRY_LIMIT or (
                self._reconnect_count > MAX_RECONNECT and not self._played_since_play
            )
            if (
                gave_up
                or self._monitor_gen != gen
                or self._current_url != url
                or self._intentional_stop
            ):
                self.reconnecting = False
            self._reconnect_lock.release()

    # ── Volume / Mute ─────────────────────────────────────────────────────────

    def set_volume(self, vol: int):
        vol = max(0, min(100, int(vol)))
        self._volume = vol
        self._apply_audible_volume()

    def set_fade(self, factor: float) -> None:
        """Sleep-timer fade: audible volume = volume * factor, saved volume untouched."""
        try:
            value = float(factor)
        except (TypeError, ValueError):
            value = 1.0
        self._fade = max(0.0, min(1.0, value))
        self._apply_audible_volume()

    def set_station_volume(self, vol: int | None) -> None:
        """Per-station volume (0-100) applied on top of the global volume.

        Pass None to clear the override and go back to the global volume.
        The saved/global volume is never changed by this.
        """
        if vol is None:
            self._station_volume = None
        else:
            self._station_volume = max(0, min(100, int(vol)))
        self._apply_audible_volume()

    def get_station_volume(self) -> int | None:
        return self._station_volume

    def _apply_audible_volume(self) -> None:
        if self._muted:
            self._player.audio_set_volume(0)
            return
        base = self._station_volume if self._station_volume is not None else self._volume
        self._player.audio_set_volume(int(round(base * self._fade)))

    def list_output_devices(self) -> list[dict]:
        """Return audio output devices as ``[{"id": ..., "name": ...}]``.

        libvlc returns a linked list (or None when the audio output does not
        support enumeration). Fail-soft: always returns a list.
        """
        try:
            node = self._player.audio_output_device_enum()
        except Exception as e:
            log(f"Audio device enumeration failed: {e}", "debug")
            return []
        devices: list[dict] = []
        try:
            while node:
                name = getattr(node, "device", None) or getattr(node, "description", None) or ""
                device_id = getattr(node, "device_id", None) or ""
                if device_id:
                    devices.append({"id": device_id, "name": str(name)})
                node = getattr(node, "next", None)
        except Exception as e:
            log(f"Audio device list error: {e}", "debug")
        return devices

    def set_output_device(self, device_id: str | None) -> bool:
        """Select an audio output device (None = system default).

        Returns False (and keeps the default) when the device is not present.
        libvlc wants ``module=None`` so the output moves immediately.
        """
        if device_id is None:
            self._output_device = None
            return True
        ids = {d["id"] for d in self.list_output_devices()}
        if device_id not in ids:
            log(f"Audio output device not found: {device_id!r}", "warning")
            self._output_device = None
            return False
        self._output_device = device_id
        try:
            self._player.audio_output_device_set(None, device_id)
        except Exception as e:
            log(f"Audio output device set failed: {e}", "warning")
            self._output_device = None
            return False
        return True

    def get_output_device(self) -> str | None:
        return self._output_device

    def get_volume(self) -> int:
        return self._volume

    def set_buffer(self, seconds: int) -> None:
        """Set the network buffer (1-30 s, default 3); applies from the next play."""
        value = int(seconds)
        if not 1 <= value <= 30:
            raise ValueError("buffer must be between 1 and 30 seconds")
        self._buffer_seconds = value

    def get_buffer(self) -> int:
        return self._buffer_seconds

    def toggle_mute(self) -> bool:
        self._muted = not self._muted
        self._apply_audible_volume()
        return self._muted

    def is_muted(self) -> bool:
        return self._muted

    # ── State ─────────────────────────────────────────────────────────────────

    def is_playing(self) -> bool:
        if self.reconnecting:
            return True  # Show as active while reconnecting
        if self._intentional_stop or not self._current_url:
            return False
        return self._player.get_state() in _ACTIVE_STATES

    def get_state_label(self) -> str:
        if self.reconnecting:
            return "reconnecting"
        return _STATE_LABELS.get(self._player.get_state(), "unknown")

    def get_current_url(self) -> str | None:
        return self._current_url

    # ── Metadata ──────────────────────────────────────────────────────────────

    def get_current_metadata(self) -> dict:
        """
        Return ICY metadata from the live stream.
        VLC updates Meta.NowPlaying automatically from ICY headers.
        No polling or parsing needed — just call get_meta().
        """
        if not self._media:
            return {"title": "", "artist": ""}
        now_playing = (self._media.get_meta(vlc.Meta.NowPlaying) or "").strip()
        title = (self._media.get_meta(vlc.Meta.Title) or "").strip()
        artist = (self._media.get_meta(vlc.Meta.Artist) or "").strip()
        # NowPlaying (ICY StreamTitle) is the most useful for radio
        return {"title": now_playing or title, "artist": artist}

    # ── Equalizer ─────────────────────────────────────────────────────────────

    def set_equalizer_preset(self, preset: str):
        self.equalizer.set_preset(preset)
        # _apply_eq is called by the on_change_callback

    def toggle_equalizer(self, enabled: bool):
        self.equalizer.toggle(enabled)
        # _apply_eq is called by the on_change_callback

    def _apply_eq(self):
        """Apply current equalizer state to the VLC player via libvlc AudioEqualizer."""
        if not self.equalizer.enabled or self.equalizer.current_preset == "None":
            self._player.set_equalizer(None)
            self._eq_obj = None
            return

        eq = vlc.AudioEqualizer()
        eq.set_preamp(0.0)
        bands = self.equalizer.get_bands()
        for i, gain in enumerate(bands):
            eq.set_amp_at_index(float(gain), i)

        self._player.set_equalizer(eq)
        self._eq_obj = eq  # Prevent GC — libvlc holds a raw pointer!
        log(f"EQ applied via libvlc: {self.equalizer.current_preset}", "debug")

    # ── Recording ─────────────────────────────────────────────────────────────

    def record(self, url: str, output_path: str) -> bool:
        """
        Start recording the stream to a file in parallel with live playback.
        Uses a separate VLC instance so recording doesn't affect playback.
        """
        if not is_safe_url(url):
            return False
        if not output_path or any(ch in ',{}"' or ord(ch) < 32 for ch in output_path):
            log(f"Recording rejected: unsafe output path {output_path!r}", "error")
            return False
        self.stop_recording()

        self._rec_instance = vlc.Instance("--no-video", "--quiet")
        self._rec_player = self._rec_instance.media_player_new()

        # Transcode to MP3 while capturing so the saved file is ALWAYS a valid
        # .mp3 regardless of source codec — plain `mux=raw` passthrough only
        # works for native MPEG Audio and produces broken files from
        # OGG/Opus/FLAC streams.
        sout = (
            "#transcode{vcodec=none,acodec=mp3,ab=192,channels=2,samplerate=44100}"
            f":duplicate{{dst=std{{access=file,mux=raw,dst={output_path}}},"
            f"dst=nodisplay}}"
        )
        media = self._rec_instance.media_new(url, f"sout={sout}", "sout-keep")
        self._rec_player.set_media(media)
        result = self._rec_player.play()
        if result == 0:
            self._rec_path = output_path
            self._rec_started = time.time()
            self._rec_ever_playing = False
            log(f"Recording started → {output_path}", "info")
            return True
        else:
            log(f"Recording failed (VLC returned {result})", "error")
            self.stop_recording()
            return False

    def stop_recording(self):
        """Stop any active recording and return the saved path (or None)."""
        live = self._finalize_recording()
        path: str | None = self._rec_path if live else None
        if path:
            log(f"Recording stopped. File: {path}", "info")
        self._rec_path = None
        self._rec_started = 0.0
        self._rec_ever_playing = False
        return path

    def is_recording(self) -> bool:
        if self._rec_player is None or not self._rec_path:
            return False
        if self._rec_player.get_state() not in _ACTIVE_STATES:
            return False
        if self._rec_ever_playing:
            return True
        # A fresh sout recorder can report Opening while the stream is still
        # negotiating; it only becomes a real recording once VLC has started
        # reading data or the grace window has elapsed.
        if self._rec_player.get_state() in (vlc.State.Playing, vlc.State.Buffering):
            self._rec_ever_playing = True
        return (time.time() - self._rec_started) >= RECORD_GRACE_SECONDS or self._rec_ever_playing

    def _finalize_recording(self) -> bool:
        """Flush and release the sout recorder; False if capture never started."""
        live = self.is_recording()
        if self._rec_player is not None:
            try:
                self._rec_player.stop()
                self._rec_player.release()
            except Exception:
                pass
            self._rec_player = None
        if self._rec_instance is not None:
            try:
                self._rec_instance.release()
            except Exception:
                pass
            self._rec_instance = None
        return live

    def get_recording_path(self) -> str | None:
        return self._rec_path

    def recording_failed(self) -> bool:
        """True when a recorder exists but VLC has put it in an error/ended state."""
        return self._rec_player is not None and self._rec_player.get_state() in _ERROR_STATES

    # ── Shutdown ──────────────────────────────────────────────────────────────

    def shutdown(self):
        """Release all VLC resources. Call on application exit."""
        self._health_stop.set()
        self.stop_recording()
        self.stop()
        try:
            self._player.release()
            self._instance.release()
        except Exception:
            pass
        log("VLC player shut down cleanly", "info")
