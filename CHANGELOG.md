# Changelog

All notable user-facing changes are documented here. Implementation-only commits do not need an entry.

## [Unreleased]

### Added
- Station lists are now paged (20 per page) with `]` (next), `[` (previous)
  and `page <n>`. Station numbers stay global, so `p 55` works from any page;
  the caption reads `Page 1/3 · 55 stations · jazz`. Searches fetch up to 100
  results instead of silently stopping at 40.
- Audio output device selection: `devices` lists libvlc's output devices,
  `device <n>` selects one (saved in `session.json`, applied after `play()`,
  falls back to the default when the device is gone).
- Per-station volume: `v save` stores the volume with the current favorite and
  playing that station applies it (the global volume is unchanged); `v clear`
  removes it.
- Favorites upkeep: `fav refresh` looks stations up by `stationuuid` (new
  `api.stations_by_uuid`), updates stream URLs and marks stations that are
  gone without deleting them; `fav move <from> <to>` reorders favorites and
  `undo` restores the last removed or reordered favorite.
- The PC is kept awake while a station is playing (Windows
  `SetThreadExecutionState` from one dedicated worker thread); released on
  pause, stop, permanent failure and exit.
- Timed recordings: `record [name] for <minutes>` stops the recording
automatically while playback continues. `radio --play "<search>"
[--duration <minutes>]` plays the first match and exits after the duration (or
on Ctrl+C); `--duration` without `--play` is an argument error.
- Block list: `block [n]` hides a station from categories, search and `lucky`
  (`blocked.json`, keyed by stationuuid or URL); `blocked` lists them and
  `unblock <n>` restores one. `lucky [tag]` plays a random station
  (`order=random`) and retries up to three picks that fail to start.
- Add your own stations with `add <url> [name]`; `export [filename]` writes the
  current list to an M3U in the data directory and `import <path|https-url>`
  loads an M3U file or https playlist (512 KB limit, same URL safety check),
  merging by URL. Unsafe schemes are dropped.
- Stations now keep their Radio Browser `stationuuid`, `countrycode`,
  `language` and `homepage` fields (so saved favorites retain them too).
- Each play is reported once to Radio Browser's click endpoint
  (`/json/url/<uuid>`) on a background thread, as the API's client guide asks.
  Set `RADIO_PS_NO_CLICKS=1` to turn this off.
- Startup now announces the resumed last station (`Resumed: <name>`), and
  `--no-resume` skips resuming it.
- VLC is auto-detected from the Windows registry, `PATH`, or standard install
  folders, so installs on any drive (e.g. `E:\program_files\VLC`) work.
- `--check` now diagnoses VLC, writable data/cache, and saved JSON files;
  `--check --online` optionally tests Radio Browser API reachability.
- Session volume and last station are autosaved on change, and saved JSON files
  rotate a `.bak` backup that is restored automatically when the primary file
  is corrupt.
- CI runs Python 3.11 and 3.15, plus a real-libvlc smoke job that plays and
  stops a local test tone with dummy audio.
- Minimum Python raised to 3.11 and runtime dependency floors raised to
  `requests>=2.34.2`, `urllib3>=2.8.1`, `pillow>=13.0.0` to exclude known
  vulnerable releases; pinned runtime versions added in `requirements.txt`.
- `pause` command (alias `pp`) to pause/resume the live stream.
- Category caches now persist to `%APPDATA%\PowerShellRadioPro\cache\stations.json`
  and survive app restarts (atomic write, fail-soft).
- Refresh timer backs off exponentially after repeated empty refreshes,
  capped at 1 hour.
- Track history: `history [N]` lists song titles heard so far, `like` saves
  the current title and `copy` puts it on the clipboard (UTF-16 via `clip.exe`
  so Indic text survives). Titles are recorded while the app sits at the
  prompt (`history.json`, max 200, consecutive duplicates skipped).
- `s` accepts Radio Browser filters: `s jazz country:IN lang:hindi tag:news`
  (`country:`/`countrycode:` → country code, `lang:`/`language:` → language,
  `tag:` → tag); other `key:value` words stay in the name query.
- `buffer <1-30>` sets VLC's network buffer in seconds (default 3) for
  stuttering streams; it is saved in the session and used for the next play
  and every reconnect.
- A live now-playing bar is shown below the prompt while a station plays
  (`▶ Station · ♪ Track title · 0:42 · vol 70 · ● REC · ☾ sleep`), refreshed
  every second by polling VLC metadata.
- The input line now uses `prompt_toolkit` (new runtime dependency): `Tab`
  completes commands and `cat`/`eq`/`sort` values, `↑`/`↓` walks a persistent
  history (`history.txt` in the data directory), and messages printed from
  background threads draw above the prompt instead of breaking it. Non-terminal
  stdin (pipes, tests) keeps the plain `Console.input` fallback.

### Changed
- The sleep timer now fades the volume out over the last 10 seconds (the saved
  volume is unchanged), accepts a clock time (`sleep 23:30`), can be cancelled
  with `sleep off`, and `sleep` alone shows the time left. It waits on a
  cancel event instead of fixed one-minute sleeps, so cancelling is instant;
  it keeps running while you switch stations.
- Startup hints now include `cat hindi`, `v` and `stop`, and an unknown
  command suggests the closest valid one (`serach` → `s`, `stpo` → `stop`).
- The station list's Quality column now shows real values (e.g. `128k MP3`)
  instead of the vague `HD`/`HQ` labels. Bitrate 0 or above 320 is shown as
  `—`, codec `UNKNOWN` is omitted, and multi-codec strings like `AAC,H.264`
  show only the first codec. Truncation now measures terminal cells, so CJK
  and Indic names stay aligned in the table; HLS/http stations with unknown
  bitrate are never hidden.
- A stream that was playing no longer gives up after ~1 minute of retries:
  after the five fast reconnect attempts it keeps retrying every 60 s (up to
  30 times) with the state shown as `reconnecting`. Streams that never started
  still fail after the fast attempts, and a `stop` or new `p <n>` cancels a
  pending wait immediately.
- Category discovery now uses Radio Browser's real filters instead of name
  searches: `top` is the most-clicked stations in India first then worldwide;
  `hindi` and `kannada` use `language=`/`tag=`/`name=` queries (with 100 results
  per query and Indian stations first); `pop`/`jazz`/`classical`/`news` use
  `tag=`; `rock` merges `tag=rock` and `tag=classic rock`. Results are
  deduplicated by `stationuuid` (then normalised URL, preferring https).
- The launcher (`Start-Radio.ps1`) no longer installs packages silently: when
  anything is missing it asks first, offering to create a local `.venv`
  (recommended), install into the current Python, or cancel.

### Fixed
- Output written to a pipe or file (stdout is not a terminal) no longer
  contains ANSI colour/control codes: terminal mode is forced only on a real
  tty. With `NO_COLOR` set, the Now Playing panel shows a plain text monogram
  instead of colour-only block art, and sixel output is skipped.
- EQ preset (including custom bands) and mute are now saved in `session.json`
  when changed and restored on the next start (before, both were lost on
  restart). Invalid/unknown saved values are ignored.
- Ctrl+C while a command is running (e.g. a slow search) now prints
  `Cancelled` and returns to the prompt instead of quitting the app. Ctrl+C at
  an empty prompt (or EOF) still quits and saves the session.
- `f <n>` now toggles a favorite like `f` does: running it on an existing
  favorite removes it (it previously only ever added).
- The elapsed listening timer no longer counts time spent paused.
- Station names are no longer cut at `(` or ` - ` — "Radio City - Hindi" and
  "(90.4) Community FM" now display in full. Track titles containing `?` are
  shown instead of being hidden as URL fragments.
- A station is added to "recent" and saved as the session's last station only
  after VLC confirms playback. Dead stations and a station that was abandoned
  before it started are no longer remembered; stale `Playing` events from the
  previous stream are ignored.
- If the stream fails permanently while recording, the recorder is stopped and
  the recording state is cleared, so playback can be started again (before,
  `p <n>` was refused as if a recording were still running). A recorder in a
  VLC error state also clears the `REC` prompt badge.
- Removed the client-side station liveness probe. Streams that answer with
  legacy `ICY 200 OK` headers are no longer discarded, and category loading no
  longer waits for dozens of probe requests (Radio Browser's `hidebroken`
  check already filters dead stations).
- When no Radio Browser mirror is reachable, commands now report a connection
  failure instead of claiming there are no matching stations.
- Radio Browser mirrors are now discovered from the cluster's server list
  instead of a hardcoded trio (two of which no longer resolved), with the
  remaining mirrors used as a fallback when discovery fails.
- Terminal output strips C0/C1 control characters from station metadata, ICY
  titles, station info, and log output, preventing terminal escape injection.
- `record()` rejects output paths containing VLC `sout` delimiters or control
  characters, preventing option injection for non-CLI callers.
- `record` now transcodes to MP3 while capturing, so recordings are valid
  `.mp3` files for every stream codec — raw passthrough previously produced
  broken files from OGG/Opus/FLAC sources.
- Station badge colors are now stable across app restarts — CRC-32 of the
  station name replaces the per-process-salted built-in `hash()`.
- Replaced deprecated Pillow `Image.getdata()` usage in `_prep_image`
  (scheduled for removal in Pillow 14).

- Rebuilt `README.md` from the current implementation and test suite.
- Added dedicated architecture, command, configuration, development, and troubleshooting guides.
- Updated contributor guidance to match the actual Ruff-based toolchain and fake-VLC test strategy.
- Added security, support, and code-of-conduct documentation.
- Clarified that the artwork design record under `docs/superpowers/` is historical and that current source/tests are authoritative.

### Repository maintenance

- Standardized issue/PR documentation around the repository's actual Windows/Python workflow.

## [2.0]

### Changed

- Converted to `src/` package layout with `pyproject.toml`.
- Updated imports to use the `radio_ps` package prefix.

## [1.0]

### Added

- Initial Radio Browser integration.
- VLC-based audio playback.
- Rich terminal UI.
- 10-band equalizer.
- Station favorites and recent history.
