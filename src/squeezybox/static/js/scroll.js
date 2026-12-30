// Text that is too long for its line: it rests at the start, slides until its end is in
// view, rests again, then fades back to the start. Text that fits never moves, and type
// is never shrunk to fit. The animation only changes transform and opacity, which the
// compositor handles without repainting.
//
// The container clips (overflow: hidden) and holds one inline-block span.

const START_PAUSE = 3000; // ms at the start, so the beginning can be read
const END_PAUSE = 2000; // ms at the end
const FADE = 400; // ms to fade out at the end and back in at the start

// Returns the length of one full cycle in ms, or 0 when the text fits.
export function scrollText(container, text, unit) {
  const key = `${text}|${container.clientWidth}|${unit}`;
  if (container.dataset.key === key) return Number(container.dataset.cycle || 0);
  container.dataset.key = key;
  let span = container.firstElementChild;
  if (!span) span = container.appendChild(document.createElement("span"));
  span.getAnimations().forEach((a) => a.cancel());
  span.textContent = text;
  const overflow = span.offsetWidth - container.clientWidth;
  const fits = overflow <= 2 || !container.clientWidth;
  container.classList.toggle("overflowing", !fits);
  if (fits) {
    container.dataset.cycle = "0";
    return 0;
  }
  const speed = unit * 12; // px per second: steady enough to read while it moves
  const scroll = ((overflow + unit * 16) / speed) * 1000;
  const total = START_PAUSE + scroll + END_PAUSE + FADE * 2;
  const at = (ms) => ms / total;
  const end = `translateX(${-(overflow + unit * 16)}px)`; // clear of the faded edge
  span.animate(
    [
      { offset: 0, transform: "translateX(0)", opacity: 1 },
      { offset: at(START_PAUSE), transform: "translateX(0)", opacity: 1, easing: "ease-in-out" },
      { offset: at(START_PAUSE + scroll), transform: end, opacity: 1 },
      { offset: at(START_PAUSE + scroll + END_PAUSE), transform: end, opacity: 1 },
      { offset: at(START_PAUSE + scroll + END_PAUSE + FADE), transform: end, opacity: 0 },
      { offset: at(START_PAUSE + scroll + END_PAUSE + FADE), transform: "translateX(0)", opacity: 0 },
      { offset: 1, transform: "translateX(0)", opacity: 1 },
    ],
    { duration: total, iterations: Infinity },
  );
  container.dataset.cycle = String(Math.round(total));
  return total;
}

// Forget measurements, for example once fonts have loaded or the size has changed.
export function resetScrollers(root = document) {
  for (const el of root.querySelectorAll(".scroller")) el.dataset.key = "";
}
