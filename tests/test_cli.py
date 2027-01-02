"""CLI dispatch regression tests (run on the fake vlc module from conftest)."""

import pytest


def test_cli_helpers():
    from radio_ps.ui.cli_ui import _clean_name, _fmt_elapsed, _quality_badge, _truncate

    assert _clean_name("") == "Unknown Station"
    assert _truncate("abcdef", 4) == "abc…"
    assert _quality_badge(320).startswith("[bold green]")
    assert _fmt_elapsed(3661) == "1h 01m 01s"


def test_clean_name_preserves_real_names():
    from radio_ps.ui.cli_ui import _clean_name

    assert _clean_name("Radio City - Hindi") == "Radio City - Hindi"
    assert _clean_name("(90.4) Community FM") == "(90.4) Community FM"
    assert _clean_name("Mirchi (Kannada)") == "Mirchi (Kannada)"
    assert _clean_name("  - Radio One - ") == "Radio One"
    assert _clean_name("  ") == "Unknown Station"


def test_display_title_keeps_question_marks_and_hides_urls():
    from radio_ps.ui.cli_ui import _display_title

    assert _display_title("Band - Where Are You?", "http://a/s") == "Band - Where Are You?"
    assert _display_title("listen.mp3?sid=1", "http://x/listen.mp3?sid=1") == ""
    assert _display_title("listen.mp3", "http://x/listen.mp3") == ""
    assert _display_title("stream.m3u8", "http://x/stream.m3u8") == ""
    assert _display_title("", "http://x/stream") == ""
    assert _display_title("Some Title", "http://x/stream") == "Some Title"


def test_quality_badge_zero_bitrate_placeholder():
    # Stations with unknown bitrate must show a dash, not an empty cell.
    from radio_ps.ui.cli_ui import _quality_badge

    assert _quality_badge(0) == "[dim]—[/dim]"
    assert "—" in _quality_badge(-5)
    assert "—" in _quality_badge(0, "MP3")  # 0 kbps is unknown, not "0k"
    assert "—" in _quality_badge(999)  # > 320 kbps is bogus -> unknown


def test_quality_badge_shows_real_values():
    from radio_ps.ui.cli_ui import _quality_badge

    badge = _quality_badge(128, "MP3")
    assert "128k" in badge and "MP3" in badge
    assert "HD" not in badge and "HQ" not in badge
    assert "[green]" in badge
    assert "[bold green]" in _quality_badge(256, "AAC")
    assert "[dim]" in _quality_badge(64, "MP3")
    # Codec UNKNOWN is omitted; multi-codec strings show the first codec only.
    assert "UNKNOWN" not in _quality_badge(128, "UNKNOWN")
    assert _quality_badge(128, "AAC,H.264") == _quality_badge(128, "AAC")
    assert "aac" in _quality_badge(128, "aac, h.264").lower()
    assert "H.264" not in _quality_badge(128, "AAC,H.264")


def test_truncate_measures_terminal_cells():
    from rich.cells import cell_len

    from radio_ps.ui.cli_ui import _truncate

    assert cell_len(_truncate("日本" * 20, 10)) <= 10
    assert _truncate("日本日本", 5) == "日本…"
    assert _truncate("日本日本", 4) == "日…"
    assert _truncate("abc", 10) == "abc"
    assert _truncate("abcdef", 4) == "abc…"


def test_kannada_name_renders_in_table(cli):
    cli._stations = [
        {
            "name": "ఫేవరిట్ ರೇಡಿಯೋ ಕನ್ನಡ",
            "url": "http://k.example/live",
            "country": "India",
            "bitrate": 128,
            "codec": "AAC,H.264",
        }
    ]
    c = _capture(cli, width=80)
    cli._list_stations()
    out = _plain(c.file.getvalue())
    assert "128k" in out and "AAC" in out


def test_mute_does_not_crash(cli):
    # Regression BUG-01: bare `green` identifier used to raise NameError.
    cli._dispatch("m")
    cli._dispatch("m")


def test_sort_no_args_does_not_crash(cli):
    # Regression BUG-02: malformed `[red>` markup used to raise MarkupError.
    cli._dispatch("sort")


def test_bare_command_usage_hints(cli):
    import re

    ansi = re.compile(r"\x1b\[[0-9;]*m")
    for command, expected in (
        ("sort", "Usage: sort <name|bitrate|votes|country>"),
        ("v", "Usage: v <0-100>"),
        ("sleep", "Usage: sleep <minutes | HH:MM | off>"),
    ):
        c = _capture(cli)
        cli._dispatch(command)
        out = ansi.sub("", c.file.getvalue())
        assert expected in out
    assert cli._sleep_thread is None


def test_log_rejects_zero_and_negative_counts(cli, data_dir, monkeypatch):
    import re

    ansi = re.compile(r"\x1b\[[0-9;]*m")
    log_file = data_dir / "count.log"
    log_file.write_text("line one\nline two\n", encoding="utf-8")
    monkeypatch.setattr("radio_ps.ui.cli_ui.get_log_path", lambda: str(log_file))
    for command in ("log 0", "log -2"):
        c = _capture(cli)
        cli._dispatch(command)
        out = ansi.sub("", c.file.getvalue())
        assert "line one" not in out and "Usage: log [N]" in out


def test_stop_command(cli):
    cli._stations = [{"name": "X", "url": "http://example.com/s"}]
    cli._dispatch("p 1")
    cli._dispatch("stop")
    assert cli._player.is_playing() is False


def test_volume_persisted_on_shutdown(cli):
    # Regression BUG-08: shutdown used to save hardcoded volume 70.
    from radio_ps.utils.storage import load_session

    cli._dispatch("v 45")
    cli._shutdown()
    assert load_session()["volume"] == 45


def test_volume_autosaved_without_shutdown(cli):
    from radio_ps.utils.storage import load_session

    cli._dispatch("v 55")
    assert load_session()["volume"] == 55


def test_station_autosaved_without_shutdown(cli):
    from radio_ps.utils.storage import load_session

    cli._stations = [{"name": "X", "url": "http://example.com/s"}]
    cli._dispatch("p 1")
    session = load_session()
    assert session["last_station"]["url"] == "http://example.com/s"


def test_esc_strips_terminal_controls():
    from radio_ps.ui.cli_ui import _esc

    out = _esc("bad\x1b]52;c;QQ==\x07 title\x1b[2J [red]x")
    assert "\x1b" not in out
    assert "\x07" not in out
    assert "\\[red]x" in out


def test_station_table_strips_terminal_controls(cli):
    cli._stations = [
        {
            "name": "Bad\x1b]52;c;QQ==\x07 Station",
            "url": "http://x/1",
            "country": "US\x1b[2J",
            "bitrate": 128,
        }
    ]
    c = _capture(cli)
    cli._list_stations()
    out = c.file.getvalue()
    assert "\x1b]52" not in out
    assert "\x1b[2J" not in out


def test_now_playing_strips_terminal_controls(cli):
    station = {
        "name": "Bad\x1b]0;title\x07 Station",
        "url": "http://x/1",
        "country": "US\x1b[2J",
        "bitrate": 128,
    }
    cli._stations = [station]
    cli._current = 0
    cli._last_url = "http://x/1"
    cli._player.get_current_metadata = lambda: {"title": "Song\x1b]52;c;QQ==\x07"}
    c = _capture(cli)
    cli._show_now_playing(station)
    out = c.file.getvalue()
    assert "\x1b]52" not in out
    assert "\x1b]0;title" not in out
    assert "\x1b[2J" not in out


def test_station_info_strips_terminal_controls(cli):
    station = {
        "name": "Name\x1b]52;c;QQ==\x07",
        "url": "http://x/1",
        "country": "US\x1b[2J",
        "tags": "tag\x1b]0;title\x07",
        "bitrate": 128,
    }
    cli._stations = [station]
    cli._current = 0
    cli._last_url = "http://x/1"
    cli._current_index = lambda: 0
    c = _capture(cli)
    cli._show_station_info()
    out = c.file.getvalue()
    assert "\x1b]52" not in out
    assert "\x1b]0;title" not in out
    assert "\x1b[2J" not in out


def test_cli_shows_recovery_warning(cli, data_dir):
    import json

    from radio_ps.utils import storage

    storage.pop_recovery_warnings()
    (data_dir / "favorites.json").write_text("{bad", encoding="utf-8")
    (data_dir / "favorites.json.bak").write_text(
        json.dumps([{"name": "Good", "url": "http://good"}]), encoding="utf-8"
    )
    cli._favorites = storage.load_favorites()
    c = _capture(cli)
    cli._show_data_warnings()
    out = _plain(c.file.getvalue())
    assert "Recovered favorites.json from backup" in out


def test_eq_wiring_enables_equalizer(cli):
    # Regression BUG-04: the EQ could never be enabled before this fix.
    cli._dispatch("eq jazz")
    assert cli._player.equalizer.enabled is True
    assert cli._player.equalizer.current_preset == "Jazz"
    cli._dispatch("eq NONE")
    assert cli._player.equalizer.enabled is False


def test_unknown_eq_preset_is_error_not_crash(cli):
    cli._dispatch("eq doesnotexist")  # must print an error, not raise


def test_pause_resumes_playback(cli):
    cli._stations = [{"name": "X", "url": "http://example.com/s"}]
    cli._dispatch("p 1")
    cli._dispatch("pause")
    assert cli._player.is_paused() is True
    cli._dispatch("pause")
    assert cli._player.is_paused() is False


def test_pause_without_stream_is_safe(cli):
    cli._player._current_url = None
    cli._dispatch("pause")  # must print an error, not raise
    assert cli._player.toggle_pause() is None


def test_toggle_pause_reports_pre_pause_state(cli):
    player = cli._player
    player.play("http://example.com/s")
    player._player.state = "Playing"
    player._player.pause = lambda: None  # libvlc updates state asynchronously
    assert player.toggle_pause() is True
    player._player.state = "Paused"
    assert player.toggle_pause() is False


def test_record_transcodes_to_mp3(cli):
    # Recording must produce valid MP3 for ANY source codec (OGG included),
    # so the sout chain has to carry a transcode step.
    ok = cli._player.record("http://example.com/stream.ogg", "rec.mp3")
    assert ok is True
    opts = cli._player._rec_player.media.options
    assert any("acodec=mp3" in str(o) for o in opts)
    cli._player.stop_recording()


def test_record_rejects_sout_delimiters(cli):
    for path in ("bad,path.mp3", "bad{path}.mp3", "bad}path.mp3", 'bad"path.mp3'):
        assert cli._player.record("http://example.com/stream", path) is False
        assert cli._player._rec_player is None


def test_stop_command_ends_active_recording(cli):
    # Regression: `stop` used to leave the sout recorder running while the CLI
    # still claimed to be recording, so the next `record` refused to start.
    cli._stations = [{"name": "X", "url": "http://example.com/s"}]
    cli._dispatch("p 1")
    cli._dispatch("record")
    assert cli._recording is True
    cli._dispatch("stop")
    assert cli._recording is False
    assert cli._player.get_recording_path() is None
    assert cli._player.is_recording() is False


def test_stoprec_reports_missing_audio(cli):
    # Regression: `stoprec` used to print "Saved: <path>" for a recorder that
    # never started capturing and left a zero-byte file behind.
    cli._stations = [{"name": "X", "url": "http://example.com/s"}]
    cli._dispatch("p 1")
    cli._dispatch("record")
    # Simulate a recorder still sitting in Opening long enough to be stale.
    cli._player._rec_started = 0.0
    cli._recording = True
    cli._cmd_stop_rec()
    assert cli._recording is False


def test_untrusted_markup_is_printed_literally(cli, data_dir, monkeypatch):
    import re

    ansi = re.compile(r"\x1b\[[0-9;]*m")
    cli._stations = [
        {
            "name": "[/]",
            "url": "http://a.example/[x]",
            "country": "[red]",
            "tags": "[/]",
            "bitrate": 128,
            "codec": "[bold]",
            "votes": 1,
        }
    ]
    cli._dispatch("p 1")

    c = _capture(cli)
    cli._dispatch("info")
    plain = ansi.sub("", c.file.getvalue())
    assert "Name: [/]" in plain
    assert "Tags: [/]" in plain

    c = _capture(cli)
    cli._dispatch("s [/]")
    assert "No results for '[/]'" in ansi.sub("", c.file.getvalue())

    c = _capture(cli)
    cli._dispatch("eq [red]")
    assert "Unknown preset '[red]'" in ansi.sub("", c.file.getvalue())

    c = _capture(cli)
    cli._dispatch("[/]")
    assert "Unknown command: [/]" in ansi.sub("", c.file.getvalue())

    log_file = data_dir / "markup.log"
    log_file.write_text("line [/] [red]\n", encoding="utf-8")
    monkeypatch.setattr("radio_ps.ui.cli_ui.get_log_path", lambda: str(log_file))
    c = _capture(cli)
    cli._dispatch("log")
    assert "line [/] [red]" in ansi.sub("", c.file.getvalue())


def test_play_blocked_while_recording(cli):
    # Switching stations mid-recording would orphan the recorder.
    cli._stations = [
        {"name": "A", "url": "http://a.example/stream"},
        {"name": "B", "url": "http://b.example/stream"},
    ]
    cli._dispatch("p 1")
    cli._recording = True
    for command in ("p 2", "n", "b", "r", "2"):
        cli._dispatch(command)
        assert cli._player.get_current_url() == "http://a.example/stream"


def test_current_station_follows_url_after_sort(cli):
    from radio_ps.utils.storage import load_session

    cli._stations = [
        {"name": "Zulu", "url": "http://z.example/stream"},
        {"name": "Alpha", "url": "http://a.example/stream"},
    ]
    cli._dispatch("p 2")
    assert cli._player.get_current_url() == "http://a.example/stream"

    _capture(cli)
    cli._dispatch("sort name")
    assert cli._current == 0

    c = _capture(cli)
    cli._dispatch("info")
    out = c.file.getvalue()
    assert "Name: Alpha" in _plain(out)
    assert "http://a.example/stream" in out

    cli._shutdown()
    assert load_session()["last_station"]["url"] == "http://a.example/stream"


def test_stopped_station_follows_url_after_sort(cli):
    from radio_ps.utils.storage import load_session

    cli._stations = [
        {"name": "Zulu", "url": "http://z.example/stream"},
        {"name": "Alpha", "url": "http://a.example/stream"},
    ]
    cli._dispatch("p 1")
    cli._dispatch("stop")
    cli._dispatch("sort name")
    assert cli._current == 1

    c = _capture(cli)
    cli._dispatch("info")
    out = c.file.getvalue()
    assert "Name: Zulu" in _plain(out)
    assert "http://z.example/stream" in out

    cli._shutdown()
    assert load_session()["last_station"]["url"] == "http://z.example/stream"


def test_current_cleared_when_station_not_in_new_category(cli):
    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    cli._favorites = []
    cli._load_category("favorites")
    assert cli._current is None
    _capture(cli)
    cli._dispatch("now")
    cli._dispatch("info")


def _capture(cli, width=80):
    """Swap the CLI console for a StringIO-backed one and return it."""
    import io

    from rich.console import Console

    cli._console = Console(file=io.StringIO(), force_terminal=True, width=width)
    return cli._console


def _plain(text):
    import re

    return re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", text)


def test_unknown_category_rejected_without_network(cli):
    # Regression: `cat zzz` used to trigger a live API query for a category
    # that cannot exist, then print an empty list with no explanation.
    c = _capture(cli)
    cli._dispatch("cat zzz")
    assert cli._category == "top"  # unchanged
    out = c.file.getvalue()
    assert "Unknown category" in out
    assert "top" in out  # the valid list is shown


def test_bare_cat_lists_categories(cli):
    # Regression: bare `cat` printed nothing at all.
    c = _capture(cli)
    cli._dispatch("cat")
    assert "Categories:" in c.file.getvalue()


def test_recent_is_a_reachable_category(cli):
    # `recent` is advertised in the README/help but was missing from CATEGORIES,
    # so `cat recent` fell through to a live query.
    cli._dispatch("cat recent")
    assert cli._category == "recent"


def test_info_without_stations_explains_why(cli):
    # Regression: `info` returned silently when nothing was loaded.
    c = _capture(cli)
    cli._dispatch("info")
    out = c.file.getvalue()
    assert "No stations loaded" in out or "No station selected" in out


def test_mute_echo_follows_player_state(cli):
    # Regression: the label was derived from toggle_mute()'s return, so a
    # second press could report the opposite of the audio state.
    c = _capture(cli)
    cli._dispatch("m")
    assert cli._player.is_muted() is True
    cli._dispatch("m")
    assert cli._player.is_muted() is False
    out = c.file.getvalue()
    assert "Mute: ON" in out and "Mute: OFF" in out


def test_station_table_fits_narrow_console(cli):
    # Regression: fixed 42-wide Station column overflowed a 50-column console.
    import re

    ansi = re.compile(r"\x1b\[[0-9;]*m")
    c = _capture(cli, width=50)
    cli._stations = [
        {"name": f"Station {i}", "url": f"http://x/{i}", "country": "Germany", "bitrate": 128}
        for i in range(45)
    ]
    cli._list_stations()
    out = ansi.sub("", c.file.getvalue())
    assert all(len(line) <= 50 for line in out.splitlines())


def test_eq_partial_preset_matches(cli):
    # 'bass' should uniquely resolve to Bass Boost and enable it.
    cli._dispatch("eq bass")
    assert cli._player.equalizer.current_preset == "Bass Boost"
    assert cli._player.equalizer.enabled is True


def test_eq_list_shows_panel(cli):
    cli._dispatch("eq ls")
    cli._dispatch("eq list")


def test_cat_numeric_category(cli):
    cli._dispatch("cat 6")  # 6th category = jazz
    assert cli._category == "jazz"


def test_record_sanitizes_filename(cli):
    # Regression SEC-01: traversal/punctuation must not survive into the path.
    captured = {}

    def fake_record(url, path):
        captured["path"] = path
        return True

    cli._player.record = fake_record
    cli._player._current_url = "http://example.com/s"
    cli._cmd_record(["..\\..\\evil,name}.mp3"])
    p = captured["path"]
    assert ".." not in p and "," not in p and "}" not in p
    assert "evilnamemp3" in p or "evilname" in p


def test_sleep_rejects_zero_and_negative(cli):
    c = _capture(cli)
    cli._cmd_sleep(["0"])
    cli._cmd_sleep(["-1"])
    assert c.file.getvalue().count("Usage") == 2
    assert cli._sleep_thread is None


def test_cancelled_sleep_timer_does_not_stop_playback(cli, monkeypatch):
    import threading

    started_first = threading.Event()
    started_second = threading.Event()
    release_first = threading.Event()
    release_second = threading.Event()
    stops = []
    call_lock = threading.Lock()
    calls = [0]

    def fake_wait(_cancel, _seconds):
        with call_lock:
            calls[0] += 1
            call = calls[0]
        if call == 1:
            started_first.set()
            release_first.wait(2)
            return False
        started_second.set()
        release_second.wait(2)
        return True

    monkeypatch.setattr(cli, "_wait_cancel", fake_wait)
    cli._player.stop = lambda: stops.append(True)

    cli._cmd_sleep(["1"])
    first = cli._sleep_thread
    assert started_first.wait(2)

    cli._cmd_sleep(["1"])
    second = cli._sleep_thread
    assert started_second.wait(2)

    release_first.set()
    first.join(timeout=2)
    assert not first.is_alive()
    assert stops == []

    cli._sleep_cancel.set()
    release_second.set()
    second.join(timeout=2)


def test_pending_reconnect_does_not_restart_new_station(cli, monkeypatch):
    import threading

    import radio_ps.core.player as player_mod

    player = cli._player
    entered = threading.Event()
    release = threading.Event()
    orig_sleep = player_mod.time.sleep

    def fake_sleep(seconds):
        if threading.current_thread().name == "recover-test":
            entered.set()
            release.wait(2)
        else:
            orig_sleep(seconds)

    monkeypatch.setattr(player_mod.time, "sleep", fake_sleep)
    player.play("http://a.example/stream")
    calls = []
    orig_play = player._player.play

    def spy_play():
        calls.append(1)
        return orig_play()

    player._player.play = spy_play
    t = threading.Thread(
        target=player._recover_playback,
        args=("test",),
        name="recover-test",
        daemon=True,
    )
    t.start()
    try:
        assert entered.wait(2)
        assert player.reconnecting is True
        player.play("http://b.example/stream")
        assert player.reconnecting is False
        calls_after_switch = len(calls)
        release.set()
        t.join(2)
    finally:
        release.set()
        t.join(2)

    assert not t.is_alive()
    assert len(calls) == calls_after_switch
    assert player.get_current_url() == "http://b.example/stream"
    assert player.reconnecting is False


def test_reconnect_uses_attempt_delay(cli, monkeypatch):
    import radio_ps.core.player as player_mod

    player = cli._player
    player._player.fire_playing = False  # test reconnect bookkeeping, not confirmations
    player.play("http://a.example/stream")
    delays = []
    monkeypatch.setattr(player_mod, "RECONNECT_DELAYS", [0.01, 0.02])
    monkeypatch.setattr(player_mod.time, "sleep", lambda seconds: delays.append(seconds))

    player._recover_playback("first")
    player._recover_playback("second")

    assert delays == [0.01, 0.02]
    assert player._reconnect_count == 2
    assert player.get_current_url() == "http://a.example/stream"
    player._on_vlc_playing(None)
    assert player._reconnect_count == 0
    assert player.reconnecting is False


def test_previously_playing_stream_gets_slow_retries(cli, monkeypatch):
    """Task 26: a stream that reached Playing keeps retrying slowly."""
    import radio_ps.core.player as player_mod

    player = cli._player
    player.play("http://a.example/stream")  # fake fires Playing -> stream is confirmed
    player._player.fire_playing = False  # reconnect attempts do not re-confirm
    monkeypatch.setattr(player_mod, "RECONNECT_DELAYS", [0.01])
    monkeypatch.setattr(player_mod, "MAX_RECONNECT", 2)
    monkeypatch.setattr(player_mod, "SLOW_RETRY_SECONDS", 0.1)
    monkeypatch.setattr(player_mod, "SLOW_RETRY_LIMIT", 3)
    sleeps = []
    monkeypatch.setattr(player_mod.time, "sleep", lambda s: sleeps.append(s))
    failures = []
    player._on_failure = failures.append

    for _ in range(5):  # 2 fast + 3 slow retries
        player._recover_playback("test")

    assert player.get_current_url() == "http://a.example/stream"
    assert failures == []
    assert player.reconnecting is True

    player._recover_playback("test")  # retries are now used up
    assert player.get_current_url() is None
    assert failures == ["http://a.example/stream"]


def test_stream_that_never_played_fails_without_slow_retries(cli, monkeypatch):
    import radio_ps.core.player as player_mod

    player = cli._player
    player._player.fire_playing = False  # never reaches Playing
    player.play("http://a.example/stream")
    monkeypatch.setattr(player_mod, "RECONNECT_DELAYS", [0.01])
    monkeypatch.setattr(player_mod, "MAX_RECONNECT", 2)
    sleeps = []
    monkeypatch.setattr(player_mod.time, "sleep", lambda s: sleeps.append(s))
    failures = []
    player._on_failure = failures.append

    for _ in range(3):
        player._recover_playback("test")

    assert failures == ["http://a.example/stream"]
    assert len(sleeps) == 2  # only the two fast attempts


def test_slow_wait_cancelled_at_once_by_stop_or_switch(cli, monkeypatch):
    import threading

    import radio_ps.core.player as player_mod

    player = cli._player
    player.play("http://a.example/stream")
    player._player.fire_playing = False
    monkeypatch.setattr(player_mod, "MAX_RECONNECT", 0)
    monkeypatch.setattr(player_mod, "SLOW_RETRY_SECONDS", 60)
    monkeypatch.setattr(player_mod, "SLOW_RETRY_LIMIT", 30)
    slices = []
    entered = threading.Event()
    release = threading.Event()

    def fake_sleep(seconds):
        slices.append(seconds)
        if len(slices) == 1:
            entered.set()
            release.wait(2)

    monkeypatch.setattr(player_mod.time, "sleep", fake_sleep)
    t = threading.Thread(target=player._recover_playback, args=("test",), daemon=True)
    t.start()
    try:
        assert entered.wait(2)
        player.stop()
        release.set()
        t.join(2)
    finally:
        release.set()
        t.join(2)

    assert not t.is_alive()
    assert player.get_current_url() is None
    assert slices and all(s <= 1.0 for s in slices)  # slices of at most 1 second
    assert len(slices) <= 2  # left the wait right after stop()


def test_slow_wait_cancelled_at_once_by_switching_station(cli, monkeypatch):
    import threading

    import radio_ps.core.player as player_mod

    player = cli._player
    cli._stations = [
        {"name": "A", "url": "http://a.example/stream"},
        {"name": "B", "url": "http://b.example/stream"},
    ]
    cli._dispatch("p 1")
    player._player.fire_playing = False
    monkeypatch.setattr(player_mod, "MAX_RECONNECT", 0)
    monkeypatch.setattr(player_mod, "SLOW_RETRY_SECONDS", 60)
    slices = []
    entered = threading.Event()
    release = threading.Event()

    def fake_sleep(seconds):
        slices.append(seconds)
        if len(slices) == 1:
            entered.set()
            release.wait(2)

    monkeypatch.setattr(player_mod.time, "sleep", fake_sleep)
    t = threading.Thread(target=player._recover_playback, args=("test",), daemon=True)
    t.start()
    try:
        assert entered.wait(2)
        cli._dispatch("p 2")  # switch station while the slow wait is in progress
        release.set()
        t.join(2)
    finally:
        release.set()
        t.join(2)

    assert not t.is_alive()
    assert player.get_current_url() == "http://b.example/stream"
    assert len(slices) <= 2


def test_health_check_recovers_stalled_opening(monkeypatch):
    import threading

    import radio_ps.core.player as player_mod

    monkeypatch.setattr(player_mod, "HEALTH_INTERVAL", 0.01)
    monkeypatch.setattr(player_mod, "STALL_TIMEOUT", 0.03)
    player = player_mod.RadioPlayer()
    try:
        called = threading.Event()
        reasons = []

        def fake_recover(reason):
            reasons.append(reason)
            called.set()

        player._recover_playback = fake_recover
        assert player.play("http://a.example/stream")
        player._player.state = "Opening"
        assert called.wait(1)
        assert "stalled in opening" in reasons[0]
    finally:
        player.shutdown()


def test_record_does_not_overwrite_existing_file(cli, data_dir):
    recordings = data_dir / "recordings"
    recordings.mkdir(parents=True)
    existing = recordings / "show.mp3"
    existing.write_bytes(b"old recording")
    captured = {}

    def fake_record(url, path):
        captured["path"] = path
        return True

    cli._player.record = fake_record
    cli._player._current_url = "http://example.com/s"
    cli._cmd_record(["show"])
    assert captured["path"].endswith("show_2.mp3")
    assert existing.read_bytes() == b"old recording"


def test_dispatch_smoke_all_documented_commands(cli):
    """Every README-documented command routes without raising (stubbed network)."""
    commands = [
        "h",
        "ls",
        "now",
        "vlcinfo",
        "datadir",
        "log",
        "clean",
        "preload_status",
        "info",
        "m",
        "sort name",
        "sort bitrate",
        "sort votes",
        "sort country",
        "stop",
        "f",
        "eq",
        "n",
        "b",
        "r",
        "p",
        "s foo",
        "cat top",
        "v 50",
        "sleep 1",
        "sleep 2",
        "eq custom 1 2 3 4 5 6 7 8 9 10",
        "eq bass boost",
        "bogus_cmd",
    ]
    for cmd in commands:
        cli._dispatch(cmd)


def test_empty_state_messages_are_actionable(cli):
    c = _capture(cli)
    cli._dispatch("cat favorites")
    out = _plain(c.file.getvalue())
    assert "No favorites yet" in out and "f <n>" in out

    c = _capture(cli)
    cli._dispatch("cat recent")
    out = _plain(c.file.getvalue())
    assert "No recent stations yet" in out and "p <n>" in out

    c = _capture(cli)
    cli._dispatch("cat top")
    out = _plain(c.file.getvalue())
    assert "No stations found" in out and "refresh" in out


def test_commands_without_stations_give_guidance(cli):
    c = _capture(cli)
    for cmd in ("now", "n", "b", "r", "f"):
        cli._dispatch(cmd)
    assert c.file.getvalue().count("No stations loaded") == 5


def test_invalid_play_number_reports_range(cli):
    cli._stations = [
        {"name": "A", "url": "http://a.example/stream"},
        {"name": "B", "url": "http://b.example/stream"},
    ]
    c = _capture(cli)
    cli._dispatch("p 99")
    out = _plain(c.file.getvalue())
    assert "Invalid station number" in out and "1-2" in out

    c = _capture(cli)
    cli._dispatch("p abc")
    out = _plain(c.file.getvalue())
    assert "Invalid number" in out and "p <n>" in out


def test_errors_suggest_next_step(cli):
    c = _capture(cli)
    cli._dispatch("bogus")
    out = _plain(c.file.getvalue())
    assert "Unknown command: bogus" in out and "Type 'h' for help" in out

    c = _capture(cli)
    cli._dispatch("s xyz")
    out = _plain(c.file.getvalue())
    assert "No results for 'xyz'" in out and "shorter" in out


def test_prompt_shows_context_and_recording_badge(cli):
    cli._category = "jazz"
    assert "jazz" in cli._prompt()
    assert "REC" not in cli._prompt()
    cli._recording = True
    assert "REC" in cli._prompt()

    class AliveThread:
        def is_alive(self):
            return True

    cli._sleep_thread = AliveThread()
    assert "sleep" in cli._prompt()


def test_now_playing_shows_recording_indicator(cli):
    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    cli._recording = True
    cli._recording_path = "/tmp/demo_show.mp3"
    c = _capture(cli)
    cli._dispatch("now")
    import re

    out = re.sub(r"\x1b\[[0-9;]*m", "", c.file.getvalue())
    assert "REC" in out and "demo_show.mp3" in out


def test_sleep_timer_ends_active_recording(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    cli._dispatch("record")
    assert cli._recording is True
    now = [0.0]

    def fast_wait(cancel, seconds):
        now[0] += seconds
        return cancel.is_set()

    monkeypatch.setattr(ui_mod.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(cli, "_wait_cancel", fast_wait)
    cli._cmd_sleep(["1"])
    cli._sleep_thread.join(2)
    assert not cli._sleep_thread.is_alive()
    assert cli._recording is False
    assert cli._recording_path is None
    assert cli._start_time is None
    assert cli._player.get_current_url() is None


def test_refresh_on_search_keeps_results(cli, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "radio_ps.ui.cli_ui.fetch_category",
        lambda c, **kw: calls.append(c) or [],
    )
    monkeypatch.setattr("radio_ps.ui.cli_ui.refresh_categories", lambda: None)
    results = [{"name": "Jazz FM", "url": "http://jazz.example/stream"}]
    cli._stations = list(results)
    cli._category = "search"
    cli._dispatch("refresh")
    assert cli._category == "search"
    assert cli._stations == results
    assert calls == []


def test_record_accepts_unicode_and_rejects_reserved_names(cli):
    captured = {}

    def fake_record(url, path):
        captured["path"] = path
        return True

    cli._player.record = fake_record
    cli._player._current_url = "http://example.com/s"
    cli._cmd_record(["ಹಾಡು"])
    assert captured["path"].endswith("ಹಾಡು.mp3")

    cli._recording = False
    c = _capture(cli)
    cli._cmd_record(["CON"])
    assert "Invalid recording name" in c.file.getvalue()
    assert cli._recording is False


def test_eq_custom_without_values_shows_usage(cli):
    c = _capture(cli)
    cli._dispatch("eq custom")
    out = _plain(c.file.getvalue())
    assert "Usage: eq custom" in out
    assert cli._player.equalizer.enabled is False


def test_play_failure_shows_error(cli):
    cli._stations = [{"name": "Broken FM", "url": "http://broken.example/stream"}]
    cli._player.play = lambda url: False
    c = _capture(cli)
    cli._dispatch("p 1")
    out = _plain(c.file.getvalue())
    assert "Could not play" in out and "Broken FM" in out
    assert cli._last_url is None


def test_run_rejects_unknown_start_category(cli):
    fetched = []
    cli._fetch_initial = lambda cat: fetched.append(cat)
    cli._resume_session = lambda: None
    cli._cmd_loop = lambda: None
    c = _capture(cli)
    cli.run("bogus")
    assert fetched == ["top"]
    assert cli._category == "top"
    assert "Unknown category 'bogus'" in _plain(c.file.getvalue())


def test_reconnect_aborts_if_stream_self_heals_during_delay(cli, monkeypatch):
    import threading

    import radio_ps.core.player as player_mod

    player = cli._player
    player.play("http://a.example/stream")
    entered = threading.Event()
    release = threading.Event()

    def fake_sleep(seconds):
        if threading.current_thread().name == "recover-heal":
            entered.set()
            release.wait(2)

    monkeypatch.setattr(player_mod.time, "sleep", fake_sleep)
    calls = []
    orig_play = player._player.play

    def spy_play():
        calls.append(1)
        return orig_play()

    player._player.play = spy_play
    t = threading.Thread(
        target=player._recover_playback,
        args=("test",),
        name="recover-heal",
        daemon=True,
    )
    t.start()
    try:
        assert entered.wait(2)
        assert player.reconnecting is True
        player._on_vlc_playing(None)
        assert player.reconnecting is False
        release.set()
        t.join(2)
    finally:
        release.set()
        t.join(2)
    assert not t.is_alive()
    assert calls == []
    assert player.get_current_url() == "http://a.example/stream"


def test_recovery_exception_clears_reconnecting(cli, monkeypatch):
    import radio_ps.core.player as player_mod

    player = cli._player
    player.play("http://a.example/stream")
    monkeypatch.setattr(player_mod.time, "sleep", lambda seconds: None)

    def boom(url):
        raise RuntimeError("media boom")

    player._instance.media_new = boom
    player._recover_playback("test")
    assert player.reconnecting is False


def test_health_loop_survives_exceptions(monkeypatch):
    import time

    import radio_ps.core.player as player_mod

    monkeypatch.setattr(player_mod, "HEALTH_INTERVAL", 0.02)
    player = player_mod.RadioPlayer()
    try:
        assert player.play("http://a.example/stream")
        calls = []
        real_get_state = player._player.get_state

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("state boom")
            return real_get_state()

        player._player.get_state = flaky
        deadline = time.monotonic() + 1.0
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(calls) >= 2
        assert player._health_thread.is_alive()
    finally:
        player.shutdown()


def test_health_check_recovers_stalled_opening_while_reconnecting(monkeypatch):
    import threading

    import radio_ps.core.player as player_mod

    monkeypatch.setattr(player_mod, "HEALTH_INTERVAL", 0.01)
    monkeypatch.setattr(player_mod, "STALL_TIMEOUT", 0.03)
    player = player_mod.RadioPlayer()
    try:
        called = threading.Event()
        reasons = []
        player._recover_playback = lambda reason: (reasons.append(reason), called.set())
        assert player.play("http://a.example/stream")
        player.reconnecting = True
        player._player.state = "Opening"
        assert called.wait(1)
        assert "stalled in opening" in reasons[0]
    finally:
        player.shutdown()


def test_favorite_toggle_removes_existing_favorite(cli):
    from radio_ps.utils.storage import load_favorites, save_favorites

    station = {"name": "Jazz FM", "url": "http://jazz.example/stream"}
    cli._stations = [station]
    cli._current = 0
    # Track list membership (index) rather than _current_index() mapping.
    cli._current_index = lambda: 0
    save_favorites([station])
    cli._favorites = [station]
    c = _capture(cli)
    cli._dispatch("f")
    out = _plain(c.file.getvalue())
    assert "Removed from favorites: Jazz FM" in out
    assert cli._favorites == []
    assert load_favorites() == []


def test_search_failure_reports_connection_error(cli, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr("radio_ps.ui.cli_ui.search_stations", boom)
    c = _capture(cli)
    cli._dispatch("s jazz")
    out = _plain(c.file.getvalue())
    assert "Search failed" in out and "connection" in out
    assert "No results" not in out


def test_search_real_fetch_reports_connection_error(cli, monkeypatch):
    """B2: an unreachable Radio Browser must say so, not 'No results'."""
    from radio_ps.core import api
    from radio_ps.ui import cli_ui as ui_mod

    class DownSession:
        def get(self, *a, **k):
            raise api.requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(api, "_get_session", lambda: DownSession())
    monkeypatch.setattr(ui_mod, "search_stations", api.search_stations)
    c = _capture(cli)
    cli._dispatch("s jazz")
    out = _plain(c.file.getvalue())
    assert "Search failed" in out and "connection" in out
    assert "No results" not in out


def test_offline_category_and_favorites_still_work(cli, monkeypatch):
    """Review focus 1: no internet and no cache must not crash or hide favorites."""
    from radio_ps.core import api
    from radio_ps.utils.storage import load_favorites, save_favorites

    class DownSession:
        def get(self, *a, **k):
            raise api.requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(api, "_get_session", lambda: DownSession())
    from radio_ps.services import station_service as ss

    monkeypatch.setattr(ss, "_cache", {})
    monkeypatch.setattr(ss, "_disk_loaded", True)
    fav = {"name": "My Fav", "url": "http://fav.example/stream"}
    save_favorites([fav])
    cli._favorites = load_favorites()

    cli._dispatch("cat jazz")
    c = _capture(cli)
    cli._dispatch("cat favorites")
    out = _plain(c.file.getvalue())
    assert "My Fav" in out


def test_permanent_failure_while_recording_clears_state(cli, monkeypatch):
    """B4: a failed stream must not leave the UI stuck in recording mode."""
    cli._stations = [
        {"name": "A", "url": "http://a.example/stream"},
        {"name": "B", "url": "http://b.example/stream"},
    ]
    cli._dispatch("p 1")
    cli._dispatch("record")
    assert cli._recording is True
    c = _capture(cli)
    cli._on_permanent_failure("http://a.example/stream")
    assert cli._recording is False
    assert cli._recording_path is None
    assert cli._start_time is None
    assert "Failed permanently" in _plain(c.file.getvalue())
    cli._dispatch("p 1")
    assert cli._player.get_current_url() == "http://a.example/stream"
    assert cli._player.is_playing()


def test_recording_failed_detects_recorder_error(cli):
    """B4: a recorder in VLC State.Error clears the REC badge."""
    import vlc

    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    cli._dispatch("record")
    assert cli._player.recording_failed() is False
    cli._player._rec_player.state = vlc.State.Error
    assert cli._player.recording_failed() is True
    c = _capture(cli)
    cli._prompt()
    assert cli._recording is False
    assert "REC" not in cli._prompt()
    assert "Recording" in _plain(c.file.getvalue())


def test_run_announces_resumed_station(cli):
    """B5: resuming the last station must be visible, not silent."""
    from radio_ps.utils.storage import save_session

    save_session(70, {"name": "A", "url": "http://a.example/stream"})
    cli._fetch_initial = lambda cat: None
    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    cli._cmd_loop = lambda: None
    c = _capture(cli)
    cli.run("top")
    out = _plain(c.file.getvalue())
    assert "Resumed: A" in out
    assert cli._player.get_current_url() == "http://a.example/stream"


def test_run_no_resume_skips_last_station(cli):
    from radio_ps.utils.storage import save_session

    save_session(70, {"name": "A", "url": "http://a.example/stream"})
    cli._fetch_initial = lambda cat: None
    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    cli._cmd_loop = lambda: None
    _capture(cli)
    cli.run("top", resume=False)
    assert cli._player.get_current_url() is None


def test_unconfirmed_station_not_saved_to_recent_or_session(cli):
    """B6: a station the player never confirmed playing must not be remembered."""
    from radio_ps.utils.storage import load_recent, load_session

    cli._stations = [{"name": "Dead FM", "url": "http://dead.example/stream"}]

    # Make the player accept play() but never emit MediaPlayerPlaying.
    cli._player.play = lambda url: True
    cli._dispatch("p 1")
    assert load_recent() == []
    assert load_session().get("last_station") is None
    cli._shutdown()
    assert load_recent() == []
    assert load_session().get("last_station") is None


def test_playing_event_for_older_url_is_ignored(cli):
    from radio_ps.utils.storage import load_session

    cli._stations = [
        {"name": "A", "url": "http://a.example/stream"},
        {"name": "B", "url": "http://b.example/stream"},
    ]
    cli._dispatch("p 1")
    cli._dispatch("p 2")
    # A stale Playing event for the previous station must not win over B.
    cli._on_playing("http://a.example/stream")
    assert load_session()["last_station"]["url"] == "http://b.example/stream"
    assert cli._recent[0]["url"] == "http://b.example/stream"


def test_elapsed_counts_only_listening_time(cli, monkeypatch):
    """B9: time spent paused must not count toward the elapsed timer."""
    import radio_ps.ui.cli_ui as ui_mod

    now = [0.0]
    monkeypatch.setattr(ui_mod.time, "time", lambda: now[0])
    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]

    now[0] = 0.0
    cli._play_station(0)
    assert cli._elapsed() == 0

    now[0] = 10.0
    cli._dispatch("pause")
    assert cli._player.is_paused()

    now[0] = 310.0
    cli._dispatch("pause")  # resume

    now[0] = 315.0
    assert cli._elapsed() == 15


def test_favourite_by_number_toggles(cli):
    """B10: `f <n>` must remove an existing favorite, like `f` does."""
    from radio_ps.utils.storage import load_favorites

    cli._stations = [{"name": "Jazz FM", "url": "http://jazz.example/stream"}]
    cli._dispatch("f 1")
    assert any(f["url"] == "http://jazz.example/stream" for f in cli._favorites)
    c = _capture(cli)
    cli._dispatch("f 1")
    out = _plain(c.file.getvalue())
    assert "Removed from favorites" in out
    assert cli._favorites == []
    assert load_favorites() == []


def test_ctrl_c_during_command_cancels_not_quits(cli, monkeypatch):
    """B13: Ctrl+C while a command runs returns to the prompt."""
    calls = []

    def interrupted(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise KeyboardInterrupt
        return []

    monkeypatch.setattr("radio_ps.ui.cli_ui.search_stations", interrupted)
    typed = iter(["s jazz", "s jazz", "q"])
    c = _capture(cli)
    monkeypatch.setattr(cli._console, "input", lambda *a, **k: next(typed))
    cli._cmd_loop()
    out = _plain(c.file.getvalue())
    assert len(calls) == 2
    assert "Cancelled" in out


def test_ctrl_c_at_empty_prompt_quits(cli, monkeypatch):
    def interrupt(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli._console, "input", interrupt)
    cli._cmd_loop()  # returns (shuts down) instead of looping forever


def test_click_registered_once_per_user_play(cli, monkeypatch):
    """Task 10: a play registers one click, even across reconnect events."""
    import radio_ps.ui.cli_ui as ui_mod

    clicks = []
    monkeypatch.setattr(ui_mod, "register_click", clicks.append)
    uuid = "11111111-2222-3333-4444-555555555555"
    cli._stations = [{"name": "A", "url": "http://a.example/stream", "stationuuid": uuid}]
    cli._dispatch("p 1")
    # The fake play() fires Playing once; a reconnect would fire it again.
    cli._on_playing("http://a.example/stream")
    cli._on_playing("http://a.example/stream")
    assert clicks == [uuid]

    cli._dispatch("p 1")  # a new user-initiated play registers again
    assert clicks == [uuid, uuid]


def test_click_registration_runs_in_background(cli, monkeypatch):
    import threading

    import radio_ps.ui.cli_ui as ui_mod

    seen_threads = []
    done = threading.Event()

    def fake_register(token):
        seen_threads.append(threading.current_thread())
        done.set()

    monkeypatch.setattr(ui_mod, "register_click", fake_register)
    uuid = "11111111-2222-3333-4444-555555555555"
    cli._stations = [{"name": "A", "url": "http://a.example/stream", "stationuuid": uuid}]
    cli._dispatch("p 1")
    assert done.wait(2)
    assert seen_threads[0] is not threading.main_thread()


def test_paging_lists_20_per_page_with_global_numbers(cli):
    """B11: 55 stations -> 3 pages, numbers stay global."""
    cli._stations = [
        {"name": f"Station {i:02d}", "url": f"http://x/{i}"} for i in range(1, 56)
    ]
    cli._category = "jazz"
    c = _capture(cli, width=120)
    cli._list_stations()
    out = _plain(c.file.getvalue())
    assert "Page 1/3" in out and "55 stations" in out and "jazz" in out
    assert "Station 01" in out and "Station 20" in out
    assert "Station 21" not in out

    c = _capture(cli, width=120)
    cli._dispatch("]")
    out = _plain(c.file.getvalue())
    assert "Page 2/3" in out
    assert "Station 21" in out and "Station 40" in out
    assert "Station 01" not in out

    c = _capture(cli, width=120)
    cli._dispatch("]")
    cli._dispatch("]")  # last page stays put
    out = _plain(c.file.getvalue())
    assert cli._page == 2
    assert "Page 3/3" in out and "Station 55" in out

    c = _capture(cli, width=120)
    cli._dispatch("[")
    assert cli._page == 1

    cli._dispatch("page 2")
    assert cli._page == 1
    c = _capture(cli, width=120)
    cli._list_stations()
    assert "Station 21" in _plain(c.file.getvalue())


def test_paging_global_number_plays_from_any_page(cli):
    cli._stations = [{"name": f"S{i}", "url": f"http://x/{i}"} for i in range(1, 56)]
    cli._page = 0
    cli._dispatch("p 55")
    assert cli._player.get_current_url() == "http://x/55"


def test_paging_resets_on_category_search_and_sort(cli, monkeypatch):
    cli._stations = [{"name": f"S{i:02d}", "url": f"http://x/{i}"} for i in range(1, 56)]
    cli._page = 2
    monkeypatch.setattr("radio_ps.ui.cli_ui.search_stations", lambda **kw: cli._stations)
    cli._dispatch("sort name")
    assert cli._page == 0
    cli._page = 2
    cli._dispatch("s anything")
    assert cli._page == 0
    cli._page = 2
    cli._load_category("favorites")
    assert cli._page == 0


def test_search_requests_up_to_100_results(cli, monkeypatch):
    seen = []

    def fake(**kw):
        seen.append(kw.get("limit"))
        return []

    monkeypatch.setattr("radio_ps.ui.cli_ui.search_stations", fake)
    cli._dispatch("s jazz")
    assert seen == [100]


def test_toolbar_text_shows_live_state_and_follows_title_changes(cli):
    """Task 15: bottom toolbar shows station, track title, elapsed, vol, REC, sleep."""
    import vlc

    assert cli._toolbar_text() == ""  # nothing playing
    cli._stations = [{"name": "Jazz FM", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    cli._player._media._meta[vlc.Meta.NowPlaying] = "Song One"
    text = cli._toolbar_text()
    assert "Jazz FM" in text and "Song One" in text
    assert "vol 70" in text

    cli._player._media._meta[vlc.Meta.NowPlaying] = "Song Two"
    text = cli._toolbar_text()
    assert "Song Two" in text and "Song One" not in text

    cli._recording = True
    assert "REC" in cli._toolbar_text()
    cli._recording = False

    class AliveThread:
        def is_alive(self):
            return True

    cli._sleep_thread = AliveThread()
    assert "sleep" in cli._toolbar_text()
    cli._sleep_thread = None

    cli._dispatch("stop")
    assert cli._toolbar_text() == ""


def test_toolbar_text_fits_width_with_cjk_title(cli):
    import vlc
    from rich.cells import cell_len

    cli._stations = [{"name": "日本のラジオ", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    cli._player._media._meta[vlc.Meta.NowPlaying] = "日本" * 60
    text = cli._toolbar_text(width=40)
    assert cell_len(text) <= 40
    assert "\n" not in text and "\x1b" not in text


def test_eq_and_mute_survive_restart(cli):
    """B12: EQ preset and mute are saved and restored on the next start."""
    from radio_ps.ui.cli_ui import RadioCLI

    cli._dispatch("eq rock")
    cli._dispatch("m")
    assert cli._player.equalizer.current_preset == "Rock"
    assert cli._player.is_muted() is True

    fresh = RadioCLI()
    fresh._init_player()
    assert fresh._player.equalizer.current_preset == "Rock"
    assert fresh._player.equalizer.enabled is True
    assert fresh._player.is_muted() is True


def test_custom_eq_and_unmute_restored(cli):
    from radio_ps.ui.cli_ui import RadioCLI

    cli._dispatch("eq custom 1 2 3 4 5 6 7 8 9 10")
    fresh = RadioCLI()
    fresh._init_player()
    assert fresh._player.equalizer.current_preset == "Custom"
    assert fresh._player.equalizer.get_bands() == [float(i) for i in range(1, 11)]


def test_buffer_setting_applies_to_next_play(cli):
    """Task 27: `buffer 10` gives :network-caching=10000 on the next media."""
    from radio_ps.utils.storage import load_session

    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    cli._dispatch("buffer 10")
    assert cli._player.get_buffer() == 10
    assert load_session().get("buffer") == 10
    cli._dispatch("p 1")
    assert ":network-caching=10000" in cli._player._media.options
    # Saved value is restored by a fresh player.
    from radio_ps.core.player import RadioPlayer

    fresh = RadioPlayer()
    assert fresh.get_buffer() == 3  # default
    fresh.shutdown()


def test_buffer_validation(cli):
    c = _capture(cli)
    for cmd in ("buffer 0", "buffer 31", "buffer abc", "buffer"):
        cli._dispatch(cmd)
    out = _plain(c.file.getvalue())
    assert out.count("Usage: buffer <1-30>") + out.count("between 1 and 30") >= 4
    assert cli._player.get_buffer() == 3


def test_buffer_restored_from_session(cli):
    from radio_ps.utils.storage import save_session
    from radio_ps.ui.cli_ui import RadioCLI

    save_session(70, None, buffer=12)
    fresh = RadioCLI()
    fresh._init_player()
    assert fresh._player.get_buffer() == 12


def test_startup_hints_include_cat_volume_and_stop(cli):
    c = _capture(cli, width=120)
    cli._show_welcome()
    out = _plain(c.file.getvalue())
    assert "cat hindi" in out
    assert " v" in out and "stop" in out


def test_did_you_mean_for_typos(cli):
    c = _capture(cli)
    cli._dispatch("serach jazz")
    out = _plain(c.file.getvalue())
    assert "Unknown command: serach" in out
    assert "s" in out and "Did you mean" in out

    c = _capture(cli)
    cli._dispatch("stpo")
    out = _plain(c.file.getvalue())
    assert "stop" in out and "Did you mean" in out

    c = _capture(cli)
    cli._dispatch("zzzzzz")
    out = _plain(c.file.getvalue())
    assert "Unknown command: zzzzzz" in out and "Did you mean" not in out


def test_parse_search_extracts_known_filters():
    from radio_ps.ui.cli_ui import parse_search

    assert parse_search(["jazz", "country:IN", "lang:hindi", "tag:news"]) == {
        "name": "jazz",
        "countrycode": "IN",
        "language": "hindi",
        "tag": "news",
    }
    assert parse_search(["Radio", "1:", "Hits"]) == {"name": "Radio 1: Hits"}
    assert parse_search(["foo:bar", "jazz"]) == {"name": "foo:bar jazz"}
    assert parse_search([]) == {"name": ""}


def test_search_with_filters_uses_search_stations(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    seen = {}

    def fake(**kwargs):
        seen.update(kwargs)
        return [{"name": "Hit", "url": "http://h.example/stream"}]

    monkeypatch.setattr(ui_mod, "search_stations", fake)
    c = _capture(cli)
    cli._dispatch("s jazz country:IN lang:hindi tag:news")
    assert seen == {
        "name": "jazz",
        "countrycode": "IN",
        "language": "hindi",
        "tag": "news",
        "limit": 100,
    }
    assert "Hit" in _plain(c.file.getvalue())


def test_record_track_dedupes_consecutive_titles(cli):
    from radio_ps.utils.storage import load_history

    cli._record_track("Jazz FM", "")
    cli._record_track("Jazz FM", "Song A")  # first record persists
    cli._record_track("Jazz FM", "Song A")
    cli._record_track("Jazz FM", "Song B")
    titles = [h["title"] for h in load_history()]
    assert titles == ["Song A", "Song B"]
    assert all(h["station"] == "Jazz FM" and h["time"] for h in load_history())


def test_history_command_shows_recent_entries(cli):
    cli._record_track("Jazz FM", "Song A")
    cli._record_track("Jazz FM", "Song B")
    c = _capture(cli)
    cli._dispatch("history")
    out = _plain(c.file.getvalue())
    assert "Song A" in out and "Song B" in out
    c = _capture(cli)
    cli._dispatch("history 1")
    out = _plain(c.file.getvalue())
    assert "Song B" in out and "Song A" not in out
    cli._history = []
    c = _capture(cli)
    cli._dispatch("history")
    assert "No track history" in _plain(c.file.getvalue())


def test_like_saves_current_track(cli, monkeypatch):
    import vlc

    from radio_ps.utils.storage import load_history

    cli._stations = [{"name": "Jazz FM", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    cli._player._media._meta[vlc.Meta.NowPlaying] = "Like Me Song"
    c = _capture(cli)
    cli._dispatch("like")
    assert "Saved" in _plain(c.file.getvalue())
    assert load_history()[-1]["title"] == "Like Me Song"
    assert load_history()[-1]["station"] == "Jazz FM"


def test_copy_title_to_clipboard(cli, monkeypatch):
    import vlc

    import radio_ps.ui.cli_ui as ui_mod

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))

        class R:
            returncode = 0

        return R()

    monkeypatch.setattr(ui_mod.subprocess, "run", fake_run)
    monkeypatch.setattr(ui_mod.sys, "platform", "win32")

    cli._stations = [{"name": "Jazz FM", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    cli._player._media._meta[vlc.Meta.NowPlaying] = " ಹಾಡು ? "
    c = _capture(cli)
    cli._dispatch("copy")
    assert calls, "clip.exe was not invoked"
    cmd, kwargs = calls[0]
    assert cmd[0].lower().endswith("clip.exe")
    payload = kwargs["input"]
    assert isinstance(payload, bytes)
    assert payload.decode("utf-16") == "ಹಾಡು ?"  # Indic text survives
    assert "Copied" in _plain(c.file.getvalue())


def test_copy_without_title_is_reported(cli):
    cli._stations = [{"name": "Jazz FM", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    c = _capture(cli)
    cli._dispatch("copy")
    assert "No track title" in _plain(c.file.getvalue())


def test_copy_off_windows_is_a_noop(monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    monkeypatch.setattr(ui_mod.sys, "platform", "linux")
    assert ui_mod._copy_to_clipboard("hello") is False


def test_add_station_to_current_list(cli):
    c = _capture(cli)
    cli._dispatch("add http://mine.example/stream My Station")
    assert any(s["url"] == "http://mine.example/stream" for s in cli._stations)
    assert cli._stations[-1]["name"] == "My Station"
    assert "Added" in _plain(c.file.getvalue())


def test_add_rejects_unsafe_url_and_bad_usage(cli):
    c = _capture(cli)
    cli._dispatch("add javascript:alert(1)")
    assert "Unsafe" in _plain(c.file.getvalue()) or "unsafe" in _plain(c.file.getvalue())
    c = _capture(cli)
    cli._dispatch("add")
    assert "Usage: add" in _plain(c.file.getvalue())


def test_export_and_import_m3u_round_trip(cli, data_dir, tmp_path):
    from radio_ps.utils.m3u import parse_m3u

    cli._stations = [
        {"name": "Jazz FM", "url": "https://jazz.example/stream"},
        {"name": "City", "url": "http://city.example/live"},
    ]
    c = _capture(cli)
    cli._dispatch("export")
    out_path = data_dir / "stations.m3u"
    assert out_path.exists()
    parsed = parse_m3u(out_path.read_text(encoding="utf-8"))
    assert [s["url"] for s in parsed] == [
        "https://jazz.example/stream",
        "http://city.example/live",
    ]
    assert "stations.m3u" in _plain(c.file.getvalue())

    # Export with an explicit name (written into the data dir).
    cli._dispatch("export my_list")
    assert (data_dir / "my_list.m3u").exists()

    other = tmp_path / "other.m3u"
    other.write_text(
        "#EXTM3U\n#EXTINF:-1,New FM\nhttps://new.example/s\n#EXTINF:-1,Dup\n"
        "https://jazz.example/stream\n",
        encoding="utf-8",
    )
    cli._stations = []
    c = _capture(cli)
    cli._dispatch(f"import {other}")
    assert [s["url"] for s in cli._stations] == [
        "https://new.example/s",
        "https://jazz.example/stream",
    ]
    assert "Imported" in _plain(c.file.getvalue())


def test_import_from_https_url_with_size_limit(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    payload = b"#EXTM3U\n#EXTINF:-1,Web FM\nhttps://web.example/s\n"

    class Resp:
        status_code = 200

        def __init__(self, body):
            self._body = body

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size=8192):
            yield self._body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    monkeypatch.setattr(ui_mod.requests, "get", lambda *a, **k: Resp(payload))
    cli._stations = []
    c = _capture(cli)
    cli._dispatch("import https://lists.example/list.m3u")
    assert [s["url"] for s in cli._stations] == ["https://web.example/s"]

    monkeypatch.setattr(ui_mod.requests, "get", lambda *a, **k: Resp(b"x" * (512 * 1024 + 1)))
    c = _capture(cli)
    cli._dispatch("import https://lists.example/big.m3u")
    assert "too large" in _plain(c.file.getvalue()).lower()


def test_player_set_fade_scales_audible_volume_only(cli):
    player = cli._player
    player.set_volume(80)
    player.set_fade(0.5)
    assert player.get_volume() == 80  # saved volume unchanged
    assert player._player.volume == 40
    player.set_fade(1.0)
    assert player._player.volume == 80


def test_sleep_off_cancels(cli):
    def wait_like_real(cancel, seconds):
        return cancel.wait(seconds)

    cli._wait_cancel = wait_like_real  # blocks until cancelled like the real one
    cli._cmd_sleep(["5"])
    assert cli._sleep_thread is not None and cli._sleep_thread.is_alive()
    c = _capture(cli)
    cli._cmd_sleep(["off"])
    assert cli._sleep_thread is None or not cli._sleep_thread.is_alive()
    assert "cancel" in _plain(c.file.getvalue()).lower()
    assert cli._sleep_target is None


def test_sleep_with_no_args_shows_time_left(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    now = [1000.0]
    monkeypatch.setattr(ui_mod.time, "monotonic", lambda: now[0])

    def wait_like_real(cancel, seconds):
        return cancel.wait(seconds)

    cli._wait_cancel = wait_like_real
    cli._cmd_sleep(["10"])
    assert cli._sleep_target == pytest.approx(1600.0)
    c = _capture(cli)
    cli._cmd_sleep([])
    out = _plain(c.file.getvalue())
    assert "Sleep in 10m 00s" in out


def test_sleep_clock_time_sets_target(cli, monkeypatch):
    import time as _t

    import radio_ps.ui.cli_ui as ui_mod

    # Fake clock: "now" is 22:00, the timer should fire in 90 minutes.
    fake_now = _t.mktime((2026, 1, 2, 22, 0, 0, 0, 0, -1))
    monkeypatch.setattr(ui_mod.time, "time", lambda: fake_now)
    monkeypatch.setattr(ui_mod.time, "localtime", lambda *a: _fake_tm(22, 0))
    monkeypatch.setattr(ui_mod.time, "monotonic", lambda: 1000.0)

    def wait_like_real(cancel, seconds):
        return cancel.wait(seconds)

    cli._wait_cancel = wait_like_real
    c = _capture(cli)
    cli._cmd_sleep(["23:30"])
    assert "23:30" in _plain(c.file.getvalue())
    assert cli._sleep_target is not None
    assert cli._sleep_target - 1000.0 == pytest.approx(90 * 60, abs=2)


def _fake_tm(hour, minute):
    import time as _t

    return _t.struct_time((2026, 1, 2, hour, minute, 0, 4, 2, -1))


def test_sleep_timer_survives_next_and_prev(cli, monkeypatch):
    def wait_like_real(cancel, seconds):
        return cancel.wait(seconds)

    cli._wait_cancel = wait_like_real
    cli._stations = [
        {"name": "A", "url": "http://a.example/stream"},
        {"name": "B", "url": "http://b.example/stream"},
    ]
    cli._dispatch("p 1")
    cli._cmd_sleep(["5"])
    thread = cli._sleep_thread
    assert thread is not None and thread.is_alive()
    cli._dispatch("n")
    cli._dispatch("b")
    assert cli._sleep_thread is thread and cli._sleep_thread.is_alive()
    assert cli._sleep_target is not None
    cli._sleep_cancel.set()
    thread.join(2)


def test_sleep_timer_fades_and_restores_volume(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    cli._player.set_volume(80)
    now = [100.0]
    monkeypatch.setattr(ui_mod.time, "monotonic", lambda: now[0])
    volumes = []
    orig_set_volume = cli._player._player.audio_set_volume

    def spy(vol):
        volumes.append(vol)
        orig_set_volume(vol)

    cli._player._player.audio_set_volume = spy
    monkeypatch.setattr(ui_mod.time, "sleep", lambda s: None)

    def fast_wait(cancel, seconds):
        now[0] += seconds
        return False

    cli._wait_cancel = fast_wait
    cli._cmd_sleep(["1"])  # 60 s: the last 10 s fade
    cli._sleep_thread.join(2)
    assert not cli._sleep_thread.is_alive()
    assert any(0 < v < 80 for v in volumes)  # fade wrote intermediate volumes
    assert cli._player._player.volume == 80  # restored after stop
    assert cli._player.get_volume() == 80
    assert cli._player.get_current_url() is None


def test_block_hides_station_after_reload(cli):
    from radio_ps.ui.cli_ui import RadioCLI

    cli._stations = [
        {"name": "Good FM", "url": "http://good.example/s", "stationuuid": "u-good"},
        {"name": "Bad FM", "url": "http://bad.example/s", "stationuuid": "u-bad"},
    ]
    c = _capture(cli)
    cli._dispatch("block 2")
    assert "Blocked" in _plain(c.file.getvalue())
    assert [s["name"] for s in cli._stations] == ["Good FM"]

    fresh = RadioCLI()
    fresh._init_player()
    fresh._load_data()
    fresh._stations = [
        {"name": "Good FM", "url": "http://good.example/s", "stationuuid": "u-good"},
        {"name": "Bad FM", "url": "http://bad.example/s", "stationuuid": "u-bad"},
    ]
    fresh._stations = fresh._filter_blocked()
    assert [s["name"] for s in fresh._stations] == ["Good FM"]

    c = _capture(fresh)
    fresh._dispatch("blocked")
    out = _plain(c.file.getvalue())
    assert "Bad FM" in out or "u-bad" in out

    c = _capture(fresh)
    fresh._dispatch("unblock 1")
    assert "Unblocked" in _plain(c.file.getvalue())
    assert fresh._blocked == []


def test_blocked_station_filtered_from_search_and_lucky(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    cli._blocked = ["u-bad"]
    monkeypatch.setattr(
        ui_mod,
        "search_stations",
        lambda **kw: [
            {"name": "Bad FM", "url": "http://bad.example/s", "stationuuid": "u-bad"},
            {"name": "Good FM", "url": "http://good.example/s", "stationuuid": "u-good"},
        ],
    )
    _capture(cli)
    cli._dispatch("s anything")
    assert [s["name"] for s in cli._stations] == ["Good FM"]

    cli._stations = []
    _capture(cli)
    cli._dispatch("lucky jazz")
    assert cli._player.get_current_url() == "http://good.example/s"
    assert cli._category == "lucky"


def test_lucky_retries_up_to_three_times(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    results = [
        [{"name": "Dead 1", "url": "http://d1.example/s"}],
        [{"name": "Dead 2", "url": "http://d2.example/s"}],
        [{"name": "Alive 3", "url": "http://a3.example/s"}],
    ]
    calls = []

    def fake_search(**kw):
        calls.append(kw)
        return results.pop(0) if results else []

    monkeypatch.setattr(ui_mod, "search_stations", fake_search)
    real_play = cli._player.play

    def play(url):
        if url in ("http://d1.example/s", "http://d2.example/s"):
            return False
        return real_play(url)

    cli._player.play = play
    _capture(cli)
    cli._dispatch("lucky")
    assert len(calls) == 3
    assert calls[0].get("order") == "random"
    assert cli._player.get_current_url() == "http://a3.example/s"


def test_lucky_gives_up_after_three_failures(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    calls = []

    def fake_search(**kw):
        calls.append(kw)
        return [{"name": "Dead", "url": f"http://d{len(calls)}.example/s"}]

    monkeypatch.setattr(ui_mod, "search_stations", fake_search)
    cli._player.play = lambda url: False
    c = _capture(cli)
    cli._dispatch("lucky")
    assert len(calls) == 3
    assert "Could not" in _plain(c.file.getvalue()) or "failed" in _plain(c.file.getvalue()).lower()


def test_record_for_minutes_stops_recording_after_wait(cli, monkeypatch):
    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    stopped = []

    def fake_stop():
        stopped.append(cli._recording_path)
        return cli._recording_path

    import threading

    cli._player.stop_recording = fake_stop
    release = threading.Event()
    entered = threading.Event()

    def fake_wait(_seconds):
        entered.set()
        release.wait(2)
        return True

    cli._wait_rec = fake_wait
    c = _capture(cli)
    cli._dispatch("record show for 1")
    assert entered.wait(2)
    assert cli._recording is True
    timer = cli._recording_timer
    assert timer is not None
    release.set()
    timer.join(2)
    assert not timer.is_alive()
    assert stopped, "stop_recording was not called"
    assert cli._recording is False
    assert cli._recording_path is None
    # Playback keeps running after the timed recording ends.
    assert cli._player.get_current_url() == "http://a.example/stream"
    assert "Recording" in _plain(c.file.getvalue())


def test_record_name_without_for_still_works(cli):
    captured = {}

    def fake_record(url, path):
        captured["path"] = path
        return True

    cli._player.record = fake_record
    cli._player._current_url = "http://example.com/s"
    cli._cmd_record(["myshow"])
    assert captured["path"].endswith("myshow.mp3")
    assert cli._recording_timer is None


def test_record_for_requires_positive_minutes(cli):
    cli._player._current_url = "http://example.com/s"
    cli._player.record = lambda u, p: True
    c = _capture(cli)
    cli._cmd_record(["show", "for", "0"])
    assert "Usage: record" in _plain(c.file.getvalue())
    assert cli._recording is False


def test_play_once_flag_duration_without_play_is_an_error(monkeypatch, capsys):
    import sys

    from radio_ps.main import main

    monkeypatch.setattr(sys, "argv", ["radio", "--duration", "5"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert "--duration" in capsys.readouterr().err


def test_play_once_runs_and_exits(cli, monkeypatch):
    """`radio --play "<search>" --duration N` plays the first match then exits."""
    import radio_ps.ui.cli_ui as ui_mod

    monkeypatch.setattr(
        ui_mod,
        "search_stations",
        lambda **kw: [{"name": "Hit", "url": "http://hit.example/stream"}],
    )
    waits = []
    seen = {}

    def fake_wait(seconds):
        waits.append(seconds)
        seen["url"] = cli._player.get_current_url()
        seen["playing"] = cli._player.is_playing()
        return True

    monkeypatch.setattr(cli, "_play_once_wait", fake_wait)
    _capture(cli)
    cli.run_play_once("hit", duration=5)
    assert waits == [300]
    assert seen == {"url": "http://hit.example/stream", "playing": True}
    assert cli._player.get_current_url() is None  # stopped on exit


def test_play_once_without_duration_waits_until_interrupted(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    monkeypatch.setattr(
        ui_mod, "search_stations", lambda **kw: [{"name": "Hit", "url": "http://hit.example/s"}]
    )

    def interrupt(seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_play_once_wait", interrupt)
    _capture(cli)
    cli.run_play_once("hit", duration=None)  # KeyboardInterrupt ends it cleanly
    assert cli._player.get_current_url() is None


def test_keep_awake_follows_playback_state(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    calls = []
    monkeypatch.setattr(ui_mod, "keep_awake", lambda on: calls.append(on))
    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    cli._dispatch("p 1")
    assert calls[-1] is True  # playing confirmed
    cli._dispatch("pause")
    assert calls[-1] is False  # paused
    cli._dispatch("pause")
    assert calls[-1] is True  # resumed
    cli._dispatch("stop")
    assert calls[-1] is False


def test_fav_refresh_updates_url_and_marks_missing(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod
    from radio_ps.utils.storage import load_favorites, save_favorites

    favs = [
        {"name": "One", "url": "http://old.example/stream", "stationuuid": "u1"},
        {"name": "Gone", "url": "http://gone.example/stream", "stationuuid": "u2"},
    ]
    save_favorites(favs)
    cli._favorites = load_favorites()
    monkeypatch.setattr(
        ui_mod,
        "stations_by_uuid",
        lambda uuids: [
            {
                "stationuuid": "u1",
                "name": "One",
                "url": "https://new.example/stream",
            }
        ],
    )
    c = _capture(cli)
    cli._dispatch("fav refresh")
    by_uuid = {f["stationuuid"]: f for f in cli._favorites}
    assert by_uuid["u1"]["url"] == "https://new.example/stream"
    assert by_uuid["u1"].get("gone") in (None, False)
    assert by_uuid["u2"].get("gone") is True  # kept and marked, never deleted
    assert "Gone" in _plain(c.file.getvalue()) or "gone" in _plain(c.file.getvalue()).lower()
    assert len(load_favorites()) == 2


def test_fav_move_reorders_and_undo_restores(cli):
    from radio_ps.utils.storage import load_favorites, save_favorites

    save_favorites(
        [
            {"name": "A", "url": "http://a.example/s"},
            {"name": "B", "url": "http://b.example/s"},
            {"name": "C", "url": "http://c.example/s"},
        ]
    )
    cli._favorites = load_favorites()
    cli._dispatch("fav move 3 1")
    assert [f["name"] for f in cli._favorites] == ["C", "A", "B"]
    assert [f["name"] for f in load_favorites()] == ["C", "A", "B"]
    cli._dispatch("fav move 1 2")
    assert [f["name"] for f in cli._favorites] == ["A", "C", "B"]

    # Undo restores the previous order and position of the last moved item.
    cli._dispatch("undo")
    assert [f["name"] for f in cli._favorites] == ["C", "A", "B"]
    assert [f["name"] for f in load_favorites()] == ["C", "A", "B"]


def test_undo_restores_removed_favorite_at_its_position(cli):
    from radio_ps.utils.storage import save_favorites

    save_favorites(
        [
            {"name": "A", "url": "http://a.example/s"},
            {"name": "B", "url": "http://b.example/s"},
            {"name": "C", "url": "http://c.example/s"},
        ]
    )
    cli._favorites = [
        {"name": "A", "url": "http://a.example/s"},
        {"name": "B", "url": "http://b.example/s"},
        {"name": "C", "url": "http://c.example/s"},
    ]
    cli._stations = list(cli._favorites)
    _capture(cli)
    cli._dispatch("f 2")  # removes B (position 2)
    assert [f["name"] for f in cli._favorites] == ["A", "C"]
    c = _capture(cli)
    cli._dispatch("undo")
    assert [f["name"] for f in cli._favorites] == ["A", "B", "C"]
    assert "Restored" in _plain(c.file.getvalue())


def test_undo_with_nothing_to_undo(cli):
    c = _capture(cli)
    cli._dispatch("undo")
    assert "Nothing to undo" in _plain(c.file.getvalue())


def test_volume_per_station_save_and_apply(cli):
    """Task 31: `v save` stores volume with the favorite; it applies on play."""
    from radio_ps.utils.storage import load_favorites, save_favorites

    cli._stations = [
        {"name": "Quiet FM", "url": "http://q.example/s"},
        {"name": "Loud FM", "url": "http://l.example/s"},
    ]
    save_favorites([{"name": "Quiet FM", "url": "http://q.example/s"}])
    cli._favorites = load_favorites()
    cli._player.set_volume(70)
    cli._dispatch("p 1")
    cli._dispatch("v 30")
    c = _capture(cli)
    cli._dispatch("v save")
    assert "Saved" in _plain(c.file.getvalue())
    fav = next(f for f in load_favorites() if f["url"] == "http://q.example/s")
    assert fav["volume"] == 30

    # Play the station: its saved volume applies, the global volume is not changed.
    cli._player.set_volume(70)
    cli._dispatch("p 1")
    assert cli._player._player.volume == 30
    assert cli._player.get_volume() == 70

    # Next station without a saved volume uses the global volume.
    cli._dispatch("p 2")
    assert cli._player._player.volume == 70


def test_volume_per_station_clear(cli):
    from radio_ps.utils.storage import load_favorites, save_favorites

    save_favorites(
        [{"name": "Quiet FM", "url": "http://q.example/s", "volume": 30}]
    )
    cli._favorites = load_favorites()
    cli._stations = [{"name": "Quiet FM", "url": "http://q.example/s"}]
    cli._dispatch("p 1")
    c = _capture(cli)
    cli._dispatch("v clear")
    assert "Removed" in _plain(c.file.getvalue())
    assert "volume" not in load_favorites()[0]
    cli._player.set_volume(70)
    cli._dispatch("p 1")
    assert cli._player._player.volume == 70


def test_volume_save_requires_favorite(cli):
    cli._stations = [{"name": "NotFav", "url": "http://nf.example/s"}]
    cli._dispatch("p 1")
    c = _capture(cli)
    cli._dispatch("v save")
    assert "favorite" in _plain(c.file.getvalue()).lower()
    c = _capture(cli)
    cli._dispatch("v clear")
    assert "favorite" in _plain(c.file.getvalue()).lower()


def test_devices_lists_output_devices(cli):
    c = _capture(cli)
    cli._dispatch("devices")
    out = _plain(c.file.getvalue())
    assert "Speakers (Realtek)" in out and "Headphones (USB)" in out


def test_device_selection_applied_after_play_and_saved(cli):
    from radio_ps.utils.storage import load_session

    cli._stations = [{"name": "A", "url": "http://a.example/stream"}]
    c = _capture(cli)
    cli._dispatch("device 2")
    assert "Headphones" in _plain(c.file.getvalue())
    cli._dispatch("p 1")
    assert cli._player._player.current_device == "headphones_id"
    assert cli._player.get_output_device() == "headphones_id"
    assert load_session().get("device") == "headphones_id"


def test_saved_device_restored_on_start(cli):
    from radio_ps.ui.cli_ui import RadioCLI
    from radio_ps.utils.storage import save_session

    save_session(70, None, device="speakers_id")
    fresh = RadioCLI()
    fresh._init_player()
    assert fresh._player.get_output_device() == "speakers_id"
    fresh._stations = [{"name": "A", "url": "http://a.example/stream"}]
    fresh._play_station(0)
    assert fresh._player._player.current_device == "speakers_id"


def test_missing_saved_device_falls_back_to_default(cli):
    from radio_ps.ui.cli_ui import RadioCLI
    from radio_ps.utils.storage import save_session

    save_session(70, None, device="gone_device_id")
    fresh = RadioCLI()
    fresh._init_player()  # must not raise
    assert fresh._player.get_output_device() is None
    fresh._stations = [{"name": "A", "url": "http://a.example/stream"}]
    fresh._play_station(0)  # still plays on the default device
    assert fresh._player.get_current_url() == "http://a.example/stream"


def test_device_command_validation(cli):
    c = _capture(cli)
    cli._dispatch("device 99")
    cli._dispatch("device abc")
    cli._dispatch("device")
    out = _plain(c.file.getvalue())
    assert out.count("Usage: device") + out.count("Invalid device") >= 2


def test_sleep_restart_reports_restarted(cli, monkeypatch):
    import radio_ps.ui.cli_ui as ui_mod

    class IdleThread:
        def __init__(self, target=None, daemon=None):
            self.target = target

        def start(self):
            pass

        def is_alive(self):
            return True

    monkeypatch.setattr(ui_mod.threading, "Thread", IdleThread)
    c = _capture(cli)
    cli._cmd_sleep(["2"])
    cli._cmd_sleep(["5"])
    out = _plain(c.file.getvalue())
    assert "Sleep timer set: 2 min" in out
    assert "Sleep timer restarted: 5 min" in out
    assert "cancelled" not in out


def test_volume_and_eq_custom_validate_ranges(cli):
    cli._player.set_volume(40)
    c = _capture(cli)
    cli._dispatch("v 101")
    out = _plain(c.file.getvalue())
    assert "Volume must be between 0 and 100" in out
    assert cli._player.get_volume() == 40

    c = _capture(cli)
    cli._dispatch("eq custom 1 2")
    out = _plain(c.file.getvalue())
    assert "Need exactly 10 band values (got 2)" in out

    c = _capture(cli)
    cli._dispatch("eq custom " + " ".join(["30"] * 10))
    out = _plain(c.file.getvalue())
    assert "between -20 and +20" in out
    assert cli._player.equalizer.enabled is False


def test_narrow_panels_fit_without_overflow(cli):
    import re

    cli._stations = [
        {
            "name": "Station 1 Example Radio Network",
            "url": "http://x/1",
            "country": "United States of America",
            "bitrate": 128,
        }
    ]
    cli._current = 0
    cli._last_url = "http://x/1"
    cli._current_index = lambda: 0
    width = 44
    for render in (
        cli._show_welcome,
        cli._list_stations,
        cli._show_help,
        cli._show_eq,
        cli._show_now_playing,
        cli._show_eq_presets,
    ):
        c = _capture(cli, width=width)
        render()
        out = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", c.file.getvalue())
        assert all(len(line) <= width for line in out.splitlines()), out


def test_station_table_caps_width_on_wide_console(cli):
    # Regression: uncapped Station column stretched the table to fill wide terminals.
    import re

    ansi = re.compile(r"\x1b\[[0-9;]*m")
    c = _capture(cli, width=160)
    cli._stations = [
        {"name": f"Station {i}", "url": f"http://x/{i}", "country": "India", "bitrate": 128}
        for i in range(10)
    ]
    cli._list_stations()
    out = ansi.sub("", c.file.getvalue())
    assert max(len(line) for line in out.splitlines()) == 84
