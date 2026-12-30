# Squeezybox

A Squeezebox-inspired controller and display for a Sonos system: a wide fluorescent-style
screen, an infrared remote, one volume knob and a standby clock. It talks to the speakers
directly on the local network using [SoCo](https://docs.python-soco.com/); no cloud
services or accounts.

See [docs/project-spec.md](docs/project-spec.md) for the full brief and
[docs/architecture.md](docs/architecture.md) for design decisions.

## Setup

Requires Python 3.13 or newer and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
cp config.example.toml config.toml   # optional; defaults are fine for mock mode
```

## Running

```sh
uv run squeezybox              # simulated speakers (default)
uv run squeezybox --real       # your Sonos system
uv run squeezybox --real --lan # also reachable from other devices, e.g. an iPad
```

Then open:

| URL | What it is |
|---|---|
| http://localhost:8080/dev | Development page: preview, virtual remote, knob, diagnostics |
| http://localhost:8080/display | The appliance display itself (press F11 for fullscreen) |

With `--lan`, replace `localhost` with this machine's address.

Other options: `--port`, `--config`, `--mock`, `--debug`.

## Keyboard (simulating the remote)

| Key | Action | Key | Action |
|---|---|---|---|
| Space | Play/pause | `N` / `P` | Next / previous track |
| Enter | Play selected item (replaces queue) | `A` | Add selected item to queue |
| Right | Open | Left, Escape | Back |
| Up / Down | Move | `+` `=` / `-` | Volume up / down |
| `M` | Mute | `H` | Home menu |
| `B` | Music library | `F` | Favourites |
| `Q` | Queue | `R` | Rooms |
| `D` | Change display mode | `C` | Standby clock |
| `I` | Now Playing | `1` to `9`, `0` | Tap: play preset. Hold 2s: save preset |

Display simulation (candidate panels at physical size on a television): Shift + 1 to 4,
Shift + A, C, H, L, S, E, K, I, and `?`. See `docs/display-simulation.md`.

## Testing

```sh
uv run pytest
uv run ruff check src tests
uv run ruff format src tests
```

Tests use simulated speakers and never touch the network.

## Finding speakers

Discovery is read-only. It tries SSDP multicast first, then any remembered or configured
addresses, then a scan of the local network for port 1400.

On Omarchy, `ufw` blocks incoming traffic by default, which drops SSDP replies, so the
first start falls back to the network scan (about 15 seconds). Speakers found are
remembered in `state.json`, so later starts are quick. To let SSDP work, you could allow
the speakers' replies, which come from UDP port 1900 on your LAN:

```sh
sudo ufw allow proto udp from 192.168.4.0/22 port 1900 comment "Sonos SSDP replies"
```

This is optional; Squeezybox never changes firewall rules itself.

## Safety

Starting Squeezybox never starts playback, changes volume, regroups rooms or alters the
queue. Those happen only when you press something. Volume changes from Squeezybox never
exceed `volume.maximum` (60 by default).
