"""Command-line entry point: ``squeezybox`` or ``python -m squeezybox``."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import uvicorn

from .api.app import create_app
from .config import Config, load_config
from .core import Controller
from .sonos.backend import SonosBackend
from .store import Store

log = logging.getLogger("squeezybox")


def make_backend(config: Config, store: Store) -> SonosBackend:
    if config.sonos.mode == "real":
        from .sonos.controller import SocoBackend

        return SocoBackend(
            config.sonos,
            known_ips=store.state.known_speakers,
            remember=lambda ips: store.update(known_speakers=ips),
        )
    from .sonos.mock import REALISTIC_TRANSITION, MockBackend

    return MockBackend(transition=REALISTIC_TRANSITION)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Squeezybox Sonos controller")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.toml"),
        help="configuration file (default: config.toml)",
    )
    parser.add_argument(
        "--lan", action="store_true", help="listen on the local network, not just this machine"
    )
    parser.add_argument("--port", type=int, help="port to listen on (default 8080)")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--mock", action="store_true", help="use simulated speakers")
    source.add_argument("--real", action="store_true", help="use real Sonos speakers")
    parser.add_argument("--debug", action="store_true", help="verbose logging")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    config = load_config(args.config)
    if args.lan:
        config.server.lan = True
    if args.port:
        config.server.port = args.port
    if args.mock:
        config.sonos.mode = "mock"
    if args.real:
        config.sonos.mode = "real"

    store = Store(config.state_path)
    controller = Controller(config, make_backend(config, store), store)
    for device in config.input.devices:
        from .inputs.evdev import EvdevInput

        controller.inputs.append(
            EvdevInput(
                device,
                controller.dispatch,
                controller.record_key,
                keymap=config.input.device_keys,
                hold_seconds=config.input.preset_hold_seconds,
            )
        )
    for device in config.input.ir_devices:
        from .inputs.lirc import LircInput

        controller.inputs.append(
            LircInput(
                device,
                controller.dispatch,
                controller.record_key,
                keymap=config.input.device_keys,
                hold_seconds=config.input.preset_hold_seconds,
            )
        )
    app = create_app(config, controller)

    host = config.server.bind_host
    log.info("Starting on http://%s:%d (%s speakers)", host, config.server.port, config.sonos.mode)
    if config.server.lan:
        log.warning("Listening on the local network: anyone on it can control playback")
    uvicorn.run(app, host=host, port=config.server.port, log_level="warning")


if __name__ == "__main__":
    main()
