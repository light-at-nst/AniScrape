from __future__ import annotations

import json
from html import unescape
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from aniscrape.models import AnimeResult
from aniscrape.sites.base import SiteProvider


class AnikageSource(SiteProvider):
    name = "anikage"
    priority = 120
    _graphql_url = "https://graphql.anilist.co"
    _base_url = "https://anikage.cc"
    _query = """
    query SearchAnime($search: String, $page: Int, $perPage: Int, $type: MediaType) {
      Page(page: $page, perPage: $perPage) {
        media(search: $search, type: $type, sort: SEARCH_MATCH) {
          id
          format
          title {
            english
            romaji
            native
          }
        }
      }
    }
    """

    def search(self, query: str, limit: int = 10) -> list[AnimeResult]:
        payload = {
            "query": self._query,
            "variables": {
                "search": query.strip(),
                "page": 1,
                "perPage": max(1, limit),
                "type": "ANIME",
            },
        }
        req = Request(
            self._graphql_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
            },
            method="POST",
        )
        with urlopen(req, timeout=20) as response:
            parsed = json.loads(response.read().decode("utf-8", errors="ignore"))

        media_items = parsed.get("data", {}).get("Page", {}).get("media", [])
        results: list[AnimeResult] = []
        seen: set[int] = set()
        for item in media_items:
            if not isinstance(item, dict):
                continue
            media_id = item.get("id")
            if not isinstance(media_id, int) or media_id in seen:
                continue
            seen.add(media_id)
            titles = item.get("title") or {}
            if not isinstance(titles, dict):
                titles = {}
            title = titles.get("english") or titles.get("romaji") or titles.get("native") or str(media_id)
            title = unescape(str(title)).strip()
            results.append(
                AnimeResult(
                    title=title,
                    url=urljoin(self._base_url, f"/anime/watch/{media_id}"),
                    source=self.name,
                )
            )
            if len(results) >= limit:
                break
        return results
