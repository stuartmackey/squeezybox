"""Small persistent store for values changed through the interface.

Holds the selected room, presets and display preferences. Written atomically as JSON.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

PRESET_SLOTS = 10


@dataclass
class RuntimeState:
    room: str = ""
    display_mode: str = ""  # replaced by the three below; read once to carry it over
    artwork: str = ""
    text_size: str = ""
    typeface: str = ""
    brightness: float | None = None
    clock_show_date: bool | None = None
    theme: str = ""
    tv_mode: bool | None = None
    screen_off_idle: int | None = None  # minutes; 0 is never
    screen_off_playing: int | None = None
    simulation: dict[str, Any] = field(default_factory=dict)  # see simulation.py
    presets: dict[str, dict[str, Any]] = field(default_factory=dict)
    known_speakers: list[str] = field(default_factory=list)


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.state = RuntimeState()
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError) as exc:
            log.warning("Could not read runtime state from %s: %s", self.path, exc)
            return
        known = RuntimeState.__dataclass_fields__
        self.state = RuntimeState(**{k: v for k, v in data.items() if k in known})
        self.state.presets = {
            k: v
            for k, v in self.state.presets.items()
            if k.isdigit() and 1 <= int(k) <= PRESET_SLOTS and isinstance(v, dict)
        }
        if not isinstance(self.state.simulation, dict):
            self.state.simulation = {}

    def save(self) -> None:
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            tmp.write_text(json.dumps(asdict(self.state), indent=2))
            os.replace(tmp, self.path)
        except OSError as exc:
            log.error("Could not save runtime state to %s: %s", self.path, exc)

    def update(self, **changes: Any) -> None:
        for key, value in changes.items():
            setattr(self.state, key, value)
        self.save()

    def set_preset(self, slot: int, item: dict[str, Any]) -> None:
        self.state.presets[str(slot)] = item
        self.save()

    def get_preset(self, slot: int) -> dict[str, Any] | None:
        return self.state.presets.get(str(slot))
