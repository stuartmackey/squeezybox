from __future__ import annotations

import pytest

from squeezybox.sonos.backend import BackendError
from squeezybox.sonos.models import LibraryItem

LIVING = "RINCON_MOCK_LIVING"
KITCHEN = "RINCON_MOCK_KITCHEN"
STUDY = "RINCON_MOCK_STUDY"
BEDROOM = "RINCON_MOCK_BEDROOM"


async def test_rooms_and_groups(backend):
    rooms = {r.name: r for r in await backend.rooms()}
    assert set(rooms) == {"Living Room", "Kitchen", "Study", "Bedroom"}
    assert rooms["Living Room"].is_coordinator
    assert not rooms["Kitchen"].is_coordinator
    assert rooms["Kitchen"].coordinator_id == LIVING
    assert rooms["Kitchen"].group_names == ["Living Room", "Kitchen"]
    assert not rooms["Bedroom"].online


async def test_grouped_rooms_share_playback(backend):
    living = await backend.playback(LIVING)
    kitchen = await backend.playback(KITCHEN)
    assert living.track.title == kitchen.track.title == "So What"
    assert living.state == "playing"


async def test_playback_progresses_and_advances(backend, clock):
    first = await backend.playback(LIVING)
    clock.advance(10)
    assert (await backend.playback(LIVING)).elapsed == pytest.approx(first.elapsed + 10)
    clock.advance(first.track.duration)  # past the end of So What
    backend.advance()
    after = await backend.playback(LIVING)
    assert after.track.title == "Freddie Freeloader"
    assert after.queue_position == 1


async def test_pause_freezes_elapsed(backend, clock):
    await backend.pause(LIVING)
    paused = await backend.playback(LIVING)
    clock.advance(30)
    assert (await backend.playback(LIVING)).elapsed == pytest.approx(paused.elapsed)
    assert paused.state == "paused"


async def test_previous_restarts_after_three_seconds(backend, clock):
    await backend.next(LIVING)
    clock.advance(10)
    await backend.previous(LIVING)
    pb = await backend.playback(LIVING)
    assert pb.queue_position == 1 and pb.elapsed == pytest.approx(0)
    clock.advance(1)
    await backend.previous(LIVING)
    assert (await backend.playback(LIVING)).queue_position == 0


async def test_group_volume_respects_maximum(backend):
    start = (await backend.playback(LIVING)).volume
    assert await backend.change_volume(LIVING, +2, 60) == start + 2
    # Raising never goes past the limit.
    volume = await backend.change_volume(LIVING, +50, 60)
    assert volume == 60
    assert await backend.change_volume(LIVING, +2, 60) == 60
    # Lowering is always allowed.
    assert await backend.change_volume(LIVING, -10, 60) == 50
    # The kitchen follows, keeping its relative level.
    rooms = backend._rooms
    assert rooms[LIVING]["volume"] - rooms[KITCHEN]["volume"] == 6


async def test_volume_already_above_limit_is_not_lowered(backend):
    backend._rooms[STUDY]["volume"] = 80
    assert await backend.change_volume(STUDY, +2, 60) == 80


async def test_offline_room_raises(backend):
    with pytest.raises(BackendError, match="not responding"):
        await backend.play(BEDROOM)
    assert not (await backend.playback(BEDROOM)).online


async def test_spotify_has_no_queue_or_seek(backend):
    pb = await backend.playback(STUDY)
    assert pb.source == "spotify"
    assert pb.track.title == "Black"
    assert not pb.capabilities.queue and not pb.capabilities.seek
    assert (await backend.queue(STUDY, 0, 10)).total == 0
    with pytest.raises(BackendError):
        await backend.seek(STUDY, 10)


async def test_play_track_from_album_queues_whole_album(backend):
    page = await backend.browse("album:ten", 0, 50)
    black = page.items[4]
    album = (await backend.browse("albums", 0, 50)).items
    ten = next(i for i in album if i.title == "Ten")
    await backend.play_item(STUDY, black, context=ten, index=4)
    pb = await backend.playback(STUDY)
    assert pb.source == "library"
    assert pb.track.title == "Black"
    assert pb.queue_length == 11 and pb.queue_position == 4


async def test_add_appends_without_interrupting(backend):
    before = await backend.playback(LIVING)
    mezzanine = LibraryItem(
        "album:mezzanine", "Mezzanine", "album", ref={"mock": "album:mezzanine"}
    )
    await backend.add_item(LIVING, mezzanine)
    after = await backend.playback(LIVING)
    assert after.track.title == before.track.title
    assert after.queue_length == before.queue_length + 10


async def test_radio(backend):
    station = (await backend.browse("radio", 0, 10)).items[0]
    await backend.play_item(LIVING, station)
    pb = await backend.playback(LIVING)
    assert pb.source == "radio"
    assert pb.track.station == "BBC Radio 3"
    assert not pb.capabilities.next
    with pytest.raises(BackendError):
        await backend.add_item(LIVING, station)


async def test_radio_without_metadata_or_art(backend):
    jazz = next(i for i in (await backend.browse("radio", 0, 10)).items if i.title == "Jazz FM")
    assert jazz.art_url == ""
    await backend.play_item(LIVING, jazz)
    pb = await backend.playback(LIVING)
    assert pb.track.title == "Jazz FM" and pb.track.artist == ""


async def test_missing_artwork_album(backend):
    items = (await backend.browse("albums", 0, 50)).items
    chet = next(i for i in items if i.title == "Chet Baker Sings")
    assert chet.art_url == ""
    assert backend.artwork_svg("chet-baker-sings") is None
    assert backend.artwork_svg("kind-of-blue").startswith("<svg")


async def test_browse_tree_and_pagination(backend):
    artists = await backend.browse("artists", 0, 3)
    assert artists.total == 8 and len(artists.items) == 3
    genres = (await backend.browse("genres", 0, 50)).items
    jazz = next(g for g in genres if g.title == "Jazz")
    names = [a.title for a in (await backend.browse(jazz.id, 0, 50)).items]
    assert names == ["Chet Baker", "Miles Davis"]
    favourites = (await backend.browse("favourites", 0, 50)).items
    assert {f.kind for f in favourites} == {"favourite", "radio"}


async def test_repeat_all_wraps(backend, clock):
    await backend.set_play_mode(LIVING, False, "all")
    for _ in range(4):
        await backend.next(LIVING)
    assert (await backend.playback(LIVING)).queue_position == 4
    await backend.next(LIVING)
    assert (await backend.playback(LIVING)).queue_position == 0


async def test_listener_notified_for_group_members(backend):
    seen = []
    backend.add_listener(seen.append)
    await backend.pause(LIVING)
    assert set(seen) == {LIVING, KITCHEN}
