# Project brief: Squeezybox, a Squeezebox-inspired Sonos controller

## 1. Project objective

Develop a self-hosted, Squeezebox-inspired music controller for my existing Sonos system.

The original inspiration is the Slim Devices Squeezebox Classic (SB3), which my wife particularly enjoyed using. I want to capture its simplicity, physical remote control, attractive fluorescent display, straightforward music browsing and permanently visible clock.

The finished product will be housed in a handmade chestnut timber enclosure with a black acrylic front panel, a wide colour display and a single brushed aluminium rotary volume control.

Initially, this is a **software-only development project**. All physical hardware interactions should be simulated using keyboard input and browser controls.

The first objective is to produce a working prototype that communicates with my real Sonos system and can be viewed through a browser.

The project is called **Squeezybox**. Use `squeezybox` for the repository and the Python package.

## 2. Existing infrastructure

| Component | Details |
|---|---|
| Development machine | Omarchy (Arch Linux) |
| Deployment target | Raspberry Pi 4 Model B, 8GB |
| Architecture | ARM64 |
| Operating system | Debian 13 Trixie |
| Hostname | `raspberrypi` |
| Reserved IP address | `192.168.5.73` |
| SSH username | `stuart` |
| Network | Eero Wi-Fi |
| Storage | WD Blue 250GB SATA SSD |
| Music directory on Pi | `/mnt/ssd/Music` |
| Sonos network share | `\\192.168.5.73\Music` |
| Music formats | MP3 and FLAC |
| Timezone | Europe/London |

The Raspberry Pi is already configured as a music server. Samba is installed and working, and Sonos can access the music library.

There are also existing services for Autodarts and Argon ONE fan management.

**Do not modify existing services, Samba configuration, music files, GPIO settings or operating system configuration during development.**

Develop locally first. Do not deploy to the Raspberry Pi until explicitly instructed.

**Exception: performance smoke test.** During Milestone 1, a browser-only performance check on the Pi is permitted, because glow effects and smooth scrolling may perform poorly in Chromium on a Pi 4 and this should be discovered early. Conditions:

- Ask me for permission each time before connecting to the Pi.
- Copy files only to a temporary directory in the home folder, and remove it afterwards.
- Run in the foreground only. Do not install packages, create services or change any system or Samba configuration.

### Development machine notes

Omarchy enables `ufw` with incoming connections denied by default. This affects Sonos integration in development:

- SoCo event subscriptions require the speakers to make HTTP callbacks to this machine, and will silently fail unless the event listener port is allowed from the local network.
- SSDP discovery replies may be dropped.

Do not change firewall rules automatically. Detect and report the situation on the `/dev` page, fall back to polling and manual speaker IPs, and document the `ufw` rule I can add myself if I choose to.

## 3. Technology stack

Preferred implementation:

- Python 3.13 (the version shipped with Debian 13). Set `requires-python` accordingly.
- FastAPI.
- Uvicorn.
- SoCo for direct local Sonos communication, using its asyncio event support (`soco.events_asyncio`) where practical.
- WebSockets for real-time state updates.
- HTML5, CSS and JavaScript for the display.
- A Python virtual environment.
- Pytest for automated testing.
- Ruff for Python linting and formatting.

Prefer a lightweight implementation with minimal dependencies.

Avoid unnecessary infrastructure, external cloud services, authentication subscriptions and heavyweight frontend frameworks.

Use locally hosted fonts and assets wherever possible. Fonts must have a licence that permits bundling (for example the SIL Open Font License), or be created for the project.

Relevant documentation:

- [SoCo documentation](https://docs.python-soco.com/)
- [SoCo GitHub repository](https://github.com/SoCo/SoCo)
- [FastAPI](https://fastapi.tiangolo.com/)

Verify library APIs against the installed versions before implementing them.

## 4. Architecture

Keep the following responsibilities separate:

- Sonos discovery and communication.
- Playback and application state.
- Music library browsing.
- Input handling.
- Display rendering.
- Configuration and persistence.
- Hardware-specific integrations.
- Simulated Sonos implementation for development.

Use an architecture broadly similar to:

```text
squeezybox/
├── README.md
├── AGENTS.md
├── CLAUDE.md
├── pyproject.toml
├── config.example.toml
├── docs/
│   ├── project-spec.md
│   └── mock-up.png
├── src/
│   └── squeezybox/
│       ├── main.py
│       ├── config.py
│       ├── state.py
│       ├── api/
│       ├── sonos/
│       │   ├── discovery.py
│       │   ├── controller.py
│       │   ├── library.py
│       │   └── mock.py
│       ├── inputs/
│       │   ├── actions.py
│       │   ├── keyboard.py
│       │   ├── infrared.py
│       │   └── encoder.py
│       ├── display/
│       └── static/
├── tests/
└── deployment/
```

Adapt this structure where justified.

Keep the application state independent of the particular display and input mechanism.

Implement a common action dispatcher so keyboard commands, infrared remote buttons, browser controls and physical rotary encoder events eventually use the same application logic.

### Configuration and runtime state

Keep two clearly separated stores:

- **Configuration** (`config.toml`): settings edited by hand, such as host, port, display resolution, timeouts, brightness schedule, volume limits and key bindings.
- **Runtime state** (a small JSON file or SQLite database, whichever is simpler): values changed through the interface, such as the selected room, presets and the last display mode.

The application must never rewrite `config.toml`.

## 5. Sonos integration

Use SoCo to communicate directly with the Sonos devices on the local network.

The application must support:

### Discovery

- Discover available Sonos speakers.
- Display room names and IP addresses.
- Identify existing speaker groups.
- Identify group coordinators.
- Allow selection of a preferred room.
- Remember the selected room between restarts.
- Allow manual speaker IP configuration when automatic discovery fails.

Do not hardcode speaker names or assume the Raspberry Pi's IP address is a speaker address.

### Playback

- Play.
- Pause.
- Next track.
- Previous track. Follow the usual convention: restart the current track if more than about three seconds have elapsed, otherwise go to the previous track.
- Volume adjustment.
- Mute.
- Shuffle and repeat, where supported.
- Seek, where supported.
- Display the current playback queue.

Handle the distinction between individual speakers and group coordinators correctly. Transport commands go to the group coordinator.

### Volume

- When the selected room is part of a group, volume controls adjust **group volume**, preserving each speaker's relative level, as the main slider in the Sonos app does.
- Mute applies to the group.
- A maximum volume limit is enabled by default (suggested default: 60 out of 100) and is configurable. Volume changes from this controller must never exceed it. Do not alter volume set by other controllers.

### Current track information

Retrieve and display:

- Track title.
- Artist.
- Album.
- Album artwork.
- Track duration.
- Elapsed time.
- Playback progress.
- Playback state.
- Current volume.
- Selected room.
- Current source, where identifiable.

Handle missing metadata gracefully, particularly with radio and streaming services.

When playing via Spotify Connect, radio or line-in, the queue is often not visible and seek or previous track may be unavailable. Detect this and hide or disable controls that would not work, rather than showing controls that do nothing.

### Synchronisation

The controller must reflect playback changes initiated using other devices, including the Sonos app and Spotify Connect.

Use event subscriptions where practical, supplemented by periodic reconciliation polling. Polling alone must be sufficient for correct (if slower) operation, because event callbacks may be blocked by a firewall.

Avoid unnecessarily frequent network requests.

Update elapsed playback time locally between synchronisation events.

Ensure blocking SoCo operations do not block the FastAPI event loop.

### Music browsing

Eventually support browsing:

- Artists.
- Albums.
- Tracks.
- Genres.
- Playlists.
- Sonos favourites.
- Radio stations available through favourites.
- Current playback queue.

Use the existing Sonos music library index initially.

Support pagination and caching where appropriate.

Do not build a separate music indexing system unless a demonstrated limitation requires it.

Search is out of scope for now. It may be considered later.

### Selecting music

Follow the original Squeezebox model of separate Play and Add actions:

- **Play** (Enter on the keyboard): replace the queue with the selected item and start playing immediately. Selecting a track from within an album or playlist queues the whole album or playlist and starts at that track.
- **Add** (`A` on the keyboard): append the selected item to the end of the queue without interrupting playback.
- **Into** (right arrow): open a container such as an artist, album, genre or playlist. On a single track it does nothing.
- Show a brief confirmation on the display after Play or Add, for example "Playing Kind of Blue" or "Added to queue".

### Artwork

- Fetch all artwork through the backend, which caches it and serves it to the display. The browser never fetches artwork directly from third parties.
- Allowed sources: discovered Sonos speaker addresses (for example `http://<speaker>:1400/getaa?...`), plus a configurable allowlist of external artwork hosts used by streaming services.
- Reject other hosts, enforce size and content-type limits, and use timeouts.

### Safety during development

- Discovery and initial connection must be read-only.
- Never automatically start playback.
- Never automatically change volume.
- Never automatically alter room grouping.
- Never automatically clear or replace a queue.
- Playback changes must be initiated explicitly by the user.
- Automated tests must use mocked speakers by default.

## 6. Display specification

The primary target display is an ultra-wide 12.6-inch IPS panel.

| Property | Specification |
|---|---|
| Resolution | 1920 × 515 |
| Orientation | Landscape |
| Approximate visible width | 309mm |
| Approximate visible height | 83mm |
| Input | HDMI |
| Touchscreen | Not required |

Also support these alternative resolutions:

- 1920 × 480 (8.8-inch).
- 1480 × 320 (11.9-inch).
- 1280 × 400 (7.9-inch).

The interface should scale proportionally to accommodate different browser sizes while preserving the selected physical display aspect ratio.

Provide a development preview that allows switching between target resolutions.

The final display must support fullscreen kiosk operation with no browser chrome, visible mouse pointer or scrollbars.

Brightness control is implemented in software (dimming the rendered output). HDMI panels rarely expose backlight control, so do not assume hardware brightness is available.

## 7. Visual design

This is an important part of the project.

The interface should look like a dedicated, premium hi-fi appliance inspired by the original Squeezebox Classic.

### Visual reference

`docs/mock-up.png` shows the intended look, with the 8.8-inch and 12.6-inch versions each showing Now Playing and the standby clock.

The mock-up is authoritative for:

- The overall Now Playing layout: square artwork on the left, large title, smaller artist, thin progress bar.
- The typography split (see below).
- The clock style: large, centred, 24-hour with a leading zero, nothing else on screen.
- The amount of glow: bright text with very little bloom.

The mock-up is not authoritative for:

- The compact (8.8-inch) proportions, which are wrong in the image. A 1920 × 480 panel is 4:1.
- The exact content of each mode, which is defined in Section 8.
- The timber, which looks like oak rather than chestnut.

### Visual language

- Deep black background.
- Luminous turquoise or blue-green typography.
- Restrained fluorescent glow.
- High contrast.
- Large, easily readable text.
- Minimal visual clutter.
- Smooth horizontal scrolling for long track titles.
- Subtle transitions.
- Generous spacing.

### Typography

- **Dot-matrix** typeface (round dots) for the standby clock and Mode A (Classic).
- **Smooth rounded sans-serif** for Mode B (Album artwork), Mode C (Minimal), menus and overlays.

Suggested starting palette:

| Element | Colour |
|---|---|
| Background | `#000000` |
| Primary text | `#83FFFA` |
| Secondary text | `#55C9C5` |
| Muted text | `#317E7B` |
| Progress track | `#183A3A` |
| Active progress | `#70FFF4` |

Expect the panel to sit behind tinted acrylic (see Section 11), so colours and brightness must be adjustable and may need to be brighter than they look on a desktop monitor.

Keep glow effects cheap to render: they must not cause dropped frames during scrolling on a Raspberry Pi 4.

Avoid:

- Dashboard cards.
- Rounded web application panels.
- Decorative gradients.
- Excessive icons.
- Large permanent playback buttons on the display.
- Navigation sidebars.
- Modern SaaS application styling.
- Unnecessary animations.

The application should feel like dedicated consumer audio equipment.

The artwork should retain its original colours.

## 8. Display modes

Implement selectable display modes.

### Mode A: Classic Squeezebox

Recreate the character of the original two-line fluorescent display.

- Large track title.
- Artist and album information.
- Dot-matrix styling.
- Optional playback progress.
- Smooth scrolling when text exceeds available width.
- No artwork.

### Mode B: Album artwork

This should be the default playback screen. Follow the mock-up's layout, adding the extra details quietly.

- Square album artwork on the left, approximately 440 × 440 pixels at 1920 × 515.
- Large track title.
- Smaller artist name.
- Thin horizontal playback progress indicator.
- Elapsed time.
- In muted text: album name, remaining time and a small playback status mark.

Use the remaining horizontal space efficiently, preferring larger title text over additional information.

### Mode C: Minimal

- Large track title.
- Artist name.
- Minimal playback information.
- Optional small album artwork.

### Mode D: Standby clock

The clock is an essential feature.

- Large, centred, blue-green fluorescent dot-matrix digits.
- Default 24-hour time format with a leading zero.
- Optional date and day.
- Configurable brightness.
- Configurable night-time dimming.
- No unnecessary controls or application information.

The clock should appear when the controller is placed into standby, or when playback has been stopped for a configurable period.

Standby must leave the Raspberry Pi, Samba and music server running.

The distinction between putting the display into standby and pausing Sonos playback must be configurable.

Waking from standby:

- If playback starts from another controller (for example the Sonos app), wake to Now Playing.
- Any key press wakes the display **and** performs its action, so pressing a preset or play/pause from standby works first time. The exceptions are navigation keys (arrows, Enter, Escape), which only wake the display.

### Mode E: Volume overlay

When the volume changes:

- Temporarily replace or overlay the playback display.
- Show the current volume numerically.
- Show a horizontal segmented volume indicator.
- Return automatically to the previous display after approximately two seconds.

The same overlay style is used for brief confirmations such as "Added to queue" or "Preset 3 saved".

## 9. Navigation

The interface must be fully usable without a mouse or touchscreen.

The proposed main menu is:

- Now Playing
- Music Library
  - Artists
  - Albums
  - Genres
  - Tracks
  - Playlists
- Favourites
- Radio
- Queue
- Presets
- Rooms
- Settings

Keep navigation predictable and shallow.

Remember the previous menu position when returning from a submenu.

Provide a visible selection indicator suitable for viewing from across a room.

Include a configurable inactivity timeout that returns the user to Now Playing. The standby timeout (Section 8) applies after that, from Now Playing.

## 10. Keyboard controls

Use keyboard controls to simulate the existing Squeezebox infrared remote.

| Key | Action |
|---|---|
| Space | Play/pause |
| Enter | Play selected item (replace queue and play) |
| `A` | Add selected item to queue |
| Right arrow | Into (open selected container) |
| Left arrow | Back |
| Up arrow | Previous menu item |
| Down arrow | Next menu item |
| `+` / `=` | Volume up |
| `-` | Volume down |
| `M` | Mute |
| `N` | Next track |
| `P` | Previous track |
| `H` | Home |
| `B` | Browse library |
| `F` | Favourites |
| `Q` | Queue |
| `R` | Room selection |
| `D` | Change display mode |
| `C` | Clock/standby |
| `I` | Now Playing |
| `1` to `9`, `0` | Presets 1 to 10 (see below) |
| Escape | Back |

Make mappings configurable.

Support keyboard repeat for volume and menu navigation.

### Presets

Based on the original Squeezebox behaviour (Squeezebox Server 7.4 and later):

- There are 10 presets, on keys `1` to `9` and `0` (preset 10). They belong to this controller and are separate from Sonos favourites.
- A preset can hold a track, album, artist, playlist, Sonos favourite or radio station.
- **Short press** plays the preset, with the same behaviour as Play (replace the queue and play).
- **Hold for about two seconds** saves a preset: the highlighted item if a menu is showing, otherwise the item currently playing. The original hold of about four seconds was too long.
- Saving overwrites any existing preset in that slot, with an on-screen confirmation.
- Number keys mean presets everywhere. They never jump within menus, avoiding the original's confusing context-dependent behaviour.
- Pressing an empty preset shows "Preset 4 is empty" briefly.
- Presets can be viewed from the Presets menu and on the `/dev` page, fixing the original's lack of any way to see them.
- If a saved item cannot be played (for example a radio station that is offline), show a short message rather than failing silently.

## 11. Future physical hardware

The following hardware is planned but should not be required for initial development.

### Infrared remote

- Original Slim Devices Squeezebox Classic infrared remote.
- External 38kHz infrared receiver connected to Raspberry Pi GPIO.
- Linux infrared subsystem for decoding.
- Configurable mapping between remote codes and application actions, including Play and Add.
- Support short press and long hold on number keys.
- Ability to learn and inspect remote codes during setup.

### Rotary volume control

A single physical brushed aluminium rotary encoder with an integrated push switch.

| Interaction | Action |
|---|---|
| Rotate clockwise | Volume up |
| Rotate anticlockwise | Volume down |
| Single press | Play/pause |
| Double press | Next track |
| Long press | Display standby |

Distinguishing a double press means a single press is acted on only after a short window (about 300ms). Keep this window configurable.

### Display and enclosure

- The rotary control sits on the black acrylic front, to the right of the display. The acrylic panel (and enclosure) is therefore wider than the display's 309mm visible width by the width of the knob plus margins.
- To make the display blend into the black front as in the mock-up, the panel will need smoked or tinted acrylic in front of it. IPS panels show dark grey rather than true black, which would otherwise outline the screen in a dark room.
- Several ultra-wide bar displays are natively portrait and need rotating at the compositor or kernel level. Check this when the panel arrives.

### Ambient light

Potential future ambient light sensor for automatic brightness adjustment.

Provide appropriate interfaces for these integrations, but do not install hardware-specific dependencies or access GPIO during local development.

## 12. Development interface

Provide two separate browser-accessible views.

### `/display`

The actual appliance display.

- Fullscreen capable.
- No development controls.
- Suitable for eventual HDMI kiosk use.

### `/dev`

A development and testing interface containing:

- Live preview of the appliance display.
- Virtual remote control, including Play, Add and press-and-hold for presets.
- Display resolution selector.
- Display mode selector.
- Speaker selection.
- Mock/real connection status.
- Current metadata.
- Connection diagnostics, including whether event subscriptions are working or polling is in use.
- Preset list.
- Simulated volume knob.
- Simulated remote actions.
- Brightness preview.

The development interface should make it easy to test the product from a desktop browser or iPad.

Keep development controls separate from the final appliance interface.

## 13. Mock mode

Implement a fully functional mock Sonos backend.

It must work without any Sonos equipment or network connectivity.

Include representative sample metadata (artist, track, album) such as:

- Miles Davis, "So What", *Kind of Blue*.
- Pearl Jam, "Black", *Ten*.
- Bruce Springsteen, "Thunder Road", *Born to Run*.
- Massive Attack, "Teardrop", *Mezzanine*.
- Dire Straits, "Brothers in Arms", *Brothers in Arms*.
- Chet Baker, "My Funny Valentine", *Chet Baker Sings*.

Include locally generated placeholder artwork. Do not use real album artwork.

Simulate:

- Playback progression.
- Play/pause.
- Track changes.
- Volume.
- Queue.
- Multiple rooms.
- Grouped speakers.
- Missing artwork.
- Radio playback.
- Spotify Connect playback (no visible queue, no seek).
- Long artist and track names.
- Disconnected speakers.

Use an explicit configuration setting to switch between real and simulated devices. Clearly indicate mock mode on the development page.

## 14. Configuration and security

Centralise configuration.

Include configurable values for:

- Server host and port.
- Preferred Sonos room.
- Manual speaker IP addresses.
- Discovery timeout.
- Display resolution.
- Display mode.
- Timezone (defaulting to the operating system timezone).
- Inactivity timeout.
- Standby timeout.
- Brightness.
- Night-time brightness schedule.
- Volume step.
- Maximum volume (enabled by default).
- Artwork host allowlist.
- Remote key bindings.

Use port `8080` by default.

Bind to localhost by default. Provide a single explicit switch (a config value and a `--lan` command-line flag) to listen on the local network, which is needed for testing from an iPad and for the final appliance.

Do not expose the application to the public internet. There is no user authentication: anyone on the home network can control playback, which is acceptable for a home appliance.

Protect state-changing endpoints from unintended cross-origin requests. Validate inputs and restrict artwork retrieval to trusted sources (see Section 5).

## 15. Development milestones

Work incrementally, keeping the application runnable after each milestone.

### Milestone 1: Working visual prototype

- Initialise the project.
- Implement the mock backend.
- Implement the display renderer.
- Implement the album artwork display (Mode B).
- Implement the classic display (Mode A) and minimal display (Mode C).
- Implement the standby clock (Mode D).
- Implement the volume overlay (Mode E).
- Implement keyboard interaction.
- Implement menu navigation against the mock library, including Play, Add and presets, so usability can be judged early.
- Implement the development preview.
- Make the application accessible through a browser.
- With my permission, run the Pi performance smoke test (Section 2).

Prioritise producing something visually convincing that I can interact with.

### Milestone 2: Live Sonos integration

- Discover real speakers.
- Select an active room.
- Display live playback information.
- Retrieve album artwork.
- Keep the interface synchronised with external controllers.
- Implement explicit playback and volume controls.

### Milestone 3: Music navigation

- Browse the real music library.
- Implement selection and playback.
- Implement queue management.
- Implement favourites and numeric presets.
- Implement room selection and grouping.

### Milestone 4: Refinement

- Improve typography and animation.
- Optimise performance.
- Test different resolutions.
- Improve handling of network interruptions.
- Persist settings.
- Test operation from an iPad.
- Test long-running stability.

### Milestone 5: Hardware integration

Deferred until the physical components are available.

- Raspberry Pi deployment.
- Infrared remote.
- Rotary encoder.
- Physical display, including orientation.
- Automatic startup using systemd.
- Chromium kiosk mode.
- Brightness adjustment.

## 16. Engineering expectations

- Use Git for version control, with `main` as the default branch.
- Inspect the existing working directory before creating files.
- Keep changes focused and maintainable.
- Use type hints where appropriate.
- Include meaningful logging.
- Handle network and device failures gracefully.
- Write automated tests for application state, navigation, playback actions, presets and mock behaviour.
- Avoid blocking the application while discovering speakers or retrieving artwork.
- Cache artwork appropriately.
- Ensure the application can recover from speaker or network restarts without restarting the server.
- Include straightforward setup, execution and testing instructions.
- Document architectural decisions and future hardware assumptions.
- Provide a simple command for starting the development application.

Create and maintain an `AGENTS.md` file containing the relevant project requirements so future development sessions retain context. Also create a `CLAUDE.md` containing only the line `@AGENTS.md`, so Claude Code loads the same file.

## 17. Initial execution instructions

Begin by inspecting the development environment and briefly proposing the architecture.

Then proceed directly with **Milestone 1**.

Do not stop after creating a project skeleton or implementation plan. Produce a working, interactive prototype and run its tests.

Where sensible, continue into Milestone 2, beginning with read-only Sonos discovery.

Do not require physical hardware to complete the initial development.

At the end of the session provide:

- A summary of what was implemented.
- Commands to start the application.
- Browser URLs.
- Test results.
- Any outstanding issues.
- Recommended next steps.

The measure of success is that someone unfamiliar with the software can sit down, browse their music, select something to play and control the volume without needing instructions or a mobile phone.
