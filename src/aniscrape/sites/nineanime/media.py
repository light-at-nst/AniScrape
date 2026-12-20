from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

from .shared import (
    REQUEST_HEADERS,
    build_filename_stem,
    choose_mirror_source,
    fetch_html,
    fetch_hd1_payload,
    is_9anime_url,
    parse_download_quality_urls,
    parse_episode_title,
    parse_mirror_sources,
    resolve_episode_url,
    is_english_subtitle,
)


@dataclass(slots=True)
class NineAnimeResolvedMedia:
    stream_url: str
    stream_headers: dict[str, str]
    filename_stem: str
    subtitles: list[tuple[str, str]]
    episode_number: str | None
    audio_type: str
    quality_urls: dict[str, str] | None = None


def resolve_9anime_media(
    watch_url: str,
    *,
    preferred_audio: str,
    requested_episode_number: str | None,
    requested_host: str | None,
) -> NineAnimeResolvedMedia:
    if preferred_audio == "dub":
        raise RuntimeError("9anime dub support is not wired yet for this source.")
    if not is_9anime_url(watch_url):
        raise RuntimeError("Expected a 9anime URL.")

    parsed = urlparse(watch_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    episode_url, episode_number = resolve_episode_url(base_url, watch_url, requested_episode_number)
    html = fetch_html(episode_url)
    title = parse_episode_title(html)
    mirrors = parse_mirror_sources(html, base_url)
    direct_payload = parse_download_quality_urls(html)

    if requested_host and requested_host.strip().lower() == "direct":
        if direct_payload is None:
            raise RuntimeError("Direct download links are unavailable for this episode.")
        _, _, quality_urls = direct_payload
        best_quality = max(quality_urls, key=lambda item: int(item))
        return NineAnimeResolvedMedia(
            stream_url=quality_urls[best_quality],
            stream_headers={
                **REQUEST_HEADERS,
                "Origin": "https://9anime.org.lv",
                "Referer": "https://9anime.org.lv/",
            },
            filename_stem=build_filename_stem(title, episode_number, "direct"),
            subtitles=[],
            episode_number=episode_number,
            audio_type="sub",
            quality_urls=quality_urls,
        )

    host_label, stream_url = choose_mirror_source(mirrors, requested_host)
    if host_label == "hd-1":
        hd1_payload = fetch_hd1_payload(stream_url)
        sources = hd1_payload.get("sources", [])
        tracks = hd1_payload.get("tracks", [])
        selected_source = next((item for item in sources if isinstance(item, dict) and item.get("url")), None)
        if not isinstance(selected_source, dict):
            raise RuntimeError("HD-1 did not return a playable source.")
        subtitles: list[tuple[str, str]] = []
        if isinstance(tracks, list):
            for track in tracks:
                if not isinstance(track, dict):
                    continue
                if str(track.get("kind", "")).lower() != "captions":
                    continue
                label = str(track.get("label", "")).strip()
                subtitle_url = str(track.get("file", "")).strip()
                if subtitle_url and label and is_english_subtitle(label):
                    subtitles.append((label, subtitle_url))
        return NineAnimeResolvedMedia(
            stream_url=str(selected_source.get("url", "")).strip(),
            stream_headers={
                **REQUEST_HEADERS,
                "Referer": "https://megacloud.bloggy.click/",
                "Origin": "https://megacloud.bloggy.click",
            },
            filename_stem=build_filename_stem(title, episode_number, host_label),
            subtitles=subtitles,
            episode_number=episode_number,
            audio_type="sub",
            quality_urls=None,
        )

    if requested_host is None and direct_payload is not None and host_label != "hd-1":
        _, _, quality_urls = direct_payload
        best_quality = max(quality_urls, key=lambda item: int(item))
        return NineAnimeResolvedMedia(
            stream_url=quality_urls[best_quality],
            stream_headers={
                **REQUEST_HEADERS,
                "Origin": "https://9anime.org.lv",
                "Referer": "https://9anime.org.lv/",
            },
            filename_stem=build_filename_stem(title, episode_number, "direct"),
            subtitles=[],
            episode_number=episode_number,
            audio_type="sub",
            quality_urls=quality_urls,
        )

    return NineAnimeResolvedMedia(
        stream_url=stream_url,
        stream_headers={
            **REQUEST_HEADERS,
            "Referer": episode_url,
        },
        filename_stem=build_filename_stem(title, episode_number, host_label),
        subtitles=[],
        episode_number=episode_number,
        audio_type="sub",
        quality_urls=None,
    )
