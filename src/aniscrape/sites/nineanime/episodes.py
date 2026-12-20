from __future__ import annotations

import re

from .shared import fetch_html, parse_episode_entries


def expand_9anime_episode_range(url: str, range_spec: str) -> list[str]:
    html = fetch_html(url)
    entries = parse_episode_entries(html)
    if not entries:
        raise RuntimeError("No episodes found for this 9anime title.")

    labels = [entry["num"] for entry in entries]
    match = re.fullmatch(
        r"\s*(\d+(?:\.\d+)?)\s*-\s*(?:(\d+(?:\.\d+)?)|(latest))?\s*",
        range_spec.strip(),
        flags=re.IGNORECASE,
    )
    if not match:
        raise RuntimeError("Invalid range format. Use `-r <start>-<end>` or `-r <start>-latest`.")

    start_value = float(match.group(1))
    explicit_end = match.group(2)
    if explicit_end:
        end_value = float(explicit_end)
    else:
        end_value = max(float(label) for label in labels)

    if start_value > end_value:
        raise RuntimeError("Range start must be less than or equal to range end.")

    selected = sorted(
        {
            label
            for label in labels
            if label and float(label) >= start_value and float(label) <= end_value
        },
        key=lambda item: float(item),
    )
    if not selected:
        raise RuntimeError("No episodes matched the requested range.")
    return selected
