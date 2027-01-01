"""Covers from the music files, and queue entries whose file has moved (no network)."""

from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from mutagen.id3 import APIC, ID3

from squeezybox.api import app as app_module
from squeezybox.api.artwork import ArtworkProxy
from squeezybox.core import Controller
from squeezybox.musicfiles import MusicFiles, embedded_pictures, from_file_name
from squeezybox.sonos import library
from squeezybox.sonos.mock import MockBackend
from squeezybox.store import Store
from test_soco_backend import FakeSpeaker, make_backend

JPEG = b"\xff\xd8\xff\xe0cover"
BACK = b"\xff\xd8\xff\xe0back"
PNG = b"\x89PNG\r\n\x1a\nbeside"
SHARE = "x-file-cifs://pi/Music/"
NAME = "05. Sting - All This Time.mp3"


def uri(path: str) -> str:
    return SHARE + quote(path)


def art(path: str) -> str:
    return f"http://192.168.5.40:1400/getaa?s=1&u={quote(uri(path), safe='')}&v=18"


@pytest.fixture
def music(tmp_path):
    album = tmp_path / "Music" / "Sting" / "Live + Loud 100%"
    album.mkdir(parents=True)
    # One silent MPEG frame, repeated, is enough for mutagen to recognise an MP3.
    (album / NAME).write_bytes((b"\xff\xfb\x90\x00" + b"\0" * 413) * 8)
    return tmp_path / "Music"


def embed(path, *pictures):
    tags = ID3()
    for kind, data in pictures:
        tags.add(APIC(encoding=3, mime="image/jpeg", type=kind, desc=str(kind), data=data))
    tags.save(path)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (NAME, ("All This Time", "Sting")),
        ("01 - Roxanne.flac", ("Roxanne", "")),
        ("1-05 Roxanne.flac", ("Roxanne", "")),
        ("07 Roxanne.FLAC", ("Roxanne", "")),
        ("99 Problems.mp3", ("99 Problems", "")),
        ("12. Shape of My Heart - Live.mp3", ("Shape of My Heart - Live", "")),
        ("05.mp3", ("05", "")),
        ("All This Time", None),
    ],
)
def test_details_from_a_file_name(name, expected):
    assert from_file_name(name, uri(f"live/{name}")) == expected


def test_a_title_that_is_not_the_file_name_is_left_alone():
    assert from_file_name("Song.mp3", uri("live/other.mp3")) is None


def test_embedded_front_cover_is_preferred(music):
    path = next(music.rglob("*.mp3"))
    embed(path, (4, BACK), (3, JPEG))
    (path.parent / "cover.jpg").write_bytes(PNG)
    relative = str(path.relative_to(music))
    assert MusicFiles(music).artwork(art(relative)) == (JPEG, "image/jpeg")


def test_cover_beside_the_music_is_next(music):
    path = next(music.rglob("*.mp3"))
    files, url = MusicFiles(music), art(str(path.relative_to(music)))
    assert files.artwork(url) is None
    (path.parent / "Cover.JPG").write_bytes(b"not a picture")
    assert files.artwork(url) is None
    (path.parent / "Folder.png").write_bytes(PNG)
    assert files.artwork(url) == (PNG, "image/png")


def test_mp4_and_flac_covers():
    mp4 = SimpleNamespace(tags={"covr": [JPEG]})
    flac = SimpleNamespace(
        tags={},
        pictures=[SimpleNamespace(type=4, data=BACK), SimpleNamespace(type=3, data=JPEG)],
    )
    assert embedded_pictures(mp4) == [JPEG]
    assert embedded_pictures(flac) == [JPEG, BACK]


def test_never_reads_outside_the_music_folder(music):
    outside = music.parent / "private.mp3"
    embed(outside, (3, JPEG))
    (music / "link.mp3").symlink_to(outside)
    files = MusicFiles(music)
    for path in ("../private.mp3", str(outside), "/" + str(outside), "link.mp3", "a\0.mp3"):
        assert files.artwork(art(path)) is None
        assert not files.missing(uri(path))


def test_missing_only_when_certain(music):
    files = MusicFiles(music)
    assert files.missing(uri(f"live/{NAME}"))
    assert not files.missing(uri(str(next(music.rglob("*.mp3")).relative_to(music))))
    assert not files.missing("x-sonosapi-stream:s44491")
    assert not MusicFiles(music / "unmounted").missing(uri(f"live/{NAME}"))


class NameOnlySpeaker(FakeSpeaker):
    def get_current_track_info(self):
        return {**super().get_current_track_info(), "album": "", "album_art": ""}


async def test_now_playing_explains_a_moved_file(music):
    speaker = NameOnlySpeaker(uri=uri(f"live/{NAME}"), title=NAME, artist="")
    backend = make_backend(speaker)
    track = (await backend.playback("UID1")).track
    assert (track.title, track.artist, track.note) == ("All This Time", "Sting", "")  # unknown
    backend.files = MusicFiles(music)
    assert (await backend.playback("UID1")).track.note == "File moved or missing"
    speaker.uri = uri(str(next(music.rglob("*.mp3")).relative_to(music)))  # only untagged
    assert (await backend.playback("UID1")).track.note == ""


def test_queue_entry_for_a_moved_file_is_tidied(monkeypatch):
    plain = library.LibraryItem(id="queue:0", title=NAME, kind="track")
    monkeypatch.setattr(library, "to_item", lambda ml, obj, item_id: plain)
    entry = SimpleNamespace(resources=[SimpleNamespace(uri=uri(f"live/{NAME}"))])
    item = library._queue_item(None, entry, "queue:0")
    assert (item.title, item.subtitle) == ("All This Time", "Sting")


def test_own_cover_is_served_before_the_speaker_is_asked(config, music, monkeypatch):
    path = next(music.rglob("*.mp3"))
    embed(path, (3, JPEG))
    asked = []

    async def fetch(self, url):
        asked.append(url)
        return PNG, "image/png"

    monkeypatch.setattr(app_module, "music_files", lambda *_: MusicFiles(music))
    monkeypatch.setattr(ArtworkProxy, "fetch", fetch)
    monkeypatch.setattr(ArtworkProxy, "is_allowed", lambda self, url: "192.168.5.40" in url)
    controller = Controller(config, MockBackend(), Store(config.state_path))
    with TestClient(app_module.create_app(config, controller)) as client:
        own = client.get("/art/proxy", params={"url": art(str(path.relative_to(music)))})
        assert (own.content, own.headers["content-type"]) == (JPEG, "image/jpeg")
        assert not asked
        other = client.get("/art/proxy", params={"url": art("live/gone.mp3")})
        assert other.content == PNG and len(asked) == 1
