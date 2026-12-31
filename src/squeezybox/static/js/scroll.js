// A line that is too long for its slot: it rests at the start, slides until its end is in
// view, rests again, then fades back to the start and stays there (once for each thing it
// shows: a new track or menu item scrolls again, the same one does not). A line that
// fits never moves, and is
// never shrunk to fit. The same for text and dot-matrix lines: the content is whatever
// `fill` puts in the line's single inline-block span. The animation only changes
// transform and opacity, which the compositor handles without repainting.
//
// The container clips (overflow: hidden) and holds that one span.

const START_PAUSE = 3000; // ms at the start, so the beginning can be read
const END_PAUSE = 2000; // ms at the end
const FADE = 400; // ms to fade out at the end and back in at the start

// Fills the line unless `key` (what it shows) is unchanged since last time, then scrolls
// it if it overflows. Returns the length of one full cycle in ms, or 0 when it fits.
export function scrollLine(container, key, fill, unit, { scroll = true } = {}) {
  const fullKey = `${key}|${container.clientWidth}|${unit}|${scroll}`;
  if (container.dataset.key === fullKey) return Number(container.dataset.cycle || 0);
  container.dataset.key = fullKey;
  let span = container.firstElementChild;
  if (!span) span = container.appendChild(document.createElement("span"));
  span.getAnimations().forEach((a) => a.cancel());
  fill(span);
  const overflow = span.offsetWidth - container.clientWidth;
  const fits = overflow <= 2 || !container.clientWidth;
  container.classList.toggle("overflowing", !fits);
  if (fits || !scroll) {
    container.dataset.cycle = "0";
    return 0;
  }
  const speed = unit * 12; // px per second: steady enough to read while it moves
  const travel = overflow + unit * 16; // clear of the faded edge
  const slide = (travel / speed) * 1000;
  const total = START_PAUSE + slide + END_PAUSE + FADE * 2;
  const at = (ms) => ms / total;
  const end = `translateX(${-travel}px)`;
  span.animate(
    [
      { offset: 0, transform: "translateX(0)", opacity: 1 },
      { offset: at(START_PAUSE), transform: "translateX(0)", opacity: 1, easing: "ease-in-out" },
      { offset: at(START_PAUSE + slide), transform: end, opacity: 1 },
      { offset: at(START_PAUSE + slide + END_PAUSE), transform: end, opacity: 1 },
      { offset: at(START_PAUSE + slide + END_PAUSE + FADE), transform: end, opacity: 0 },
      { offset: at(START_PAUSE + slide + END_PAUSE + FADE), transform: "translateX(0)", opacity: 0 },
      { offset: 1, transform: "translateX(0)", opacity: 1 },
    ],
    { duration: total, iterations: 1 },
  );
  container.dataset.cycle = String(Math.round(total));
  return total;
}

// Forget measurements, for example once fonts have loaded or the size has changed.
export function resetScrollers(root = document) {
  for (const el of root.querySelectorAll(".line")) el.dataset.key = "";
}
