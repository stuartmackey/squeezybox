// Appliance display: renders server state. Holds no application logic of its own.

import { Connection, attachKeyboard, formatTime } from "./client.js";
import { DemoConnection } from "./demo.js";
import { columns as dotColumns, render as renderDots, renderBar } from "./dotmatrix.js";
import { resetScrollers, scrollText } from "./scroll.js";
import { Simulation } from "./simulate.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const stage = $("stage");

// Classic mode dot pitches, in --u. The text block is kept much wider than it is tall,
// like the original Squeezebox's 320 x 32 display, leaving black above and below.
const CLASSIC_PITCH = 3.0; // title
const CLASSIC_SMALL = 1.5; // status line and time
const CLASSIC_SUB = 1.75; // artist and album
// Tall screens (a television) keep the strip panel's type size, set by the width, and use
// the extra height for longer lists. Anything narrower than 2.5:1 counts as tall.
const TALL_RATIO = 2.5;
const PANEL_RATIO = 515 / 1920;
// Menu rows shown above and below the highlighted one.
const MENU_ROWS = { strip: [1, 2], tall: [4, 6] };
// Classic menus on a television: a dot-matrix list with this many rows above and below.
const CLASSIC_MENU_ROWS = [4, 4];
const CLASSIC_LIST = 1.6; // dot pitch of the other rows in that list, in --u

// Set from the server's colour scheme (Settings > Colour); turquoise until then.
let COLORS = { primary: "#83fffa", secondary: "#55c9c5", muted: "#317e7b", track: "#183a3a" };
let themeId = "";
const SOURCE_NAMES = { spotify: "Spotify", radio: "Radio", line_in: "Line-in", tv: "TV", streaming: "Streaming" };
const ICONS = {
  playing: '<svg viewBox="0 0 10 12"><path d="M0 0L10 6L0 12Z"/></svg>',
  paused: '<svg viewBox="0 0 10 12"><rect width="3.5" height="12"/><rect x="6.5" width="3.5" height="12"/></svg>',
  stopped: '<svg viewBox="0 0 12 12"><rect width="12" height="12"/></svg>',
};

let state = null;
let size = { w: 1920, h: 515 };
let resolutionOverride = params.get("res");
let unit = 5.15;
let scale = 1;
let tall = false;
let overlayTimer = null;
let lastMenuKey = "";
let lastClock = "";
let lastClassic = "";
let lastClockPitch = 0;

watchArt("np-art-img", () => $("np").classList.add("no-art"));
watchArt("menu-art-img", (img) => (img.style.visibility = "hidden"));

const showOnline = (online) => $("offline").classList.toggle("active", !online);
const conn = params.has("demo")
  ? new DemoConnection(onState, showOnline, params)
  : new Connection(onState, showOnline);

// Physical display simulation (simulate.js): never on the /dev preview. The address can
// force it on or off and choose the profile and layout, for testing.
const simOverrides = {};
if (params.has("sim")) simOverrides.enabled = params.get("sim") === "1";
for (const key of ["profile", "layout"]) if (params.has(key)) simOverrides[key] = params.get(key);
for (const key of ["enclosure", "calibrate", "diagnostics", "large_alternate"]) {
  if (params.has(key)) simOverrides[key] = params.get(key) === "1";
}
for (const key of ["calibration", "hybrid_seconds"]) if (params.has(key)) simOverrides[key] = Number(params.get(key));
const sim = new Simulation({ allowed: !params.has("preview"), overrides: simOverrides, send: (action, args) => conn.send(action, args) });
let simLayout = null;

if (!params.has("demo")) {
  attachKeyboard(window, (action, args) => conn.send(action, args), (key, code, action) => conn.reportKey(key, code, action));
}

// ---------- Layout ----------

// TV mode fills the window, whatever its size; otherwise the stage is the panel's
// resolution (or the /dev preview's choice), scaled to fit.
// With display simulation on, the stage is a candidate panel's native resolution, scaled
// to that panel's physical size on the television.
function applySize() {
  const key = resolutionOverride || state?.resolution || "1920x515";
  const geo = sim.geometry();
  const [w, h] = geo ? [geo.w, geo.h] : state?.tv_mode ? [innerWidth, innerHeight] : key.split("x").map(Number);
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
  lastClassic = "";
  lastClassicMenu = "";
  for (const el of document.querySelectorAll(".marquee")) el.dataset.key = "";
  resetScrollers();
  alternation.key = "";
  if (!params.has("preview")) conn.reportDisplay?.(sim.report(stage));
}

addEventListener("resize", () => {
  applySize();
  if (state) renderAll();
});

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

// ---------- Marquee ----------

function setMarquee(container, text) {
  const track = container.querySelector(".marquee-track");
  const key = `${text}|${size.w}`;
  if (container.dataset.key === key) return;
  container.dataset.key = key;
  container.classList.remove("scrolling");
  track.replaceChildren(Object.assign(document.createElement("span"), { textContent: text }));
  requestAnimationFrame(() => {
    const first = track.firstElementChild;
    const overflow = first.scrollWidth - container.clientWidth;
    if (overflow <= 2) return;
    const gap = unit * 14;
    const distance = first.scrollWidth + gap;
    track.append(Object.assign(document.createElement("span"), { textContent: text }));
    const speed = unit * 11; // px per second
    container.style.setProperty("--distance", `${-distance}px`);
    container.style.setProperty("--duration", `${distance / speed / 0.82}s`);
    container.classList.add("scrolling");
  });
}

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
  lastClassic = "";
  lastClassicMenu = "";
  $("classic-time").dataset.text = "";
}

function onState(next) {
  const firstState = state === null;
  const resolutionChanged = state?.resolution !== next.resolution || state?.tv_mode !== next.tv_mode;
  acknowledgeKey(next);
  state = next;
  applyTheme(next.theme);
  const simChanged = sim.update(next.simulation);
  // Choosing the hybrid layout starts it on the artwork, as a new track would.
  if (sim.layout() !== simLayout) {
    simLayout = sim.layout();
    hybrid.key = null;
  }
  if (firstState || resolutionChanged || simChanged) applySize();
  renderAll();
}

// The display mode, or the one a simulated layout stands for: menus, overlays and
// messages follow it, as they follow the display mode.
function displayMode() {
  switch (sim.layout()) {
    case "artwork": return "artwork";
    case "classic": return "classic";
    case "hybrid": return hybridPhase() === "art" ? "artwork" : "classic";
    case "large": return "minimal";
    default: return state.mode;
  }
}

function activeScreen() {
  if (state.standby) return "clock";
  const mode = displayMode();
  if (state.view === "menu") return mode === "classic" ? "cmenu" : "menu";
  if (sim.layout() === "standby") return "clock";
  if (sim.layout() === "large") return "large";
  return mode === "classic" ? "classic" : "np";
}

// Hybrid layout: artwork and track details when a track starts, then Classic after the
// chosen time. Only a different track restarts it, not other updates (artwork arriving,
// elapsed time, pausing).
const hybrid = { key: null, start: 0, timer: null };
function hybridPhase() {
  const pb = state.playback;
  const t = pb?.track;
  const key = pb?.online ? JSON.stringify([state.room?.id, t.title, t.artist, t.album, t.station, pb.queue_position]) : "offline";
  const now = performance.now();
  if (key !== hybrid.key) {
    hybrid.key = key;
    hybrid.start = now;
  }
  const left = hybrid.start + sim.settings.hybrid_seconds * 1000 - now;
  clearTimeout(hybrid.timer);
  if (left <= 0) return "classic";
  hybrid.timer = setTimeout(() => {
    stage.classList.add("slow-fade");
    renderAll();
    setTimeout(() => stage.classList.remove("slow-fade"), 1600);
  }, left + 20);
  return "art";
}

function renderAll() {
  const screen = activeScreen();
  for (const id of ["np", "classic", "menu", "cmenu", "clock", "large"]) $(id).classList.toggle("active", id === screen);
  $("dimmer").style.opacity = String(1 - (state.brightness ?? 1));
  if (screen === "np") {
    renderNowPlaying();
    renderUpNext();
  }
  if (screen === "classic") renderClassic();
  if (screen === "menu") renderMenu();
  if (screen === "cmenu") renderClassicMenu();
  if (screen === "clock") renderClock(true);
  if (screen === "large") renderLarge();
  renderOverlay();
  tick();
  sim.render({ stage, screen, ...capHeight(screen) });
}

// The main line's capital height in stage pixels, for the simulation's diagnostics.
// A dot-matrix capital is seven dots high: six pitches plus a dot.
function capHeight(screen) {
  const dots = (pitch) => pitch * 6.72;
  const font = (selector) => parseFloat(getComputedStyle(document.querySelector(selector)).fontSize) * 0.705;
  switch (screen) {
    case "np": return { capHeight: font(".np-title"), capLabel: "title" };
    case "classic": return { capHeight: dots(unit * CLASSIC_PITCH), capLabel: "title" };
    case "cmenu": return { capHeight: dots(unit * CLASSIC_PITCH), capLabel: "highlighted item" };
    case "clock": return { capHeight: dots(lastClockPitch), capLabel: "time" };
    case "menu": return { capHeight: unit * 15 * 0.705, capLabel: "highlighted item" };
    case "large": return { capHeight: font(sim.settings.large_alternate ? "#large-single" : "#large-title"), capLabel: "title" };
    default: return {};
  }
}

function trackText() {
  const pb = state.playback;
  const room = state.room;
  if (!room) return { title: "No Sonos rooms found", artist: "Check the speakers are switched on", album: "" };
  if (!pb || !pb.online) return { title: `${room.name} isn't responding`, artist: "Trying to reconnect", album: "" };
  const t = pb.track;
  if (!t.title && pb.state === "stopped") return { title: "Nothing playing", artist: room.name, album: "Choose some music from the menu" };
  if (pb.source === "radio") {
    const hasSong = t.title && t.title !== t.station;
    return { title: t.title || t.station, artist: hasSong ? t.artist : "", album: hasSong ? t.station : "" };
  }
  return { title: t.title || "Unknown track", artist: t.artist, album: t.album };
}

// Artwork that failed to load is remembered, so later renders show the placeholder
// instead of re-showing a broken image.
const failedArt = new Set();
function artOrEmpty(url) {
  return url && !failedArt.has(url) ? url : "";
}
function watchArt(id, onFail) {
  const img = $(id);
  img.addEventListener("error", () => {
    const src = img.getAttribute("src");
    if (src) failedArt.add(src);
    onFail(img);
  });
}

function roomLabel() {
  const room = state.room;
  if (!room) return "";
  const others = room.group_names.filter((n) => n !== room.name);
  return others.length ? `${room.name} + ${others.length === 1 ? others[0] : others.length}` : room.name;
}

function renderNowPlaying() {
  const np = $("np");
  const pb = state.playback;
  const text = trackText();
  const minimal = displayMode() === "minimal";
  np.classList.toggle("minimal", minimal);
  setMarquee(document.querySelector(".np-title"), text.title);
  setMarquee(document.querySelector(".np-artist"), text.artist || "");
  setMarquee(document.querySelector(".np-album"), text.album || "");

  const art = artOrEmpty(pb?.online ? pb.track.art_url : "");
  const img = $("np-art-img");
  if (art) {
    if (img.getAttribute("src") !== art) img.src = art;
    np.classList.remove("no-art");
  } else {
    img.removeAttribute("src");
    np.classList.add("no-art");
  }
  np.classList.toggle("hide-art", minimal && !art);

  $("np-room").textContent = roomLabel();
  const status = pb?.online ? pb.state : "";
  const source = SOURCE_NAMES[pb?.source] || "";
  $("np-status").innerHTML = status ? `${ICONS[status] || ""}${source ? `<span>${source}</span>` : ""}` : "";
  np.classList.toggle("paused", status === "paused" || status === "stopped");
  const showProgress = pb?.online && pb.track.duration > 0;
  $("np-progress").classList.toggle("hidden", !showProgress);
}

function renderUpNext() {
  const items = tall && state.mode === "artwork" ? state.up_next || [] : [];
  const artist = state.playback?.track.artist || "";
  $("np-next").classList.toggle("active", items.length > 0);
  const key = JSON.stringify([items, artist]);
  const list = $("np-next-list");
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  list.replaceChildren(
    ...items.map((item) => {
      const row = Object.assign(document.createElement("div"), { className: "np-next-row" });
      row.append(Object.assign(document.createElement("span"), { className: "np-next-title", textContent: item.title }));
      // The artist is shown only when it differs from the current track's, as on a compilation.
      if (item.subtitle && item.subtitle !== artist) row.append(Object.assign(document.createElement("span"), { className: "np-next-sub", textContent: item.subtitle }));
      return row;
    }),
  );
}

// The original's status line: "NOW PLAYING (4 OF 13)", "PAUSED", or the room when idle.
function classicStatus(pb) {
  if (!pb?.online) return roomLabel().toUpperCase();
  const label = { playing: "NOW PLAYING", paused: "PAUSED" }[pb.state];
  if (!label) return roomLabel().toUpperCase();
  const count = pb.source === "library" && pb.queue_position >= 0 && pb.queue_length > 1
    ? ` (${pb.queue_position + 1} OF ${pb.queue_length})` : "";
  const source = SOURCE_NAMES[pb.source] && pb.source !== "library" ? ` - ${SOURCE_NAMES[pb.source].toUpperCase()}` : "";
  return label + count + source;
}

function renderClassic() {
  const pb = state.playback;
  const text = trackText();
  const line1 = classicStatus(pb);
  const position = pb?.online && pb.source === "library" && pb.queue_position >= 0 ? `${pb.queue_position + 1}. ` : "";
  const title = position + (text.title || "");
  const line3 = [text.artist, text.album].filter(Boolean).join(" - ");
  const upNext = tall ? state.up_next || [] : [];
  const key = JSON.stringify([line1, title, line3, size, upNext, themeId]);
  const timed = pb?.online && pb.track.duration > 0;
  $("classic").classList.toggle("no-progress", !timed);
  // Untimed (radio): no time or progress box, so the status line has the whole width.
  $("classic-time").style.display = timed ? "" : "none";
  if (key === lastClassic) return;
  lastClassic = key;
  const ps = pixelScale();
  renderDots($("classic-line1"), line1, { pitch: unit * CLASSIC_SMALL, color: COLORS.secondary, scale: ps, glow: 0.4 });
  // Our panel is taller than the original's, so the artist and album get a line of their own.
  const subPitch = tall ? CLASSIC_LIST : CLASSIC_SUB;
  renderDots($("classic-line3"), line3, { pitch: unit * subPitch, color: COLORS.secondary, scale: ps, glow: 0.4 });
  renderClassicQueue(pb, upNext, ps);

  const scroller = $("classic-scroll");
  scroller.querySelectorAll("canvas:not(#classic-line2)").forEach((c) => c.remove());
  const main = $("classic-line2");
  const pitch = unit * CLASSIC_PITCH;
  const { width } = renderDots(main, title, { pitch, color: COLORS.primary, scale: ps });
  loopIfLong(scroller, main, width, pitch, size.w - unit * 12);
}

// On a television, Classic Now Playing is laid out like a Classic menu, so moving
// between them is seamless: the title sits where a menu's highlighted item does, with
// empty rows above and the next tracks dimmed below, numbered as in the queue.
function renderClassicQueue(pb, upNext, ps) {
  const [above, below] = CLASSIC_MENU_ROWS;
  const row = (text) => {
    const canvas = document.createElement("canvas");
    renderDots(canvas, text, { pitch: unit * CLASSIC_LIST, color: COLORS.muted, scale: ps, glow: 0 });
    return canvas;
  };
  if (!tall) {
    $("classic-above").replaceChildren();
    $("classic-next").replaceChildren();
    return;
  }
  $("classic-above").replaceChildren(...Array.from({ length: above }, () => row("")));
  const first = (pb?.queue_position ?? 0) + 2;
  const next = Array.from({ length: below }, (_, i) => (upNext[i] ? row(`${first + i}. ${upNext[i].title}`) : row("")));
  $("classic-next").replaceChildren(...next);
}

// Dot-matrix text too wide for its line scrolls round, as on the original: a copy is
// placed after it and the pair slides left on a loop.
function loopIfLong(scroller, canvas, width, pitch, clipWidth) {
  scroller.classList.remove("scrolling");
  if (width <= clipWidth) return;
  const copy = document.createElement("canvas");
  copy.width = canvas.width;
  copy.height = canvas.height;
  copy.style.cssText = canvas.style.cssText + `;margin-left:${pitch * 3}px`;
  copy.getContext("2d").drawImage(canvas, 0, 0);
  scroller.append(copy);
  const distance = width + pitch * 3;
  scroller.style.setProperty("--distance", `${-distance}px`);
  scroller.style.setProperty("--duration", `${distance / (pitch * 2.6)}s`); // about 2.6 dot columns a second
  scroller.classList.add("scrolling");
}

// Classic menus. The strip panel shows what the original did: the breadcrumb and
// position small, the highlighted item large with an arrow if it opens, and its
// subtitle beneath. A television shows a list, the highlighted item large among dimmer
// neighbours, which stay in fixed rows so the list does not jump.
let lastClassicMenu = "";
function renderClassicMenu() {
  const menu = state.menu;
  if (!menu) return;
  const key = JSON.stringify([menu.breadcrumb, menu.cursor, menu.total, menu.items, size, tall, themeId]);
  if (key === lastClassicMenu) return;
  lastClassicMenu = key;
  const ps = pixelScale();
  const small = { pitch: unit * CLASSIC_SMALL, color: COLORS.secondary, scale: ps, glow: 0.4 };
  renderDots($("cmenu-crumb"), menu.breadcrumb.join(" / ").toUpperCase(), small);
  renderDots($("cmenu-pos"), menu.total > 1 ? `${menu.cursor + 1} OF ${menu.total}` : "", small);

  const byIndex = new Map(menu.items.map((item) => [item.index, item]));
  const rows = [];
  const selectedRows = (item) => {
    const row = Object.assign(document.createElement("div"), { className: "cmenu-row cmenu-selected" });
    const clip = Object.assign(document.createElement("div"), { className: "classic-clip" });
    const scroller = Object.assign(document.createElement("div"), { className: "classic-scroll" });
    const canvas = document.createElement("canvas");
    scroller.append(canvas);
    clip.append(scroller);
    row.append(clip);
    const pitch = unit * CLASSIC_PITCH;
    const { width } = renderDots(canvas, item?.title ?? "", { pitch, color: COLORS.primary, scale: ps });
    let arrowWidth = 0;
    // A setting's value sits at the end of its own line, so it does not read as an item.
    if (item?.kind === "setting" && item.subtitle) {
      const value = document.createElement("canvas");
      arrowWidth = renderDots(value, item.subtitle, { pitch: unit * CLASSIC_SUB, color: COLORS.secondary, scale: ps, glow: 0.4 }).width;
      row.append(value);
    } else if (item?.browsable) {
      const arrow = document.createElement("canvas");
      arrowWidth = renderDots(arrow, ">", { pitch, color: COLORS.secondary, scale: ps, glow: 0.4 }).width;
      row.append(arrow);
    }
    rows.push(row);
    // Long names scroll once laid out, when the line's width is known.
    requestAnimationFrame(() => loopIfLong(scroller, canvas, width, pitch, clip.clientWidth || size.w - unit * 12 - arrowWidth));
    if (item?.subtitle && item.kind !== "setting") {
      const sub = Object.assign(document.createElement("div"), { className: "cmenu-row cmenu-sub" });
      const subCanvas = document.createElement("canvas");
      // On a television the subtitle matches the list rows, so the rows keep their places.
      const subPitch = tall ? CLASSIC_LIST : CLASSIC_SUB;
      renderDots(subCanvas, item.subtitle, { pitch: unit * subPitch, color: COLORS.secondary, scale: ps, glow: 0.4 });
      sub.append(subCanvas);
      rows.push(sub);
    }
  };
  const plainRow = (item) => {
    const row = Object.assign(document.createElement("div"), { className: "cmenu-row cmenu-other" });
    const canvas = document.createElement("canvas");
    // An empty row still has a line's height, keeping the highlighted row in place.
    renderDots(canvas, item?.title ?? "", { pitch: unit * CLASSIC_LIST, color: COLORS.muted, scale: ps, glow: 0 });
    row.append(canvas);
    if (item?.kind === "setting" && item.subtitle) {
      const value = document.createElement("canvas");
      renderDots(value, item.subtitle, { pitch: unit * CLASSIC_LIST, color: COLORS.muted, scale: ps, glow: 0 });
      row.append(value);
    }
    rows.push(row);
  };
  if (tall) {
    const [above, below] = CLASSIC_MENU_ROWS;
    for (let i = menu.cursor - above; i < menu.cursor; i++) plainRow(byIndex.get(i));
    selectedRows(byIndex.get(menu.cursor));
    // In lists where some items have a line beneath them (an album's artist), the others
    // get an empty one, so the rows below keep their places as the highlight moves.
    const hasSub = (item) => item?.subtitle && item.kind !== "setting";
    if (menu.items.some(hasSub) && !hasSub(byIndex.get(menu.cursor))) plainRow(null);
    for (let i = menu.cursor + 1; i <= menu.cursor + below; i++) plainRow(byIndex.get(i));
  } else {
    selectedRows(byIndex.get(menu.cursor));
    // Always a line beneath, as on Now Playing, so the two are the same height.
    const current = byIndex.get(menu.cursor);
    if (!current?.subtitle || current.kind === "setting") {
      const sub = Object.assign(document.createElement("div"), { className: "cmenu-row cmenu-sub" });
      const empty = document.createElement("canvas");
      renderDots(empty, "", { pitch: unit * CLASSIC_SUB, color: COLORS.secondary, scale: ps });
      sub.append(empty);
      rows.push(sub);
    }
  }
  $("cmenu-rows").replaceChildren(...rows);
}

function renderMenu() {
  const menu = state.menu;
  if (!menu) return;
  $("menu-crumb").textContent = menu.breadcrumb.join("  /  ");
  $("menu-pos").textContent = menu.total > 1 ? `${menu.cursor + 1} of ${menu.total}` : "";

  const byIndex = new Map(menu.items.map((item) => [item.index, item]));
  const selected = byIndex.get(menu.cursor);
  const withArt = menu.items.some((item) => item.art_url);
  const menuEl = $("menu");
  menuEl.classList.toggle("no-art", !withArt);
  menuEl.classList.toggle("minimal", displayMode() === "minimal");
  const img = $("menu-art-img");
  const selectedArt = artOrEmpty(selected?.art_url);
  if (withArt && selectedArt) {
    if (img.getAttribute("src") !== selectedArt) img.src = selectedArt;
    img.style.visibility = "visible";
  } else {
    img.removeAttribute("src");
    img.style.visibility = "hidden";
  }

  const key = JSON.stringify([menu.container_id, menu.depth, menu.cursor, menu.items, tall]);
  if (key === lastMenuKey) return;
  const previous = lastMenuKey ? JSON.parse(lastMenuKey) : null;
  lastMenuKey = key;

  const rows = document.createElement("div");
  rows.className = "menu-rows";
  const [above, below] = MENU_ROWS[tall ? "tall" : "strip"];
  for (let i = menu.cursor - above; i <= menu.cursor + below; i++) {
    const item = byIndex.get(i);
    const row = document.createElement("div");
    row.className = "menu-row";
    if (item) {
      if (i === menu.cursor) row.classList.add("selected");
      if (item.kind === "note") row.classList.add("note");
      const title = Object.assign(document.createElement("span"), { className: "menu-title", textContent: item.title });
      row.append(title);
      if (item.subtitle) row.append(Object.assign(document.createElement("span"), { className: "menu-sub", textContent: item.subtitle }));
      if (i === menu.cursor && item.browsable) row.append(Object.assign(document.createElement("span"), { className: "menu-more", textContent: "›" }));
    }
    rows.append(row);
  }
  const list = $("menu-list");
  list.replaceChildren(rows);

  // Slide one row when moving within the same list.
  if (previous && previous[0] === menu.container_id && previous[1] === menu.depth) {
    const delta = menu.cursor - previous[2];
    if (Math.abs(delta) === 1) {
      rows.style.transition = "none";
      rows.style.transform = `translateY(${delta * unit * 15}px)`;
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

function renderClock(force = false) {
  const { time, date } = clockStrings();
  const showDate = state.clock.show_date;
  const key = `${time}|${showDate ? date : ""}|${size.w}|${size.h}`;
  if (!force && key === lastClock) return;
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
    renderDots(dateCanvas, date, { pitch: datePitch, color: COLORS.muted, scale: ps, glow: 0.3 });
  }
}

function renderOverlay() {
  const ov = state.overlay;
  const el = $("overlay");
  clearTimeout(overlayTimer);
  const remaining = ov ? ov.until - conn.serverNow() * 1000 : 0;
  if (!ov || remaining <= 0) {
    el.classList.remove("active");
    return;
  }
  const classic = displayMode() === "classic";
  el.className = `overlay active ${ov.kind}${classic ? " classic" : ""}`;
  if (classic) {
    renderClassicOverlay(ov);
  } else if (ov.kind === "volume") {
    el.classList.toggle("muted", ov.muted);
    $("ov-number").textContent = ov.muted ? "Muted" : String(ov.volume);
    const segments = 25;
    const lit = Math.round((ov.volume / 100) * segments);
    const limit = ov.maximum ? Math.round((ov.maximum / 100) * segments) : segments;
    const parts = [];
    for (let i = 0; i < segments; i++) parts.push(`<i class="${i < lit ? "on" : i >= limit ? "limit" : ""}"></i>`);
    $("ov-segments").innerHTML = parts.join("");
    $("ov-note").textContent = ov.at_limit ? "Limit" : "";
  } else {
    $("ov-message").textContent = ov.text;
  }
  overlayTimer = setTimeout(() => el.classList.remove("active"), remaining);
}

// Classic mode overlays in dot-matrix: volume as the original showed it, a small label
// and value above a bar; messages as one large line, smaller if they would not fit.
function renderClassicOverlay(ov) {
  const ps = pixelScale();
  const width = $("ov-dots").clientWidth - unit * 12 || size.w - unit * 12; // inside its padding
  const small = { pitch: unit * CLASSIC_SMALL, color: COLORS.secondary, scale: ps, glow: 0.4 };
  const main = $("ov-dots-main");
  if (ov.kind === "volume") {
    // One line, "VOLUME 24", as large as the bar beneath it; then the bar.
    const value = ov.muted ? "VOLUME - MUTED" : ov.at_limit ? `VOLUME ${ov.volume} - LIMIT` : `VOLUME ${ov.volume}`;
    const heading = unit * CLASSIC_PITCH * 0.8;
    renderDots($("ov-dots-label"), value, { pitch: heading, color: COLORS.primary, scale: ps, glow: 0.5, monoDigits: true });
    renderDots($("ov-dots-value"), "", small);
    // The bar spans the line: one column for each step of volume it can show.
    const pitch = unit * CLASSIC_PITCH * 0.7;
    const count = Math.floor(width / pitch - 1.2);
    renderBar(main, {
      count,
      lit: ov.muted ? 0 : Math.round((ov.volume / 100) * count),
      limit: ov.maximum ? Math.round((ov.maximum / 100) * count) : count,
      pitch,
      color: COLORS.primary,
      dim: COLORS.muted,
      faint: COLORS.track,
      scale: ps,
    });
  } else {
    renderDots($("ov-dots-label"), "", small);
    renderDots($("ov-dots-value"), "", small);
    const text = ov.text ?? "";
    const pitch = Math.max(unit * CLASSIC_SMALL, fitPitch(text, unit * CLASSIC_PITCH, width));
    renderDots(main, text, { pitch, color: COLORS.primary, scale: ps });
  }
}

// Large text: the title and artist on two lines, or, with "alternate" chosen, one line
// at the largest size showing each in turn. Long lines scroll; type never shrinks.
const alternation = { key: "", index: 0, timer: null };
function renderLarge() {
  const text = trackText();
  const pb = state.playback;
  const large = $("large");
  const alternate = Boolean(sim.settings.large_alternate);
  large.classList.toggle("alternate", alternate);
  large.classList.toggle("paused", pb?.state !== "playing");
  $("large-progress").classList.toggle("hidden", !(pb?.online && pb.track.duration > 0));
  const second = text.artist || text.album || "";
  if (!alternate) {
    clearTimeout(alternation.timer);
    alternation.key = "";
    scrollText($("large-title"), text.title, unit);
    scrollText($("large-artist"), second, unit);
    return;
  }
  const lines = [text.title, second].filter(Boolean);
  const key = JSON.stringify(lines);
  if (key === alternation.key) return;
  alternation.key = key;
  alternation.index = 0;
  showAlternate(lines);
}

function showAlternate(lines) {
  clearTimeout(alternation.timer);
  const line = $("large-single");
  const index = alternation.index % lines.length;
  line.classList.toggle("artist", index === 1);
  const cycle = scrollText(line, lines[index], unit);
  if (lines.length < 2) return;
  // Each line stays for one full scroll, or six seconds if it fits.
  alternation.timer = setTimeout(() => {
    line.classList.add("fade");
    alternation.timer = setTimeout(() => {
      alternation.index++;
      line.classList.remove("fade");
      showAlternate(lines);
    }, 500);
  }, Math.max(6000, cycle - 400));
}

// ---------- Live progress ----------

function elapsedNow(pb) {
  if (!pb) return 0;
  let elapsed = pb.elapsed;
  if (pb.state === "playing") elapsed += conn.serverNow() - pb.sampled_at;
  return pb.track.duration ? Math.min(elapsed, pb.track.duration) : elapsed;
}

function tick() {
  if (!state) return;
  const pb = state.playback;
  const screen = activeScreen();
  if (screen === "clock") renderClock();
  if (!pb || !pb.online || !pb.track.duration) return;
  const elapsed = elapsedNow(pb);
  const fraction = Math.max(0, Math.min(1, elapsed / pb.track.duration));
  if (screen === "np") {
    $("np-bar-fill").style.transform = `scaleX(${fraction})`;
    $("np-elapsed").textContent = formatTime(elapsed);
    $("np-remaining").textContent = `-${formatTime(pb.track.duration - elapsed)}`;
  } else if (screen === "large") {
    $("large-bar-fill").style.transform = `scaleX(${fraction})`;
  } else if (screen === "classic") {
    $("classic-progress-fill").style.setProperty("--progress", `${fraction * 100}%`);
    const t = `-${formatTime(Math.max(0, pb.track.duration - elapsed))}`;
    const canvas = $("classic-time");
    if (canvas.dataset.text !== t + size.h) {
      canvas.dataset.text = t + size.h;
      renderDots(canvas, t, { pitch: unit * CLASSIC_SMALL, color: COLORS.secondary, scale: pixelScale(), glow: 0.4, monoDigits: true });
    }
  }
}

setInterval(tick, 250);
document.fonts.ready.then(() => {
  for (const el of document.querySelectorAll(".marquee")) el.dataset.key = "";
  resetScrollers();
  if (state) renderAll();
});
