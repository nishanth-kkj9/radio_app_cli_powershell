# PowerShell Radio Pro: Improvement Implementation Plan

> **For the coding agent (opencode).** Read this whole file and the repo's `AGENTS.md` before changing anything. If you have the superpowers skills `executing-plans` or `subagent-driven-development`, use them. Work task by task and tick the `- [ ]` boxes.

**Goal:** Fix the confirmed reliability bugs, then improve station discovery, the terminal UX and a small set of features, without adding bloat.

**Architecture:** Keep the current layout (`core/`, `services/`, `ui/`, `utils/`) and the Rich REPL. Do not rewrite it as a full-screen TUI. New logic goes in small new modules, not into `ui/cli_ui.py` (already 1423 lines).

**Tech stack:** Python 3.11+, python-vlc (libvlc), Rich, requests, Pillow, Radio Browser API. One proposed new dependency: prompt_toolkit (Task 14).

**Baseline:** commit `a749824` on `main`. Line numbers below refer to that commit and will drift as you edit, so search by function name.

---

## 0. How to work

1. One branch per stage (`stage-0-fixes`, `stage-1-radio-browser`, ...). One commit per task.
2. For each task: write the failing test, run it and see it fail, implement, run it and see it pass.
3. Gates before every commit:
   ```powershell
   ruff check src tests scripts
   pytest
   python scripts/selfcheck.py
   ```
4. Follow `AGENTS.md`: Ruff not Black, line length 100, keep the one-line table style, version only in `radio_ps.__version__`, never write state inside the repo (use the data dir).
5. Tests must never touch the network or real VLC. If you call a new libvlc API, extend the fakes in `tests/conftest.py`.
6. If you change behaviour, update `README.md`, `docs/COMMANDS.md`, the in-app `_show_help()` and `CHANGELOG.md` in the same commit.
7. **Stop after each stage.** Report what changed, the gate output, and what still needs a manual check on Windows. Wait for the owner before starting the next stage.
8. Never claim playback works from fake-VLC tests. Real playback needs the manual checks at the end of this file.

### Stage map (task numbers are not in running order)

| Stage                         | Tasks                                    |
| ----------------------------- | ---------------------------------------- |
| 0, reliability                | 1 to 9, then 24                          |
| 1, Radio Browser and playback | 10 to 12, then 26                        |
| 2, terminal UX                | 13, 14, spike A, 15, 16, then 25, 27, 28 |
| 3, features                   | 17 to 22, then 29 to 32                  |
| 4, cleanup and spikes         | 23, then spikes B to H                   |

Before starting any task, check "Changes to existing tasks" under **Second research round** for extra work on it.

### Decisions to confirm with the owner before the task that needs them

| #   | Decision                                                                                   | Recommended | Task |
| --- | ------------------------------------------------------------------------------------------ | ----------- | ---- |
| D1  | Remove the app's own station liveness probe and rely on Radio Browser's `hidebroken` check | Yes         | 3    |
| D2  | "Top" category = most-clicked in India first, then worldwide                               | Yes         | 11   |
| D3  | Add `prompt_toolkit` as a runtime dependency                                               | Yes         | 14   |

---

## 1. What was checked

The analysis ran on Linux with the repo's fake VLC module:

- `ruff check src tests scripts`: passed.
- `python scripts/selfcheck.py`: 80/80 passed.
- `pytest`: 126 passed, 2 failed, 79% total coverage. Both failures (`test_find_vlc_dir_uses_registry_install`, `test_find_vlc_dir_uses_path_entry`) are expected off Windows, because `find_vlc_dir()` returns `None` there.
- **Not checked:** real Windows, real audio playback, `Start-Radio.ps1` execution.
- Other apps were studied from their docs, issues and reviews. None was installed or run.

### Confirmed problems (each reproduced with a probe script)

| ID  | Problem                                                                                                                                                   | Where                                 | Task |
| --- | --------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------- | ---- |
| B1  | 2 of the 3 hardcoded API mirrors (`fr1`, `nl1`) fail DNS resolution (checked 2026-12-31). Only `de1` works, so there is effectively no failover.          | `core/api.py:16`                      | 1    |
| B2  | With every mirror down, `s jazz` says "No results for 'jazz'" instead of a connection error.                                                              | `core/api.py:109`, `ui/cli_ui.py:814` | 2    |
| B3  | A stream that answers `ICY 200 OK` (old SHOUTcast style) is marked dead and hidden.                                                                       | `services/station_service.py:137`     | 3    |
| B4  | After a permanent stream failure while recording, the UI still thinks it is recording and refuses `p 1`.                                                  | `ui/cli_ui.py:1396`                   | 4    |
| B5  | On startup the last station starts playing with no message.                                                                                               | `ui/cli_ui.py:249`                    | 5    |
| B6  | A dead station is saved to "recent" and to the session before playback is confirmed.                                                                      | `ui/cli_ui.py:523`                    | 6    |
| B7  | `_clean_name` cuts real names: "Radio City - Hindi" and "Radio City - Tamil" both show as "Radio City"; "(90.4) Community FM" shows as "Unknown Station". | `ui/cli_ui.py:121`                    | 7    |
| B8  | A song title containing `?` is hidden.                                                                                                                    | `ui/cli_ui.py:574`                    | 7    |
| B9  | Elapsed time includes time spent paused.                                                                                                                  | `ui/cli_ui.py:557`                    | 8    |
| B10 | `f <n>` never removes a favorite, although README and `docs/COMMANDS.md` say it toggles.                                                                  | `ui/cli_ui.py:940`                    | 9    |
| B11 | Only the first 40 stations are listed, with no paging.                                                                                                    | `ui/cli_ui.py:439`                    | 12   |
| B12 | EQ and mute are lost on restart.                                                                                                                          | `ui/cli_ui.py:283`                    | 16   |
| B13 | Ctrl+C during a search quits the whole app.                                                                                                               | `ui/cli_ui.py:673`                    | 24   |
| B14 | Colour and control codes are written even when output is a pipe, because of `force_terminal=True`.                                                        | `ui/cli_ui.py`, `RadioCLI.__init__`   | 25   |

### Gaps found by reading the code and querying the API

- `_map_station` drops `stationuuid`, `countrycode`, `language` and `homepage`, and the app never reports plays to Radio Browser. The API's how-to asks clients to do both.
- Every category is a **name** search. "Top Charts" means "names containing `top hits` or `india`", not a chart. Live queries returned a Colombian station (its name contains "Indias") and a 22 kbps Malaysian one for `name=india`.
- A `name=kannada` search misses Kannada-language stations that `language=kannada` finds (for example Oye Radio and Shaiva Lahari).
- Background messages (sleep timer, permanent failure) print from another thread over the input prompt.
- The "now playing" panel is static: the track title does not update until you type `now`.

---

## 2. Review focus

Inputs most likely to break things. Each has a test in the task named.

1. No internet at startup and no cache: no crash, favorites still usable (Task 2).
2. Indic, CJK or emoji station names and titles: table and toolbar stay aligned (Tasks 13, 15).
3. Switching station before the previous one starts: only the station that really played is saved (Task 6).
4. Hand-edited or corrupt `history.json` / `blocked.json`: recover with a warning, never crash (Tasks 18, 21).
5. Not a real terminal (piped input, Git Bash/mintty): input still works (Task 14).

---

## Stage 0: Reliability fixes

### Task 1: Discover API mirrors instead of hardcoding them (B1)

**Files:** modify `core/api.py`, `main.py` (`_probe_api`), `scripts/selfcheck.py` (line 179 asserts `len(API_HOSTS) == 3`), `tests/conftest.py`, `tests/test_unit.py`.

**Interfaces (produces):**

- `FALLBACK_HOSTS: list[str]` = `https://de1.api.radio-browser.info`, `https://fi1.api.radio-browser.info`, `https://at1.api.radio-browser.info`
- `get_api_hosts(force: bool = False) -> list[str]`: thread-safe, cached per process.

Fetch `https://all.api.radio-browser.info/json/servers` (timeout `(4, 4)`), and take each record's `name`. **The live reply is inconsistent:** on 2026-12-31 it listed `de1.api.radio-browser.info` and `fi1.api.radio-browser.info` in full but `at1` as a bare label. So expand a bare label (`[a-z0-9-]+`) to `<label>.api.radio-browser.info`, accept full names only if they end `.api.radio-browser.info`, drop anything else, deduplicate, shuffle. Any error or empty result returns a shuffled copy of `FALLBACK_HOSTS`. `_get` and `_probe_api` use `get_api_hosts()`.

- [x] Add an autouse fixture in `conftest.py` so no test performs real discovery.
- [x] Tests:
  - `test_discovery_keeps_only_radio_browser_hosts`: payload names `fi1.api.radio-browser.info`, `at1` and `evil.example` give exactly the fi1 and at1 HTTPS hosts (compare as a set).
  - `test_discovery_failure_uses_fallback`: the session raises, and `set(result) == set(FALLBACK_HOSTS)`.
- [x] Implement, update every reference to `API_HOSTS` (`main.py`, `scripts/selfcheck.py`, `tests/test_unit.py`), run the gates, commit.

### Task 2: Say "can't reach Radio Browser" when that is the problem (B2)

**Files:** modify `core/api.py`, `tests/test_unit.py`, `tests/test_cli.py`.

**Interfaces:** `class RadioBrowserError(RuntimeError)`. `_get` raises it when every mirror fails. `fetch_stations` lets it propagate (its broad `except` must not swallow it). An empty list now means "no matches" only.

`_cmd_search` already prints "Search failed", but that path cannot run today because `fetch_stations` never raises. `_fetch_fresh` already catches per query, so cached categories keep working.

- [x] Tests:
  - `fetch_stations("q")` raises `RadioBrowserError` when the session always raises.
  - Dispatching `s jazz` with the real `fetch_stations` and a failing session prints "Search failed" and not "No results".
  - `fetch_category("jazz", use_cache=False)` returns `[]` without raising.
  - With the same failing session and an empty cache, `cat jazz` and then `cat favorites` both run, and a saved favorite is listed.
- [x] Implement, run the gates, commit.

### Task 3: Remove the client-side liveness probe (B3, decision D1)

**Why:** The app already sends `hidebroken=true`, and Radio Browser checks streams from several countries (`lastcheckok`). The extra probe drops playable-looking ICY streams and makes category loading wait up to 90 seconds in the worst case.

**Files:** modify `services/station_service.py`, `services/__init__.py`, `core/config.py`, `core/__init__.py`, `docs/CONFIGURATION.md` (line 46), `docs/ARCHITECTURE.md`, `scripts/selfcheck.py` (lines 56 and 242, and the `_fetch_fresh` stub), `tests/test_unit.py`.

**Interfaces:** delete `is_station_alive`, `filter_alive_stations`, `ALIVE_TIMEOUT`, `ALIVE_CHECK_TIMEOUT`. New signatures: `_fetch_fresh(category: str) -> list[dict]`, `fetch_category(category: str, use_cache: bool = True) -> list[dict]`. Keep `_run_on_daemons`.

- [x] Test `test_category_load_does_not_probe_streams`: patch `requests.Session.get` to raise, stub the station fetch to return one station, and assert `fetch_category` returns it.
- [x] Delete the tests that only cover the removed functions. Update the `_fetch_fresh` stubs to one argument.
- [x] Implement, run the gates, commit.
- [x] Implement, run the gates, commit.
- [ ] Manual: check that VLC actually plays an ICY-style stream. This was not tested.

### Task 4: Keep recording state truthful (B4)

**Files:** modify `core/player.py`, `ui/cli_ui.py`, `tests/test_cli.py`.

**Interfaces:** `RadioPlayer.recording_failed() -> bool`: true when a recorder exists and its state is in `_ERROR_STATES`.

`_on_permanent_failure` must stop the recorder, clear `_recording`, `_recording_path` and `_start_time`, and print where the partial file was saved (or that nothing was captured). Put that in one helper, `_end_recording() -> str | None`, and use it from `stop`, the sleep timer and this path. Before drawing the prompt, if `_recording` and `recording_failed()`, call it and print a warning.

- [x] Tests: permanent failure while recording gives `_recording is False` and `p 1` plays again; a recorder in `State.Error` clears the REC badge.
- [x] Implement, run the gates, commit.

### Task 5: Announce session resume and allow turning it off (B5)

**Files:** modify `ui/cli_ui.py`, `main.py`, `tests/test_cli.py`.

**Interfaces:** `RadioCLI.run(start_category: str | None = None, resume: bool = True)`; new flag `--no-resume`.

After a successful resume print `Resumed: <name>  (type 'stop' to stop)`.

- [x] Tests: the output contains "Resumed: A"; with `resume=False`, `_player.get_current_url() is None`.
- [x] Implement, run the gates, commit.

### Task 6: Save recent and session only after playback starts (B6)

**Files:** modify `core/player.py`, `ui/cli_ui.py`, `tests/conftest.py`, `tests/test_cli.py`.

**Interfaces:** `RadioPlayer(on_permanent_failure=None, on_playing: Callable[[str], None] | None = None)`. `_on_vlc_playing` calls `on_playing(url)`. `RadioCLI._on_playing(url: str) -> None` adds to recent and saves the session only when `url` matches `_last_station`. A new `_confirmed_station` (initialised from the loaded session) is what `_save_session` writes.

This callback runs on a VLC thread: do not call libvlc from inside it.

Order matters: the event can arrive before `play()` returns (the fake below fires it synchronously). In `_play_station` and `_resume_session`, set `_last_station` **before** calling `play()`, and restore the previous value if `play()` returns `False`.

- [x] Extend the fake event manager to store callbacks; the fake `play()` fires `MediaPlayerPlaying`.
- [x] Tests: a station whose player never fires the event is absent from recent and from the session, also after `_shutdown()`; an event for an older URL is ignored; `test_station_autosaved_without_shutdown` still passes.
- [x] Implement, run the gates, commit.

### Task 7: Stop mangling names and titles (B7, B8)

**Files:** modify `ui/cli_ui.py`, `scripts/selfcheck.py` (the `_clean_name basics` check expects the old cutting), `tests/test_cli.py`.

**Interfaces:**

- `_clean_name(name: str) -> str`: strip control characters, collapse whitespace, strip leading/trailing `-`; empty gives "Unknown Station". No cutting at `(` or `-`.
- `_display_title(raw: str, url: str) -> str`: return `""` if `raw` is empty, equals the URL's basename, or has no spaces and looks like a file or query string (contains `?` or `=`, or ends `.m3u8 .mp3 .aac .pls`). Otherwise return `raw`.

- [x] Tests:
  - "Radio City - Hindi", "(90.4) Community FM" and "Mirchi (Kannada)" are returned unchanged.
  - `_display_title("Band - Where Are You?", "http://a/s")` returns the title.
  - `_display_title("listen.mp3?sid=1", "http://x/listen.mp3?sid=1") == ""`.
- [x] Implement, run the gates, commit.

### Task 8: Count only listening time (B9)

**Files:** modify `ui/cli_ui.py`, `tests/test_cli.py`.

**Interfaces:** `RadioCLI._elapsed() -> int`. Track `_paused_at`; on resume move `_start_time` forward by the paused duration. Reset both on play and stop.

- [x] Test with a patched `time.time`: play at t=0, pause at t=10, resume at t=310, read at t=315; `_elapsed() == 15`.
- [x] Implement, run the gates, commit.

### Task 9: Make `f <n>` toggle (B10)

**Files:** modify `ui/cli_ui.py`, `tests/test_cli.py`.

**Interfaces:** `_toggle_station_fav(s: dict) -> None`, used by both `f` and `f <n>`.

- [x] Test: `f 1` twice leaves zero favorites and prints "Removed from favorites".
- [x] Implement, fix the help text for `f <n>`, run the gates, commit.

---

## Stage 1: Use Radio Browser properly

### Task 10: Keep station IDs and report plays

**Files:** modify `core/api.py`, `utils/storage.py` (`_TEXT_FIELDS`), `ui/cli_ui.py`, tests.

**Interfaces:**

- `_map_station` also returns `stationuuid`, `countrycode`, `language`, `homepage` (strings).
- `register_click(stationuuid: str) -> None`: GET `/json/url/{stationuuid}`; do nothing unless the value is a 36-character UUID; never raise. The reply is an object, so do not route it through `_get`.

Call it on a daemon thread from `_on_playing`, once per user-initiated play (not again on reconnect). Old saved records without these keys must still load unchanged.

- [x] Tests: a bad UUID makes no request; a good one requests `/json/url/<uuid>`; two playing events for one play register once.
- [x] Implement, run the gates, commit.

### Task 11: Real charts, language and tag queries (decision D2)

**Files:** modify `core/api.py`, `core/config.py`, `core/__init__.py`, `services/station_service.py`, `tests/`, `scripts/selfcheck.py`.

**Interfaces:**

- `search_stations(*, name: str = "", language: str = "", tag: str = "", countrycode: str = "", order: str = "clickcount", limit: int = 30) -> list[dict]`: omit empty parameters; always `hidebroken=true`; `reverse=true` unless `order == "random"`.
- `fetch_stations(query, limit=30)` becomes `search_stations(name=query, limit=limit)`.
- Replace `QUERY_MAP` with `CATEGORY_QUERIES: dict[str, list[dict[str, str]]]`:

| Category                      | Queries, merged in this order      |
| ----------------------------- | ---------------------------------- |
| top                           | `countrycode=IN`, then no filter   |
| hindi                         | `language=hindi`, `tag=bollywood`  |
| kannada                       | `language=kannada`, `name=kannada` |
| pop / jazz / classical / news | `tag=<category>`                   |
| rock                          | `tag=rock`, `tag=classic rock`     |

Deduplicate by `stationuuid`, falling back to URL.

`station_service` will call `search_stations`, so update the stubs in the tests and `selfcheck.py` that patch `ss_mod.fetch_stations`. Otherwise they will silently reach the network.

- [x] Tests: loading "kannada" requests both queries; a station returned by both appears once.
- [x] Implement, run the gates, commit.

### Task 12: Paging (B11)

**Files:** modify `ui/cli_ui.py`, tests.

**Interfaces:** `PAGE_SIZE = 20`; `self._page: int`; commands `]` (next page), `[` (previous), `page <n>`. Station numbers stay global, so `p 55` works from any page. Reset to page 1 on category change, search and sort. Caption: `Page 1/3 · 55 stations · jazz`. Raise the search limit to 100.

- [x] Tests: 55 stations show "Page 1/3"; after `]` row 21 is visible; `p 55` plays station 55; `]` on the last page stays there.
- [x] Implement, add the commands to help, run the gates, commit.

---

## Stage 2: Terminal UX

### Task 13: Honest quality column and width-safe truncation

**Files:** modify `ui/cli_ui.py`, `scripts/selfcheck.py`, `tests/test_cli.py`.

**Interfaces:**

- `_quality_badge(bitrate: int, codec: str = "") -> str`: show real values such as `128k MP3` (not "HD" for 128 kbps). Keep the colour tiers (`>=256` bold green, `>=128` green, otherwise dim) and `—` for unknown. Omit codec `UNKNOWN`.
- `_truncate` measures terminal cells (`rich.cells.cell_len`), not characters.

- [x] Tests: `_quality_badge(128, "MP3")` contains "128k" and "MP3"; `cell_len(_truncate("日本" * 20, 10)) <= 10`; a Kannada name renders in the table without error.
- [x] Implement, run the gates, commit.

### Task 14: Tab completion, history and a prompt that background messages cannot break (decision D3)

**Files:** create `ui/prompt.py` and `tests/test_prompt.py`; modify `ui/cli_ui.py` (`_prompt`, `_cmd_loop`), `pyproject.toml`, `requirements.txt` (pin `prompt_toolkit==3.0.53` and `wcwidth`), `main.py` (dependency check list), `Start-Radio.ps1` (add `prompt_toolkit` to the probed `$mods`, or existing installs will not get it).

**Interfaces:**

- `class CommandCompleter(prompt_toolkit.completion.Completer)`: first word = command names; after `cat` = category keys; after `eq` = preset names; after `sort` = sort keys.
- `make_reader(app: RadioCLI) -> Callable[[], str]`: uses `PromptSession` with `FileHistory` in the data dir. Falls back to `app._console.input` when `sys.stdin.isatty()` is false or the session cannot be created.

Wrap only the `prompt()` call in `patch_stdout(raw=True)`, so messages from other threads draw above the prompt and normal command output is untouched. Render the Rich prompt markup to ANSI with `console.capture()` and pass it as `ANSI(...)`.

- [x] Tests: completing `ca` offers `cat`; `cat ja` offers `jazz`; a non-TTY uses the fallback.
- [x] Implement, run the gates, commit.
- [ ] Manual: check in Windows Terminal and in classic PowerShell 5.1 console, including sixel mode.

### Task 15: Live now-playing bar

**Files:** modify `ui/prompt.py`, `ui/cli_ui.py`, tests.

**Interfaces:** `RadioCLI._toolbar_text() -> str`, for example `▶ Jazz FM · ♪ Track title · 12:03 · vol 70 · ● REC · ☾ 14m`. Empty when nothing is playing. Pass it as `bottom_toolbar` with `refresh_interval=1.0`. Strip control characters and truncate to the console width by cells. Polling `get_current_metadata()` once a second is enough; no new VLC events are needed.

- [x] Tests: when the fake metadata title changes, the next call shows the new title; a long CJK title fits the width.
- [x] Implement, run the gates, commit.
- [ ] Manual: confirm titles change on a real stream that sends ICY metadata.

### Task 16: Remember EQ and mute (B12)

**Files:** modify `utils/storage.py`, `ui/cli_ui.py`, `core/equalizer.py`, tests.

**Interfaces:** `Equalizer.get_custom_bands() -> list[float]`; `save_session(volume, last_station, *, eq_preset: str = "None", eq_custom: list[float] | None = None, muted: bool = False) -> bool`. `load_session()` includes these keys only when present and valid, so the existing equality tests keep passing. Unknown preset or a list that is not 10 numbers is ignored.

- [x] Test: set `eq rock` and `m`, shut down, start a new `RadioCLI`; preset is "Rock", EQ is enabled, player is muted.
- [x] Implement, save on `eq` and `m` as well as on exit, run the gates, commit.

---

## Stage 3: Features borrowed from similar apps

Ideas come from [tera](https://github.com/shinokada/tera), [radio-active](https://github.com/dpnkrpl/radio-active), [PyRadio](https://github.com/coderholic/pyradio) and [halpradio](https://github.com/halpworld/halpradio). Borrow the behaviour, do not copy their code.

### Task 17: Search filters

**Files:** modify `ui/cli_ui.py`, `tests/`, `tests/conftest.py` (stub `search_stations` in the `cli` fixture).

**Interfaces:** `parse_search(args: list[str]) -> dict[str, str]`. `s jazz country:IN lang:hindi tag:news` gives `{"name": "jazz", "countrycode": "IN", "language": "hindi", "tag": "news"}`. Unknown `key:value` words stay part of the name.

- [x] Tests: the example above; `s Radio 1: Hits` keeps the colon word in the name.
- [x] Implement with `search_stations`, run the gates, commit.

### Task 18: Track history

**Files:** modify `utils/storage.py`, `ui/cli_ui.py`, tests.

**Interfaces:** `load_history() -> list[dict]`, `save_history(items) -> bool` (max 200, records `{"time", "station", "title"}`), `RadioCLI._record_track(station: str, title: str) -> None` (skip empty and consecutive duplicates), command `history [N]`. Feed it from the toolbar poll. Document that titles are captured only while the app is at the prompt.

- [x] Tests: the same title twice stores one record; a corrupt `history.json` gives `[]` and a recovery warning.
- [x] Implement, run the gates, commit.

### Task 19: Add your own station, and M3U export/import

**Files:** create `utils/m3u.py`, `tests/test_m3u.py`; modify `ui/cli_ui.py`.

**Interfaces:** `dump_m3u(stations: list[dict]) -> str`; `parse_m3u(text: str) -> list[dict]` (keeps only URLs passing `is_safe_url`). Commands: `add <url> [name]`, `export [filename]` (writes into the data dir), `import <path>`. Import merges by URL.

- [x] Tests: round trip keeps names and URLs; a `javascript:` entry is dropped; a newline in a name cannot create a second entry.
- [x] Implement, run the gates, commit.

### Task 20: Better sleep timer

**Files:** modify `core/player.py`, `ui/cli_ui.py`, tests.

**Interfaces:** `RadioPlayer.set_fade(factor: float) -> None` sets audible volume to `volume * factor` without changing the saved volume. Commands: `sleep <min>`, `sleep off`, `sleep` (show time left). Fade over the last 10 seconds. Wait with `cancel.wait(...)`, not `time.sleep(60)`.

- [x] Tests: `sleep off` cancels; after the timer fires, `get_volume()` and the saved volume are unchanged.
- [x] Implement, run the gates, commit.

### Task 21: Block list and "lucky"

**Files:** modify `utils/storage.py`, `ui/cli_ui.py`, tests.

**Interfaces:** `load_blocked()/save_blocked()` in `blocked.json`, keyed by `stationuuid` or URL. Commands: `block [n]`, `blocked`, `unblock <n>`, `lucky [tag]` (play one result of `search_stations(tag=tag, order="random")`). Blocked stations never appear in categories, search or lucky.

- [x] Tests: a blocked station is filtered after reload; `lucky` skips it; a corrupt file recovers.
- [x] Implement, run the gates, commit.

### Task 22: Timed recording and one-shot play

**Files:** modify `ui/cli_ui.py`, `main.py`, tests.

**Interfaces:** `record [name] for <minutes>` stops the recording automatically and leaves playback running. `radio --play "<search>" [--duration <minutes>]` plays the first match and exits after the duration (or on Ctrl+C).

- [x] Tests: `record show for 1` with a patched wait ends the recording; `--duration` without `--play` is an argument error.
- [x] Implement, run the gates, commit.

---

## Stage 4: Cleanup

### Task 23: Documentation, launcher and tests

- [x] `README.md`: it looks like two versions were merged. Keep one of each highlights list, requirements table and command table; fix the split sections.
- [x] Python version: `README.md` lines 5 and 33 and `docs/DEVELOPMENT.md` line 6 say 3.9; `pyproject.toml` requires 3.11.
- [x] `docs/DEVELOPMENT.md` CI section: CI runs 3.11 and 3.15 and has a `vlc-smoke` job that installs VLC.
- [x] `docs/ARCHITECTURE.md` line 119: the code uses its own daemon threads, not `ThreadPoolExecutor`.
- [x] `README.md` "Why libVLC?": recording uses a separate VLC instance and a second connection.
- [x] `eq custom` out-of-range values are rejected, not clamped (`README.md`, `docs/COMMANDS.md` line 55).
- [x] `CONTRIBUTING.md`: `.\.Start-Radio.ps1` should be `.\Start-Radio.ps1`.
- [x] `Start-Radio.ps1`: it runs `pip install` into whichever Python it finds. Ask first, and offer to create `.venv`.
- [x] The two VLC locator tests: patch `sys.platform` to `"win32"` in them, or skip off Windows.

---

## Second research round: what to add

From a wider review of terminal and GUI radio apps, their users' requests, Windows APIs and live station data. Do these in the stage shown, not after everything else.

### Changes to existing tasks

| Task | Also do this                                                                                                                                                                                                                                                                                                                                                                                                          |
| ---- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 10   | Setting `RADIO_PS_NO_CLICKS=1` turns click reporting off.                                                                                                                                                                                                                                                                                                                                                             |
| 11   | Fetch up to 100 per query for `hindi` and `kannada` (Kannada had 38 working entries, above today's limit of 30). In merged results put `countrycode == "IN"` first for these two. Also drop copies with the same normalised URL (lower-case host, port and path; ignore scheme and a trailing `/` or `;`), preferring https. Keep the query string if it is what tells two stations apart. Do not drop by name alone. |
| 13   | Treat bitrate `0` or above `320` as unknown. Show codec `AAC,H.264` as `AAC`. Never filter out HLS, http or unknown bitrate: over half of Kannada entries are HLS.                                                                                                                                                                                                                                                    |
| 18   | `like` saves the current title, station and time. `copy` puts the title on the clipboard (`clip.exe` with UTF-16 input, so Indic text survives).                                                                                                                                                                                                                                                                      |
| 19   | `import` also accepts an https URL (size limit 512 KB, same URL safety check).                                                                                                                                                                                                                                                                                                                                        |
| 20   | `sleep 23:30` stops at a clock time and shows it. Add a test that the timer survives `n` and `b`.                                                                                                                                                                                                                                                                                                                     |
| 21   | If the `lucky` pick fails to start, try another (at most 3).                                                                                                                                                                                                                                                                                                                                                          |
| 23   | Add a "record for personal use only" note. Prasar Bharati's site terms limit use of its material to personal or educational purposes.                                                                                                                                                                                                                                                                                 |

### Task 24 (Stage 0): Ctrl+C cancels, it does not quit (B13)

**Files:** modify `ui/cli_ui.py` (`_cmd_loop`), `tests/test_cli.py`.

Ctrl+C while a command runs prints "Cancelled" and returns to the prompt. Ctrl+C at an empty prompt, or Ctrl+Z/EOF, still quits and saves.

- [x] Test: `fetch_stations` raises `KeyboardInterrupt` on `s jazz`; the next typed command still runs.
- [x] Implement, run the gates, commit.

### Task 25 (Stage 2): Respect pipes and `NO_COLOR` (B14)

**Files:** modify `ui/cli_ui.py`, `ui/art.py`, tests.

- Force terminal mode only when `sys.stdout.isatty()`. Keep a way for tests to force it.
- Rich already drops colour when `NO_COLOR` is set. The block art is drawn with colour alone, so by reading `ui/art.py` it would become a flat block: with `NO_COLOR`, show a text monogram or no art, and skip sixel.

- [x] Tests: output to a non-terminal contains no `\x1b`; with `NO_COLOR=1` the now-playing panel has no `▀` or sextant characters.
- [x] Implement, run the gates, commit.

### Task 26 (Stage 1): Do not give up on a stream that was working

Players that stop retrying are a repeated complaint. Today the app gives up after 5 attempts, about a minute of waiting.

**Files:** modify `core/player.py`, `core/config.py`, tests.

**Interfaces:** `SLOW_RETRY_SECONDS = 60`, `SLOW_RETRY_LIMIT = 30`. If the current stream had reached Playing, continue with slow retries after `MAX_RECONNECT` and show state "reconnecting". A stream that never played fails as it does now. `on_permanent_failure` fires only when retries are used up.

Wait in slices of at most 1 second and leave as soon as `_monitor_gen` changes. A 60 second sleep while holding `_reconnect_lock` would block recovery for the next station. Check the existing reconnect-delay test.

- [x] Tests: a previously playing stream gets a sixth attempt; `stop` or `p 2` during a slow wait cancels it at once.
- [x] Implement, run the gates, commit.

### Task 27 (Stage 2): Buffer setting for stuttering streams

**Files:** modify `core/player.py`, `core/config.py`, `ui/cli_ui.py`, `utils/storage.py`, tests.

**Interfaces:** `RadioPlayer.set_buffer(seconds: int) -> None` (1 to 30, default 3), used for `:network-caching` on play and reconnect; command `buffer <seconds>`; saved in the session. Applies from the next play.

- [x] Tests: `buffer 10` gives `:network-caching=10000` on the next media; out-of-range values are rejected. Extend `_FakeMedia.add_option` to record options.
- [x] Implement, run the gates, commit.

### Task 28 (Stage 2): First-run hints and "did you mean"

**Files:** modify `ui/cli_ui.py`, tests.

The startup hints omit `cat`, which is the way to Hindi and Kannada. Add `cat hindi`, `v` and `stop`. For an unknown command, suggest the closest one with `difflib.get_close_matches`.

- [x] Tests: the banner contains "cat"; `serach jazz` suggests `s`, and `stpo` suggests `stop`.
- [x] Implement, run the gates, commit.

### Task 29 (Stage 3): Keep the PC awake while playing

**Files:** create `utils/power.py`, `tests/test_power.py`; modify `ui/cli_ui.py`.

**Interfaces:** `keep_awake(on: bool) -> None`, using `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` through `ctypes`; does nothing off Windows. The call is tied to a thread, so make all calls from one dedicated long-lived thread. Release on stop, pause, failure and exit.

- [x] Tests with a fake `ctypes` function: on and off send the right flags; off Windows nothing is called.
- [x] Implement, run the gates, commit. Manual: check with `powercfg /requests` (needs an admin console).

### Task 30 (Stage 3): Repair and order favorites

**Files:** modify `core/api.py`, `ui/cli_ui.py`, tests. Needs Task 10.

**Interfaces:** `stations_by_uuid(uuids: list[str]) -> list[dict]` (GET `/json/stations/byuuid?uuids=a,b`); commands `fav refresh` (update stream URLs, mark entries that are gone, never delete them), `fav move <from> <to>`, `undo` (restore the last removed favorite).

- [x] Tests: a changed URL is updated; a missing station is kept and marked; `undo` restores the position.
- [x] Implement, run the gates, commit.

### Task 31 (Stage 3): Volume per station

**Files:** modify `ui/cli_ui.py`, `utils/storage.py`, tests.

`v save` stores the volume with the favorite; `v clear` removes it. Playing that station applies it without changing the global volume.

- [x] Tests: saved volume applies on play; the next station uses the global volume.
- [x] Implement, run the gates, commit.

### Task 32 (Stage 3): Choose the output device

**Files:** modify `core/player.py`, `ui/cli_ui.py`, `utils/storage.py`, `tests/conftest.py`.

Commands `devices` and `device <n>`, using libvlc's output-device list and set calls. Save the choice, apply it after `play()`, and fall back to the default if the device is gone. Check the python-vlc signatures before writing the fake.

- [x] Tests: selection is applied after play; a missing saved device does not raise.
- [x] Implement, run the gates, commit. Manual: switch between speakers and headphones.

### Stage 4 spikes: prove it first, then ask the owner

Each spike is a short throwaway script and a written answer. No feature code until the owner agrees.

| Spike                                 | Question                                                                        | What is known                                                                                             |
| ------------------------------------- | ------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| A. Titles over HTTPS                  | Does VLC 3 deliver song titles from https streams? **Run this before Task 15.** | Unverified doubt. Task 15, 18 and notifications depend on titles.                                         |
| B. Non-UTF-8 titles                   | Do Indian stations send titles VLC cannot read?                                 | PyRadio's docs say VLC returns "(null)" for these.                                                        |
| C. `.pls` / `.m3u` URLs               | Does the plain `MediaPlayer` follow them?                                       | Probably not (inference). Parsing them in Python is the simple fix.                                       |
| D. Media keys                         | Does `RegisterHotKey` work from the console app? Make it opt-in.                | `ctypes` only, needs its own message-loop thread, fails if another app owns the key.                      |
| E. Notifications                      | Toast on title change, opt-in.                                                  | `Windows-Toasts` 1.4.0.                                                                                   |
| F. Record without a second connection | Is it worth it?                                                                 | libvlc 3 has no record toggle. `sout=duplicate` restarts the stream; an own stream reader is 3 to 5 days. |
| G. Wake-up alarm                      | `alarm 07:00 <station>` while the app is running.                               | Users of several radio apps ask for it. Needs Task 29.                                                    |
| H. Install without git                | `pipx`, later winget or Scoop that depend on VLC.                               | Do not bundle VLC without checking plugin licences.                                                       |

### Station data, measured on 2027-01-01 (working stations only)

|                 | Hindi | Kannada | All of India |
| --------------- | ----- | ------- | ------------ |
| Entries         | 451   | 38      | 1118         |
| HLS             | 21%   | 53%     | 28%          |
| Bitrate unknown | 22%   | 42%     | 25%          |

- 27 of the 38 Kannada entries have neither "kannada" nor "karnataka" in the name, so today's name search misses them.
- 23% of India's entries have no language set, so `language=hindi` alone misses some popular Hindi stations.
- **Owner action:** listen through the Kannada list once and favorite the good ones. A shipped starter list should only contain stations you have heard play.

---

## Manual checks on Windows (owner, or agent with real VLC)

- [ ] `python -m radio_ps --check --online` passes.
- [ ] Play 10 stations across categories, including an AAC and an HLS one.
- [ ] Play an `ICY 200 OK` stream (after Task 3).
- [ ] Check song titles on one https station and one Hindi or Kannada station (spikes A and B).
- [ ] Pause, mute, EQ, volume, then restart: state is restored.
- [ ] Record one minute, stop, and play the MP3.
- [ ] Disconnect the network during playback: reconnect messages appear and the prompt stays usable.

## Out of scope

Leave these out unless the owner asks: AI DJ, animated visualizers, games, world map, chat or party features, a full-screen TUI rewrite, web or phone remote, system tray, song recognition, scrobbling, cover art or lyrics services, accounts or cloud sync.

**Later, not planned:** screen-reader friendly `--plain` mode (the most discussed open PyRadio request seen), `vote`, listening statistics, loudness normalisation.

## Sources

- Radio Browser client how-to: https://api.radio-browser.info/howto
- Radio Browser API reference: https://de1.api.radio-browser.info/
- Live server list: https://de1.api.radio-browser.info/json/servers
- prompt_toolkit docs (toolbar, completion, `patch_stdout`): https://python-prompt-toolkit.readthedocs.io/en/3.0.52/
- tera: https://github.com/shinokada/tera
- radio-active: https://github.com/dpnkrpl/radio-active
- PyRadio: https://github.com/coderholic/pyradio
- halpradio: https://github.com/halpworld/halpradio
- Second round:
  - PyRadio docs and issues: https://github.com/coderholic/pyradio/issues
  - radio-active issues: https://github.com/dpnkrpl/radio-active/issues
  - RadioDroid issues: https://github.com/segler-alex/RadioDroid/issues
  - RadioDroid fork: https://github.com/xueshi86/RadioDroid
  - Goodvibes guide: https://goodvibes.readthedocs.io/en/stable/user-guide.html
  - NewsOnAir app reviews: https://play.google.com/store/apps/details?id=com.parsarbharti.airnews&gl=IN
  - no-color.org and https://clig.dev/
  - SetThreadExecutionState: https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-setthreadexecutionstate
  - Windows-Toasts: https://pypi.org/project/Windows-Toasts/
  - Prasar Bharati copyright policy: https://prasarbharati.gov.in/en/copyright-policy
