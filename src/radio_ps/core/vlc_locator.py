"""Locate VLC on Windows using registry, PATH, then standard folders."""

from __future__ import annotations

import os
import shutil
import sys

from radio_ps.core.config import VLC_DIR_CANDIDATES


def _has_libvlc(path: str) -> bool:
    return bool(path) and os.path.isfile(os.path.join(path, "libvlc.dll"))


def _registry_vlc_dirs() -> list[str]:
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:
        return []
    dirs: list[str] = []
    views = (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY, 0)
    roots = (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER)
    for root in roots:
        for view in views:
            try:
                with winreg.OpenKey(
                    root, r"SOFTWARE\VideoLAN\VLC", 0, winreg.KEY_READ | view
                ) as key:
                    value, _ = winreg.QueryValueEx(key, "InstallDir")
                    if value:
                        dirs.append(str(value))
            except OSError:
                continue
    if dirs:
        return dirs
    # Fallback: uninstall entries for installs that skipped the VideoLAN key.
    for root in roots:
        for view in views:
            uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
            try:
                with winreg.OpenKey(root, uninstall, 0, winreg.KEY_READ | view) as base:
                    index = 0
                    while True:
                        try:
                            name = winreg.EnumKey(base, index)
                        except OSError:
                            break
                        index += 1
                        try:
                            with winreg.OpenKey(base, name) as sub:
                                display, _ = winreg.QueryValueEx(sub, "DisplayName")
                                if "vlc media player" not in str(display).lower():
                                    continue
                                try:
                                    location, _ = winreg.QueryValueEx(sub, "InstallLocation")
                                    if location:
                                        dirs.append(str(location))
                                except OSError:
                                    pass
                                try:
                                    uninstaller, _ = winreg.QueryValueEx(sub, "UninstallString")
                                    if uninstaller:
                                        dirs.append(os.path.dirname(str(uninstaller).strip('"')))
                                except OSError:
                                    pass
                        except OSError:
                            continue
            except OSError:
                continue
    return dirs


def _path_vlc_dirs() -> list[str]:
    dirs: list[str] = []
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if _has_libvlc(entry):
            dirs.append(entry)
    exe = shutil.which("vlc")
    if exe:
        dirs.append(os.path.dirname(exe))
    return dirs


def find_vlc_dir() -> str | None:
    """Return the first directory containing libvlc.dll, or None."""
    if sys.platform != "win32":
        return None
    candidates = _registry_vlc_dirs() + _path_vlc_dirs()
    candidates += [os.path.expandvars(path) for path in VLC_DIR_CANDIDATES]
    seen: set[str] = set()
    for path in candidates:
        if not path:
            continue
        norm = os.path.normpath(os.path.abspath(path))
        key = os.path.normcase(norm)
        if key in seen:
            continue
        seen.add(key)
        if _has_libvlc(norm):
            return norm
    return None
