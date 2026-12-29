from __future__ import annotations

import httpx

from squeezybox.api.lookup import ArtworkLookup, clean_album, names_match

JPEG = b"\xff\xd8\xff fake jpeg"


def transport(calls, musicbrainz=None, itunes=None):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        host = request.url.host
        if host == "musicbrainz.org":
            return httpx.Response(200, json={"release-groups": musicbrainz or []})
        if host == "coverartarchive.org":
            return httpx.Response(307, headers={"location": "https://ia800.us.archive.org/x.jpg"})
        if host.endswith("archive.org") or host.endswith("mzstatic.com"):
            return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})
        if host == "itunes.apple.com":
            return httpx.Response(200, json={"results": itunes or []})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def make(tmp_path, calls, **kwargs):
    client = httpx.AsyncClient(transport=transport(calls, **kwargs))
    lookup = ArtworkLookup(tmp_path / "cache", client=client)
    lookup._mb_last = -10  # no rate-limit wait in tests
    return lookup


GROUP = {
    "id": "abc",
    "score": 100,
    "title": "Days of Speed",
    "artist-credit": [{"name": "Paul Weller", "joinphrase": ""}],
}


def test_album_cleaning_and_matching():
    assert clean_album("Ten (Disc 1 of 2)") == "Ten"
    assert clean_album("Brothers in Arms (SBM remastered)") == "Brothers in Arms"
    assert clean_album("The Promise CD 2") == "The Promise"
    assert names_match("The Beatles", "Beatles")
    assert names_match("Simon & Garfunkel", "Simon and Garfunkel")
    assert not names_match("Ten", "Vs.")


async def test_musicbrainz_then_cached_on_disk(tmp_path):
    calls = []
    lookup = make(tmp_path, calls, musicbrainz=[GROUP])
    assert await lookup.find("Paul Weller", "Days of Speed") == (JPEG, "image/jpeg")
    assert any("coverartarchive.org/release-group/abc" in c for c in calls)
    await lookup.close()

    calls.clear()
    again = make(tmp_path, calls)
    assert await again.find("Paul Weller", "Days of Speed (Disc 1)") == (JPEG, "image/jpeg")
    assert calls == []


async def test_falls_back_to_itunes(tmp_path):
    calls = []
    result = {
        "collectionName": "Days of Speed",
        "artistName": "Paul Weller",
        "artworkUrl100": "https://is1.mzstatic.com/image/100x100bb.jpg",
    }
    lookup = make(tmp_path, calls, itunes=[result])
    assert await lookup.find("Paul Weller", "Days of Speed") == (JPEG, "image/jpeg")
    assert any("600x600bb" in c for c in calls)


async def test_miss_is_remembered(tmp_path):
    calls = []
    lookup = make(tmp_path, calls)
    assert await lookup.find("Nobody", "Nothing") is None
    count = len(calls)
    assert await lookup.find("Nobody", "Nothing") is None
    assert len(calls) == count


async def test_wrong_artist_rejected(tmp_path):
    calls = []
    group = dict(GROUP, **{"artist-credit": [{"name": "Someone Else"}]})
    lookup = make(tmp_path, calls, musicbrainz=[group])
    assert await lookup.find("Paul Weller", "Days of Speed") is None


async def test_redirect_to_unknown_host_refused(tmp_path):
    def handler(request):
        if request.url.host == "musicbrainz.org":
            return httpx.Response(200, json={"release-groups": [GROUP]})
        if request.url.host == "coverartarchive.org":
            return httpx.Response(302, headers={"location": "https://evil.example/x.jpg"})
        return httpx.Response(200, json={"results": []})

    lookup = ArtworkLookup(
        tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    lookup._mb_last = -10
    assert await lookup.find("Paul Weller", "Days of Speed") is None


async def test_network_error_is_not_recorded_as_miss(tmp_path):
    def handler(request):
        raise httpx.ConnectError("offline")

    lookup = ArtworkLookup(
        tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    lookup._mb_last = -10
    assert await lookup.find("Paul Weller", "Days of Speed") is None
    assert lookup._index == {}
