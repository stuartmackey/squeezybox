"""The screen's power: when it goes off and on, the television, and the setup script."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from squeezybox import screen
from squeezybox.config import ScreenConfig, load_config
from squeezybox.screen import ScreenOutput, TvPower, build_screen
from squeezybox.store import Store

LIVING = "RINCON_MOCK_LIVING"
SCRIPT = Path(__file__).parent.parent / "deployment/pi/setup-screen.sh"


async def press(controller, *actions):
    for action in actions:
        result = await controller.dispatch(action)
    return result


# When the screen goes off ---------------------------------------------------------------


async def test_power_switches_off_and_any_button_wakes(controller):
    await press(controller, "home", "screen_off")
    assert not controller.screen_on and not controller.snapshot()["screen_on"]
    await press(controller, "down")  # navigation only wakes
    assert controller.screen_on and controller.view == "now_playing"
    await press(controller, "screen_off", "screen_off")
    assert controller.screen_on
    await press(controller, "screen_off", "play_pause")  # others wake and act
    assert controller.screen_on and controller.playback.state == "paused"


async def test_power_from_the_clock_goes_off(controller):
    await press(controller, "standby", "screen_off")
    assert not controller.screen_on
    await press(controller, "down")
    assert controller.screen_on and not controller.standby


async def test_off_after_the_clock_when_idle(controller, clock):
    await press(controller, "play_pause")
    clock.advance(29 * 60)
    controller.tick()
    assert controller.standby and controller.screen_on
    clock.advance(61)
    controller.tick()
    assert not controller.screen_on


async def test_never_off_when_idle_if_set(controller, clock):
    controller.store.update(screen_off_idle=0)
    await press(controller, "play_pause")
    clock.advance(24 * 3600)
    controller.tick()
    assert controller.standby and controller.screen_on


async def test_stays_on_during_playback_by_default(controller, clock):
    clock.advance(24 * 3600)
    controller.tick()
    assert controller.screen_on


async def test_off_during_playback_counts_from_the_last_button(controller, backend, clock):
    controller.store.update(screen_off_playing=5)
    clock.advance(200)
    await press(controller, "volume_up")
    clock.advance(200)
    controller.tick()
    assert controller.screen_on
    clock.advance(101)
    controller.tick()
    assert not controller.screen_on
    # Track changes, and a speaker that is briefly lost, leave it off.
    await backend.simulate_external(LIVING, "next")
    await controller.refresh_playback()
    backend.set_online(LIVING, False)
    await controller.refresh_playback()
    backend.set_online(LIVING, True)
    await controller.refresh_playback()
    assert controller.playback.state == "playing" and not controller.screen_on
    await press(controller, "down")
    controller.tick()
    assert controller.screen_on


async def test_playback_starting_wakes_it_for_the_full_time(controller, backend, clock):
    controller.store.update(screen_off_playing=5)
    await press(controller, "play_pause", "screen_off")
    clock.advance(3600)
    await backend.simulate_external(LIVING, "play")
    await controller.refresh_playback()
    controller.tick()
    assert controller.screen_on
    clock.advance(301)
    controller.tick()
    assert not controller.screen_on


async def test_settings_step_through_times(controller, config):
    await controller.navigator.go_to(["menu:settings"])
    controller.view = "menu"
    items = controller.navigator.current.items
    index = [i.id for i in items].index("setting:screen_off_playing")
    assert items[index].subtitle == "Never"
    await controller.navigator.move(index)
    seen = []
    for _ in range(5):
        await press(controller, "play")
        seen.append(controller.navigator.current.selected.subtitle)
    assert seen == ["5 min", "15 min", "30 min", "60 min", "Never"]
    assert Store(config.state_path).state.screen_off_playing == 0


async def test_output_stays_on_until_the_page_has_settled(controller, clock):
    page = {"page": "display", "viewport": [3840, 2160]}
    controller.set_tv_off(True)
    clock.advance(60)
    assert controller.output_on and not controller.screen_on  # Chromium not open yet
    controller.record_display("192.168.1.9:1", page)  # a page on another machine
    controller.record_display("127.0.0.1:2", page)
    clock.advance(9)
    controller.record_display("127.0.0.1:2", page)  # later reports do not start it again
    assert controller.output_on
    clock.advance(1)
    assert not controller.output_on
    controller.forget_display("127.0.0.1:2")  # closed: on again, to reopen full screen
    assert controller.output_on


# The television -------------------------------------------------------------------------


async def test_television_off_wins_until_it_is_back(controller, backend):
    asked = []
    controller.ask_tv = lambda: asked.append(1)
    controller.set_tv_off(True)
    volume = controller.playback.volume
    await press(controller, "down", "home", "volume_up", "screen_off")
    assert not controller.screen_on and len(asked) == 4
    assert controller.playback.volume == volume + 1  # still works, unseen
    await press(controller, "play_pause")
    await backend.simulate_external(LIVING, "play")
    await controller.refresh_playback()
    assert not controller.screen_on
    controller.set_tv_off(False)
    assert controller.screen_on and controller.view == "now_playing"


class FakeTv:
    def __init__(self) -> None:
        self.state: int | None = 0
        self.asked = 0

    async def __call__(self, *command: str) -> str | None:
        self.asked += 1
        if self.state is None:
            return "Transmit: Not Acknowledged"
        names = ("on", "standby", "to-on", "to-standby")
        return f"REPORT_POWER_STATUS (0x90):\n\tpwr-state: {names[self.state]} (0x0{self.state})\n"


@pytest.fixture
def tv(monkeypatch):
    monkeypatch.setattr(screen, "CONFIRM_SECONDS", 0)
    fake, reports = FakeTv(), []
    return fake, TvPower("/dev/cec0", reports.append, run=fake), reports


async def test_tv_reports_changes_once(tv):
    fake, power, reports = tv
    for state in (0, 1, 1, 3, 2, 0):
        fake.state = state
        await power.update()
    assert reports == [True, False]


async def test_tv_standby_needs_two_answers(tv):
    fake, power, reports = tv
    answers = iter((1, 0))

    async def once(*command):
        fake.state = next(answers)
        return await fake(*command)

    power.run = once
    await power.update()
    assert reports == [] and fake.asked == 2


async def test_tv_without_an_answer_changes_nothing_unless_pressed(tv):
    fake, power, reports = tv
    fake.state = None
    await power.update()
    assert reports == []
    fake.state = 1
    await power.update()
    fake.state = None
    await power.update()
    assert reports == [True]
    await power.update(pressed=True)
    assert reports == [True, False]


# The video output -----------------------------------------------------------------------


class FakeOutput:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.works = True

    async def __call__(self, *command: str) -> str | None:
        assert command[0] == "wlopm" and command[2] == "HDMI-A-1"
        self.calls.append(command[1])
        return "" if self.works else None


async def test_output_follows_and_repeats_off(clock):
    wanted, fake = [True], FakeOutput()
    output = ScreenOutput("HDMI-A-1", lambda: wanted[0], run=fake, clock=clock)
    await output.update()
    clock.advance(3600)
    await output.update()
    assert fake.calls == ["--on"]
    wanted[0] = False
    await output.update()
    await output.update()
    assert fake.calls == ["--on", "--off"]
    clock.advance(31)
    await output.update()
    assert fake.calls[1:] == ["--off", "--off"]
    wanted[0] = True
    await output.update()
    assert fake.calls[-1] == "--on"


async def test_output_failure_is_retried_but_a_new_wish_is_not_delayed(clock):
    wanted, fake = [False], FakeOutput()
    fake.works = False
    output = ScreenOutput("HDMI-A-1", lambda: wanted[0], run=fake, clock=clock)
    await output.update()
    await output.update()
    assert fake.calls == ["--off"]
    clock.advance(6)
    await output.update()
    wanted[0], fake.works = True, True
    await output.update()
    assert fake.calls == ["--off", "--off", "--on"]


async def test_stopping_leaves_the_screen_on(clock):
    fake = FakeOutput()
    output = ScreenOutput("HDMI-A-1", lambda: False, run=fake, clock=clock)
    await output.update()
    await output.stop()
    assert fake.calls == ["--off", "--on"]


async def test_missing_and_failing_commands_give_nothing():
    assert await screen.run("squeezybox-no-such-command") is None
    assert await screen.run("false") is None
    assert await screen.run("echo", "hello") == "hello\n"


def test_nothing_is_switched_unless_configured(tmp_path):
    assert build_screen(ScreenConfig(), lambda: True, print) == ([], None)
    path = tmp_path / "config.toml"
    path.write_text('[screen]\noutput = "HDMI-A-1"\ncec_device = "/dev/cec0"\n')
    helpers, tv = build_screen(load_config(path).screen, lambda: True, print)
    assert len(helpers) == 2 and helpers[1] is tv


def test_negative_times_are_refused(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[display]\nscreen_off_idle = -1\n")
    with pytest.raises(ValueError, match="screen_off_idle"):
        load_config(path)


# The setup script, on a copy of the boot settings ----------------------------------------

BOOT = "console=tty1 root=PARTUUID=3473e982-02 rootwait quiet"


@pytest.fixture
def pi(tmp_path):
    (tmp_path / "card1-HDMI-A-1").mkdir()
    (tmp_path / "card1-HDMI-A-1/status").write_text("connected\n")
    boot = tmp_path / "cmdline.txt"
    boot.write_text(BOOT + "\n")

    def setup(*args):
        env = {
            "PATH": "/usr/bin:/bin",
            "SQUEEZYBOX_CMDLINE": str(boot),
            "SQUEEZYBOX_DRM": str(tmp_path),
            "SQUEEZYBOX_CONFIG": str(tmp_path / "config.toml"),
        }
        return subprocess.run(["sh", SCRIPT, *args], env=env, capture_output=True, text=True)

    return tmp_path, boot, setup


def test_setup_adds_once_and_undoes(pi):
    folder, boot, setup = pi
    for _ in range(2):
        assert setup("tv").returncode == 0
        assert boot.read_text() == f"{BOOT} video=HDMI-A-1:D\n"
    assert (folder / "card1-HDMI-A-1/status").read_text() == "on-digital\n"
    assert (folder / "cmdline.txt.before-squeezybox").read_text() == BOOT + "\n"
    assert setup("undo").returncode == 0
    assert boot.read_text() == BOOT + "\n"
    assert (folder / "card1-HDMI-A-1/status").read_text() == "detect\n"


@pytest.mark.parametrize("text", [f"{BOOT} video=HDMI-A-1:1920x1080@60\n", f"{BOOT}\nmore\n", ""])
def test_setup_leaves_unexpected_boot_settings_alone(pi, text):
    folder, boot, setup = pi
    boot.write_text(text)
    assert setup("tv").returncode != 0
    assert boot.read_text() == text
    assert (folder / "card1-HDMI-A-1/status").read_text() == "connected\n"


def test_setup_check_reports_the_configuration(pi):
    folder, _boot, setup = pi
    before = setup("check")
    assert before.returncode == 1
    assert "missing  television always connected" in before.stdout
    assert "missing  [screen] output" in before.stdout
    setup("tv")
    (folder / "config.toml").write_text('[screen]\noutput = "HDMI-A-1"\ncec_device = ""\n')
    after = setup("check").stdout
    assert "ok       television always connected (video=HDMI-A-1:D)" in after
    assert "ok       [screen] output" in after
    assert "missing  [screen] cec_device" in after
