"""Framework-agnostic thread-safe TTL cache for fetched HTML pages."""

from __future__ import annotations

import threading
import time
from typing import Callable, Dict, Tuple

from scraper import fetch_html as _fetch_html_uncached


class HtmlCache:
    """In-memory TTL cache for HTML responses keyed by URL."""

    def __init__(self, ttl_seconds: float = 3600.0, max_entries: int = 512) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._lock = threading.RLock()
        self._entries: Dict[str, Tuple[float, str]] = {}
        self._hits = 0
        self._misses = 0

    def _evict_expired(self, now: float) -> None:
        expired = [k for k, (expires_at, _) in self._entries.items() if expires_at <= now]
        for key in expired:
            del self._entries[key]

    def get(self, url: str) -> str | None:
        """Return cached HTML if present and not expired, else None."""
        now = time.monotonic()
        with self._lock:
            item = self._entries.get(url)
            if item is None:
                self._misses += 1
                return None
            expires_at, html_text = item
            if expires_at <= now:
                del self._entries[url]
                self._misses += 1
                return None
            self._hits += 1
            return html_text

    def set(self, url: str, html_text: str) -> None:
        """Store HTML for url, evicting expired or oldest entries if over capacity."""
        now = time.monotonic()
        with self._lock:
            self._evict_expired(now)
            if url not in self._entries and len(self._entries) >= self._max_entries:
                oldest_key = min(self._entries, key=lambda k: self._entries[k][0])
                del self._entries[oldest_key]
            self._entries[url] = (now + self._ttl_seconds, html_text)

    def get_or_fetch(
        self,
        url: str,
        fetcher: Callable[[str], str] = _fetch_html_uncached,
    ) -> str:
        """Return cached HTML or fetch via `fetcher` and cache the result."""
        cached = self.get(url)
        if cached is not None:
            return cached
        html_text = fetcher(url)
        self.set(url, html_text)
        return html_text

    def clear(self) -> int:
        """Remove all cached entries and return how many were cleared."""
        with self._lock:
            count = len(self._entries)
            self._entries.clear()
            return count

    def stats(self) -> Dict[str, float | int]:
        """Return current cache metrics after pruning expired entries."""
        now = time.monotonic()
        with self._lock:
            self._evict_expired(now)
            return {
                "entries": len(self._entries),
                "hits": self._hits,
                "misses": self._misses,
                "ttl_seconds": int(self._ttl_seconds),
            }


html_cache = HtmlCache()


def fetch_html_cached(url: str) -> str:
    """Fetch HTML with the shared TTL cache."""
    return html_cache.get_or_fetch(url)
