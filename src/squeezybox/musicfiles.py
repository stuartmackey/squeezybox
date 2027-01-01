"""The music files behind Sonos library addresses: their artwork, and whether they exist.

Used when the server can read the library itself (``sonos.music_path``). Speakers do not
always serve the artwork embedded in a file, and a queue keeps the address a file had when
it was added, so a file moved since then plays nothing and loses its details. Files are
only ever read, and never outside the music folder.
"""

from __future__ import annotations

import base64
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

log = logging.getLogger(__name__)

AUDIO_SUFFIXES = {".mp3", ".flac", ".m4a", ".mp4", ".aac", ".ogg", ".oga", ".opus", ".wma"}
COVER_NAMES = ("cover", "folder", "front")  # picture files beside the music, best first
COVER_SUFFIXES = {".jpg", ".jpeg", ".png"}
MAX_BYTES = 5 * 1024 * 1024
FRONT_COVER = 3  # the picture type in ID3 and FLAC tags
SHARE = "x-file-cifs://"

# "05. ", "05 - ", "1-05 " or "05 " before a title, but not the number in "99 Problems".
TRACK_NUMBER = re.compile(r"^(?:\d{1,3}(?:\.|\s+-)\s+|\d{1,2}[-.]\d{2}\s+|0\d\s+)")
# What follows a dash in "Song - Live", so the song is not taken for the artist.
VERSION = re.compile(r"\b(live|remix|mix|remaster\w*|version|edit|demo|acoustic)\b", re.IGNORECASE)


def file_name(uri: str) -> str:
    return unquote(uri).rsplit("/", 1)[-1]


def from_file_name(title: str, uri: str) -> tuple[str, str] | None:
    """(title, artist) worked out from a title that is only the file's name, which is
    what Sonos gives for a file it cannot read: "05. Sting - Roxanne.mp3". The artist is
    empty if the name has none. None if the title is a proper one."""
    stem, dot, suffix = title.rpartition(".")
    if f"{dot}{suffix}".lower() not in AUDIO_SUFFIXES or title != file_name(uri):
        return None
    name = TRACK_NUMBER.sub("", stem).strip() or stem
    artist, dash, song = name.partition(" - ")
    if dash and artist.strip() and song.strip() and not VERSION.search(song):
        return song.strip(), artist.strip()
    return name, ""


def image_type(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def embedded_pictures(audio: Any) -> list[bytes]:
    """The pictures in a file opened by mutagen, front cover first."""
    from mutagen.flac import Picture

    pictures = list(getattr(audio, "pictures", None) or [])  # FLAC
    tags = audio.tags
    if hasattr(tags, "getall"):  # ID3
        pictures += tags.getall("APIC")
    elif tags:
        for encoded in tags.get("metadata_block_picture") or []:  # Ogg
            pictures.append(Picture(base64.b64decode(encoded)))
    pictures.sort(key=lambda p: p.type != FRONT_COVER)
    found = [bytes(p.data) for p in pictures]
    if tags and not hasattr(tags, "getall"):
        found += [bytes(cover) for cover in tags.get("covr") or []]  # MP4
    return found


class MusicFiles:
    """Blocking: call from a worker thread."""

    def __init__(self, music_path: Path) -> None:
        self.music_path = music_path

    def locate(self, uri: str) -> Path | None:
        """Where a library address (x-file-cifs://server/share/...) is on this machine,
        whether or not the file exists. None if it is not a music file in the folder."""
        if not uri.startswith(SHARE):
            return None
        parts = unquote(uri[len(SHARE) :]).split("/", 2)
        if len(parts) < 3 or "\0" in parts[2]:
            return None
        root = self.music_path.resolve()
        path = (root / parts[2]).resolve()
        if not path.is_relative_to(root) or path.suffix.lower() not in AUDIO_SUFFIXES:
            return None
        return path

    def missing(self, uri: str) -> bool:
        """Whether the file has certainly gone: False if that cannot be told."""
        try:
            path = self.locate(uri)
            return path is not None and self.music_path.is_dir() and not path.exists()
        except OSError:
            return False

    def artwork(self, url: str) -> tuple[bytes, str] | None:
        """The cover for a speaker's artwork address (/getaa?u=<library address>): the
        picture embedded in the file, or else a cover.jpg or similar beside it."""
        parts = urlsplit(url)
        if parts.path != "/getaa":
            return None
        # Not parse_qs, which would turn a plus sign in a file name into a space.
        query = dict(p.partition("=")[::2] for p in parts.query.split("&"))
        try:
            path = self.locate(unquote(query.get("u", "")))
            if path is None or not path.is_file():
                return None
            return self._embedded(path) or self._beside(path)
        except OSError as exc:
            log.info("Could not read artwork for %s: %s", url, exc)
            return None

    @staticmethod
    def _embedded(path: Path) -> tuple[bytes, str] | None:
        import mutagen

        try:
            audio = mutagen.File(path)
            pictures = embedded_pictures(audio) if audio is not None else []
        except Exception as exc:  # mutagen raises many kinds of error for odd files
            log.debug("Could not read artwork from %s: %s", path, exc)
            return None
        for data in pictures:
            kind = image_type(data)
            if kind and len(data) <= MAX_BYTES:
                return data, kind
        return None

    def _beside(self, path: Path) -> tuple[bytes, str] | None:
        covers = {
            p.stem.lower(): p for p in path.parent.iterdir() if p.suffix.lower() in COVER_SUFFIXES
        }
        root = self.music_path.resolve()
        for name in COVER_NAMES:
            cover = covers.get(name)
            if not cover or not cover.resolve().is_relative_to(root):
                continue
            if cover.stat().st_size > MAX_BYTES:
                continue
            data = cover.read_bytes()
            kind = image_type(data)
            if kind:
                return data, kind
        return None
