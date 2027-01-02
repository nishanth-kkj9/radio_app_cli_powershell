# Command reference

This page expands the quick reference in `README.md`. The command dispatcher in `ui/cli_ui.py` remains the source of truth.

## Playback

| Command | Behavior |
|---|---|
| `<number>` | Play that station from the current list |
| `p <number>` | Explicit form of station playback |
| `stop` | Stop the current stream |
| `pause`, `pp` | Toggle pause/resume |
| `n`, `next` | Advance to the next station, wrapping around |
| `b`, `prev` | Move to the previous station |
| `r`, `rand` | Choose a random station |
| `now` | Display the Now Playing panel, including ICY metadata when available |
| `info` | Display detailed station information such as URL, country, tags, bitrate, codec, and votes |
| `like` | Save the current track title, station and time to `history.json` |
| `copy` | Copy the current track title to the clipboard (UTF-16 via `clip.exe`, so Indic text survives) |
| `history [N]` | Show the last `N` (default 10) track titles heard |

Track titles are captured while the app is sitting at the prompt (the
now-playing bar polls VLC once a second); titles that arrive while a command
is running are not logged. Consecutive duplicates are skipped.

## Browse and search

| Command | Behavior |
|---|---|
| `s <query>` | Search Radio Browser by station name; `country:IN`, `lang:hindi`, `tag:news` add filters |
| `cat <name>` | Select a category by key |
| `cat <number>` | Select a category by displayed position |
| `cat favorites` | Show saved favorites |
| `cat recent` | Show recent stations |
| `ls` | Redraw the current station table |
| `]` | Next page of the station list |
| `[` | Previous page of the station list |
| `page <n>` | Jump to page `n` |
| `add <url> [name]` | Add your own station to the current list (`http`/`https`/`rtsp`/`rtmp`/`mms` only) |
| `export [filename]` | Write the current list to an M3U file in the data directory (default `stations.m3u`) |
| `import <path\|https-url>` | Import an M3U playlist from a file or https URL (512 KB limit); merges by URL |
| `lucky [tag]` | Play a random station (optionally by tag); retries up to 3 picks that fail to start |
| `block [n]` | Block the station by number (or the current one): hidden from categories, search and `lucky` |
| `blocked` | List blocked stations |
| `fav refresh` | Refresh favorite URLs by station ID; marks gone stations (never deletes) |
| `fav move <from> <to>` | Reorder favorites |
| `undo` | Restore the last removed/moved favorite |
| `unblock <n>` | Remove a blocked station |
| `sort name` | Alphabetical station sort |
| `sort bitrate` | Sort by bitrate |
| `sort votes` | Sort by vote count |
| `sort country` | Sort by country |

Configured remote categories are `top`, `hindi`, `kannada`, `pop`, `rock`, `jazz`, `classical`, and `news`. Favorites and recent are local collections.

Lists are paged at 20 stations per page (caption shows `Page 1/3 · 55 stations · jazz`). Station numbers stay global, so `p 55` works from any page; paging resets when the category, search or sort changes. Searches fetch up to 100 results.

## Favorites and audio

`f <n>` toggles the selected station in the favorites collection and persists the result to `favorites.json`.

```text
fav refresh              # look up saved stations by stationuuid; update moved URLs, mark gone ones
fav move <from> <to>     # reorder favorites (1-based positions)
undo                     # undo the last removed or reordered favorite
```

`fav refresh` never deletes a favorite: a station that no longer exists in
Radio Browser is kept and marked `gone`.

`v <0-100>` clamps the requested value to the player range and updates libVLC volume.

`v save` stores the current volume with the current favorite; playing that
station applies its saved volume without changing the global volume.
`v clear` removes the favorite's saved volume.

`m` toggles mute while retaining the configured volume for unmute.

See [Sleep timer](#sleep-timer) below for `sleep`.

`record [name] for <minutes>` records for a fixed time and stops itself;
playback keeps running.

`devices` lists libvlc's audio output devices and `device <n>` selects one
(`device default` resets to the system default). The choice is saved in
`session.json`, applied after `play()`, and falls back to the default when the
saved device is gone.

`buffer <1-30>` sets the network buffer in seconds (default 3) for streams that
stutter; it is stored in the session and applies from the next play.

## Equalizer

```text
eq                  # open/show the EQ panel
eq list             # list presets
eq jazz             # exact preset
eq bass             # unique partial match → Bass Boost
eq custom 1 2 3 4 5 6 7 8 9 10
eq none             # disable EQ
```

Custom mode requires exactly ten numeric gains in `-20..+20 dB`; out-of-range
or non-numeric values are rejected with an error (the current EQ is unchanged),
not silently clamped.

Presets:

- None
- Bass Boost
- Treble Boost
- Rock
- Pop
- Jazz
- Classical
- Dance
- Vocal Boost
- Flat
- Custom

## Recording

```text
record
record my_station
stoprec
```

Recordings are written under `%APPDATA%\PowerShellRadioPro\recordings\` by default. The implementation sanitizes the requested filename and uses a VLC transcoding chain to produce MP3 output.

**Record for personal use only.** The app records public radio streams for your
own listening; broadcasters' and rights holders' terms still apply. For
example, Prasar Bharati's site terms limit use of its material to personal or
educational purposes. Do not redistribute recordings commercially.

## Sleep timer

```text
sleep 30        # stop playback in 30 minutes (fades out over the last 10 s)
sleep 23:30     # stop at a clock time (tomorrow if it has already passed)
sleep off       # cancel the timer and restore full volume
sleep           # show the time left
```

Running `sleep <min>` or `sleep <HH:MM>` again replaces the current timer. The
timer keeps running while you switch stations and is cancelled when the
application shuts down.

## Cache and diagnostics

| Command | Purpose |
|---|---|
| `preload_status` | Show background preload state for configured categories |
| `refresh` | Force a category refresh instead of waiting for the periodic timer |
| `vlcinfo` | Print the loaded libVLC version |
| `datadir` | Print the resolved persistent-data directory |
| `log` | Show recent application log entries |
| `log 100` | Show a larger number of recent log lines |
| `clean`, `cls` | Clear the terminal and redraw the UI |
| `h` | Show the complete interactive help |
| `q` | Save session state and quit |

Pressing **Ctrl+C while a command is running** (for example a slow search)
prints `Cancelled` and returns to the prompt. Ctrl+C at an empty prompt, or
Ctrl+Z/EOF, quits and saves the session as usual.

## Prompt

In a real terminal the input line is handled by `prompt_toolkit`:

| Key | Behavior |
|---|---|
| `Tab` | Complete the command, then `cat <category>`, `eq <preset>`, `sort <key>` values |
| `↑` / `↓` | Walk through this input history (`history.txt` in the data directory) |
| (footer) | Live now-playing bar: station, track title, elapsed, volume, REC, sleep |

Messages printed from background threads (sleep timer, permanent stream
failure) are drawn above the prompt instead of corrupting the input line.
When stdin is not a terminal (pipes, Git Bash/mintty quirks) the prompt falls
back to plain `Console.input` without completion or history.

## Startup options

The Python entry point supports:

```powershell
python -m radio_ps
python -m radio_ps --category jazz
python -m radio_ps -c hindi
python -m radio_ps --check
python -m radio_ps --no-resume
python -m radio_ps --play "jazz" --duration 30   # play first match 30 min, then exit
python -m radio_ps --version
```

`--play "<search>"` plays the first station matching the search and exits
(after `--duration <minutes>`, or on Ctrl+C). `--duration` without `--play` is
an argument error.

On startup the last played station is resumed and announced
(`Resumed: <name>`). Pass `--no-resume` to *start without* resuming it.

The launcher adds equivalent convenience options:

```powershell
.\Start-Radio.ps1 -Help
.\Start-Radio.ps1 -Check
.\Start-Radio.ps1 -Category jazz
```
