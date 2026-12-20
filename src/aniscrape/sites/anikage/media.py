from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

from .shared import (
    REQUEST_HEADERS,
    available_hosts,
    build_filename_stem,
    choose_host,
    extract_watch_context,
    fetch_episode_listing,
    http_get_json,
    is_english_subtitle,
    resolve_episode,
    encode_anikage_token,
)


@dataclass(slots=True)
class AnikageResolvedMedia:
    stream_url: str
    stream_headers: dict[str, str]
    filename_stem: str
    subtitles: list[tuple[str, str]]
    episode_number: str | None
    audio_type: str


def resolve_anikage_media(
    watch_url: str,
    *,
    preferred_audio: str,
    requested_episode_number: str | None,
    requested_host: str | None,
) -> AnikageResolvedMedia:
    parsed = urlparse(watch_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    anime_id, watch_episode_number, subtype, host_from_url = extract_watch_context(
        watch_url,
        requested_episode_number=requested_episode_number,
        host_override=requested_host,
        dub=(preferred_audio == "dub"),
    )
    episodes = fetch_episode_listing(base_url, anime_id)
    resolved_episode, resolved_episode_number = resolve_episode(episodes, watch_episode_number)
    resolved_host = choose_host(available_hosts(resolved_episode, subtype), requested_host or host_from_url)

    token = encode_anikage_token(
        {
            "id": anime_id,
            "host": resolved_host,
            "epNum": resolved_episode_number,
            "type": subtype,
            "cache": "false",
        }
    )
    payload = http_get_json(
        f"{base_url}/api/anime/sources/{token}",
        headers={
            **REQUEST_HEADERS,
            "Accept": "application/json",
            "Referer": (
                f"{base_url}/anime/watch/{anime_id}"
                f"?host={resolved_host}&ep={resolved_episode_number}&type={subtype}"
            ),
        },
    )
    if not isinstance(payload, dict):
        raise RuntimeError("Anikage source API returned an unexpected payload.")

    sources = payload.get("sources")
    if not isinstance(sources, list) or not sources:
        raise RuntimeError("Anikage source list is empty for this episode.")

    selected_source = None
    for candidate in sources:
        if not isinstance(candidate, dict):
            continue
        quality = str(candidate.get("quality", "")).strip().lower()
        if quality in {"default", "auto"}:
            selected_source = candidate
            break
    if selected_source is None:
        for candidate in sources:
            if isinstance(candidate, dict) and candidate.get("isM3U8") is True:
                selected_source = candidate
                break
    if selected_source is None:
        selected_source = next((item for item in sources if isinstance(item, dict)), None)
    if selected_source is None:
        raise RuntimeError("Anikage source payload did not contain a usable stream entry.")

    stream_url = str(selected_source.get("url", "")).strip()
    if not stream_url:
        raise RuntimeError("Could not resolve a playable Anikage stream URL.")

    payload_headers = payload.get("headers", {})
    if isinstance(payload_headers, dict):
        stream_headers = {
            str(key): str(value)
            for key, value in payload_headers.items()
            if str(key).strip() and str(value).strip()
        }
    else:
        stream_headers = {}

    subtitle_entries = payload.get("subtitles", [])
    subtitles: list[tuple[str, str]] = []
    if isinstance(subtitle_entries, list):
        for entry in subtitle_entries:
            if not isinstance(entry, dict):
                continue
            label = str(entry.get("label") or entry.get("lang") or entry.get("language") or "").strip()
            subtitle_url = str(entry.get("url") or entry.get("file") or "").strip()
            if not subtitle_url or (label and label.lower() == "thumbnails"):
                continue
            if label and is_english_subtitle(label):
                subtitles.append((label, subtitle_url))

    filename_stem = build_filename_stem(
        anime_id=anime_id,
        episode_number=resolved_episode_number,
        subtype=subtype,
        episode=resolved_episode,
        host=resolved_host,
    )
    return AnikageResolvedMedia(
        stream_url=stream_url,
        stream_headers=stream_headers,
        filename_stem=filename_stem,
        subtitles=subtitles,
        episode_number=resolved_episode_number,
        audio_type=subtype,
    )
