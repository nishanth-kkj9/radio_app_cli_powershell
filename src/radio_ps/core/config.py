"""
core/config.py — PowerShell Radio Pro configuration
Windows-native build: python-vlc / libvlc, no WSL2, no cava.
"""

# ── Network ────────────────────────────────────────────────────────────────
API_TIMEOUT = 8  # seconds per API host attempt

# ── Results / workers ──────────────────────────────────────────────────────
MAX_RESULTS = 30
MAX_RESULTS_LARGE = 100  # per-query limit for language-heavy categories (hindi, kannada)
MAX_WORKERS = 10  # concurrent background fetch threads

# ── Stream URL scheme allowlist ────────────────────────────────────────────
ALLOWED_STREAM_SCHEMES = {"http", "https", "rtsp", "rtp", "mms", "rtmp"}

# ── VLC install locations (Windows) ────────────────────────────────────────
VLC_DIR_CANDIDATES = [
    r"C:\Program Files\VideoLAN\VLC",
    r"C:\Program Files (x86)\VideoLAN\VLC",
    r"%LOCALAPPDATA%\Programs\VideoLAN\VLC",
]

# ── VLC options (passed to vlc.Instance) ──────────────────────────────────────────
VLC_INSTANCE_ARGS = [
    "--no-video",
    "--quiet",
    "--network-caching=3000",
    "--live-caching=3000",
    "--file-caching=3000",
    "--http-reconnect",
    "--sout-mux-caching=3000",
]

# ── Health / reconnect ─────────────────────────────────────────────────────
HEALTH_INTERVAL = 8  # seconds between health checks
MAX_RECONNECT = 5
RECONNECT_DELAYS = [2, 4, 8, 16, 30]  # seconds per attempt
# A stream that already reached Playing keeps retrying slowly after the fast
# attempts are used up (network outages can last for minutes).
SLOW_RETRY_SECONDS = 60
SLOW_RETRY_LIMIT = 30

# ── Cache / refresh ────────────────────────────────────────────────────────
CACHE_TTL = 600  # 10 min
REFRESH_INTERVAL = 600  # 10 min

# ── Categories (label, key) ────────────────────────────────────────────────
CATEGORIES = [
    ("Top Charts", "top"),
    ("Hindi", "hindi"),
    ("Kannada", "kannada"),
    ("Pop", "pop"),
    ("Rock", "rock"),
    ("Jazz", "jazz"),
    ("Classical", "classical"),
    ("News", "news"),
    ("Favorites", "favorites"),
    ("Recent", "recent"),
]

# ── Category query map ─────────────────────────────────────────────────────
# Each category is a list of Radio Browser search filters merged in order.
# "top" is the most-clicked stations in India first, then worldwide (D2).
CATEGORY_QUERIES: dict[str, list[dict[str, str]]] = {
    "top": [{"countrycode": "IN"}, {}],
    "hindi": [{"language": "hindi"}, {"tag": "bollywood"}],
    "kannada": [{"language": "kannada"}, {"name": "kannada"}],
    "pop": [{"tag": "pop"}],
    "rock": [{"tag": "rock"}, {"tag": "classic rock"}],
    "jazz": [{"tag": "jazz"}],
    "classical": [{"tag": "classical"}],
    "news": [{"tag": "news"}],
}

# Categories whose entries are mostly outside the name search; fetch more per
# query and show Indian stations first.
LARGE_QUERY_CATEGORIES = {"hindi", "kannada"}

# Categories pre-loaded in the background (all except "top")
PRELOAD_CATEGORIES = ["hindi", "kannada", "pop", "rock", "jazz", "classical", "news"]
