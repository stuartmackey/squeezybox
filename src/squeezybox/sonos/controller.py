"""Live Sonos backend using SoCo.

All SoCo calls block, so they run in worker threads to keep the event loop free.
Transport commands go to the group coordinator; volume and mute apply to the group.
Nothing here changes playback, volume, grouping or the queue unless a user action
asks for it: discovery and state reads are read-only.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from soco import SoCo
from soco.exceptions import SoCoException

from ..config import SonosConfig
from ..musicfiles import MusicFiles, from_file_name
from . import library
from .backend import BackendError, SonosBackend
from .discovery import discover_speakers, read_topology
from .models import Capabilities, LibraryItem, Page, Playback, Room, Track
from .nowplaying import stream_key

log = logging.getLogger(__name__)

TRANSPORT_STATES = {
    "PLAYING": "playing",
    "PAUSED_PLAYBACK": "paused",
    "STOPPED": "stopped",
    "TRANSITIONING": "transitioning",
}

SOURCES = {
    "LIBRARY": "library",
    "RADIO": "radio",
    "SPOTIFY_CONNECT": "spotify",
    "LINE_IN": "line_in",
    "TV": "tv",
    "AIRPLAY": "streaming",
    "WEB_FILE": "library",
    "NONE": "none",
}

PLAY_MODES = {
    (False, "none"): "NORMAL",
    (False, "all"): "REPEAT_ALL",
    (False, "one"): "REPEAT_ONE",
    (True, "none"): "SHUFFLE_NOREPEAT",
    (True, "all"): "SHUFFLE",
    (True, "one"): "SHUFFLE_REPEAT_ONE",
}
PLAY_MODES_BACK = {v: k for k, v in PLAY_MODES.items()}


def parse_hms(text: str | None) -> float:
    if not text or ":" not in text:
        return 0.0
    try:
        seconds = 0.0
        for part in text.split(":"):
            seconds = seconds * 60 + float(part)
        return seconds
    except ValueError:
        return 0.0


def format_hms(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def capabilities_for(source: str) -> Capabilities:
    if source == "radio":
        return Capabilities(seek=False, next=False, previous=False, queue=False, play_mode=False)
    if source in ("spotify", "streaming"):
        return Capabilities(seek=False, next=True, previous=True, queue=False, play_mode=False)
    if source in ("line_in", "tv", "none"):
        return Capabilities(seek=False, next=False, previous=False, queue=False, play_mode=False)
    return Capabilities()


def _album_ordered(speaker: SoCo, obj: Any, dates: Any = None) -> list[Any] | None:
    """An artist's "All" list as its tracks in album order, or None for anything else."""
    object_id = getattr(obj, "item_id", "") or ""
    if not library.is_all_tracks(object_id):
        return None
    return library.all_tracks(speaker.music_library, object_id, dates)


TUNEIN_CACHE_SECONDS = 10 * 60


class SocoBackend(SonosBackend):
    name = "real"

    def __init__(
        self,
        config: SonosConfig,
        known_ips: list[str] | None = None,
        remember: Callable[[list[str]], None] | None = None,
    ) -> None:
        super().__init__()
        self.config = config
        self._known_ips = list(known_ips or [])
        self._remember = remember
        self._speakers: dict[str, SoCo] = {}  # uid -> speaker
        self._rooms: dict[str, Room] = {}
        self._last_error = ""
        self._last_discovery = 0.0
        self._discovered = 0
        # Release years for putting albums in date order; set by the app when available.
        self.dates: library.Dates | None = None
        self.files: MusicFiles | None = None
        self._tunein: Any = None
        self._tunein_cache: dict[str, tuple[float, list[LibraryItem]]] = {}

    # Discovery -------------------------------------------------------------------------

    async def start(self) -> None:
        await self.rediscover()

    async def rediscover(self) -> list[Room]:
        addresses = list(dict.fromkeys(self.config.manual_ips + self._known_ips))
        speakers = await asyncio.to_thread(
            discover_speakers, self.config.discovery_timeout, addresses
        )
        self._last_discovery = time.time()
        self._discovered = len(speakers)
        if not speakers:
            self._last_error = "No Sonos speakers found"
            log.warning(self._last_error)
            return []
        for speaker in speakers:
            self._speakers[speaker.uid] = speaker  # replacing one at an old address
        return await self.rooms()

    async def rooms(self) -> list[Room]:
        """Refresh topology from any responsive known speaker (one request)."""
        for speaker in list(self._speakers.values()):
            try:
                topology = await asyncio.to_thread(read_topology, speaker)
            except (SoCoException, OSError) as exc:
                log.info("Topology read from %s failed: %s", speaker.ip_address, exc)
                continue
            self._rooms = {room.id: room for room, _ in topology}
            for room, member in topology:
                self._speakers[room.id] = member
            self._last_error = ""
            ips = sorted(room.ip for room in self._rooms.values())
            if ips != sorted(self._known_ips):
                self._known_ips = ips
                if self._remember:
                    self._remember(ips)
            return list(self._rooms.values())
        if self._speakers:
            self._last_error = "No known speaker is responding"
        for room in self._rooms.values():
            room.online = False
        return list(self._rooms.values())

    def _coordinator(self, room_id: str) -> SoCo:
        room = self._rooms.get(room_id)
        if room is None:
            raise BackendError("Unknown room")
        speaker = self._speakers.get(room.coordinator_id)
        if speaker is None:
            raise BackendError(f"{room.name} is not available")
        return speaker

    async def _call(self, room_id: str, fn, *args: Any) -> Any:
        speaker = self._coordinator(room_id)
        try:
            return await asyncio.to_thread(fn, speaker, *args)
        except BackendError:
            raise
        except (SoCoException, OSError) as exc:
            room = self._rooms.get(room_id)
            log.info("Sonos request to %s failed: %s", speaker.ip_address, exc)
            raise BackendError(f"{room.name if room else 'Speaker'} is not responding") from exc

    # State -----------------------------------------------------------------------------

    def _read_playback(self, speaker: SoCo, room_id: str) -> Playback:
        transport = speaker.get_current_transport_info()
        track = speaker.get_current_track_info()
        media = speaker.get_current_media_info()
        group = speaker.group
        uri = track.get("uri") or media.get("uri") or ""
        source = SOURCES.get(speaker.music_source_from_uri(uri), "unknown") if uri else "none"
        title = track.get("title") or ""
        artist = track.get("artist") or ""
        album = track.get("album") or ""
        station = stream = note = ""
        if source == "radio":
            station = media.get("channel") or ""
            stream = stream_key(uri)
            if not artist and " - " in title:
                artist, _, title = title.partition(" - ")
        elif source == "library" and not artist and not album:
            named = from_file_name(title, uri)
            if named:
                title, artist = named
                if self.files and self.files.missing(uri):
                    note = "File moved or missing"
        shuffle, repeat = PLAY_MODES_BACK.get(speaker.play_mode, (False, "none"))
        position = int(track.get("playlist_position") or 0)
        queue_length = speaker.queue_size if source == "library" else 0
        return Playback(
            room_id=room_id,
            state=TRANSPORT_STATES.get(transport.get("current_transport_state", ""), "stopped"),
            track=Track(
                title=title,
                artist=artist,
                album=album,
                art_url=track.get("album_art") or "",
                duration=parse_hms(track.get("duration")),
                station=station,
                stream=stream,
                note=note,
            ),
            source=source,
            elapsed=parse_hms(track.get("position")),
            sampled_at=time.time(),
            volume=group.volume if group else speaker.volume,
            muted=group.mute if group else speaker.mute,
            shuffle=shuffle,
            repeat=repeat,
            queue_position=position - 1 if position else -1,
            queue_length=queue_length,
            capabilities=capabilities_for(source),
        )

    async def playback(self, room_id: str) -> Playback:
        return await self._call(room_id, self._read_playback, room_id)

    # Transport -------------------------------------------------------------------------

    async def play(self, room_id: str) -> None:
        await self._call(room_id, lambda s: s.play())

    async def pause(self, room_id: str) -> None:
        def pause(speaker: SoCo) -> None:
            # Radio streams cannot be paused; stop them instead.
            uri = speaker.get_current_track_info().get("uri") or ""
            if speaker.music_source_from_uri(uri) == "RADIO":
                speaker.stop()
            else:
                speaker.pause()

        await self._call(room_id, pause)

    async def next(self, room_id: str) -> None:
        await self._call(room_id, lambda s: s.next())

    async def previous(self, room_id: str) -> None:
        def previous(speaker: SoCo) -> None:
            position = parse_hms(speaker.get_current_track_info().get("position"))
            if position > 3:
                speaker.seek("0:00:00")
            else:
                speaker.previous()

        await self._call(room_id, previous)

    async def seek(self, room_id: str, seconds: float) -> None:
        await self._call(room_id, lambda s: s.seek(format_hms(seconds)))

    async def change_volume(self, room_id: str, delta: int, maximum: int) -> int:
        def change(speaker: SoCo) -> int:
            group = speaker.group
            current = group.volume
            step = delta
            if step > 0 and maximum:
                step = min(step, maximum - current)
                if step <= 0:
                    return current
            if step == 0:
                return current
            return group.set_relative_volume(step)

        return await self._call(room_id, change)

    async def set_mute(self, room_id: str, muted: bool) -> None:
        def mute(speaker: SoCo) -> None:
            speaker.group.mute = muted

        await self._call(room_id, mute)

    async def set_play_mode(self, room_id: str, shuffle: bool, repeat: str) -> None:
        mode = PLAY_MODES.get((shuffle, repeat))
        if mode is None:
            raise BackendError(f"Invalid repeat mode {repeat}")

        def apply(speaker: SoCo) -> None:
            speaker.play_mode = mode

        await self._call(room_id, apply)

    # Library ---------------------------------------------------------------------------

    def _any_speaker(self) -> SoCo:
        for room in self._rooms.values():
            if room.online and room.id in self._speakers:
                return self._speakers[room.id]
        raise BackendError("No speaker available to read the music library")

    async def browse(self, container_id: str, start: int, count: int) -> Page:
        speaker = self._any_speaker()
        if container_id == "radio" or container_id.startswith(library.TUNEIN):
            items = await asyncio.to_thread(self._radio, speaker, container_id)
            return Page(items[start : start + count], len(items), start)
        try:
            return await asyncio.to_thread(
                library.browse, speaker, container_id, start, count, self.dates
            )
        except (SoCoException, OSError) as exc:
            raise BackendError("Could not read the music library") from exc

    def _radio(self, speaker: SoCo, container_id: str) -> list[LibraryItem]:
        """Blocking: the Radio menu (radio favourites, then TuneIn), or a TuneIn folder."""
        if container_id != "radio":
            try:
                return self._tunein_folder(speaker, container_id[len(library.TUNEIN) :])
            except Exception as exc:  # SoCo, HTTP and parsing errors from the service
                log.info("TuneIn folder %s could not be read: %s", container_id, exc)
                raise BackendError("Could not reach TuneIn") from exc
        try:
            favourites = library.browse(speaker, "radio", 0, 1000).items
        except (SoCoException, OSError) as exc:
            raise BackendError("Could not read the favourites") from exc
        try:
            return favourites + self._tunein_folder(speaker, library.TUNEIN_ROOT)
        except Exception as exc:
            log.info("TuneIn could not be read: %s", exc)
            return favourites

    def _tunein_folder(self, speaker: SoCo, folder_id: str) -> list[LibraryItem]:
        cached = self._tunein_cache.get(folder_id)
        if cached and time.monotonic() - cached[0] < TUNEIN_CACHE_SECONDS:
            return cached[1]
        if self._tunein is None:
            from soco.music_services import MusicService

            self._tunein = MusicService("TuneIn", device=speaker)
        items = library.tunein_items(self._tunein, folder_id)
        self._tunein_cache[folder_id] = (time.monotonic(), items)
        return items

    async def album_names(self) -> list[tuple[str, str]]:
        """Every album in the library as (artist, album), for looking up release years."""
        speaker = self._any_speaker()

        def read(speaker: SoCo) -> list[tuple[str, str]]:
            albums = library.browse_all(speaker.music_library, "A:ALBUM")
            return [(getattr(a, "creator", "") or "", a.title) for a in albums]

        return await asyncio.to_thread(read, speaker)

    async def queue(self, room_id: str, start: int, count: int) -> Page:
        return await self._call(room_id, library.queue_page, start, count)

    async def play_item(
        self,
        room_id: str,
        item: LibraryItem,
        context: LibraryItem | None = None,
        index: int = 0,
    ) -> None:
        ref = item.ref
        if ref.get("radio") or (ref.get("favourite_uri") and not ref.get("didl")):

            def play_uri(speaker: SoCo) -> None:
                speaker.play_uri(ref["favourite_uri"], ref.get("favourite_meta", ""))

            await self._call(room_id, play_uri)
            return

        target = context or item
        obj = library.didl_object(target)
        start_at = index if context is not None else 0

        def replace_and_play(speaker: SoCo) -> None:
            tracks = _album_ordered(speaker, obj, self.dates)
            speaker.clear_queue()
            if tracks is None:
                speaker.add_to_queue(obj)
            else:
                speaker.add_multiple_to_queue(tracks)
            speaker.play_from_queue(start_at)

        await self._call(room_id, replace_and_play)

    async def add_item(self, room_id: str, item: LibraryItem) -> None:
        if item.ref.get("radio"):
            raise BackendError("Radio stations can't be added to the queue")
        obj = library.didl_object(item)

        def add(speaker: SoCo) -> None:
            tracks = _album_ordered(speaker, obj, self.dates)
            if tracks is None:
                speaker.add_to_queue(obj)
            else:
                speaker.add_multiple_to_queue(tracks)

        await self._call(room_id, add)

    async def play_queue_index(self, room_id: str, index: int) -> None:
        await self._call(room_id, lambda s: s.play_from_queue(index))

    async def current_item(self, room_id: str) -> LibraryItem | None:
        def read(speaker: SoCo) -> LibraryItem | None:
            media = speaker.get_current_media_info()
            uri = media.get("uri") or ""
            if speaker.music_source_from_uri(uri) == "RADIO":
                return LibraryItem(
                    id=f"radio:{uri}",
                    title=media.get("channel") or "Radio",
                    kind="radio",
                    subtitle="Radio",
                    playable=True,
                    ref={"favourite_uri": uri, "radio": True, "favourite_meta": ""},
                )
            track = speaker.get_current_track_info()
            position = int(track.get("playlist_position") or 0)
            if position and speaker.music_source_from_uri(track.get("uri") or "") == "LIBRARY":
                page = library.queue_page(speaker, position - 1, 1)
                return page.items[0] if page.items else None
            return None

        return await self._call(room_id, read)

    # Diagnostics -----------------------------------------------------------------------

    def trusted_artwork_hosts(self) -> set[str]:
        return {room.ip for room in self._rooms.values()}

    def diagnostics(self) -> dict[str, Any]:
        return {
            "backend": "real",
            "speakers_known": len(self._speakers),
            "discovered_last_time": self._discovered,
            "last_discovery": self._last_discovery,
            "last_error": self._last_error,
            "sync": "polling",
            "events": "not yet enabled (needs aiohttp for soco.events_asyncio)",
        }
