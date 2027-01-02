"""ui/prompt.py — interactive prompt layer built on prompt_toolkit.

Gives the REPL:

* tab completion (commands, then categories / EQ presets / sort keys),
* a persistent input history in the data directory (``history.txt``),
* a prompt that messages printed from other threads (sleep timer, permanent
  failure) cannot break: only the ``prompt()`` call is wrapped in
  ``patch_stdout(raw=True)`` so background output is drawn above the input
  line while normal command output is untouched.

Falls back to ``Console.input`` whenever stdin is not a real terminal
(pipes, tests, mintty/Git Bash oddities) or when a session cannot be created.
"""

from __future__ import annotations

import os
import sys
from typing import Callable

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.history import FileHistory
from prompt_toolkit.patch_stdout import patch_stdout

from radio_ps.core.config import CATEGORIES
from radio_ps.core.equalizer import Equalizer
from radio_ps.utils.paths import get_app_data_dir

# Commands offered for first-word completion. Aliases are included so `q`,
# `pp`, `n`, `b`, etc. complete as well.
COMMANDS = [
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
    "]",
    "[",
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
]

SORT_KEYS = ["name", "bitrate", "votes", "country"]

# Single-word alias commands should not be hidden behind longer completions.
_HISTORY_FILE = "history.txt"


def history_path() -> str:
    return os.path.join(get_app_data_dir(), _HISTORY_FILE)


def make_history() -> FileHistory:
    return FileHistory(history_path())


class CommandCompleter(Completer):
    """First word: command names. After `cat`: categories. After `eq`: presets.

    After `sort`: sort keys. Completion is offered as a list of candidates
    filtered case-insensitively by the current word.
    """

    def __init__(self) -> None:
        self._category_keys = [key for _, key in CATEGORIES]
        self._presets = list(Equalizer.PRESETS.keys())

    def _candidates(self, words: list[str]) -> list[str]:
        if not words:
            return COMMANDS
        cmd = words[0].lower()
        if cmd == "cat":
            return self._category_keys
        if cmd == "eq":
            return self._presets
        if cmd == "sort":
            return SORT_KEYS
        return []

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        words = text.split()
        # The word being completed (may be empty when the cursor follows a space).
        prefix = text.split(" ")[-1] if text else ""
        if len(words) == 1 and not text.endswith(" "):
            candidates = COMMANDS
            prefix = words[0]
        elif text.endswith(" "):
            candidates = self._candidates(words)
            prefix = ""
        else:
            candidates = self._candidates(words)
            prefix = words[-1] if words else ""
        lowered = prefix.lower()
        for cand in candidates:
            if cand.lower().startswith(lowered) and cand.lower() != lowered:
                yield Completion(cand, start_position=-len(prefix))


def _render_prompt(app) -> str:
    """Render the Rich prompt markup to plain ANSI for prompt_toolkit."""
    markup = app._prompt()
    try:
        with app._console.capture() as capture:
            app._console.print(markup, end="")
        return capture.get().rstrip("\n")
    except Exception:
        return "> "


def _is_tty() -> bool:
    try:
        return bool(sys.stdin.isatty())
    except Exception:
        return False


def make_reader(app) -> Callable[[], str]:
    """Return a callable that reads one line from the user.

    Uses a prompt_toolkit ``PromptSession`` (completion + history) when stdin
    is a real terminal; otherwise, or when the session cannot be created,
    falls back to ``app._console.input``.
    """
    if not _is_tty():
        return lambda: app._console.input(app._prompt())

    def toolbar() -> str:
        try:
            return app._toolbar_text()
        except Exception:
            return ""

    try:
        session = PromptSession(
            history=make_history(),
            completer=CommandCompleter(),
            complete_while_typing=False,
            bottom_toolbar=toolbar,
            refresh_interval=1.0,
        )
    except Exception:
        return lambda: app._console.input(app._prompt())

    def _prompt_once() -> str:
        message = ANSI(_render_prompt(app))
        try:
            ctx = patch_stdout(raw=True)
        except Exception:
            # No usable console for the proxy (tests, odd hosts): still prompt.
            return session.prompt(message)
        with ctx:
            return session.prompt(message)

    def read() -> str:
        try:
            return _prompt_once()
        except (KeyboardInterrupt, EOFError):
            raise
        except Exception:
            return app._console.input(app._prompt())

    return read
