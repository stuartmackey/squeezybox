from __future__ import annotations

import asyncio

from squeezybox.inputs.evdev import EVENT, EvdevInput


class Recorder:
    def __init__(self):
        self.actions = []
        self.keys = []

    async def dispatch(self, action, args):
        self.actions.append((str(action), args))

    def record(self, key, code, action):
        self.keys.append((key, action))


async def settle():
    await asyncio.sleep(0)
    await asyncio.sleep(0)


async def test_buttons_map_to_actions(clock):
    rec = Recorder()
    remote = EvdevInput("test", rec.dispatch, rec.record, clock=clock)
    for code in (103, 352, 158):  # up, OK, back
        remote.handle_key(code, 1)
        remote.handle_key(code, 0)
    await settle()
    assert [a for a, _ in rec.actions] == ["up", "play", "back"]
    assert rec.keys[0] == ("KEY_UP", "up")


async def test_repeat_only_for_repeatable_actions(clock):
    rec = Recorder()
    remote = EvdevInput("test", rec.dispatch, rec.record, clock=clock)
    remote.handle_key(115, 1)  # volume up
    remote.handle_key(115, 2)
    remote.handle_key(352, 1)  # OK
    remote.handle_key(352, 2)
    remote.handle_key(352, 0)  # OK acts on release
    await settle()
    assert [a for a, _ in rec.actions] == ["volume_up", "volume_up", "play"]


async def test_unmapped_key_is_recorded_not_dispatched(clock):
    rec = Recorder()
    remote = EvdevInput("test", rec.dispatch, rec.record, clock=clock)
    remote.handle_key(999, 1)
    await settle()
    assert rec.actions == [] and rec.keys == [("KEY_999", None)]


async def test_number_keys_tap_and_hold(clock):
    rec = Recorder()
    remote = EvdevInput("test", rec.dispatch, rec.record, hold_seconds=2.0, clock=clock)
    remote.handle_key(514, 1)  # KEY_NUMERIC_2
    clock.advance(0.3)
    remote.handle_key(514, 0)
    remote.handle_key(512, 1)  # KEY_NUMERIC_0 = preset 10
    clock.advance(2.1)
    remote.poll_holds()
    remote.handle_key(512, 0)
    await settle()
    assert rec.actions == [
        ("preset_recall", {"slot": 2}),
        ("preset_holding", {"slot": 10}),
        ("preset_save", {"slot": 10}),
    ]


async def test_custom_keymap_overrides(clock):
    rec = Recorder()
    remote = EvdevInput("test", rec.dispatch, rec.record, keymap={"KEY_RED": "rooms"}, clock=clock)
    remote.handle_key(398, 1)
    await settle()
    assert rec.actions == [("rooms", {})]


def test_event_size_matches_64_bit_linux():
    assert EVENT.size == 24


async def test_cec_play_pause_stop_buttons(clock):
    rec = Recorder()
    remote = EvdevInput("test", rec.dispatch, rec.record, clock=clock)
    for code in (200, 201, 166):  # KEY_PLAYCD, KEY_PAUSECD, KEY_STOPCD
        remote.handle_key(code, 1)
    await settle()
    assert [a for a, _ in rec.actions] == ["resume", "play_pause", "pause"]


async def test_holding_back_goes_home(clock):
    rec = Recorder()
    remote = EvdevInput("test", rec.dispatch, rec.record, clock=clock)
    remote.handle_key(158, 1)  # back, held
    clock.advance(1.1)
    remote.poll_holds()
    remote.handle_key(158, 0)
    remote.handle_key(158, 1)  # back, tapped
    clock.advance(0.2)
    remote.handle_key(158, 0)
    remote.poll_holds()
    await settle()
    assert [a for a, _ in rec.actions] == ["back", "home", "back"]


async def test_ok_tap_plays_and_hold_adds(clock):
    rec = Recorder()
    remote = EvdevInput("test", rec.dispatch, rec.record, clock=clock)
    remote.handle_key(352, 1)  # KEY_OK, tapped: plays on release
    clock.advance(0.2)
    remote.poll_holds()
    await settle()
    assert rec.actions == []
    remote.handle_key(352, 0)
    remote.handle_key(352, 1)  # held: adds after a second, and nothing on release
    clock.advance(0.5)
    remote.handle_key(352, 2)  # auto-repeat while held is ignored
    clock.advance(0.6)
    remote.poll_holds()
    remote.poll_holds()
    remote.handle_key(352, 0)
    await settle()
    assert [a for a, _ in rec.actions] == ["play", "add"]


async def test_tv_remote_arrows_may_set_the_volume(clock):
    rec = Recorder()
    remote = EvdevInput("test", rec.dispatch, rec.record, clock=clock)
    remote.handle_key(103, 1)  # up
    remote.handle_key(103, 2)
    remote.handle_key(106, 1)  # right
    await settle()
    assert rec.actions == [("up", {"volume": True}), ("up", {"volume": True}), ("into", {})]
