from __future__ import annotations

import json

import pytest

from squeezybox.config import load_config
from squeezybox.inputs.keyboard import build_keymap
from squeezybox.store import Store


def test_defaults_are_safe(tmp_path):
    config = load_config(tmp_path / "missing.toml")
    assert config.sonos.mode == "mock"
    assert config.server.port == 8080
    assert config.server.bind_host == "127.0.0.1"
    assert config.volume.maximum == 60


def test_lan_switch_binds_all_interfaces(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text("[server]\nlan = true\n")
    assert load_config(path).server.bind_host == "0.0.0.0"


def test_loads_values_and_merges_keys(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text(
        '[sonos]\nmode = "real"\npreferred_room = "Kitchen"\n'
        "[volume]\nstep = 3\nmaximum = 0\n"
        '[input.keys]\nx = "mute"\n'
        "[display]\nbogus = 1\n"
    )
    config = load_config(path)
    assert config.sonos.mode == "real"
    assert config.sonos.preferred_room == "Kitchen"
    assert config.volume.step == 3
    assert config.volume.maximum == 0
    assert config.input.keys["x"] == "mute"
    assert config.input.keys[" "] == "play_pause"  # defaults kept


@pytest.mark.parametrize(
    "toml",
    [
        '[sonos]\nmode = "cloud"\n',
        '[display]\nresolution = "800x600"\n',
        "[volume]\nmaximum = 150\n",
        "[display]\nbrightness = 0\n",
    ],
)
def test_invalid_config_rejected(tmp_path, toml):
    path = tmp_path / "c.toml"
    path.write_text(toml)
    with pytest.raises(ValueError):
        load_config(path)


def test_keymap_rejects_unknown_actions_and_number_keys():
    keymap = build_keymap({"x": "explode", "5": "mute", "M": "mute", "ArrowUp": "up"})
    assert keymap == {"m": "mute", "ArrowUp": "up"}


def test_store_round_trip(tmp_path):
    path = tmp_path / "state.json"
    store = Store(path)
    store.update(room="RINCON_1", display_mode="classic")
    store.set_preset(3, {"item": {"id": "album:x", "title": "X", "kind": "album"}})
    again = Store(path)
    assert again.state.room == "RINCON_1"
    assert again.state.display_mode == "classic"
    assert again.get_preset(3)["item"]["title"] == "X"


def test_store_ignores_corrupt_file_and_bad_presets(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not json")
    assert Store(path).state.room == ""
    path.write_text(json.dumps({"presets": {"11": {}, "x": {}, "2": {"item": {}}}, "junk": 1}))
    assert list(Store(path).state.presets) == ["2"]


def test_unknown_theme_rejected():
    from squeezybox.config import Config

    config = Config()
    config.display.theme = "pink"
    with pytest.raises(ValueError, match="display.theme"):
        config.validate()
