"""Rotary encoder input (Milestone 5).

Planned design, not active during development:

* A quadrature encoder with push switch on GPIO, read through the kernel's
  ``rotary-encoder`` and ``gpio-keys`` overlays as evdev devices, so no Python GPIO
  library is needed.
* Rotation passes through ``RotaryDecoder``; the switch through ``EncoderButton``
  (single press: play/pause, double: next, long: screen off).

The browser's simulated knob on ``/dev`` sends the same actions today.
"""

from __future__ import annotations

from .presses import EncoderButton, RotaryDecoder

__all__ = ["EncoderButton", "RotaryDecoder"]
