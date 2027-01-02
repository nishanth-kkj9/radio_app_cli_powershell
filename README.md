# PowerShell Radio Pro

[![Version](https://img.shields.io/badge/version-2.0-blue)]()
[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
![Platform](https://img.shields.io/badge/platform-Windows-0078D4?logo=windows&logoColor=white)
![VLC](https://img.shields.io/badge/audio-libVLC-FF8800?logo=vlc&logoColor=white)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![CI](https://github.com/nishanth-kkj9/radio_app_cli_powershell/actions/workflows/ci.yml/badge.svg)](https://github.com/nishanth-kkj9/radio_app_cli_powershell/actions/workflows/ci.yml)

A Windows-native internet radio player designed for PowerShell and Windows Terminal. It combines **Radio Browser** station discovery, **libVLC** playback through `python-vlc`, a Rich terminal interface, station artwork, a 10-band equalizer, favorites/history, background caching, reconnect logic, and MP3 recording.

> **Status:** Beta (`2.0`). The project is Windows-focused and expects a local 64-bit VLC installation when using 64-bit Python.

## Highlights

- 📻 Radio Browser discovery through discovered API mirrors (auto-failover), with real
  chart/language/tag queries and search filters (`country:` `lang:` `tag:`)
- ▶️ Direct `python-vlc` / libVLC playback — no `cvlc` subprocess or RC socket
- 🔁 Event-driven recovery, periodic health checks, bounded reconnects, and slow
  retries for streams that were playing
- 🎚 10-band EQ with presets and custom `-20..+20 dB` gains (saved across restarts)
- 🎨 Unicode sextant artwork, Sixel bitmap output, and half-block fallback
- ⭐ Favorites (with `fav refresh` / `fav move` / `undo`), recent stations, track
  history, and session restore
- 💾 Persistent station/category cache with atomic writes
- ⏱ Sleep timer (fade-out, clock time), live now-playing bar, ICY metadata
- 🎙 Stream recording with MP3 transcoding, including timed recordings
- 🖥 Tab completion, input history and a live status bar in the prompt
- 🧪 Pytest suite with a fake VLC implementation, so most tests do not need VLC
- 🪟 PowerShell launcher with dependency diagnostics and UTF-8 terminal setup

## Requirements

| Requirement                                 | Version     | Notes                                              |
| ------------------------------------------- | ----------- | -------------------------------------------------- |
| Windows                                     | Supported   | The project is intentionally Windows-focused       |
| [Python](https://www.python.org/downloads/) | 3.11+       | 64-bit Python is recommended when using 64-bit VLC |
| [VLC](https://www.videolan.org/vlc/)        | 3.x 64-bit  | `libvlc.dll` must match Python bitness             |
| Windows Terminal                            | Recommended | Best support for Unicode artwork and truecolor     |

Runtime dependencies are declared in `pyproject.toml` and pinned in
`requirements.txt`. Development dependencies (`pytest`, `pytest-cov`, `ruff`)
are in the `dev` extra.

## Quick Start

### Recommended: PowerShell launcher

From the repository root:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
.\Start-Radio.ps1
```

The launcher locates Python (preferring `.venv`), checks for VLC, checks which
packages are missing, and asks before installing anything: it can create a
local `.venv` and install there (recommended), install into the current
Python, or cancel. It then configures UTF-8 console I/O and starts the app.

```powershell
.\Start-Radio.ps1 -Help
.\Start-Radio.ps1 -Check
.\Start-Radio.ps1 -Category jazz
```

### Development installation

```powershell
python -m pip install -e .[dev]
python -m radio_ps
```

The package also exposes the `radio` console entry point:

```powershell
pip install -e .
python -m radio_ps                    # Top Charts
python -m radio_ps -c jazz            # specific category
python -m radio_ps --check            # diagnose VLC, storage, and data files
python -m radio_ps --check --online   # also test Radio Browser API reachability
python -m radio_ps --no-resume        # do not resume the last station
python -m radio_ps --play "jazz" --duration 30   # one-shot play, then exit
radio
radio --version
radio --check
radio --category jazz
```

Entry points: `python -m radio_ps [-c category] [--check [--online]] [--no-resume]
[--play SEARCH [--duration MIN]] [--version]` and the console script `radio`.

On startup the last played station is resumed and announced (`Resumed: <name>`);
`--no-resume` skips that. `--play "<search>"` plays the first match and exits
after `--duration <minutes>` (or on Ctrl+C).

## Categories

Built-in browsing categories are:

`top` · `hindi` · `kannada` · `pop` · `rock` · `jazz` · `classical` · `news` · `favorites` · `recent`

The first eight are fetched from Radio Browser. `favorites` and `recent` are
local views maintained by the application.

How each category is queried (Radio Browser filters, merged in order and deduplicated):

| Category                        | Query                                                                  |
| ------------------------------- | ---------------------------------------------------------------------- |
| `top`                           | Most-clicked stations in India first, then worldwide                   |
| `hindi`                         | `language=hindi`, then `tag=bollywood` (Indian stations listed first)  |
| `kannada`                       | `language=kannada`, then `name=kannada` (Indian stations listed first) |
| `pop` `jazz` `classical` `news` | `tag=<category>`                                                       |
| `rock`                          | `tag=rock`, then `tag=classic rock`                                    |

Dead stations are excluded using Radio Browser's own `hidebroken` check — the
app does not probe stream URLs itself.

## Command reference

### Playback

| Command                     | Action                                                      |
| --------------------------- | ----------------------------------------------------------- |
| `<number>` or `p <n>`       | Play station by list number (numbers are global per page)   |
| `p`                         | Replay the current/last selected station                    |
| `stop`                      | Stop playback (also ends an active recording)               |
| `pause` / `pp`              | Pause / resume playback                                     |
| `n` / `next`                | Next station                                                |
| `b` / `prev`                | Previous station                                            |
| `r` / `rand`                | Play a random station from the current list                 |
| `lucky [tag]`               | Play a random station by tag (retries up to 3 failed picks) |
| `now`                       | Show the Now Playing panel (station, track, state)          |
| `info`                      | Show station details (URL, country, tags, bitrate, codec)   |
| `like`                      | Save the current track title to history                     |
| `copy`                      | Copy the current track title to the clipboard               |
| `history [N]`               | Show the last N heard track titles (default 10)             |
| `add <url> [name]`          | Add your own station to the current list                    |
| `export [file]`             | Write the current list to an M3U in the data directory      |
| `import <path\|url>`        | Import an M3U file or https playlist (512 KB limit)         |
| `block [n]` / `unblock <n>` | Hide / restore a station (hidden from lists, search, lucky) |
| `blocked`                   | List blocked stations                                       |

### Browse

| Command         | Action                                                                |
| --------------- | --------------------------------------------------------------------- |
| `s <query>`     | Search Radio Browser (`country:IN`, `lang:hindi`, `tag:news` filters) |
| `cat`           | List categories                                                       |
| `cat <name\|#>` | Switch category by name or number                                     |
| `ls`            | Redraw station list                                                   |
| `]` / `[`       | Next / previous page (20 per page)                                    |
| `page <n>`      | Jump to page `n`                                                      |
| `sort <key>`    | Sort by `name`, `bitrate`, `votes`, or `country`                      |

Lists are paged at 20 stations per page (caption: `Page 1/3 · 55 stations · jazz`);
station numbers stay global, so `p 55` works from any page. Searches fetch up to
100 results.

### Audio and favorites

| Command                  | Action                                                                   |
| ------------------------ | ------------------------------------------------------------------------ |
| `v <0-100>`              | Set volume                                                               |
| `v save` / `v clear`     | Save / clear volume for the current favorite                             |
| `m`                      | Toggle mute                                                              |
| `buffer <1-30>`          | Network buffer in seconds (default 3; next play)                         |
| `devices` / `device <n>` | List / select the audio output device (`device default`)                 |
| `f`                      | Toggle favorite for the current station                                  |
| `f <n>`                  | Toggle favorite for station by number                                    |
| `fav refresh`            | Update favorite URLs by station ID; mark gone stations                   |
| `fav move <from> <to>`   | Reorder favorites                                                        |
| `undo`                   | Restore the last removed/moved favorite                                  |
| `eq`                     | Show the 10-band EQ panel                                                |
| `eq presets`             | List available presets                                                   |
| `eq <name>`              | Apply a preset — unique partial names work (`eq bass`)                   |
| `eq custom <b0…b9>`      | Set ten custom bands in `-20..+20 dB` (out-of-range values are rejected) |
| `sleep <min>`            | Sleep timer in minutes (fades out over the last 10 s)                    |
| `sleep <HH:MM>`          | Stop at a clock time (tomorrow if already passed)                        |
| `sleep off`              | Cancel the sleep timer                                                   |
| `sleep`                  | Show the time left on the sleep timer                                    |

### Recording and system

| Command                   | Action                                              |
| ------------------------- | --------------------------------------------------- |
| `record [name]`           | Record the current stream to MP3                    |
| `record [name] for <min>` | Timed recording; stops itself, playback continues   |
| `stoprec`                 | Stop recording and show the saved path              |
| `vlcinfo`                 | Show the loaded libVLC version                      |
| `datadir`                 | Show the application data directory                 |
| `log [N]`                 | Print the last N log lines (default 30)             |
| `preload_status`          | Show background category preload status             |
| `refresh`                 | Force-refresh all category caches                   |
| `clean` / `cls` / `clear` | Clear the terminal and redraw                       |
| `h`                       | Show the complete in-app help                       |
| `q` / `quit` / `exit`     | Quit and save session state                         |
| Ctrl+C                    | Cancel a running command (at an empty prompt: quit) |

For the authoritative command behavior, see [`docs/COMMANDS.md`](docs/COMMANDS.md).

### Recording note

Record only for personal use. The app records public radio streams for your
own listening; broadcasters' and rights holders' terms still apply. For
example, Prasar Bharati's site terms limit use of its material to personal or
educational purposes. Do not redistribute or reuse recordings commercially.

## Equalizer

The player exposes ten ISO-style centre frequencies:

`60Hz`, `170Hz`, `310Hz`, `600Hz`, `1kHz`, `3kHz`, `6kHz`, `12kHz`, `14kHz`, `16kHz`.

Built-in presets include `None`, `Bass Boost`, `Treble Boost`, `Rock`, `Pop`,
`Jazz`, `Classical`, `Dance`, `Vocal Boost`, `Flat`, and `Custom`.

The active preset (or custom bands) and mute state are saved in `session.json`
and restored on the next start.

## Artwork

Artwork is downloaded from station favicon URLs, cached locally, and rendered
without external image subprocesses. The renderer can use:

- **Sextant** — Unicode 2×3 cells for high-density terminal artwork
- **Sixel** — true bitmap output when the terminal supports Sixel
- **Half-block** — compatibility fallback for older terminals
- **Monogram** — deterministic fallback when no usable artwork exists

Set the renderer with:

```powershell
$env:RADIO_PS_ART = "sextant"
$env:RADIO_PS_ART = "sixel"
$env:RADIO_PS_ART = "half"
```

## Configuration

| Variable             | Default                                            | Purpose                                                                                          |
| -------------------- | -------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `RADIO_PS_DATA_DIR`  | `%APPDATA%\PowerShellRadioPro`                     | Data/cache directory override                                                                    |
| `RADIO_PS_ART`       | auto (sextant in Windows Terminal, half elsewhere) | Artwork mode: `sixel` renders true bitmaps (Windows Terminal 1.22+), `half` for legacy terminals |
| `RADIO_PS_NO_CLICKS` | unset                                              | Set to `1` to stop reporting play clicks to Radio Browser                                        |
| `NO_COLOR`           | unset                                              | Disables colour; block art becomes a text monogram and sixel is skipped                          |

See [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) for terminal behavior and
environment-variable details.

## Data and persistence

By default, application data is stored under `%APPDATA%\PowerShellRadioPro\`:

| File                  | Contents                                                           |
| --------------------- | ------------------------------------------------------------------ |
| `favorites.json`      | Saved favorite stations (with optional per-station volume)         |
| `recent.json`         | Recently played (up to 20)                                         |
| `history.json`        | Track titles heard at the prompt (up to 200)                       |
| `blocked.json`        | Blocked stations (uuid or URL)                                     |
| `session.json`        | Volume, last station, EQ preset/custom bands, mute, buffer, device |
| `history.txt`         | Prompt input history (prompt_toolkit)                              |
| `cache\stations.json` | Persisted category caches (survive restarts)                       |
| `recordings\`         | Stream recordings (transcoded to MP3)                              |
| `cache\logos\`        | Downloaded station logos                                           |
| `radio_log.txt`       | Rotating log (2 MB × 3 backups)                                    |

JSON files keep a `.bak` backup on each save. Corrupt files restore from `.bak`
automatically and show a one-time warning at startup. Set `RADIO_PS_DATA_DIR`
to use another location. Writes use temporary files plus `os.replace()`.

## Architecture

```text
PowerShell / Windows Terminal
          │
          ▼
   Start-Radio.ps1 / radio_ps.main
          │
          ▼
      RadioCLI
       │   │
       │   ├── storage / logger / artwork / m3u / power
       │   │
       ▼   ▼
 StationService ──────► Radio Browser API
       │
       ▼
   RadioPlayer ───────► python-vlc ─────► libVLC ─────► Internet stream
       │
       ├── reconnect / health monitor
       ├── metadata
       ├── equalizer
       └── recording
```

```text
├── pyproject.toml            # Package config (src layout, deps)
├── requirements.txt          # Pinned runtime dependency lock
├── Start-Radio.ps1           # PowerShell launcher
├── src/radio_ps/
│   ├── main.py               # Entry point, arg parsing
│   ├── core/                 # player (libvlc), api, equalizer, config, vlc_locator
│   ├── services/             # station_service (cache, preload, refresh)
│   ├── ui/                   # cli_ui (Rich REPL), prompt, art, sixel
│   └── utils/                # logger, storage (atomic JSON), paths, m3u, power
├── tests/                    # pytest suite (fake VLC)
└── scripts/                  # selfcheck.py + vlc_smoke.py
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for component
responsibilities, lifecycle, concurrency, and data flow.

## Why libVLC?

The current player uses `python-vlc` directly instead of controlling a `cvlc`
subprocess over a remote-control socket. This gives the application typed VLC
state, native media-player events, direct volume/EQ APIs, ICY metadata access,
and recording through `python-vlc` — no port management or socket parsing.

- Native event callbacks (`MediaPlayerPlaying`, `EncounteredError`, `EndReached`)
- Typed `vlc.State` enum — no parsing
- ICY metadata via `media.get_meta(vlc.Meta.NowPlaying)`
- `vlc.AudioEqualizer` — 10-band EQ in the audio pipeline
- Recording via a separate VLC instance (`sout` transcode to MP3) and a second
  connection to the stream, in parallel with playback

## Security considerations

The Radio Browser client sanitizes station URLs before they reach the player
and only accepts schemes configured in `ALLOWED_STREAM_SCHEMES`. Network
requests use TLS verification, bounded timeouts, retries for selected HTTP
failures, and explicit user-agent strings. Artwork downloads are size-limited
and require an image content type. M3U imports accept only safe URLs and are
size-limited.

This is an internet-streaming desktop application, not a sandbox. Treat
third-party station URLs and downloaded media as untrusted input and keep VLC
and Python dependencies updated.

See [`SECURITY.md`](SECURITY.md) for vulnerability reporting guidance.

## Troubleshooting `libvlc not found`

- Install VLC 64-bit from [videolan.org](https://www.videolan.org/vlc/)
- Confirm Python bitness matches: `python -c "import struct; print(struct.calcsize('P')*8)"`
- VLC is auto-detected from the Windows registry, `PATH`, or standard install
  folders, so custom drives (e.g. `E:\program_files\VLC`) work without changes.
- Or add VLC to PATH: `$env:PATH += ";<your VLC folder>"`

More cases are covered in [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

## Development and testing

```powershell
pip install -e .[dev]          # dev setup; runtime pins in requirements.txt
ruff check src tests scripts   # lint (CI gate 1)
pytest                         # unit + CLI tests (CI gate 2)
python -c "from radio_ps.main import main; print('OK')"
python scripts/selfcheck.py    # headless full-feature self-check
python scripts/vlc_smoke.py    # real libvlc play/stop smoke test (needs VLC)
```

The test suite installs a fake `vlc` module before importing the player,
allowing unit and CLI tests to run without a local VLC installation. Network
calls are stubbed in the CLI fixture.

CI runs on `windows-latest`: a **test** job on Python 3.11 and 3.15 (Ruff,
pytest, import check) and a **vlc-smoke** job that installs 64-bit VLC and runs
`--check` plus `scripts/vlc_smoke.py` against the real libvlc.

## Documentation

| Document                                             | Purpose                                             |
| ---------------------------------------------------- | --------------------------------------------------- |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)       | Components, data flow, concurrency, and lifecycle   |
| [`docs/COMMANDS.md`](docs/COMMANDS.md)               | Detailed CLI command reference                      |
| [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md)     | Environment variables, paths, and runtime settings  |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md)         | Development workflow, tests, linting, and CI        |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | Common installation/runtime problems                |
| [`CONTRIBUTING.md`](CONTRIBUTING.md)                 | Contribution workflow and coding standards          |
| [`SECURITY.md`](SECURITY.md)                         | Security model and vulnerability reporting          |
| [`SUPPORT.md`](SUPPORT.md)                           | Getting help and reporting problems                 |
| [`docs/SPIKES.md`](docs/SPIKES.md)                   | Stage 4 research spike answers (pros/cons, no code) |
| [`CHANGELOG.md`](CHANGELOG.md)                       | User-visible project history                        |

## License

Released under the [MIT License](LICENSE).
