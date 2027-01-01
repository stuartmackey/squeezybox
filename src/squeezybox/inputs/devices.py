"""The hardware inputs named in the configuration, for the server or the input program."""

from __future__ import annotations

from ..config import InputConfig
from .evdev import Dispatch, EvdevInput, Record
from .lirc import LircInput


def build_inputs(config: InputConfig, dispatch: Dispatch, record: Record) -> list[EvdevInput]:
    devices = [(EvdevInput, name) for name in config.devices]
    devices += [(LircInput, name) for name in config.ir_devices]
    return [
        kind(
            device,
            dispatch,
            record,
            keymap=config.device_keys,
            hold_seconds=config.preset_hold_seconds,
        )
        for kind, device in devices
    ]
