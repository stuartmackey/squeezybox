"""The application controller.

Every input (keyboard, browser, infrared, encoder) dispatches the same actions here.
The controller owns the application state: selected room, current view, standby,
overlays and timers, and keeps playback synchronised with the speakers. Displays receive
a complete snapshot of state whenever something changes.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import simulation
from .config import ARTWORK, RESOLUTIONS, TEXT_SIZES, THEMES, TYPEFACES, Config
from .inputs.actions import WAKE_ONLY, Action
from .navigation import HOME_ITEMS, Navigator
from .sonos.backend import BackendError, SonosBackend
from .sonos.models import LibraryItem, Page, Playback, Room
from .store import PRESET_SLOTS, Store

log = logging.getLogger(__name__)

# The look's settings: store field, options and name in Settings.
LOOK = {
    "artwork": (ARTWORK, "Artwork"),
    "text_size": (TEXT_SIZES, "Text size"),
    "typeface": (TYPEFACES, "Typeface"),
}
REPEAT_NAMES = {"none": "Off", "all": "All", "one": "One track"}
BRIGHTNESS_STEPS = (1.0, 0.8, 0.6, 0.4, 0.2)
# When the screen goes off: names in Settings, and the minutes to step through (0, never).
SCREEN_OFF = {
    "screen_off_idle": ("Screen off when idle", (0, 10, 30, 60, 120)),
    "screen_off_playing": ("Screen off while playing", (0, 5, 15, 30, 60)),
}
SAVABLE_KINDS = {"track", "album", "artist", "playlist", "favourite", "radio"}
ROOM_REFRESH_SECONDS = 30.0
# How long the display page must have been open before the video output may go off.
# Chromium opened while the output is off comes up as a window, not full screen.
DISPLAY_SETTLE_SECONDS = 10.0
# What radio stations send as the song round adverts: "AD 6", "Ad1", "Advert", "Ad break",
# "STOP ADBREAK 1".
ADVERT = re.compile(
    r"^\s*((start|stop|end)\s+)?(ads?|adverts?|advertising|advertisements?|commercials?)"
    r"(\s*[-_]?\s*break)?(\s*[-_#]?\s*\d+)?\s*$",
    re.IGNORECASE,
)
# What Sonos reports as the song while a stream starts: its own status codes
# ("ZPSTR_CONNECTING", "ZPSTR_BUFFERING") or the same in words.
STREAM_STATUS = re.compile(
    r"^\s*(zpstr_\w+|(connecting|buffering|loading|retrying|reconnecting)"
    r"( to [^.]*)?[.\u2026]*)\s*$",
    re.IGNORECASE,
)
# Placeholder text with no letters or numbers in it, such as "_" (Virgin Radio), "...."
# or " - ". The underscore needs naming: regular expressions count it as a letter.
NO_WORDS = re.compile(r"^[\W_]*$")
UP_NEXT_COUNT = 3  # queue items shown after the current track on tall layouts


def display_art(url: str, artist: str = "", album: str = "") -> str:
    """Route external artwork through the backend's proxy; local paths pass through.

    With an artist and album, the proxy can look the artwork up online if the speaker
    has none.
    """
    if url.startswith(("http://", "https://")):
        link = "/art/proxy?url=" + quote(url, safe="")
        if artist and album:
            link += "&artist=" + quote(artist, safe="") + "&album=" + quote(album, safe="")
        return link
    return url


def system_timezone() -> str:
    try:
        target = Path("/etc/localtime").resolve()
        parts = target.parts
        if "zoneinfo" in parts:
            return "/".join(parts[parts.index("zoneinfo") + 1 :])
    except OSError:
        pass
    return "UTC"


def _parse_hhmm(text: str) -> int:
    hours, _, minutes = text.partition(":")
    return int(hours) * 60 + int(minutes or 0)


def in_night_window(now: datetime, start: str, end: str) -> bool:
    minute = now.hour * 60 + now.minute
    lo, hi = _parse_hhmm(start), _parse_hhmm(end)
    if lo == hi:
        return False
    return lo <= minute < hi if lo < hi else minute >= lo or minute < hi


class Controller:
    def __init__(
        self,
        config: Config,
        backend: SonosBackend,
        store: Store,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config
        self.backend = backend
        self.store = store
        self.clock = clock
        self.timezone = config.display.timezone or system_timezone()
        try:
            self._tz = ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError:
            log.warning("Unknown timezone %s; using UTC", self.timezone)
            self.timezone, self._tz = "UTC", ZoneInfo("UTC")
        self.wall = wall or (lambda: datetime.now(self._tz))

        self.navigator = Navigator(self._load)
        self.rooms: list[Room] = []
        self.room_id: str = ""
        self.playback: Playback | None = None
        # The next few queue items, for layouts with room to show them.
        self.up_next: list[dict[str, str]] = []
        self._up_next_key: tuple[Any, ...] | None = None
        self.view = "now_playing"
        self.standby = False  # showing the clock
        # Off until a button is pressed or playback starts (Power, or after a while).
        self.screen_off = False
        self.tv_off = False  # the television is in standby, so nobody can see the screen
        self.ask_tv: Callable[[], None] | None = None  # check the television now (screen.py)
        self._carry_over_display_mode()
        # The text typeface to return to from dot-matrix (the Display button).
        face = self.look("typeface")
        self._text_typeface = face if face != "dots" else "nunito"
        self.overlay: dict[str, Any] | None = None
        self._overlay_seq = 0
        self.connection: dict[str, Any] = {"ok": False, "message": "Starting"}

        now = clock()
        self.last_activity = now
        self.last_playing = now
        self._lit_since = now  # when the screen last came on by itself
        # Whether music was playing when last known: a track change or a speaker that does
        # not answer for a moment is not playback starting.
        self._was_playing = False
        self._last_room_refresh = now
        self._last_brightness = self.brightness()

        self._lock = asyncio.Lock()
        # One playback read at a time, so an older one can never overwrite a newer one.
        self._read_lock = asyncio.Lock()
        self._queue_shown: tuple[Any, ...] | None = None  # what the Queue menu was read for
        self._refresh_needed = asyncio.Event()
        self._changed = asyncio.Event()
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._tasks: list[asyncio.Task[None]] = []
        self.keys_seen: deque[dict[str, Any]] = deque(maxlen=12)
        # What each open display page reports about its screen, for diagnostics.
        self.displays: dict[str, dict[str, Any]] = {}
        self._opened: dict[str, float] = {}  # display pages on this machine, and since when
        self.inputs: list[Any] = []  # hardware inputs such as EvdevInput
        # Bauer radio song lookup (sonos/nowplaying.py), set for real speakers.
        self.radio_lookup: Any = None
        # The speakers the app started with, while simulated ones stand in for them
        # (switch_backend, from /dev). None when the app uses its own speakers.
        self._own_backend: SonosBackend | None = None

    # Lifecycle -------------------------------------------------------------------------

    async def start(self, background: bool = True) -> None:
        self.backend.add_listener(self._on_backend_change)
        await self.backend.start()
        await self.refresh_rooms(rediscover=False)
        await self.refresh_playback()
        for source in self.inputs:
            await source.start()
        if background:
            self._tasks = [
                asyncio.create_task(self._sync_loop(), name="sync"),
                asyncio.create_task(self._timer_loop(), name="timers"),
                asyncio.create_task(self._broadcast_loop(), name="broadcast"),
            ]

    async def stop(self) -> None:
        for source in self.inputs:
            await source.stop()
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
        await self.backend.stop()

    @property
    def simulating(self) -> bool:
        """Whether simulated speakers stand in for the real ones (see switch_backend)."""
        return self._own_backend is not None

    async def switch_backend(self, backend: SonosBackend | None) -> None:
        """Use other speakers until switched back (None): on /dev, simulated speakers let
        the display be tried on a real screen without touching the real ones. Nothing is
        played or changed on either; the saved room and presets are left alone. The app's
        own speakers keep running meanwhile; replaced simulated ones are stopped."""
        async with self._lock:
            if backend is None:
                if self._own_backend is None:
                    return
                simulated, self.backend, self._own_backend = self.backend, self._own_backend, None
                await simulated.stop()
            else:
                if self._own_backend is None:
                    self._own_backend = self.backend
                else:
                    await self.backend.stop()
                backend.add_listener(self._on_backend_change)
                await backend.start()
                self.backend = backend
            self.rooms, self.room_id, self.playback = [], "", None
            self.up_next, self._up_next_key = [], None
            self.view = "now_playing"
            self.navigator = Navigator(self._load)
            await self.refresh_rooms(rediscover=False)
            await self.refresh_playback()
            self.message("Simulated speakers" if self.simulating else "Real speakers")
            self.changed()

    # Subscribers -----------------------------------------------------------------------

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1)
        self._subscribers.add(queue)
        queue.put_nowait(self.snapshot())
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)

    def changed(self) -> None:
        self._changed.set()

    def request_refresh(self) -> None:
        """Read playback again soon, for example when a lookup has new details."""
        self._refresh_needed.set()

    def _publish(self) -> None:
        snapshot = self.snapshot()
        for queue in list(self._subscribers):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(snapshot)

    async def _broadcast_loop(self) -> None:
        while True:
            await self._changed.wait()
            await asyncio.sleep(0.03)  # coalesce bursts of changes
            self._changed.clear()
            try:
                self._publish()
            except Exception:
                log.exception("Could not send the state to the displays")

    # Synchronisation -------------------------------------------------------------------

    def _on_backend_change(self, room_id: str) -> None:
        if self.playback is None or room_id == self.room_id or self._same_group(room_id):
            self._refresh_needed.set()

    def _same_group(self, room_id: str) -> bool:
        mine = self.current_room()
        return any(r.id == room_id and mine and r.group_id == mine.group_id for r in self.rooms)

    async def _sync_loop(self) -> None:
        interval = self.config.sonos.poll_interval
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._refresh_needed.wait(), timeout=interval)
            self._refresh_needed.clear()
            try:
                await self._sync_once()
            except Exception:  # the loop must survive, or the display freezes
                log.exception("Could not synchronise with the speakers")

    async def _sync_once(self) -> None:
        if self.clock() - self._last_room_refresh >= ROOM_REFRESH_SECONDS:
            # Search again when nothing answers: a speaker may have a new address.
            await self.refresh_rooms(rediscover=not any(r.online for r in self.rooms))
        await self.refresh_playback()
        async with self._lock:
            await self._refresh_live_menu()

    async def _refresh_live_menu(self) -> None:
        """Read the open menu again if what it lists can change underneath it: settings,
        rooms and presets always (they are held here), the queue when it has changed."""
        screen = self.navigator.current
        if self.view != "menu" or not screen.loaded:
            return
        local = ("menu:settings", "menu:rooms", "menu:presets")
        stale_queue = (
            screen.container_id == "menu:queue" and self._queue_shown != self._queue_state()
        )
        if screen.container_id not in local and not stale_queue:
            return
        before = self.navigator.view()
        try:
            await self.navigator.reload()
        except Exception as exc:  # the list already shown is better than a failure
            log.info("Could not refresh the menu: %s", exc)
            return
        if self.navigator.view() != before:
            self.changed()

    def _queue_state(self) -> tuple[Any, ...]:
        pb = self.playback
        if pb is None:
            return (self.room_id,)
        return (self.room_id, pb.source, pb.queue_length, pb.queue_position, pb.track.title)

    async def refresh_rooms(self, rediscover: bool = False) -> None:
        self._last_room_refresh = self.clock()
        try:
            rooms = await (self.backend.rediscover() if rediscover else self.backend.rooms())
        except Exception as exc:  # network failures must not stop the controller
            log.warning("Could not refresh rooms: %s", exc)
            self.connection = {"ok": False, "message": f"Discovery failed: {exc}"}
            self.changed()
            return
        was_multi_room = self.multi_room()
        self.rooms = sorted(rooms, key=lambda r: r.name)
        if not any(r.id == self.room_id for r in self.rooms):
            self._choose_room()
        if self.multi_room() != was_multi_room:
            await self._reload_home()  # Rooms appears or disappears
        self.changed()

    def multi_room(self) -> bool:
        """Rooms are mentioned on the display only when there is more than one speaker."""
        return len(self.rooms) > 1

    async def _reload_home(self) -> None:
        home = self.navigator.stack[0]
        if self.navigator.current is home and home.loaded:
            await self.navigator.reload()
        else:
            home.loaded = False

    def _choose_room(self) -> None:
        by_id = {r.id: r for r in self.rooms}
        saved = self.store.state.room
        preferred = self.config.sonos.preferred_room.lower()
        if saved in by_id:
            self.room_id = saved
            return
        for room in self.rooms:
            if preferred and room.name.lower() == preferred:
                self.room_id = room.id
                return
        online = [r for r in self.rooms if r.online]
        coordinators = [r for r in online if r.is_coordinator]
        choice = (coordinators or online or self.rooms or [None])[0]
        self.room_id = choice.id if choice else ""
        if choice:
            log.info("Selected room %s", choice.name)

    def current_room(self) -> Room | None:
        return next((r for r in self.rooms if r.id == self.room_id), None)

    async def refresh_playback(self) -> None:
        async with self._read_lock:
            await self._read_playback()

    async def _read_playback(self) -> None:
        room_id, backend = self.room_id, self.backend
        if not room_id:
            if self.playback is not None:
                self.playback = None
                self.up_next, self._up_next_key = [], None
                self.changed()
            self.connection = {"ok": False, "message": "No Sonos speakers found"}
            return
        previous = self.playback
        failure: Exception | None = None
        try:
            playback = await backend.playback(room_id)
        except Exception as exc:
            log.warning("Could not read playback for %s: %s", room_id, exc)
            playback, failure = Playback(room_id=room_id, online=False), exc
        if room_id != self.room_id or backend is not self.backend:
            return  # another room was chosen while this one was being read
        if failure:
            self.connection = {"ok": False, "message": str(failure) or type(failure).__name__}
        else:
            room = self.current_room()
            self.connection = (
                {"ok": True, "message": "Connected"}
                if playback.online
                else {"ok": False, "message": f"{room.name if room else 'Room'} is not responding"}
            )
        if playback.state == "playing":
            self.last_playing = self.clock()
            if (self.standby or self.screen_off) and not self._was_playing:
                log.info("Playback started elsewhere; waking from standby")
                self._wake()
                self.changed()
            self._was_playing = True
        elif playback.online and playback.state != "transitioning":
            self._was_playing = False
        playback = self._radio_song_shown(playback)
        differs = self._playback_differs(previous, playback)
        if differs:
            # Otherwise keep the sample already sent, so that small differences in the
            # position add up and are sent once they matter.
            self._note_lost_details(previous, playback)
            self.playback = playback
        up_next_changed = await self._refresh_up_next(playback)
        if up_next_changed or differs:
            self.changed()

    @staticmethod
    def _note_lost_details(old: Playback | None, new: Playback) -> None:
        """Record why Now Playing's artist and album line has gone, to trace faults."""
        if old is None or not new.online or new.state != "playing":
            return
        had = old.track.artist or old.track.album
        if had and not (new.track.artist or new.track.album):
            log.info(
                "No artist or album from the speaker: source %s, title %r, station %r, "
                "queue position %d",
                new.source,
                new.track.title,
                new.track.station,
                new.queue_position,
            )

    def _radio_song_shown(self, playback: Playback) -> Playback:
        """Radio song details worth showing.

        For Bauer stations (Absolute Radio, KISS, Magic and others), the song comes from
        Bauer's own service, shown only while it is playing; the stream's own text is
        late, stale or an advert marker. For other stations, the stream's text is
        dropped (so only the station shows) when it is a Sonos status code while a
        stream connects ("ZPSTR_BUFFERING"), an advert marker ("AD 6") or a placeholder
        with no letters or numbers ("_", as Virgin Radio sends).
        """
        track = playback.track
        if playback.source != "radio":
            return playback
        if self.radio_lookup and track.stream:
            bauer, song = self.radio_lookup.song(track.stream)
            if bauer:
                if song is None:
                    return replace(playback, track=replace(track, title="", artist="", album=""))
                shown = replace(track, title=song.title, artist=song.artist, album="")
                return replace(playback, track=replace(shown, art_url=song.image or track.art_url))
        if not track.title:
            return playback
        noise = (ADVERT, STREAM_STATUS)
        if NO_WORDS.match(track.title) or any(
            p.match(track.title) or p.match(track.artist) for p in noise
        ):
            return replace(playback, track=replace(track, title="", artist="", album=""))
        return playback

    async def _refresh_up_next(self, playback: Playback) -> bool:
        """Read the queue items after the current track, once per track change.

        Read-only. With shuffle on, queue order is not play order, so nothing is shown.
        Returns whether the list changed.
        """
        wanted = (
            playback.online
            and playback.source == "library"
            and not playback.shuffle
            and playback.queue_position >= 0
            and playback.queue_position + 1 < playback.queue_length
        )
        key = (
            (
                playback.room_id,
                playback.queue_position,
                playback.queue_length,
                playback.track.title,
            )
            if wanted
            else None
        )
        if key == self._up_next_key:
            return False
        self._up_next_key = key
        items: list[dict[str, str]] = []
        if key is not None:
            try:
                page = await self.backend.queue(
                    playback.room_id, playback.queue_position + 1, UP_NEXT_COUNT
                )
            except Exception as exc:
                log.warning("Could not read the queue: %s", exc)
                self._up_next_key = None  # try again next poll
            else:
                items = [{"title": i.title, "subtitle": i.subtitle} for i in page.items]
        changed = items != self.up_next
        self.up_next = items
        return changed

    @staticmethod
    def _playback_differs(old: Playback | None, new: Playback) -> bool:
        if old is None:
            return True
        a, b = old.to_dict(), new.to_dict()
        for key in ("elapsed", "sampled_at"):
            a.pop(key)
            b.pop(key)
        if a != b:
            return True
        expected = old.elapsed + (new.sampled_at - old.sampled_at if old.state == "playing" else 0)
        return abs(expected - new.elapsed) > 2.0

    # Timers ----------------------------------------------------------------------------

    async def _timer_loop(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            try:
                self.tick()
            except Exception:
                log.exception("Timer failed")

    def tick(self) -> None:
        now = self.clock()
        display = self.config.display
        if self.overlay and time.time() * 1000 >= self.overlay["until"]:
            self.overlay = None
        if self.view == "menu" and now - self.last_activity >= display.inactivity_timeout:
            self.view = "now_playing"
            self.changed()
        playing = self.playback is not None and self.playback.state == "playing"
        idle = now - max(self.last_activity, self.last_playing)
        if not self.standby and not playing and idle >= display.standby_timeout:
            log.info("Entering standby after %.0f seconds without playback", idle)
            self.standby = True
            self.view = "now_playing"
            self.changed()
        # Off after longer still; during playback, only if that is set.
        since = max(self.last_activity, self._lit_since, 0 if playing else self.last_playing)
        minutes = self.screen_off_after("screen_off_playing" if playing else "screen_off_idle")
        if self.screen_on and minutes and now - since >= minutes * 60:
            log.info("Screen off after %d minutes", minutes)
            self.screen_off = True
            self.view = "now_playing"
            self.changed()
        brightness = self.brightness()
        if brightness != self._last_brightness:
            self._last_brightness = brightness
            self.changed()

    @property
    def screen_on(self) -> bool:
        return not (self.screen_off or self.tv_off)

    @property
    def output_on(self) -> bool:
        """Whether the video output should be on: also while the display page is closed or
        has only just opened, so that it can fill the screen."""
        now = self.clock()
        settled = any(now - at >= DISPLAY_SETTLE_SECONDS for at in self._opened.values())
        return self.screen_on or not settled

    def _wake(self) -> None:
        self.standby = self.screen_off = False
        self._lit_since = self.clock()
        self.view = "now_playing"

    def set_tv_off(self, off: bool) -> None:
        """The television went into standby, or came back (or can no longer be asked)."""
        if off == self.tv_off:
            return
        log.info("The television is %s", "in standby: screen off" if off else "on: screen on")
        self.tv_off = off
        if off:
            self.view = "now_playing"
        else:
            self._wake()
        self.changed()

    def screen_off_after(self, key: str) -> int:
        """Minutes, from Settings or config.toml; 0 is never."""
        stored = getattr(self.store.state, key)
        return getattr(self.config.display, key) if stored is None else stored

    def brightness(self) -> float:
        display = self.config.display
        base = self.store.state.brightness or display.brightness
        if in_night_window(self.wall(), display.night_start, display.night_end):
            return min(base, display.night_brightness)
        return base

    # Messages --------------------------------------------------------------------------

    def _overlay(self, kind: str, **data: Any) -> None:
        self._overlay_seq += 1
        until = time.time() * 1000 + self.config.display.overlay_seconds * 1000
        self.overlay = {"kind": kind, "seq": self._overlay_seq, "until": until, **data}

    def message(self, text: str) -> None:
        self._overlay("message", text=text)
        self.changed()

    # Loading menu screens --------------------------------------------------------------

    async def _load(self, container_id: str, start: int, count: int) -> Page:
        if container_id == "menu:home":
            items = [i for i in HOME_ITEMS if i.id != "menu:rooms" or self.multi_room()]
            return Page(items, len(items))
        if container_id == "menu:queue":
            if not self.room_id:
                return Page([], 0)
            if self.playback and not self.playback.capabilities.queue:
                note = LibraryItem("queue:none", "No queue for this source", "note")
                return Page([note], 1)
            self._queue_shown = self._queue_state()
            page = await self.backend.queue(self.room_id, start, count)
            if not page.total:
                return Page([LibraryItem("queue:empty", "The queue is empty", "note")], 1)
            return page
        if container_id == "menu:presets":
            return Page(self._preset_items(), PRESET_SLOTS)
        if container_id == "menu:rooms":
            return Page(self._room_items(), len(self.rooms))
        if container_id == "menu:settings":
            items = self._setting_items()
            return Page(items, len(items))
        page = await self.backend.browse(container_id, start, count)
        if not page.total:
            return Page([LibraryItem("empty", "Nothing here", "note")], 1)
        return page

    def _preset_items(self) -> list[LibraryItem]:
        items = []
        for slot in range(1, PRESET_SLOTS + 1):
            saved = self.store.get_preset(slot)
            label = f"{slot % 10}"
            if saved:
                item = LibraryItem.from_dict(saved["item"])
                items.append(
                    LibraryItem(
                        f"preset:{slot}",
                        f"{label}  {item.title}",
                        "preset",
                        subtitle=item.subtitle,
                        art_url=item.art_url,
                        playable=True,
                        ref={"slot": slot},
                    )
                )
            else:
                items.append(
                    LibraryItem(f"preset:{slot}", f"{label}  Empty", "preset", ref={"slot": slot})
                )
        return items

    def _room_items(self) -> list[LibraryItem]:
        items = []
        for room in self.rooms:
            others = [n for n in room.group_names if n != room.name]
            if not room.online:
                subtitle = "Not responding"
            elif others:
                subtitle = "Grouped with " + ", ".join(others)
            else:
                subtitle = room.ip
            if room.id == self.room_id:
                subtitle = "Selected. " + subtitle
            items.append(
                LibraryItem(
                    f"room:{room.id}",
                    room.name,
                    "room",
                    subtitle=subtitle,
                    playable=True,
                    ref={"room_id": room.id},
                )
            )
        return items

    def _setting_items(self) -> list[LibraryItem]:
        show_date = self._clock_show_date()
        brightness = self.store.state.brightness or self.config.display.brightness
        settings = [
            *((key, title, options[self.look(key)]) for key, (options, title) in LOOK.items()),
            ("brightness", "Brightness", f"{round(brightness * 100)}%"),
            ("theme", "Colour", THEMES[self.theme()]["name"]),
            ("tv_mode", "TV mode", "On" if self.tv_mode() else "Off"),
            ("clock_date", "Date on clock", "On" if show_date else "Off"),
            *(
                (key, title, f"{self.screen_off_after(key)} min")
                if self.screen_off_after(key)
                else (key, title, "Never")
                for key, (title, _steps) in SCREEN_OFF.items()
            ),
        ]
        if self.playback and self.playback.capabilities.play_mode:
            settings += [
                ("shuffle", "Shuffle", "On" if self.playback.shuffle else "Off"),
                ("repeat", "Repeat", REPEAT_NAMES[self.playback.repeat]),
            ]
        return [
            LibraryItem(f"setting:{key}", title, "setting", subtitle=value, playable=True)
            for key, title, value in settings
        ]

    def _carry_over_display_mode(self) -> None:
        """The old display mode, saved before the look had settings of its own."""
        old = self.store.state.display_mode
        if not old:
            return
        if old == "classic":
            self.store.update(typeface="dots", artwork="off")
        elif old == "minimal":
            self.store.update(artwork="off")
        self.store.update(display_mode="")

    def look(self, key: str) -> str:
        """The artwork, text size or typeface setting: saved, or from config.toml."""
        stored = getattr(self.store.state, key)
        return stored if stored in LOOK[key][0] else getattr(self.config.display, key)

    def _set_look(self, key: str, value: str) -> str:
        options, title = LOOK[key]
        if value not in options:
            raise ValueError(f"unknown {title.lower()} {value!r}")
        self.store.update(**{key: value})
        if key == "typeface" and value != "dots":
            self._text_typeface = value
        return options[value]

    def theme(self) -> str:
        stored = self.store.state.theme
        return stored if stored in THEMES else self.config.display.theme

    def tv_mode(self) -> bool:
        stored = self.store.state.tv_mode
        return self.config.display.tv_mode if stored is None else stored

    def _set_tv_mode(self, on: bool) -> None:
        """TV mode fills the screen. The panel simulation draws the panel at its actual
        size instead and takes priority, so turning TV mode on turns the simulation off;
        otherwise the change would not be seen."""
        self.store.update(tv_mode=on)
        settings = self.simulation_settings()
        if on and settings["enabled"]:
            self.store.update(simulation=simulation.apply(settings, {"enabled": False}))

    def _clock_show_date(self) -> bool:
        stored = self.store.state.clock_show_date
        return self.config.display.clock_show_date if stored is None else stored

    # Dispatch --------------------------------------------------------------------------

    async def dispatch(self, action: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        args = args or {}
        try:
            act = Action(action)
        except ValueError:
            return {"ok": False, "message": f"Unknown action {action}"}
        async with self._lock:
            self.last_activity = self.clock()
            if self.tv_off:
                # Volume, presets and the like still work. Nothing can be seen, so menus
                # do not, until the television answers that it is on.
                if self.ask_tv:
                    self.ask_tv()
                if act in WAKE_ONLY or act in (Action.STANDBY, Action.SCREEN_OFF):
                    return {"ok": True, "message": "The television is off"}
            elif self.screen_off or (self.standby and act != Action.SCREEN_OFF):
                self._wake()
                if act in WAKE_ONLY or act in (Action.STANDBY, Action.SCREEN_OFF):
                    self.changed()
                    return {"ok": True, "message": "Woke from standby"}
            try:
                result = await self._handle(act, args)
            except BackendError as exc:
                log.info("%s failed: %s", act, exc)
                self.message(str(exc))
                result = {"ok": False, "message": str(exc)}
            except (ValueError, TypeError, KeyError) as exc:
                result = {"ok": False, "message": f"Invalid request: {exc}"}
            except Exception:
                log.exception("Unexpected error handling %s", act)
                self.message("Something went wrong")
                result = {"ok": False, "message": "Something went wrong"}
            await self._refresh_live_menu()
            self.changed()
            return result

    def _require_room(self) -> str:
        if not self.room_id:
            raise BackendError("No room selected")
        return self.room_id

    async def _handle(self, act: Action, args: dict[str, Any]) -> dict[str, Any]:
        handler = getattr(self, f"_do_{act.value}")
        message = await handler(args)
        return {"ok": True, "message": message or ""}

    # Transport and volume ---------------------------------------------------------------

    async def _do_play_pause(self, args: dict[str, Any]) -> str:
        room = self._require_room()
        if self.playback and self.playback.state == "playing":
            await self.backend.pause(room)
        else:
            await self.backend.play(room)
        await self.refresh_playback()
        return ""

    async def _do_resume(self, args: dict[str, Any]) -> str:
        room = self._require_room()
        if not (self.playback and self.playback.state == "playing"):
            await self.backend.play(room)
            await self.refresh_playback()
        return ""

    async def _do_pause(self, args: dict[str, Any]) -> str:
        room = self._require_room()
        if self.playback and self.playback.state == "playing":
            await self.backend.pause(room)
            await self.refresh_playback()
        return ""

    async def _do_next(self, args: dict[str, Any]) -> str:
        await self.backend.next(self._require_room())
        await self.refresh_playback()
        return ""

    async def _do_previous(self, args: dict[str, Any]) -> str:
        await self.backend.previous(self._require_room())
        await self.refresh_playback()
        return ""

    async def _do_seek(self, args: dict[str, Any]) -> str:
        await self.backend.seek(self._require_room(), float(args["seconds"]))
        await self.refresh_playback()
        return ""

    async def _change_volume(self, direction: int) -> str:
        room = self._require_room()
        step, maximum = self.config.volume.step, self.config.volume.maximum
        volume = await self.backend.change_volume(room, direction * step, maximum)
        await self.refresh_playback()
        muted = bool(self.playback and self.playback.muted)
        at_limit = bool(maximum and direction > 0 and volume >= maximum)
        self._overlay("volume", volume=volume, muted=muted, at_limit=at_limit, maximum=maximum)
        return str(volume)

    async def _do_volume_up(self, args: dict[str, Any]) -> str:
        return await self._change_volume(+1)

    async def _do_volume_down(self, args: dict[str, Any]) -> str:
        return await self._change_volume(-1)

    async def _do_mute(self, args: dict[str, Any]) -> str:
        room = self._require_room()
        muted = not (self.playback and self.playback.muted)
        await self.backend.set_mute(room, muted)
        await self.refresh_playback()
        volume = self.playback.volume if self.playback else 0
        self._overlay(
            "volume", volume=volume, muted=muted, at_limit=False, maximum=self.config.volume.maximum
        )
        return "Muted" if muted else "Unmuted"

    async def _do_shuffle(self, args: dict[str, Any]) -> str:
        room = self._require_room()
        pb = self.playback or Playback(room_id=room)
        await self.backend.set_play_mode(room, not pb.shuffle, pb.repeat)
        await self.refresh_playback()
        text = "Shuffle on" if self.playback and self.playback.shuffle else "Shuffle off"
        self.message(text)
        return text

    async def _do_repeat(self, args: dict[str, Any]) -> str:
        room = self._require_room()
        pb = self.playback or Playback(room_id=room)
        order = ["none", "all", "one"]
        repeat = order[(order.index(pb.repeat) + 1) % 3]
        await self.backend.set_play_mode(room, pb.shuffle, repeat)
        await self.refresh_playback()
        text = f"Repeat: {REPEAT_NAMES[repeat]}"
        self.message(text)
        return text

    # Views -----------------------------------------------------------------------------

    async def _show_menu(self, path: list[str] | None = None) -> None:
        if path is not None:
            await self.navigator.go_to(path)
        await self.navigator.ensure_loaded()
        self.view = "menu"

    async def _do_home(self, args: dict[str, Any]) -> str:
        self.navigator.home()
        await self._show_menu()
        return ""

    async def _do_browse(self, args: dict[str, Any]) -> str:
        await self._show_menu(["menu:library"])
        return ""

    async def _do_favourites(self, args: dict[str, Any]) -> str:
        await self._show_menu(["favourites"])
        return ""

    async def _do_queue(self, args: dict[str, Any]) -> str:
        await self._show_menu(["menu:queue"])
        return ""

    async def _do_rooms(self, args: dict[str, Any]) -> str:
        if not self.multi_room():
            return ""  # one speaker: there is nothing to choose
        await self._show_menu(["menu:rooms"])
        self._focus_current_room()
        return ""

    def _focus_current_room(self) -> None:
        """Open the Rooms list with the selected room highlighted."""
        screen = self.navigator.current
        if screen.container_id != "menu:rooms":
            return
        for index, item in enumerate(screen.items):
            if item.ref.get("room_id") == self.room_id:
                screen.cursor = index

    async def _do_now_playing(self, args: dict[str, Any]) -> str:
        self.view = "now_playing"
        return ""

    async def _do_display_mode(self, args: dict[str, Any]) -> str:
        """Switch between dot-matrix and the text typeface last used."""
        current = self.look("typeface")
        text = self._text_typeface if self._text_typeface in TYPEFACES else "nunito"
        name = self._set_look("typeface", text if current == "dots" else "dots")
        self.message(name)
        return name

    async def _do_text_size(self, args: dict[str, Any]) -> str:
        sizes = list(TEXT_SIZES)
        following = sizes[(sizes.index(self.look("text_size")) + 1) % len(sizes)]
        name = self._set_look("text_size", following)
        self.message(f"Text size: {name}")
        return name

    async def _set_look_from(self, key: str, args: dict[str, Any]) -> str:
        name = self._set_look(key, str(args.get("value")))
        if self.view == "menu" and self.navigator.current.container_id == "menu:settings":
            await self.navigator.reload()
        return name

    async def _do_set_artwork(self, args: dict[str, Any]) -> str:
        return await self._set_look_from("artwork", args)

    async def _do_set_text_size(self, args: dict[str, Any]) -> str:
        return await self._set_look_from("text_size", args)

    async def _do_set_typeface(self, args: dict[str, Any]) -> str:
        return await self._set_look_from("typeface", args)

    async def _do_set_theme(self, args: dict[str, Any]) -> str:
        theme = str(args["theme"])
        if theme not in THEMES:
            raise ValueError(f"unknown colour {theme!r}")
        self.store.update(theme=theme)
        if self.view == "menu" and self.navigator.current.container_id == "menu:settings":
            await self.navigator.reload()
        return theme

    async def _do_set_tv_mode(self, args: dict[str, Any]) -> str:
        on = args.get("on")
        if not isinstance(on, bool):
            raise ValueError("on must be true or false")
        self._set_tv_mode(on)
        if self.view == "menu" and self.navigator.current.container_id == "menu:settings":
            await self.navigator.reload()
        return "On" if on else "Off"

    async def _do_set_simulation(self, args: dict[str, Any]) -> str:
        settings = simulation.apply(self.simulation_settings(), args)
        self.store.update(simulation=settings)
        return "On" if settings["enabled"] else "Off"

    def simulation_settings(self) -> dict[str, Any]:
        return simulation.current(self.store.state.simulation)

    async def _do_set_brightness(self, args: dict[str, Any]) -> str:
        value = float(args["value"])
        if not 0.05 <= value <= 1.0:
            raise ValueError("brightness must be between 0.05 and 1.0")
        self.store.update(brightness=round(value, 2))
        return f"{round(value * 100)}%"

    async def _do_brightness(self, args: dict[str, Any]) -> str:
        """Step down through brightness levels, wrapping round to full."""
        levels = (1.0, 0.7, 0.45, 0.25)
        current = self.store.state.brightness or self.config.display.brightness
        lower = [level for level in levels if level < current - 0.01]
        return await self._do_set_brightness({"value": lower[0] if lower else levels[0]})

    async def _do_standby(self, args: dict[str, Any]) -> str:
        # Waking is handled in dispatch; reaching here means entering standby.
        self.standby = True
        await self._leave_display()
        return "Standby"

    async def _do_screen_off(self, args: dict[str, Any]) -> str:
        self.screen_off = True
        await self._leave_display()
        return "Screen off"

    async def _leave_display(self) -> None:
        self.view = "now_playing"
        if (
            self.config.display.standby_pauses_playback
            and self.playback
            and self.playback.state == "playing"
        ):
            await self.backend.pause(self._require_room())
            await self.refresh_playback()

    # Menu navigation -------------------------------------------------------------------

    async def _do_up(self, args: dict[str, Any]) -> str:
        if self.view == "menu":
            await self.navigator.move(-1)
        elif args.get("volume"):
            return await self._change_volume(+1)
        else:
            await self._show_menu()  # from Now Playing, Up and Down open the menu
        return ""

    async def _do_down(self, args: dict[str, Any]) -> str:
        if self.view == "menu":
            await self.navigator.move(+1)
        elif args.get("volume"):
            return await self._change_volume(-1)
        else:
            await self._show_menu()
        return ""

    async def _do_back(self, args: dict[str, Any]) -> str:
        if self.view == "now_playing":
            if args.get("track"):
                return await self._do_previous(args)
            await self._show_menu()
        # A Menu button leaves the menu at once, on a remote where Left goes back a level.
        elif args.get("menu") or not self.navigator.back():
            self.view = "now_playing"
        return ""

    def _selected(self) -> LibraryItem | None:
        return self.navigator.current.selected if self.view == "menu" else None

    async def _do_into(self, args: dict[str, Any]) -> str:
        if self.view == "now_playing" and args.get("track"):
            return await self._do_next(args)
        item = self._selected()
        if item is None:
            return ""
        if item.id == "menu:now_playing":
            self.view = "now_playing"
        elif item.kind == "setting":
            return await self._activate_setting(item)
        elif item.browsable:
            await self.navigator.open(item)
            self._focus_current_room()
        return ""

    async def _do_play(self, args: dict[str, Any]) -> str:
        if self.view == "now_playing":
            if args.get("toggle"):  # a remote whose centre button is also Play/Pause
                return await self._do_play_pause(args)
            return await self._do_resume(args)  # as on the original Squeezebox
        item = self._selected()
        if item is None:
            return ""
        screen = self.navigator.current
        if item.id == "menu:now_playing":
            self.view = "now_playing"
            return ""
        if item.kind == "note":
            return ""
        if item.kind == "setting":
            return await self._activate_setting(item)
        if item.kind == "room":
            return await self._select_room(item.ref["room_id"])
        if item.kind == "preset":
            return await self._recall(int(item.ref["slot"]))
        if screen.container_id == "menu:queue":
            await self.backend.play_queue_index(self._require_room(), screen.cursor)
            await self.refresh_playback()
            self.view = "now_playing"
            return ""
        if item.playable:
            context = None
            container = screen.container
            if item.kind == "track" and container and container.kind in ("album", "playlist"):
                context = container
            await self.backend.play_item(self._require_room(), item, context, screen.cursor)
            await self.refresh_playback()
            self.view = "now_playing"
            title = context.title if context else item.title
            self.message(f"Playing {title}")
            return f"Playing {title}"
        if item.browsable:
            await self.navigator.open(item)
            self._focus_current_room()
        return ""

    async def _do_add(self, args: dict[str, Any]) -> str:
        if self.view != "menu":
            return ""  # nothing is selected on Now Playing or the clock
        item = self._selected()
        if item is None:
            return ""
        if item.kind == "preset":
            # Add on a preset slot saves what is playing there: no long press needed.
            return await self._do_preset_save({"slot": item.ref["slot"]})
        if self.navigator.current.container_id == "menu:queue":
            self.message("Already in the queue")
            return ""
        if not item.playable or item.kind not in SAVABLE_KINDS:
            return ""
        await self.backend.add_item(self._require_room(), item)
        await self.refresh_playback()
        self.message(f"Added {item.title} to the queue")
        return "Added"

    async def _activate_setting(self, item: LibraryItem) -> str:
        key = item.id.removeprefix("setting:")
        if key in LOOK:
            options = list(LOOK[key][0])
            self._set_look(key, options[(options.index(self.look(key)) + 1) % len(options)])
        elif key == "brightness":
            current = self.store.state.brightness or self.config.display.brightness
            nearest = min(
                range(len(BRIGHTNESS_STEPS)), key=lambda i: abs(BRIGHTNESS_STEPS[i] - current)
            )
            self.store.update(brightness=BRIGHTNESS_STEPS[(nearest + 1) % len(BRIGHTNESS_STEPS)])
        elif key == "theme":
            names = list(THEMES)
            self.store.update(theme=names[(names.index(self.theme()) + 1) % len(names)])
        elif key == "tv_mode":
            self._set_tv_mode(not self.tv_mode())
        elif key == "clock_date":
            self.store.update(clock_show_date=not self._clock_show_date())
        elif key in SCREEN_OFF:
            now, steps = self.screen_off_after(key), SCREEN_OFF[key][1]
            self.store.update(**{key: next((step for step in steps if step > now), 0)})
        elif key == "shuffle":
            await self._do_shuffle({})
        elif key == "repeat":
            await self._do_repeat({})
        await self.navigator.reload()
        return ""

    # Rooms and presets -----------------------------------------------------------------

    async def _select_room(self, room_id: str) -> str:
        room = next((r for r in self.rooms if r.id == room_id), None)
        if room is None:
            raise BackendError("That room is no longer available")
        self.room_id = room_id
        if not self.simulating:  # simulated rooms are not remembered
            self.store.update(room=room_id)
        self.playback = None
        await self.refresh_playback()
        if self.view == "menu" and self.navigator.current.container_id == "menu:rooms":
            await self.navigator.reload()
        self.message(f"Room: {room.name}")
        return room.name

    async def _do_select_room(self, args: dict[str, Any]) -> str:
        return await self._select_room(str(args["room_id"]))

    def _slot(self, args: dict[str, Any]) -> int:
        slot = int(args["slot"])
        if not 1 <= slot <= PRESET_SLOTS:
            raise ValueError(f"preset slot must be 1 to {PRESET_SLOTS}")
        return slot

    async def _recall(self, slot: int) -> str:
        saved = self.store.get_preset(slot)
        if not saved:
            self.message(f"Preset {slot % 10} is empty")
            return "Empty"
        if saved.get("backend") != self.backend.name:
            self.message(f"Preset {slot % 10} was saved in {saved.get('backend')} mode")
            return "Wrong backend"
        item = LibraryItem.from_dict(saved["item"])
        await self.backend.play_item(self._require_room(), item)
        await self.refresh_playback()
        self.view = "now_playing"
        self.message(f"Preset {slot % 10}: {item.title}")
        return item.title

    async def _do_preset_recall(self, args: dict[str, Any]) -> str:
        return await self._recall(self._slot(args))

    async def _do_preset_holding(self, args: dict[str, Any]) -> str:
        slot = self._slot(args)
        self.message(f"Keep holding to save preset {slot % 10}")
        return ""

    async def _do_preset_save(self, args: dict[str, Any]) -> str:
        slot = self._slot(args)
        if self.simulating:  # the real presets are kept
            self.message("Presets can't be saved with simulated speakers")
            return "Simulated speakers"
        item = self._selected()
        if item is None or not item.playable or item.kind not in SAVABLE_KINDS:
            item = await self.backend.current_item(self._require_room())
        if item is None:
            self.message("This can't be saved as a preset")
            return "Not savable"
        self.store.set_preset(
            slot,
            {
                "item": item.to_dict(),
                "backend": self.backend.name,
                "saved_at": datetime.now(self._tz).isoformat(timespec="seconds"),
            },
        )
        if self.view == "menu" and self.navigator.current.container_id == "menu:presets":
            await self.navigator.reload()
        self.message(f"Preset {slot % 10} saved: {item.title}")
        return item.title

    # Display reports -------------------------------------------------------------------

    DISPLAY_FIELDS = ("page", "viewport", "screen", "device_pixel_ratio", "simulation")

    def record_display(self, client: str, info: dict[str, Any]) -> None:
        """Remember what an open display page measured about its screen (viewport,
        screen size, device pixel ratio and any simulated panel), for diagnostics."""
        entry = {k: info[k] for k in self.DISPLAY_FIELDS if k in info}
        if len(repr(entry)) > 2000:
            return
        self.displays[client] = {**entry, "at": time.time()}
        if entry.get("page") == "display" and client.startswith("127.0.0.1:"):
            self._opened.setdefault(client, self.clock())

    def forget_display(self, client: str) -> None:
        self.displays.pop(client, None)
        self._opened.pop(client, None)

    # Remote learning -------------------------------------------------------------------

    def record_key(self, key: str, code: str, action: str | None) -> None:
        """Remember a key a display received, so remote buttons can be identified and
        mapped from the development page."""
        entry = {"key": key[:40], "code": code[:40], "action": action, "at": time.time()}
        self.keys_seen.appendleft(entry)
        log.info("Key %r (code %r) -> %s", entry["key"], entry["code"], action or "unmapped")
        self.changed()

    # Snapshot --------------------------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        room = self.current_room()
        display = self.config.display
        playback = self.playback.to_dict() if self.playback else None
        if playback:
            track = playback["track"]
            library = playback.get("source") == "library"
            track["art_url"] = display_art(
                track["art_url"],
                track["artist"] if library else "",
                track["album"] if library else "",
            )
        menu = self.navigator.view() if self.view == "menu" else None
        if menu:
            for entry in menu["items"]:
                album = entry["kind"] == "album"
                entry["art_url"] = display_art(
                    entry["art_url"],
                    entry.get("subtitle", "") if album else "",
                    entry["title"] if album else "",
                )
                entry["covers"] = [
                    display_art(c["art_url"], c["artist"], c["album"]) for c in entry["covers"]
                ]
        return {
            "type": "state",
            "view": self.view,
            "look": {
                "artwork": self.look("artwork"),
                "artwork_seconds": display.artwork_seconds,
                "text_size": self.look("text_size"),
                "typeface": self.look("typeface"),
            },
            "looks": {key: options for key, (options, _title) in LOOK.items()},
            "standby": self.standby,
            "screen_on": self.screen_on,
            "brightness": self.brightness(),
            "theme": {"id": self.theme(), **THEMES[self.theme()]},
            "themes": {key: value["name"] for key, value in THEMES.items()},
            "clock": {
                "timezone": self.timezone,
                "h24": display.clock_24h,
                "show_date": self._clock_show_date(),
            },
            "room": room.to_dict() if room else None,
            "rooms": [r.to_dict() for r in self.rooms],
            "multi_room": self.multi_room(),
            "playback": playback,
            "up_next": self.up_next,
            "menu": menu,
            "overlay": self.overlay,
            "connection": {**self.connection, "backend": self.backend.name},
            "simulating": self.simulating,
            "presets": {
                str(slot): (LibraryItem.from_dict(p["item"]).title if p else None)
                for slot in range(1, PRESET_SLOTS + 1)
                for p in [self.store.get_preset(slot)]
            },
            "keys_seen": list(self.keys_seen),
            "volume_maximum": self.config.volume.maximum,
            "resolution": display.resolution,
            "tv_mode": self.tv_mode(),
            "simulation": simulation.snapshot(self.simulation_settings()),
            "resolutions": {k: list(v) for k, v in RESOLUTIONS.items()},
            "server_time": time.time(),
        }

    def diagnostics(self) -> dict[str, Any]:
        return {
            **self.backend.diagnostics(),
            "connection": self.connection,
            "room_id": self.room_id,
            "rooms": [r.to_dict() for r in self.rooms],
            "subscribers": len(self._subscribers),
            "timezone": self.timezone,
            "poll_interval": self.config.sonos.poll_interval,
            "inputs": [getattr(source, "status", "") for source in self.inputs],
            "displays": list(self.displays.values()),
        }
