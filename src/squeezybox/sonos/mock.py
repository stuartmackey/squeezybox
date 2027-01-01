"""A fully simulated Sonos system for development and tests.

Works without any speakers or network. Simulates rooms, a group, playback progression,
a queue, radio, Spotify Connect, missing artwork, long names and an offline speaker.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import mock_data as data
from .backend import BackendError, SonosBackend
from .models import Capabilities, LibraryItem, Page, Playback, Room, Track

log = logging.getLogger(__name__)

RADIO_METADATA_SECONDS = 90.0


def _slug(text: str) -> str:
    return "".join(c.lower() if c.isalnum() else "-" for c in text).strip("-")


@dataclass
class _Entry:
    id: str
    track: Track


@dataclass
class _Group:
    id: str
    coordinator: str
    members: list[str]
    queue: list[_Entry] = field(default_factory=list)
    index: int = 0
    state: str = "stopped"
    elapsed_base: float = 0.0
    started_at: float = 0.0
    shuffle: bool = False
    repeat: str = "none"
    source: str = "none"
    radio_key: str = ""
    spotify: list[_Entry] = field(default_factory=list)
    loading: bool = False  # "transitioning" until started_at


# Seconds simulated speakers take to start a track, as real ones do ("transitioning").
# Tests use none.
REALISTIC_TRANSITION = 1.5


class MockBackend(SonosBackend):
    name = "mock"

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        tick: float = 0.5,
        transition: float = 0.0,
    ) -> None:
        super().__init__()
        self._clock = clock
        self._tick = tick
        # Seconds a starting track spends "transitioning" (loading), as real speakers do.
        self._transition = transition
        self._task: asyncio.Task[None] | None = None
        self._albums = {a["key"]: a for a in data.ALBUMS}
        self._playlists = {p["key"]: p for p in data.PLAYLISTS}
        self._radio = {r["key"]: r for r in data.RADIO}
        self._rooms: dict[str, dict[str, Any]] = {
            r["id"]: {"volume": r["volume"], "muted": False, "online": r.get("online", True), **r}
            for r in data.ROOMS
        }
        self._groups: dict[str, _Group] = {}
        self._setup_groups()

    # Setup -------------------------------------------------------------------------

    def _setup_groups(self) -> None:
        living = _Group(
            "GROUP_LIVING",
            "RINCON_MOCK_LIVING",
            ["RINCON_MOCK_LIVING", "RINCON_MOCK_KITCHEN"],
        )
        living.queue = self._tracks_for("album:kind-of-blue")
        living.source = "library"
        living.state = "playing"
        living.elapsed_base = 138.0  # 2:18, as in the mock-up
        living.started_at = self._clock()

        study = _Group("GROUP_STUDY", "RINCON_MOCK_STUDY", ["RINCON_MOCK_STUDY"])
        study.spotify = self._tracks_for("album:ten")
        study.index = 4  # Black
        study.source = "spotify"
        study.state = "paused"
        study.elapsed_base = 61.0

        bedroom = _Group("GROUP_BEDROOM", "RINCON_MOCK_BEDROOM", ["RINCON_MOCK_BEDROOM"])
        for group in (living, study, bedroom):
            self._groups[group.id] = group

    # Lifecycle ---------------------------------------------------------------------

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="mock-playback")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._tick)
            self.advance()

    def advance(self) -> None:
        """Move playback on: end of track, radio metadata changes."""
        for group in self._groups.values():
            if group.state != "playing":
                continue
            if group.loading and self._clock() >= group.started_at:
                group.loading = False  # finished loading: now really playing
                self._notify_group(group)
            entries = self._entries(group)
            if group.source == "radio":
                continue
            if not entries:
                continue
            duration = entries[group.index].track.duration
            if duration and self._elapsed(group) >= duration:
                self._track_finished(group)
                self._notify_group(group)

    def _track_finished(self, group: _Group) -> None:
        entries = self._entries(group)
        if group.repeat == "one":
            self._start_at(group, group.index)
        elif group.shuffle and len(entries) > 1:
            choices = [i for i in range(len(entries)) if i != group.index]
            self._start_at(group, random.choice(choices))
        elif group.index + 1 < len(entries):
            self._start_at(group, group.index + 1)
        elif group.repeat == "all":
            self._start_at(group, 0)
        else:
            group.index = 0
            group.state = "stopped"
            group.elapsed_base = 0.0

    # Helpers -----------------------------------------------------------------------

    @staticmethod
    def _art(key: str, has_art: bool) -> str:
        return f"/art/mock/{key}.svg" if has_art else ""

    def _album_track(self, album_key: str, n: int) -> _Entry:
        album = self._albums[album_key]
        title, length = album["tracks"][n]
        track = Track(
            title=title,
            artist=album["artist"],
            album=album["title"],
            art_url=self._art(album_key, album["art"]),
            duration=float(data.parse_duration(length)),
        )
        return _Entry(f"track:{album_key}:{n}", track)

    def _tracks_for(self, item_id: str) -> list[_Entry]:
        kind, _, key = item_id.partition(":")
        if kind == "album" and key in self._albums:
            return [self._album_track(key, n) for n in range(len(self._albums[key]["tracks"]))]
        if kind == "track":
            album_key, _, n = key.rpartition(":")
            if album_key in self._albums and n.isdigit():
                return [self._album_track(album_key, int(n))]
        if kind == "playlist" and key in self._playlists:
            return [self._album_track(a, n) for a, n in self._playlists[key]["tracks"]]
        if kind == "artist":
            return [
                entry
                for album in data.ALBUMS
                if _slug(album["artist"]) == key
                for entry in self._tracks_for(f"album:{album['key']}")
            ]
        raise BackendError(f"Nothing to play for {item_id}")

    def _room(self, room_id: str) -> dict[str, Any]:
        try:
            return self._rooms[room_id]
        except KeyError:
            raise BackendError(f"Unknown room {room_id}") from None

    def _group_of(self, room_id: str) -> _Group:
        for group in self._groups.values():
            if room_id in group.members:
                return group
        raise BackendError(f"Unknown room {room_id}")

    def _online_group(self, room_id: str) -> _Group:
        room = self._room(room_id)
        group = self._group_of(room_id)
        if not room["online"] or not self._rooms[group.coordinator]["online"]:
            raise BackendError(f"{room['name']} is not responding")
        return group

    def _entries(self, group: _Group) -> list[_Entry]:
        return group.spotify if group.source == "spotify" else group.queue

    def _elapsed(self, group: _Group) -> float:
        if group.state == "playing":
            return group.elapsed_base + max(0.0, self._clock() - group.started_at)
        return group.elapsed_base

    def _start_at(self, group: _Group, index: int, playing: bool = True) -> None:
        group.index = index
        group.elapsed_base = 0.0
        # Playing starts after the transition; until then the speaker is loading.
        group.loading = playing and self._transition > 0
        group.started_at = self._clock() + (self._transition if playing else 0.0)
        group.state = "playing" if playing else "paused"

    def _notify_group(self, group: _Group) -> None:
        for member in group.members:
            self.notify(member)

    def _caps(self, group: _Group) -> Capabilities:
        if group.source == "radio":
            return Capabilities(
                seek=False, next=False, previous=False, queue=False, play_mode=False
            )
        if group.source == "spotify":
            return Capabilities(seek=False, next=True, previous=True, queue=False, play_mode=True)
        return Capabilities()

    def _radio_track(self, group: _Group) -> Track:
        station = self._radio[group.radio_key]
        art = self._art(f"radio-{station['key']}", station["art"])
        songs = station["now_playing"]
        if not songs:
            return Track(title=station["title"], station=station["title"], art_url=art)
        slot = int(self._elapsed(group) // RADIO_METADATA_SECONDS) % len(songs)
        title, artist = songs[slot]
        return Track(title=title, artist=artist, station=station["title"], art_url=art)

    # Rooms -------------------------------------------------------------------------

    async def rooms(self) -> list[Room]:
        result = []
        for room_id, room in self._rooms.items():
            group = self._group_of(room_id)
            result.append(
                Room(
                    id=room_id,
                    name=room["name"],
                    ip=room["ip"],
                    group_id=group.id,
                    coordinator_id=group.coordinator,
                    group_names=[self._rooms[m]["name"] for m in group.members],
                    online=room["online"],
                )
            )
        return result

    async def rediscover(self) -> list[Room]:
        return await self.rooms()

    def set_online(self, room_id: str, online: bool) -> None:
        """Development helper: simulate a speaker dropping off the network."""
        self._room(room_id)["online"] = online
        self._notify_group(self._group_of(room_id))

    async def playback(self, room_id: str) -> Playback:
        room = self._room(room_id)
        group = self._group_of(room_id)
        members = [self._rooms[m] for m in group.members]
        online = room["online"] and self._rooms[group.coordinator]["online"]
        volume = round(sum(m["volume"] for m in members) / len(members))
        playback = Playback(
            room_id=room_id,
            volume=volume,
            muted=all(m["muted"] for m in members),
            online=online,
            sampled_at=time.time(),
        )
        if not online:
            return playback
        playback.state = "transitioning" if group.loading else group.state
        playback.source = group.source
        playback.shuffle = group.shuffle
        playback.repeat = group.repeat
        playback.capabilities = self._caps(group)
        playback.elapsed = self._elapsed(group)
        if group.source == "radio":
            playback.track = self._radio_track(group)
            playback.elapsed = 0.0
        else:
            entries = self._entries(group)
            if entries:
                playback.track = entries[group.index].track
            if group.source == "library":
                playback.queue_position = group.index if entries else -1
                playback.queue_length = len(entries)
        return playback

    # Transport ---------------------------------------------------------------------

    async def play(self, room_id: str) -> None:
        group = self._online_group(room_id)
        if group.state == "playing":
            return
        if group.source == "none" or (group.source != "radio" and not self._entries(group)):
            raise BackendError("Nothing to play")
        group.started_at = self._clock()
        group.state = "playing"
        self._notify_group(group)

    async def pause(self, room_id: str) -> None:
        group = self._online_group(room_id)
        if group.state != "playing":
            return
        group.elapsed_base = self._elapsed(group)
        group.state = "paused" if group.source != "radio" else "stopped"
        self._notify_group(group)

    async def next(self, room_id: str) -> None:
        group = self._online_group(room_id)
        if not self._caps(group).next:
            raise BackendError("Next track is not available for this source")
        entries = self._entries(group)
        if not entries:
            return
        if group.index + 1 < len(entries):
            self._start_at(group, group.index + 1, group.state == "playing")
        elif group.repeat == "all":
            self._start_at(group, 0, group.state == "playing")
        else:
            return
        self._notify_group(group)

    async def previous(self, room_id: str) -> None:
        group = self._online_group(room_id)
        if not self._caps(group).previous:
            raise BackendError("Previous track is not available for this source")
        if not self._entries(group):
            return
        playing = group.state == "playing"
        if self._elapsed(group) > 3.0 or group.index == 0:
            self._start_at(group, group.index, playing)
        else:
            self._start_at(group, group.index - 1, playing)
        self._notify_group(group)

    async def seek(self, room_id: str, seconds: float) -> None:
        group = self._online_group(room_id)
        if not self._caps(group).seek:
            raise BackendError("Seeking is not available for this source")
        entries = self._entries(group)
        if not entries:
            return
        duration = entries[group.index].track.duration
        group.elapsed_base = max(0.0, min(seconds, duration - 1))
        group.started_at = self._clock()
        self._notify_group(group)

    async def change_volume(self, room_id: str, delta: int, maximum: int) -> int:
        group = self._online_group(room_id)
        members = [self._rooms[m] for m in group.members if self._rooms[m]["online"]]
        current = round(sum(m["volume"] for m in members) / len(members))
        if delta > 0 and maximum:
            delta = min(delta, maximum - current)
            if delta <= 0:
                return current
        for member in members:
            member["volume"] = max(0, min(100, member["volume"] + delta))
            if delta > 0:
                member["muted"] = False
        self._notify_group(group)
        return round(sum(m["volume"] for m in members) / len(members))

    async def set_mute(self, room_id: str, muted: bool) -> None:
        group = self._online_group(room_id)
        for member in group.members:
            self._rooms[member]["muted"] = muted
        self._notify_group(group)

    async def set_play_mode(self, room_id: str, shuffle: bool, repeat: str) -> None:
        group = self._online_group(room_id)
        if not self._caps(group).play_mode:
            raise BackendError("Shuffle and repeat are not available for this source")
        if repeat not in ("none", "all", "one"):
            raise BackendError(f"Invalid repeat mode {repeat}")
        group.shuffle = shuffle
        group.repeat = repeat
        self._notify_group(group)

    # Library -----------------------------------------------------------------------

    def _album_item(self, album: dict) -> LibraryItem:
        return LibraryItem(
            id=f"album:{album['key']}",
            title=album["title"],
            kind="album",
            subtitle=album["artist"],
            art_url=self._art(album["key"], album["art"]),
            browsable=True,
            playable=True,
            ref={"mock": f"album:{album['key']}"},
        )

    def _artist_item(self, name: str) -> LibraryItem:
        sid = f"artist:{_slug(name)}"
        return LibraryItem(
            id=sid,
            title=name,
            kind="artist",
            browsable=True,
            playable=True,
            ref={"mock": sid},
            covers=self._covers(_slug(name)),
        )

    def _covers(self, artist: str) -> list[dict[str, str]]:
        albums = [self._album_item(a) for a in data.ALBUMS if _slug(a["artist"]) == artist]
        return [
            {"art_url": a.art_url, "artist": a.subtitle, "album": a.title}
            for a in albums
            if a.art_url
        ][:4]

    def _track_item(self, entry: _Entry, item_id: str | None = None) -> LibraryItem:
        return LibraryItem(
            id=item_id or entry.id,
            title=entry.track.title,
            kind="track",
            subtitle=entry.track.artist,
            art_url=entry.track.art_url,
            playable=True,
            ref={"mock": entry.id},
        )

    def _radio_item(self, station: dict) -> LibraryItem:
        sid = f"radio:{station['key']}"
        return LibraryItem(
            id=sid,
            title=station["title"],
            kind="radio",
            subtitle="Radio",
            art_url=self._art(f"radio-{station['key']}", station["art"]),
            playable=True,
            ref={"mock": sid},
        )

    def _item_for(self, item_id: str) -> LibraryItem:
        kind, _, key = item_id.partition(":")
        if kind == "album" and key in self._albums:
            return self._album_item(self._albums[key])
        if kind == "radio" and key in self._radio:
            return self._radio_item(self._radio[key])
        if kind == "playlist" and key in self._playlists:
            playlist = self._playlists[key]
            return LibraryItem(
                id=item_id,
                title=playlist["title"],
                kind="playlist",
                subtitle=f"{len(playlist['tracks'])} tracks",
                browsable=True,
                playable=True,
                ref={"mock": item_id},
            )
        raise BackendError(f"Unknown item {item_id}")

    def _list(self, container_id: str) -> list[LibraryItem]:
        kind, _, key = container_id.partition(":")
        artists = sorted({a["artist"] for a in data.ALBUMS})
        if container_id == "artists":
            return [self._artist_item(name) for name in artists]
        if container_id == "albums":
            return [self._album_item(a) for a in sorted(data.ALBUMS, key=lambda a: a["title"])]
        if container_id == "genres":
            genres = sorted({a["genre"] for a in data.ALBUMS})
            return [
                LibraryItem(id=f"genre:{_slug(g)}", title=g, kind="genre", browsable=True, ref={})
                for g in genres
            ]
        if container_id == "tracks":
            entries = [e for a in data.ALBUMS for e in self._tracks_for(f"album:{a['key']}")]
            return [self._track_item(e) for e in sorted(entries, key=lambda e: e.track.title)]
        if container_id == "playlists":
            return [self._item_for(f"playlist:{p['key']}") for p in data.PLAYLISTS]
        if container_id == "favourites":
            items = []
            for target in data.FAVOURITES:
                item = self._item_for(target)
                item.id = f"favourite:{target}"
                item.kind = "favourite" if item.kind != "radio" else "radio"
                items.append(item)
            return items
        if container_id == "radio":
            # As on real speakers: stations first, then folders to browse (TuneIn there).
            folder = LibraryItem(id="tunein:mock-uk", title="Location", kind="category",
                                 browsable=True)  # fmt: skip
            return [self._radio_item(r) for r in data.RADIO] + [folder]
        if container_id == "tunein:mock-uk":
            return [self._radio_item(r) for r in data.RADIO]
        if kind == "artist":
            albums = [self._album_item(a) for a in data.ALBUMS if _slug(a["artist"]) == key]
            if len(albums) < 2:
                return albums
            # As on real speakers: everything by the artist, with no artwork of its own.
            everything = LibraryItem(
                id=f"all:{key}",
                title="All",
                kind="playlist",
                browsable=True,
                playable=True,
                ref={"mock": container_id},
                covers=self._covers(key),
            )
            return [everything, *albums]
        if kind == "all":
            entries = self._tracks_for(f"artist:{key}")
            return [self._track_item(e, f"{container_id}/{n}") for n, e in enumerate(entries)]
        if kind == "genre":
            names = sorted({a["artist"] for a in data.ALBUMS if _slug(a["genre"]) == key})
            return [self._artist_item(n) for n in names]
        if kind in ("album", "playlist"):
            entries = self._tracks_for(container_id)
            return [self._track_item(e, f"{container_id}/{n}") for n, e in enumerate(entries)]
        raise BackendError(f"Unknown container {container_id}")

    async def browse(self, container_id: str, start: int, count: int) -> Page:
        items = self._list(container_id)
        return Page(items=items[start : start + count], total=len(items), start=start)

    async def queue(self, room_id: str, start: int, count: int) -> Page:
        group = self._online_group(room_id)
        if group.source != "library":
            return Page(items=[], total=0, start=start)
        items = [self._track_item(e, f"queue:{n}") for n, e in enumerate(group.queue)]
        return Page(items=items[start : start + count], total=len(items), start=start)

    def _target(self, item: LibraryItem) -> str:
        target = str(item.ref.get("mock", item.id))
        return target.removeprefix("favourite:")

    async def play_item(
        self,
        room_id: str,
        item: LibraryItem,
        context: LibraryItem | None = None,
        index: int = 0,
    ) -> None:
        group = self._online_group(room_id)
        target = self._target(item)
        if target.startswith("radio:"):
            key = target.partition(":")[2]
            if key not in self._radio:
                raise BackendError(f"Unknown station {key}")
            group.source = "radio"
            group.radio_key = key
            self._start_at(group, 0)
            self._notify_group(group)
            return
        if context is not None:
            entries = self._tracks_for(self._target(context))
            index = max(0, min(index, len(entries) - 1))
        else:
            entries = self._tracks_for(target)
            index = 0
        group.queue = entries
        group.source = "library"
        group.radio_key = ""
        self._start_at(group, index)
        self._notify_group(group)

    async def add_item(self, room_id: str, item: LibraryItem) -> None:
        group = self._online_group(room_id)
        target = self._target(item)
        if target.startswith("radio:"):
            raise BackendError("Radio stations can't be added to the queue")
        group.queue.extend(self._tracks_for(target))
        if group.source == "none":
            group.source = "library"
            group.index = 0
            group.state = "stopped"
        self._notify_group(group)

    async def play_queue_index(self, room_id: str, index: int) -> None:
        group = self._online_group(room_id)
        if not 0 <= index < len(group.queue):
            raise BackendError("No such queue position")
        group.source = "library"
        self._start_at(group, index)
        self._notify_group(group)

    async def current_item(self, room_id: str) -> LibraryItem | None:
        group = self._online_group(room_id)
        if group.source == "radio" and group.radio_key:
            return self._radio_item(self._radio[group.radio_key])
        if group.source == "library" and group.queue:
            return self._track_item(group.queue[group.index])
        return None

    # Simulated external controllers ----------------------------------------------------

    async def simulate_external(self, room_id: str, action: str) -> None:
        """Development helper: act as if the Sonos app changed something."""
        group = self._group_of(room_id)
        if action == "next" and self._entries(group):
            self._start_at(group, (group.index + 1) % len(self._entries(group)))
        elif action == "pause":
            group.elapsed_base = self._elapsed(group)
            group.state = "paused"
        elif action == "play" and (self._entries(group) or group.source == "radio"):
            group.started_at = self._clock()
            group.state = "playing"
        elif action == "buffer" and group.state == "playing":
            # The stream stalls for a few seconds, as real speakers report it.
            group.elapsed_base = self._elapsed(group)
            group.started_at = self._clock() + 3.0
            group.loading = True
        elif action == "volume":
            for member in group.members:
                self._rooms[member]["volume"] = random.randint(10, 45)
        self._notify_group(group)

    def artwork_svg(self, key: str) -> str | None:
        """Placeholder artwork for a mock album or station, or None if it has none."""
        from .mock_art import placeholder_svg

        if key in self._albums and self._albums[key]["art"]:
            album = self._albums[key]
            return placeholder_svg(album["title"], album["artist"])
        station_key = key.removeprefix("radio-")
        if key.startswith("radio-") and station_key in self._radio:
            station = self._radio[station_key]
            if station["art"]:
                return placeholder_svg(station["title"], "Radio")
        return None

    def diagnostics(self) -> dict[str, Any]:
        return {
            "backend": "mock",
            "rooms": len(self._rooms),
            "online": sum(1 for r in self._rooms.values() if r["online"]),
            "sync": "simulated",
        }
