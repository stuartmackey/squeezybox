"""``squeezybox-inputs``: reads remotes on one device for a server running on another.

It runs beside the display hardware and sends what the remotes do to the server's
``/api/input``. Taps and holds are timed here, so a slow network cannot turn one into the
other. A press that cannot be delivered promptly is discarded, never kept or sent again:
a late one could start music long after the button was pressed.

Only the standard library is used, so a small device needs no packages installed:
``PYTHONPATH=src python3 -m squeezybox.inputs --server http://ADDRESS:8080``.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import http.client
import json
import logging
import signal
import socket
import struct
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..config import load_config
from .devices import build_inputs

log = logging.getLogger("squeezybox.inputs")

MAX_AGE = 1.0  # a press not sent within this many seconds is discarded
TIMEOUT = 1.5  # for connecting, and for the server's reply
REUSE_SECONDS = 3.0  # the server closes a connection left idle for 5 seconds


class Rejected(Exception):
    """The server answered, but refused the press."""


def parse_server(url: str) -> tuple[str, int]:
    try:
        parts = urlsplit(url)
        port = parts.port or 80
    except ValueError:
        parts, port = None, 0
    if (
        parts is None
        or parts.scheme != "http"
        or not parts.hostname
        or parts.path not in ("", "/")
        or parts.query
    ):
        raise ValueError(f"The server must look like http://192.168.1.10:8080, not {url!r}")
    return parts.hostname, port


class HttpSender:
    """Posts messages one at a time over a connection that is kept between quick presses."""

    def __init__(self, url: str, clock: Callable[[], float] = time.monotonic) -> None:
        self.host, self.port = parse_server(url)
        self.clock = clock
        self._connection: http.client.HTTPConnection | None = None
        self._used = 0.0

    def __call__(self, message: dict[str, Any], deadline: float) -> bool:
        """Blocking. False if connecting took until after the deadline, so nothing was sent."""
        if self._connection and self.clock() - self._used > REUSE_SECONDS:
            self.close()
        try:
            if self._connection is None:
                self._connection = http.client.HTTPConnection(self.host, self.port, timeout=TIMEOUT)
                self._connection.connect()
            if self.clock() > deadline:
                return False
            body = json.dumps(message)
            self._connection.request(
                "POST", "/api/input", body, {"Content-Type": "application/json"}
            )
            response = self._connection.getresponse()
            response.read()
        except (OSError, http.client.HTTPException):
            self.close(abort=True)
            raise
        self._used = self.clock()
        if response.status >= 300:
            raise Rejected(f"HTTP {response.status}")
        return True

    def close(self, abort: bool = False) -> None:
        connection, self._connection = self._connection, None
        if connection is None:
            return
        if abort and connection.sock is not None:
            # Drop anything unsent, which the system would otherwise still deliver later.
            with contextlib.suppress(OSError):
                connection.sock.setsockopt(
                    socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
                )
        connection.close()


class ServerLink:
    """Stands in for the controller: takes what the inputs report and sends it on in order."""

    def __init__(
        self,
        send: Callable[[dict[str, Any], float], bool],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.send = send
        self.clock = clock
        self.connected: bool | None = None
        self._queue: asyncio.Queue[tuple[float, dict[str, Any]]] = asyncio.Queue()

    async def dispatch(self, action: str, args: dict[str, Any]) -> None:
        self._put({"action": str(action), "args": args})

    def record(self, key: str, code: str, action: str | None) -> None:
        """Lets the server's /dev page list the buttons of a remote that is elsewhere."""
        self._put({"key": key, "code": code, "mapped": action})

    def _put(self, message: dict[str, Any]) -> None:
        self._queue.put_nowait((self.clock() + MAX_AGE, message))

    async def run(self) -> None:
        while True:
            await self.send_next()

    async def send_next(self) -> None:
        deadline, message = await self._queue.get()
        name = message.get("action") or message.get("key")
        sent = False
        if self.clock() <= deadline:
            try:
                sent = await asyncio.to_thread(self.send, message, deadline)
            except Rejected as exc:
                log.warning("The server refused %s: %s", name, exc)
                return
            except (OSError, http.client.HTTPException) as exc:
                if self.connected is not False:
                    log.warning("Cannot reach the server: %s", exc or type(exc).__name__)
                self.connected = False
        if sent:
            if not self.connected:
                log.info("Connected to the server")
            self.connected = True
        else:
            log.info("Discarded %s: the server could not be reached in time", name)


async def run(config: Any, sender: HttpSender) -> None:
    link = ServerLink(sender)
    inputs = build_inputs(config, link.dispatch, link.record)
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for number in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(number, stopping.set)
    for source in inputs:
        await source.start()
    sending = asyncio.create_task(link.run())
    stopped = asyncio.create_task(stopping.wait())
    try:
        await asyncio.wait({sending, stopped}, return_when=asyncio.FIRST_COMPLETED)
        if sending.done():
            sending.result()  # raises, so the service manager restarts the program
    finally:
        for task in (sending, stopped):
            task.cancel()
        for source in inputs:
            await source.stop()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="squeezybox-inputs",
        description="Send this device's remote controls to a Squeezybox server elsewhere",
    )
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    parser.add_argument("--server", help="the server, such as http://192.168.1.10:8080")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )
    config = load_config(args.config).input
    url = args.server or config.server
    if not url:
        parser.error("set the server with --server, or server under [input] in config.toml")
    if not config.devices and not config.ir_devices:
        parser.error("no devices or ir_devices under [input] in config.toml")
    try:
        sender = HttpSender(url)
    except ValueError as exc:
        parser.error(str(exc))
    log.info("Sending remote control presses to %s", url)
    asyncio.run(run(config, sender))
