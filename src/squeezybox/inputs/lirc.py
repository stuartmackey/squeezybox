"""Infrared remote input from a raw LIRC receiver (/dev/lirc0), read by the server.

The kernel's own decoders need root to enable, so the raw pulse and space timings are
read instead (any member of the "video" group may) and NEC frames are decoded here.
The original Slim Devices Squeezebox remote uses NEC with address 0x7689 and sends the
whole frame again roughly every 110 ms while a button is held.

Codes are written as Squeezebox Server wrote them: the NEC bytes in order, each byte's
bits most significant first (Up is 0x7689e01f).

The aluminium Apple Remote (A1294) uses NEC with address 0x77e1, but its last byte is the
remote's own ID, not a checksum; instead the command and ID bytes together have odd parity.
While a button is held it sends short NEC repeat frames. The centre and Play/Pause buttons
send a code of their own and then one they share.
"""

from __future__ import annotations

import asyncio
import logging
import os
import struct
from typing import Any

from .evdev import EvdevInput

log = logging.getLogger(__name__)

SAMPLE = struct.Struct("I")
PULSE = 0x01000000
SPACE = 0x00000000
TIMEOUT = 0x03000000
VALUE_MASK = 0x00FFFFFF

# No frame for this long means the button was let go. Repeats come every 0.11 seconds
# while a button is held; an old remote can miss two or three, which must not end a hold.
RELEASE_AFTER = 0.4
REPEAT_DELAY = 0.45  # held this long before repeats count, so a tap never doubles

# Slim Devices remote (Squeezebox Server IR/Slim_Devices_Remote.ir).
SLIM_CODES: dict[int, str] = {
    0x7689E01F: "SLIM_UP",
    0x7689B04F: "SLIM_DOWN",
    0x7689906F: "SLIM_LEFT",
    0x7689D02F: "SLIM_RIGHT",
    0x768910EF: "SLIM_PLAY",
    0x768920DF: "SLIM_PAUSE",
    0x7689609F: "SLIM_ADD",
    0x7689C03F: "SLIM_REW",
    0x7689A05F: "SLIM_FWD",
    0x7689807F: "SLIM_VOLUME_UP",
    0x768900FF: "SLIM_VOLUME_DOWN",
    0x768940BF: "SLIM_POWER",
    0x768958A7: "SLIM_SEARCH",
    0x7689D827: "SLIM_SHUFFLE",
    0x768938C7: "SLIM_REPEAT",
    0x7689B847: "SLIM_SLEEP",
    0x76897887: "SLIM_NOW_PLAYING",
    0x7689F807: "SLIM_SIZE",
    0x768904FB: "SLIM_BRIGHTNESS",
    0x768918E7: "SLIM_FAVOURITES",
    0x7689708F: "SLIM_BROWSE",
    0x768922DD: "SLIM_HOME",
    0x76899867: "KEY_0",
    0x7689F00F: "KEY_1",
    0x768908F7: "KEY_2",
    0x76898877: "KEY_3",
    0x768948B7: "KEY_4",
    0x7689C837: "KEY_5",
    0x768928D7: "KEY_6",
    0x7689A857: "KEY_7",
    0x76896897: "KEY_8",
    0x7689E817: "KEY_9",
}

SLIM_KEYMAP: dict[str, str] = {
    "SLIM_UP": "up",
    "SLIM_DOWN": "down",
    "SLIM_LEFT": "back",
    "SLIM_RIGHT": "into",
    "SLIM_PLAY": "play",  # plays the highlighted item; resumes on Now Playing
    "SLIM_PAUSE": "play_pause",
    "SLIM_ADD": "add",
    "SLIM_REW": "previous",
    "SLIM_FWD": "next",
    "SLIM_VOLUME_UP": "volume_up",
    "SLIM_VOLUME_DOWN": "volume_down",
    "SLIM_POWER": "screen_off",
    "SLIM_SHUFFLE": "shuffle",
    "SLIM_REPEAT": "repeat",
    "SLIM_NOW_PLAYING": "now_playing",
    "SLIM_SIZE": "text_size",
    "SLIM_BRIGHTNESS": "brightness",
    "SLIM_FAVOURITES": "favourites",
    "SLIM_BROWSE": "browse",
    "SLIM_HOME": "home",
}

# Aluminium Apple Remote: the command byte without its first bit, which is the parity. The
# ID byte is ignored, as it changes if the remote is paired again.
APPLE_ADDRESS = 0x77E1
APPLE_COMMANDS: dict[int, str] = {
    0x50: "APPLE_UP",
    0x30: "APPLE_DOWN",
    0x10: "APPLE_LEFT",
    0x60: "APPLE_RIGHT",
    0x40: "APPLE_MENU",
    0x3A: "APPLE_CENTRE",
    0x7A: "APPLE_PLAY_PAUSE",
    # Follows either of the two above. Alone, the first code was missed and the button is
    # not known, so it must not play the highlighted item, which would replace the queue.
    0x20: "APPLE_SHARED",
}
# A full frame this soon after the last is the same press; a later one is a new tap.
APPLE_SAME_PRESS = 0.15

APPLE_KEYMAP: dict[str, str] = {
    "APPLE_UP": "up",
    "APPLE_DOWN": "down",
    "APPLE_LEFT": "back",
    "APPLE_RIGHT": "into",
    "APPLE_MENU": "back",
    "APPLE_CENTRE": "play",
    "APPLE_PLAY_PAUSE": "play_pause",
    "APPLE_SHARED": "play_pause",
}
# On Now Playing, where there is no list to move through, these do something else, and Menu
# switches between the menu and Now Playing (core.py).
APPLE_ARGS: dict[str, str] = {
    "APPLE_UP": "volume",
    "APPLE_DOWN": "volume",
    "APPLE_LEFT": "track",
    "APPLE_RIGHT": "track",
    "APPLE_CENTRE": "toggle",
    "APPLE_MENU": "menu",
}


def button_name(code: int) -> str:
    unknown = f"IR_{code:#010x}"
    if code >> 16 == APPLE_ADDRESS:
        return APPLE_COMMANDS.get((code >> 8) & 0x7F, unknown)
    return SLIM_CODES.get(code, unknown)


def _reverse_byte(byte: int) -> int:
    return int(f"{byte:08b}"[::-1], 2)


def decode_nec(durations: list[int]) -> int | str | None:
    """Decode one NEC frame from signed durations (pulses positive, spaces negative).

    Returns the code, "repeat" for an NEC repeat frame, or None if it is not NEC.
    """
    if len(durations) < 3 or not 7000 < durations[0] < 11000:
        return None
    if 1700 < -durations[1] < 2800:
        return "repeat"
    if not 3500 < -durations[1] < 5500 or len(durations) < 66:
        return None
    raw = 0
    for bit in range(32):
        pulse, space = durations[2 + 2 * bit], -durations[3 + 2 * bit]
        if not 300 < pulse < 900 or not 300 < space < 2000:
            return None
        raw |= (1 if space > 1100 else 0) << bit
    data = [(raw >> (8 * i)) & 0xFF for i in range(4)]
    a, b, c, d = (_reverse_byte(x) for x in data)
    if (a << 8) | b == APPLE_ADDRESS:
        if ((c << 8) | d).bit_count() % 2 == 0:
            return None  # wrong parity: a corrupted frame
    elif c ^ d != 0xFF:
        return None  # command byte and its complement disagree: a corrupted frame
    return (a << 24) | (b << 16) | (c << 8) | d


class LircInput(EvdevInput):
    """Reads an infrared receiver in raw (mode2) form and decodes NEC remotes."""

    def __init__(self, device: str, *args: Any, **kwargs: Any) -> None:
        keymap = {**SLIM_KEYMAP, **APPLE_KEYMAP, **(kwargs.pop("keymap", None) or {})}
        super().__init__(device, *args, keymap=keymap, **kwargs)
        self._buffer: list[int] = []
        self._held_code: int | None = None
        self._held_name = ""
        self._held_since = 0.0
        self._last_frame = 0.0

    def _args(self, name: str, action: str) -> dict[str, Any]:
        arg = APPLE_ARGS.get(name)  # the Squeezebox remote has buttons for all of these
        return {arg: True} if arg and action == APPLE_KEYMAP[name] else {}

    def _forget_held(self) -> None:
        super()._forget_held()
        self._held_code = None
        self._buffer.clear()

    async def _run(self) -> None:
        while True:
            if self._fd is None:
                self._open()
            await asyncio.sleep(0.05 if self._fd is not None else 5.0)
            self.poll_release()
            self.poll_holds()

    def _open(self) -> None:
        try:
            fd = os.open(self.device, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            self.status = f"{self.device}: {exc.strerror}"
            return
        self._fd = fd
        asyncio.get_running_loop().add_reader(fd, self._readable)
        self.status = f"{self.device}: listening"
        log.info("Reading infrared remote input from %s", self.device)

    def _readable(self) -> None:
        assert self._fd is not None
        try:
            data = os.read(self._fd, SAMPLE.size * 256)
        except BlockingIOError:
            return
        except OSError as exc:
            log.warning("Lost infrared device %s: %s", self.device, exc)
            self.status = f"{self.device}: disconnected, retrying"
            self._close()
            return
        for (sample,) in SAMPLE.iter_unpack(data[: len(data) - len(data) % SAMPLE.size]):
            kind, value = sample & ~VALUE_MASK, sample & VALUE_MASK
            if kind == PULSE:
                self.feed(value)
            elif kind == SPACE:
                self.feed(-value)
            elif kind == TIMEOUT:
                self.feed(-20000)

    def feed(self, duration: int) -> None:
        """Add one pulse (positive) or space (negative), in microseconds."""
        buffer = self._buffer
        if not buffer and not 7000 < duration < 11000:
            return  # wait for a leader pulse
        buffer.append(duration)
        repeat_frame = len(buffer) == 3 and 1700 < -buffer[1] < 2800
        finished = len(buffer) >= 67 or duration < -12000
        not_nec = len(buffer) == 2 and not 1700 < -duration < 5500
        if repeat_frame or finished or not_nec:
            self._frame(decode_nec(buffer))
            buffer.clear()

    def _frame(self, code: int | str | None) -> None:
        if code is None:
            return
        now = self.clock()
        window = RELEASE_AFTER
        if code == "repeat":
            code = self._held_code
            if code is None:
                return
        elif isinstance(code, int) and code >> 16 == APPLE_ADDRESS:
            if (
                button_name(code) == "APPLE_SHARED"
                and self._held_name in ("APPLE_CENTRE", "APPLE_PLAY_PAUSE")
                and self._held_code is not None
                and now - self._last_frame < RELEASE_AFTER
            ):
                self._last_frame = now  # the second half of the same press
                return
            window = APPLE_SAME_PRESS
        assert isinstance(code, int)
        if code == self._held_code and now - self._last_frame < window:
            self._last_frame = now
            if now - self._held_since >= REPEAT_DELAY:
                self.handle_named(self._held_name, 2, f"ir:{code:#010x}")
            return
        self._release()
        self._held_code, self._held_since, self._last_frame = code, now, now
        self._held_name = button_name(code)
        self.handle_named(self._held_name, 1, f"ir:{code:#010x}")

    def _release(self) -> None:
        if self._held_code is not None:
            self.handle_named(self._held_name, 0, f"ir:{self._held_code:#010x}")
            self._held_code = None

    def poll_release(self) -> None:
        if self._held_code is not None and self.clock() - self._last_frame >= RELEASE_AFTER:
            self._release()
