"""Backend-neutral data models for rooms, playback and library items."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

# Allowed values, kept as plain strings because they arrive from speakers and JSON:
# state: playing, paused, stopped, transitioning
# source: library, radio, spotify, line_in, tv, streaming, unknown, none
# repeat: none, all, one


@dataclass
class Room:
    id: str
    name: str
    ip: str
    group_id: str
    coordinator_id: str
    group_names: list[str] = field(default_factory=list)
    online: bool = True

    @property
    def is_coordinator(self) -> bool:
        return self.id == self.coordinator_id

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["is_coordinator"] = self.is_coordinator
        return data


@dataclass
class Track:
    title: str = ""
    artist: str = ""
    album: str = ""
    art_url: str = ""
    duration: float = 0.0
    station: str = ""
    # A Bauer radio stream's host and path, without its query (see sonos/nowplaying.py).
    stream: str = ""
    # A problem with the track, shown in place of its album: "File moved or missing".
    note: str = ""


@dataclass
class Capabilities:
    seek: bool = True
    next: bool = True
    previous: bool = True
    queue: bool = True
    play_mode: bool = True


@dataclass
class Playback:
    room_id: str
    state: str = "stopped"
    track: Track = field(default_factory=Track)
    source: str = "none"
    elapsed: float = 0.0
    sampled_at: float = field(default_factory=time.time)
    volume: int = 0
    muted: bool = False
    shuffle: bool = False
    repeat: str = "none"
    queue_position: int = -1
    queue_length: int = 0
    capabilities: Capabilities = field(default_factory=Capabilities)
    online: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LibraryItem:
    """An entry in a browse list.

    ``ref`` is opaque data the backend uses to play or open the item. It is never
    interpreted outside the backend that produced it, but it is persisted in presets.
    """

    id: str
    title: str
    kind: str  # artist, album, genre, track, playlist, favourite, radio, category, room...
    subtitle: str = ""
    art_url: str = ""
    browsable: bool = False
    playable: bool = False
    ref: dict[str, Any] = field(default_factory=dict)
    # Albums whose covers stand for an item with no artwork of its own (an artist,
    # or their "All" list), as {"art_url", "artist", "album"}. The display makes a grid of them.
    covers: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LibraryItem:
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Page:
    items: list[LibraryItem]
    total: int
    start: int = 0
