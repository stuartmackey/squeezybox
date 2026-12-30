"""Album release years and disc numbers, for putting an artist's albums in date order.

Sonos sends neither, so they come from the music files' own tags when the server can
read the library (``sonos.music_path``), and otherwise from MusicBrainz. The original
release date (ORIGINALDATE, or TDOR in MP3 files) is preferred to the ordinary date, so
reissues sort by when the album first came out. Files are only ever read.

Lookups are prepared in the background; the browsing code asks synchronously and gets
None for anything not known yet, which sorts last.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any

from .api.lookup import ArtworkLookup, clean_album, normalise

log = logging.getLogger(__name__)

AUDIO_SUFFIXES = {".mp3", ".flac", ".m4a", ".mp4", ".aac", ".ogg", ".oga", ".opus", ".wma"}
YEAR = re.compile(r"(1[89]\d\d|20\d\d)")
MISS_RETRY_SECONDS = 30 * 24 * 3600


def year_of(text: str | None) -> int | None:
    match = YEAR.search(text or "")
    return int(match.group(1)) if match else None


def number_of(text: str | None) -> int | None:
    """ "4", "4/13" or "04" as 4."""
    match = re.match(r"\s*(\d+)", text or "")
    return int(match.group(1)) if match else None


def album_key(album: str) -> str:
    return normalise(clean_album(album))


def read_tags(path: Path) -> dict[str, Any] | None:
    """Blocking: the tags needed from one music file, or None if it has none."""
    import mutagen

    try:
        audio = mutagen.File(path, easy=True)
    except Exception as exc:  # mutagen raises many kinds of error for odd files
        log.debug("Could not read tags from %s: %s", path, exc)
        return None
    if audio is None or not audio.tags:
        return None

    def first(name: str) -> str:
        values = audio.tags.get(name) or []
        return str(values[0]) if values else ""

    album = first("album")
    if not album:
        return None
    return {
        "album": album,
        "artist": first("albumartist") or first("artist"),
        "title": first("title"),
        "track": number_of(first("tracknumber")),
        "disc": number_of(first("discnumber")),
        "year": year_of(first("originaldate")) or year_of(first("date")),
    }


class TagIndex:
    """Tags read from the music library, cached by file modification time."""

    def __init__(self, music_path: Path, cache_path: Path) -> None:
        self.music_path = music_path
        self.cache_path = cache_path
        self._files: dict[str, dict[str, Any]] = {}
        self._years: dict[tuple[str, str], int] = {}
        self._album_years: dict[str, set[int]] = {}
        self._discs: dict[tuple[str, int, str], int] = {}

    def available(self) -> bool:
        return self.music_path.is_dir()

    def scan(self) -> int:
        """Blocking: read new and changed files. Returns the number of files known."""
        try:
            cached = json.loads(self.cache_path.read_text())
            if not isinstance(cached, dict):
                cached = {}
        except (OSError, ValueError):
            cached = {}
        files: dict[str, dict[str, Any]] = {}
        changed = 0
        for path in self.music_path.rglob("*"):
            if path.suffix.lower() not in AUDIO_SUFFIXES or not path.is_file():
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            name = str(path.relative_to(self.music_path))
            entry = cached.get(name)
            if not entry or entry.get("mtime") != mtime:
                entry = {"mtime": mtime, "tags": read_tags(path)}
                changed += 1
            files[name] = entry
        if changed or len(files) != len(cached):
            try:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.cache_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(files))
                tmp.replace(self.cache_path)
            except OSError as exc:
                log.warning("Could not save the music tag cache: %s", exc)
        self._index(files)
        log.info("Read music tags: %d files, %d changed", len(files), changed)
        return len(files)

    def _index(self, files: dict[str, dict[str, Any]]) -> None:
        years: dict[tuple[str, str], int] = {}
        album_years: dict[str, set[int]] = {}
        discs: dict[tuple[str, int, str], int] = {}
        for entry in files.values():
            tags = entry.get("tags")
            if not tags:
                continue
            album = album_key(tags["album"])
            if tags.get("year"):
                key = (normalise(tags.get("artist") or ""), album)
                # An album's year is its earliest track's, for albums tagged unevenly.
                years[key] = min(years.get(key, tags["year"]), tags["year"])
                album_years.setdefault(album, set()).add(years[key])
            if tags.get("disc") and tags.get("track"):
                discs[(album, tags["track"], normalise(tags.get("title") or ""))] = tags["disc"]
        self._files = files
        self._years, self._album_years, self._discs = years, album_years, discs

    def year(self, artist: str, album: str) -> int | None:
        key = album_key(album)
        found = self._years.get((normalise(artist), key))
        if found:
            return found
        # Artist names differ between Sonos and the tags at times ("Beatles" or
        # "Paul Weller feat. ..."); an album name with one year is enough.
        candidates = self._album_years.get(key, set())
        return next(iter(candidates)) if len(candidates) == 1 else None

    def disc(self, album: str, track: int | None, title: str) -> int | None:
        if not track:
            return None
        return self._discs.get((album_key(album), track, normalise(title)))


class AlbumDates:
    """Release years from the tags, with MusicBrainz for albums the tags cannot answer."""

    def __init__(
        self,
        cache_dir: Path,
        tags: TagIndex | None = None,
        lookup: ArtworkLookup | None = None,
    ) -> None:
        self.tags = tags
        self.lookup = lookup
        self._path = cache_dir / "release-years.json"
        self._years: dict[str, dict[str, Any]] = self._load()

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self._path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._years, indent=1))
            tmp.replace(self._path)
        except OSError as exc:
            log.warning("Could not save release years: %s", exc)

    def year(self, artist: str, album: str) -> int | None:
        if self.tags:
            found = self.tags.year(artist, album)
            if found:
                return found
        entry = self._years.get(ArtworkLookup.key(artist, album))
        return entry.get("year") if entry else None

    def disc(self, album: str, track: int | None, title: str) -> int | None:
        return self.tags.disc(album, track, title) if self.tags else None

    async def prepare(self, albums: Callable[[], Awaitable[Iterable[tuple[str, str]]]]) -> None:
        """Read the tags, then look up online any album they leave without a year."""
        if self.tags and self.tags.available():
            try:
                await asyncio.to_thread(self.tags.scan)
            except OSError as exc:
                log.warning("Could not read the music library's tags: %s", exc)
        if not self.lookup:
            return
        try:
            wanted = list(await albums())
        except Exception as exc:
            log.info("Could not list albums for release years: %s", exc)
            return
        for artist, album in wanted:
            if self.year(artist, album) or not artist or not album:
                continue
            key = ArtworkLookup.key(artist, album)
            entry = self._years.get(key)
            if entry and time.time() - entry.get("at", 0) < MISS_RETRY_SECONDS:
                continue  # looked up recently and not found
            try:
                found = await self.lookup.release_year(artist, album)
            except Exception as exc:
                log.info("Release year lookup failed for %s - %s: %s", artist, album, exc)
                return  # a network problem: try again next time
            self._years[key] = {"artist": artist, "album": album, "year": found, "at": time.time()}
            self._save()
