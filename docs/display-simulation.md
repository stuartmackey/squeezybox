# Display simulation

A temporary aid for choosing a panel before buying one: the television shows each
candidate display at its real physical size, with live playback, from the listening
position. It uses the normal display page and screens, and it never changes playback.

## Candidate displays

| Profile | Native resolution | Visible area | On the 43" television at 3840 x 2160 |
|---|---|---|---|
| 8.8 inch (small) | 1920 x 480 | 217 x 54 mm | 875 x 219 px |
| 11.9 inch (medium) | 1480 x 320 | 295 x 64 mm | 1190 x 257 px |
| 12.6 inch (large) | 1920 x 515 | 309 x 83 mm | 1247 x 334 px |

The display is laid out at the panel's native resolution with the usual screens, then
scaled by the compositor to the panel's width in millimetres. The height follows from
the native aspect ratio (within 0.4 mm of the quoted visible areas).

Television pixels per millimetre = screen width in CSS pixels / picture width, where the
picture width comes from the diagonal (43", 16:9: 951.9 x 535.4 mm), times the
calibration factor. On the Pi: HDMI 3840 x 2160 at 30 Hz, compositor scale 1, Chromium
viewport and screen 3840 x 2160, device pixel ratio 1, so 4.034 px per mm.

## Using it

Turn it on from the `/dev` page (Display simulation panel), which works on a phone at
`http://192.168.5.73:8080/dev`, or with a keyboard on the Pi:

| Keys | Action |
|---|---|
| Shift + 1 / 2 / 3 | 8.8 / 11.9 / 12.6 inch display (turns simulation on) |
| Shift + 4 | Normal full screen display (turns simulation off) |
| Shift + A / C / H / L / S | Artwork / Classic / Hybrid / Large text / Standby clock |
| Shift + E / K / I | Enclosure / calibration / diagnostics, on or off |
| ← → (while calibrating) | Calibration by 0.1%; with Shift, 1% |
| ? | List of keys |

Shift is needed because the plain keys already mean something (number keys are presets,
A adds, C is standby, H is home and I is Now Playing). Shift with a digit had no meaning,
and Shift with a letter is only taken while simulation is on. Infrared and TV remote
buttons are read by the server and are unaffected.

The address can also choose settings for one page, without changing the shared ones:
`/display?sim=1&profile=small&layout=large&enclosure=1`, and with the server-less demo,
`/static/display.html?demo=artwork&sim=1&profile=medium&layout=large`.

## Layouts

* **Display setting**: whatever Settings > Display is set to (Artwork, Classic or Minimal).
* **Artwork**: the existing album artwork mode.
* **Classic**: the existing dot-matrix mode.
* **Hybrid**: artwork and track details when a track starts, then a slow cross-fade to
  Classic after the chosen time (10 seconds by default; set on `/dev`). Only a different
  track restarts it, not polling, artwork arriving or pausing.
* **Large text**: title and artist on two lines at 38 and 27 hundredths of the panel
  height, a thin progress line, no artwork. "Alternate large text" on `/dev` shows one
  line at 56 hundredths, changing between title and artist.
* **Standby clock**: the existing clock, with the date if Settings > Date on clock is on,
  dimmed by the brightness setting.

Menus, the volume overlay and messages follow the layout: dot-matrix with Classic,
without artwork with Large text.

Long lines in Large text keep their size and scroll: three seconds at the start, then
slide until the end is in view, two seconds there, then fade back. Lines that fit never
move, and a line that continues past the edge fades out there. The existing Artwork and
Classic layouts keep their own scrolling.

## Calibration

Turn calibration on (Shift + K or `/dev`) and measure the 100 mm line on the television
with a ruler. Adjust with the arrow keys or the `/dev` buttons, or enter the measured
length on `/dev` and press Apply. The factor is saved in `state.json`. Calibration
corrects for the television's own scaling (overscan, picture size settings), which the
Pi cannot detect.

## Diagnostics

Shift + I shows the profile, native resolution, simulated size in millimetres, rendered
size in CSS and device pixels, viewport and screen, device pixel ratio, layout, the main
line's approximate capital height in millimetres (Nunito capitals are 0.705 of the font
size; dot-matrix capitals are seven dots) and the calibration. The `/dev` page also shows
what each open display reports about its screen, as does `/api/diagnostics`.

## Limits of accuracy

* The television's pixels are about 0.25 mm, so edges and dot-matrix dots are drawn by
  scaling: a little softer than on a real panel of that size.
* A real IPS panel's black is grey and its brightness, contrast and viewing angle differ;
  the television's glow, sharpness and any picture processing apply instead.
* The 43" size assumes the television shows the whole picture without overscan. Measure
  the calibration line to correct this.
* The enclosure is a front-view illustration drawn by the browser, not a render of the
  final timber or knob.

## Turning it off

* Shift + 4, or Full screen on `/dev`: the normal display, exactly as before.
* To remove it completely: delete `simulation.py`, `static/js/simulate.js`,
  `static/js/scroll.js`, `static/css/simulate.css` and their few references in
  `display.js`, `display.html`, `core.py`, `store.py`, `app.py`, `actions.py` and the `/dev` page.
* The Pi's `config.toml` gained `[server] lan = true` so a phone can reach `/dev`;
  remove those lines and restart the service (`systemctl --user restart squeezybox`)
  to listen on the Pi only again.
