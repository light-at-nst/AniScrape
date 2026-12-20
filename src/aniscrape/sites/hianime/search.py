from __future__ import annotations

import json
import os
import re
import socket
import time
from html import unescape
from urllib.error import HTTPError, URLError
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

from aniscrape.models import AnimeResult
from aniscrape.sites.base import SiteProvider


class HiAnimeSource(SiteProvider):
    name = "hianime"
    priority = 100
    _default_base_urls = ("https://hianime.sx", "https://hianime.to", "https://hianime.nz")
    _search_paths = ("/search?keyword={query}", "/ajax/search/suggest?keyword={query}")
    _watch_href_pattern = re.compile(r"^/watch/[^\"?#]+", re.IGNORECASE)
    _search_link_pattern = re.compile(
        r'<a[^>]+href="(?P<href>/watch/[^"]+)"[^>]*title="(?P<title>[^"]+)"',
        re.IGNORECASE,
    )
    _request_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Connection": "close",
    }
    _timeout_seconds = 5
    _retry_count = 1

    def search(self, query: str, limit: int = 10) -> list[AnimeResult]:
        encoded_query = quote_plus(query.strip())
        base_urls = self._resolve_base_urls()
        results: list[AnimeResult] = []
        seen: set[str] = set()

        last_error: Exception | None = None
        for base_url in base_urls:
            for path in self._search_paths:
                url = f"{base_url}{path.format(query=encoded_query)}"
                for attempt in range(self._retry_count):
                    try:
                        payload = self._fetch(url, referer=base_url)
                        self._collect_results(
                            payload=payload,
                            base_url=base_url,
                            seen=seen,
                            results=results,
                            limit=limit,
                        )
                        if len(results) >= limit:
                            return results
                        if results:
                            break
                    except (TimeoutError, socket.timeout, URLError, HTTPError) as exc:
                        last_error = exc
                        if attempt + 1 < self._retry_count:
                            time.sleep(0.4)
                if results:
                    break
            if results:
                break

        if not results and last_error is not None:
            raise RuntimeError(f"HiAnime request failed after retries: {last_error}") from last_error

        return results

    def _resolve_base_urls(self) -> list[str]:
        configured = os.getenv("ANIME_SCRAPER_HIANIME_BASES", "").strip()
        if not configured:
            return list(self._default_base_urls)
        urls = [value.strip().rstrip("/") for value in configured.split(",") if value.strip()]
        return urls or list(self._default_base_urls)

    def _fetch(self, url: str, referer: str) -> str:
        headers = dict(self._request_headers)
        headers["Referer"] = referer
        req = Request(url, headers=headers)
        with urlopen(req, timeout=self._timeout_seconds) as response:
            return response.read().decode("utf-8", errors="ignore")

    def _collect_results(
        self,
        payload: str,
        base_url: str,
        seen: set[str],
        results: list[AnimeResult],
        limit: int,
    ) -> None:
        self._collect_html_results(payload, base_url, seen, results, limit)
        if len(results) >= limit:
            return
        self._collect_json_results(payload, base_url, seen, results, limit)

    def _collect_html_results(
        self,
        html: str,
        base_url: str,
        seen: set[str],
        results: list[AnimeResult],
        limit: int,
    ) -> None:
        for match in self._search_link_pattern.finditer(html):
            href = match.group("href").strip()
            if href in seen:
                continue
            seen.add(href)
            title = unescape(match.group("title")).strip()
            results.append(AnimeResult(title=title, url=f"{base_url}{href}", source=self.name))
            if len(results) >= limit:
                return

    def _collect_json_results(
        self,
        payload: str,
        base_url: str,
        seen: set[str],
        results: list[AnimeResult],
        limit: int,
    ) -> None:
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            return

        items: list[dict[str, object]] = []
        if isinstance(parsed, dict):
            data = parsed.get("data")
            if isinstance(data, list):
                items = [item for item in data if isinstance(item, dict)]

        for item in items:
            href = str(item.get("url", "")).strip()
            name = str(item.get("name", "")).strip()
            if not href or not name or not self._watch_href_pattern.match(href):
                continue
            if href in seen:
                continue
            seen.add(href)
            results.append(AnimeResult(title=unescape(name), url=f"{base_url}{href}", source=self.name))
            if len(results) >= limit:
                return
