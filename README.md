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

A television keeps its remote's volume buttons for itself, so on Now Playing that remote's Up
and Down change the volume. Left opens the menu.

Display simulation (candidate panels at physical size on a television): Shift + 1 to 4,
Shift + A, C, H, L, S, E, K, I, and `?`. See `docs/display-simulation.md`.

## Testing

```sh
uv run pytest
uv run ruff check src tests
uv run ruff format src tests
```

Tests use simulated speakers and never touch the network.

## Deploying to the Raspberry Pi

```sh
mise run deploy
```

This runs the tests and ruff, copies the app to `~/squeezybox` on the Pi, restarts the
service and checks it is serving. Open pages reload themselves. It deploys the working
tree, including uncommitted changes, and leaves the Pi's `config.toml` and `state.json`
alone. Without mise, `deployment/tv-test.sh update` does the same but skips the checks.

It needs the SSH key `~/.ssh/squeezybox_pi`; set `SQUEEZYBOX_PI` (`user@address`) or
`SQUEEZYBOX_KEY` to use another Pi or key. On a new Pi, run `deployment/tv-test.sh deploy`
and then `mise run pi:install` once.

### Screen power

Power on a remote switches the screen off; any button brings it back. Settings has the times
after which it goes off by itself, when idle and during playback. To switch the video output
off too, rather than only going black, and to follow a television, add to `config.toml` on
the Pi (a new Pi has this already):

```toml
[screen]
output = "HDMI-A-1"
cec_device = "/dev/cec0"   # television only
```

On a television, also run this once on the Pi. It stops a television in standby from waking
the desktop, and the fan, every few seconds; `undo` takes it out again:

```sh
sudo ~/squeezybox/bin/setup-screen.sh tv
```

`mise run pi:check-screen` reports anything still missing.

### Remote control on a different device

If the display and the remote's receiver are on another device, run the input program there
and the server stays where it is. It needs Python 3.13 and the `src` folder, but no packages:

```sh
PYTHONPATH=src python3 -m squeezybox.inputs --config config.toml
```

That device's `config.toml` names the server and the receivers (see `[input]` in
`config.example.toml`), and the server needs `lan = true`. Do not name the same receiver in
the server's own configuration. There is no installer for this yet: see
`docs/desktop-free.md`.

## mise tasks

Run `mise trust` once in this folder, then `mise tasks` lists them all:

| Task | What it does |
|---|---|
| `mise run dev` / `dev:real` | Run here with simulated / real speakers |
| `mise run check` | Tests, lint and formatting check |
| `mise run test`, `lint`, `format` | Each on its own (`format` rewrites files) |
| `mise run requirements` | Regenerate the Pi's pinned dependencies from `uv.lock` |
| `mise run deploy` | Check, deploy, restart and verify |
| `mise run pi:status`, `pi:logs`, `pi:restart` | Look after the service on the Pi |
| `mise run pi:tunnel` | Open the Pi's `/dev` page here, at http://localhost:8090/dev |
| `mise run pi:install`, `pi:uninstall` | Start with the Pi's desktop, or stop doing so |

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
