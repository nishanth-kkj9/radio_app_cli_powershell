"""utils/power.py — keep the PC awake while playing (Windows SetThreadExecutionState)."""

import sys
import threading
import time


def _fake_ctypes(monkeypatch, module, calls, result=1):
    def fake_set(flags):
        calls.append((flags, threading.current_thread().name))
        return result

    monkeypatch.setattr(module, "SetThreadExecutionState", fake_set)


def _wait_for(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.01)
    return predicate()


def test_keep_awake_on_and_off_send_right_flags(monkeypatch):
    from radio_ps.utils import power

    calls = []
    _fake_ctypes(monkeypatch, power, calls)
    monkeypatch.setattr(power, "_IS_WINDOWS", True)

    power.keep_awake(True)
    power.keep_awake(False)
    _wait_for(lambda: len(calls) >= 2)

    assert len(calls) == 2
    on_flags, off_flags = calls[0][0], calls[1][0]
    assert on_flags == power.ES_CONTINUOUS | power.ES_SYSTEM_REQUIRED
    assert off_flags == power.ES_CONTINUOUS
    # Both calls come from the same dedicated worker thread, never the caller.
    assert calls[0][1] == calls[1][1]
    assert calls[0][1] != threading.current_thread().name
    assert calls[0][1] == "keep-awake"


def test_keep_awake_calls_happen_on_one_long_lived_thread(monkeypatch):
    from radio_ps.utils import power

    calls = []
    _fake_ctypes(monkeypatch, power, calls)
    monkeypatch.setattr(power, "_IS_WINDOWS", True)

    for state in (True, False, True, False):
        power.keep_awake(state)
    _wait_for(lambda: len(calls) >= 4)
    assert len(calls) == 4
    assert len({name for _, name in calls}) == 1


def test_keep_awake_is_noop_off_windows(monkeypatch):
    from radio_ps.utils import power

    calls = []
    _fake_ctypes(monkeypatch, power, calls)
    monkeypatch.setattr(power, "_IS_WINDOWS", False)

    power.keep_awake(True)
    power.keep_awake(False)
    assert calls == []


def test_keep_awake_survives_a_raising_api(monkeypatch):
    from radio_ps.utils import power

    def boom(_flags):
        raise OSError("no api")

    monkeypatch.setattr(power, "SetThreadExecutionState", boom)
    monkeypatch.setattr(power, "_IS_WINDOWS", True)
    power.keep_awake(True)  # must not raise
    power.keep_awake(False)


def test_keep_awake_reports_and_releases_then_stops(monkeypatch):
    from radio_ps.utils import power

    calls = []
    _fake_ctypes(monkeypatch, power, calls)
    monkeypatch.setattr(power, "_IS_WINDOWS", True)

    power.keep_awake(True)
    deadline = time.monotonic() + 2
    while len(calls) < 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert power.is_kept_awake() is True
    power.keep_awake(False)
    deadline = time.monotonic() + 2
    while (len(calls) < 2 or power.is_kept_awake()) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert power.is_kept_awake() is False

    # Shut the worker thread down cleanly at process end.
    power.keep_awake(False)
    power.shutdown_keep_awake()
    assert not any(
        t.is_alive() for t in threading.enumerate() if t.name == "keep-awake"
    )


def test_ctypes_flag_constants():
    from radio_ps.utils.power import ES_CONTINUOUS, ES_SYSTEM_REQUIRED

    assert ES_CONTINUOUS == 0x80000000
    assert ES_SYSTEM_REQUIRED == 0x00000001
    assert sys.platform in ("win32", "linux", "darwin") or True
