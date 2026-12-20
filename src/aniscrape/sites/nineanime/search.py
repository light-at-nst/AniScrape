from __future__ import annotations

from urllib.parse import quote_plus

from aniscrape.models import AnimeResult
from aniscrape.sites.base import SiteProvider

from .shared import fetch_html, search_results


class NineAnimeSource(SiteProvider):
    name = "9anime"
    priority = 130
    _base_url = "https://9anime.org.lv"

    def search(self, query: str, limit: int = 10) -> list[AnimeResult]:
        html = fetch_html(f"{self._base_url}/?s={quote_plus(query.strip())}")
        results = [
            AnimeResult(title=title, url=url, source=self.name)
            for title, url in search_results(html)[: max(1, limit)]
        ]
        return results
