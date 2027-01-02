# Architecture and decisions

## Overview

```text
 keyboard (browser) ─┐
 /dev remote, knob ──┤                         ┌── MockBackend (simulated)
 infrared (M5) ──────┼─► actions ─► Controller ┤
 rotary encoder (M5) ┘      ▲          │       └── SocoBackend (real speakers)
                            │          ▼
                        WebSocket   snapshot ─► /display, /dev
```

* **One action vocabulary** (`inputs/actions.py`). Every input method produces the same
  actions, so the infrared remote and encoder will need only a translation layer.
* **The server owns all state** (`core.py`): selected room, view, menu stack, standby,
  overlays, timers. The browser display is a thin renderer of state snapshots, so the
  physical display, the `/dev` preview and an iPad always agree, and hardware inputs that
  arrive on the server need no browser involvement.
* **Backends behind one interface** (`sonos/backend.py`). The mock and SoCo backends are
  interchangeable; the controller never sees SoCo objects. Library items carry an opaque
  `ref` that only their backend interprets (for SoCo, the DIDL metadata), which is also
  what presets store.

## Modules

| Module | Responsibility |
|---|---|
| `config.py` | Hand-edited TOML configuration, validated at start. Never written. |
| `store.py` | Runtime state (room, presets, display mode, brightness, known speakers) as JSON. |
| `core.py` | Controller: action dispatch, timers, synchronisation, snapshots. |
| `navigation.py` | Menu stack with remembered cursors and lazy, paged loading. |
| `sonos/mock.py` | Simulated system: rooms, a group, Spotify Connect, radio, offline speaker. |
| `sonos/controller.py` | SoCo backend: playback, transport, group volume, queueing. |
| `sonos/discovery.py` | Read-only discovery and topology. |
| `sonos/library.py` | Library index, favourites and queue browsing. |
| `inputs/` | Actions, keyboard map, press/hold/double-press logic, hardware inputs. |
| `inputs/remote.py` | `squeezybox-inputs`: reads those inputs for a server on another device. |
| `api/` | FastAPI routes, WebSocket, origin checks, artwork proxy. |
| `static/` | Display and development pages, dot-matrix renderer, bundled font. |

## Decisions

**Display and server on separate devices.** The display is a web page and `/api/input`
takes button presses, so both can be on another device. `squeezybox-inputs` runs there,
with the same input classes as the server and only the standard library. Holds are timed on
that device. `/api/input` answers before the action is carried out, so a late answer means a
network fault, not a busy speaker. A press not sent within a second is discarded and nothing
is sent twice, so music never starts long after a button was pressed. Like the rest of the
server it has no password: anyone on the network can use it when `lan` is on.

**Polling now, events later.** SoCo's asyncio event support needs `aiohttp`, which is not
installed with SoCo, and event callbacks are blocked by the development machine's
firewall anyway. The controller polls the selected room every 3 seconds (about five small
UPnP requests) and after every action. The display interpolates elapsed time locally, so
progress is smooth between polls. Events can be added later to cut latency and traffic;
polling stays as the fallback.

**Discovery that survives a firewall.** SSDP first; then configured and remembered
addresses; then a read-only scan of port 1400 on the local network with a 2 second timeout
(SoCo's default 0.5 seconds missed speakers on Wi-Fi). Speakers found are remembered so
later starts skip the scan.

**Group volume with a limit.** Volume actions use the group's relative volume, preserving
each speaker's balance. The limit caps increases only; it never lowers a volume someone
else set.

**Play replaces, Add appends.** As on the original Squeezebox. Playing a track from an album
or playlist queues the whole container from that track.

**Presets follow Squeezebox Server 7.4.** Ten per controller, separate from favourites;
tap to play, hold to save the highlighted item or the current item. Saved presets record
which backend made them, so mock presets are not sent to real speakers.

**Artwork through a proxy.** The display only loads artwork from the server. The proxy
accepts discovered speaker addresses on port 1400 and configured HTTPS hosts, refuses
SVG, limits size and caches in memory. For library music, when `sonos.music_path` is set,
the cover comes from the music file itself, then a `cover.jpg` beside it, then the speaker,
then an online search (`musicfiles.py`, `api/lookup.py`).

**Menu trail.** When the trail of open lists does not fit, whole levels are dropped from its
start ("… / PEARL JAM / TEN"), because the end says where you are. Room is kept for the
widest "n OF n" so the trail stays still while scrolling.

**Moved files.** A Sonos queue keeps each file's address from when it was added. If the file
has moved, the speaker gives only its name, so the title and artist are worked out from that
and Now Playing says "File moved or missing". The queue is never changed automatically.

**Security model.** Localhost by default; `--lan` for the network. No login, which suits a
home appliance. State-changing requests must be same-origin (checked on POST and on the
WebSocket) and POST bodies must be JSON, which blocks cross-site form submissions.

**Rendering.** Sizes derive from one unit (a hundredth of the panel height). The stage
renders at the panel's exact resolution and is scaled to the window. Every screen
(Now Playing, menus, the volume overlay and messages) is one layout built from lines, each
with a text role (primary, secondary, tertiary, label) that is a fixed ratio of one base
size, the text size. The look (typeface, artwork, text size) only changes how lines are
drawn and which fit: a line is the same height in either typeface, and lines that do not
fit the height are left out, least important first. Dot-matrix text uses a bundled 5x7
font drawn on canvas with round dots, at the same capital height as the text; it is drawn
once per change. Long lines of either kind scroll by animating their margin
(`scroll.js`), which repaints only the line while it moves; a transform would make the
whole line one very wide layer, the suspected cause of lines going blank on the Pi (not
yet confirmed; the measurements below predate this). Glow is a single small `text-shadow`
or canvas shadow, drawn statically.

**TV mode.** A setting (Settings > TV mode, or `display.tv_mode`) separate from the panel
resolution: the stage takes the window's own size, so any layout fills a television of
any resolution. The panel resolution applies again when it is off. Screens narrower than
2.5:1 take `--u` from the width instead (as if the panel were 1920 x 480), with text at 0.55
of the panel's proportions (`TALL_TEXT`), which are meant for a panel 54 mm high and only
looked enlarged on a television, and a margin of 14 units. The room is used for larger artwork (140 units) at the top
beside the track's details, the album on its own line, each menu row's artist, an "Up next" list of the next three queue items above the progress
bar (when they fit; none with shuffle, as queue order is then not play order), and more
menu rows. The same Artwork, Text size and Typeface settings apply. The overlay keeps a
panel-shaped band across the middle.

Every full screen layout uses one frame, so nothing moves between them: artwork, top line
and text start in the same places on Now Playing and menus, with the selection bar in the
margin. A list without artwork shows the cover of what is playing. Lists start at the top:
the highlight moves down to the middle, then the list moves past it. With Artwork off the
text starts at the left everywhere; with "At track start" only the cover fades. A song's
artist is left out of a menu when it is the album's or the artist's own list.

**Display simulation.** A temporary evaluation aid (`docs/display-simulation.md`). Its
settings are runtime state changed by the `set_simulation` action, so the television, a
keyboard and a phone share them. The display page lays the stage out at the chosen
panel's native resolution and scales it to millimetres on the television; everything
else (enclosure, calibration, diagnostics, labels) is a separate layer in `simulate.js`.
With simulation off the display is unchanged. Display pages report their viewport,
screen and pixel ratio over the WebSocket, shown in `/api/diagnostics`.

**Fonts.** Nunito (SIL Open Font License), bundled, and the typefaces under trial in
`static/fonts` (all SIL Open Font Licence). The dot-matrix font is part of the
code, so no licence questions arise.

## Raspberry Pi performance (tested 29 December 2026)

Measured on the Pi 4 with the display's demo mode (`/static/display.html?demo=artwork&fps=20`)
in a 1920x515 Chromium window, drawn by the GPU (Broadcom V3D 4.2 through ANGLE):

| Mode | Uncapped frame rate | Normal (30 Hz TV) | Frames over 50ms | Whole-Pi CPU, normal |
|---|---|---|---|---|
| Artwork, long title scrolling | 60 (compositor limit), p99 17.9ms | 30, steady | 0 | about 4% |
| Classic dot-matrix, scrolling | 1,375 | 30, steady | 0 | about 5% |
| Menu | 59 (compositor limit) | 30, steady | 0 | about 2% |
| Clock | 59 (compositor limit) | 30, steady | 0 | about 2% |

The current glow and scrolling are well within the Pi's capacity.

**Chromium on the Pi needs `--password-store=basic`.** Without it, Chromium asks the
desktop keyring for a key at start-up; GNOME Keyring then shows an unlock dialog on the
screen and Chromium waits for it indefinitely (it never loads the page, and in headless
mode it fails silently). The kiosk launch command must include this flag.

## Screen power

`Controller.screen_on` is the one decision: off after Power (or a long press of the knob),
after the times set in Settings ("Screen off when idle", 30 minutes; "Screen off while
playing", never), or while a television is in standby. Track changes and a speaker that is
briefly lost leave it off; playback starting wakes it, unless the television is off.

While off, the page is black and draws nothing. `screen.py` adds two optional parts, set in
`[screen]`: `ScreenOutput` switches the video output off with `wlopm`, and `TvPower` asks
the television over HDMI-CEC whether it is on. It asks every 15 seconds while on, every 3 in
standby. Standby needs two answers; with no answer nothing changes, and a button press then
brings the picture back. Stopping the server switches the output on again.
The output also stays on until the display page on the same machine has been open for 10
seconds (`Controller.output_on`): Chromium opened with the output off comes up as a window
in part of the screen, as happened when the Pi started with the television in standby.

Measured on the Pi 4 (January 2027), 4K television in standby:

| | CPU, one core |
|---|---|
| Nothing playing, HDMI dropping (the average of a minute) | about 28% |
| The same, for 5 seconds after each drop | about 79% |
| Nothing playing, connection forced on | about 8% |
| Album playing, output on (includes a title scrolling) | about 17% |
| Album playing, output off | about 5% |

**Television standby and the fan.** The owner's television drops its HDMI connection every
12 to 18 seconds in standby, and the desktop rebuilds its screen each time: the file manager
alone does over half of the work. That started the fan, not the display page. The fix is
outside the app: `video=HDMI-A-1:D` in the Pi's boot settings, added by the owner with
`deployment/pi/setup-screen.sh tv`. CEC still works with it, and with the output off.

Not yet checked: turning the television on while the output is off, starting the Pi with the
television in standby, and whether the 8.8" panel's backlight goes off without a signal.

## Hardware assumptions (Milestone 5)

* **Infrared:** a 38kHz receiver on a GPIO pin, decoded by the kernel (`gpio-ir`) and read
  as an evdev device. Scancodes map to actions in configuration; number keys use
  `HoldDetector`.
* **Encoder:** read through the kernel `rotary-encoder` and `gpio-keys` overlays as evdev
  devices, through `RotaryDecoder` and `EncoderButton`. A single press waits about 300ms
  to rule out a double press.
* **Display:** Chromium in kiosk mode on `/display`, with `--password-store=basic`. Some bar panels are natively portrait
  and need rotating at the compositor or kernel level. Brightness is software dimming
  unless the panel supports DDC/CI.
* **Enclosure:** the knob sits beside the panel on the acrylic front; tinted acrylic hides
  the IPS panel's grey black level.
