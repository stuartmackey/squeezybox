from __future__ import annotations

import asyncio

from squeezybox.sonos.nowplaying import BauerNowPlaying, parse_time, song_from, stream_key

STATIONS = [
    {
        "stationCode": "ab9",
        "stationStreams": [
            {"streamUrl": "https://stream-ar.hellorayo.co.uk/absolute90shigh.aac?direct=true"},
            {"streamUrl": "https://hls-ar.hellorayo.co.uk/absolute90shigh.aac/playlist.m3u8"},
        ],
    },
    {"stationCode": "xyz", "stationStreams": [{"streamUrl": "https://example.com/x.mp3"}]},
]
TEARDROP = {
    "EventType": "S",
    "EventStart": "2026-12-30 15:54:47",
    "EventFinish": "2026-12-30 15:59:20",
    "TrackTitle": "Teardrop",
    "ArtistName": "Massive Attack",
    "ImageUrl": "https://assets.planetradio.co.uk/artist/1-1/320x320/2617.jpg",
}
STREAM_URI = (
    "aac://https://stream-ar.hellorayo.co.uk/absolute90shigh.aac?direct=true"
    "&listenerid=123&firstname=Someone"
)


def test_stream_key_drops_the_query_and_other_hosts():
    assert stream_key(STREAM_URI) == "stream-ar.hellorayo.co.uk/absolute90shigh.aac"
    assert stream_key("x-rincon-mp3radio://stream-ar.hellorayo.co.uk/absolute90s.mp3") == (
        "stream-ar.hellorayo.co.uk/absolute90s.mp3"
    )
    assert stream_key("x-sonosapi-stream:s126362?sid=254") == ""
    assert stream_key("aac://https://example.com/radio.aac") == ""


def test_song_times_are_uk_local():
    song = song_from(TEARDROP)
    assert song and song.title == "Teardrop"
    assert song.finish - song.start == 273
    assert parse_time("2026-07-01 12:00:00") == parse_time("2026-07-01 11:00:00") + 3600
    assert song_from({**TEARDROP, "EventType": "A"}) is None  # not a song


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


async def test_lookup_reads_in_the_background_and_shows_only_current_songs():
    calls: list[str] = []
    now = [parse_time("2026-12-30 15:56:00")]

    async def fetch(url):
        calls.append(url.rsplit("/", 2)[-2:][-1])
        return STATIONS if url.endswith("/stations/GB") else TEARDROP

    updates = []
    lookup = BauerNowPlaying(fetch=fetch, clock=lambda: now[0], on_update=lambda: updates.append(1))
    assert lookup.song(STREAM_URI) == (False, None)  # nothing known yet; never waits
    await settle()
    assert lookup.song(STREAM_URI) == (True, None)  # station known; song being read
    await settle()
    bauer, song = lookup.song(STREAM_URI)
    assert bauer and song and song.artist == "Massive Attack"
    assert calls == ["GB", "ab9"] and updates
    now[0] = parse_time("2026-12-30 16:30:00")  # long finished: station only
    assert lookup.song(STREAM_URI)[1] is None
    assert lookup.song("aac://https://example.com/radio.aac") == (False, None)


async def test_lookup_failures_are_quiet():
    async def fetch(url):
        raise OSError("offline")

    lookup = BauerNowPlaying(fetch=fetch, clock=lambda: 0.0)
    assert lookup.song(STREAM_URI) == (False, None)
    await settle()
    assert lookup.song(STREAM_URI) == (False, None)
