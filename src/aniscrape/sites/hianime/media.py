from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, urlencode, urlparse

from aniscrape.core.megacloud import Megacloud

from .episodes import fetch_episode_items
from .shared import (
    ResolvedMedia,
    _NON_FILENAME_CHARS,
    _PLAYLIST_ID_PATTERN,
    _http_get_text,
    _is_english_subtitle,
    _resolve_episode_id_from_selector,
)

SERVER_ITEM_PATTERN = re.compile(
    r'<div class="item server-item"[^>]*data-type="(?P<type>[^"]+)"[^>]*data-id="(?P<id>\d+)"[^>]*>.*?<a[^>]*>(?P<label>[^<]+)</a>',
    re.IGNORECASE | re.DOTALL,
)


def pick_server_id(servers_html: str, preferred_type: str) -> str | None:
    matches = list(SERVER_ITEM_PATTERN.finditer(servers_html))
    if not matches:
        return None

    normalized = [
        {
            "type": match.group("type").strip().lower(),
            "id": match.group("id").strip(),
            "label": match.group("label").strip().upper(),
        }
        for match in matches
    ]

    preferred = [item for item in normalized if item["type"] == preferred_type]
    if not preferred:
        return None

    for item in preferred:
        if item["label"] == "HD-1":
            return item["id"]
    return preferred[0]["id"]


def resolve_hianime_media(
    watch_url: str,
    preferred_audio: str,
    requested_episode_number: str | None,
) -> ResolvedMedia:
    parsed = urlparse(watch_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    requested_episode_id = parse_qs(parsed.query).get("ep", [None])[0]

    slug = parsed.path.rstrip("/").split("/")[-1]
    playlist_match = _PLAYLIST_ID_PATTERN.search(slug)
    playlist_id = playlist_match.group("playlist_id") if playlist_match else None

    ep_items: list[tuple[str, str]] = []
    if playlist_id:
        ep_items = fetch_episode_items(base_url, parsed.path, playlist_id)

    resolved_episode_id, resolved_episode_number = _resolve_episode_id_from_selector(
        ep_items=ep_items,
        selector=requested_episode_number,
        fallback_episode_id=requested_episode_id,
    )

    if resolved_episode_id is None and requested_episode_id is None:
        raise RuntimeError(
            "Could not resolve an episode id. Pass a URL with `?ep=` or use a normal HiAnime watch URL."
        )

    if resolved_episode_id is None:
        resolved_episode_id = requested_episode_id

    if resolved_episode_id is None:
        raise RuntimeError("Failed to resolve HiAnime episode id.")

    watch_url = f"{base_url}{parsed.path}?ep={resolved_episode_id}"
    common_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Referer": watch_url,
        "X-Requested-With": "XMLHttpRequest",
    }

    servers_url = f"{base_url}/ajax/v2/episode/servers?{urlencode({'episodeId': resolved_episode_id})}"
    servers_payload = json.loads(_http_get_text(servers_url, headers=common_headers))
    servers_html = str(servers_payload.get("html", ""))
    server_id = pick_server_id(servers_html, preferred_type=preferred_audio)

    if not server_id:
        if preferred_audio == "dub":
            if resolved_episode_number is not None:
                raise RuntimeError(f"Dub is not available for episode {resolved_episode_number}.")
            raise RuntimeError(f"Dub is not available for episode id {resolved_episode_id}.")
        raise RuntimeError("Sub is not available for this episode.")

    sources_url = f"{base_url}/ajax/v2/episode/sources?{urlencode({'id': server_id})}"
    sources_payload = json.loads(_http_get_text(sources_url, headers=common_headers))
    embed_url = str(sources_payload.get("link", "")).strip()
    if not embed_url:
        raise RuntimeError("Could not resolve embed URL from HiAnime source data.")

    extracted = Megacloud(embed_url).extract()
    sources = extracted.get("sources", [])
    if not isinstance(sources, list) or not sources:
        raise RuntimeError("Megacloud source list is empty for this episode.")

    selected_source = None
    for item in sources:
        if isinstance(item, dict) and str(item.get("type", "")).lower() == "hls":
            selected_source = item
            break
    if selected_source is None:
        selected_source = sources[0] if isinstance(sources[0], dict) else None

    stream_url = str((selected_source or {}).get("file", "")).strip()
    if not stream_url:
        raise RuntimeError("Could not resolve playable stream URL from Megacloud.")

    tracks = extracted.get("tracks", [])
    english_subtitles: list[tuple[str, str]] = []
    if isinstance(tracks, list):
        for track in tracks:
            if not isinstance(track, dict):
                continue
            if str(track.get("kind", "")).lower() != "captions":
                continue
            label = str(track.get("label", "")).strip()
            subtitle_url = str(track.get("file", "")).strip()
            if not subtitle_url:
                continue
            if _is_english_subtitle(label):
                english_subtitles.append((label or "english", subtitle_url))

    base_slug = _PLAYLIST_ID_PATTERN.sub("", slug).strip("-")
    pretty_title = re.sub(r"\s+", " ", base_slug.replace("-", " ")).strip().title() or "Anime"
    if resolved_episode_number is not None and resolved_episode_number.isdigit():
        episode_suffix = f"E{int(resolved_episode_number):02d}"
    elif resolved_episode_number is not None:
        episode_suffix = f"E{resolved_episode_number.replace('.', '_')}"
    else:
        episode_suffix = f"EP{resolved_episode_id}"
    audio_suffix = "DUB" if preferred_audio == "dub" else "SUB"
    filename_stem = _NON_FILENAME_CHARS.sub(
        "",
        f"{pretty_title} - {episode_suffix} [{audio_suffix}]",
    ).strip().rstrip(".")

    return ResolvedMedia(
        stream_url=stream_url,
        stream_headers={"Referer": "https://megacloud.blog/"},
        filename_stem=filename_stem,
        subtitles=english_subtitles,
        episode_number=resolved_episode_number,
        audio_type=preferred_audio,
    )
