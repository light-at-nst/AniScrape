from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from html import unescape
from urllib.parse import urlparse

from .search import HiAnimeSource
from .shared import is_hianime_watch_url

SCHEDULE_VALUE_PATTERNS = (
    re.compile(r'<span[^>]+id="schedule-date"[^>]+data-value="(?P<raw>[^"]+)"', re.IGNORECASE),
    re.compile(r'<span[^>]+data-value="(?P<raw>[^"]+)"[^>]+id="schedule-date"', re.IGNORECASE),
)
NEXT_EPISODE_ESTIMATE_PATTERN = re.compile(
    r"Estimated\s+the\s+next\s+episode\s+will\s+come\s+at\s+"
    r"(?P<estimate>\d{1,2}/\d{1,2}/\d{4},\s*\d{1,2}:\d{2}:\d{2}\s*[AP]M)",
    re.IGNORECASE,
)


def normalize_html_text(payload: str) -> str:
    text = re.sub(r"<[^>]+>", " ", payload)
    text = unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def format_schedule_value(raw_value: str) -> str | None:
    raw_value = raw_value.strip()
    if not raw_value:
        return None

    try:
        utc_dt = datetime.strptime(raw_value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None

    local_tz = datetime.now().astimezone().tzinfo
    local_dt = utc_dt if local_tz is None else utc_dt.astimezone(local_tz)
    month = str(local_dt.month)
    day = str(local_dt.day)
    hour_12 = local_dt.hour % 12 or 12
    offset = local_dt.utcoffset() or timedelta(0)
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    total_minutes = abs(total_minutes)
    offset_hours, offset_minutes = divmod(total_minutes, 60)
    return (
        f"{month}/{day}/{local_dt.year}, {hour_12}:{local_dt:%M:%S %p}"
        f"  (UTC{sign}{offset_hours}:{offset_minutes:02d})"
    )


def resolve_hianime_next_episode_estimate(url: str) -> str | None:
    if not is_hianime_watch_url(url):
        raise RuntimeError("Next episode lookup currently supports HiAnime watch URLs only.")

    provider = HiAnimeSource()
    parsed = urlparse(url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    payload = provider._fetch(url, referer=base_url)

    for pattern in SCHEDULE_VALUE_PATTERNS:
        match = pattern.search(payload)
        if not match:
            continue
        formatted = format_schedule_value(match.group("raw"))
        if formatted is not None:
            return formatted

    normalized_text = normalize_html_text(payload)
    match = NEXT_EPISODE_ESTIMATE_PATTERN.search(normalized_text)
    if match:
        return match.group("estimate").strip()
    return None
