"""Prompt layer tests: completion, history, and the non-TTY fallback."""

import io
import sys


class _DummyApp:
    """Minimal stand-in for RadioCLI as the prompt layer sees it."""

    def __init__(self):
        from rich.console import Console

        self._console = Console(
            file=io.StringIO(), force_terminal=True, color_system="truecolor", width=80
        )
        self._category = "top"

    def _prompt(self):
        return "[cyan]top[/cyan] > "

    def _toolbar_text(self):
        return "▶ Jazz FM"


def _completions(text):
    from prompt_toolkit.document import Document

    from radio_ps.ui.prompt import CommandCompleter

    completer = CommandCompleter()
    doc = Document(text, len(text))
    return [c.text for c in completer.get_completions(doc, None)]


def test_completes_command_names():
    offers = _completions("ca")
    assert "cat" in offers


def test_completes_categories_after_cat():
    offers = _completions("cat ja")
    assert offers == ["jazz"]


def test_completes_eq_presets_and_sort_keys():
    from radio_ps.core.equalizer import Equalizer

    assert _completions("eq bas") == ["Bass Boost"]
    assert "bitrate" in _completions("sort b")
    # Completed values still match the real preset keys.
    for offer in _completions("eq "):
        assert offer in Equalizer.PRESETS


def test_non_tty_reader_falls_back_to_console_input(monkeypatch):
    from radio_ps.ui import prompt as prompt_mod

    monkeypatch.setattr(sys, "stdin", io.StringIO("typed\n"))
    app = _DummyApp()
    reader = prompt_mod.make_reader(app)
    # The fallback reads through the Rich console (which raises on a non-readable
    # stream) rather than creating a prompt_toolkit session.
    called = []

    def fake_input(*a, **k):
        called.append(True)
        return "from-console"

    app._console.input = fake_input
    assert reader() == "from-console"
    assert called == [True]


def test_reader_uses_prompt_session_on_tty(monkeypatch, data_dir):
    from radio_ps.ui import prompt as prompt_mod

    created = {}

    class FakeSession:
        def __init__(self, **kwargs):
            created.update(kwargs)

        def prompt(self, message, **kwargs):
            created["prompt"] = (message, kwargs)
            return "hello"

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(prompt_mod, "PromptSession", FakeSession)
    monkeypatch.setattr(prompt_mod, "patch_stdout", _null_patch_stdout)
    app = _DummyApp()
    app._prompt = lambda: "[cyan]my-prompt[/cyan] > "
    reader = prompt_mod.make_reader(app)
    assert reader() == "hello"
    assert "history" in created
    assert str(data_dir) in str(created["history"].filename)
    # The live now-playing bar is the bottom toolbar, refreshed every second.
    assert callable(created["bottom_toolbar"]) and created["refresh_interval"] == 1.0
    sent = created["prompt"][0].value
    assert "my-prompt" in sent
    # Rich markup was rendered to ANSI before being handed to prompt_toolkit.
    assert "\x1b[" in sent and "[cyan]" not in sent


def _null_patch_stdout(*args, **kwargs):
    from contextlib import nullcontext

    return nullcontext()


def test_reader_falls_back_when_session_cannot_be_created(monkeypatch):
    from radio_ps.ui import prompt as prompt_mod

    def boom(**kwargs):
        raise RuntimeError("no terminal")

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(prompt_mod, "PromptSession", boom)
    app = _DummyApp()
    app._console.input = lambda *a, **k: "fallback"
    assert prompt_mod.make_reader(app)() == "fallback"


def test_history_file_lives_in_data_dir(data_dir):
    from prompt_toolkit.history import FileHistory

    from radio_ps.ui.prompt import make_history

    history = make_history()
    assert isinstance(history, FileHistory)
    assert str(data_dir) in history.filename
    assert history.filename.endswith("history.txt")
