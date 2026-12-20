from __future__ import annotations

import base64
from html import unescape
import json
import re
from urllib.request import Request, urlopen
from urllib.parse import parse_qs, urljoin, urlparse

from aniscrape.core.downloader.common import _NON_FILENAME_CHARS, _episode_numeric_value, _episode_sort_key, _http_get_text

REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}
EPISODE_DATA_PATTERN = re.compile(r"var\s+EP_DATA\s*=\s*(\[[^;]+\]);", re.DOTALL)
MIRROR_OPTION_PATTERN = re.compile(
    r'<option[^>]+value="(?P<payload>[^"]+)"[^>]*>\s*(?P<label>[^<]+?)\s*</option>',
    re.IGNORECASE,
)
IFRAME_SRC_PATTERN = re.compile(r'<iframe[^>]+src="(?P<src>[^"]+)"', re.IGNORECASE)
DOWNLOAD_SCRIPT_PATTERN = re.compile(r"var\s+malId\s*=\s*'(?P<mal_id>\d+)';\s*var\s+ep\s*=\s*'(?P<ep>\d+)'", re.DOTALL)
DOWNLOAD_LINK_PATTERN = re.compile(
    r'<a[^>]+href="(?P<url>[^"]+)"[^>]*>\s*(?:<span[^>]*class="dl-best-badge"[^>]*>.*?</span>)?\s*<span[^>]*class="dl-bubble-text">(?P<quality>\d+)<small>p</small>',
    re.IGNORECASE | re.DOTALL,
)
SERIES_SEARCH_PATTERN = re.compile(
    r'<a[^>]+href="(?P<url>https://9anime\.org\.lv/anime/[^"]+/?)"[^>]+title="(?P<title>[^"]+)"[^>]*class="tip"',
    re.IGNORECASE,
)
ENTRY_TITLE_PATTERN = re.compile(r'<h1[^>]*class="entry-title"[^>]*>(?P<title>.*?)</h1>', re.IGNORECASE | re.DOTALL)
EPISODE_TITLE_PATTERN = re.compile(r'<h1[^>]*>\s*(?P<title>.*?)\s*</h1>', re.IGNORECASE | re.DOTALL)
EPISODE_PATH_PATTERN = re.compile(r"-episode-(?P<number>\d+(?:\.\d+)?)", re.IGNORECASE)


def is_9anime_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "9anime.org.lv"


def fetch_html(url: str) -> str:
    headers = dict(REQUEST_HEADERS)
    headers["Referer"] = "https://9anime.org.lv/"
    return _http_get_text(url, headers=headers)


def parse_episode_entries(html: str) -> list[dict[str, str]]:
    match = EPISODE_DATA_PATTERN.search(html)
    if match:
        parsed = json.loads(match.group(1))
        entries = []
        for item in parsed:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url", "")).strip()
            num = str(item.get("num", "")).strip()
            title = str(item.get("title", "")).strip()
            if url and num:
                entries.append({"url": url, "num": num, "title": title})
        if entries:
            return entries

    fallback_entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for url, title in re.findall(
        r'<a[^>]+href="(https://9anime\.org\.lv/[^"]+-episode-[^"]+/?)"[^>]*>.*?<div class="epl-title">(.*?)</div>',
        html,
        re.IGNORECASE | re.DOTALL,
    ):
        cleaned_url = url.strip()
        if cleaned_url in seen:
            continue
        seen.add(cleaned_url)
        num_match = EPISODE_PATH_PATTERN.search(cleaned_url)
        if not num_match:
            continue
        fallback_entries.append(
            {
                "url": cleaned_url,
                "num": num_match.group("number"),
                "title": re.sub(r"\s+", " ", unescape(title)).strip(),
            }
        )
    return fallback_entries


def resolve_episode_url(base_url: str, url: str, requested_episode_number: str | None) -> tuple[str, str | None]:
    html = fetch_html(url)
    entries = parse_episode_entries(html)
    if requested_episode_number == "__latest__":
        if not entries:
            raise RuntimeError("No episodes found for this 9anime title.")
        latest = max(entries, key=lambda item: _episode_sort_key(item["num"]))
        return latest["url"], latest["num"]

    if requested_episode_number:
        normalized = requested_episode_number.strip()
        for entry in entries:
            if entry["num"] == normalized:
                return entry["url"], normalized
        raise RuntimeError(f"Episode {normalized} was not found for this 9anime title.")

    parsed = urlparse(url)
    current_match = EPISODE_PATH_PATTERN.search(parsed.path)
    if current_match:
        return url, current_match.group("number")

    if entries:
        latest = max(entries, key=lambda item: _episode_sort_key(item["num"]))
        return latest["url"], latest["num"]

    return url, None


def parse_mirror_sources(html: str, base_url: str) -> dict[str, str]:
    mirrors: dict[str, str] = {}
    for match in MIRROR_OPTION_PATTERN.finditer(html):
        payload = match.group("payload").strip()
        label = match.group("label").strip().lower()
        if not payload:
            continue
        try:
            decoded = base64.b64decode(payload).decode("utf-8", errors="ignore")
        except Exception:
            continue
        iframe_match = IFRAME_SRC_PATTERN.search(decoded)
        if not iframe_match:
            continue
        src = iframe_match.group("src").strip()
        if src.startswith("//"):
            src = "https:" + src
        else:
            src = urljoin(base_url, src)
        mirrors[label] = src
    return mirrors


def choose_mirror_source(mirrors: dict[str, str], requested_host: str | None) -> tuple[str, str]:
    if not mirrors:
        raise RuntimeError("No 9anime mirror hosts were found on the page.")

    normalized_map = {key.lower(): value for key, value in mirrors.items()}
    if requested_host:
        wanted = requested_host.strip().lower()
        if wanted in normalized_map:
            return wanted, normalized_map[wanted]
        raise RuntimeError(f"Host '{requested_host}' is unavailable. Available hosts: {', '.join(mirrors)}.")

    for preferred in ("hd-1", "direct", "v2omega", "v2moon"):
        if preferred in normalized_map:
            return preferred, normalized_map[preferred]

    first = next(iter(normalized_map.items()))
    return first


def parse_download_quality_urls(html: str) -> tuple[str, str, dict[str, str]] | None:
    script_match = DOWNLOAD_SCRIPT_PATTERN.search(html)
    if not script_match:
        return None

    ajax_url = "https://9anime.org.lv/wp-admin/admin-ajax.php"
    post_body = (
        f"action=fetch_download_links&mal_id={script_match.group('mal_id')}&ep={script_match.group('ep')}"
    ).encode("utf-8")
    request = Request(
        ajax_url,
        data=post_body,
        headers={
            **REQUEST_HEADERS,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": "https://9anime.org.lv",
            "Referer": "https://9anime.org.lv/",
        },
        method="POST",
    )
    with urlopen(request, timeout=20) as response:
        payload = response.read().decode("utf-8", errors="ignore")
    data = json.loads(payload)
    result_html = str(data.get("data", {}).get("result", ""))
    links: dict[str, str] = {}
    for match in DOWNLOAD_LINK_PATTERN.finditer(result_html):
        quality = match.group("quality").strip()
        links[quality] = unescape(match.group("url")).strip()
    if not links:
        return None
    return ajax_url, script_match.group("ep"), links


def parse_hd1_episode_selector(iframe_url: str) -> tuple[str, str]:
    parsed = urlparse(iframe_url)
    query = parse_qs(parsed.query)
    nested_query = ""
    raw_id_value = (query.get("id", [None])[0] or "").strip()
    if "?" in raw_id_value:
        nested_query = raw_id_value.split("?", 1)[1]
    merged_query = dict(query)
    if nested_query:
        nested = parse_qs(nested_query)
        for key, values in nested.items():
            if key not in merged_query and values:
                merged_query[key] = values
    episode_id = (merged_query.get("ep", [None])[0] or "").strip()
    episode_type = (
        merged_query.get("category", [None])[0]
        or merged_query.get("type", [None])[0]
        or "sub"
    ).strip().lower()
    if not episode_id:
        raise RuntimeError("Could not resolve the HD-1 episode id.")
    return episode_id, episode_type


def fetch_hd1_payload(iframe_url: str) -> dict[str, object]:
    episode_id, episode_type = parse_hd1_episode_selector(iframe_url)
    api_url = f"https://mewcdn.online/save_data.php?id={episode_id}-{episode_type}"
    payload = _http_get_text(
        api_url,
        headers={
            **REQUEST_HEADERS,
            "Referer": "https://megacloud.bloggy.click/",
            "Origin": "https://megacloud.bloggy.click",
        },
    )
    parsed = json.loads(payload)
    if not isinstance(parsed, dict):
        raise RuntimeError("HD-1 payload was not a JSON object.")
    data = parsed.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("HD-1 payload did not contain media data.")
    return data


def is_english_subtitle(label: str) -> bool:
    normalized = label.strip().lower()
    return "english" in normalized or normalized.startswith("en") or normalized == "eng"


def build_filename_stem(title: str, episode_number: str | None, host: str) -> str:
    cleaned_title = re.sub(r"\s+Episode\s+\d+(?:\.\d+)?\s*$", "", title, flags=re.IGNORECASE)
    normalized_title = _NON_FILENAME_CHARS.sub("", re.sub(r"\s+", " ", cleaned_title)).strip().rstrip(".") or "Anime"
    if episode_number and episode_number.isdigit():
        episode_suffix = f"E{int(episode_number):02d}"
    elif episode_number:
        episode_suffix = f"E{episode_number.replace('.', '_')}"
    else:
        episode_suffix = "EP"
    return f"{normalized_title} - {episode_suffix} [{host.upper()}]"


def parse_episode_title(html: str) -> str:
    for pattern in (EPISODE_TITLE_PATTERN, ENTRY_TITLE_PATTERN):
        match = pattern.search(html)
        if match:
            return re.sub(r"\s+", " ", unescape(match.group("title"))).strip()
    return "Anime"


def search_results(html: str) -> list[tuple[str, str]]:
    results: list[tuple[str, str]] = []
    seen: set[str] = set()
    for match in SERIES_SEARCH_PATTERN.finditer(html):
        url = match.group("url").strip()
        if url in seen:
            continue
        seen.add(url)
        title = re.sub(r"\s+", " ", unescape(match.group("title"))).strip()
        results.append((title, url))
    return results
