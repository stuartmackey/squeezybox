"""Album artwork lookup for music with no embedded artwork, and album release years.

When a speaker has no artwork for an album, look it up by artist and album name:
MusicBrainz and the Cover Art Archive first, then Apple's iTunes Search API. Results,
including "not found", are kept on disk so each album is looked up at most once (misses
are retried after a month). Only the artist and album names are sent. The same
MusicBrainz search gives an album's first release year (see ``albumdates.py``).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import unicodedata
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "Squeezybox/0.1 (personal Sonos controller)"
MUSICBRAINZ = "https://musicbrainz.org/ws/2/release-group/"
COVER_ART = "https://coverartarchive.org/release-group/{id}/front-500"
ITUNES = "https://itunes.apple.com/search"
IMAGE_HOSTS = (
    "coverartarchive.org",
    "archive.org",  # Cover Art Archive images are served from *.archive.org
    "mzstatic.com",  # iTunes artwork
)
MAX_BYTES = 5 * 1024 * 1024
MISS_RETRY_SECONDS = 30 * 24 * 3600
MUSICBRAINZ_INTERVAL = 1.1  # MusicBrainz allows one request per second
MIN_SCORE = 90
TIMEOUT = httpx.Timeout(8.0, connect=4.0)

# Edition notes that stop a search matching, e.g. "Ten (Disc 1 of 2)" or "Born to Run
# [Remastered]".
EDITION = re.compile(
    r"\s*[\(\[][^\)\]]*\b(disc|cd|remaster\w*|deluxe|edition|expanded|bonus|anniversary|"
    r"special|reissue|mono|stereo|version|sbm)\b[^\)\]]*[\)\]]",
    re.IGNORECASE,
)
DISC_SUFFIX = re.compile(r"\s*[-,:]?\s*\b(disc|cd)\s*\d+\s*$", re.IGNORECASE)


def clean_album(album: str) -> str:
    cleaned = DISC_SUFFIX.sub("", EDITION.sub("", album)).strip()
    return cleaned or album.strip()


def normalise(text: str) -> str:
    """Comparison form: no accents, case, punctuation or leading "the"."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"&", " and ", text.casefold())
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    text = re.sub(r"^the\s+", "", text.strip())
    return re.sub(r"\s+", " ", text)


def names_match(wanted: str, found: str) -> bool:
    a, b = normalise(wanted), normalise(found)
    return bool(a and b) and (a == b or a.startswith(b) or b.startswith(a))


def lucene(text: str) -> str:
    return '"' + re.sub(r'([\\"])', r"\\\1", text) + '"'


def image_host_allowed(url: httpx.URL) -> bool:
    host = url.host.lower()
    return url.scheme == "https" and any(
        host == allowed or host.endswith("." + allowed) for allowed in IMAGE_HOSTS
    )


def raise_if_busy(response: httpx.Response) -> None:
    """A rate limit or server fault is not an answer, so must not be cached as a miss."""
    if response.status_code == 429 or response.status_code >= 500:
        raise httpx.HTTPStatusError(
            f"HTTP {response.status_code}", request=response.request, response=response
        )


class ArtworkLookup:
    def __init__(self, cache_dir: Path, client: httpx.AsyncClient | None = None) -> None:
        self.cache_dir = cache_dir
        self._client = client or httpx.AsyncClient(
            timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=False
        )
        self._index_path = cache_dir / "index.json"
        self._index: dict[str, dict[str, Any]] = self._load_index()
        self._inflight: dict[str, asyncio.Task[tuple[bytes, str] | None]] = {}
        self._mb_lock = asyncio.Lock()
        self._mb_last = 0.0

    async def close(self) -> None:
        await self._client.aclose()

    # Cache --------------------------------------------------------------------------

    def _load_index(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self._index_path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_index(self) -> None:
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = self._index_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._index, indent=1))
            tmp.replace(self._index_path)
        except OSError as exc:
            log.warning("Could not save artwork cache index: %s", exc)

    @staticmethod
    def key(artist: str, album: str) -> str:
        raw = f"{normalise(artist)}|{normalise(clean_album(album))}"
        return hashlib.sha1(raw.encode()).hexdigest()

    def _cached(self, key: str) -> tuple[bool, tuple[bytes, str] | None]:
        """(known, image): known is False when the album still needs looking up."""
        entry = self._index.get(key)
        if not entry:
            return False, None
        if not entry.get("found"):
            return time.time() - entry.get("at", 0) < MISS_RETRY_SECONDS, None
        try:
            return True, ((self.cache_dir / f"{key}.img").read_bytes(), entry["type"])
        except (OSError, KeyError):
            return False, None

    def _store(self, key: str, artist: str, album: str, result: tuple[bytes, str] | None,
               source: str) -> None:  # fmt: skip
        entry: dict[str, Any] = {"artist": artist, "album": album, "at": time.time()}
        if result:
            try:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                (self.cache_dir / f"{key}.img").write_bytes(result[0])
            except OSError as exc:
                log.warning("Could not save artwork: %s", exc)
                return
            entry.update(found=True, type=result[1], source=source)
        else:
            entry["found"] = False
        self._index[key] = entry
        self._save_index()

    # Lookup -------------------------------------------------------------------------

    async def find(self, artist: str, album: str) -> tuple[bytes, str] | None:
        artist, album = artist.strip(), album.strip()
        if not artist or not album:
            return None
        key = self.key(artist, album)
        known, cached = self._cached(key)
        if known:
            return cached
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.create_task(self._lookup(key, artist, album))
            self._inflight[key] = task
            task.add_done_callback(lambda _: self._inflight.pop(key, None))
        return await asyncio.shield(task)

    async def _lookup(self, key: str, artist: str, album: str) -> tuple[bytes, str] | None:
        search = clean_album(album)
        failed = False
        for source, finder in (("musicbrainz", self._musicbrainz), ("itunes", self._itunes)):
            try:
                result = await finder(artist, search)
            except httpx.HTTPError as exc:
                log.info("Artwork lookup via %s failed for %s - %s: %s",
                         source, artist, search, exc)  # fmt: skip
                failed = True
                continue
            if result:
                log.info("Found artwork for %s - %s via %s", artist, search, source)
                self._store(key, artist, album, result, source)
                return result
        if failed:
            return None  # not a definite answer: do not record a miss
        log.info("No artwork found for %s - %s", artist, search)
        self._store(key, artist, album, None, "")
        return None

    async def _release_groups(self, artist: str, album: str) -> list[dict[str, Any]]:
        """MusicBrainz release groups that match the artist and album, best first."""
        async with self._mb_lock:
            wait = self._mb_last + MUSICBRAINZ_INTERVAL - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            query = f"releasegroup:{lucene(album)} AND artist:{lucene(artist)}"
            response = await self._client.get(
                MUSICBRAINZ, params={"query": query, "fmt": "json", "limit": "5"}
            )
            self._mb_last = time.monotonic()
        raise_if_busy(response)
        if response.status_code != 200:
            return []
        matches = []
        for group in response.json().get("release-groups", []):
            credit = "".join(
                c.get("name", "") + c.get("joinphrase", "") for c in group.get("artist-credit", [])
            )
            if (
                int(group.get("score", 0)) >= MIN_SCORE
                and names_match(album, group.get("title", ""))
                and names_match(artist, credit)
            ):
                matches.append(group)
        return matches

    async def _musicbrainz(self, artist: str, album: str) -> tuple[bytes, str] | None:
        for group in await self._release_groups(artist, album):
            image = await self._image(COVER_ART.format(id=group["id"]))
            if image:
                return image
        return None

    async def release_year(self, artist: str, album: str) -> int | None:
        """The year an album first came out, from MusicBrainz, or None if not found.
        Network errors are raised, so a failed lookup is not recorded as a miss."""
        for group in await self._release_groups(artist.strip(), clean_album(album.strip())):
            match = re.match(r"(\d{4})", group.get("first-release-date", "") or "")
            if match:
                return int(match.group(1))
        return None

    async def _itunes(self, artist: str, album: str) -> tuple[bytes, str] | None:
        response = await self._client.get(
            ITUNES,
            params={
                "term": f"{artist} {album}",
                "entity": "album",
                "media": "music",
                "limit": "10",
            },
        )
        raise_if_busy(response)
        if response.status_code != 200:
            return None
        for result in response.json().get("results", []):
            if names_match(album, result.get("collectionName", "")) and names_match(
                artist, result.get("artistName", "")
            ):
                url = result.get("artworkUrl100", "")
                if url:
                    return await self._image(url.replace("100x100bb", "600x600bb"))
        return None

    async def _image(self, url: str) -> tuple[bytes, str] | None:
        """Fetch an image from an allowed host, following a few redirects."""
        target = httpx.URL(url)
        for _ in range(4):
            if not image_host_allowed(target):
                log.info("Artwork redirect to unexpected host %s refused", target.host)
                return None
            async with self._client.stream("GET", target) as response:
                if response.is_redirect:
                    target = target.join(response.headers.get("location", ""))
                    continue
                raise_if_busy(response)
                if response.status_code != 200:
                    return None
                content_type = response.headers.get("content-type", "").split(";")[0].strip()
                if content_type not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
                    return None
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        return None
                return bytes(body), content_type
        return None
