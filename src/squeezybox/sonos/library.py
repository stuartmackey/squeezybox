"""Browsing the Sonos music library index and favourites.

Uses the speakers' own library index; there is no separate indexing system. Items carry
their DIDL metadata in ``ref`` so they can be queued later, including from presets.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, Protocol
from urllib.parse import unquote
from xml.sax.saxutils import escape

from soco import SoCo
from soco.data_structures import DidlObject, to_didl_string
from soco.music_library import MusicLibrary

from ..musicfiles import from_file_name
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
    reference = getattr(fav, "reference", None)
    # A folder from a service that needs the Sonos app's sign-in, such as Sonos Radio's
    # "Trending Now": there is nothing to play, and its contents cannot be read here.
    folder = not uri and reference is not None and not getattr(reference, "resources", None)
    description = getattr(fav, "description", "") or ""
    return LibraryItem(
        id=f"favourite:{index}",
        title=fav.title,
        kind="radio" if radio else "favourite",
        subtitle="Radio"
        if radio
        else (f"{description}: Sonos app only" if folder else description),
        art_url=_art(ml, fav),
        playable=not folder,
        ref={
            "favourite_uri": uri,
            "favourite_meta": getattr(fav, "resource_meta_data", "") or "",
            "didl": to_didl_string(fav.reference) if getattr(fav, "reference", None) else "",
            "radio": radio,
        },
    )


class Dates(Protocol):
    """Album release years and disc numbers (``albumdates.AlbumDates``)."""

    def year(self, artist: str, album: str) -> int | None: ...

    def disc(self, album: str, track: int | None, title: str) -> int | None: ...


# Sonos lists an artist's albums, and the tracks in the artist's "All" list (whose id
# ends in "/"), by title. Both are put in album order instead: by release year when
# known, then by name, with each album's tracks in disc and track order.
LIST_LIMIT = 2000
UNDATED = 9999
COVERS = 4  # albums shown as the artwork of an artist, or of their "All" list


def is_all_tracks(object_id: str) -> bool:
    return object_id.startswith("A:") and object_id.endswith("/")


def is_artist(object_id: str) -> bool:
    """An artist's albums: A:ALBUMARTIST/<artist> or A:GENRE/<genre>/<artist>."""
    if object_id.endswith("/"):
        return False
    for prefix, depth in (("A:ALBUMARTIST/", 1), ("A:GENRE/", 2)):
        if object_id.startswith(prefix):
            return len(object_id[len(prefix) :].split("/")) == depth
    return False


def artist_name(object_id: str) -> str:
    return unquote(object_id.rstrip("/").rsplit("/", 1)[-1])


def browse_all(ml: MusicLibrary, object_id: str) -> list[DidlObject]:
    found: list[DidlObject] = []
    while len(found) < LIST_LIMIT:
        page = ml.browse(SimpleNamespace(item_id=object_id), start=len(found), max_items=100)
        found.extend(page)
        total = getattr(page, "total_matches", len(found))
        if not page or len(found) >= total:
            break
    return found


def _number(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def all_tracks(ml: MusicLibrary, object_id: str, dates: Dates | None = None) -> list[DidlObject]:
    """Blocking: every track in an artist's "All" list, in album order."""
    artist = artist_name(object_id)

    def order(track: DidlObject) -> tuple[int, str, int, int, str]:
        album = getattr(track, "album", "") or ""
        number = _number(getattr(track, "original_track_number", None))
        year = dates.year(artist, album) if dates else None
        disc = dates.disc(album, number, track.title) if dates else None
        return (year or UNDATED, album.casefold(), disc or 0, number, track.title.casefold())

    return sorted(browse_all(ml, object_id), key=order)


def _by_date(albums: list[DidlObject], artist: str, dates: Dates | None) -> list[DidlObject]:
    def order(album: DidlObject) -> tuple[int, str]:
        year = dates.year(artist, album.title) if dates else None
        return (year or UNDATED, album.title.casefold())

    return sorted(albums, key=order)


def artist_albums(ml: MusicLibrary, object_id: str, dates: Dates) -> list[DidlObject]:
    """Blocking: an artist's "All" entry, then their albums oldest first."""
    artist = artist_name(object_id)
    children = browse_all(ml, object_id)
    albums = _by_date([c for c in children if _kind(c) == "album"], artist, dates)
    others = [c for c in children if _kind(c) != "album"]
    if len(albums) == 1 and others:
        others = [o for o in others if not _same_tracks(ml, o, albums[0])]
    return others + albums


def _track_count(ml: MusicLibrary, obj: DidlObject) -> int:
    page = ml.browse(SimpleNamespace(item_id=obj.item_id), start=0, max_items=1)
    return getattr(page, "total_matches", -1)


def _same_tracks(ml: MusicLibrary, everything: DidlObject, album: DidlObject) -> bool:
    """Whether an artist's "All" list only repeats their one album, so can be left out.
    It can hold more: songs with no album."""
    return is_all_tracks(everything.item_id) and (
        0 < _track_count(ml, everything) == _track_count(ml, album)
    )


def _covers(ml: MusicLibrary, albums: list[DidlObject]) -> list[dict[str, str]]:
    return [
        {"art_url": art, "artist": getattr(a, "creator", "") or "", "album": a.title}
        for a in albums
        if (art := _art(ml, a))
    ][:COVERS]


def _artist_item(ml: MusicLibrary, obj: DidlObject, albums: list[DidlObject]) -> LibraryItem:
    """An entry in an artist's list; "All" has the covers of the first few albums."""
    item = to_item(ml, obj)
    if is_all_tracks(obj.item_id) and not item.art_url:
        item.covers = _covers(ml, albums)
    return item


def _add_artist_covers(ml: MusicLibrary, items: list[LibraryItem], dates: Dates | None) -> None:
    """Blocking: give the artists in a list their albums' covers, as Sonos has no artwork
    for artists. One read of the album list serves them all."""
    artists = [i for i in items if i.kind == "artist" and not i.art_url]
    if not artists:
        return
    try:
        albums = browse_all(ml, ROOT_IDS["albums"])
    except Exception as exc:  # the list is still useful without pictures
        log.info("Could not read the albums for the artists' covers: %s", exc)
        return
    by_artist: dict[str, list[DidlObject]] = {}
    for album in albums:
        by_artist.setdefault(getattr(album, "creator", "") or "", []).append(album)
    for item in artists:
        item.covers = _covers(ml, _by_date(by_artist.get(item.title, []), item.title, dates))


def browse(
    speaker: SoCo, container_id: str, start: int, count: int, dates: Dates | None = None
) -> Page:
    """Blocking: call from a worker thread."""
    ml = speaker.music_library
    if container_id in ("favourites", "radio"):
        result = ml.get_sonos_favorites(complete_result=True)
        items = [_favourite_item(ml, fav, i) for i, fav in enumerate(result)]
        if container_id == "radio":
            items = [i for i in items if i.kind == "radio"]
        return Page(items[start : start + count], len(items), start)

    object_id = ROOT_IDS.get(container_id, container_id)
    if dates and is_artist(object_id):
        entries = artist_albums(ml, object_id, dates)
        albums = [e for e in entries if _kind(e) == "album"]
        items = [_artist_item(ml, obj, albums) for obj in entries[start : start + count]]
        return Page(items, len(entries), start)
    if is_all_tracks(object_id):
        tracks = all_tracks(ml, object_id, dates)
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
    _add_artist_covers(ml, items, dates)
    total = getattr(result, "total_matches", len(items))
    return Page(items, total, start)


def _queue_item(ml: MusicLibrary, obj: DidlObject, item_id: str) -> LibraryItem:
    """A queue entry; one for a moved or unreadable file has only the file's name."""
    item = to_item(ml, obj, item_id=item_id)
    resources = getattr(obj, "resources", None)
    named = from_file_name(item.title, resources[0].uri) if resources else None
    if named and not item.subtitle:
        return replace(item, title=named[0], subtitle=named[1])
    return item


def queue_page(speaker: SoCo, start: int, count: int) -> Page:
    ml = speaker.music_library
    result = speaker.get_queue(start=start, max_items=count, full_album_art_uri=True)
    items = [_queue_item(ml, obj, f"queue:{start + n}") for n, obj in enumerate(result)]
    return Page(items, getattr(result, "total_matches", len(items)), start)


# TuneIn, browsed through the speaker's own TuneIn service, which needs no sign-in.
# Folders have ids "tunein:<TuneIn id>"; stations play by stream address like a radio
# favourite, so presets and Now Playing treat them the same.
TUNEIN = "tunein:"
TUNEIN_ROOT = "root"
TUNEIN_SERVICE_ID = 254
TUNEIN_DESC = "SA_RINCON65031_"
TUNEIN_LIMIT = 500


def tunein_station_ref(station_id: str, title: str) -> dict[str, Any]:
    uri = f"x-sonosapi-stream:{station_id}?sid={TUNEIN_SERVICE_ID}&flags=8224&sn=0"
    meta = (
        '<DIDL-Lite xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" '
        'xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/" '
        'xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/">'
        f'<item id="F00092020{escape(station_id)}" parentID="L" restricted="true">'
        f"<dc:title>{escape(title)}</dc:title>"
        "<upnp:class>object.item.audioItem.audioBroadcast</upnp:class>"
        '<desc id="cdudn" nameSpace="urn:schemas-rinconnetworks-com:metadata-1-0/">'
        f"{TUNEIN_DESC}</desc></item></DIDL-Lite>"
    )
    return {"favourite_uri": uri, "favourite_meta": meta, "didl": "", "radio": True}


def tunein_items(service: Any, folder_id: str) -> list[LibraryItem]:
    """Blocking: a TuneIn folder's contents, as folders to open and stations to play."""
    found: list[Any] = []
    while len(found) < TUNEIN_LIMIT:
        page = list(service.get_metadata(item=folder_id, index=len(found), count=100))
        found.extend(page)
        if len(page) < 100:
            break
    items = []
    for entry in found:
        meta = getattr(entry, "metadata", {}) or {}
        entry_id, title = meta.get("id", ""), meta.get("title") or getattr(entry, "title", "")
        art = meta.get("album_art_uri", "") or ""
        if not entry_id or not title:
            continue
        if meta.get("item_type") == "stream":
            items.append(
                LibraryItem(
                    id=f"{TUNEIN}station:{entry_id}",
                    title=title,
                    kind="radio",
                    subtitle="Radio",
                    art_url=art,
                    playable=True,
                    ref=tunein_station_ref(entry_id, title),
                )
            )
        elif meta.get("can_enumerate"):
            items.append(
                LibraryItem(
                    id=f"{TUNEIN}{entry_id}",
                    title=title,
                    kind="category",
                    art_url=art,
                    browsable=True,
                )  # fmt: skip
            )
    return items


def didl_object(item: LibraryItem) -> DidlObject:
    from soco.data_structures_entry import from_didl_string

    didl = item.ref.get("didl")
    if not didl:
        raise BackendError(f"{item.title} can't be queued")
    objects = from_didl_string(didl)
    if not objects:
        raise BackendError(f"{item.title} can't be queued")
    return objects[0]
