from __future__ import annotations

import base64
import json
import re
import socket
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

ANIKAGE_WATCH_PATH_PATTERN = re.compile(r"^/anime/watch/(?P<anime_id>\d+)/?$", re.IGNORECASE)
ANIKAGE_TOKEN_KEY = b"x9f2k7m4q1w8e3r6t5y0"
NON_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
}


def is_anikage_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "anikage.cc" or host.endswith(".anikage.cc")


def http_get_text(url: str, headers: dict[str, str]) -> str:
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            req = Request(url, headers=headers)
            with urlopen(req, timeout=20) as response:
                return response.read().decode("utf-8", errors="ignore")
        except (TimeoutError, socket.timeout, URLError, HTTPError) as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(0.35)
    raise RuntimeError(f"Request failed for {url}: {last_error}")


def http_get_json(url: str, headers: dict[str, str]) -> object:
    return json.loads(http_get_text(url, headers=headers))


def episode_numeric_value(label: str) -> float | None:
    try:
        return float(label.strip())
    except ValueError:
        return None


def episode_sort_key(label: str) -> tuple[int, float, str]:
    numeric = episode_numeric_value(label)
    if numeric is not None:
        return (0, numeric, label)
    return (1, float("inf"), label.lower())


def is_english_subtitle(label: str) -> bool:
    normalized = label.strip().lower()
    return "english" in normalized or normalized.startswith("en") or normalized == "eng"


def xor_bytes(data: bytes, key: bytes) -> bytes:
    return bytes(value ^ key[idx % len(key)] for idx, value in enumerate(data))


def encode_anikage_token(payload: dict[str, str]) -> str:
    payload_with_timestamp = dict(payload)
    payload_with_timestamp["_t"] = str(int(time.time()))
    serialized = json.dumps(payload_with_timestamp, separators=(",", ":")).encode("utf-8")
    encoded = base64.urlsafe_b64encode(xor_bytes(serialized, ANIKAGE_TOKEN_KEY)).decode("ascii")
    return encoded.rstrip("=")


def extract_watch_context(
    watch_url: str,
    *,
    requested_episode_number: str | None,
    host_override: str | None,
    dub: bool,
) -> tuple[str, str | None, str, str | None]:
    parsed = urlparse(watch_url)
    match = ANIKAGE_WATCH_PATH_PATTERN.fullmatch(parsed.path)
    if not match:
        raise RuntimeError("Expected an Anikage watch URL in the form /anime/watch/<id>.")

    query = parse_qs(parsed.query)
    anime_id = match.group("anime_id")
    episode_number = requested_episode_number or query.get("ep", [None])[0]
    subtype = "dub" if dub else (query.get("type", ["sub"])[0] or "sub").strip().lower()
    host = (host_override or query.get("host", [None])[0] or "").strip().lower() or None
    return anime_id, episode_number, subtype, host


def fetch_episode_listing(base_url: str, anime_id: str) -> list[dict[str, object]]:
    token = encode_anikage_token({"id": anime_id, "refresh": "false"})
    payload = http_get_json(
        f"{base_url}/api/anime/episodes/{token}",
        headers={
            **REQUEST_HEADERS,
            "Accept": "application/json",
            "Referer": f"{base_url}/anime/watch/{anime_id}",
        },
    )
    if not isinstance(payload, list):
        raise RuntimeError("Anikage episode API returned an unexpected payload.")
    return [item for item in payload if isinstance(item, dict)]


def extract_episode_number(episode: dict[str, object]) -> str | None:
    number = episode.get("number")
    if number is None:
        return None
    return str(number).strip()


def resolve_episode(
    episodes: list[dict[str, object]],
    requested_episode_number: str | None,
) -> tuple[dict[str, object], str]:
    if not episodes:
        raise RuntimeError("No episodes found for this Anikage title.")

    if requested_episode_number == "__latest__":
        latest_episode = max(
            episodes,
            key=lambda item: episode_sort_key(extract_episode_number(item) or ""),
        )
        latest_number = extract_episode_number(latest_episode)
        if latest_number is None:
            raise RuntimeError("Failed to resolve the latest Anikage episode number.")
        return latest_episode, latest_number

    if requested_episode_number is None:
        current_episode = episodes[0]
        current_number = extract_episode_number(current_episode)
        if current_number is None:
            raise RuntimeError("Failed to resolve Anikage episode number from the watch URL.")
        return current_episode, current_number

    normalized_requested = requested_episode_number.strip()
    for episode in episodes:
        number = extract_episode_number(episode)
        if number == normalized_requested:
            return episode, normalized_requested
    raise RuntimeError(f"Episode {normalized_requested} was not found for this anime.")


def available_hosts(episode: dict[str, object], subtype: str) -> list[str]:
    field_name = "dubProviders" if subtype == "dub" else "subProviders"
    providers = episode.get(field_name, [])
    if not isinstance(providers, list):
        return []
    return [str(provider).strip().lower() for provider in providers if str(provider).strip()]


def choose_host(available_hosts: list[str], requested_host: str | None) -> str:
    if not available_hosts:
        raise RuntimeError("No hosts are available for the requested Anikage episode.")

    if requested_host:
        normalized = requested_host.strip().lower()
        if normalized in available_hosts:
            return normalized
        raise RuntimeError(
            f"Host '{requested_host}' is unavailable for this episode. "
            f"Available hosts: {', '.join(available_hosts)}."
        )

    if len(available_hosts) == 1:
        return available_hosts[0]

    if not sys.stdin.isatty():
        return available_hosts[0]

    print(f"Available hosts : {', '.join(available_hosts)}")
    try:
        selected = input(f"Choose host server (blank = {available_hosts[0]}): ").strip().lower()
    except EOFError as exc:
        raise RuntimeError("No interactive input available for host selection. Use --host.") from exc
    if not selected:
        return available_hosts[0]
    if selected not in available_hosts:
        raise RuntimeError(
            f"Host '{selected}' is unavailable for this episode. "
            f"Available hosts: {', '.join(available_hosts)}."
        )
    return selected


def build_filename_stem(
    anime_id: str,
    episode_number: str,
    subtype: str,
    episode: dict[str, object],
    host: str,
) -> str:
    titles = episode.get("titles")
    english_title = None
    if isinstance(titles, dict):
        english_title = titles.get("en") or titles.get("x-jat") or titles.get("ja")
    pretty_title = str(english_title or f"Anikage {anime_id}").strip()
    pretty_title = re.sub(r"\s+", " ", pretty_title).strip()
    if episode_number.isdigit():
        episode_suffix = f"E{int(episode_number):02d}"
    else:
        episode_suffix = f"E{episode_number.replace('.', '_')}"
    audio_suffix = "DUB" if subtype == "dub" else "SUB"
    return NON_FILENAME_CHARS.sub(
        "",
        f"{pretty_title} - {episode_suffix} [{audio_suffix}][{host.upper()}]",
    ).strip().rstrip(".")
