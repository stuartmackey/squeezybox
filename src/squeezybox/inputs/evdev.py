"""Remote control input from Linux input devices (evdev), read by the server.

HDMI-CEC TV remotes (kernel ``rc-cec``) and infrared receivers (``gpio-ir``) both appear
as input devices. Reading them here, rather than through the desktop and browser, means
buttons work whatever has focus, and every remote shares the controller's actions.

No third-party packages: events are read with ``os.read`` and decoded with ``struct``.
The device is grabbed for exclusive use so the desktop does not also act on presses.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import logging
import os
import struct
import time
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any

from .actions import REPEATABLE, Action

log = logging.getLogger(__name__)

EVENT = struct.Struct("llHHi")  # struct input_event, in this machine's own sizes
EV_KEY = 1
EVIOCGRAB = 0x40044590
RETRY_SECONDS = 5.0
# A number key held this long shows that holding on will save a preset.
PRESET_HINT_SECONDS = 0.6
HOME_HOLD_SECONDS = 1.0  # holding Back (Left) goes to the home menu, as on the original
# Holding OK adds the selection to the queue, so a remote needs no Add button; a tap
# plays it. The tap acts on release, as only then is it known not to be a hold.
ADD_HOLD_SECONDS = 1.0
OK_KEYS = {"KEY_OK", "KEY_SELECT", "KEY_ENTER", "APPLE_CENTRE"}

# Linux key codes (input-event-codes.h) for buttons found on TV and media remotes.
KEY_NAMES: dict[int, str] = {
    2: "KEY_1", 3: "KEY_2", 4: "KEY_3", 5: "KEY_4", 6: "KEY_5", 7: "KEY_6", 8: "KEY_7",
    9: "KEY_8", 10: "KEY_9", 11: "KEY_0", 14: "KEY_BACKSPACE", 28: "KEY_ENTER", 57: "KEY_SPACE",
    102: "KEY_HOME", 103: "KEY_UP", 105: "KEY_LEFT", 106: "KEY_RIGHT", 108: "KEY_DOWN",
    113: "KEY_MUTE", 114: "KEY_VOLUMEDOWN", 115: "KEY_VOLUMEUP", 116: "KEY_POWER",
    119: "KEY_PAUSE", 128: "KEY_STOP", 139: "KEY_MENU", 158: "KEY_BACK", 159: "KEY_FORWARD",
    163: "KEY_NEXTSONG", 164: "KEY_PLAYPAUSE", 165: "KEY_PREVIOUSSONG", 166: "KEY_STOPCD",
    168: "KEY_REWIND", 174: "KEY_EXIT", 200: "KEY_PLAYCD", 201: "KEY_PAUSECD",
    207: "KEY_PLAY", 208: "KEY_FASTFORWARD",
    352: "KEY_OK", 353: "KEY_SELECT", 358: "KEY_INFO", 365: "KEY_EPG", 398: "KEY_RED",
    399: "KEY_GREEN", 400: "KEY_YELLOW", 401: "KEY_BLUE", 402: "KEY_CHANNELUP",
    403: "KEY_CHANNELDOWN", 405: "KEY_LAST", 438: "KEY_CONTEXT_MENU",
    512: "KEY_NUMERIC_0", 513: "KEY_NUMERIC_1", 514: "KEY_NUMERIC_2", 515: "KEY_NUMERIC_3",
    516: "KEY_NUMERIC_4", 517: "KEY_NUMERIC_5", 518: "KEY_NUMERIC_6", 519: "KEY_NUMERIC_7",
    520: "KEY_NUMERIC_8", 521: "KEY_NUMERIC_9", 618: "KEY_ROOT_MENU",
}  # fmt: skip

DEFAULT_KEYMAP: dict[str, str] = {
    "KEY_UP": "up",
    "KEY_DOWN": "down",
    "KEY_LEFT": "back",
    "KEY_RIGHT": "into",
    "KEY_OK": "play",
    "KEY_SELECT": "play",
    "KEY_ENTER": "play",
    "KEY_BACK": "back",
    "KEY_EXIT": "back",
    "KEY_PLAY": "resume",
    "KEY_PLAYCD": "resume",
    "KEY_PAUSE": "pause",
    # Some TVs (this Toshiba included) send CEC "pause" for the Play button too, so it toggles.
    "KEY_PAUSECD": "play_pause",
    "KEY_STOP": "pause",
    "KEY_STOPCD": "pause",
    "KEY_PLAYPAUSE": "play_pause",
    "KEY_NEXTSONG": "next",
    "KEY_FASTFORWARD": "next",
    "KEY_FORWARD": "next",
    "KEY_PREVIOUSSONG": "previous",
    "KEY_REWIND": "previous",
    "KEY_VOLUMEUP": "volume_up",
    "KEY_VOLUMEDOWN": "volume_down",
    "KEY_MUTE": "mute",
    "KEY_HOME": "home",
    "KEY_ROOT_MENU": "home",
    "KEY_MENU": "home",
    "KEY_INFO": "now_playing",
    "KEY_RED": "favourites",
    "KEY_GREEN": "browse",
    "KEY_YELLOW": "queue",
    "KEY_BLUE": "display_mode",
    "KEY_POWER": "screen_off",
}

PRESET_KEYS: dict[str, int] = {f"KEY_{n}": (10 if n == 0 else n) for n in range(10)} | {
    f"KEY_NUMERIC_{n}": (10 if n == 0 else n) for n in range(10)
}

Dispatch = Callable[[str, dict[str, Any]], Coroutine[Any, Any, Any]]
Record = Callable[[str, str, str | None], None]


def find_device(name_or_path: str) -> Path | None:
    """Resolve a device by path (/dev/input/event0) or by its kernel name (vc4-hdmi-0)."""
    if name_or_path.startswith("/"):
        path = Path(name_or_path)
        return path if path.exists() else None
    for event in sorted(Path("/sys/class/input").glob("event*")):
        try:
            if (event / "device" / "name").read_text().strip() == name_or_path:
                return Path("/dev/input") / event.name
        except OSError:
            continue
    return None


class EvdevInput:
    # A TV keeps its remote's volume buttons for itself, so on Now Playing, where they have
    # nothing to move through, Up and Down change the volume instead (see core.py).
    arrows_set_volume = True

    def __init__(
        self,
        device: str,
        dispatch: Dispatch,
        record: Record,
        keymap: dict[str, str] | None = None,
        hold_seconds: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.device = device
        self.dispatch = dispatch
        self.record = record
        self.keymap = {**DEFAULT_KEYMAP, **(keymap or {})}
        self.hold_seconds = hold_seconds
        self.clock = clock
        self.status = "not started"
        self._fd: int | None = None
        self._task: asyncio.Task[None] | None = None
        self._held: dict[int, float] = {}  # preset slot -> press time
        self._fired: set[int] = set()
        self._hinted: set[int] = set()
        self._back_since: float | None = None
        self._ok_since: float | None = None
        self._ok_fired = False
        self._pending: set[asyncio.Task[Any]] = set()

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name=f"evdev-{self.device}")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        self._close()

    def _close(self) -> None:
        if self._fd is not None:
            with contextlib.suppress(OSError):
                asyncio.get_running_loop().remove_reader(self._fd)
            with contextlib.suppress(OSError):
                os.close(self._fd)
            self._fd = None
        self._forget_held()

    def _forget_held(self) -> None:
        """A lost device sends no releases, so nothing must be left counting as held."""
        self._held.clear()
        self._back_since = self._ok_since = None

    async def _run(self) -> None:
        while True:
            if self._fd is None:
                self._open()
            await asyncio.sleep(0.1 if self._fd is not None else RETRY_SECONDS)
            self.poll_holds()

    def _open(self) -> None:
        path = find_device(self.device)
        if path is None:
            self.status = f"{self.device}: device not found"
            return
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            self.status = f"{path}: {exc.strerror}"
            log.warning("Cannot open %s: %s", path, exc)
            return
        try:
            fcntl.ioctl(fd, EVIOCGRAB, 1)
        except OSError as exc:
            log.info("Could not grab %s exclusively: %s", path, exc)
        self._fd = fd
        asyncio.get_running_loop().add_reader(fd, self._readable)
        self.status = f"{path}: listening"
        log.info("Reading remote control input from %s (%s)", path, self.device)

    def _readable(self) -> None:
        assert self._fd is not None
        try:
            data = os.read(self._fd, EVENT.size * 64)
        except BlockingIOError:
            return
        except OSError as exc:
            log.warning("Lost input device %s: %s", self.device, exc)
            self.status = f"{self.device}: disconnected, retrying"
            self._close()
            return
        for offset in range(0, len(data) - EVENT.size + 1, EVENT.size):
            _sec, _usec, kind, code, value = EVENT.unpack_from(data, offset)
            if kind == EV_KEY:
                self.handle_key(code, value)

    def _fire(self, action: str, args: dict[str, Any] | None = None) -> None:
        task = asyncio.get_running_loop().create_task(self.dispatch(action, args or {}))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    def _args(self, name: str, action: str) -> dict[str, Any]:
        """What a button does differently by screen, for remotes with few buttons."""
        arrow = action in (Action.UP, Action.DOWN)
        return {"volume": True} if arrow and self.arrows_set_volume else {}

    def handle_key(self, code: int, value: int) -> None:
        """value: 1 press, 0 release, 2 auto-repeat."""
        self.handle_named(KEY_NAMES.get(code, f"KEY_{code}"), value, f"evdev:{code}")

    def handle_named(self, name: str, value: int, code: str) -> None:
        slot = PRESET_KEYS.get(name)
        if slot is not None:
            if value == 1:
                self.record(name, code, "preset")
                self._held[slot] = self.clock()
                self._fired.discard(slot)
                self._hinted.discard(slot)
            elif value == 0 and slot in self._held:
                del self._held[slot]
                if slot not in self._fired:
                    self._fire(Action.PRESET_RECALL, {"slot": slot})
            return
        action = self.keymap.get(name)
        if name in OK_KEYS and action == Action.PLAY:
            if value == 1:
                self.record(name, code, action)
                self._ok_since, self._ok_fired = self.clock(), False
            elif value == 0 and self._ok_since is not None:
                if not self._ok_fired:
                    self._fire(Action.PLAY, self._args(name, action))
                self._ok_since = None
            return
        if value == 1:
            self.record(name, code, action)
            args = self._args(name, action) if action else {}
            if action:
                self._fire(action, args)
            if action == Action.BACK and "track" not in args:
                self._back_since = self.clock()
        elif value == 2 and action and Action(action) in REPEATABLE:
            self._fire(action, self._args(name, action))
        elif value == 0 and action == Action.BACK:
            self._back_since = None

    def poll_holds(self) -> None:
        now = self.clock()
        if self._back_since is not None and now - self._back_since >= HOME_HOLD_SECONDS:
            self._back_since = None
            self._fire(Action.HOME)
        if (
            self._ok_since is not None
            and not self._ok_fired
            and now - self._ok_since >= ADD_HOLD_SECONDS
        ):
            self._ok_fired = True
            self._fire(Action.ADD)
        for slot, pressed in list(self._held.items()):
            if slot not in self._hinted and now - pressed >= PRESET_HINT_SECONDS:
                self._hinted.add(slot)
                self._fire(Action.PRESET_HOLDING, {"slot": slot})
            if slot not in self._fired and now - pressed >= self.hold_seconds:
                self._fired.add(slot)
                self._fire(Action.PRESET_SAVE, {"slot": slot})
