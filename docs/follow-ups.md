# Display follow-ups

Decisions and planned work for the display, agreed on 31 December 2026 after comparing
candidate panels in the display simulation (`docs/display-simulation.md`).

## Decisions

1. **The 8.8 inch panel** (1920 x 480, 217 x 54 mm) is the display. The 11.9 and 12.6
   inch candidates and the other panel resolutions have been removed. The simulation
   stays until the real panel is fitted, as it is the only way to judge sizes from the
   sofa until then.
2. **Design for about 3 metres** for most use, including menus driven by the infrared
   remote. Comfortable reading there needs capitals of about 8 to 9 mm, roughly 16
   hundredths of the panel height (`16u`). Text under about 4 mm needs the reader
   within a metre.
3. **Three separate device settings**, like Colour:
   * Artwork: Off / On / At track start (artwork for a while when a track starts, then
     text only; today's Hybrid layout).
   * Text size: a few steps (for example Small, Normal, Large, Extra large).
   * Typeface: Dot-matrix, Nunito and the other faces under trial. This may be cut to
     one or two faces later, once one has been chosen.
4. **One base text size.** Every piece of text has a role (primary, secondary,
   tertiary, label) and is a fixed ratio of a single base size, which the Text size
   setting sets. As faces are drawn at Nunito's capital height (`font-size-adjust`),
   a given size gives the same capital height whatever the face. For dot-matrix, the
   base sets the dot pitch; `fitPitch` still shrinks lines that do not fit.
5. **One layout for every typeface.** Dot-matrix and ordinary faces put the same lines
   in the same places. The typeface decides only how each line is drawn (HTML text or
   a dot-matrix canvas). Classic stops being a separate layout, and Minimal, Hybrid and
   Large text stop being separate modes: they become combinations of the three settings.
6. **Status line:** shown with every typeface, but left out at the largest text sizes.
7. **No rooms with one speaker:** while only one speaker is found, rooms are not
   mentioned anywhere on the display (status line, Now Playing messages, Home menu, the
   remote's Rooms button). They return by themselves when a second speaker appears.

## Work

1. Done: remove the 11.9" and 12.6" profiles and the unused resolutions (the default
   resolution is now 1920x480).
2. Done: hide rooms with one speaker (`Controller.multi_room`, `multi_room` in the
   snapshot).
3. Done: unified layout with text roles. One Now Playing screen, one menu screen and one
   overlay, built from lines with roles, drawn as text or dots. Text sizes Small 26,
   Normal 32, Large 40 and Extra large 46 (the title, in hundredths of the panel height;
   Normal's capitals are about 12 mm on the 8.8" panel). For testing until the settings
   exist: Text size on `/dev` (or `?text_size=` in the address). Removed: the television's "Up next" list and Classic
   queue list (the controller still sends `up_next`, now unused), and Alternate large text.
4. Done: Artwork (on, off, at track start), Text size and Typeface in Settings and on
   `/dev`, saved in `state.json`, replacing Settings > Display and `display.mode`. The
   Hybrid layout became Artwork "At track start" (with any typeface). The remote's
   Display button switches dot-matrix and text; its Size button steps the text size.
   `/dev` merges TV mode and the simulation into "Television shows".
5. Menus for 3 metres: fewer, larger rows (the selected row with one row either side
   at the larger sizes); calibrate each Text size step from the sofa using the
   diagnostics overlay's capital height. The status line, times and headers were
   unreadable at 3 metres on the simulated panel (31 December 2026). They are now in
   the brighter colour and larger (label role 0.46 of the text size, capitals about
   5.6 mm at Normal, up from 4.6), paid for by reserving 1.0 of each line's size in the
   layout instead of 1.1 (descenders and accents run into the gaps). 3 metres needs
   about 8 mm, so check them again from the sofa.
6. Done: design rules in `AGENTS.md` updated.

## Open questions

* Whether "At track start" is worth offering with ordinary faces, where the change
  from artwork to text only is much weaker than the change to dot-matrix.
* Menus show the highlighted item's artwork beside the list, like Now Playing, rather
  than a small square on every row: is that right?
* Typeface weights: the variable faces could offer 500 to 700; Barlow and Rajdhani
  only have Medium and SemiBold files.

## Ideas for later

From a screenshot of a desktop player with a long, thin window (31 December 2026):

* Artist and title on one line at the same size, told apart by weight (artist bold,
  title regular), for example "Artist • Title". It would free most of the height, so
  the line could be much larger, at the cost of more scrolling.
* A segmented progress bar, like a row of level-meter segments, in both typefaces.
* A small readout column (time left, "3 of 12"), probably only at the Small text size.
