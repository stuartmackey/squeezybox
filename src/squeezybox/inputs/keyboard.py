"""Keyboard mapping. Keys are handled in the browser, which sends actions to the server.

The browser reads this mapping from ``/api/keymap`` so it stays configurable in one place.
"""

from __future__ import annotations

import logging

from .actions import Action

log = logging.getLogger(__name__)


def build_keymap(configured: dict[str, str]) -> dict[str, str]:
    """Validate configured key bindings. Keys are matched case-insensitively for
    single letters. Number keys are reserved for presets."""
    valid = {a.value for a in Action}
    keymap: dict[str, str] = {}
    for key, action in configured.items():
        if action not in valid:
            log.warning("Ignoring key binding %r: unknown action %r", key, action)
            continue
        if len(key) == 1 and key.isdigit():
            log.warning("Ignoring key binding %r: number keys are reserved for presets", key)
            continue
        keymap[key.lower() if len(key) == 1 else key] = action
    return keymap
