"""Live backend logic, tested against fake speakers (no network)."""

from __future__ import annotations

import pytest

from squeezybox.config import SonosConfig
from squeezybox.sonos.backend import BackendError
from squeezybox.sonos.controller import SocoBackend, capabilities_for, format_hms, parse_hms
from squeezybox.sonos.models import Room


class FakeGroup:
    def __init__(self, volume=30, mute=False):
        self.volume = volume
        self.mute = mute
        self.relative_calls = []

    def set_relative_volume(self, delta):
        self.relative_calls.append(delta)
        self.volume += delta
        return self.volume


class FakeSpeaker:
    ip_address = "192.168.5.40"
    play_mode = "SHUFFLE"
    queue_size = 9
    volume = 30
    mute = False

    def __init__(self, uri="x-file-cifs://pi/Music/a.flac", title="So What", artist="Miles Davis"):
        self.uri = uri
        self.title = title
        self.artist = artist
        self.group = FakeGroup()
        self.calls = []

    def get_current_transport_info(self):
        return {"current_transport_state": "PAUSED_PLAYBACK"}

    def get_current_track_info(self):
        return {
            "title": self.title,
            "artist": self.artist,
            "album": "Kind of Blue",
            "album_art": "http://192.168.5.40:1400/getaa?u=x",
            "duration": "0:09:22",
            "position": "0:02:18",
            "playlist_position": "3",
            "uri": self.uri,
        }

    def get_current_media_info(self):
        return {"channel": "BBC Radio 6 Music", "uri": self.uri}

    @staticmethod
    def music_source_from_uri(uri):
        if uri.startswith("x-sonosapi-stream:"):
            return "RADIO"
        if uri.startswith("x-sonos-vli:"):
            return "SPOTIFY_CONNECT"
        return "LIBRARY"

    def pause(self):
        self.calls.append("pause")

    def stop(self):
        self.calls.append("stop")

    def seek(self, position):
        self.calls.append(("seek", position))

    def previous(self):
        self.calls.append("previous")


def make_backend(speaker: FakeSpeaker) -> SocoBackend:
    backend = SocoBackend(SonosConfig(mode="real"))
    room = Room("UID1", "Living Room", speaker.ip_address, "G1", "UID1", ["Living Room"])
    backend._rooms = {"UID1": room}
    backend._speakers = {"UID1": speaker}
    return backend


def test_time_helpers():
    assert parse_hms("0:09:22") == 562
    assert parse_hms("NOT_IMPLEMENTED") == 0
    assert parse_hms(None) == 0
    assert format_hms(3725) == "1:02:05"


def test_capabilities():
    assert not capabilities_for("radio").next
    assert not capabilities_for("spotify").queue
    assert capabilities_for("library").seek


async def test_reads_library_playback():
    backend = make_backend(FakeSpeaker())
    pb = await backend.playback("UID1")
    assert pb.state == "paused"
    assert pb.source == "library"
    assert pb.track.title == "So What"
    assert pb.track.duration == 562 and pb.elapsed == 138
    assert pb.queue_position == 2 and pb.queue_length == 9
    assert pb.shuffle and pb.repeat == "all"
    assert pb.volume == 30


async def test_reads_radio_metadata():
    speaker = FakeSpeaker(
        uri="x-sonosapi-stream:s44491", title="Khruangbin - Maria También", artist=""
    )
    pb = await make_backend(speaker).playback("UID1")
    assert pb.source == "radio"
    assert pb.track.artist == "Khruangbin"
    assert pb.track.title == "Maria También"
    assert pb.track.station == "BBC Radio 6 Music"
    assert not pb.capabilities.seek and pb.queue_length == 0


async def test_spotify_connect_detected():
    pb = await make_backend(FakeSpeaker(uri="x-sonos-vli:RINCON_1:2,spotify:x")).playback("UID1")
    assert pb.source == "spotify" and not pb.capabilities.queue


async def test_volume_limit_applies_to_group():
    speaker = FakeSpeaker()
    backend = make_backend(speaker)
    assert await backend.change_volume("UID1", +2, 31) == 31  # capped step
    assert speaker.group.relative_calls == [1]
    assert await backend.change_volume("UID1", +2, 31) == 31  # at limit: no call
    assert speaker.group.relative_calls == [1]
    assert await backend.change_volume("UID1", -4, 31) == 27


async def test_pause_stops_radio():
    speaker = FakeSpeaker(uri="x-sonosapi-stream:s1")
    await make_backend(speaker).pause("UID1")
    assert speaker.calls == ["stop"]


async def test_previous_restarts_track_after_three_seconds():
    speaker = FakeSpeaker()
    await make_backend(speaker).previous("UID1")
    assert speaker.calls == [("seek", "0:00:00")]


async def test_errors_become_backend_errors():
    from soco.exceptions import SoCoException

    speaker = FakeSpeaker()

    def broken():
        raise SoCoException("timeout")

    speaker.get_current_transport_info = broken
    with pytest.raises(BackendError, match="not responding"):
        await make_backend(speaker).playback("UID1")


async def test_unknown_room():
    with pytest.raises(BackendError):
        await make_backend(FakeSpeaker()).playback("NOPE")


def test_artwork_hosts_are_speaker_addresses():
    assert make_backend(FakeSpeaker()).trusted_artwork_hosts() == {"192.168.5.40"}


class FakeTrack:
    def __init__(self, title, album, number):
        self.title = title
        self.album = album
        self.original_track_number = number
        self.item_id = f"S://pi/Music/{album}/{number}.flac"
        self.item_class = "object.item.audioItem.musicTrack"
        self.creator = "The Beatles"
        self.album_art_uri = ""


class FakeResult(list):
    def __init__(self, items, total):
        super().__init__(items)
        self.total_matches = total


class FakeLibrary:
    """An artist's "All" list, which Sonos sorts by track title."""

    def __init__(self, tracks):
        self.tracks = sorted(tracks, key=lambda t: t.title)
        self.browsed = []

    def browse(self, ml_item, start=0, max_items=100):
        self.browsed.append((ml_item.item_id, start))
        return FakeResult(self.tracks[start : start + max_items], len(self.tracks))

    def build_album_art_full_uri(self, uri):
        return uri


ALL_ID = "A:ALBUMARTIST/Beatles/"
BEATLES = [
    FakeTrack("Lovely Rita", "Sgt. Pepper", 10),
    FakeTrack("A Day in the Life", "Sgt. Pepper", 13),
    FakeTrack("Getting Better", "Sgt. Pepper", 4),
    FakeTrack("Come Together", "Abbey Road", 1),
    FakeTrack("Something", "Abbey Road", 2),
]


def test_artist_all_list_is_in_album_order():
    from squeezybox.sonos import library

    ml = FakeLibrary(BEATLES)
    titles = [t.title for t in library.all_tracks(ml, ALL_ID)]
    assert titles == [
        "Come Together",
        "Something",
        "Getting Better",
        "Lovely Rita",
        "A Day in the Life",
    ]
    assert library.is_all_tracks(ALL_ID)
    assert not library.is_all_tracks("A:ALBUMARTIST/Beatles/Abbey%20Road")


def test_artist_all_list_browses_in_album_order_by_page(monkeypatch):
    from squeezybox.sonos import library

    monkeypatch.setattr(library, "to_didl_string", lambda obj: "")

    speaker = type("Speaker", (), {"music_library": FakeLibrary(BEATLES)})()
    page = library.browse(speaker, ALL_ID, 1, 2)
    assert [i.title for i in page.items] == ["Something", "Getting Better"]
    assert [i.id for i in page.items] == [f"{ALL_ID}/1", f"{ALL_ID}/2"]
    assert page.total == 5


def test_album_order_applies_only_to_all_lists():
    from types import SimpleNamespace

    from squeezybox.sonos.controller import _album_ordered

    speaker = SimpleNamespace(music_library=FakeLibrary(BEATLES))
    tracks = _album_ordered(speaker, SimpleNamespace(item_id=ALL_ID))
    assert [t.title for t in tracks][:2] == ["Come Together", "Something"]
    assert _album_ordered(speaker, SimpleNamespace(item_id="A:ALBUM/Abbey%20Road")) is None


class FakeDates:
    years = {"abbey road": 1969, "sgt. pepper": 1967}

    def year(self, artist, album):
        assert artist == "Beatles"
        return self.years.get(album.casefold())

    def disc(self, album, track, title):
        return None


def test_all_list_puts_albums_in_release_order():
    from squeezybox.sonos import library

    ml = FakeLibrary(BEATLES + [FakeTrack("Aardvark", "Undated Album", 1)])
    titles = [t.title for t in library.all_tracks(ml, ALL_ID, FakeDates())]
    assert titles[:3] == ["Getting Better", "Lovely Rita", "A Day in the Life"]
    assert titles[3:] == ["Come Together", "Something", "Aardvark"]


def test_artist_albums_in_release_order():
    from squeezybox.sonos import library

    class Album:
        item_class = "object.container.album.musicAlbum"

        def __init__(self, title):
            self.title = title

    class All:
        item_class = "object.container.playlistContainer.sameArtist"
        title = "All"

    children = [All(), Album("Abbey Road"), Album("Help!"), Album("Sgt. Pepper")]
    ml = type(
        "ML",
        (),
        {
            "browse": lambda self, item, start=0, max_items=100: FakeResult(
                children[start : start + max_items], len(children)
            )
        },
    )()
    ordered = library.artist_albums(ml, "A:ALBUMARTIST/Beatles", FakeDates())
    assert [a.title for a in ordered] == ["All", "Sgt. Pepper", "Abbey Road", "Help!"]


def test_artist_ids():
    from squeezybox.sonos import library

    assert library.is_artist("A:ALBUMARTIST/Beatles")
    assert library.is_artist("A:GENRE/Rock/Beatles")
    assert not library.is_artist("A:ALBUMARTIST/Beatles/")
    assert not library.is_artist("A:ALBUMARTIST/Beatles/Abbey%20Road")
    assert not library.is_artist("A:GENRE/Rock")
    assert library.artist_name("A:ALBUMARTIST/Pearl%20Jam/") == "Pearl Jam"
