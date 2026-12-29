from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from squeezybox.config import Config
from squeezybox.core import Controller
from squeezybox.sonos.mock import MockBackend
from squeezybox.store import Store


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def config(tmp_path) -> Config:
    config = Config()
    config.state_path = tmp_path / "state.json"
    config.display.timezone = "Europe/London"
    return config


@pytest.fixture
def backend(clock) -> MockBackend:
    return MockBackend(clock=clock)


@pytest.fixture
def noon():
    return lambda: datetime(2026, 6, 1, 12, 0, tzinfo=ZoneInfo("Europe/London"))


@pytest.fixture
async def controller(config, backend, clock, noon) -> Controller:
    controller = Controller(config, backend, Store(config.state_path), clock=clock, wall=noon)
    await controller.start(background=False)
    yield controller
    await controller.stop()
