"""Core package for PowerShell Radio Pro."""

from radio_ps.core.config import (
    API_TIMEOUT,
    MAX_RESULTS,
    MAX_RESULTS_LARGE,
    MAX_WORKERS,
    CATEGORIES,
    CATEGORY_QUERIES,
    LARGE_QUERY_CATEGORIES,
    PRELOAD_CATEGORIES,
)
from radio_ps.core.api import fetch_stations, search_stations, is_safe_url, register_click
from radio_ps.core.player import RadioPlayer
from radio_ps.core.equalizer import Equalizer

__all__ = [
    "API_TIMEOUT",
    "MAX_RESULTS",
    "MAX_RESULTS_LARGE",
    "MAX_WORKERS",
    "CATEGORIES",
    "CATEGORY_QUERIES",
    "LARGE_QUERY_CATEGORIES",
    "PRELOAD_CATEGORIES",
    "fetch_stations",
    "search_stations",
    "register_click",
    "is_safe_url",
    "RadioPlayer",
    "Equalizer",
]
