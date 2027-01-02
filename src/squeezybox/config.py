"""Configuration loaded from a hand-edited TOML file.

The application never writes this file. Values changed through the interface live in
the runtime state store (see ``store.py``).
"""

from __future__ import annotations

import logging
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

RESOLUTIONS: dict[str, tuple[int, int]] = {
    "1920x480": (1920, 480),
}

# The display's look: three settings, chosen in Settings (saved in state.json); the
# starting values come from [display] in config.toml.
ARTWORK = {"on": "On", "off": "Off", "start": "At track start"}
TEXT_SIZES = {"small": "Small", "normal": "Normal", "large": "Large", "xlarge": "Extra large"}
# Dot-matrix, or a typeface in static/fonts (all under the SIL Open Font Licence). Every
# typeface is drawn at Nunito's capital height, so only letter shapes and widths differ.
# The faces after Nunito are under trial and may be removed.
TYPEFACES = {
    "dots": "Dot-matrix",
    "nunito": "Nunito",
    "atkinson": "Atkinson Hyperlegible",
    "lexend": "Lexend",
    "inter": "Inter",
    "figtree": "Figtree",
    "redhat": "Red Hat Display",
    "barlow": "Barlow Semi Condensed",
    "sofia": "Sofia Sans Condensed",
    "saira": "Saira Semi Condensed",
    "rajdhani": "Rajdhani",
}

# Colour schemes, chosen in Settings. Each is tuned as a set: bright, mid and dim text,
# the empty part of bars ("track"), highlights ("active") and the glow colour (RGB).
THEMES: dict[str, dict[str, str]] = {
    "turquoise": {
        "name": "Turquoise",
        "primary": "#83fffa",
        "secondary": "#55c9c5",
        "muted": "#317e7b",
        "track": "#183a3a",
        "active": "#70fff4",
        "glow": "112, 255, 244",
    },
    "amber": {
        "name": "Amber",
        "primary": "#ffc46b",
        "secondary": "#d69a3f",
        "muted": "#8a6228",
        "track": "#3a2a12",
        "active": "#ffb547",
        "glow": "255, 181, 71",
    },
    "green": {
        "name": "Green",
        "primary": "#8cffa8",
        "secondary": "#5bc97a",
        "muted": "#327e48",
        "track": "#183a22",
        "active": "#74ff97",
        "glow": "116, 255, 151",
    },
    "ice": {
        "name": "Ice blue",
        "primary": "#bfe8ff",
        "secondary": "#86b9dc",
        "muted": "#4a6c86",
        "track": "#1c2c3a",
        "active": "#a8deff",
        "glow": "168, 222, 255",
    },
}

DEFAULT_KEYS: dict[str, str] = {
    " ": "play_pause",
    "Enter": "play",
    "a": "add",
    "ArrowRight": "into",
    "ArrowLeft": "back",
    "Escape": "back",
    "ArrowUp": "up",
    "ArrowDown": "down",
    "+": "volume_up",
    "=": "volume_up",
    "-": "volume_down",
    "m": "mute",
    "n": "next",
    "p": "previous",
    "h": "home",
    "b": "browse",
    "f": "favourites",
    "q": "queue",
    "r": "rooms",
    "d": "display_mode",
    "s": "text_size",
    "c": "standby",
    "i": "now_playing",
    # Media and TV remote keys (HDMI-CEC remotes, USB IR receivers, media keyboards).
    "MediaPlayPause": "play_pause",
    "MediaPlay": "resume",
    "MediaPause": "pause",
    "MediaStop": "pause",
    "MediaTrackNext": "next",
    "MediaTrackPrevious": "previous",
    "AudioVolumeUp": "volume_up",
    "AudioVolumeDown": "volume_down",
    "AudioVolumeMute": "mute",
    "BrowserBack": "back",
    "GoBack": "back",
    "Select": "play",
    "Info": "now_playing",
    "BrowserHome": "home",
}


@dataclass
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8080
    lan: bool = False

    @property
    def bind_host(self) -> str:
        return "0.0.0.0" if self.lan else self.host


@dataclass
class SonosConfig:
    mode: str = "mock"  # "mock" or "real"
    preferred_room: str = ""
    discovery_timeout: float = 5.0
    manual_ips: list[str] = field(default_factory=list)
    poll_interval: float = 3.0
    artwork_hosts: list[str] = field(
        default_factory=lambda: [
            "i.scdn.co",
            "mosaic.scdn.co",
            "cdn-profiles.tunein.com",
            "assets.planetradio.co.uk",  # Bauer radio artist pictures
            "media.bauerradio.com",
        ]
    )
    # Look up missing album artwork online (MusicBrainz, then iTunes), real speakers only.
    # Also allows looking up album release years on MusicBrainz when the tags lack them.
    artwork_lookup: bool = True
    # The music library's folder as this machine sees it (such as the Samba share's path
    # on the Pi), read for release years, disc numbers and covers. Optional; only ever read.
    music_path: str = ""
    # Look up what Bauer radio stations (Absolute Radio, KISS, Magic, Hits Radio and
    # others) are playing on Bauer's service, as their streams' song details are
    # unreliable. Sends the station code only. Real speakers only.
    radio_lookup: bool = True


@dataclass
class DisplayConfig:
    resolution: str = "1920x480"  # the 8.8" panel
    artwork: str = "on"  # on, off, or "start": shown for a while when a track starts
    artwork_seconds: float = 10.0  # how long, with "start"
    text_size: str = "normal"  # small, normal, large or xlarge
    typeface: str = "nunito"  # "dots" for dot-matrix, or a key of TYPEFACES
    theme: str = "turquoise"  # the starting colour scheme; Settings can change it
    # Fill whatever screen the display is on (a television), instead of drawing at the
    # panel resolution above. The starting value; Settings can change it.
    tv_mode: bool = False
    timezone: str = ""  # empty means the operating system timezone
    clock_24h: bool = True
    clock_show_date: bool = False
    brightness: float = 1.0
    night_brightness: float = 0.35
    night_start: str = "22:30"
    night_end: str = "07:00"
    inactivity_timeout: float = 30.0
    standby_timeout: float = 300.0
    standby_pauses_playback: bool = False
    # Minutes without playback or key presses before the screen goes off, and minutes
    # without key presses before it goes off during playback. 0 means never. The starting
    # values; Settings can change them.
    screen_off_idle: int = 30
    screen_off_playing: int = 0
    overlay_seconds: float = 2.0


@dataclass
class ScreenConfig:
    """Switching the screen itself off (screen.py). Both empty: the page goes black."""

    # The video output to switch off, as wlr-randr lists it, such as "HDMI-A-1".
    output: str = ""
    # The HDMI-CEC device a television is on, such as "/dev/cec0": the screen then goes
    # off and on with the television. Empty for a panel.
    cec_device: str = ""


@dataclass
class VolumeConfig:
    step: int = 1
    maximum: int = 60  # 0 disables the limit


@dataclass
class InputConfig:
    preset_hold_seconds: float = 2.0
    double_press_seconds: float = 0.3
    long_press_seconds: float = 1.0
    keys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_KEYS))
    # Linux input devices read directly by the server, by kernel name or path, for
    # example "vc4-hdmi-0" (HDMI-CEC TV remote) or "gpio_ir_recv" (infrared receiver).
    devices: list[str] = field(default_factory=list)
    # Overrides for remote buttons on those devices, e.g. KEY_RED = "favourites".
    device_keys: dict[str, str] = field(default_factory=dict)
    # Raw infrared receivers (decoded here, NEC remotes such as the Squeezebox remote),
    # for example "/dev/lirc0". Unknown buttons appear on /dev as IR_0x...; map them in
    # device_keys.
    ir_devices: list[str] = field(default_factory=list)
    # Only for squeezybox-inputs, which reads those devices for a server on another
    # machine: that server's address, such as "http://192.168.1.10:8080".
    server: str = ""


@dataclass
class Config:
    server: ServerConfig = field(default_factory=ServerConfig)
    sonos: SonosConfig = field(default_factory=SonosConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
    screen: ScreenConfig = field(default_factory=ScreenConfig)
    volume: VolumeConfig = field(default_factory=VolumeConfig)
    input: InputConfig = field(default_factory=InputConfig)
    state_path: Path = Path("state.json")

    def validate(self) -> None:
        if self.sonos.mode not in ("mock", "real"):
            raise ValueError(f"sonos.mode must be 'mock' or 'real', not {self.sonos.mode!r}")
        if self.display.resolution not in RESOLUTIONS:
            raise ValueError(f"display.resolution must be one of {sorted(RESOLUTIONS)}")
        for name, options in (
            ("artwork", ARTWORK),
            ("text_size", TEXT_SIZES),
            ("typeface", TYPEFACES),
        ):
            if getattr(self.display, name) not in options:
                raise ValueError(f"display.{name} must be one of {sorted(options)}")
        if self.display.theme not in THEMES:
            raise ValueError(f"display.theme must be one of {sorted(THEMES)}")
        if not 0 <= self.volume.maximum <= 100:
            raise ValueError("volume.maximum must be between 0 and 100")
        if not 1 <= self.volume.step <= 20:
            raise ValueError("volume.step must be between 1 and 20")
        for name in ("screen_off_idle", "screen_off_playing"):
            if getattr(self.display, name) < 0:
                raise ValueError(f"display.{name} must be 0 (never) or more minutes")
        for name in ("brightness", "night_brightness"):
            value = getattr(self.display, name)
            if not 0.05 <= value <= 1.0:
                raise ValueError(f"display.{name} must be between 0.05 and 1.0")


def _apply(section: Any, values: dict[str, Any], prefix: str) -> None:
    known = {f.name: f for f in fields(section)}
    for key, value in values.items():
        if key not in known:
            log.warning("Ignoring unknown config key %s.%s", prefix, key)
            continue
        current = getattr(section, key)
        if key in ("keys", "device_keys") and isinstance(value, dict):
            merged = dict(current)
            merged.update({str(k): str(v) for k, v in value.items()})
            value = merged
        elif isinstance(current, bool):
            value = bool(value)
        elif isinstance(current, float):
            value = float(value)
        elif isinstance(current, int):
            value = int(value)
        setattr(section, key, value)


def load_config(path: Path | None) -> Config:
    config = Config()
    if path is not None and path.exists():
        with path.open("rb") as handle:
            data = tomllib.load(handle)
        for section_name in ("server", "sonos", "display", "screen", "volume", "input"):
            if section_name in data:
                _apply(getattr(config, section_name), data[section_name], section_name)
        if "state_path" in data:
            config.state_path = Path(data["state_path"])
        log.info("Loaded configuration from %s", path)
    elif path is not None:
        log.info("No configuration file at %s; using defaults", path)
    config.validate()
    return config
