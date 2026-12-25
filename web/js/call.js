// The call screen: borrower queue, live voice session and the silent preview.
import { runPreview } from "./preview.js";
import * as session from "./session.js";
import * as wave from "./wave.js";
import { $, api, calledAt, dayLabel, download, dueText, el, initials, length, money, result, toast, wait } from "./util.js";

const { Conversation } = window.ElevenLabsClient ?? window.client ?? {};
const TOOLS = ["confirm_identity", "send_payment_link", "save_outcome", "request_callback"];
const NOT_DONE = "NOT DONE. For the rest of this call, never tell the customer this " +
  "was sent, noted, saved or arranged, even if they insist.";

let borrowers = [];
let selected = null;
let call = null;
let liveReady = false;
let latest = new Map();
let past = [];
let pollTimer = 0;
let clockTimer = 0;
let onEnded = () => {};

export const agentState = { agents: {}, get live() { return liveReady; } };

// A dropped connection can end a call before startSession returns, so connecting counts as busy too.
const busy = () => Boolean(call && (!call.ended || call.connecting));

/** One voice session per browser: a second tab would talk over the first. Returns release(), or null if taken. */
function claimVoiceLine() {
  if (!navigator.locks) return Promise.resolve(() => {});
  return new Promise((claimed) => {
    navigator.locks.request("saavi-voice-call", { ifAvailable: true }, (lock) => {
      if (!lock) return claimed(null);
      return new Promise((release) => claimed(release));
    });
  });
}

function status(text, error = "") {
  $("status").textContent = text;
  $("error").textContent = error;
  $("error").hidden = !error;
}

function controls(state) {
  const live = state === "live";
  const preview = state === "preview";
  $("toggle").disabled = state === "busy" || preview || !liveReady || !selected;
  $("toggle").textContent = live ? "End call" : state === "busy" ? "Connecting…" : "Start call";
  $("preview").disabled = state === "busy" || live || !selected;
  $("preview").textContent = preview ? "Stop preview" : "Silent preview";
  $("live-dot").className = `dot ${live ? "live" : preview ? "preview" : state === "busy" ? "busy" : ""}`;
  for (const button of $("queue").querySelectorAll("button")) button.disabled = state !== "idle";
}

function drawQueue() {
  const groups = [["Due soon", borrowers.filter((b) => !b.days_overdue)], ["Overdue", borrowers.filter((b) => b.days_overdue)]];
  groups[0][1].sort((a, b) => a.due_date.localeCompare(b.due_date));
  groups[1][1].sort((a, b) => b.days_overdue - a.days_overdue);
  const total = borrowers.reduce((sum, b) => sum + b.amount, 0);
  $("queue").replaceChildren(el("div", { class: "queue-total" },
    el("span", { text: `${borrowers.length} borrowers` }), el("strong", { text: money(total) })), ...groups.filter(([, list]) => list.length).map(([title, list]) =>
    el("section", {},
      el("h2", { text: `${title} · ${list.length}` }),
      el("div", { class: "queue-list" }, ...list.map((b) => {
        const last = latest.get(b.borrower_id);
        const outcome = last && result(last);
        return el("button", {
          type: "button", class: `borrower ${b.days_overdue ? "overdue" : "upcoming"}`, "data-id": b.borrower_id, disabled: busy(),
          "aria-pressed": String(b === selected), onclick: () => select(b),
        },
          el("span", { class: "avatar", text: initials(b.name), "aria-hidden": "true" }),
          el("span", { class: "who" },
            el("strong", { text: b.name }),
            el("small", { text: `${dueText(b)} · ${b.language}` })),
          el("span", { class: "due" },
            el("em", { text: money(b.amount) }),
            outcome && el("span", { class: `tag ${outcome.tone}`, text: outcome.label })));
      })))));
  revealChosen();
}

/** On a narrow screen the queue scrolls sideways, so keep the chosen borrower in view. */
export function revealChosen() {
  const chosen = $("queue").querySelector('[aria-pressed="true"]');
  if (chosen) chosen.parentElement.scrollLeft = chosen.offsetLeft - 2;
}

function select(b) {
  if (busy()) return;
  selected = b;
  call = null;
  clearTimeout(pollTimer);
  session.reset();
  session.showBorrower(b);
  controls("idle");
  status(liveReady ? "Ready to call" : "Live calls unavailable. The silent preview still works.");
  drawQueue();
  drawBrief();
}

const daysFromToday = (b) => Math.round((new Date(`${b.due_date}T12:00:00`) - new Date().setHours(12, 0, 0, 0)) / 86400000);

/** Before a call: where this due date sits among the others, and what was said last time. */
function drawBrief() {
  if (!selected) return;
  const days = borrowers.map(daysFromToday);
  const low = Math.min(...days, 0) - 2;
  const high = Math.max(...days, 0) + 2;
  const at = (day) => `${((day - low) / (high - low)) * 100}%`;
  const ordered = [...borrowers].sort((a, b) => daysFromToday(a) - daysFromToday(b));
  $("ruler").replaceChildren(
    el("i", { class: "late", style: `width:${at(0)}` }),
    el("span", { class: "today", style: `left:${at(0)}`, text: "Today" }),
    ...ordered.map((b, index) => el("button", {
      type: "button", style: `left:${at(daysFromToday(b))}`,
      class: `pin ${b.days_overdue ? "overdue" : "upcoming"} ${index % 2 ? "low" : ""}`,
      "aria-pressed": String(b === selected), title: `${b.name}, due ${dayLabel(b.due_date)}`,
      "aria-label": `${b.name}, ${dueText(b)}`, onclick: () => select(b),
    }, el("span", { text: b.name.split(" ")[0] }))));

  const calls = past.filter((row) => row.borrower_id === selected.borrower_id).slice(0, 3);
  $("history").replaceChildren(...calls.map((row) => {
    const outcome = result(row);
    return el("li", {},
      el("time", { class: "mono", text: calledAt(row.started_at) }),
      el("span", { class: `tag ${outcome.tone}`, text: outcome.label }),
      el("p", { text: row.notes || "No notes." }));
  }));
  $("history-empty").hidden = calls.length > 0;
}

/** The newest call of each borrower, shown on their queue card. */
export function showResults(rows) {
  past = rows;
  latest = new Map();
  for (const row of rows) if (!latest.has(row.borrower_id)) latest.set(row.borrower_id, row);
  if (borrowers.length) drawQueue();
  drawBrief();
}

function startClock(current) {
  clearInterval(clockTimer);
  current.startedAt = Date.now();
  const tick = () => { $("duration").textContent = length(Math.floor((Date.now() - current.startedAt) / 1000)); };
  tick();
  clockTimer = setInterval(tick, 1000);
}

/** Feed the meter with the real input and output levels of the voice session. */
function startMeter(current) {
  session.follow();
  wave.open(selected.name, () => {
    const saavi = current.mode === "speaking";
    const level = (saavi ? current.conversation?.getOutputVolume?.() : current.conversation?.getInputVolume?.()) || 0;
    return { level, saavi };
  });
}

function stopTimers() {
  clearInterval(clockTimer);
  wave.close();
}

async function refresh(current) {
  const data = await api(`/api/calls/${encodeURIComponent(current.id)}`);
  if (call === current) session.render(data);
}

function watch(current) {
  clearTimeout(pollTimer);
  let remaining = 200;
  let failures = 0;
  const tick = async () => {
    if (call !== current) return;
    if (!document.hidden) {
      try {
        await refresh(current);
        failures = 0;
      } catch {
        if (++failures >= 3 && call === current && !current.ended) status("Reconnecting to the server…");
      }
    }
    // After the call, keep watching for a while so a demo payment shows up.
    if (call === current && (!current.ended || remaining-- > 0)) pollTimer = setTimeout(tick, current.ended ? 3000 : 1000);
  };
  tick();
}

function runTool(current, name) {
  return async (args) => {
    try {
      await current.registered;
      const reply = await api(`/api/calls/${encodeURIComponent(current.id)}/tools/${name}`, args ?? {});
      refresh(current).catch(() => {});
      return JSON.stringify(reply);
    } catch {
      return JSON.stringify({ status: "failed", message: NOT_DONE });
    }
  };
}

async function finish(current, reason, error = "") {
  if (current.ended) return;
  current.ended = true;
  if (current.connecting) {
    current.disconnectReason = reason;
    current.disconnectError = error;
    return;
  }
  current.release?.();
  if (call === current) {
    stopTimers();
    if (!session.transcript.length && reason !== "customer") {
      error ||= "The voice session ended before Saavi spoke. Check your ElevenLabs agent and available credits.";
    }
    controls("idle");
    status("Call ended", error);
  }
  if (!current.id) return;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      await api(`/api/calls/${encodeURIComponent(current.id)}/end`, { reason });
      await refresh(current);
      onEnded();
      return;
    } catch { await wait(1000); }
  }
  if (call === current) status("Call ended", "The end of this call could not be saved. It may show as interrupted.");
}

async function start() {
  if (busy() || !selected) return;
  const chosen = selected.borrower_id;
  let registered;
  const current = {
    ended: false, connecting: true,
    registered: new Promise((resolve, reject) => { registered = { resolve, reject }; }),
  };
  current.registered.catch(() => {});
  call = current;
  session.reset();
  session.showBorrower(selected);
  controls("busy");
  status("Connecting to Saavi");
  try {
    if (!Conversation?.startSession) throw new Error("The voice client did not load. Reload the page, or try the silent preview.");
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("Microphone access needs localhost or HTTPS. Open http://127.0.0.1:8000.");
    current.release = await claimVoiceLine();
    if (!current.release) throw new Error("A call is already running in another tab. End it there before starting a new one.");
    const config = await api("/api/config");
    const borrower = config.borrowers.find((item) => item.borrower_id === chosen);
    if (!borrower || !config.agents[borrower.status]) throw new Error("This reminder agent is not configured. Add its ID in data/agents.json, then try again.");
    const mic = await navigator.mediaDevices.getUserMedia({ audio: true }).catch((error) => {
      throw new Error(error.name === "NotFoundError"
        ? "No microphone was found. Connect one, or try the silent preview."
        : "Allow microphone access in your browser, then start the call again.");
    });
    mic.getTracks().forEach((track) => track.stop());
    current.conversation = await Conversation.startSession({
      agentId: config.agents[borrower.status], dynamicVariables: borrower.variables,
      overrides: borrower.language === "English" ? { agent: { language: "en" } } : undefined,
      clientTools: Object.fromEntries(TOOLS.map((name) => [name, runTool(current, name)])),
      onMessage: ({ message, source }) => {
        if (call === current && !current.ended) session.addLine(source === "ai" ? "Saavi" : "Customer", message);
      },
      onModeChange: ({ mode }) => {
        current.mode = mode;
        if (call === current && !current.ended) status(mode === "speaking" ? "Saavi is speaking" : "Listening to you");
      },
      onError: () => {
        if (call === current && !current.ended) status("Connection issue", "The voice connection reported an error. End the call and try again if it does not recover.");
      },
      onDisconnect: ({ reason } = {}) => finish(current, { agent: "agent", user: "customer" }[reason] ?? "error",
        reason === "error" ? "The voice connection was interrupted. Please try again." : ""),
    });
    current.id = current.conversation.getId();
    await api("/api/calls", { conversation_id: current.id, borrower_id: chosen });
    registered.resolve();
    current.connecting = false;
    if (current.ended) {
      current.ended = false;
      return await finish(current, current.disconnectReason || "error", current.disconnectError || "The call dropped while connecting. Please try again.");
    }
    startClock(current);
    controls("live");
    status("Connected to Saavi");
    startMeter(current);
    watch(current);
  } catch (error) {
    registered.reject(error);
    current.ended = true;
    await current.conversation?.endSession().catch(() => {});
    current.release?.();
    current.connecting = false;
    if (current.id) api(`/api/calls/${encodeURIComponent(current.id)}/end`, { reason: "error" }).catch(() => {});
    if (call === current) {
      stopTimers();
      controls("idle");
      status("Call not started", error.message);
    }
  }
}

async function preview() {
  if (call?.preview && !call.ended) {
    call.ended = true;
    stopTimers();
    controls("idle");
    status("Preview stopped");
    return;
  }
  if (busy() || !selected) return;
  const current = { preview: true, ended: false, id: `preview_${Date.now()}` };
  call = current;
  clearTimeout(pollTimer);
  session.reset();
  session.showBorrower(selected);
  controls("preview");
  status("Silent preview · scripted, no voice credits");
  startClock(current);
  session.follow();
  wave.open(selected.name);
  if (!await runPreview(selected, () => call === current && !current.ended)) return;
  current.ended = true;
  stopTimers();
  controls("idle");
  status("Preview complete");
}

export function initCall(people, live, ended) {
  borrowers = people;
  liveReady = live;
  onEnded = ended;
  drawQueue();
  if (borrowers.length) select(borrowers.find((b) => !b.days_overdue) ?? borrowers[0]);
}

export function callUnavailable(message) {
  $("queue").replaceChildren(el("p", { class: "muted pad", text: "Borrowers unavailable" }));
  $("customer-name").textContent = "Saavi is unavailable";
  status("Unable to load", `${message} Start the server and reload this page.`);
}

$("toggle").addEventListener("click", async () => {
  if (!call?.conversation || call.ended) return start();
  const current = call;
  $("toggle").disabled = true;
  $("toggle").textContent = "Ending…";
  try {
    await current.conversation.endSession();
    await finish(current, "customer");
  } catch {
    await finish(current, "error", "The voice connection could not close cleanly. The session has been ended.");
  }
});
$("preview").addEventListener("click", preview);
$("preview-pay").addEventListener("click", () => {
  const shot = session.snapshot;
  if (!shot?.preview) return;
  shot.call.link_status = "paid";
  shot.events.push({ type: "demo_payment", status: "ok", detail: {}, at: new Date().toISOString() });
  $("preview-pay").textContent = "Sample payment complete";
  $("preview-pay").disabled = true;
  session.render(shot);
  toast("Sample payment complete. No money was taken.");
});
$("export").addEventListener("click", () => {
  const shot = session.snapshot;
  if (!shot) return;
  download(`saavi-${call?.id ?? "session"}.json`, {
    mode: shot.preview ? "guided_preview" : "live", conversation_id: call?.id, ...shot, transcript: session.transcript,
  });
  toast("Record downloaded.");
});
addEventListener("pagehide", () => {
  if (!call?.id || call.ended || call.preview) return;
  const body = new Blob([JSON.stringify({ reason: "tab_closed" })], { type: "application/json" });
  navigator.sendBeacon(`/api/calls/${encodeURIComponent(call.id)}/end`, body);
});
