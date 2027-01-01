from __future__ import annotations

import asyncio
from pathlib import Path

from squeezybox.inputs.lirc import LircInput, decode_nec

RECORDING = [int(v) for v in (Path(__file__).parent / "data/squeezebox-ir.txt").read_text().split()]
FRAME = 68  # leader, 32 bits, stop pulse and the gap before the next frame


def frames(start: int, count: int) -> list[list[int]]:
    return [RECORDING[start + i * FRAME : start + (i + 1) * FRAME] for i in range(count)]


UP = frames(0, 2)  # recorded from a real Squeezebox remote
DOWN = frames(FRAME * 2, 1)
PLAY = frames(FRAME * 3, 1)
VOLUME_UP = frames(FRAME * 4, 6)


class Recorder:
    def __init__(self):
        self.actions = []
        self.keys = []

    async def dispatch(self, action, args):
        self.actions.append((str(action), args))

    def record(self, key, code, action):
        self.keys.append((key, code, action))


async def settle():
    await asyncio.sleep(0)
    await asyncio.sleep(0)


def make(clock):
    rec = Recorder()
    return rec, LircInput("/dev/lirc-test", rec.dispatch, rec.record, clock=clock)


def press(remote, clock, frame_list, gap=0.108):
    for frame in frame_list:
        for duration in frame:
            remote.feed(duration)
        clock.advance(gap)
        remote.poll_release()
    clock.advance(0.3)
    remote.poll_release()


def test_decodes_real_squeezebox_codes():
    assert decode_nec(UP[0]) == 0x7689E01F
    assert decode_nec(DOWN[0]) == 0x7689B04F
    assert decode_nec(PLAY[0]) == 0x768910EF
    assert decode_nec(VOLUME_UP[0]) == 0x7689807F


def test_rejects_noise_and_corruption():
    assert decode_nec([300, -700, 250, -3000]) is None
    corrupt = list(UP[0])
    corrupt[3 + 2 * 20] = -1690 if -corrupt[3 + 2 * 20] < 1100 else -560  # flip a command bit
    assert decode_nec(corrupt) is None
    assert decode_nec([9000, -2250, 560]) == "repeat"


async def test_tap_is_one_action_even_with_resent_frames(clock):
    rec, remote = make(clock)
    press(remote, clock, UP)  # a short tap still sends two frames
    press(remote, clock, PLAY)
    await settle()
    assert [a for a, _ in rec.actions] == ["up", "play"]
    assert rec.keys[0] == ("SLIM_UP", "ir:0x7689e01f", "up")


async def test_held_volume_repeats_after_delay(clock):
    rec, remote = make(clock)
    press(remote, clock, VOLUME_UP)  # about 0.65 s held
    await settle()
    actions = [a for a, _ in rec.actions]
    assert actions[0] == "volume_up" and 2 <= len(actions) <= 3


async def test_noise_between_frames_is_ignored(clock):
    rec, remote = make(clock)
    for duration in (300, -700, 250, -3000, 120, -17000):
        remote.feed(duration)
    press(remote, clock, DOWN)
    await settle()
    assert [a for a, _ in rec.actions] == ["down"]


async def test_unknown_code_is_recorded_for_mapping(clock):
    rec, remote = make(clock)
    remote._frame(0x12345678)
    await settle()
    assert rec.actions == [] and rec.keys == [("IR_0x12345678", "ir:0x12345678", None)]


async def test_held_number_saves_preset(clock):
    rec, remote = make(clock)
    remote._frame(0x7689F00F)  # 1
    for _ in range(20):
        clock.advance(0.11)
        remote._frame(0x7689F00F)
        remote.poll_holds()
    clock.advance(0.5)
    remote.poll_release()
    await settle()
    assert rec.actions == [("preset_holding", {"slot": 1}), ("preset_save", {"slot": 1})]


async def test_hold_survives_missed_repeats(clock):
    """An old remote can miss a few repeat frames; that must not end the hold."""
    rec, remote = make(clock)
    remote._frame(0x7689F00F)  # 1
    for step in range(20):
        clock.advance(0.33 if step in (5, 12) else 0.11)  # two missed repeats, twice
        remote.poll_release()
        remote._frame(0x7689F00F)
        remote.poll_holds()
    clock.advance(0.5)
    remote.poll_release()
    await settle()
    assert ("preset_recall", {"slot": 1}) not in rec.actions
    assert rec.actions[-1] == ("preset_save", {"slot": 1})


async def test_arrows_never_set_the_volume(clock):
    rec, remote = make(clock)
    remote.handle_named("SLIM_UP", 1, "ir:0x7689e01f")
    await settle()
    assert rec.actions == [("up", {})]
