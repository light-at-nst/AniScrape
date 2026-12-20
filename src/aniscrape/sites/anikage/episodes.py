from __future__ import annotations

import re
from urllib.parse import urlparse

from .shared import (
    ANIKAGE_WATCH_PATH_PATTERN,
    episode_numeric_value,
    episode_sort_key,
    extract_episode_number,
    fetch_episode_listing,
)


def expand_anikage_episode_range(watch_url: str, range_spec: str) -> list[str]:
    parsed = urlparse(watch_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    match = ANIKAGE_WATCH_PATH_PATTERN.fullmatch(parsed.path)
    if not match:
        raise RuntimeError("`-r/--range` requires an Anikage watch URL in the form /anime/watch/<id>.")

    anime_id = match.group("anime_id")
    episodes = fetch_episode_listing(base_url, anime_id)
    labels = [label for episode in episodes if (label := extract_episode_number(episode)) is not None]
    if not labels:
        raise RuntimeError("No episodes found for this Anikage title.")

    range_match = re.fullmatch(
        r"\s*(\d+(?:\.\d+)?)\s*-\s*(?:(\d+(?:\.\d+)?)|(latest))?\s*",
        range_spec.strip(),
        flags=re.IGNORECASE,
    )
    if not range_match:
        raise RuntimeError("Invalid range format. Use `-r <start>-<end>` or `-r <start>-latest`.")

    start_value = float(range_match.group(1))
    explicit_end = range_match.group(2)
    end_token = (range_match.group(3) or "").lower()
    if explicit_end:
        end_value = float(explicit_end)
    elif end_token == "latest" or (explicit_end is None and not range_match.group(3)):
        latest_label = max(labels, key=episode_sort_key)
        end_value = episode_numeric_value(latest_label)
        if end_value is None:
            raise RuntimeError("Could not resolve latest numeric episode for range expansion.")
    else:
        raise RuntimeError("Invalid range end. Use a number or `latest`.")

    if start_value > end_value:
        raise RuntimeError("Range start must be less than or equal to range end.")

    selected_labels = [
        label
        for label in labels
        if (value := episode_numeric_value(label)) is not None and start_value <= value <= end_value
    ]
    selected_labels = sorted(set(selected_labels), key=episode_sort_key)
    if not selected_labels:
        raise RuntimeError("No episodes matched the requested range.")
    return selected_labels
