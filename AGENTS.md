# Squeezybox: notes for coding agents

A Squeezebox-inspired controller for the owner's Sonos system, to run on a Raspberry Pi 4
with an ultra-wide display, an infrared remote and one volume knob. Full brief:
`docs/project-spec.md`. Design decisions: `docs/architecture.md`. Visual reference:
`docs/mock-up.png`.

## Status

* Milestone 1 (visual prototype on mock speakers): done.
* Milestone 2 (live Sonos): done. Discovery, live playback display, artwork, polling
  sync, transport and volume controls all verified on the real speaker (December 2026).
* Milestone 3 (library browsing and play): done except room grouping, which is not
  implemented (only one speaker so far). Playing library items and favourites, adding to
  the queue and presets were verified on the real speaker on 30 December 2026.
* Milestone 4: the Pi ran as an appliance for over 24 hours without issue (30 December
  2026). Not yet checked: network interruptions, iPad, other resolutions.
* Milestone 5: Pi deployment, HDMI-CEC and infrared input done. Waiting on hardware:
  rotary encoder (`inputs/encoder.py` is a plan only), the real panel and its rotation,
  hardware brightness.
* Missing album artwork is looked up online (`api/lookup.py`: MusicBrainz and Cover Art
  Archive, then iTunes), cached in `artwork-cache` beside `state.json`. Real speakers only.
* With `sonos.music_path` set, covers come first from the music files (embedded, then
  `cover.jpg`; `musicfiles.py`, read only), as the speaker can return 404 for every
  cover at once (1 January 2027): it seems to lose the name `raspberrypi`, which the
  router's DNS does not know. The same covers worked by the Pi's address, and by name again
  minutes later, so the files and Samba are fine. A queue entry whose file has moved has
  only a file name: its title and artist are worked out from that, with "File moved or
  missing" in place of the album.
* Artists' albums and "All" lists are in release order: years and disc numbers come from
  the music files' tags (`sonos.music_path`, read only; `albumdates.py`), falling back to
  MusicBrainz release years. Sonos sends neither and sorts those lists by title.
  Artists and their "All" lists have no artwork from Sonos, so they show a 2 x 2 grid of
  the artist's first four covers (`LibraryItem.covers`), repeated if fewer, or the one
  cover full size. "All" is left out for an artist with one
  album, if it holds the same number of tracks.
* Radio: radio favourites, then TuneIn browsed through the speaker's own TuneIn service
  (no sign-in; folders are `tunein:<id>`, stations play by `x-sonosapi-stream:` address).
  Sonos Radio needs the Sonos app's account link, so its favourites are not playable.
  Bauer stations (Absolute, KISS, Magic, Hits Radio...) get their song from Bauer's own
  service (`sonos/nowplaying.py`, `sonos.radio_lookup`), shown only between its logged
  start and end: their streams' text is "Title - Artist", often stale, or advert markers.
  Other stations: advert markers ("AD 6", `ADVERT` in `core.py`) and Sonos status codes
  while connecting ("ZPSTR_BUFFERING", `STREAM_STATUS`) are hidden. Bauer's logging can
  stop for hours (30 December 2026: no Absolute songs after 15:59); only the station shows.
* Event subscriptions (`soco.events_asyncio`, needs `aiohttp`) are not yet used.
* Display simulation (temporary, December 2026): the television shows the chosen 8.8"
  panel (1920 x 480; the other candidates were dropped) at physical size, optionally in
  an enclosure mock-up. Settings in `simulation.py` (saved in `state.json`); drawing in
  `static/js/simulate.js`. Off by default; Shift + 1 (on) and Shift + 4 (off) or the
  `/dev` Display panel ("Television shows"). See
  `docs/display-simulation.md`. The Pi's `config.toml` has `[server] lan = true` for it.
* Splitting the display from the server (`docs/desktop-free.md`): `squeezybox-inputs`
  (`inputs/remote.py`, standard library only) sends a remote device's buttons to
  `/api/input`. Presses that cannot be sent within a second are discarded, never queued or
  retried; keep it that way. Not yet run on hardware; no install role yet.
* Display redesign planned: see `docs/follow-ups.md`.

## Commands

```sh
uv sync
uv run squeezybox            # mock speakers, http://localhost:8080/dev
uv run squeezybox --real     # real speakers
uv run pytest
uv run ruff check src tests && uv run ruff format src tests
mise run check               # tests, lint and formatting check
mise run deploy              # check, deploy to the Pi, restart and verify
```

Other tasks are in `mise.toml`; the Pi ones call `deployment/tv-test.sh`.

## Rules that must not be broken

* Never modify the Raspberry Pi's services, Samba, music files, GPIO or OS configuration.
  Do not deploy to the Pi unless the owner explicitly asks. A browser-only performance test
  on the Pi is allowed during Milestone 1 only with the owner's permission each time.
* Never automatically start playback, change volume, regroup rooms, or clear or replace a
  queue. Discovery and initial connection are read-only. Changes only follow a user action.
* Tests use the mock backend and must never touch the network.
* Do not change firewall rules; report and document instead.
* Do not hardcode speaker names or addresses.
* Speak British English in user-facing text. No long dashes.

## Design rules

* All inputs produce actions from `inputs/actions.py`; all logic lives in `core.py`.
  The browser renders snapshots and holds no application logic.
* Backends implement `sonos/backend.py`. Blocking SoCo calls run in `asyncio.to_thread`.
* `config.toml` is hand-edited only; runtime changes go to `store.py`.
* Colours come from the schemes in `config.THEMES` (Settings > Colour; turquoise by
  default). Never hard-code a colour in the display: use the CSS variables, `--glow-rgb`
  or `COLORS` in `display.js`.
* Visual style: black background, turquoise text by default (`#83FFFA`, `#55C9C5`, `#317E7B`),
  restrained glow, no cards, rounded panels, gradients, sidebars or permanent buttons on
  the display. Dot-matrix type for the clock; elsewhere the Typeface setting (Nunito by
  default).
* Sizes in display CSS use `--u` (a hundredth of the panel height), directly or through
  the role sizes (`--fs-primary` and so on) that `display.js` sets from it.
* Keep glow and animation cheap enough for Chromium on a Raspberry Pi 4.

## Key behaviour

* Enter plays the selected item (replacing the queue); `A` adds it; Right opens. On a
  remote, OK acts on release: a tap plays, holding it for a second adds. Play on
  Now Playing resumes. Holding Back (Left) for a second goes home. Lists wrap round.
* Presets: keys 1 to 9 and 0 (preset 10). Tap plays; hold 2 seconds saves the highlighted
  item, or the current item from Now Playing ("Keep holding to save preset N" shows after
  0.6 seconds). Without a long press: Add on a slot in Home > Presets saves what is playing.
* Infrared: a button counts as released after 0.4 seconds without a frame, as the old
  Squeezebox remote misses repeat frames during a hold.
* Rooms are mentioned on the display (status line, messages, Home > Rooms, the Rooms
  button) only when more than one speaker is found (`Controller.multi_room`).
* Volume controls change group volume and never exceed `volume.maximum`.
* One layout for every screen and typeface (`display.js`): lines with text roles, each
  a ratio of the text size (`TEXT_SIZES`, `ROLES`). Dot-matrix and text put lines in the
  same places; lines that do not fit the height are dropped, least important first.
  Long lines scroll (`scroll.js`), each name cut to 48 characters; messages shrink
  instead. The look is three settings
  (Settings, `/dev`, `[display]` in config.toml): Artwork (on, off, at track start), Text
  size and Typeface (dot-matrix, Nunito or a face under trial, `config.TYPEFACES`). The
  remote's Display button switches dot-matrix and text; Size steps the text size. The
  old display mode in `state.json` is carried over once.
* Screen off (`Controller.screen_on`, `screen.py`): Power on a remote, a long press of the
  knob, the times in Settings (when idle; while playing, never by default), or the
  television in standby, asked over CEC. Needs `[screen]` in `config.toml` to switch the
  output itself. The Pi's fan was started by the television dropping HDMI in standby, not by
  the display: see "Screen power" in `docs/architecture.md`. The boot setting that fixes it
  is the owner's to run (`deployment/pi/setup-screen.sh`).
* Standby clock after `standby_timeout` without playback; navigation keys only wake,
  other keys wake and act; playback starting elsewhere wakes the display.

## Environment notes

* Raspberry Pi performance was tested on 29 December 2026: steady frame rate in every mode with
  GPU rendering and about 5% CPU at most (see `docs/architecture.md`). Chromium on the Pi
  must be started with `--password-store=basic`, or a keyring dialog blocks it.
* TV testing: `deployment/tv-test.sh` runs the app from `~/squeezybox` on the Pi (no
  services unless `install` is used). The Toshiba TV's remote arrives over HDMI-CEC as `/dev/input/event0`
  (`vc4-hdmi-0`), read by `inputs/evdev.py`. The TV keeps its volume buttons and sends
  CEC "pause" for both Play and Pause, so that key toggles. Channel up and down are not
  forwarded (they change the TV's source), so the TV remote sets Sonos
  volume with Up and Down on Now Playing instead (Left opens the menu). Other remotes' and
  the keyboard's Up and Down still open the menu there.
* TV mode (Settings > TV mode, saved in `state.json`) makes the display fill the TV
  whatever its resolution; it is on for the Pi on the Toshiba TV. The panel resolution in
  `config.toml` applies when it is off.
* Appliance install: `deployment/tv-test.sh install` adds a systemd user service for the
  server and a desktop autostart entry for the Chromium kiosk (`deployment/pi/`), both in
  the user's home only; `uninstall` removes them. Python dependencies on the Pi come
  hash-pinned from `deployment/requirements.txt` (regenerate with `uv export --format
  requirements-txt --frozen --no-dev --no-emit-project -o deployment/requirements.txt`).
  Open pages reload themselves when the server restarts with changed browser files
  (a fingerprint sent on each WebSocket connection), so a deploy needs no Chromium restart.
* Infrared: the Argon case's receiver is enabled on the Pi with
  `dtoverlay=gpio-ir,gpio_pin=23` (added by the owner; backup `config.txt.before-ir`).
  `inputs/lirc.py` reads `/dev/lirc0` raw and decodes NEC, as enabling kernel decoders
  needs root. It also reads the owner's aluminium Apple Remote (A1294): on Now Playing its
  Up and Down set the volume, Left and Right change track and Centre plays or pauses
  (arguments on the ordinary actions, `APPLE_ARGS`); Menu switches
  between the menu and Now Playing, held for home. Its codes come
  from published sources. The owner's Squeezebox remote is old and sometimes fails to
  transmit.
* SSH to the Pi uses the dedicated key `~/.ssh/squeezybox_pi`
  (`ssh -i ~/.ssh/squeezybox_pi -o IdentitiesOnly=yes stuart@192.168.5.73`).
* The development machine runs `ufw`, which drops SSDP replies; discovery falls back to a
  port 1400 scan and remembers speakers in `state.json`.
* The real system (December 2026): one Sonos Era 100, "Living Room". Library is served
  from the Pi's Samba share.
