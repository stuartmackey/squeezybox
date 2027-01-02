// Appliance display: renders server state. Holds no application logic of its own.
//
// Every screen is built from lines with a text role (primary, secondary, tertiary,
// label), each a fixed ratio of one base size: the text size. The look decides the
// typeface (text, or dot-matrix drawn on canvases), whether artwork is shown and the
// text size; lines sit in the same places whatever the typeface. Lines that do not fit
// the height are left out, least important first.

import { Connection, attachKeyboard, formatTime } from "./client.js";
import { DemoConnection } from "./demo.js";
import { columns as dotColumns, render as renderDots } from "./dotmatrix.js";
import { resetScrollers, scrollLine } from "./scroll.js";
import { Simulation } from "./simulate.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const stage = $("stage");

// Text sizes: the primary role's size, in --u (hundredths of the panel height). On the
// 8.8" panel one --u is 0.54 mm, so Normal's capitals are about 12 mm high.
const TEXT_SIZES = { small: 26, normal: 32, large: 40, xlarge: 46 };
// On a television the same proportions would be enormous, so its text is smaller and the
// room goes to more rows, the album's own line and each row's artist.
const TALL_TEXT = 0.55;
const TALL_MARGIN = 14; // round the edge of the screen, in --u (also in display.css)
const TALL_ROW_GAP = 6; // between the rows of a list on a television, in --u
const TALL_GAP = 4; // between the other lines on a television, in --u
const ROLES = { primary: 1, secondary: 0.72, tertiary: 0.5, label: 0.46 };
// The height a line takes in the layout, as a multiple of its size. Its box is taller
// (display.css), so descenders and accents run into the gaps instead of being cut off.
const SLOT = 1.0;
const CAP = 0.705; // Nunito's capital height, as a fraction of the size
const DOT_CAP = 6.72; // a dot-matrix capital's height in dot pitches (seven dots)
const MARGIN = 4; // round the edge of a band, in --u
const MIN_GAP = 1.5; // between lines, in --u
const MAX_GAP = 8;
const THIN_BAR = 2; // the progress bar's height without its times, in --u
const BAND = 100; // Now Playing and overlays: the panel's height, in --u
const TALL_ART = 140; // artwork on a television, in --u
const TALL_BAND = 200; // Now Playing's column on a television, at most, in --u
const DOT_GLOW = { primary: 0.6, secondary: 0.4, muted: 0 };
// Tall screens (a television, TV mode) keep the panel's type size, set by the width, and
// use the extra height: larger artwork, the next tracks on Now Playing, more menu rows.
const TALL_RATIO = 2.5;
const PANEL_RATIO = 480 / 1920;

// Set from the server's colour scheme (Settings > Colour); turquoise until then.
let COLORS = { primary: "#83fffa", secondary: "#55c9c5", muted: "#317e7b", track: "#183a3a" };
let themeId = "";
const SOURCE_NAMES = { spotify: "Spotify", radio: "Radio", line_in: "Line-in", tv: "TV", streaming: "Streaming" };

let state = null;
let size = { w: 1920, h: 480 };
let resolutionOverride = params.get("res");
let unit = 4.8;
let scale = 1;
let tall = false;
let look = { face: "text", art: true, size: "normal" };
let lookKey = "";
let overlayTimer = null;
let lastMenuKey = "";
let lastClock = "";
let lastClockPitch = 0;

watchArt("np", "np-art-img");
watchArt("menu", "menu-art-img");

const showOnline = (online) => $("offline").classList.toggle("active", !online);
const conn = params.has("demo")
  ? new DemoConnection(onState, showOnline, params)
  : new Connection(onState, showOnline);

// Physical display simulation (simulate.js): never on the /dev preview. The address can
// force it on or off and choose the profile and layout, for testing.
const simOverrides = {};
if (params.has("sim")) simOverrides.enabled = params.get("sim") === "1";
for (const key of ["profile"]) if (params.has(key)) simOverrides[key] = params.get(key);
for (const key of ["enclosure", "calibrate", "diagnostics", "outline"]) {
  if (params.has(key)) simOverrides[key] = params.get(key) === "1";
}
for (const key of ["calibration"]) if (params.has(key)) simOverrides[key] = Number(params.get(key));
const sim = new Simulation({ allowed: !params.has("preview"), overrides: simOverrides, send: (action, args) => conn.send(action, args) });

if (!params.has("demo")) {
  attachKeyboard(window, (action, args) => conn.send(action, args), (key, code, action) => conn.reportKey(key, code, action));
}

// ---------- Layout ----------

// What the layout was last sized for. When a television wakes, the browser can report the
// screen's new size after the window's resize event, or without one, which would leave a
// simulated panel at the wrong scale; so tick() also looks for changes.
let sizedFor = "";
const windowKey = () => [innerWidth, innerHeight, screen.width, screen.height, window.devicePixelRatio].join();

// TV mode fills the window, whatever its size; otherwise the stage is the panel's
// resolution (or the /dev preview's choice), scaled to fit.
// With display simulation on, the stage is the simulated panel's native resolution,
// scaled to its physical size on the television.
function applySize() {
  sizedFor = windowKey();
  const key = resolutionOverride || state?.resolution || "1920x480";
  const geo = sim.geometry();
  const mirrored = sim.mirrored(); // the /dev preview showing a simulated panel
  const [w, h] = geo
    ? [geo.w, geo.h]
    : mirrored || (state?.tv_mode ? [innerWidth, innerHeight] : key.split("x").map(Number));
  size = { w, h };
  tall = w / h < TALL_RATIO;
  unit = tall ? (w * PANEL_RATIO) / 100 : h / 100;
  stage.classList.toggle("tall", tall);
  stage.style.width = `${w}px`;
  stage.style.height = `${h}px`;
  document.documentElement.style.setProperty("--u", `${unit}px`);
  if (geo) {
    scale = geo.scale;
    stage.style.transform = `translate(${geo.x - innerWidth / 2}px, ${geo.y - innerHeight / 2}px) scale(${scale})`;
  } else {
    scale = Math.min(innerWidth / w, innerHeight / h);
    stage.style.transform = `translate(${(-w * scale) / 2}px, ${(-h * scale) / 2}px) scale(${scale})`;
  }
  lastClock = "";
  lookKey = ""; // role sizes follow --u
  if (!params.has("preview")) conn.reportDisplay?.(sim.report(stage));
}

function resized() {
  applySize();
  if (state) renderAll();
}
addEventListener("resize", resized);

addEventListener("message", (event) => {
  if (event.origin !== location.origin || !event.data) return;
  if (event.data.type === "resolution") {
    resolutionOverride = event.data.value;
    applySize();
    if (state) renderAll();
  }
});

const pixelScale = () => Math.min(2, (window.devicePixelRatio || 1) * Math.max(scale, 0.5));

// A dot pitch no larger than `pitch` at which `text` fits in `width` (padding included),
// so lines such as a long date shrink rather than being cut off.
function fitPitch(text, pitch, width = size.w - unit * 12, monoDigits = false) {
  const cols = dotColumns(text, { monoDigits }).length + 1.2;
  return Math.min(pitch, width / cols);
}

// ---------- The look: typeface, artwork and text size ----------

// From Settings (Artwork, Text size, Typeface). The address can override them for one
// page, for testing: ?artwork=on|off|start&text_size=large&typeface=dots.
// Artwork "start" shows it when a track starts and hides it after a while (artworkPhase);
// menus show artwork unless it is off.
function currentLook() {
  const setting = (key) => params.get(key) || state.look?.[key];
  const artwork = setting("artwork") || "on";
  const size = TEXT_SIZES[setting("text_size")] ? setting("text_size") : "normal";
  const typeface = setting("typeface") || "nunito";
  if (artwork === "start" && look.artwork !== "start") artworkTimer.key = null; // just chosen
  const art = artwork === "on" || (artwork === "start" && artworkPhase() === "shown");
  return { face: typeface === "dots" ? "dots" : "text", typeface, artwork, art, size };
}

const roleSize = (role) => unit * TEXT_SIZES[look.size] * ROLES[role] * (tall ? TALL_TEXT : 1);
const slotHeight = (role) => roleSize(role) * SLOT;

function applyLook(next) {
  const key = JSON.stringify([next, unit]);
  if (key === lookKey) return false;
  lookKey = key;
  look = next;
  // A text typeface other than Nunito (the trial faces in display.css).
  if (next.face === "text" && next.typeface !== "nunito") document.body.dataset.font = next.typeface;
  else delete document.body.dataset.font;
  const root = document.documentElement.style;
  for (const role of Object.keys(ROLES)) root.setProperty(`--fs-${role}`, `${roleSize(role)}px`);
  root.setProperty("--slot", String(SLOT));
  stage.dataset.face = look.face;
  resetScrollers();
  lastMenuKey = "";
  return true;
}

// ---------- Lines ----------

// The most of one name a scrolling line shows. Longer ones (compilation albums, film
// soundtracks) are cut at a word, so a line never takes long to scroll or grows huge.
const MAX_CHARS = 48;
function shorten(text) {
  const chars = Array.from(text);
  if (chars.length <= MAX_CHARS) return text;
  const cut = chars.slice(0, MAX_CHARS).join("");
  const space = cut.lastIndexOf(" ");
  const kept = space > MAX_CHARS / 2 ? cut.slice(0, space) : cut;
  return `${kept.replace(/[\s:;,.([\-·]+$/, "")}…`;
}

// Draws a line in its role and colour, as text or dot-matrix, with an optional subtitle
// after it (smaller and dimmer). Long lines scroll unless `scroll` is false; with `fit`,
// they shrink instead, to no less than half size (for messages, shown only briefly).
// A subtitle follows the text, by default smaller and dimmer (subRole, subColor), after a
// gap; `joined` puts it one space after instead, as the second part of a line.
function setLine(el, role, color, text, { sub = "", subRole = "tertiary", subColor = "secondary", joined = false, scroll = true, fit = false, mono = false } = {}) {
  for (const r of Object.keys(ROLES)) el.classList.toggle(r, r === role);
  el.dataset.color = color;
  const fontPx = roleSize(role);
  // Messages are left whole: they shrink to fit, and their end matters.
  if (scroll && !fit) [text, sub] = [shorten(text), sub && shorten(sub)];
  const key = JSON.stringify([look.face, fontPx, color, text, sub, subRole, subColor, joined, fit, mono, themeId, document.body.dataset.font || ""]);
  scrollLine(el, key, (span) => {
    span.style.fontSize = "";
    if (look.face === "dots") {
      const pitch = (fontPx * CAP) / DOT_CAP;
      const fitted = fit ? Math.max(pitch / 2, fitPitch(text.replace(/ {2,}/g, " "), pitch, el.clientWidth)) : pitch;
      const canvas = document.createElement("canvas");
      // Dot-matrix spaces are already wide: runs of spaces become one.
      const dotText = text.replace(/ {2,}/g, " ");
      // Descenders hang below the line's centre, into the gap, as in the text faces.
      renderDots(canvas, dotText, { pitch: fitted, color: COLORS[color], scale: pixelScale(), glow: DOT_GLOW[color], monoDigits: mono, descent: 2 });
      canvas.style.marginBottom = `${-2 * fitted}px`;
      const parts = [canvas];
      if (sub) {
        const subCanvas = document.createElement("canvas");
        const subPitch = (roleSize(subRole) * CAP) / DOT_CAP;
        renderDots(subCanvas, sub, { pitch: subPitch, color: COLORS[subColor], scale: pixelScale(), glow: DOT_GLOW[subColor], descent: 2 });
        subCanvas.style.marginBottom = `${-2 * subPitch}px`;
        // Joined: as wide as a dot-matrix space (three columns and a one-column gap).
        subCanvas.style.marginLeft = `${subPitch * (joined ? 4 : 3)}px`;
        parts.push(subCanvas);
      }
      span.replaceChildren(...parts);
    } else {
      span.textContent = text;
      if (sub) {
        const subSpan = Object.assign(document.createElement("span"), { className: "sub", textContent: joined ? ` ${sub}` : sub });
        if (joined) subSpan.style.marginLeft = "0";
        subSpan.style.fontSize = `${roleSize(subRole)}px`;
        subSpan.style.color = `var(--${subColor})`;
        span.append(subSpan);
      }
      if (fit && span.offsetWidth > el.clientWidth && el.clientWidth) {
        span.style.fontSize = `${fontPx * Math.max(0.5, el.clientWidth / span.offsetWidth)}px`;
      }
    }
  }, unit, { scroll });
}

// Which of a column's lines fit its height, and the gap that spreads them over it.
// Lines with `drop` are left out lowest first while they do not fit; the progress line
// first loses its times and becomes a thin bar.
function fitColumn(slots, height) {
  let shown = slots.filter((s) => s.present);
  for (const s of shown) s.thin = false;
  const h = (s) => (s.thin ? unit * THIN_BAR : slotHeight(s.role));
  const lines = () => shown.reduce((sum, s) => sum + h(s), 0);
  const fits = () => lines() + unit * MIN_GAP * (shown.length - 1) <= height;
  for (const s of shown.filter((x) => x.drop).sort((a, b) => a.drop - b.drop)) {
    if (fits()) break;
    if (s.progress) s.thin = true;
    else shown = shown.filter((x) => x !== s);
  }
  // A `tight` line (the status line, a heading for the title) keeps the smallest gap to
  // the next; the others share what is left.
  const tight = shown.slice(0, -1).filter((s) => s.tight).length;
  const spread = Math.max(1, shown.length - 1 - tight);
  const free = (height - lines() - unit * MIN_GAP * tight) / spread;
  const gap = Math.min(unit * MAX_GAP, Math.max(unit * MIN_GAP, free));
  return { shown: new Set(shown), gap };
}

// Sets a band's height and its artwork's size (the band's, but no larger than TALL_ART);
// returns the height inside its margins.
function setBand(screen, height, margin = MARGIN) {
  const band = $(screen).querySelector(".band");
  band.style.height = `${height}px`;
  const inner = height - unit * margin * 2;
  const art = band.querySelector(".art");
  if (art) {
    const side = `${Math.min(inner, unit * TALL_ART)}px`;
    art.style.width = side;
    art.style.height = side;
  }
  return inner;
}

// The same frame for every screen on a television.
const tallBand = (screen) => setBand(screen, Math.min(size.h, unit * (TALL_BAND + TALL_MARGIN * 2)), TALL_MARGIN);

// ---------- Rendering ----------

let lastKeyAt = null;
function acknowledgeKey(next) {
  const at = next.keys_seen?.[0]?.at ?? null;
  if (at === lastKeyAt) return;
  const first = lastKeyAt === null && state === null;
  lastKeyAt = at;
  if (first || at === null) return;
  const dot = $("ack");
  dot.classList.add("on");
  setTimeout(() => dot.classList.remove("on"), 120);
}

// Colours come from the selected scheme: CSS variables for text and glow, and COLORS for
// the dot-matrix canvases, which are redrawn when the scheme changes.
function applyTheme(theme) {
  if (!theme || theme.id === themeId) return;
  themeId = theme.id;
  const root = document.documentElement.style;
  for (const key of ["primary", "secondary", "muted", "track", "active"]) root.setProperty(`--${key}`, theme[key]);
  root.setProperty("--glow-rgb", theme.glow);
  COLORS = { primary: theme.primary, secondary: theme.secondary, muted: theme.muted, track: theme.track };
  lastClock = "";
  lastMenuKey = "";
}

function onState(next) {
  const firstState = state === null;
  const resolutionChanged = state?.resolution !== next.resolution || state?.tv_mode !== next.tv_mode;
  acknowledgeKey(next);
  state = next;
  applyTheme(next.theme);
  const simChanged = sim.update(next.simulation);
  stage.classList.toggle("outline", Boolean(sim.settings.outline));
  if (firstState || resolutionChanged || simChanged) applySize();
  renderAll();
}

function activeScreen() {
  if (state.standby) return "clock";
  if (state.view === "menu") return "menu";
  return "np";
}

// Artwork "At track start": shown when a track starts (or the setting is chosen), then
// hidden after the configured time, fading out and back in. Only a different track
// brings it back, not other updates (artwork arriving, elapsed time, pausing).
const artworkTimer = { key: null, phase: "shown", timer: null };
function artworkPhase() {
  const pb = state.playback;
  const t = pb?.track;
  const key = pb?.online ? JSON.stringify([state.room?.id, t.title, t.artist, t.album, t.station, pb.queue_position]) : "offline";
  if (key !== artworkTimer.key) {
    artworkTimer.key = key;
    artworkTimer.phase = "shown";
    clearTimeout(artworkTimer.timer);
    artworkTimer.timer = setTimeout(() => {
      if (look.artwork !== "start") return;
      // On a television only the cover fades (display.css), as nothing else moves.
      (tall ? (change) => { change(); renderAll(); } : fadeThrough)(() => {
        if (artworkTimer.key === key) artworkTimer.phase = "hidden"; // not a newer track's
      });
    }, (state.look?.artwork_seconds ?? 10) * 1000);
  }
  return artworkTimer.phase;
}

// Fades the screen out, makes a change, and fades back in.
function fadeThrough(change) {
  const screen = $(activeScreen());
  screen.classList.add("slow", "fading");
  setTimeout(() => {
    change();
    renderAll();
    screen.classList.remove("fading");
    setTimeout(() => screen.classList.remove("slow"), 750);
  }, 720);
}

// Off: the page is black and nothing is drawn or measured, whether or not the screen
// itself can be switched off (screen.py). Everything is drawn again when it comes back.
const screenOff = () => state.screen_on === false;

function renderAll() {
  document.body.classList.toggle("screen-off", screenOff());
  if (screenOff()) {
    for (const a of document.getAnimations()) if (!(a instanceof CSSTransition)) a.cancel();
    return;
  }
  applyLook(currentLook());
  const screen = activeScreen();
  for (const id of ["np", "menu", "clock"]) $(id).classList.toggle("active", id === screen);
  $("dimmer").style.opacity = String(1 - (state.brightness ?? 1));
  if (screen === "np") renderNowPlaying();
  if (screen === "menu") renderMenu();
  if (screen === "clock") renderClock();
  renderOverlay();
  tick();
  sim.render({ stage, screen, ...capHeight(screen) });
}

// The main line's capital height in stage pixels, for the simulation's diagnostics. Text
// and dot-matrix capitals are the same height.
function capHeight(screen) {
  switch (screen) {
    case "np": return { capHeight: roleSize("primary") * CAP, capLabel: "title" };
    case "menu": return { capHeight: roleSize("primary") * CAP, capLabel: "highlighted item" };
    case "clock": return { capHeight: lastClockPitch * DOT_CAP, capLabel: "time" };
    default: return {};
  }
}

function trackText() {
  const pb = state.playback;
  const room = state.room;
  if (!room) return { title: "No Sonos speakers found", artist: "Check the speakers are switched on", album: "" };
  // Rooms are named only when there is more than one speaker.
  const multi = state.multi_room;
  if (!pb || !pb.online) return { title: multi ? `${room.name} isn't responding` : "The speaker isn't responding", artist: "Trying to reconnect", album: "" };
  const t = pb.track;
  if (!t.title && pb.state === "stopped") {
    const hint = "Choose some music from the menu";
    return multi ? { title: "Nothing playing", artist: room.name, album: hint } : { title: "Nothing playing", artist: hint, album: "" };
  }
  if (pb.source === "radio") {
    const hasSong = t.title && t.title !== t.station;
    return { title: t.title || t.station, artist: hasSong ? t.artist : "", album: hasSong ? t.station : "" };
  }
  return { title: t.title || "Unknown track", artist: t.artist, album: t.note || t.album };
}

// Artwork that failed to load is remembered for a while, so later renders show the
// placeholder instead of a broken image; it is tried again in case the fault was passing.
const ART_RETRY_MS = 60_000;
const ART_WAIT_MS = 400; // how long the previous picture stays while the next one loads
const failedArt = new Map();
function artOrEmpty(url) {
  if (!url) return "";
  const failed = failedArt.get(url);
  return failed && Date.now() - failed < ART_RETRY_MS ? "" : url;
}

function watchArt(screen, id) {
  const img = $(id);
  const settle = (ok) => {
    clearTimeout(img.waiting);
    delete img.dataset.slow;
    $(screen).classList.toggle("no-art-image", !ok);
  };
  img.addEventListener("load", () => {
    failedArt.delete(img.getAttribute("src"));
    settle(true);
  });
  img.addEventListener("error", () => {
    const src = img.getAttribute("src");
    if (src) failedArt.set(src, Date.now());
    settle(false);
  });
}

// Shows a picture, or the placeholder. The browser keeps the old picture up until a new
// one arrives, so one that is slow (looked up online) gives way to the placeholder.
function showArt(screen, id, url) {
  const img = $(id);
  if (!url) {
    clearTimeout(img.waiting);
    delete img.dataset.slow;
    img.removeAttribute("src");
  } else if (img.getAttribute("src") !== url) {
    img.src = url;
    clearTimeout(img.waiting);
    img.waiting = setTimeout(() => {
      img.dataset.slow = "1";
      $(screen).classList.add("no-art-image");
    }, ART_WAIT_MS);
  }
  $(screen).classList.toggle("no-art-image", !url || Boolean(img.dataset.slow));
}

// An item's albums' covers, for an artist or their "All" list: one fills the space, and
// two to four go in a grid of four, repeated to fill it. They replace what is showing once
// they are ready, or after ART_WAIT_MS. A cover that cannot be loaded is left out, and the
// others take its place, until an item without covers is selected or the list changes.
const gridMissing = new Set();
const GRID_ORDER = { 1: [0], 2: [0, 1, 1, 0], 3: [0, 1, 2, 0], 4: [0, 1, 2, 3] };
let gridKey = "";
let gridContainer = "";
function showGrid(covers) {
  const key = covers.length ? JSON.stringify(covers) : "";
  if (key === gridKey) return;
  gridKey = key;
  if (!key) {
    $("menu").classList.remove("with-grid");
    return;
  }
  const order = GRID_ORDER[Math.min(4, covers.length)];
  const cells = order.map((n) => {
    const cell = document.createElement("div");
    const img = Object.assign(document.createElement("img"), { alt: "" });
    img.addEventListener("error", () => {
      gridMissing.add(covers[n]);
      if (gridKey === key && state) renderAll();
    });
    img.src = covers[n];
    cell.append(img);
    return cell;
  });
  const ready = Promise.allSettled(cells.map((cell) => cell.firstChild.decode()));
  Promise.race([ready, new Promise((done) => setTimeout(done, ART_WAIT_MS))]).then(() => {
    if (gridKey !== key) return; // moved on meanwhile
    const grid = $("menu-art-grid");
    grid.classList.toggle("single", order.length === 1);
    grid.replaceChildren(...cells);
    $("menu").classList.add("with-grid");
    showArt("menu", "menu-art-img", ""); // not left to reappear later
  });
}

function roomLabel() {
  const room = state.room;
  if (!room || !state.multi_room) return "";
  const others = room.group_names.filter((n) => n !== room.name);
  return others.length ? `${room.name} + ${others.length === 1 ? others[0] : others.length}` : room.name;
}

// The status line: "PLAYING  ·  3 OF 12", "PAUSED  ·  RADIO", and the room when there is
// more than one speaker.
// The status line: the track's place in the queue, the source, then the play state, so
// the parts that change least come first. Sonos reports "transitioning" between tracks
// and while buffering, shown as Playing so the word does not flicker away.
const STATE_WORDS = { playing: "Playing", transitioning: "Playing", paused: "Paused", stopped: "Stopped" };
function statusText(pb) {
  const parts = [];
  if (pb?.online) {
    if (pb.source === "library" && pb.queue_position >= 0 && pb.queue_length > 1) parts.push(`${pb.queue_position + 1} of ${pb.queue_length}`);
    if (SOURCE_NAMES[pb.source]) parts.push(SOURCE_NAMES[pb.source]);
    const word = pb.track.title ? STATE_WORDS[pb.state] : "";
    if (word) parts.push(word);
  }
  if (roomLabel()) parts.push(roomLabel());
  return parts.join("  ·  ").toUpperCase();
}

function renderNowPlaying() {
  const np = $("np");
  const pb = state.playback;
  const text = trackText();
  const art = look.art ? artOrEmpty(pb?.online ? pb.track.art_url : "") : "";
  // "At track start" on a television: the cover goes but its space stays, as there is room.
  const keepSpace = tall && look.artwork === "start";
  np.classList.toggle("without-art", !look.art && !keepSpace);
  np.classList.toggle("art-gone", !look.art && keepSpace);
  if (look.art || !keepSpace) showArt("np", "np-art-img", art);
  const paused = Boolean(pb?.online) && pb.state !== "playing";
  np.classList.toggle("paused", paused);

  const status = statusText(pb);
  const ownAlbum = Boolean(tall && text.artist && text.album);
  const slots = [
    { el: $("np-status"), role: "label", present: tall || Boolean(status), drop: 2, tight: true },
    { el: $("np-title"), role: "primary", present: true },
    { el: $("np-artist"), role: "secondary", present: Boolean(text.artist || text.album) },
    { el: $("np-album"), role: "tertiary", present: ownAlbum, drop: 1 },
    { el: $("np-progress"), role: "label", present: Boolean(pb?.online && pb.track.duration > 0), drop: 3, progress: true },
  ];
  const height = tall ? tallBand("np") : setBand("np", Math.min(size.h, unit * (BAND + MARGIN * 2)));
  $("np-column").style.height = tall ? `${height}px` : "";
  const { shown, gap } = fitColumn(slots, height);
  for (const s of slots) s.el.style.display = shown.has(s) ? "" : "none";
  $("np-progress").classList.toggle("thin", slots.at(-1).thin);
  const columnGap = tall ? unit * TALL_GAP : gap;
  $("np-column").style.gap = `${columnGap}px`;
  // The status line sits closer to the title (its box's own negative margin, display.css,
  // plus the difference from the column's gap).
  const statusEl = $("np-status");
  statusEl.style.marginBottom = tall ? "" : `calc(var(--fs-label) * -0.15 + ${unit * MIN_GAP - columnGap}px)`;
  renderUpNext(height, slots.filter((s) => shown.has(s)), columnGap);

  // The status line and times are small, so they use the brighter secondary colour:
  // the muted one cannot be read across a room.
  setLine($("np-status"), "label", "secondary", status, { scroll: false });
  setLine($("np-title"), "primary", paused ? "secondary" : "primary", text.title);
  // The artist and album share a line, so the album stays at the larger text sizes;
  // the album is dimmer, after a dot.
  // On a television the album has a line of its own.
  const [first, second] = text.artist ? [text.artist, ownAlbum ? "" : text.album] : [text.album, ""];
  if (ownAlbum) setLine($("np-album"), "tertiary", "muted", text.album);
  setLine($("np-artist"), "secondary", "secondary", first || "", {
    sub: second ? `· ${second}` : "",
    subRole: "secondary",
    subColor: "muted",
    joined: true,
  });
}

// On a television: "Up next" and as many of the next tracks (up to three, from the
// controller; none with shuffle) as fit the height left over. Each shows its artist only
// when it differs from the current track's, as on a compilation.
function renderUpNext(height, shown, gap) {
  const block = $("np-next");
  const items = tall ? state.up_next || [] : [];
  const used = shown.reduce((sum, s) => sum + (s.thin ? unit * THIN_BAR : slotHeight(s.role)), 0) + gap * shown.length;
  const rowHeight = slotHeight("tertiary") + unit * TALL_ROW_GAP; // as in menus
  const count = Math.min(items.length, Math.floor((height - used - slotHeight("label")) / rowHeight));
  block.style.display = count > 0 ? "" : "none";
  $("np").classList.toggle("with-next", count > 0);
  if (count <= 0) return;
  setLine($("np-next-label"), "label", "secondary", "UP NEXT", { scroll: false });
  const artist = state.playback?.track.artist || "";
  const rows = $("np-next-rows");
  const key = JSON.stringify([items.slice(0, count), artist, lookKey, themeId]);
  if (rows.dataset.key === key) return;
  rows.dataset.key = key;
  const lines = items.slice(0, count).map(() => Object.assign(document.createElement("div"), { className: "line" }));
  rows.replaceChildren(...lines);
  rows.style.rowGap = `${unit * TALL_ROW_GAP}px`;
  block.style.gap = `${unit * TALL_GAP}px`;
  block.style.marginBottom = `${unit * (TALL_ROW_GAP - TALL_GAP)}px`;
  items.slice(0, count).forEach((item, i) => {
    const sub = item.subtitle && item.subtitle !== artist ? item.subtitle : "";
    setLine(lines[i], "tertiary", "secondary", item.title, { sub, scroll: false });
  });
}

// Menus: a header line (where you are, and the position), then the highlighted item
// among dimmer neighbours. Rows keep their places, with empty ones at the ends of the
// list, so only the content moves. As many neighbours as the height allows.
// The menu's header: the trail of lists opened, and the place in this one. When the trail
// is too long, whole levels are left out from its start ("… / PEARL JAM / TEN"), as the end
// says where you are. The last level always shows, fading out if it is too long by itself.
let lastMenuFirst = 0; // the list's first row shown
let trailKey = "";
let trailFrom = 0; // the first level shown
function renderTrail(menu, dots) {
  const crumb = $("menu-crumb");
  const pos = $("menu-pos");
  const levels = menu.breadcrumb;
  const separator = dots ? " / " : "  /  ";
  const draw = () => {
    const text = [...(trailFrom ? ["…"] : []), ...levels.slice(trailFrom)].join(separator).toUpperCase();
    setLine(crumb, "label", "secondary", text, { scroll: false });
  };
  const place = (n) => setLine(pos, "label", "secondary", menu.total > 1 ? `${n} OF ${menu.total}` : "", { scroll: false });
  const key = JSON.stringify([levels, menu.total, size.w, lookKey, $("menu").classList.contains("without-art")]);
  if (key !== trailKey) {
    trailKey = key;
    // Room for the widest place, so the trail does not change while moving down the list.
    pos.style.minWidth = "";
    place("0".repeat(String(menu.total).length));
    pos.style.minWidth = `${pos.offsetWidth}px`;
    trailFrom = 0;
    draw();
    while (crumb.classList.contains("overflowing") && trailFrom < levels.length - 1) {
      trailFrom += 1;
      draw();
    }
  }
  place(menu.cursor + 1);
  draw();
}

function renderMenu() {
  const menu = state.menu;
  if (!menu) return;
  const byIndex = new Map(menu.items.map((item) => [item.index, item]));
  const selected = byIndex.get(menu.cursor);
  const listHasArt = menu.items.some((item) => item.art_url || item.covers?.length);
  // On a television a list without artwork shows the cover of what is playing, so the text
  // is in the same place on every screen.
  const withArt = look.artwork !== "off" && (listHasArt || tall);
  const playingArt = tall && !listHasArt && state.playback?.online ? state.playback.track.art_url : "";
  const menuEl = $("menu");
  menuEl.classList.toggle("without-art", !withArt);
  const offered = (withArt && !selected?.art_url && selected?.covers) || [];
  if (!offered.length || gridContainer !== menu.container_id) gridMissing.clear();
  gridContainer = menu.container_id;
  const covers = offered.filter((url) => !gridMissing.has(url));
  showGrid(covers);
  if (!covers.length) showArt("menu", "menu-art-img", withArt ? artOrEmpty(selected?.art_url || playingArt) : "");

  const height = tall ? tallBand("menu") : setBand("menu", size.h);
  const column = menuEl.querySelector(".column");
  column.style.height = `${height}px`;
  const dots = look.face === "dots";
  renderTrail(menu, dots);

  const selectedHeight = slotHeight("primary");
  const rowHeight = slotHeight("tertiary") + unit * (tall ? TALL_ROW_GAP : MIN_GAP);
  const headerGap = unit * (tall ? TALL_GAP : MIN_GAP); // on a television, as Now Playing's title
  column.style.gap = tall ? `${headerGap}px` : "";
  const space = height - slotHeight("label") - headerGap;
  const neighbours = Math.max(0, Math.floor((space - selectedHeight) / rowHeight));
  const above = Math.floor(neighbours / 2);
  // On the panel the highlight stays in the middle. On a television a list starts at the
  // top: the highlight moves down to the middle, and then the list moves past it.
  const first = tall
    ? Math.max(0, Math.min(menu.cursor - above, menu.total - 1 - neighbours))
    : menu.cursor - above;
  const list = $("menu-list");
  list.style.height = `${selectedHeight + neighbours * rowHeight}px`;

  const key = JSON.stringify([menu.container_id, menu.depth, menu.cursor, menu.items, neighbours, lookKey, themeId]);
  if (key === lastMenuKey) return;
  const previous = lastMenuKey ? JSON.parse(lastMenuKey) : null;
  const moved = first - lastMenuFirst;
  lastMenuKey = key;
  lastMenuFirst = first;

  const rows = Object.assign(document.createElement("div"), { className: "menu-rows" });
  const fills = [];
  for (let i = first; i <= first + neighbours; i++) {
    const item = byIndex.get(i);
    const isSelected = i === menu.cursor;
    const row = Object.assign(document.createElement("div"), { className: "menu-row" });
    row.style.height = `${isSelected ? selectedHeight : rowHeight}px`;
    rows.append(row);
    if (!item) continue;
    row.classList.toggle("selected", isSelected);
    row.classList.toggle("note", item.kind === "note");
    const name = Object.assign(document.createElement("div"), { className: "line" });
    row.append(name);
    // A setting's value, or an arrow on an item that opens, sits at the end of the row.
    const setting = item.kind === "setting" && item.subtitle;
    // On a television a song's artist shows only when it is not the album's or the list's.
    const known = tall && item.kind === "track" && item.subtitle === menu.artist;
    const sub = setting || known ? "" : item.subtitle || "";
    const endText = setting ? item.subtitle : isSelected && item.browsable ? (dots ? ">" : "›") : "";
    const end = endText ? row.appendChild(Object.assign(document.createElement("div"), { className: "line end" })) : null;
    fills.push(() => {
      if (end) setLine(end, isSelected ? "secondary" : "tertiary", isSelected ? "secondary" : "muted", endText, { scroll: false });
      if (isSelected) setLine(name, "primary", "primary", item.title, { sub });
      else setLine(name, "tertiary", "muted", item.title, { sub: tall ? sub : "", subRole: "label", subColor: "muted", scroll: false });
    });
  }
  list.replaceChildren(rows);
  for (const fill of fills) fill(); // once in place, so widths are known

  // Slide when the list moves by one row.
  if (previous && previous[0] === menu.container_id && previous[1] === menu.depth) {
    if (Math.abs(moved) === 1) {
      rows.style.transition = "none";
      rows.style.transform = `translateY(${moved * rowHeight}px)`;
      rows.getBoundingClientRect();
      rows.style.transition = "";
      rows.style.transform = "translateY(0)";
    }
  }
}

function clockStrings() {
  const tz = state.clock.timezone;
  const now = new Date();
  const time = new Intl.DateTimeFormat("en-GB", {
    timeZone: tz, hour: state.clock.h24 ? "2-digit" : "numeric", minute: "2-digit", hourCycle: state.clock.h24 ? "h23" : "h12",
  }).format(now).replace(/\s?[ap]m$/i, "");
  // "Wednesday 30th December": the day gets its suffix, as dates are usually written here.
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: tz, weekday: "long", day: "numeric", month: "long" }).formatToParts(now);
  const date = parts.map((p) => (p.type === "day" ? p.value + ordinal(Number(p.value)) : p.value)).join("");
  return { time, date: date.replace(",", "") };
}

function ordinal(day) {
  if (day >= 11 && day <= 13) return "th";
  return { 1: "st", 2: "nd", 3: "rd" }[day % 10] || "th";
}

function renderClock() {
  const { time, date } = clockStrings();
  const showDate = state.clock.show_date;
  const key = `${time}|${showDate ? date : ""}|${size.w}|${size.h}`;
  if (key === lastClock) return;
  lastClock = key;
  const ps = pixelScale();
  const pitch = fitPitch(time, unit * (showDate ? 6.2 : 7.2) * (tall ? 1.3 : 1), undefined, true);
  lastClockPitch = pitch;
  renderDots($("clock-time"), time, { pitch, color: COLORS.primary, scale: ps, monoDigits: true, glow: 0.7 });
  const dateCanvas = $("clock-date");
  dateCanvas.style.display = showDate ? "block" : "none";
  if (showDate) {
    const datePitch = fitPitch(date, unit * 2.4 * (tall ? 1.3 : 1));
    renderDots(dateCanvas, date, { pitch: datePitch, color: COLORS.muted, scale: ps, glow: 0.3, descent: 2 });
    dateCanvas.style.marginBottom = `${-2 * datePitch}px`;
  }
}

// Volume: "Volume 24" above a bar, segments as text or a dot-matrix bar as the original
// drew it. Messages: one line, shrunk if it would not fit.
function renderOverlay() {
  const ov = state.overlay;
  const el = $("overlay");
  clearTimeout(overlayTimer);
  const remaining = ov ? ov.until - conn.serverNow() * 1000 : 0;
  if (!ov || remaining <= 0) {
    el.classList.remove("active");
    return;
  }
  el.className = `overlay active ${ov.kind}`;
  setBand("overlay", Math.min(size.h, unit * BAND));
  const line = $("ov-line");
  if (ov.kind === "volume") {
    el.classList.toggle("muted", Boolean(ov.muted));
    const label = ov.muted ? "Volume  ·  muted" : ov.at_limit ? "Volume  ·  limit" : "Volume";
    setLine(line, "secondary", "secondary", label, { scroll: false });
    // Room for the most digits the level can have (up to the limit), so the bar keeps its
    // length as the level changes; the number sits at the right.
    const digits = String(Math.max(ov.volume, ov.maximum || 100)).length;
    const pitch = (roleSize("secondary") * CAP) / DOT_CAP;
    $("ov-level").style.minWidth = look.face === "dots" ? `${digits * 6 * pitch + Math.ceil(pitch * 0.6) * 2}px` : `${digits}ch`;
    setLine($("ov-level"), "secondary", ov.muted ? "muted" : "primary", String(ov.volume), { scroll: false, mono: true });
    renderVolumeBar(ov);
  } else {
    setLine(line, "primary", "primary", ov.text ?? "", { scroll: false, fit: true });
  }
  overlayTimer = setTimeout(() => el.classList.remove("active"), remaining);
}

function renderVolumeBar(ov) {
  const fraction = ov.muted ? 0 : ov.volume / 100;
  const limit = ov.maximum ? Math.min(1, ov.maximum / 100) : 1;
  $("ov-fill").style.transform = `scaleX(${fraction})`;
  // The shaded part past the limit, as a share of the inside of the bar.
  $("ov-limit").style.left = `calc(var(--bar-step) * 1.5 + (100% - var(--bar-step) * 3) * ${limit})`;
  $("ov-limit").style.display = limit < 1 ? "" : "none";
  if (look.face === "dots") {
    drawDotBar($("ov-dots"), fraction, roleSize("secondary"), { limit, color: ov.muted ? "muted" : "primary" });
  }
}

// ---------- Live progress ----------

function elapsedNow(pb) {
  if (!pb) return 0;
  let elapsed = pb.elapsed;
  if (pb.state === "playing") elapsed += conn.serverNow() - pb.sampled_at;
  return pb.track.duration ? Math.min(elapsed, pb.track.duration) : elapsed;
}

function tick() {
  if (!state || screenOff()) return;
  if (sizedFor !== windowKey()) return resized(); // draws everything, including this
  const pb = state.playback;
  const screen = activeScreen();
  if (screen === "clock") renderClock();
  if (screen !== "np" || !pb || !pb.online || !pb.track.duration) return;
  const elapsed = elapsedNow(pb);
  const fraction = Math.max(0, Math.min(1, elapsed / pb.track.duration));
  $("np-bar-fill").style.transform = `scaleX(${fraction})`;
  if ($("np-progress").classList.contains("thin")) return;
  if (look.face === "dots") drawDotBar($("np-bar-dots"), fraction, roleSize("label"));
  setLine($("np-elapsed"), "label", "secondary", formatTime(elapsed), { scroll: false, mono: true });
  setLine($("np-remaining"), "label", "secondary", `-${formatTime(Math.max(0, pb.track.duration - elapsed))}`, { scroll: false, mono: true });
}

// A bar in dots, as the original Squeezebox drew it, for a line of the given size (at
// its pitch): the outline's top and bottom rows and end columns, and the bar on the middle
// three rows. Past `limit` (a share of the inside) the middle rows show faintly. Redrawn
// only when a column changes or the size does.
function drawDotBar(canvas, fraction, fontPx, { limit = 1, color = "primary" } = {}) {
  const width = canvas.parentElement.clientWidth;
  const pitch = (fontPx * CAP) / DOT_CAP;
  const pad = Math.ceil(pitch * 0.6);
  const count = Math.max(6, Math.floor((width - pad * 2) / pitch));
  const inner = count - 4;
  const lit = Math.round(inner * fraction);
  const allowed = Math.round(inner * limit);
  const key = JSON.stringify([width, pitch, lit, allowed, color, themeId]);
  if (canvas.dataset.key === key) return;
  canvas.dataset.key = key;
  const scale = pixelScale();
  const w = Math.ceil(count * pitch + pad * 2);
  const h = Math.ceil(7 * pitch + pad * 2);
  canvas.width = Math.ceil(w * scale);
  canvas.height = Math.ceil(h * scale);
  canvas.style.width = `${w}px`;
  canvas.style.height = `${h}px`;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const radius = pitch * 0.36;
  const draw = (fill, glow, cells) => {
    ctx.beginPath();
    ctx.fillStyle = fill;
    ctx.shadowColor = fill;
    ctx.shadowBlur = pitch * glow;
    for (const [x, y] of cells) {
      const cx = pad + x * pitch + pitch / 2;
      const cy = pad + y * pitch + pitch / 2;
      ctx.moveTo(cx + radius, cy);
      ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    }
    ctx.fill();
  };
  const outline = [];
  for (let x = 0; x < count; x++) outline.push([x, 0], [x, 6]);
  for (let y = 1; y < 6; y++) outline.push([0, y], [count - 1, y]);
  draw(COLORS.secondary, DOT_GLOW.secondary, outline);
  const beyond = [];
  for (let x = 2 + allowed; x < 2 + inner; x++) beyond.push([x, 3]);
  if (beyond.length) draw(COLORS.track, 0, beyond);
  const bar = [];
  for (let x = 2; x < 2 + lit; x++) bar.push([x, 2], [x, 3], [x, 4]);
  draw(COLORS[color], DOT_GLOW[color], bar);
}

setInterval(tick, 250);
// Text measured before its font arrived is the wrong width: measure it all again. Faces
// load when first chosen, so this can happen long after the page has started.
function remeasure() {
  resetScrollers();
  trailKey = "";
  lastMenuKey = "";
  $("np-next-rows").dataset.key = "";
  if (state) renderAll();
}
document.fonts.ready.then(remeasure);
document.fonts.addEventListener("loadingdone", remeasure);
