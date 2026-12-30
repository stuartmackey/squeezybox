// Shared browser client: WebSocket connection to the server, and keyboard input.

export class Connection {
  constructor(onState, onStatus = () => {}) {
    this.onState = onState;
    this.onStatus = onStatus;
    this.ws = null;
    this.serverOffset = 0;
    this.nextId = 1;
    this.retry = 500;
    this.build = null;
    this.displayInfo = null;
    this.connect();
  }

  connect() {
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${scheme}://${location.host}/ws`);
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 500;
      this.onStatus(true);
      if (this.displayInfo) this.reportDisplay(this.displayInfo);
    };
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.type === "hello") {
        // After a deploy the server has new browser files: load them.
        if (this.build && this.build !== msg.build) location.reload();
        this.build = msg.build;
      } else if (msg.type === "state") {
        this.serverOffset = msg.server_time - Date.now() / 1000;
        this.onState(msg);
      }
    };
    ws.onclose = () => {
      this.onStatus(false);
      setTimeout(() => this.connect(), this.retry);
      this.retry = Math.min(this.retry * 2, 5000);
    };
  }

  serverNow() {
    return Date.now() / 1000 + this.serverOffset;
  }

  reportKey(key, code, action) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "key", key, code, action }));
    }
  }

  // What a display page measured about its screen, shown in the server's diagnostics.
  // Sent again after reconnecting.
  reportDisplay(info) {
    this.displayInfo = info;
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "display_info", info }));
    }
  }

  send(action, args = {}) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ action, args, id: this.nextId++ }));
    }
  }
}

function isTextEntry(target) {
  if (!target) return false;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
}

// Translate keyboard events into actions, as the infrared remote will.
// Number keys: a short press recalls a preset; holding saves one.
export async function attachKeyboard(target, send, report = () => {}) {
  const response = await fetch("/api/keymap");
  const { keys, repeatable, preset_hold_seconds: holdSeconds } = await response.json();
  const repeatOk = new Set(repeatable);
  const holds = new Map();
  const hints = new Map();

  const slotFor = (key) => (key.length === 1 && key >= "0" && key <= "9" ? (key === "0" ? 10 : Number(key)) : null);

  target.addEventListener("keydown", (event) => {
    if (event.ctrlKey || event.metaKey || event.altKey || isTextEntry(event.target)) return;
    const slot = slotFor(event.key);
    if (!event.repeat) {
      const mapped = slot !== null ? "preset" : keys[event.key.length === 1 ? event.key.toLowerCase() : event.key];
      report(event.key, event.code, mapped || null);
    }
    if (slot !== null) {
      event.preventDefault();
      if (event.repeat || holds.has(slot)) return;
      // Shortly into a hold, the display says that holding on will save a preset.
      const hint = setTimeout(() => send("preset_holding", { slot }), 600);
      const timer = setTimeout(() => {
        holds.set(slot, null);
        send("preset_save", { slot });
      }, holdSeconds * 1000);
      holds.set(slot, timer);
      hints.set(slot, hint);
      return;
    }
    const action = keys[event.key.length === 1 ? event.key.toLowerCase() : event.key];
    if (!action) return;
    event.preventDefault();
    if (event.repeat && !repeatOk.has(action)) return;
    send(action);
  });

  target.addEventListener("keyup", (event) => {
    const slot = slotFor(event.key);
    if (slot === null || !holds.has(slot)) return;
    const timer = holds.get(slot);
    holds.delete(slot);
    clearTimeout(hints.get(slot));
    hints.delete(slot);
    if (timer !== null) {
      clearTimeout(timer);
      send("preset_recall", { slot });
    }
  });

  target.addEventListener("blur", () => {
    for (const timer of holds.values()) if (timer) clearTimeout(timer);
    for (const hint of hints.values()) clearTimeout(hint);
    holds.clear();
    hints.clear();
  });
}

export function formatTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) seconds = 0;
  const s = Math.floor(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}
