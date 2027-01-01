"""Menu navigation: a stack of screens, each remembering its cursor position.

Screens load their items lazily, a page at a time, from a loader supplied by the
controller. Navigation is independent of any particular display or input method.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .sonos.models import LibraryItem, Page

PAGE_SIZE = 50
WINDOW = 16  # items either side of the cursor sent to the display (a television shows most)

Loader = Callable[[str, int, int], Awaitable[Page]]


def _category(item_id: str, title: str, browsable: bool = True) -> LibraryItem:
    return LibraryItem(id=item_id, title=title, kind="category", browsable=browsable)


HOME_ITEMS = [
    _category("menu:now_playing", "Now Playing", browsable=False),
    _category("menu:library", "Music Library"),
    _category("favourites", "Favourites"),
    _category("radio", "Radio"),
    _category("menu:queue", "Queue"),
    _category("menu:presets", "Presets"),
    _category("menu:rooms", "Rooms"),
    _category("menu:settings", "Settings"),
]

LIBRARY_ITEMS = [
    _category("artists", "Artists"),
    _category("albums", "Albums"),
    _category("genres", "Genres"),
    _category("tracks", "Tracks"),
    _category("playlists", "Playlists"),
]

# Home is loaded by the controller, as its Rooms entry depends on the speakers found.
STATIC_MENUS: dict[str, list[LibraryItem]] = {
    "menu:library": LIBRARY_ITEMS,
}

TITLES = {"menu:home": "Home"} | {i.id: i.title for i in HOME_ITEMS + LIBRARY_ITEMS}


@dataclass
class Screen:
    container_id: str
    title: str
    items: list[LibraryItem] = field(default_factory=list)
    total: int = 0
    cursor: int = 0
    loaded: bool = False
    container: LibraryItem | None = None  # the item this screen was opened from

    @property
    def selected(self) -> LibraryItem | None:
        if 0 <= self.cursor < len(self.items):
            return self.items[self.cursor]
        return None


class Navigator:
    def __init__(self, loader: Loader) -> None:
        self.loader = loader
        self.stack: list[Screen] = [Screen("menu:home", "Home")]

    @property
    def current(self) -> Screen:
        return self.stack[-1]

    @property
    def depth(self) -> int:
        return len(self.stack)

    async def _load(self, screen: Screen, start: int = 0) -> None:
        if screen.container_id in STATIC_MENUS:
            items = STATIC_MENUS[screen.container_id]
            screen.items, screen.total = list(items), len(items)
        else:
            page = await self.loader(screen.container_id, start, PAGE_SIZE)
            if start == 0:
                screen.items = list(page.items)
            else:
                screen.items.extend(page.items)
            screen.total = page.total
        screen.loaded = True
        screen.cursor = max(0, min(screen.cursor, len(screen.items) - 1))

    async def ensure_loaded(self) -> None:
        if not self.current.loaded:
            await self._load(self.current)

    async def reload(self) -> None:
        """Refresh the current screen (for example after a setting changes)."""
        screen = self.current
        cursor = screen.cursor
        await self._load(screen)
        while cursor >= len(screen.items) and len(screen.items) < screen.total:
            await self._load(screen, len(screen.items))
        screen.cursor = max(0, min(cursor, len(screen.items) - 1))

    async def move(self, delta: int) -> bool:
        screen = self.current
        await self.ensure_loaded()
        target = screen.cursor + delta
        if target < 0 or target >= screen.total:
            if len(screen.items) < screen.total or screen.total < 2:
                return False  # a long list not yet loaded in full: stop at the end
            target %= screen.total  # wrap round, as the original Squeezebox did
        if target >= len(screen.items) - WINDOW and len(screen.items) < screen.total:
            await self._load(screen, len(screen.items))
        screen.cursor = min(target, len(screen.items) - 1)
        return True

    async def open(self, item: LibraryItem) -> None:
        # Shown only once loaded: the display may be drawn at any time, and an empty list
        # has no artwork, so its text would jump across and back.
        self.stack.append(await self._opened(item))

    async def _opened(self, item: LibraryItem) -> Screen:
        screen = Screen(item.id, TITLES.get(item.id, item.title), container=item)
        await self._load(screen)
        return screen

    async def go_to(self, path: list[str]) -> None:
        """Jump to a screen by path from home, e.g. ['menu:library'] or ['favourites'],
        leaving the home cursor on the first step so Back behaves predictably."""
        home = self.stack[0]
        if not home.loaded:
            await self._load(home)
        stack = [home]
        for container_id in path:
            parent = stack[-1]
            for i, item in enumerate(parent.items):
                if item.id == container_id:
                    parent.cursor = i
                    break
            item = next(
                (i for i in parent.items if i.id == container_id),
                _category(container_id, TITLES.get(container_id, container_id)),
            )
            stack.append(await self._opened(item))
        self.stack = stack

    def back(self) -> bool:
        """Pop a screen. Returns False when already at the home screen."""
        if len(self.stack) > 1:
            self.stack.pop()
            return True
        return False

    def home(self) -> None:
        del self.stack[1:]

    def breadcrumb(self) -> list[str]:
        return [s.title for s in self.stack[1:]] or ["Home"]

    def artist(self) -> str:
        """Whose album or list this is, or "": the display need not repeat it for songs."""
        for screen in reversed(self.stack):
            opened = screen.container
            if opened and opened.kind == "album":
                return opened.subtitle
            if opened and opened.kind == "artist":
                return opened.title
        return ""

    def view(self) -> dict[str, Any]:
        screen = self.current
        lo = max(0, screen.cursor - WINDOW)
        hi = min(len(screen.items), screen.cursor + WINDOW + 1)
        return {
            "container_id": screen.container_id,
            "title": screen.title,
            "breadcrumb": self.breadcrumb(),
            "cursor": screen.cursor,
            "total": screen.total,
            "depth": self.depth,
            "artist": self.artist(),
            "items": [{"index": i, **_display_item(screen.items[i])} for i in range(lo, hi)],
        }


def _display_item(item: LibraryItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "title": item.title,
        "subtitle": item.subtitle,
        "kind": item.kind,
        "art_url": item.art_url,
        "covers": item.covers,
        "browsable": item.browsable,
        "playable": item.playable,
    }
