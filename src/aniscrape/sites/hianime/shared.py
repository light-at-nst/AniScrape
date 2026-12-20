from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

from aniscrape.core.downloader.common import (
    _NON_FILENAME_CHARS,
    _PLAYLIST_ID_PATTERN,
    _episode_numeric_value,
    _episode_sort_key,
    _http_get_text,
    _is_english_subtitle,
    _resolve_episode_id_from_selector,
)


@dataclass(slots=True)
class ResolvedMedia:
    stream_url: str
    stream_headers: dict[str, str]
    filename_stem: str
    subtitles: list[tuple[str, str]]
    episode_number: str | None
    audio_type: str


def is_hianime_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return "hianime." in host or "hianimez." in host


def is_hianime_watch_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return ("hianime." in host or "hianimez." in host) and "/watch/" in parsed.path


__all__ = [
    "ResolvedMedia",
    "_NON_FILENAME_CHARS",
    "_PLAYLIST_ID_PATTERN",
    "_episode_numeric_value",
    "_episode_sort_key",
    "_http_get_text",
    "_is_english_subtitle",
    "_resolve_episode_id_from_selector",
    "is_hianime_url",
    "is_hianime_watch_url",
]
