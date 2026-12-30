// Physical display simulation: a temporary aid for choosing a panel (see simulation.py).
//
// With simulation on, the display is laid out at a candidate panel's native resolution
// (the same screens and code as always) and scaled to that panel's physical size on the
// television, centred on black, optionally inside a mock-up of the enclosure. Its
// settings come from the server, so a keyboard here and the /dev page on a phone share
// them. With simulation off, nothing here draws anything or takes any key except the
// Shift+1 to Shift+3 shortcuts that turn it on, which had no meaning before.

const CAP_HEIGHT = 0.705; // Nunito's capital height, as a fraction of the font size
// The enclosure mock-up, in millimetres: one sheet of tinted black acrylic across the
// front, set in a thin timber frame. The acrylic has a narrow border round the visible
// area, and a wider part on the right where the knob is mounted, with the infrared
// receiver behind the acrylic below it.
const BOX = { frame: 10, bezel: 3, knobZone: 56, knob: 35, ir: 3 };
const LABEL_MS = 2000;
const HELP_MS = 20000;

const PROFILE_KEYS = { Digit1: "small", Digit2: "medium", Digit3: "large" };
const LAYOUT_KEYS = { KeyA: "artwork", KeyC: "classic", KeyH: "hybrid", KeyL: "large", KeyS: "standby" };
const TOGGLE_KEYS = { KeyE: "enclosure", KeyK: "calibrate", KeyI: "diagnostics" };

const HELP = [
  ["Shift + 1", "8.8 inch display (1920 × 480)"],
  ["Shift + 2", "11.9 inch display (1480 × 320)"],
  ["Shift + 3", "12.6 inch display (1920 × 515)"],
  ["Shift + 4", "Normal full screen display"],
  ["Shift + A", "Artwork layout"],
  ["Shift + C", "Classic layout"],
  ["Shift + H", "Hybrid layout"],
  ["Shift + L", "Large text layout"],
  ["Shift + S", "Standby clock"],
  ["Shift + E", "Wooden enclosure on or off"],
  ["Shift + K", "Calibration on or off"],
  ["Shift + I", "Diagnostics on or off"],
  ["← →", "While calibrating: adjust by 0.1% (with Shift, 1%)"],
  ["?", "This list"],
];

// Used before the server's settings arrive, and by the server-less demo page.
const DEFAULTS = {
  enabled: false, profile: "large", layout: "current", enclosure: false, calibrate: false,
  diagnostics: false, calibration: 1, tv_diagonal: 43, hybrid_seconds: 10, large_alternate: false,
  profiles: {
    small: { name: "8.8 inch", resolution: [1920, 480], size_mm: [217, 54] },
    medium: { name: "11.9 inch", resolution: [1480, 320], size_mm: [295, 64] },
    large: { name: "12.6 inch", resolution: [1920, 515], size_mm: [309, 83] },
  },
  layouts: { current: "Display setting", artwork: "Artwork", classic: "Classic", hybrid: "Hybrid", large: "Large text", standby: "Standby clock" },
};

const el = (cls, parent, tag = "div") => {
  const node = document.createElement(tag);
  node.className = cls;
  parent?.append(node);
  return node;
};
const px = (n) => `${Math.round(n * 10) / 10}px`;

export class Simulation {
  // allowed: false on the /dev preview, which always shows the plain display.
  // overrides: settings from the address (?sim=1&profile=small&layout=classic), which
  // take precedence over the server's, for testing without changing them.
  constructor({ allowed, overrides = {}, send }) {
    this.allowed = allowed;
    this.overrides = overrides;
    this.send = send;
    this.settings = { ...DEFAULTS, ...overrides };
    this.seen = null; // profile and layout last shown, for the identification label
    this.help = false;
    this.labelTimer = null;
    this.helpTimer = null;
    if (!allowed) return;
    this.layer = el("sim-layer", document.body);
    this.box = el("sim-enclosure", this.layer);
    this.glass = el("sim-glass", this.box);
    this.ir = el("sim-ir", this.box);
    this.knob = el("sim-knob", this.layer); // in front of the acrylic and its reflection
    this.sheen = el("sim-sheen", this.layer);
    this.label = el("sim-label", this.layer);
    this.cal = el("sim-cal", this.layer);
    this.diag = el("sim-diag", this.layer);
    this.helpBox = el("sim-help", this.layer);
    this.renderHelp();
    addEventListener("keydown", (event) => this.onKey(event), { capture: true });
  }

  // Takes the server's settings; returns whether the stage must be laid out again.
  update(server) {
    const before = this.layoutKey();
    this.settings = { ...DEFAULTS, ...(server || {}), ...this.overrides };
    const changed = before !== this.layoutKey();
    const shown = this.active() ? `${this.settings.profile}|${this.settings.layout}` : "off";
    if (this.seen !== null && shown !== this.seen) this.showLabel();
    this.seen = shown;
    return changed;
  }

  layoutKey() {
    const s = this.settings;
    return JSON.stringify([this.active(), s.profile, s.calibration, s.tv_diagonal, s.enclosure]);
  }

  active() {
    return Boolean(this.allowed && this.settings.enabled && this.profile());
  }

  profile() {
    return this.settings.profiles?.[this.settings.profile];
  }

  // The layout chosen for the simulation, or null to follow the display mode setting.
  layout() {
    if (!this.active()) return null;
    const layout = this.settings.layout;
    return layout && layout !== "current" ? layout : null;
  }

  layoutName() {
    return this.settings.layouts?.[this.settings.layout] || this.settings.layout;
  }

  // Television pixels (CSS pixels, as the whole screen) per millimetre: the screen's
  // width over the width of a 16:9 picture with the given diagonal, times calibration.
  pxPerMm() {
    const s = this.settings;
    const widthMm = (s.tv_diagonal * 25.4 * 16) / Math.hypot(16, 9);
    return (screen.width / widthMm) * s.calibration;
  }

  // Where the stage goes: native size, scale to its physical size, and its position.
  geometry() {
    if (!this.active()) return null;
    const { resolution: [w, h], size_mm: [wMm] } = this.profile();
    const mm = this.pxPerMm();
    const scale = (wMm * mm) / w;
    const dw = w * scale;
    const dh = h * scale;
    const box = this.settings.enclosure
      ? {
          w: dw + (BOX.frame * 2 + BOX.bezel + BOX.knobZone) * mm,
          h: dh + (BOX.frame * 2 + BOX.bezel * 2) * mm,
        }
      : null;
    // Centre the enclosure when it is shown, otherwise the display.
    const outer = box || { w: dw, h: dh };
    const ox = (innerWidth - outer.w) / 2;
    const oy = (innerHeight - outer.h) / 2;
    const x = box ? ox + (BOX.frame + BOX.bezel) * mm : ox;
    const y = box ? oy + (BOX.frame + BOX.bezel) * mm : oy;
    return { w, h, scale, x, y, dw, dh, mm, box: box && { ...box, x: ox, y: oy } };
  }

  // Draws everything round the display. `info` comes from the display: the stage's
  // scale, the active screen and the main line's capital height in stage pixels.
  render(info) {
    if (!this.allowed) return;
    const geo = this.geometry();
    document.body.classList.toggle("sim", Boolean(geo));
    this.layer.classList.toggle("active", Boolean(geo));
    this.layer.style.setProperty("--mm", geo ? `${geo.mm}px` : "4px");
    this.layer.style.setProperty("--sim-font", px(Math.max(14, innerHeight * 0.017)));
    this.helpBox.classList.toggle("active", this.help);
    if (!geo) {
      for (const node of [this.box, this.sheen, this.knob]) node.style.display = "none";
      this.cal.classList.remove("active");
      this.diag.classList.remove("active");
      this.placeLabel({ x: 0, y: 0, w: innerWidth, h: innerHeight * 0.92 });
      return;
    }
    const s = this.settings;
    const { mm } = geo;
    const bezel = BOX.bezel * mm;
    const glass = geo.box
      ? { x: geo.x - bezel, y: geo.y - bezel, w: geo.dw + bezel + BOX.knobZone * mm, h: geo.dh + bezel * 2 }
      : { x: geo.x - bezel, y: geo.y - bezel, w: geo.dw + bezel * 2, h: geo.dh + bezel * 2 };
    for (const node of [this.box, this.sheen, this.knob]) node.style.display = geo.box ? "block" : "none";
    if (geo.box) {
      place(this.box, geo.box);
      place(this.glass, { ...glass, x: glass.x - geo.box.x, y: glass.y - geo.box.y });
      place(this.sheen, glass);
      // The knob is centred in the acrylic to the right of the display.
      const right = glass.x + glass.w - geo.box.x;
      const kx = right - (BOX.knobZone * mm) / 2;
      const cy = geo.box.h / 2;
      const k = BOX.knob * mm;
      place(this.knob, { x: geo.box.x + kx - k / 2, y: geo.box.y + cy - k / 2, w: k, h: k });
      // The receiver sits midway between the knob and the bottom of the acrylic.
      const ir = BOX.ir * mm;
      const bottom = glass.y + glass.h - geo.box.y;
      const iry = (cy + k / 2 + bottom) / 2;
      place(this.ir, { x: kx - ir / 2, y: iry - ir / 2, w: ir, h: ir });
    }
    this.placeLabel(geo.box || glass);
    this.renderCalibration(geo, geo.box || glass);
    this.renderDiagnostics(geo, info);
  }

  placeLabel(around) {
    this.label.style.left = px(around.x);
    this.label.style.width = px(around.w);
    this.label.style.top = px(Math.min(innerHeight - innerHeight * 0.06, around.y + around.h + innerHeight * 0.03));
  }

  showLabel() {
    if (!this.allowed) return;
    const p = this.profile();
    this.label.textContent = this.active()
      ? `${p.name}  ·  ${p.resolution[0]} × ${p.resolution[1]}  ·  ${this.layoutName()}`
      : "Full screen display";
    this.label.classList.add("active");
    clearTimeout(this.labelTimer);
    this.labelTimer = setTimeout(() => this.label.classList.remove("active"), LABEL_MS);
  }

  renderCalibration(geo, around) {
    const on = Boolean(this.settings.calibrate);
    this.cal.classList.toggle("active", on);
    if (!on) return;
    const length = 100 * geo.mm;
    const key = `${length}|${this.settings.calibration}`;
    if (this.cal.dataset.key !== key) {
      this.cal.dataset.key = key;
      const ticks = Array.from({ length: 11 }, (_, i) => `<i style="left:${px((i * length) / 10)}"${i % 5 ? "" : ' class="major"'}></i>`).join("");
      this.cal.innerHTML = `<div class="sim-cal-title">100 mm</div>
        <div class="sim-cal-rule" style="width:${px(length)}">${ticks}</div>
        <div class="sim-cal-note">Calibration ${this.settings.calibration.toFixed(3)}. Measure the line with a ruler.
        ← → adjust by 0.1%, Shift + ← → by 1%, or enter the measured length on the /dev page. Shift + K when done.</div>`;
    }
    // Above the display or enclosure, or at the top if there is no room.
    const height = this.cal.offsetHeight || innerHeight * 0.12;
    this.cal.style.top = px(Math.max(innerHeight * 0.02, around.y - height - innerHeight * 0.04));
  }

  renderDiagnostics(geo, info) {
    const on = Boolean(this.settings.diagnostics);
    this.diag.classList.toggle("active", on);
    if (!on) return;
    const p = this.profile();
    const s = this.settings;
    const dpr = window.devicePixelRatio || 1;
    const rect = info.stage.getBoundingClientRect();
    const [nw, nh] = p.resolution;
    const simW = geo.dw / geo.mm;
    const simH = geo.dh / geo.mm;
    const tvW = (s.tv_diagonal * 25.4 * 16) / Math.hypot(16, 9);
    const cap = info.capHeight ? `${((info.capHeight * geo.scale) / geo.mm).toFixed(1)} mm (${info.capLabel})` : "none";
    const rows = [
      ["Profile", `${p.name} (${s.profile})`],
      ["Native resolution", `${nw} × ${nh}`],
      ["Panel visible area", `${p.size_mm[0]} × ${p.size_mm[1]} mm`],
      ["Simulated size", `${simW.toFixed(1)} × ${simH.toFixed(1)} mm`],
      ["Rendered size", `${rect.width.toFixed(1)} × ${rect.height.toFixed(1)} px (${Math.round(rect.width * dpr)} × ${Math.round(rect.height * dpr)} device px)`],
      ["Viewport", `${innerWidth} × ${innerHeight} px, screen ${screen.width} × ${screen.height}`],
      ["Device pixel ratio", `${dpr}`],
      ["Layout", `${this.layoutName()} (screen: ${info.screen})`],
      ["Capital height", cap],
      ["Calibration", `${s.calibration.toFixed(3)} (${geo.mm.toFixed(3)} px per mm)`],
      ["Television", `${s.tv_diagonal}" 16:9, ${tvW.toFixed(0)} × ${((tvW * 9) / 16).toFixed(0)} mm`],
    ];
    const html = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");
    if (this.diag.dataset.html !== html) {
      this.diag.dataset.html = html;
      this.diag.innerHTML = `<dl>${html}</dl>`;
    }
  }

  renderHelp() {
    this.helpBox.innerHTML = `<div class="sim-help-title">Display simulation</div><dl>${HELP.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
  }

  // What the display page reports to the server for diagnostics.
  report(stage) {
    const geo = this.geometry();
    const rect = stage.getBoundingClientRect();
    return {
      page: "display",
      viewport: [innerWidth, innerHeight],
      screen: [screen.width, screen.height],
      device_pixel_ratio: window.devicePixelRatio || 1,
      simulation: geo
        ? { profile: this.settings.profile, native: [geo.w, geo.h], rendered: [Math.round(rect.width * 10) / 10, Math.round(rect.height * 10) / 10], px_per_mm: Math.round(geo.mm * 1000) / 1000 }
        : null,
    };
  }

  onKey(event) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const s = this.settings;
    const active = this.active();
    let change = null;
    let handled = false;
    if (event.key === "?") {
      if (!event.repeat) this.toggleHelp();
      handled = true;
    } else if (event.shiftKey && PROFILE_KEYS[event.code]) {
      change = { enabled: true, profile: PROFILE_KEYS[event.code] };
    } else if (event.shiftKey && event.code === "Digit4") {
      change = { enabled: false };
    } else if (active && event.shiftKey && LAYOUT_KEYS[event.code]) {
      change = { layout: LAYOUT_KEYS[event.code] };
    } else if (active && event.shiftKey && TOGGLE_KEYS[event.code]) {
      const key = TOGGLE_KEYS[event.code];
      change = { [key]: !s[key] };
    } else if (active && s.calibrate && (event.key === "ArrowLeft" || event.key === "ArrowRight")) {
      const step = event.shiftKey ? 0.01 : 0.001;
      change = { calibration_scale: event.key === "ArrowRight" ? 1 + step : 1 - step };
    }
    // Only calibration repeats while a key is held.
    if (change && event.repeat && !("calibration_scale" in change)) {
      change = null;
      handled = true;
    }
    if (change) {
      this.send("set_simulation", change);
      handled = true;
    }
    if (handled) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }

  toggleHelp() {
    this.help = !this.help;
    this.helpBox.classList.toggle("active", this.help);
    clearTimeout(this.helpTimer);
    if (this.help) this.helpTimer = setTimeout(() => this.toggleHelp(), HELP_MS);
  }
}

function place(node, { x, y, w, h }) {
  node.style.left = px(x);
  node.style.top = px(y);
  node.style.width = px(w);
  node.style.height = px(h);
}
