"""The screen's power: switching the video output off, and following a television.

The controller decides whether the screen should be on (``Controller.screen_on``). Two
helpers, both optional and set in ``[screen]`` in config.toml, connect that to hardware:

* ``ScreenOutput`` switches the video output with ``wlopm``, so nothing at all is drawn
  while it is off. It belongs on the machine with the screen.
* ``TvPower`` asks a television over HDMI-CEC (``cec-ctl``) whether it is on, as one in
  standby still looks connected. Asking does not wake it.

With neither, the display page simply goes black.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from .config import ScreenConfig

log = logging.getLogger(__name__)

Run = Callable[..., Awaitable[str | None]]

COMMAND_SECONDS = 6.0  # a command that takes longer than this is stopped
WATCH_SECONDS = 0.2  # how soon a change is acted on
RETRY_SECONDS = 5.0
# While off, the output is switched off again this often, in case something (such as the
# television reconnecting) has switched it on.
REPEAT_OFF_SECONDS = 30.0
ASK_ON_SECONDS = 15.0  # how often a television that is on is asked
ASK_OFF_SECONDS = 3.0  # and one in standby, so the picture is back soon after it is
CONFIRM_SECONDS = 2.0  # standby counts once two answers this far apart agree
POWER_STATE = re.compile(r"pwr-state:.*\(0x0([0-3])\)")


def session_environment() -> dict[str, str]:
    """This process's environment, with the desktop session filled in if it is missing (a
    service can start before the desktop does)."""
    env = dict(os.environ)
    runtime = env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    if not env.get("WAYLAND_DISPLAY"):
        sockets = sorted(p.name for p in Path(runtime).glob("wayland-*") if p.suffix != ".lock")
        if sockets:
            env["WAYLAND_DISPLAY"] = sockets[0]
    return env


async def run(*command: str) -> str | None:
    """A command's output, or None if it failed, took too long or is not installed."""
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=session_environment(),
        )
    except OSError as exc:
        log.debug("Could not run %s: %s", command[0], exc)
        return None
    try:
        output, _ = await asyncio.wait_for(process.communicate(), COMMAND_SECONDS)
    except (TimeoutError, asyncio.CancelledError) as exc:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        if isinstance(exc, asyncio.CancelledError):
            raise
        return None
    text = output.decode(errors="replace")
    if process.returncode:
        log.debug("%s failed: %s", " ".join(command), text.strip())
        return None
    return text


class _Helper:
    """A background task, started and stopped with the controller."""

    status = "not started"

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name=type(self).__name__)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        raise NotImplementedError


class ScreenOutput(_Helper):
    """Keeps a video output on or off, as ``wanted`` says."""

    def __init__(
        self,
        output: str,
        wanted: Callable[[], bool],
        run: Run = run,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__()
        self.output = output
        self.wanted = wanted
        self.run = run
        self.clock = clock
        self._applied: bool | None = None
        self._next = 0.0  # no command before this, unless the wish changes
        self._tried: bool | None = None

    async def _loop(self) -> None:
        while True:
            await self.update()
            await asyncio.sleep(WATCH_SECONDS)

    async def update(self) -> None:
        on, now = self.wanted(), self.clock()
        settled = self._applied == on and (on or now < self._next)
        waiting = self._tried == on and self._applied != on and now < self._next
        if not settled and not waiting:
            await self._switch(on)

    async def _switch(self, on: bool) -> None:
        word = "on" if on else "off"
        self._tried = on
        done = await self.run("wlopm", f"--{word}", self.output) is not None
        if done:
            if self._applied != on:
                log.info("Screen %s switched %s", self.output, word)
            self._applied = on
            self._next = self.clock() + REPEAT_OFF_SECONDS
            self.status = f"screen {self.output}: {word}"
            return
        self._applied = None
        self._next = self.clock() + RETRY_SECONDS
        status = f"screen {self.output}: could not be switched {word}"
        if status != self.status:
            log.warning("Screen %s could not be switched %s; trying again", self.output, word)
        self.status = status

    async def stop(self) -> None:
        """Never leave the screen off with nothing running to switch it back on."""
        await super().stop()
        if self._applied is not True and self._tried is False:
            await self._switch(True)


class TvPower(_Helper):
    """Reports whether a television is off: True, or False if it is on or unknown."""

    def __init__(self, device: str, report: Callable[[bool], None], run: Run = run) -> None:
        super().__init__()
        self.device = device
        self.report = report
        self.run = run
        self.off = False
        self.status = f"TV on {device}: not asked yet"
        self._pressed = asyncio.Event()

    def ask_now(self) -> None:
        """A button was pressed while the television was thought to be off."""
        self._pressed.set()

    async def _ask(self) -> bool | None:
        """Whether it is off, or None without an answer."""
        command = ("cec-ctl", "-d", self.device, "-s", "--to", "0", "--give-device-power-status")
        found = POWER_STATE.search(await self.run(*command) or "")
        # 0 on, 1 standby, 2 turning on, 3 going into standby
        return found.group(1) in "13" if found else None

    async def _loop(self) -> None:
        while True:
            pressed = self._pressed.is_set()
            self._pressed.clear()
            try:
                await self.update(pressed)
            except Exception:
                log.exception("Could not follow the television's power")
            with contextlib.suppress(TimeoutError):
                wait = ASK_OFF_SECONDS if self.off else ASK_ON_SECONDS
                await asyncio.wait_for(self._pressed.wait(), wait)

    async def update(self, pressed: bool = False) -> None:
        off = await self._ask()
        if off and not self.off:
            await asyncio.sleep(CONFIRM_SECONDS)
            off = await self._ask()
        if off is None:
            self.status = f"TV on {self.device}: no answer"
            # Nothing changes, unless someone is pressing buttons: then show the picture.
            if not pressed:
                return
            off = False
        else:
            self.status = f"TV on {self.device}: {'standby' if off else 'on'}"
        if off != self.off:
            self.off = off
            self.report(off)


def build_screen(
    config: ScreenConfig, wanted: Callable[[], bool], report: Callable[[bool], None]
) -> tuple[list[_Helper], TvPower | None]:
    """The helpers named in the configuration, and the television's, if there is one."""
    helpers: list[_Helper] = [ScreenOutput(config.output, wanted)] if config.output else []
    tv = TvPower(config.cec_device, report) if config.cec_device else None
    return helpers + ([tv] if tv else []), tv
