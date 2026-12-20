from __future__ import annotations

from abc import ABC, abstractmethod

from aniscrape.models import AnimeResult


class SiteProvider(ABC):
    name: str
    priority: int

    @abstractmethod
    def search(self, query: str, limit: int = 10) -> list[AnimeResult]:
        raise NotImplementedError


SourceProvider = SiteProvider
