"""Infrared remote input (Milestone 5).

Planned design, not active during development:

* A 38kHz receiver on a GPIO pin, decoded by the Linux kernel's rc-core subsystem
  (``gpio-ir`` overlay) and read as an evdev input device.
* A configurable mapping from scancodes to ``Action`` values, including Play and Add.
* Number keys pass through ``HoldDetector`` so a short press recalls and a hold saves.
* A learning mode on ``/dev`` lists raw scancodes so the original Slim Devices remote can
  be mapped.

No hardware-specific dependencies are imported here, and GPIO is never touched during
local development.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from .actions import Action

Dispatch = Callable[[Action, dict], Awaitable[None]]


class InfraredInput:
    def __init__(self, dispatch: Dispatch, scancodes: dict[str, str]) -> None:
        self.dispatch = dispatch
        self.scancodes = scancodes

    async def start(self) -> None:
        raise NotImplementedError("Infrared input is added in Milestone 5")
