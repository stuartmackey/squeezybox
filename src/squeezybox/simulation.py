"""Physical display simulation: settings for showing candidate panels at their real size.

A temporary evaluation aid. With simulation on, the display page draws the app at a
candidate panel's native resolution and scales it to the panel's physical size on the
television, optionally inside a mock-up of the enclosure. The settings live in the
runtime store, so the television, a keyboard and a phone all share them. Nothing here
affects playback, and with ``enabled`` false the display behaves exactly as before.
"""

from __future__ import annotations

import contextlib
from typing import Any

# The chosen panel (the 11.9" and 12.6" candidates were dropped): native resolution and
# visible area.
PROFILES: dict[str, dict[str, Any]] = {
    "small": {"name": "8.8 inch", "resolution": [1920, 480], "size_mm": [217, 54]},
}

DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "profile": "small",
    "enclosure": False,
    "calibrate": False,
    "diagnostics": False,
    "calibration": 1.0,  # multiplies the computed pixels per millimetre
    "tv_diagonal": 43.0,  # inches, 16:9
    # A thin line round the panel's edge, to judge how fully a layout uses the space.
    # Shown on every display, with or without the simulation.
    "outline": False,
}

BOOLEANS = ("enabled", "enclosure", "calibrate", "diagnostics", "outline")
RANGES = {"calibration": (0.5, 2.0), "tv_diagonal": (10.0, 120.0)}


def current(stored: dict[str, Any]) -> dict[str, Any]:
    """Stored settings over the defaults, ignoring anything no longer valid."""
    settings = dict(DEFAULTS)
    for key, value in stored.items():
        if key == "calibration_scale":
            continue
        with contextlib.suppress(ValueError, TypeError):
            settings = apply(settings, {key: value})
    return settings


def apply(settings: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Validate a partial update. ``calibration_scale`` multiplies the calibration, for
    small adjustments and for a measured length (100 / measured millimetres)."""
    result = dict(settings)
    for key, value in changes.items():
        if key in BOOLEANS:
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be true or false")
            result[key] = value
        elif key == "profile":
            if value not in PROFILES:
                raise ValueError(f"unknown display profile {value!r}")
            result[key] = value
        elif key in RANGES or key == "calibration_scale":
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValueError(f"{key} must be a number")
            if key == "calibration_scale":
                if not 0.5 <= value <= 2.0:
                    raise ValueError("calibration_scale must be between 0.5 and 2")
                key, value = "calibration", result["calibration"] * value
            low, high = RANGES[key]
            result[key] = round(min(high, max(low, float(value))), 4)
        else:
            raise ValueError(f"unknown simulation setting {key!r}")
    return result


def snapshot(settings: dict[str, Any]) -> dict[str, Any]:
    return {**settings, "profiles": PROFILES}
