from dataclasses import dataclass


@dataclass(slots=True)
class AnimeResult:
    title: str
    url: str
    source: str
