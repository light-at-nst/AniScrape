from __future__ import annotations

from aniscrape.models import AnimeResult
from aniscrape.sites.base import SiteProvider


class AnimePaheSource(SiteProvider):
    name = "animepahe"
    priority = 40

    def search(self, query: str, limit: int = 10) -> list[AnimeResult]:
        return []


class GogoAnimeSource(SiteProvider):
    name = "gogoanime"
    priority = 30

    def search(self, query: str, limit: int = 10) -> list[AnimeResult]:
        return []
