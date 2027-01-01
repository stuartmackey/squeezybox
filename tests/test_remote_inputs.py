from __future__ import annotations

import subprocess
import sys

import pytest

from squeezybox.config import InputConfig
from squeezybox.inputs.devices import build_inputs
from squeezybox.inputs.evdev import EvdevInput
from squeezybox.inputs.lirc import LircInput
from squeezybox.inputs.remote import MAX_AGE, Rejected, ServerLink, parse_server


class FakeServer:
    def __init__(self):
        self.messages = []
        self.error = None

    def __call__(self, message, deadline):
        if self.error:
            raise self.error
        self.messages.append(message)
        return True


@pytest.fixture
def server():
    return FakeServer()


@pytest.fixture
def link(server, clock):
    return ServerLink(server, clock=clock)


async def test_presses_arrive_in_order(link, server):
    link.record("SLIM_UP", "ir:0x7689e01f", "up")
    await link.dispatch("up", {})
    await link.dispatch("preset_recall", {"slot": 2})
    for _ in range(3):
        await link.send_next()
    assert server.messages == [
        {"key": "SLIM_UP", "code": "ir:0x7689e01f", "mapped": "up"},
        {"action": "up", "args": {}},
        {"action": "preset_recall", "args": {"slot": 2}},
    ]


async def test_an_old_press_is_discarded(link, server, clock):
    await link.dispatch("play", {})
    clock.advance(MAX_AGE + 0.1)
    await link.dispatch("up", {})
    await link.send_next()
    await link.send_next()
    assert [m["action"] for m in server.messages] == ["up"]


async def test_a_failed_press_is_not_sent_again(link, server):
    server.error = TimeoutError("timed out")
    await link.dispatch("play", {})
    await link.send_next()
    assert link.connected is False
    server.error = None
    await link.dispatch("down", {})
    await link.send_next()
    assert link.connected and [m["action"] for m in server.messages] == ["down"]


async def test_a_refused_press_does_not_stop_the_next(link, server):
    server.error = Rejected("HTTP 422")
    await link.dispatch("up", {})
    await link.send_next()
    server.error = None
    await link.dispatch("down", {})
    await link.send_next()
    assert [m["action"] for m in server.messages] == ["down"]


def test_server_address():
    assert parse_server("http://192.168.1.10:8080") == ("192.168.1.10", 8080)
    assert parse_server("http://pi.local/") == ("pi.local", 80)
    for bad in ("192.168.1.10:8080", "https://pi", "http://", "http://pi:x", "http://pi/dev"):
        with pytest.raises(ValueError):
            parse_server(bad)


def test_inputs_come_from_the_configuration(link):
    config = InputConfig(devices=["vc4-hdmi-0"], ir_devices=["/dev/lirc0"], preset_hold_seconds=3)
    evdev, lirc = build_inputs(config, link.dispatch, link.record)
    assert type(evdev) is EvdevInput and evdev.device == "vc4-hdmi-0"
    assert type(lirc) is LircInput and lirc.hold_seconds == 3


def test_it_needs_only_the_standard_library():
    """The display device runs it without installing any packages."""
    code = (
        "import sys, squeezybox.inputs.remote\n"
        "print([n for n, m in sys.modules.items() if 'site-packages' in "
        "(getattr(m, '__file__', None) or '') and not n.startswith(('squeezybox', '_'))])"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"
