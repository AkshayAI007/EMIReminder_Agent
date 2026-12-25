// The meter under the conversation: who is talking, and how loudly.
import { $, el } from "./util.js";

const BARS = 60;
const still = matchMedia("(prefers-reduced-motion: reduce)");
let levels = [];
let source = null;
let pulse = { until: 0, saavi: true };
let customer = "";
let last = 0;

/** Show the meter for one call. A live call passes read(), returning { level: 0..1, saavi }. */
export function open(name, read = null) {
  customer = name.split(" ")[0];
  source = read;
  pulse = { until: 0, saavi: true };
  levels = Array(BARS).fill(0);
  $("bars").replaceChildren(...levels.map(() => el("i")));
  $("speaker").textContent = "Saavi";
  $("meter").classList.remove("customer");
  $("meter").hidden = false;
}

export function close() {
  source = null;
  $("meter").hidden = true;
}

/** The silent preview has no audio, so each scripted line gives the bars a short push. */
export function burst(saavi) {
  pulse = { until: performance.now() + 900, saavi };
}

function sample(now) {
  if (source) {
    const { level, saavi } = source();
    return { level: Math.min(1, level * 1.7), saavi };
  }
  const talking = now < pulse.until;
  return { level: talking ? 0.2 + Math.abs(Math.sin(now / 70) * Math.sin(now / 190)) * 0.7 : 0, saavi: pulse.saavi };
}

function draw(now) {
  requestAnimationFrame(draw);
  if ($("meter").hidden || now - last < (still.matches ? 250 : 60)) return;
  last = now;
  const { level, saavi } = sample(now);
  levels.push(level);
  levels.shift();
  $("meter").classList.toggle("customer", !saavi);
  $("speaker").textContent = saavi ? "Saavi" : customer;
  [...$("bars").children].forEach((bar, i) => {
    const rest = still.matches ? 3 : 4 + Math.sin(i * 0.45 + now / 420) * 2;
    bar.style.height = `${Math.round(Math.max(rest, levels[i] * 28))}px`;
  });
}

requestAnimationFrame(draw);
