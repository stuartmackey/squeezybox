"""Browsing the Sonos music library index and favourites.

Uses the speakers' own library index; there is no separate indexing system. Items carry
their DIDL metadata in ``ref`` so they can be queued later, including from presets.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

from soco import SoCo
from soco.data_structures import DidlObject, to_didl_string
from soco.music_library import MusicLibrary

from .backend import BackendError
from .models import LibraryItem, Page

log = logging.getLogger(__name__)

# Root containers and the library object IDs they map to.
ROOT_IDS = {
    "artists": "A:ALBUMARTIST",
    "albums": "A:ALBUM",
    "genres": "A:GENRE",
    "tracks": "A:TRACKS",
    "playlists": "A:PLAYLISTS",
}

RADIO_PREFIXES = (
    "x-sonosapi-stream:",
    "x-sonosapi-radio:",
    "x-rincon-mp3radio:",
    "x-sonosapi-hls:",
    "aac:",
    "hls-radio:",
)

KINDS = {
    "object.container.person.musicArtist": "artist",
    "object.container.album.musicAlbum": "album",
    "object.container.genre.musicGenre": "genre",
    "object.container.playlistContainer": "playlist",
    "object.item.audioItem.musicTrack": "track",
}


def _kind(obj: DidlObject) -> str:
    cls = getattr(obj, "item_class", "")
    for prefix, kind in KINDS.items():
        if cls.startswith(prefix):
            return kind
    return "track" if cls.startswith("object.item") else "container"


def _art(ml: MusicLibrary, obj: Any) -> str:
    uri = getattr(obj, "album_art_uri", "") or ""
    if uri and not uri.startswith(("http://", "https://")):
        uri = ml.build_album_art_full_uri(uri)
    return uri


def to_item(ml: MusicLibrary, obj: DidlObject, item_id: str | None = None) -> LibraryItem:
    kind = _kind(obj)
    subtitle = getattr(obj, "creator", "") or ""
    return LibraryItem(
        id=item_id or obj.item_id,
        title=obj.title,
        kind=kind,
        subtitle=subtitle if kind in ("album", "track") else "",
        art_url=_art(ml, obj),
        browsable=kind != "track",
        playable=True,
        ref={"object_id": obj.item_id, "didl": to_didl_string(obj)},
    )


def _favourite_item(ml: MusicLibrary, fav: Any, index: int) -> LibraryItem:
    uri = fav.resources[0].uri if fav.resources else ""
    radio = uri.startswith(RADIO_PREFIXES)
    return LibraryItem(
        id=f"favourite:{index}",
        title=fav.title,
        kind="radio" if radio else "favourite",
        subtitle="Radio" if radio else (getattr(fav, "description", "") or ""),
        art_url=_art(ml, fav),
        playable=True,
        ref={
            "favourite_uri": uri,
            "favourite_meta": getattr(fav, "resource_meta_data", "") or "",
            "didl": to_didl_string(fav.reference) if getattr(fav, "reference", None) else "",
            "radio": radio,
        },
    )


# An artist's "All" list (object.container.playlistContainer.sameArtist), whose ids end
# in "/". Sonos sorts it by track title; it is shown and played in album order instead.
ALL_TRACKS_LIMIT = 2000


def is_all_tracks(object_id: str) -> bool:
    return object_id.startswith("A:") and object_id.endswith("/")


def all_tracks(ml: MusicLibrary, object_id: str) -> list[DidlObject]:
    """Blocking: every track in an artist's "All" list, album by album in track order."""
    tracks: list[DidlObject] = []
    while len(tracks) < ALL_TRACKS_LIMIT:
        page = ml.browse(SimpleNamespace(item_id=object_id), start=len(tracks), max_items=100)
        tracks.extend(page)
        total = getattr(page, "total_matches", len(tracks))
        if not page or len(tracks) >= total:
            break

    def order(track: DidlObject) -> tuple[str, int, str]:
        number = getattr(track, "original_track_number", None)
        try:
            number = int(number)
        except (TypeError, ValueError):
            number = 0
        return ((getattr(track, "album", "") or "").casefold(), number, track.title.casefold())

    return sorted(tracks, key=order)


def browse(speaker: SoCo, container_id: str, start: int, count: int) -> Page:
    """Blocking: call from a worker thread."""
    ml = speaker.music_library
    if container_id in ("favourites", "radio"):
        result = ml.get_sonos_favorites(complete_result=True)
        items = [_favourite_item(ml, fav, i) for i, fav in enumerate(result)]
        if container_id == "radio":
            items = [i for i in items if i.kind == "radio"]
        return Page(items[start : start + count], len(items), start)

    object_id = ROOT_IDS.get(container_id, container_id)
    if is_all_tracks(object_id):
        tracks = all_tracks(ml, object_id)
        result = tracks[start : start + count]
        items = [to_item(ml, obj) for obj in result]
        items = [
            LibraryItem(**{**item.to_dict(), "id": f"{container_id}/{start + n}"})
            for n, item in enumerate(items)
        ]
        return Page(items, len(tracks), start)
    result = ml.browse(SimpleNamespace(item_id=object_id), start=start, max_items=count)
    items = [to_item(ml, obj) for obj in result]
    if container_id not in ROOT_IDS:
        # Children of an album or playlist get positional ids so the controller can
        # play the whole container starting from the chosen track.
        items = [
            LibraryItem(**{**item.to_dict(), "id": f"{container_id}/{start + n}"})
            if item.kind == "track"
            else item
            for n, item in enumerate(items)
        ]
    total = getattr(result, "total_matches", len(items))
    return Page(items, total, start)


def queue_page(speaker: SoCo, start: int, count: int) -> Page:
    ml = speaker.music_library
    result = speaker.get_queue(start=start, max_items=count, full_album_art_uri=True)
    items = [to_item(ml, obj, item_id=f"queue:{start + n}") for n, obj in enumerate(result)]
    return Page(items, getattr(result, "total_matches", len(items)), start)


def didl_object(item: LibraryItem) -> DidlObject:
    from soco.data_structures_entry import from_didl_string

    didl = item.ref.get("didl")
    if not didl:
        raise BackendError(f"{item.title} can't be queued")
    objects = from_didl_string(didl)
    if not objects:
        raise BackendError(f"{item.title} can't be queued")
    return objects[0]
