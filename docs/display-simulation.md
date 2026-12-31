# Display simulation

A temporary aid for designing for the chosen panel before it arrives: the television
shows the 8.8 inch display at its real physical size, with live playback, from the listening
position. It uses the normal display page and screens, and it never changes playback.

## The display

| Profile | Native resolution | Visible area | On the 43" television at 3840 x 2160 |
|---|---|---|---|
| 8.8 inch (small) | 1920 x 480 | 217 x 54 mm | 875 x 219 px |

The 8.8 inch panel was chosen (December 2026). The 11.9 inch (1480 x 320, 295 x 64 mm)
and 12.6 inch (1920 x 515, 309 x 83 mm) candidates were removed; a stored choice of
either falls back to the 8.8 inch panel.

The display is laid out at the panel's native resolution with the usual screens, then
scaled by the compositor to the panel's width in millimetres. The height follows from
the native aspect ratio (within 0.4 mm of the quoted visible areas).

Television pixels per millimetre = screen width in CSS pixels / picture width, where the
picture width comes from the diagonal (43", 16:9: 951.9 x 535.4 mm), times the
calibration factor. On the Pi: HDMI 3840 x 2160 at 30 Hz, compositor scale 1, Chromium
viewport and screen 3840 x 2160, device pixel ratio 1, so 4.034 px per mm.

## Using it

Use the Display panel on the `/dev` page, which works on a phone at
`http://192.168.5.73:8080/dev`. "Television shows" chooses between the 8.8 inch panel at
its actual size (the simulation), the panel's resolution enlarged to fit, and filling the
screen (TV mode). The same panel sets the device's Artwork, Text size and Typeface
settings (also in its Settings menu), and the outline.

With a keyboard on the Pi:

| Keys | Action |
|---|---|
| Shift + 1 | 8.8 inch panel at its actual size (turns simulation on) |
| Shift + 4 | Normal full screen display (turns simulation off) |
| D / S | Dot-matrix or text / next text size (ordinary keys, as on the remote) |
| Shift + O / I / E / K | Outline / diagnostics / enclosure / calibration line, on or off |
| ← → (while calibrating) | Calibration by 0.1%; with Shift, 1% |
| ? | List of keys |

Shift is needed because the plain keys already mean something (number keys are presets,
and so on). Shift with a digit had no meaning, and Shift with a letter is only taken
while simulation is on. Infrared and TV remote buttons are read by the server and are
unaffected.

While the simulation is on, the `/dev` preview mirrors the simulated panel: its shape,
resolution and layout, but not its physical size or the enclosure.

The address can also choose settings for one page, without changing the shared ones:
`/display?sim=1&enclosure=1&artwork=start&text_size=large&typeface=dots`, and with the
server-less demo, `/static/display.html?demo=classic&text_size=small`.

## The look

All screens use the one display layout (see `docs/architecture.md`), with three
settings:

* **Artwork**: On, Off, or At track start (shown when a track starts, then hidden after
  `display.artwork_seconds`, 10 by default, fading out and back in; only a different
  track brings it back). Menus show artwork unless it is Off.
* **Text size** (the title's size, in hundredths of the panel height): Small 26, Normal
  32, Large 40, Extra large 46. On the 8.8" panel, Normal's title capitals are about
  12 mm high. The artist and album share a line (the album dimmer, after a dot). Lines
  that do not fit the height are left out: the status line first, then the times
  (leaving a thin progress bar).
* **Typeface**: Dot-matrix, Nunito, or one under trial.

Long lines keep their size and scroll: three seconds at the start, then slide until the
end is in view, two seconds there, then fade back and stay at the start. Each scrolls
once for what it shows: a new track or menu item scrolls again. Lines that fit never
move, and a line
that continues past the edge fades out there. Messages shrink to fit instead (to half
size at most), as they are shown only briefly.

## Typefaces

Settings > Typeface (or the typeface buttons on `/dev`) chooses the display's typeface:
Nunito (the display's own), Atkinson Hyperlegible, Lexend, Inter, Figtree, Red Hat
Display, Barlow Semi Condensed, Sofia Sans Condensed, Saira Semi Condensed and Rajdhani.
Each is drawn at Nunito's capital height (`font-size-adjust`), so only letter shapes and
widths differ; the condensed faces fit more of a long title before it scrolls. Dot-matrix
text is unchanged. The fonts (SIL Open Font Licence, from Google Fonts) are in
`static/fonts` and load only when chosen.

## Calibration

Turn calibration on (Shift + K or `/dev`) and measure the 100 mm line on the television
with a ruler. Adjust with the arrow keys or the `/dev` buttons, or enter the measured
length on `/dev` and press Apply. The factor is saved in `state.json`. Calibration
corrects for the television's own scaling (overscan, picture size settings), which the
Pi cannot detect.

## Outline

Outline (Shift + O while simulating, or `/dev` at any time) draws a thin line just inside
the panel's edge, on every display and the `/dev` preview, with or without the
simulation, to show how much of the panel a layout uses. It is a shared setting like the
others, so turn it off again afterwards.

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

## Simulated speakers

On a real system, Rooms > Speakers on `/dev` switches to simulated speakers (the mock
backend) without restarting, so the display's transitions can be tried on the
television: playing an album, adding to the queue, volume, messages, and "Sonos:
buffering" (the speaker reporting "transitioning"; simulated tracks also take 1.5
seconds to start, as real ones do). The real speakers are not touched, and the saved
room and presets are kept (saving a preset is refused meanwhile). "Real" switches back;
so does restarting the server.
