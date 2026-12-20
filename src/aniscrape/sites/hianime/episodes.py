from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from .shared import _PLAYLIST_ID_PATTERN, _episode_numeric_value, _episode_sort_key, _http_get_text

EP_ITEM_TAG_PATTERN = re.compile(
    r'<a[^>]*class="[^"]*\bep-item\b[^"]*"[^>]*>',
    re.IGNORECASE,
)


def fetch_episode_items(base_url: str, path: str, playlist_id: str) -> list[tuple[str, str]]:
    list_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Referer": f"{base_url}{path}",
        "X-Requested-With": "XMLHttpRequest",
    }
    list_url = f"{base_url}/ajax/v2/episode/list/{playlist_id}"
    list_payload = json.loads(_http_get_text(list_url, headers=list_headers))
    list_html = str(list_payload.get("html", ""))

    ep_items: list[tuple[str, str]] = []
    for tag in EP_ITEM_TAG_PATTERN.finditer(list_html):
        full_tag = tag.group(0)
        id_match = re.search(r'data-id="(\d+)"', full_tag, re.IGNORECASE)
        number_match = re.search(r'data-number="([^"]+)"', full_tag, re.IGNORECASE)
        if id_match and number_match:
            ep_items.append((id_match.group(1), number_match.group(1).strip()))

    return ep_items


def expand_hianime_episode_range(watch_url: str, range_spec: str) -> list[str]:
    parsed = urlparse(watch_url)
    slug = parsed.path.rstrip("/").split("/")[-1]
    playlist_match = _PLAYLIST_ID_PATTERN.search(slug)
    playlist_id = playlist_match.group("playlist_id") if playlist_match else None
    if not playlist_id:
        raise RuntimeError("`-r/--range` requires a HiAnime watch URL with a resolvable episode list.")

    base_url = f"{parsed.scheme}://{parsed.netloc}"
    ep_items = fetch_episode_items(base_url, parsed.path, playlist_id)
    if not ep_items:
        raise RuntimeError("No episodes found for this title.")

    match = re.fullmatch(
        r"\s*(\d+(?:\.\d+)?)\s*-\s*(?:(\d+(?:\.\d+)?)|(latest))?\s*",
        range_spec.strip(),
        flags=re.IGNORECASE,
    )
    if not match:
        raise RuntimeError("Invalid range format. Use `-r <start>-<end>` or `-r <start>-latest`.")

    start_value = float(match.group(1))
    explicit_end = match.group(2)
    end_token = (match.group(3) or "").lower()
    if explicit_end:
        end_value = float(explicit_end)
    elif end_token == "latest" or (explicit_end is None and not match.group(3)):
        end_value = _episode_numeric_value(max((label for _, label in ep_items), key=_episode_sort_key))
        if end_value is None:
            raise RuntimeError("Could not resolve latest numeric episode for range expansion.")
    else:
        raise RuntimeError("Invalid range end. Use a number or `latest`.")

    if start_value > end_value:
        raise RuntimeError("Range start must be less than or equal to range end.")

    selected_labels = [
        label
        for _, label in ep_items
        if (value := _episode_numeric_value(label)) is not None and start_value <= value <= end_value
    ]
    selected_labels = sorted(set(selected_labels), key=_episode_sort_key)
    if not selected_labels:
        raise RuntimeError("No episodes matched the requested range.")
    return selected_labels
