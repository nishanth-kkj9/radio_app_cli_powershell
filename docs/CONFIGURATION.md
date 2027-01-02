# Configuration reference

Most runtime tuning lives in `src/radio_ps/core/config.py`. User-facing configuration is intentionally small.

## Environment variables

### `RADIO_PS_DATA_DIR`

Overrides the default persistent data directory.

Default:

```text
%APPDATA%\PowerShellRadioPro
```

Example:

```powershell
$env:RADIO_PS_DATA_DIR = "D:\RadioData"
radio
```

Use this for portable setups, testing, or keeping recordings/cache away from the system profile.

### `RADIO_PS_ART`

Selects artwork rendering mode.

| Value | Behavior |
|---|---|
| `sextant` | Unicode sextant renderer; high-density terminal art |
| `sixel` | Sixel bitmap renderer when supported |
| `half` | Half-block compatibility renderer |
| anything else | Falls back to compatibility behavior |

### `NO_COLOR`

When set (any non-empty value, per https://no-color.org/), Rich drops all
colour and the Now Playing panel shows a plain text monogram instead of the
colour-only pixel art; sixel output is skipped. Output written to a pipe or
file (stdout is not a terminal) is always plain text with no ANSI escapes.

### `RADIO_PS_NO_CLICKS`

Set to `1` to stop the app from reporting play clicks to Radio Browser
(`/json/url/<stationuuid>`). By default each play is reported once; the click
count is what Radio Browser uses to rank the "Top" list.

```powershell
$env:RADIO_PS_NO_CLICKS = "1"
radio
```

Windows Terminal is recommended for the Unicode/truecolor experience. The launcher explicitly configures UTF-8 input and output.

## Network settings

Current source defaults:

| Setting | Value | Purpose |
|---|---:|---|
| `API_TIMEOUT` | 8 s | Per Radio Browser host request timeout |
| `MAX_RESULTS` | 30 | Maximum stations requested per query |
| `MAX_RESULTS_LARGE` | 100 | Per-query limit for `hindi` and `kannada` (their stations often lack the category word in the name) |
| `MAX_WORKERS` | 10 | Concurrent background fetch/preload workers |
| `CACHE_TTL` | 600 s | In-memory category cache freshness |
| `REFRESH_INTERVAL` | 600 s | Normal periodic refresh interval |

The service backs off after repeated refreshes with zero total live stations, up to one hour.

## Stream URL policy

The player does not accept arbitrary URL schemes. `ALLOWED_STREAM_SCHEMES` currently contains:

```text
http https rtsp rtp mms rtmp
```

This allowlist is applied before playback. Changing it is a security-sensitive source change and should be accompanied by tests and a clear rationale.

## VLC options

The application creates libVLC with:

```text
--no-video
--quiet
--network-caching=3000
--live-caching=3000
--file-caching=3000
--http-reconnect
--sout-mux-caching=3000
```

Per-media playback additionally applies network caching and HTTP reconnect options. These values are implementation settings, not command-line user preferences.

## Categories

The configured remote categories and their Radio Browser filters are maintained
in `config.py` (`CATEGORY_QUERIES`); queries are merged in order and deduplicated:

```text
top       → countrycode=IN, then no filter (most-clicked India first, then worldwide)
hindi     → language=hindi, then tag=bollywood       (100 per query, Indian first)
kannada   → language=kannada, then name=kannada      (100 per query, Indian first)
pop       → tag=pop
rock      → tag=rock, then tag=classic rock
jazz      → tag=jazz
classical → tag=classical
news      → tag=news
```

All category queries send `hidebroken=true` (Radio Browser's own liveness
check); the client never probes stream URLs.

Favorites and recent are local views and do not require API queries.

## Data layout

```text
%APPDATA%\PowerShellRadioPro\
├── favorites.json
├── recent.json
├── session.json      # volume, last station, EQ preset/custom bands, mute, buffer
├── history.json      # track titles heard at the prompt (max 200)
├── blocked.json      # blocked station uuids / URLs
├── history.txt       # prompt input history (prompt_toolkit)
├── radio_log.txt
├── recordings\
└── cache\
    ├── stations.json
    └── logos\
```

The logger rotates `radio_log.txt` at 2 MB and keeps three backups. Recent stations are capped at 20.

## Configuration precedence

1. Explicit environment variables.
2. Windows `%APPDATA%` when `RADIO_PS_DATA_DIR` is not set.
3. Source-level constants in `core/config.py` for network, cache, category, and VLC behavior.

There is currently no separate user configuration file. Avoid inventing one in documentation unless the implementation is added first.
