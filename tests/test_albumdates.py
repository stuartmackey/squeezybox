"""Album release years and disc numbers, from tags and MusicBrainz (no network)."""

from __future__ import annotations

import httpx

from squeezybox import albumdates
from squeezybox.albumdates import AlbumDates, TagIndex, number_of, year_of
from squeezybox.api.lookup import ArtworkLookup

TAGS = {
    "pepper-04.mp3": {
        "album": "Sgt. Pepper’s Lonely Hearts Club Band",
        "artist": "The Beatles",
        "title": "Getting Better",
        "track": 4,
        "disc": 1,
        "year": 1967,
    },
    "abbey-01.mp3": {
        "album": "Abbey Road",
        "artist": "The Beatles",
        "title": "Come Together",
        "track": 1,
        "disc": 1,
        "year": 1969,
    },
    "ten-cd2-01.mp3": {
        "album": "Ten (Disc 2)",
        "artist": "Pearl Jam",
        "title": "Alive (live)",
        "track": 1,
        "disc": 2,
        "year": None,
    },
}


def library(tmp_path, monkeypatch, reads):
    music = tmp_path / "Music"
    music.mkdir()
    for name in TAGS:
        (music / name).write_bytes(b"")
    (music / "cover.jpg").write_bytes(b"")

    def fake_read(path):
        reads.append(path.name)
        return TAGS[path.name]

    monkeypatch.setattr(albumdates, "read_tags", fake_read)
    return TagIndex(music, tmp_path / "cache" / "music-tags.json")


def test_dates_and_numbers_from_tag_text():
    assert year_of("1987-06-01") == 1987
    assert year_of("") is None
    assert number_of("4/13") == 4
    assert number_of("04") == 4
    assert number_of("") is None


def test_tags_give_years_and_discs(tmp_path, monkeypatch):
    reads = []
    tags = library(tmp_path, monkeypatch, reads)
    assert tags.scan() == 3
    assert sorted(reads) == sorted(TAGS)  # music files only
    # Sonos says "Beatles" where the tags say "The Beatles".
    assert tags.year("Beatles", "Abbey Road") == 1969
    assert tags.year("Someone Else", "Sgt. Pepper’s Lonely Hearts Club Band") == 1967
    assert tags.year("Pearl Jam", "Ten") is None
    assert tags.disc("Ten", 1, "Alive (live)") == 2


def test_unchanged_files_are_not_read_again(tmp_path, monkeypatch):
    reads = []
    library(tmp_path, monkeypatch, reads).scan()
    reads.clear()
    again = TagIndex(tmp_path / "Music", tmp_path / "cache" / "music-tags.json")
    again.scan()
    assert reads == []
    assert again.year("Beatles", "Abbey Road") == 1969


class FakeLookup:
    def __init__(self, years, fail=False):
        self.years = years
        self.fail = fail
        self.asked = []

    async def release_year(self, artist, album):
        self.asked.append(album)
        if self.fail:
            raise httpx.ConnectError("offline")
        return self.years.get(album)


async def test_musicbrainz_fills_in_what_the_tags_lack(tmp_path, monkeypatch):
    tags = library(tmp_path, monkeypatch, [])
    lookup = FakeLookup({"Ten": 1991})
    dates = AlbumDates(tmp_path / "cache", tags, lookup)

    async def albums():
        return [("The Beatles", "Abbey Road"), ("Pearl Jam", "Ten"), ("Nobody", "Unknown")]

    await dates.prepare(albums)
    assert lookup.asked == ["Ten", "Unknown"]  # Abbey Road came from the tags
    assert dates.year("Pearl Jam", "Ten") == 1991
    assert dates.year("Nobody", "Unknown") is None

    # Saved, misses included, so nothing is looked up again.
    lookup.asked.clear()
    again = AlbumDates(tmp_path / "cache", tags, lookup)
    await again.prepare(albums)
    assert lookup.asked == []
    assert again.year("Pearl Jam", "Ten") == 1991


async def test_without_the_share_musicbrainz_is_used(tmp_path):
    tags = TagIndex(tmp_path / "missing", tmp_path / "cache" / "music-tags.json")
    lookup = FakeLookup({"Abbey Road": 1969})
    dates = AlbumDates(tmp_path / "cache", tags, lookup)

    async def albums():
        return [("The Beatles", "Abbey Road")]

    await dates.prepare(albums)
    assert dates.year("Beatles", "Abbey Road") == 1969


async def test_network_failure_is_not_saved_as_a_miss(tmp_path):
    lookup = FakeLookup({}, fail=True)
    dates = AlbumDates(tmp_path / "cache", None, lookup)

    async def albums():
        return [("The Beatles", "Abbey Road"), ("Pearl Jam", "Ten")]

    await dates.prepare(albums)
    assert lookup.asked == ["Abbey Road"]  # stops at the first failure
    lookup.fail, lookup.years = False, {"Abbey Road": 1969}
    await dates.prepare(albums)
    assert dates.year("The Beatles", "Abbey Road") == 1969


async def test_release_year_from_musicbrainz(tmp_path):
    def handler(request):
        assert request.url.host == "musicbrainz.org"
        groups = [
            {
                "id": "x",
                "score": 100,
                "title": "Sgt. Pepper's Lonely Hearts Club Band",
                "first-release-date": "1967-05-26",
                "artist-credit": [{"name": "The Beatles", "joinphrase": ""}],
            }
        ]
        return httpx.Response(200, json={"release-groups": groups})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    lookup = ArtworkLookup(tmp_path / "cache", client=client)
    lookup._mb_last = -10
    year = await lookup.release_year(
        "The Beatles", "Sgt. Pepper's Lonely Hearts Club Band (Remastered)"
    )
    assert year == 1967
    await lookup.close()
