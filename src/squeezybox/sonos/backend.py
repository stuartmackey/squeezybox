"""The interface every Sonos backend (mock or real) implements."""

from __future__ import annotations

import abc
from collections.abc import Callable
from typing import Any

from .models import LibraryItem, Page, Playback, Room

ChangeListener = Callable[[str], None]

# Root browse containers understood by every backend.
LIBRARY_ROOTS = ("artists", "albums", "genres", "tracks", "playlists", "favourites", "radio")


class BackendError(Exception):
    """A recoverable failure talking to a speaker (offline, timeout, unsupported)."""


class SonosBackend(abc.ABC):
    name: str = "backend"

    def __init__(self) -> None:
        self._listeners: list[ChangeListener] = []

    def add_listener(self, listener: ChangeListener) -> None:
        self._listeners.append(listener)

    def notify(self, room_id: str) -> None:
        for listener in self._listeners:
            listener(room_id)

    async def start(self) -> None:  # noqa: B027 - optional hook
        """Begin discovery and any background synchronisation."""

    async def stop(self) -> None:  # noqa: B027 - optional hook
        """Stop background work."""

    @abc.abstractmethod
    async def rooms(self) -> list[Room]: ...

    @abc.abstractmethod
    async def rediscover(self) -> list[Room]: ...

    @abc.abstractmethod
    async def playback(self, room_id: str) -> Playback: ...

    # Transport. All commands are explicit user actions.
    @abc.abstractmethod
    async def play(self, room_id: str) -> None: ...

    @abc.abstractmethod
    async def pause(self, room_id: str) -> None: ...

    @abc.abstractmethod
    async def next(self, room_id: str) -> None: ...

    @abc.abstractmethod
    async def previous(self, room_id: str) -> None: ...

    @abc.abstractmethod
    async def seek(self, room_id: str, seconds: float) -> None: ...

    @abc.abstractmethod
    async def change_volume(self, room_id: str, delta: int, maximum: int) -> int:
        """Change group volume by ``delta``, never raising it above ``maximum``.

        ``maximum`` of 0 means no limit. Returns the resulting group volume.
        """

    @abc.abstractmethod
    async def set_mute(self, room_id: str, muted: bool) -> None: ...

    @abc.abstractmethod
    async def set_play_mode(self, room_id: str, shuffle: bool, repeat: str) -> None: ...

    # Library and queue.
    @abc.abstractmethod
    async def browse(self, container_id: str, start: int, count: int) -> Page: ...

    @abc.abstractmethod
    async def queue(self, room_id: str, start: int, count: int) -> Page: ...

    @abc.abstractmethod
    async def play_item(
        self,
        room_id: str,
        item: LibraryItem,
        context: LibraryItem | None = None,
        index: int = 0,
    ) -> None:
        """Replace the queue with ``item`` and play.

        When ``context`` is given (an album or playlist the track was chosen from),
        queue the whole context and start at ``index``.
        """

    @abc.abstractmethod
    async def add_item(self, room_id: str, item: LibraryItem) -> None: ...

    @abc.abstractmethod
    async def play_queue_index(self, room_id: str, index: int) -> None: ...

    async def current_item(self, room_id: str) -> LibraryItem | None:
        """The playing item as something that can be saved as a preset, if possible."""
        return None

    def trusted_artwork_hosts(self) -> set[str]:
        return set()

    def diagnostics(self) -> dict[str, Any]:
        return {"backend": self.name}
