"""What Bauer radio stations are playing, from Bauer's own listening service.

Bauer's stations (Absolute Radio, KISS, Magic, Hits Radio, Greatest Hits Radio, Planet
Rock and others) are often streamed with song details that are late, stale or missing
(advert markers such as "AD 6" instead). Their apps use Bauer's "now playing" service,
which gives each song's start and end times, so a song can be shown only while it is
actually playing. Only the station code is sent. Real speakers only.

The station list (which maps stream addresses to stations) is read once a day. A
station's song is read in the background, so the display never waits for the network:
again when the current song is due to end, and otherwise every 20 seconds.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

log = logging.getLogger(__name__)

API = "https://listenapi.planetradio.co.uk/api9.2"
USER_AGENT = "Squeezybox/0.1 (personal Sonos controller)"
TIMEOUT = httpx.Timeout(8.0, connect=4.0)
# Bauer's stream servers. Only streams from these are looked up.
STREAM_DOMAINS = ("hellorayo.co.uk", "planetradio.co.uk", "bauerradio.com", "sharp-stream.com")
# Image hosts for Bauer's artist pictures, for the artwork proxy's allowlist.
IMAGE_HOSTS = ("assets.planetradio.co.uk", "media.bauerradio.com")
STATIONS_SECONDS = 24 * 3600
STATIONS_RETRY_SECONDS = 300
SONG_SECONDS = 20.0  # how often to ask when no song is current
GRACE_SECONDS = 30.0  # a song stays shown this long after its scheduled end
TIMES = ZoneInfo("Europe/London")  # Bauer's times are UK local time

Fetch = Callable[[str], Awaitable[Any]]


@dataclass
class Song:
    title: str
    artist: str
    image: str
    start: float  # epoch seconds
    finish: float

    def current(self, now: float) -> bool:
        return self.start - 5 <= now <= self.finish + GRACE_SECONDS


def stream_key(address: str) -> str:
    """A stream's identity, its host and first path segment, without the query (which
    holds listener details): "stream-ar.hellorayo.co.uk/absolute90shigh.aac". Accepts
    Sonos forms such as "aac://https://..." and "x-rincon-mp3radio://...". Empty for
    streams not from Bauer."""
    rest = address
    while "://" in rest and not rest.startswith(("http://", "https://")):
        rest = rest.split("://", 1)[1]
    if "://" not in rest:
        rest = "https://" + rest
    try:
        parts = urlsplit(rest)
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if not any(host == d or host.endswith("." + d) for d in STREAM_DOMAINS):
        return ""
    segment = parts.path.strip("/").split("/", 1)[0]
    return f"{host}/{segment}" if segment else ""


def parse_time(text: str) -> float | None:
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=TIMES).timestamp()
    except (TypeError, ValueError):
        return None


def song_from(data: Any) -> Song | None:
    if not isinstance(data, dict) or data.get("EventType") != "S":
        return None
    start, finish = parse_time(data.get("EventStart")), parse_time(data.get("EventFinish"))
    title, artist = str(data.get("TrackTitle") or ""), str(data.get("ArtistName") or "")
    if start is None or finish is None or not title:
        return None
    image = str(data.get("ImageUrl") or "")
    return Song(title, artist, image if image.startswith("https://") else "", start, finish)


class BauerNowPlaying:
    def __init__(
        self,
        fetch: Fetch | None = None,
        clock: Callable[[], float] = time.time,
        on_update: Callable[[], None] = lambda: None,
    ) -> None:
        self._client: httpx.AsyncClient | None = None
        self._fetch = fetch or self._http_get
        self.clock = clock
        self.on_update = on_update
        self._stations: dict[str, str] = {}  # stream key -> station code
        self._stations_due = 0.0
        self._songs: dict[str, Song | None] = {}  # station code -> latest song
        self._due: dict[str, float] = {}  # station code -> next read
        self._task: asyncio.Task[None] | None = None

    async def _http_get(self, url: str) -> Any:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
        response = await self._client.get(url)
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
        if self._client:
            await self._client.aclose()

    def song(self, stream: str) -> tuple[bool, Song | None]:
        """For a stream address: whether it is a Bauer station, and its current song
        (None when nothing is playing now, or not known yet). Never waits: a read
        happens in the background when due, and ``on_update`` is called afterwards."""
        key = stream_key(stream)
        if not key:
            return False, None
        now = self.clock()
        if now >= self._stations_due or key not in self._stations:
            if now >= self._stations_due:
                self._start(self._read_stations())
            return bool(self._stations) and key in self._stations, None
        code = self._stations[key]
        if now >= self._due.get(code, 0.0):
            self._start(self._read_song(code))
        song = self._songs.get(code)
        return True, song if song and song.current(now) else None

    def _start(self, job: Awaitable[None]) -> None:
        if self._task and not self._task.done():
            job.close()  # type: ignore[attr-defined]
            return
        self._task = asyncio.get_running_loop().create_task(job)  # type: ignore[arg-type]

    async def _read_stations(self) -> None:
        now = self.clock()
        self._stations_due = now + STATIONS_RETRY_SECONDS
        try:
            data = await self._fetch(f"{API}/stations/GB")
        except Exception as exc:  # network, HTTP or JSON errors
            log.info("Could not read Bauer's station list: %s", exc)
            return
        stations: dict[str, str] = {}
        for station in data if isinstance(data, list) else []:
            code = station.get("stationCode") if isinstance(station, dict) else None
            for entry in station.get("stationStreams") or [] if code else []:
                key = stream_key(str(entry.get("streamUrl") or ""))
                if key:
                    stations.setdefault(key, code)
        if stations:
            self._stations = stations
            self._stations_due = now + STATIONS_SECONDS
            log.info("Bauer station list: %d streams", len(stations))
        self.on_update()

    async def _read_song(self, code: str) -> None:
        now = self.clock()
        self._due[code] = now + SONG_SECONDS
        try:
            song = song_from(await self._fetch(f"{API}/nowplaying/{code}"))
        except Exception as exc:
            log.info("Could not read what %s is playing: %s", code, exc)
            return
        if song and song.current(now):
            # Ask again just after it ends, for the next song, but at least every minute.
            self._due[code] = now + min(60.0, max(SONG_SECONDS / 2, song.finish - now + 5))
        if song != self._songs.get(code):
            self._songs[code] = song
            self.on_update()
