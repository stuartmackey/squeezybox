"""Artwork proxy: fetches from trusted sources only, and caches the results.

The display never fetches artwork from third parties directly. Allowed sources are the
discovered Sonos speakers (port 1400) and a configured list of streaming artwork hosts.
"""

from __future__ import annotations

import ipaddress
import logging
from collections import OrderedDict
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx

log = logging.getLogger(__name__)

MAX_BYTES = 5 * 1024 * 1024
CACHE_ENTRIES = 200
TIMEOUT = httpx.Timeout(5.0, connect=3.0)


class ArtworkError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class ArtworkProxy:
    def __init__(self, speaker_hosts: Callable[[], set[str]], external_hosts: list[str]) -> None:
        self.speaker_hosts = speaker_hosts
        self.external_hosts = {h.lower() for h in external_hosts}
        self._cache: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._client = httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)

    async def close(self) -> None:
        await self._client.aclose()

    def is_allowed(self, url: str) -> bool:
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            return False
        host = (parts.hostname or "").lower()
        if parts.scheme not in ("http", "https") or not host or parts.username:
            return False
        if host in self.speaker_hosts():
            return parts.scheme == "http" and port == 1400
        if host in self.external_hosts:
            try:
                ipaddress.ip_address(host)
                return False  # external entries must be names, not addresses
            except ValueError:
                return parts.scheme == "https" and port in (None, 443)
        return False

    async def fetch(self, url: str) -> tuple[bytes, str]:
        if not self.is_allowed(url):
            raise ArtworkError(403, "Artwork source not allowed")
        if url in self._cache:
            self._cache.move_to_end(url)
            return self._cache[url]
        try:
            async with self._client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise ArtworkError(502, f"Artwork source returned {response.status_code}")
                content_type = response.headers.get("content-type", "").split(";")[0].strip()
                if not content_type.startswith("image/") or content_type == "image/svg+xml":
                    raise ArtworkError(502, "Artwork source did not return an image")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise ArtworkError(502, "Artwork too large")
        except httpx.HTTPError as exc:
            log.info("Artwork fetch failed for %s: %s", url, exc)
            raise ArtworkError(504, "Artwork source unavailable") from exc
        result = (bytes(body), content_type)
        self._cache[url] = result
        if len(self._cache) > CACHE_ENTRIES:
            self._cache.popitem(last=False)
        return result
