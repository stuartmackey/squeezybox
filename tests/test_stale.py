"""The display must not be left showing values that are no longer true."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import httpx

from squeezybox.api.lookup import ArtworkLookup
from squeezybox.inputs.evdev import EvdevInput


async def test_a_slow_earlier_read_cannot_overwrite_a_later_one(controller, backend):
    read = backend.playback
    release = asyncio.Event()
    volume = iter((10, 20))

    async def playback(room_id):
        value = next(volume)
        if value == 10:
            await release.wait()
        return replace(await read(room_id), volume=value)

    backend.playback = playback
    earlier = asyncio.create_task(controller.refresh_playback())
    await asyncio.sleep(0)
    later = asyncio.create_task(controller.refresh_playback())
    await asyncio.sleep(0.01)
    release.set()
    await asyncio.gather(earlier, later)
    assert controller.playback.volume == 20


async def test_small_drifts_in_position_add_up(controller, backend):
    start = await backend.playback(controller.room_id)
    samples = iter(
        replace(start, state="playing", elapsed=10.0, sampled_at=100.0 + seconds)
        for seconds in (0.0, 1.5, 3.0)
    )

    async def playback(room_id):
        return next(samples)

    backend.playback = playback
    for _ in range(2):
        await controller.refresh_playback()
    controller._changed.clear()
    await controller.refresh_playback()
    # Stuck at 10 seconds for 3 seconds: more than the display may be out by, though
    # each read is only 1.5 seconds out from the one before.
    assert controller._changed.is_set()


async def test_settings_menu_follows_the_remote_display_button(controller):
    await controller.dispatch("home")
    await controller.navigator.go_to(["menu:settings"])

    def typeface():
        items = controller.snapshot()["menu"]["items"]
        return next(i["subtitle"] for i in items if i["id"] == "setting:typeface")

    assert typeface() == "Nunito"
    await controller.dispatch("display_mode")
    assert typeface() == "Dot-matrix"


async def test_queue_menu_follows_the_queue(controller, backend):
    await controller.dispatch("queue")
    before = controller.navigator.current.total
    album = (await backend.browse("albums", 0, 1)).items[0]
    await backend.add_item(controller.room_id, album)  # as from the Sonos app
    await controller._sync_once()
    assert controller.navigator.current.total > before


async def test_searches_again_when_no_speaker_answers(controller, backend, clock):
    searched = []

    async def rediscover():
        searched.append(True)
        return await backend.rooms()

    backend.rediscover = rediscover
    for room in await backend.rooms():
        backend.set_online(room.id, False)
    await controller.refresh_rooms()
    clock.advance(60)
    await controller._sync_once()
    assert searched


async def test_a_busy_lookup_service_is_not_remembered_as_a_miss(tmp_path):
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    lookup = ArtworkLookup(tmp_path, client)
    assert await lookup.find("Miles Davis", "Kind of Blue") is None
    assert not (tmp_path / "index.json").exists()
    await lookup.close()


async def test_a_lost_remote_holds_no_buttons():
    async def dispatch(action, args):
        raise AssertionError(f"{action} after the remote was lost")

    remote = EvdevInput("none", dispatch, lambda *a: None, clock=lambda: 0.0)
    remote._held[1] = -10.0
    remote._back_since = remote._ok_since = -10.0
    remote._close()
    remote.poll_holds()
    await asyncio.sleep(0)
    assert not remote._pending
