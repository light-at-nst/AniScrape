from __future__ import annotations

from aniscrape.sites.anikage import AnikageSource
from aniscrape.sites.base import SiteProvider
from aniscrape.sites.fallbacks import AnimePaheSource, GogoAnimeSource
from aniscrape.sites.hianime import HiAnimeSource
from aniscrape.sites.nineanime import NineAnimeSource

_SITE_PROVIDERS: dict[str, SiteProvider] = {
    provider.name: provider
    for provider in (NineAnimeSource(), AnikageSource(), HiAnimeSource(), AnimePaheSource(), GogoAnimeSource())
}


def available_site_names() -> list[str]:
    return sorted(_SITE_PROVIDERS)


def available_source_names() -> list[str]:
    return available_site_names()


def resolve_sites(site_option: str | None) -> list[SiteProvider]:
    if not site_option or site_option.lower() == "all":
        return sorted(
            _SITE_PROVIDERS.values(),
            key=lambda provider: provider.priority,
            reverse=True,
        )

    requested = [item.strip().lower() for item in site_option.split(",") if item.strip()]
    resolved: list[SiteProvider] = []
    for site_name in requested:
        provider = _SITE_PROVIDERS.get(site_name)
        if provider is None:
            valid = ", ".join(available_site_names())
            raise ValueError(f"Unknown source '{site_name}'. Available sources: {valid}")
        resolved.append(provider)
    return resolved


def resolve_sources(source_option: str | None) -> list[SiteProvider]:
    return resolve_sites(source_option)
