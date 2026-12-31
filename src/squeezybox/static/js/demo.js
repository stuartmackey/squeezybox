// Demo mode for the display: canned state with no server, plus an optional frame-timing
// probe. Used for performance tests on the Pi without installing anything there.
//
//   /static/display.html?demo=artwork|classic|minimal|clock|menu
//   &fps=20        measure frame timing for 20 seconds and report it
//   &long=0        use a short title instead of a long scrolling one
//   &overlay=volume|message  show the volume display or a message (&volume=5 sets the level)
//   &artwork=on|off|start&text_size=...&typeface=dots  the look (as on the display page)

export class DemoConnection {
  constructor(onState, onStatus, params) {
    this.serverOffset = 0;
    const mode = params.get("demo") || "artwork";
    const long = params.get("long") !== "0";
    const now = Date.now() / 1000;
    const state = {
      type: "state",
      view: mode === "menu" ? "menu" : "now_playing",
      // classic: dot-matrix without artwork; minimal: text without artwork.
      look: {
        artwork: ["classic", "minimal"].includes(mode) ? "off" : "on",
        artwork_seconds: 10,
        text_size: "normal",
        typeface: mode === "classic" ? "dots" : "nunito",
      },
      standby: mode === "clock",
      brightness: 1,
      clock: { timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, h24: true, show_date: false },
      multi_room: true,
      room: { id: "demo", name: "Living Room", ip: "", group_id: "g", coordinator_id: "demo", group_names: ["Living Room", "Kitchen"], online: true, is_coordinator: true },
      playback: {
        room_id: "demo", state: "playing", source: "library", elapsed: 138, sampled_at: now, volume: 25, muted: false,
        shuffle: false, repeat: "none", queue_position: 0, queue_length: 4, online: true,
        capabilities: { seek: true, next: true, previous: true, queue: true, play_mode: true },
        track: {
          title: long ? "Storm: Lift Yr. Skinny Fists, Like Antennas to Heaven" : "So What",
          artist: long ? "Godspeed You! Black Emperor" : "Miles Davis",
          album: long ? "Lift Your Skinny Fists Like Antennas to Heaven" : "Kind of Blue",
          art_url: "/static/demo-art.svg", duration: 1352, station: "",
        },
      },
      up_next: [
        { title: "Freight Train, Moving Slow", subtitle: long ? "Godspeed You! Black Emperor" : "Miles Davis", art_url: "" },
        { title: "Sleep", subtitle: long ? "Godspeed You! Black Emperor" : "Miles Davis", art_url: "" },
        { title: "Antennas to Heaven", subtitle: "A Guest Artist", art_url: "" },
      ],
      menu: mode === "menu" ? {
        container_id: "albums", title: "Albums", breadcrumb: ["Music Library", "Albums"], cursor: 1, total: 8, depth: 3,
        items: ["Born to Run", "Brothers in Arms", "Chet Baker Sings", "Kind of Blue"].map((title, index) => ({
          index, id: String(index), title, subtitle: "Artist", kind: "album", art_url: "/static/demo-art.svg", browsable: true, playable: true,
        })),
      } : null,
      // &overlay=volume shows the volume display (for screenshots).
      overlay: {
        volume: { kind: "volume", volume: Number(params.get("volume") || 24), maximum: 60, muted: false, at_limit: false, until: (now + 3600) * 1000 },
        message: { kind: "message", text: "Added to the queue: Lift Your Skinny Fists Like Antennas to Heaven", until: (now + 3600) * 1000 },
      }[params.get("overlay")] || null,
      connection: { ok: true, message: "Demo", backend: "demo" },
      presets: {}, volume_maximum: 60, resolution: params.get("res") || "1920x480",
      resolutions: {}, server_time: now,
    };
    setTimeout(() => {
      onStatus(true);
      onState(state);
    }, 0);
    const seconds = Number(params.get("fps") || 0);
    if (seconds > 0) measureFrames(seconds, mode);
  }

  serverNow() {
    return Date.now() / 1000;
  }

  send() {}
}

// Whether Chromium is drawing with the graphics chip or in software (SwiftShader).
function rendererName() {
  try {
    const gl = document.createElement("canvas").getContext("webgl");
    const info = gl && gl.getExtension("WEBGL_debug_renderer_info");
    return gl ? gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER) : "no webgl";
  } catch {
    return "unknown";
  }
}

function measureFrames(seconds, label) {
  const intervals = [];
  let last = null;
  let start = null;
  const frame = (t) => {
    if (start === null) start = t;
    if (last !== null) intervals.push(t - last);
    last = t;
    if (t - start < seconds * 1000) {
      requestAnimationFrame(frame);
      return;
    }
    const sorted = [...intervals].sort((a, b) => a - b);
    const total = intervals.reduce((a, b) => a + b, 0);
    const pct = (p) => sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * p))];
    const report = {
      label,
      frames: intervals.length,
      fps: (intervals.length / (total / 1000)).toFixed(1),
      p50: pct(0.5).toFixed(1),
      p95: pct(0.95).toFixed(1),
      p99: pct(0.99).toFixed(1),
      worst: sorted[sorted.length - 1].toFixed(1),
      over20ms: intervals.filter((x) => x > 20).length,
      over50ms: intervals.filter((x) => x > 50).length,
      renderer: rendererName(),
    };
    document.title = `FPS ${JSON.stringify(report)}`;
    // A plain GET so even Python's built-in web server records it in its log.
    fetch(`/fps-report?${new URLSearchParams(report)}`).catch(() => {});
  };
  // Let the page settle (fonts, first layout) before measuring.
  setTimeout(() => requestAnimationFrame(frame), 3000);
}
