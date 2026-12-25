// Boot and routing. Each view lives in its own module under js/.
import { agentState, callUnavailable, initCall, revealChosen, showResults } from "./js/call.js";
import { initLog, loadLog } from "./js/log.js";
import { $, api, el } from "./js/util.js";

const VIEWS = ["call", "log", "followups"];
let count = 0;

function route() {
  const hash = location.hash.slice(1);
  if (hash === "main") return; // the skip link
  const view = VIEWS.includes(hash) ? hash : "call";
  for (const name of VIEWS) $(`view-${name}`).hidden = name !== view;
  for (const link of document.querySelectorAll("nav [data-view]")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.title = `${{ call: "Call", log: "Call log", followups: "Follow-ups" }[view]} · Saavi`;
  if (view === "call") revealChosen();
  else if (agentState.live) loadLog();
}

function openInfo(kind) {
  $("info-title").textContent = kind === "guide" ? "How to test Saavi" : "Agent details";
  if (kind === "guide") {
    $("info-body").replaceChildren($("guide-template").content.cloneNode(true));
  } else {
    const facts = {
      "Voice platform": "ElevenLabs Agents",
      Languages: "Hindi, Hinglish and English",
      "Upcoming reminder": agentState.agents.upcoming ? "Configured" : "Not configured",
      "Overdue reminder": agentState.agents.overdue ? "Configured" : "Not configured",
      "Live service": agentState.live ? "Connected" : "Unavailable",
      "Sample borrowers": String(count),
    };
    $("info-body").replaceChildren(
      el("dl", { class: "pairs" }, ...Object.entries(facts).flatMap(([key, value]) => [el("dt", { text: key }), el("dd", { text: value })])),
      el("p", { class: "fine", text: "Identity checks and actions are decided by the server. Agent IDs are set in data/agents.json." }));
  }
  $("info-dialog").showModal();
}

for (const button of document.querySelectorAll("[data-dialog]")) button.addEventListener("click", () => openInfo(button.dataset.dialog));
for (const dialog of document.querySelectorAll("dialog")) {
  dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
}

async function boot() {
  initLog(showResults);
  let config;
  let live = false;
  let error = "";
  try {
    config = await api("/api/config");
    live = true;
  } catch (failure) {
    error = failure.message;
    try { config = await api("/api/preview-config"); } catch { /* reported below */ }
  }
  addEventListener("hashchange", route);
  if (!config?.borrowers?.length) {
    callUnavailable(error || "No sample borrowers are configured.");
    route();
    return;
  }
  agentState.agents = config.agents || {};
  count = config.borrowers.length;
  initCall(config.borrowers, live, loadLog);
  if (live) {
    $("status").textContent = "Ready to call";
  } else {
    $("error").textContent = `${error} You can still watch the silent preview.`;
    $("error").hidden = false;
  }
  route(); // opening any other view loads the log itself
  if (!live || !$("view-call").hidden) await loadLog();
  // Keep the log current while someone is looking at it.
  setInterval(() => { if (!document.hidden && $("view-call").hidden && agentState.live) loadLog(); }, 15000);
}

boot();
