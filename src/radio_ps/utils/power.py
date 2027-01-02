"""utils/power.py — keep the PC awake while a station is playing.

Windows ties ``SetThreadExecutionState`` to the calling thread, so every call
is made from one dedicated long-lived worker thread (``keep-awake``). The
public API is a simple ``keep_awake(True/False)``; off Windows it is a no-op.

Flags (Win32 ``EXECUTION_STATE``):
  ES_CONTINUOUS      = 0x80000000  — apply until the next call
  ES_SYSTEM_REQUIRED = 0x00000001  — keep the system from sleeping
"""

from __future__ import annotations

import queue
import sys
import threading

from radio_ps.utils.logger import log

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

_IS_WINDOWS = sys.platform == "win32"

if _IS_WINDOWS:
    import ctypes

    SetThreadExecutionState = ctypes.windll.kernel32.SetThreadExecutionState  # type: ignore[attr-defined]
else:

    def SetThreadExecutionState(_flags: int) -> int:  # noqa: N802 - Win32 name
        return 0


_queue: "queue.Queue[bool | None]" = queue.Queue()
_thread: threading.Thread | None = None
_state = False
_state_lock = threading.Lock()


def _worker() -> None:
    global _state
    while True:
        want = _queue.get()
        if want is None:
            return
        flags = (ES_CONTINUOUS | ES_SYSTEM_REQUIRED) if want else ES_CONTINUOUS
        try:
            SetThreadExecutionState(flags)
        except Exception as e:
            log(f"SetThreadExecutionState failed: {e}", "debug")
        with _state_lock:
            _state = bool(want)


def _ensure_thread() -> threading.Thread:
    global _thread
    with _state_lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_worker, daemon=True, name="keep-awake")
            _thread.start()
        return _thread


def keep_awake(on: bool) -> None:
    """Request (on=True) or release (on=False) the stay-awake request.

    Does nothing off Windows. Safe to call repeatedly; the call is queued to
    the dedicated worker thread and returns immediately.
    """
    if not _IS_WINDOWS:
        return
    _ensure_thread()
    _queue.put(bool(on))


def is_kept_awake() -> bool:
    with _state_lock:
        return _state


def shutdown_keep_awake() -> None:
    """Stop the worker thread (call on app exit)."""
    global _thread
    with _state_lock:
        thread = _thread
        _thread = None
    if thread is None:
        return
    _queue.put(None)
    thread.join(timeout=1.0)
