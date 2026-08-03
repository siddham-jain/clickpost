"""Capture sources. Each module exposes collect(account, fetcher, taxonomy, settings)."""

from . import jobs, news, newsroom, policy, storefront, techstack, util

__all__ = ["jobs", "news", "newsroom", "policy", "storefront", "techstack", "util"]
