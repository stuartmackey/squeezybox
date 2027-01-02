"""Turning raw button presses into actions, independent of the hardware.

Both the infrared remote and the rotary encoder's push switch produce press and release
events. These classes interpret timing (hold, double press) with an injectable clock so
they can be tested without hardware.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .actions import Action


@dataclass
class HoldDetector:
    """Short press or long hold, as used by the number keys for presets."""

    hold_seconds: float = 2.0
    _down_at: float | None = None
    _fired: bool = False

    def press(self, now: float) -> None:
        if self._down_at is None:
            self._down_at = now
            self._fired = False

    def poll(self, now: float) -> str | None:
        """Call regularly while held. Returns 'hold' once when the threshold passes."""
        if (
            self._down_at is not None
            and not self._fired
            and now - self._down_at >= self.hold_seconds
        ):
            self._fired = True
            return "hold"
        return None

    def release(self, now: float) -> str | None:
        """Returns 'press' for a short press, 'hold' if released after the threshold
        without an earlier poll, or None if the hold already fired."""
        if self._down_at is None:
            return None
        held = now - self._down_at
        fired = self._fired
        self._down_at = None
        self._fired = False
        if fired:
            return None
        return "hold" if held >= self.hold_seconds else "press"


@dataclass
class EncoderButton:
    """Single press, double press and long press for the volume knob's push switch.

    A single press is reported only after the double-press window has passed, so it
    lags by ``double_seconds``.
    """

    double_seconds: float = 0.3
    long_seconds: float = 1.0
    single: Action = Action.PLAY_PAUSE
    double: Action = Action.NEXT
    long: Action = Action.SCREEN_OFF
    _down_at: float | None = None
    _long_fired: bool = False
    _pending_single_at: float | None = None
    emitted: list[Action] = field(default_factory=list)

    def press(self, now: float) -> None:
        self._down_at = now
        self._long_fired = False

    def release(self, now: float) -> None:
        if self._down_at is None:
            return
        held = now - self._down_at
        self._down_at = None
        if self._long_fired:
            return
        if held >= self.long_seconds:
            self.emitted.append(self.long)
            return
        if (
            self._pending_single_at is not None
            and now - self._pending_single_at <= self.double_seconds
        ):
            self._pending_single_at = None
            self.emitted.append(self.double)
        else:
            self._pending_single_at = now

    def poll(self, now: float) -> None:
        down, pending = self._down_at, self._pending_single_at
        if down is not None and not self._long_fired and now - down >= self.long_seconds:
            self._long_fired = True
            self._pending_single_at = None
            self.emitted.append(self.long)
        if pending is not None and down is None and now - pending > self.double_seconds:
            self._pending_single_at = None
            self.emitted.append(self.single)

    def take(self) -> list[Action]:
        actions, self.emitted = self.emitted, []
        return actions


@dataclass
class RotaryDecoder:
    """Accumulates encoder detents into volume steps."""

    detents_per_step: int = 1
    _count: int = 0
    on_action: Callable[[Action], None] | None = None

    def rotate(self, detents: int) -> list[Action]:
        self._count += detents
        actions: list[Action] = []
        while abs(self._count) >= self.detents_per_step:
            if self._count > 0:
                actions.append(Action.VOLUME_UP)
                self._count -= self.detents_per_step
            else:
                actions.append(Action.VOLUME_DOWN)
                self._count += self.detents_per_step
        return actions
