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
