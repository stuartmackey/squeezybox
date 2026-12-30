// Appliance display: renders server state. Holds no application logic of its own.

import { Connection, attachKeyboard, formatTime } from "./client.js";
import { DemoConnection } from "./demo.js";
import { render as renderDots } from "./dotmatrix.js";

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
// Set from the server's colour scheme (Settings > Colour); turquoise until then.
let COLORS = { primary: "#83fffa", secondary: "#55c9c5", muted: "#317e7b" };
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

watchArt("np-art-img", () => $("np").classList.add("no-art"));
watchArt("menu-art-img", (img) => (img.style.visibility = "hidden"));

const showOnline = (online) => $("offline").classList.toggle("active", !online);
const conn = params.has("demo")
  ? new DemoConnection(onState, showOnline, params)
  : new Connection(onState, showOnline);
if (!params.has("demo")) {
  attachKeyboard(window, (action, args) => conn.send(action, args), (key, code, action) => conn.reportKey(key, code, action));
}

// ---------- Layout ----------

// TV mode fills the window, whatever its size; otherwise the stage is the panel's
// resolution (or the /dev preview's choice), scaled to fit.
function applySize() {
  const key = resolutionOverride || state?.resolution || "1920x515";
  const [w, h] = state?.tv_mode ? [innerWidth, innerHeight] : key.split("x").map(Number);
  size = { w, h };
  tall = w / h < TALL_RATIO;
  unit = tall ? (w * PANEL_RATIO) / 100 : h / 100;
  stage.classList.toggle("tall", tall);
  stage.style.width = `${w}px`;
  stage.style.height = `${h}px`;
  document.documentElement.style.setProperty("--u", `${unit}px`);
  scale = Math.min(innerWidth / w, innerHeight / h);
  stage.style.transform = `translate(${(-w * scale) / 2}px, ${(-h * scale) / 2}px) scale(${scale})`;
  lastClock = "";
  lastClassic = "";
  for (const el of document.querySelectorAll(".marquee")) el.dataset.key = "";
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
  COLORS = { primary: theme.primary, secondary: theme.secondary, muted: theme.muted };
  lastClock = "";
  lastClassic = "";
  $("classic-time").dataset.text = "";
}

function onState(next) {
  const firstState = state === null;
  const resolutionChanged = state?.resolution !== next.resolution || state?.tv_mode !== next.tv_mode;
  acknowledgeKey(next);
  state = next;
  applyTheme(next.theme);
  if (firstState || resolutionChanged) applySize();
  renderAll();
}

function activeScreen() {
  if (state.standby) return "clock";
  if (state.view === "menu") return "menu";
  return state.mode === "classic" ? "classic" : "np";
}

function renderAll() {
  const screen = activeScreen();
  for (const id of ["np", "classic", "menu", "clock"]) $(id).classList.toggle("active", id === screen);
  $("dimmer").style.opacity = String(1 - (state.brightness ?? 1));
  if (screen === "np") {
    renderNowPlaying();
    renderUpNext();
  }
  if (screen === "classic") renderClassic();
  if (screen === "menu") renderMenu();
  if (screen === "clock") renderClock(true);
  renderOverlay();
  tick();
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
  const minimal = state.mode === "minimal";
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
  const key = `${line1}|${title}|${line3}|${size.w}|${size.h}`;
  const timed = pb?.online && pb.track.duration > 0;
  $("classic").classList.toggle("no-progress", !timed);
  $("classic-time").style.visibility = timed ? "visible" : "hidden";
  if (key === lastClassic) return;
  lastClassic = key;
  const ps = pixelScale();
  const grow = tall ? 1.25 : 1;
  renderDots($("classic-line1"), line1, { pitch: unit * CLASSIC_SMALL * grow, color: COLORS.secondary, scale: ps, glow: 0.4 });
  // Our panel is taller than the original's, so the artist and album get a line of their own.
  renderDots($("classic-line3"), line3, { pitch: unit * CLASSIC_SUB * grow, color: COLORS.secondary, scale: ps, glow: 0.4 });

  const scroller = $("classic-scroll");
  scroller.classList.remove("scrolling");
  scroller.querySelectorAll("canvas:not(#classic-line2)").forEach((c) => c.remove());
  const main = $("classic-line2");
  const pitch = unit * CLASSIC_PITCH * grow;
  const { width } = renderDots(main, title, { pitch, color: COLORS.primary, scale: ps });
  const clipWidth = size.w - unit * 12;
  if (width > clipWidth) {
    const copy = document.createElement("canvas");
    copy.width = main.width;
    copy.height = main.height;
    copy.style.cssText = main.style.cssText + `;margin-left:${pitch * 3}px`;
    copy.getContext("2d").drawImage(main, 0, 0);
    scroller.append(copy);
    const distance = width + pitch * 3;
    scroller.style.setProperty("--distance", `${-distance}px`);
    scroller.style.setProperty("--duration", `${distance / (pitch * 2.6)}s`); // about 2.6 dot columns a second
    scroller.classList.add("scrolling");
  }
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
  const date = new Intl.DateTimeFormat("en-GB", { timeZone: tz, weekday: "long", day: "numeric", month: "long" }).format(now);
  return { time, date: date.replace(",", "") };
}

function renderClock(force = false) {
  const { time, date } = clockStrings();
  const showDate = state.clock.show_date;
  const key = `${time}|${showDate ? date : ""}|${size.w}|${size.h}`;
  if (!force && key === lastClock) return;
  if (key === lastClock) return;
  lastClock = key;
  const ps = pixelScale();
  const pitch = unit * (showDate ? 6.2 : 7.2) * (tall ? 1.3 : 1);
  renderDots($("clock-time"), time, { pitch, color: COLORS.primary, scale: ps, monoDigits: true, glow: 0.7 });
  const dateCanvas = $("clock-date");
  dateCanvas.style.display = showDate ? "block" : "none";
  if (showDate) renderDots(dateCanvas, date, { pitch: unit * 2.4 * (tall ? 1.3 : 1), color: COLORS.muted, scale: ps, glow: 0.3 });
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
  el.className = `overlay active ${ov.kind}`;
  if (ov.kind === "volume") {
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
  } else if (screen === "classic") {
    $("classic-progress-fill").style.setProperty("--progress", `${fraction * 100}%`);
    const t = `-${formatTime(Math.max(0, pb.track.duration - elapsed))}`;
    const canvas = $("classic-time");
    if (canvas.dataset.text !== t + size.h) {
      canvas.dataset.text = t + size.h;
      renderDots(canvas, t, { pitch: unit * CLASSIC_SMALL * (tall ? 1.25 : 1), color: COLORS.secondary, scale: pixelScale(), glow: 0.4, monoDigits: true });
    }
  }
}

setInterval(tick, 250);
document.fonts.ready.then(() => {
  for (const el of document.querySelectorAll(".marquee")) el.dataset.key = "";
  if (state) renderAll();
});
