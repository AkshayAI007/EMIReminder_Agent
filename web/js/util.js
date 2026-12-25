export const $ = (id) => document.getElementById(id);

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "text") node.textContent = value;
    else if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.filter(Boolean));
  return node;
}

export const money = (amount) =>
  new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(amount);
export const initials = (name) => name.split(/\s+/).map((part) => part[0]).slice(0, 2).join("");
export const words = (value) => String(value).replaceAll("_", " ");
export const sentence = (value) => words(value).replace(/^./, (first) => first.toUpperCase());
export const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
export const dayLabel = (date, options = { day: "numeric", month: "short", year: "numeric" }) =>
  new Date(`${date}T12:00:00`).toLocaleDateString("en-GB", options);
export const clock = (at) => new Date(at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
export const length = (seconds) =>
  `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;

export function calledAt(at) {
  const date = new Date(at);
  return date.toDateString() === new Date().toDateString()
    ? `Today ${clock(at)}`
    : `${date.toLocaleDateString("en-GB", { day: "numeric", month: "short" })} ${clock(at)}`;
}

export function dueText(borrower) {
  if (borrower.days_overdue) return `${borrower.days_overdue} day${borrower.days_overdue > 1 ? "s" : ""} overdue`;
  const today = new Date();
  today.setHours(12, 0, 0, 0);
  const days = Math.round((new Date(`${borrower.due_date}T12:00:00`) - today) / 86400000);
  return days <= 0 ? "Due today" : days === 1 ? "Due tomorrow" : `Due in ${days} days`;
}

/** What one call came to, in words, plus a tone used for colour and filtering. */
export function result(row) {
  if (row.stage !== "ended" && row.stage !== "dropped") return { label: "In progress", tone: "live" };
  if (row.stage === "dropped" && row.outcome === "no_outcome") return { label: "Interrupted", tone: "muted" };
  const tone = row.escalate_to_human
    ? "warn"
    : ["promise_to_pay", "already_paid", "payment_link_sent"].includes(row.outcome)
      ? "good"
      : "muted";
  return { label: sentence(row.outcome), tone };
}

export async function api(path, body, method) {
  let response;
  try {
    response = await fetch(path, {
      method: method ?? (body === undefined ? "GET" : "POST"),
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(8000),
    });
  } catch (error) {
    throw new Error(error.name === "TimeoutError"
      ? "The server took too long to respond. Please try again."
      : "Cannot reach the server. Check that it is running and try again.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "The server could not complete this request.");
  return data;
}

let toastTimer = 0;
export function toast(text) {
  clearTimeout(toastTimer);
  $("toast").textContent = text;
  $("toast").hidden = false;
  toastTimer = setTimeout(() => { $("toast").hidden = true; }, 4000);
}

export function download(name, data) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const link = el("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
