"""Terminal/UI-facing tests: art renderers, art-mode env detection, sixel, CLI clearing.

These touch process environment variables and (mocked) platform shell calls, so they
live apart from the pure unit tests in ``test_unit.py``. Still no network and no real
VLC: logos are fetched through a monkeypatched ``fetch_logo`` and the fake ``vlc``
module from ``conftest.py`` is used where needed.
"""


# ── Artwork renderer (sextant) ────────────────────────────────────────────────


def test_sextant_table_covers_all_64_masks():
    from radio_ps.ui.art import _SEX_CHAR

    assert len(_SEX_CHAR) == 64
    assert len(set(_SEX_CHAR.values())) == 64  # bijective
    assert _SEX_CHAR[0b000000] == " "
    assert _SEX_CHAR[0b111111] == "\u2588"  # FULL BLOCK
    assert _SEX_CHAR[0b010101] == "\u258c"  # LEFT HALF
    assert _SEX_CHAR[0b101010] == "\u2590"  # RIGHT HALF
    for ch in _SEX_CHAR.values():
        assert len(ch) == 1


def test_sextant_bits_match_mask_layout():
    # bit i = sub-position i+1, numbered UL,UR,ML,MR,LL,LR (row-major 2 wide)
    from radio_ps.ui.art import _SEX_BITS

    assert _SEX_BITS[0b000001] == [True, False, False, False, False, False]  # UL
    assert _SEX_BITS[0b000010] == [False, True, False, False, False, False]  # UR
    assert _SEX_BITS[0b001100] == [False, False, True, True, False, False]  # mid row
    assert _SEX_BITS[0b110000] == [False, False, False, False, True, True]  # bottom row


def _solid_canvas(rgb, size=(48, 48)):
    from PIL import Image

    return Image.new("RGB", size, rgb)


def test_render_sextant_solid_color_uses_full_block():
    from radio_ps.ui.art import _render_sextant

    art = _render_sextant(_solid_canvas((200, 50, 50)))
    lines = art.plain.splitlines()
    assert len(lines) == 16  # 48px tall -> 16 sextant rows
    assert set(lines[0]) == {"\u2588"}  # solid -> full blocks everywhere


def test_render_half_fallback_shape():
    from radio_ps.ui.art import _render_half

    art = _render_half(_solid_canvas((10, 200, 10)))
    assert set(art.plain.splitlines()[0]) == {"\u2580"}  # half-block upper


def test_monogram_deterministic_and_contains_initials():
    from radio_ps.ui.art import _monogram

    a = _monogram("Alpha Beta FM")
    b = _monogram("Alpha Beta FM")
    assert a.plain == b.plain
    assert "A" in a.plain and "B" in a.plain


def test_badge_color_stable_across_processes():
    # Regression: badge colors must not use salted str hash(), which changes
    # every process. CRC-32 of the name bytes is stable across restarts.
    import zlib

    from radio_ps.ui.art import _PALETTE, _badge_color

    assert _badge_color("") == _PALETTE[zlib.crc32(b"") % len(_PALETTE)]
    for name in ("Alpha Beta FM", "Radio City", "Жанна FM"):
        expected = _PALETTE[zlib.crc32(name.encode("utf-8")) % len(_PALETTE)]
        assert _badge_color(name) == expected


def test_prep_image_outputs_exact_grid():
    from PIL import Image
    from radio_ps.ui.art import _prep_image, _PX_W, _PX_H

    img = Image.new("RGB", (37, 11), (120, 40, 200))
    canvas = _prep_image(img)
    assert canvas.size == (_PX_W, _PX_H) == (48, 48)


def test_art_mode_env_override_switches_renderer(monkeypatch):
    import io as _io

    from PIL import Image
    from radio_ps.ui import art

    buf = _io.BytesIO()
    Image.new("RGB", (50, 50), (9, 99, 200)).save(buf, "PNG")
    monkeypatch.setattr(art, "fetch_logo", lambda u: buf.getvalue())
    monkeypatch.setenv("RADIO_PS_ART", "half")
    half = art.render_logo("u", "X").plain.splitlines()
    assert len(half) == 16 and set(half[0]) == {"\u2580"}
    monkeypatch.setenv("RADIO_PS_ART", "sextant")
    sex = art.render_logo("u", "X").plain.splitlines()
    assert len(sex) == 16 and len(sex[0]) == 24


def test_render_logo_falls_back_to_monogram_on_bad_image(monkeypatch):
    from radio_ps.ui import art

    monkeypatch.setattr(art, "fetch_logo", lambda u: b"not-an-image")
    out = art.render_logo("u", "Alpha Beta")
    assert "A" in out.plain and "B" in out.plain


# ── Sixel encoder ─────────────────────────────────────────────────────────────


def test_sixel_encode_structure():
    from PIL import Image

    from radio_ps.ui.sixel import encode

    img = Image.new("RGB", (12, 12), (255, 0, 0))
    out = encode(img)
    assert out.startswith("\x1bPq") and out.endswith("\x1b\\")
    assert '"1;1;12;12' in out  # raster attrs carry size
    assert "#0;2;100;0;0" in out  # red defined on 0-100 scale


def test_sixel_height_not_multiple_of_six():
    from PIL import Image

    from radio_ps.ui.sixel import encode

    out = encode(Image.new("RGB", (6, 7), (0, 255, 0)))
    body = out[len("\x1bPq") : out.index("\x1b\\")]
    assert body.count("-") == 1


def test_sixel_multicolor_returns_to_left_between_layers():
    from PIL import Image

    from radio_ps.ui.sixel import encode

    img = Image.new("RGB", (6, 6), (255, 0, 0))
    img.putpixel((0, 0), (0, 255, 0))
    out = encode(img)
    first_band = out[len("\x1bPq") : out.index("\x1b\\")].split("-")[0]
    assert "$" in first_band
    assert "?" in first_band
    assert " " not in first_band


def test_art_mode_env_parsing(monkeypatch):
    from radio_ps.ui.art import art_mode

    monkeypatch.setenv("RADIO_PS_ART", "sixel")
    assert art_mode() == "sixel"
    monkeypatch.setenv("RADIO_PS_ART", "half")
    assert art_mode() == "half"
    monkeypatch.setenv("RADIO_PS_ART", "junk")
    monkeypatch.delenv("WT_SESSION", raising=False)
    assert art_mode() == "half"
    monkeypatch.setenv("WT_SESSION", "x")
    assert art_mode() == "sextant"
    monkeypatch.delenv("RADIO_PS_ART")
    monkeypatch.delenv("WT_SESSION", raising=False)
    assert art_mode() == "half"
    monkeypatch.setenv("WT_SESSION", "x")
    assert art_mode() == "sextant"


def test_art_mode_detects_windows_terminal_profile(monkeypatch):
    # Some Windows Terminal setups expose WT_PROFILE_ID instead of WT_SESSION.
    from radio_ps.ui.art import art_mode

    monkeypatch.delenv("RADIO_PS_ART", raising=False)
    monkeypatch.delenv("WT_SESSION", raising=False)
    monkeypatch.delenv("WT_PROFILE_ID", raising=False)
    assert art_mode() == "half"
    monkeypatch.setenv("WT_PROFILE_ID", "{2c4de342-38b7-51cf-b940-2309a097f518}")
    assert art_mode() == "sextant"


def test_render_sixel_returns_sequence(monkeypatch):
    import io as _io

    from PIL import Image
    from radio_ps.ui import art

    buf = _io.BytesIO()
    Image.new("RGB", (40, 40), (10, 10, 240)).save(buf, "PNG")
    monkeypatch.setattr(art, "fetch_logo", lambda u: buf.getvalue())
    out = art.render_sixel("u")
    assert out is not None and out.startswith("\x1bPq")


def test_render_sixel_none_without_logo(monkeypatch):
    from radio_ps.ui import art

    monkeypatch.setattr(art, "fetch_logo", lambda u: None)
    assert art.render_sixel("u") is None


def test_fetch_logo_joins_chunks_and_rejects_oversized(monkeypatch, tmp_path):
    from radio_ps.ui import art

    monkeypatch.setattr(art, "_LOGO_DIR", str(tmp_path))
    png = b"\x89PNG" + b"x" * 20000

    class FakeResponse:
        def __init__(self, status=200, ctype="image/png", chunks=(b"",), body=None):
            self.status_code = status
            self.headers = {"Content-Type": ctype}
            self._chunks = chunks
            self.body = body
            self.closed = False

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.closed = True

        def iter_content(self, chunk_size):
            for chunk in self._chunks:
                yield chunk

    chunks = [png[i : i + 1024] for i in range(0, len(png), 1024)]
    resp = FakeResponse(chunks=chunks)
    monkeypatch.setattr(art.requests, "get", lambda *a, **k: resp)
    assert art.fetch_logo("http://logo.example/a.png") == png
    assert resp.closed

    resp = FakeResponse(status=404)
    monkeypatch.setattr(art.requests, "get", lambda *a, **k: resp)
    assert art.fetch_logo("http://logo.example/missing.png") is None
    assert resp.closed

    big = FakeResponse(chunks=[b"x" * (art._MAX_LOGO_BYTES + 1)])
    monkeypatch.setattr(art.requests, "get", lambda *a, **k: big)
    assert art.fetch_logo("http://logo.example/big.png") is None
    assert big.closed


# ── CLI screen clearing ──────────────────────────────────────────────────────


def _fake_cli(is_terminal):
    import io

    from rich.console import Console
    from radio_ps.ui import cli_ui

    cli = cli_ui.RadioCLI.__new__(cli_ui.RadioCLI)
    cli._console = Console(file=io.StringIO(), force_terminal=is_terminal, color_system=None)
    return cli


def _patch_system(monkeypatch):
    """Record native shell-outs instead of running cls/clear for real."""
    from radio_ps.ui import cli_ui

    calls = []
    monkeypatch.setattr(cli_ui.os, "system", lambda cmd: calls.append(cmd) or 0)
    return calls


def test_clear_screen_uses_native_clear(monkeypatch):
    # On a real terminal the platform clear command must be invoked.
    import os

    cli = _fake_cli(is_terminal=True)
    calls = _patch_system(monkeypatch)
    cli._clear_screen()
    expected = "cls" if os.name == "nt" else "clear"
    assert calls == [expected]


def test_clear_screen_noop_without_terminal(monkeypatch):
    # Pipes/tests must never shell out to cls/clear.
    cli = _fake_cli(is_terminal=False)
    calls = _patch_system(monkeypatch)
    cli._clear_screen()
    assert calls == []


# ── Pipes and NO_COLOR (B14 / Task 25) ─────────────────────────────────────


def test_console_not_forced_when_stdout_is_a_pipe(monkeypatch):
    import io as _io

    from radio_ps.ui import cli_ui

    monkeypatch.setattr(cli_ui.sys, "stdout", _io.StringIO())
    monkeypatch.delenv("NO_COLOR", raising=False)
    cli = cli_ui.RadioCLI()
    assert cli._console.is_terminal is False


def test_console_forced_on_terminal(monkeypatch):
    from radio_ps.ui import cli_ui

    class TTY(_tty_stringio):
        pass

    monkeypatch.setattr(cli_ui.sys, "stdout", TTY())
    monkeypatch.delenv("NO_COLOR", raising=False)
    cli = cli_ui.RadioCLI()
    assert cli._console.is_terminal is True


class _tty_stringio:
    def __init__(self):
        import io as _io

        self._buf = _io.StringIO()
        self.encoding = "utf-8"

    def isatty(self):
        return True

    def write(self, s):
        return self._buf.write(s)

    def flush(self):
        pass

    def fileno(self):
        raise OSError("no fileno")


def test_piped_output_has_no_ansi_escapes(monkeypatch):
    import io as _io

    from radio_ps.ui import cli_ui

    buf = _io.StringIO()
    monkeypatch.setattr(cli_ui.sys, "stdout", buf)
    monkeypatch.delenv("NO_COLOR", raising=False)
    app = cli_ui.RadioCLI()
    app._stations = [{"name": "Station", "url": "http://x/1", "bitrate": 128}]
    app._list_stations()
    assert "Station" in buf.getvalue()
    assert "\x1b" not in buf.getvalue()


def test_no_color_uses_monogram_instead_of_block_art(monkeypatch):
    import io as _io

    from PIL import Image

    from radio_ps.ui import art

    monkeypatch.setenv("NO_COLOR", "1")
    buf = _io.BytesIO()
    Image.new("RGB", (20, 20), (200, 10, 10)).save(buf, "PNG")
    monkeypatch.setattr(art, "fetch_logo", lambda u: buf.getvalue())
    art_text = art.render_logo("u", "Alpha Beta")
    assert "\u2588" not in art_text.plain  # no sextant/full blocks
    assert "A" in art_text.plain and "B" in art_text.plain  # text monogram


def test_no_color_skips_sixel(monkeypatch):
    import io as _io

    from PIL import Image

    from radio_ps.ui import art

    buf = _io.BytesIO()
    Image.new("RGB", (20, 20), (10, 10, 200)).save(buf, "PNG")
    monkeypatch.setattr(art, "fetch_logo", lambda u: buf.getvalue())
    monkeypatch.setenv("RADIO_PS_ART", "sixel")
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert art.render_sixel("u") is not None
    monkeypatch.setenv("NO_COLOR", "1")
    assert art.render_sixel("u") is None


def test_no_color_now_playing_has_no_block_chars(monkeypatch):
    import io as _io

    from rich.console import Console

    from radio_ps.ui import cli_ui

    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr(cli_ui, "render_logo", lambda *a, **k: None)
    app = cli_ui.RadioCLI.__new__(cli_ui.RadioCLI)
    app._console = Console(file=_io.StringIO(), force_terminal=True, width=100)
    app._player = _NoMetaPlayer()
    app._stations = [{"name": "Alpha", "url": "http://a/1"}]
    app._current = 0
    app._last_url = "http://a/1"
    app._last_station = app._stations[0]
    app._confirmed_station = None
    app._recording = False
    app._recording_path = None
    app._start_time = None
    app._paused_at = None
    app._show_now_playing(app._stations[0])
    out = app._console.file.getvalue()
    assert "\u2580" not in out and "\U0001fb00" not in out
    assert "Alpha" in out


class _NoMetaPlayer:
    def __init__(self):
        from radio_ps.core.equalizer import Equalizer

        self.equalizer = Equalizer()

    def get_current_url(self):
        return "http://a/1"

    def get_current_metadata(self):
        return {"title": "", "artist": ""}

    def get_state_label(self):
        return "playing"

    def get_volume(self):
        return 50
