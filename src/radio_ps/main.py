"""
main.py — PowerShell Radio Pro — Entry Point
Python-based internet radio for Windows PowerShell.
Uses python-vlc (libvlc) — no WSL2, no cava, no subprocess hacks.

Usage:
  python -m radio_ps                        # start with Top Charts
  python -m radio_ps -c jazz                # start on Jazz category
  python -m radio_ps -c hindi               # start on Hindi
  python -m radio_ps --check                # diagnose VLC, storage, data
  python -m radio_ps --check --online       # also test API reachability
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

from radio_ps import __version__


def _check_writable_dir(path: str) -> tuple[bool, str]:
    try:
        os.makedirs(path, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".radio-check-", dir=path)
        os.close(fd)
        os.remove(probe)
        return True, ""
    except OSError as e:
        return False, str(e)


def _validate_json_file(path: str, expected_type: type) -> str | None:
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return str(e)
    if not isinstance(data, expected_type):
        return f"expected {expected_type.__name__}"
    return None


def _find_vlc_install() -> str | None:
    from radio_ps.core.vlc_locator import find_vlc_dir

    return find_vlc_dir()


def _probe_api() -> tuple[str | None, str]:
    try:
        import requests

        from radio_ps.core.api import get_api_hosts
        from radio_ps.core.config import API_TIMEOUT
    except Exception as e:
        return None, str(e)
    last_err = ""
    for host in get_api_hosts():
        try:
            r = requests.get(f"{host}/json/stats", timeout=(4, API_TIMEOUT))
            r.raise_for_status()
            return host, ""
        except Exception as e:
            last_err = str(e)
    return None, last_err or "no mirror responded"


def _check_dependencies(online: bool = False) -> bool:
    """Verify packages, VLC, writable data, and optionally the API."""
    ok = True
    print("\nDependency Check")
    print("─" * 40)

    # Check Python version
    pv = sys.version_info
    status = "✓" if pv >= (3, 11) else "✗"
    print(f"  {status} Python {pv.major}.{pv.minor}.{pv.micro}")
    if pv < (3, 11):
        print("    ↳ Requires Python 3.11+")
        ok = False

    # Check required packages
    packages = [
        ("vlc", "python-vlc", "VLC Python bindings"),
        ("rich", "rich", "Rich terminal UI"),
        ("requests", "requests", "HTTP client"),
        ("urllib3", "urllib3", "HTTP library"),
        ("PIL", "pillow", "Logo artwork"),
        ("prompt_toolkit", "prompt_toolkit", "Prompt completion & history"),
        ("wcwidth", "wcwidth", "Terminal cell widths"),
    ]
    for module, pip_name, desc in packages:
        try:
            __import__(module)
            print(f"  ✓ {pip_name:<20} {desc}")
        except (ImportError, OSError):
            print(f"  ✗ {pip_name:<20} {desc}  ← MISSING")
            print(f"    ↳ pip install {pip_name}")
            ok = False

    # Check VLC installation
    print()
    vlc_loaded = False
    try:
        import vlc

        ver = vlc.libvlc_get_version()
        if isinstance(ver, bytes):
            ver = ver.decode("utf-8")
        print(f"  ✓ VLC {ver} (libvlc loaded successfully)")
        vlc_loaded = True
    except ImportError:
        print("  ✗ python-vlc not installed  (pip install python-vlc)")
        ok = False
    except Exception as e:
        print(f"  ✗ libvlc not found: {e}")
        print("    ↳ Install VLC from https://www.videolan.org/vlc/")
        print("    ↳ Use 64-bit VLC if running 64-bit Python")
        ok = False
    vlc_dir = _find_vlc_install()
    if vlc_dir:
        print(f"  ✓ VLC install          {vlc_dir}")
    elif vlc_loaded:
        print("  ✓ VLC install          on PATH / python-vlc search path")
    else:
        print("  ✗ VLC install          not found in standard folders")

    # Check data directory and persistent files
    print("\nStorage")
    print("─" * 40)
    from radio_ps.utils.paths import get_app_data_dir

    data_dir = get_app_data_dir()
    writable, err = _check_writable_dir(data_dir)
    if writable:
        print(f"  ✓ Data directory       {data_dir}")
    else:
        print(f"  ✗ Data directory       {data_dir}  ← not writable")
        print("    ↳ Set RADIO_PS_DATA_DIR to a writable folder.")
        ok = False

    saved_ok = True
    for name, expected in (
        ("favorites.json", list),
        ("recent.json", list),
        ("session.json", dict),
    ):
        err = _validate_json_file(os.path.join(data_dir, name), expected)
        if err:
            print(f"  ✗ {name:<21}invalid: {err}")
            print(f"    ↳ Restore {name} or let the app recover from {name}.bak.")
            saved_ok = False
            ok = False
    if saved_ok:
        print("  ✓ Saved data           favorites, recent, session valid")

    cache_dir = os.path.join(data_dir, "cache")
    writable, err = _check_writable_dir(cache_dir)
    if not writable:
        print(f"  ✗ Cache directory      {cache_dir}  ← not writable")
        print("    ↳ Fix permissions or set RADIO_PS_DATA_DIR to a writable folder.")
        ok = False
    else:
        cache_err = _validate_json_file(os.path.join(cache_dir, "stations.json"), dict)
        if cache_err:
            print(f"  ✗ Cache file           invalid: {cache_err}")
            print("    ↳ Run 'refresh' in the app to rebuild the station cache.")
            ok = False
        else:
            print(f"  ✓ Cache directory      {cache_dir}")

    # Optional network probe
    print("\nNetwork")
    print("─" * 40)
    if online:
        host, err = _probe_api()
        if host:
            print(f"  ✓ Radio Browser API    reachable via {host}")
        else:
            print(f"  ✗ Radio Browser API    unreachable ({err})")
            print("    ↳ Check internet/DNS, then retry --check --online.")
            ok = False
    else:
        print("  - Radio Browser API    skipped (use --check --online)")

    print()
    if ok:
        print("  ✓ All checks passed. Ready to run!\n")
    else:
        print("  ✗ Fix the issues above, then run again.\n")
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="radio",
        description="PowerShell Radio Pro — Internet radio for Windows PowerShell",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Categories:
  top, hindi, kannada, pop, rock, jazz, classical, news, favorites, recent

Examples:
  python -m radio_ps
  python -m radio_ps -c jazz
  python -m radio_ps --check
  python -m radio_ps --check --online
  python -m radio_ps --play "jazz" --duration 30
        """,
    )
    parser.add_argument(
        "-c",
        "--category",
        default=None,
        metavar="CAT",
        help="Start with a specific category (default: top)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Diagnose dependencies, VLC, storage, and optional API, then exit",
    )
    parser.add_argument(
        "--online",
        action="store_true",
        help="With --check, also test Radio Browser API reachability",
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="Do not resume the last played station on startup",
    )
    parser.add_argument(
        "--play",
        default=None,
        metavar="SEARCH",
        help='Play the first station matching SEARCH, then exit (use with --duration)',
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=None,
        metavar="MIN",
        help="With --play: minutes to play before exiting (default: until Ctrl+C)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"PowerShell Radio Pro {__version__}",
    )
    args = parser.parse_args()

    if args.online and not args.check:
        parser.error("--online requires --check")
    if args.duration is not None and args.play is None:
        parser.error("--duration requires --play")
    if args.duration is not None and args.duration < 1:
        parser.error("--duration must be at least 1 minute")

    # Dependency check mode
    if args.check:
        sys.exit(0 if _check_dependencies(online=args.online) else 1)

    # Normal startup
    try:
        from radio_ps.ui.cli_ui import RadioCLI

        app = RadioCLI()
    except (ImportError, RuntimeError) as e:
        print(f"\nStartup error: {e}")
        print("Run:  python -m radio_ps --check  to diagnose\n")
        sys.exit(1)
    if args.play is not None:
        app.run_play_once(args.play, duration=args.duration)
        return
    app.run(start_category=args.category, resume=not args.no_resume)


if __name__ == "__main__":
    main()
