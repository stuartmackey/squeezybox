// Development page: preview, virtual remote, simulated knob, status and diagnostics.

import { Connection, attachKeyboard, formatTime } from "./client.js";

const $ = (id) => document.getElementById(id);
const frame = $("frame");
let state = null;
let resolution = null;

const conn = new Connection(onState, (online) => {
  $("conn").textContent = online ? "Connected to server" : "Server unavailable, retrying";
  $("conn").className = `conn ${online ? "ok" : "bad"}`;
});
const send = (action, args) => conn.send(action, args);
attachKeyboard(window, send, (key, code, action) => conn.reportKey(key, code, action));

async function post(url, body = {}) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return response.json().catch(() => ({}));
}

// ---------- Preview ----------

// In TV mode the display fills its window, so the preview is shaped like a television
// and the resolution choice does not apply.
function shapePreview() {
  const tv = Boolean(state?.tv_mode);
  const [w, h] = tv ? [16, 9] : resolution.split("x").map(Number);
  $("preview").style.aspectRatio = `${w} / ${h}`;
  $("preview").classList.toggle("tv", tv);
  $("res").disabled = tv;
}

function setResolution(value) {
  resolution = value;
  shapePreview();
  if (!frame.getAttribute("src")) {
    frame.src = `/display?preview=1&res=${value}`;
  } else {
    frame.contentWindow?.postMessage({ type: "resolution", value }, location.origin);
  }
}

$("res").addEventListener("change", (e) => setResolution(e.target.value));
$("mode").addEventListener("change", (e) => send("set_display_mode", { mode: e.target.value }));
$("theme").addEventListener("change", (e) => send("set_theme", { theme: e.target.value }));
$("tv").addEventListener("change", (e) => send("set_tv_mode", { on: e.target.checked }));

let brightTimer = null;
$("bright").addEventListener("input", (e) => {
  $("bright-out").textContent = `${Math.round(e.target.value * 100)}%`;
  clearTimeout(brightTimer);
  brightTimer = setTimeout(() => send("set_brightness", { value: Number(e.target.value) }), 80);
});

// ---------- Remote ----------

for (const button of document.querySelectorAll("[data-action]")) {
  const action = button.dataset.action;
  if (button.hasAttribute("data-repeat")) {
    let delay = null;
    let repeat = null;
    const stop = () => {
      clearTimeout(delay);
      clearInterval(repeat);
      button.classList.remove("down");
    };
    button.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      button.classList.add("down");
      send(action);
      delay = setTimeout(() => (repeat = setInterval(() => send(action), 120)), 400);
    });
    for (const type of ["pointerup", "pointerleave", "pointercancel"]) button.addEventListener(type, stop);
  } else {
    button.addEventListener("click", () => send(action));
  }
}

const numpad = $("numpad");
for (const slot of [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) {
  const button = document.createElement("button");
  button.textContent = String(slot % 10);
  button.dataset.slot = String(slot);
  let timer = null;
  let fired = false;
  button.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    fired = false;
    button.classList.add("down");
    timer = setTimeout(() => {
      fired = true;
      send("preset_save", { slot });
    }, 2000);
  });
  button.addEventListener("pointerup", () => {
    button.classList.remove("down");
    clearTimeout(timer);
    if (!fired) send("preset_recall", { slot });
    fired = true;
  });
  for (const type of ["pointerleave", "pointercancel"]) {
    button.addEventListener(type, () => {
      button.classList.remove("down");
      clearTimeout(timer);
      fired = true;
    });
  }
  numpad.append(button);
}

// ---------- Simulated knob ----------

const knob = $("knob");
const knobLog = (text) => ($("knob-log").textContent = text);
let knobAngle = 0;
let drag = null;
let pendingSingle = null;
let longTimer = null;
const DETENT = 15;

function pointerAngle(e) {
  const r = knob.getBoundingClientRect();
  return (Math.atan2(e.clientY - (r.top + r.height / 2), e.clientX - (r.left + r.width / 2)) * 180) / Math.PI;
}

knob.addEventListener("pointerdown", (e) => {
  knob.setPointerCapture(e.pointerId);
  drag = { last: pointerAngle(e), travel: 0, accum: 0, start: performance.now(), long: false };
  longTimer = setTimeout(() => {
    if (drag && drag.travel < 6) {
      drag.long = true;
      send("standby");
      knobLog("Long press: standby");
    }
  }, 1000);
});

knob.addEventListener("pointermove", (e) => {
  if (!drag) return;
  const angle = pointerAngle(e);
  let delta = angle - drag.last;
  if (delta > 180) delta -= 360;
  if (delta < -180) delta += 360;
  drag.last = angle;
  drag.travel += Math.abs(delta);
  drag.accum += delta;
  knobAngle += delta;
  knob.style.transform = `rotate(${knobAngle}deg)`;
  while (Math.abs(drag.accum) >= DETENT) {
    const up = drag.accum > 0;
    send(up ? "volume_up" : "volume_down");
    knobLog(up ? "Clockwise: volume up" : "Anticlockwise: volume down");
    drag.accum -= up ? DETENT : -DETENT;
  }
});

knob.addEventListener("pointerup", () => {
  clearTimeout(longTimer);
  if (!drag) return;
  const wasPress = drag.travel < 6 && !drag.long;
  drag = null;
  if (!wasPress) return;
  if (pendingSingle) {
    clearTimeout(pendingSingle);
    pendingSingle = null;
    send("next");
    knobLog("Double press: next track");
  } else {
    pendingSingle = setTimeout(() => {
      pendingSingle = null;
      send("play_pause");
      knobLog("Single press: play/pause");
    }, 300);
  }
});

// ---------- Status panels ----------

function onState(next) {
  state = next;
  const badge = $("backend-badge");
  const backend = state.connection.backend;
  badge.textContent = backend === "mock" ? "Mock mode" : "Live Sonos";
  badge.className = `badge ${backend === "mock" ? "mock" : "real"}`;
  $("mock-tools").classList.toggle("active", backend === "mock");

  const select = $("res");
  if (!select.options.length) {
    for (const key of Object.keys(state.resolutions)) select.append(new Option(key.replace("x", " × "), key));
    select.value = state.resolution;
    setResolution(state.resolution);
  }
  $("mode").value = state.mode;
  const themes = $("theme");
  if (!themes.options.length) {
    for (const [key, name] of Object.entries(state.themes)) themes.append(new Option(name, key));
  }
  themes.value = state.theme.id;
  $("tv").checked = state.tv_mode;
  if (resolution) shapePreview();
  if (document.activeElement !== $("bright")) {
    $("bright").value = state.brightness;
    $("bright-out").textContent = `${Math.round(state.brightness * 100)}%`;
  }
  renderSimulation();
  renderMeta();
  renderRooms();
  renderPresets();
  renderKeys();
}

function renderKeys() {
  const list = $("keys");
  if (!state.keys_seen.length) {
    list.textContent = "Press a key or remote button on any display.";
    return;
  }
  list.replaceChildren(
    ...state.keys_seen.map((k) => {
      const row = document.createElement("div");
      row.className = `key-row ${k.action ? "" : "unmapped"}`;
      const time = new Date(k.at * 1000).toLocaleTimeString("en-GB");
      row.textContent = `${time}  key "${k.key}"  code "${k.code}"  ${k.action ? "→ " + k.action : "unmapped"}`;
      return row;
    }),
  );
}

function renderMeta() {
  const pb = state.playback;
  const room = state.room;
  const rows = [];
  rows.push(["Connection", `${state.connection.ok ? "OK" : "Problem"}: ${state.connection.message}`]);
  rows.push(["Room", room ? `${room.name} (${room.ip})` : "None"]);
  if (room) rows.push(["Group", room.group_names.join(", ") + (room.is_coordinator ? " (coordinator)" : "")]);
  if (pb) {
    const t = pb.track;
    rows.push(["State", `${pb.state}${pb.online ? "" : " (offline)"}`]);
    rows.push(["Source", pb.source]);
    rows.push(["Title", t.title || "-"]);
    rows.push(["Artist", t.artist || "-"]);
    rows.push(["Album", t.album || t.station || "-"]);
    rows.push(["Position", t.duration ? `${formatTime(pb.elapsed)} of ${formatTime(t.duration)}` : "-"]);
    rows.push(["Volume", `${pb.volume}${pb.muted ? " (muted)" : ""}, limit ${state.volume_maximum || "none"}`]);
    rows.push(["Queue", pb.queue_length ? `${pb.queue_position + 1} of ${pb.queue_length}` : "-"]);
    rows.push(["Play mode", `shuffle ${pb.shuffle ? "on" : "off"}, repeat ${pb.repeat}`]);
    const caps = Object.entries(pb.capabilities).filter(([, v]) => !v).map(([k]) => k);
    rows.push(["Unavailable", caps.length ? caps.join(", ") : "nothing"]);
    rows.push(["Artwork", t.art_url || "none"]);
  }
  rows.push(["View", `${state.view}${state.standby ? ", standby" : ""}, mode ${state.mode}`]);
  const meta = $("meta");
  meta.replaceChildren(
    ...rows.flatMap(([k, v]) => [
      Object.assign(document.createElement("dt"), { textContent: k }),
      Object.assign(document.createElement("dd"), { textContent: v }),
    ]),
  );
}

function renderRooms() {
  const list = $("rooms");
  list.replaceChildren(
    ...state.rooms.map((room) => {
      const li = document.createElement("li");
      li.classList.toggle("selected", room.id === state.room?.id);
      li.classList.toggle("offline", !room.online);
      const others = room.group_names.filter((n) => n !== room.name);
      const detail = [room.ip, room.online ? "" : "offline", others.length ? `with ${others.join(", ")}` : "",
        room.is_coordinator && others.length ? "coordinator" : ""].filter(Boolean).join(", ");
      li.append(
        Object.assign(document.createElement("span"), { className: "name", textContent: room.name }),
        Object.assign(document.createElement("span"), { className: "detail", textContent: detail }),
      );
      if (room.id !== state.room?.id) {
        const button = Object.assign(document.createElement("button"), { className: "small inline", textContent: "Select" });
        button.addEventListener("click", () => send("select_room", { room_id: room.id }));
        li.append(button);
      }
      return li;
    }),
  );
}

function renderPresets() {
  const list = $("presets");
  list.replaceChildren(
    ...Object.entries(state.presets).map(([slot, title]) => {
      const li = Object.assign(document.createElement("li"), { textContent: title || "Empty", value: Number(slot) });
      li.classList.toggle("empty", !title);
      return li;
    }),
  );
  for (const button of numpad.children) button.classList.toggle("saved", Boolean(state.presets[button.dataset.slot]));
}

for (const button of document.querySelectorAll("[data-mock]")) {
  button.addEventListener("click", () => post("/api/dev/mock", { tool: button.dataset.mock }));
}

$("rediscover").addEventListener("click", async () => {
  $("rediscover").textContent = "Searching…";
  await post("/api/rediscover");
  $("rediscover").textContent = "Rediscover";
});

// ---------- Display simulation ----------

const simulate = (change) => send("set_simulation", change);

for (const button of document.querySelectorAll("[data-profile]")) {
  button.addEventListener("click", () => {
    const profile = button.dataset.profile;
    simulate(profile === "off" ? { enabled: false } : { enabled: true, profile });
  });
}
for (const button of document.querySelectorAll("[data-layout]")) {
  button.addEventListener("click", () => simulate({ layout: button.dataset.layout }));
}
for (const button of document.querySelectorAll("[data-toggle]")) {
  button.addEventListener("click", () => {
    const key = button.dataset.toggle;
    simulate({ [key]: !state.simulation[key] });
  });
}
for (const button of document.querySelectorAll("[data-cal]")) {
  button.addEventListener("click", () => {
    const value = button.dataset.cal;
    simulate(value === "reset" ? { calibration: 1 } : { calibration_scale: Number(value) });
  });
}
$("sim-measured-apply").addEventListener("click", () => {
  const measured = Number($("sim-measured").value);
  if (measured >= 50 && measured <= 200) {
    simulate({ calibration_scale: 100 / measured });
    $("sim-measured").value = "";
  }
});
for (const [id, key] of [["sim-hybrid", "hybrid_seconds"], ["sim-diagonal", "tv_diagonal"]]) {
  $(id).addEventListener("change", (e) => {
    const value = Number(e.target.value);
    if (Number.isFinite(value) && value > 0) simulate({ [key]: value });
  });
}

function renderSimulation() {
  const sim = state.simulation;
  if (!sim) return;
  for (const button of document.querySelectorAll("[data-profile]")) {
    const profile = button.dataset.profile;
    button.classList.toggle("on", profile === "off" ? !sim.enabled : sim.enabled && sim.profile === profile);
  }
  for (const button of document.querySelectorAll("[data-layout]")) button.classList.toggle("on", sim.layout === button.dataset.layout);
  for (const button of document.querySelectorAll("[data-toggle]")) button.classList.toggle("on", Boolean(sim[button.dataset.toggle]));
  for (const [id, key] of [["sim-hybrid", "hybrid_seconds"], ["sim-diagonal", "tv_diagonal"]]) {
    if (document.activeElement !== $(id)) $(id).value = sim[key];
  }
  const profile = sim.profiles[sim.profile];
  $("sim-state").textContent = sim.enabled ? `${profile.name}, ${sim.layouts[sim.layout]}` : "off";
  $("sim-cal-value").textContent = `factor ${sim.calibration.toFixed(3)}`;
}

// What the display pages measured: the television's viewport, screen and pixel ratio.
function renderScreens(displays) {
  $("sim-screen").textContent = displays.length
    ? displays.map((d) => {
        const s = d.simulation;
        const shown = s ? `, simulated ${s.native.join(" × ")} drawn at ${s.rendered.join(" × ")} px (${s.px_per_mm} px per mm)` : "";
        return `Display: screen ${d.screen.join(" × ")}, viewport ${d.viewport.join(" × ")}, pixel ratio ${d.device_pixel_ratio}${shown}`;
      }).join(". ")
    : "No display page is open.";
}

async function refreshDiagnostics() {
  try {
    const response = await fetch("/api/diagnostics");
    const diagnostics = await response.json();
    renderScreens(diagnostics.displays || []);
    $("diag").textContent = JSON.stringify(diagnostics, null, 2);
  } catch {
    $("diag").textContent = "Server unavailable";
  }
}

refreshDiagnostics();
setInterval(refreshDiagnostics, 5000);
