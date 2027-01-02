"""The single vocabulary of actions shared by every input method.

Keyboard, browser controls, the infrared remote and the rotary encoder all translate
their events into these actions, which the controller dispatches.
"""

from __future__ import annotations

from enum import StrEnum


class Action(StrEnum):
    PLAY_PAUSE = "play_pause"
    RESUME = "resume"  # dedicated Play button: start or continue, never pause
    PAUSE = "pause"  # dedicated Pause or Stop button: never start
    # Play the selected item (replace queue). Arg: toggle (bool): play or pause on Now Playing.
    PLAY = "play"
    ADD = "add"  # add the selected item to the queue
    INTO = "into"  # arg: track (bool): next or previous track on Now Playing, see core.py
    BACK = "back"  # args: track (bool), as above; menu (bool): from a menu to Now Playing
    UP = "up"  # arg: volume (bool), from a remote without volume buttons: see core.py
    DOWN = "down"
    VOLUME_UP = "volume_up"
    VOLUME_DOWN = "volume_down"
    MUTE = "mute"
    NEXT = "next"
    PREVIOUS = "previous"
    HOME = "home"
    BROWSE = "browse"
    FAVOURITES = "favourites"
    QUEUE = "queue"
    ROOMS = "rooms"
    DISPLAY_MODE = "display_mode"  # switch between dot-matrix and the text typeface
    TEXT_SIZE = "text_size"  # step through the text sizes
    BRIGHTNESS = "brightness"  # step through brightness levels
    STANDBY = "standby"  # the clock
    SCREEN_OFF = "screen_off"  # Power, or a long press of the knob; any button wakes it
    NOW_PLAYING = "now_playing"
    PRESET_RECALL = "preset_recall"  # arg: slot 1-10
    PRESET_SAVE = "preset_save"  # arg: slot 1-10
    PRESET_HOLDING = "preset_holding"  # arg: slot; a number key is being held to save
    SHUFFLE = "shuffle"
    REPEAT = "repeat"
    # Used by the development page and settings rather than remote buttons.
    SELECT_ROOM = "select_room"  # arg: room_id
    SET_ARTWORK = "set_artwork"  # arg: value (a key of config.ARTWORK)
    SET_TEXT_SIZE = "set_text_size"  # arg: value (a key of config.TEXT_SIZES)
    SET_TYPEFACE = "set_typeface"  # arg: value (a key of config.TYPEFACES)
    SET_BRIGHTNESS = "set_brightness"  # arg: value 0.05-1.0
    SET_THEME = "set_theme"  # arg: theme (a key of config.THEMES)
    SET_TV_MODE = "set_tv_mode"  # arg: on (bool)
    SEEK = "seek"  # arg: seconds
    # Physical display simulation (simulation.py): any of its settings, as args.
    SET_SIMULATION = "set_simulation"


# Keys that only wake the display from standby or screen off, without acting.
WAKE_ONLY = frozenset({Action.UP, Action.DOWN, Action.INTO, Action.BACK, Action.PLAY})

# Actions that may repeat while a key is held.
REPEATABLE = frozenset({Action.VOLUME_UP, Action.VOLUME_DOWN, Action.UP, Action.DOWN})


def preset_slot_for_key(key: str) -> int | None:
    """Number keys 1-9 are presets 1-9; 0 is preset 10."""
    if len(key) == 1 and key.isdigit():
        return 10 if key == "0" else int(key)
    return None
