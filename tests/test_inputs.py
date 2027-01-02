from __future__ import annotations

from squeezybox.inputs.actions import Action, preset_slot_for_key
from squeezybox.inputs.presses import EncoderButton, HoldDetector, RotaryDecoder


def test_preset_keys():
    assert preset_slot_for_key("1") == 1
    assert preset_slot_for_key("0") == 10
    assert preset_slot_for_key("a") is None


def test_hold_detector_short_press():
    hold = HoldDetector(hold_seconds=2.0)
    hold.press(0.0)
    assert hold.poll(1.0) is None
    assert hold.release(1.5) == "press"


def test_hold_detector_hold_fires_once():
    hold = HoldDetector(hold_seconds=2.0)
    hold.press(0.0)
    assert hold.poll(2.1) == "hold"
    assert hold.poll(3.0) is None
    assert hold.release(4.0) is None


def test_hold_detector_release_after_threshold_without_poll():
    hold = HoldDetector(hold_seconds=2.0)
    hold.press(0.0)
    assert hold.release(2.5) == "hold"


def test_encoder_single_press_waits_for_double_window():
    button = EncoderButton(double_seconds=0.3)
    button.press(0.0)
    button.release(0.1)
    button.poll(0.2)
    assert button.take() == []
    button.poll(0.45)
    assert button.take() == [Action.PLAY_PAUSE]


def test_encoder_double_press():
    button = EncoderButton(double_seconds=0.3)
    button.press(0.0)
    button.release(0.1)
    button.press(0.2)
    button.release(0.3)
    button.poll(1.0)
    assert button.take() == [Action.NEXT]


def test_encoder_long_press():
    button = EncoderButton(long_seconds=1.0)
    button.press(0.0)
    button.poll(1.1)
    assert button.take() == [Action.SCREEN_OFF]
    button.release(1.5)
    button.poll(2.0)
    assert button.take() == []


def test_rotary_decoder():
    decoder = RotaryDecoder(detents_per_step=2)
    assert decoder.rotate(1) == []
    assert decoder.rotate(1) == [Action.VOLUME_UP]
    assert decoder.rotate(-4) == [Action.VOLUME_DOWN, Action.VOLUME_DOWN]
