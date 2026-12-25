// Draws one call: transcript, progress, server permissions, phone and record.
import { describe } from "./events.js";
import { $, dayLabel, dueText, el, money, sentence, words } from "./util.js";

const FACTS = {
  identity: "Identity", verified_by: "Verified by", better_time: "Better time", outcome: "Outcome",
  payment_date: "Payment date", paid_on: "Paid on", paid_via: "Paid by", reason: "Reason",
  link_status: "Payment link", callback: "Callback about", callback_time: "Callback time", end_reason: "Ended by",
};

let lines = [];
let seen = new Set();
let customer = "";
export let transcript = [];
export let snapshot = null;

export function showBorrower(b) {
  customer = b.name;
  $("customer-name").textContent = b.name;
  $("loan-amount").textContent = money(b.amount);
  $("due-date").textContent = dayLabel(b.due_date);
  $("loan-type").textContent = sentence(b.loan_type);
  $("loan-id").textContent = b.borrower_id;
  $("language").textContent = b.language === "Hindi" ? "Hindi / Hinglish" : "English";
  $("due-chip").textContent = dueText(b);
  $("due-chip").className = `chip ${b.days_overdue ? "warn" : "good"}`;
  $("mobile-answer").textContent = b.demo_answers.mobile_last4;
  $("dob-answer").textContent = dayLabel(b.demo_answers.date_of_birth);
  // The same first lines the agents are built with (agent/build_agents.py).
  $("opener").textContent = b.language === "Hindi"
    ? `नमस्ते, मैं Lumen Finance से सावी बोल रही हूँ। क्या मेरी बात ${b.variables.customer_name} जी से हो रही है?`
    : `Hello, this is Saavi calling from Lumen Finance. Am I speaking with ${b.variables.customer_name_en}?`;
}

export function reset() {
  lines = [];
  seen = new Set();
  transcript = [];
  snapshot = null;
  $("transcript").replaceChildren();
  $("transcript").hidden = true;
  $("briefing").hidden = false;
  $("sms").hidden = true;
  $("phone-card").hidden = true;
  $("record-card").hidden = true;
  $("sms-link").removeAttribute("href");
  $("preview-pay").hidden = true;
  $("preview-pay").disabled = false;
  $("preview-pay").textContent = "Try sample payment";
  $("facts").replaceChildren();
  $("facts").hidden = true;
  $("json").hidden = true;
  $("record").textContent = "";
  $("export").disabled = true;
  $("duration").textContent = "00:00";
  gates({});
}

const toEnd = () => { $("scroller").scrollTop = $("scroller").scrollHeight; };

/** Swap the briefing for the conversation and keep the newest line and the meter in view. */
export function follow() {
  $("briefing").hidden = true;
  $("transcript").hidden = false;
  requestAnimationFrame(toEnd);
}

function place(at, node) {
  $("briefing").hidden = true;
  $("transcript").hidden = false;
  const index = lines.findIndex((line) => line.at > at);
  if (index === -1) {
    $("transcript").append(node);
    lines.push({ at, node });
  } else {
    $("transcript").insertBefore(node, lines[index].node);
    lines.splice(index, 0, { at, node });
  }
  toEnd();
}

export function addLine(who, message) {
  const at = Date.now();
  const name = who === "Customer" ? customer : who;
  transcript.push({ speaker: who, text: message, at: new Date(at).toISOString() });
  place(at, el("li", { class: who === "Saavi" ? "turn" : "turn customer" },
    el("time", { text: $("duration").textContent }),
    el("b", { text: name.split(" ")[0] }),
    el("p", { text: message, dir: "auto" })));
}

function gates(state) {
  const open = state.identity === "confirmed";
  const set = (id, text, tone) => {
    $(id).className = tone;
    $(id).querySelector("b").textContent = text;
  };
  const attempts = Number(state.identity_attempts || 0);
  if (open) set("gate-identity", "Passed", "good");
  else if (state.identity) set("gate-identity", sentence(state.identity), "bad");
  else set("gate-identity", attempts ? "1 of 2 tries failed" : "Waiting", attempts ? "bad" : "");

  const link = state.link_status;
  if (link) set("gate-link", sentence(link), link === "failed" ? "bad" : "good");
  else set("gate-link", open ? "Unlocked" : "Locked", open ? "open" : "");

  if (state.outcome) set("gate-outcome", "Saved", "good");
  else set("gate-outcome", open ? "Unlocked" : "Locked", open ? "open" : "");

  if (state.callback) set("gate-callback", "Requested", "good");
  else set("gate-callback", open ? "Unlocked" : "Locked", open ? "open" : "");
}

export function render(next) {
  const { call: state, events, record, preview } = next;
  snapshot = next;
  for (const event of events) {
    const key = event.id ?? `${event.type}|${event.at}`;
    if (seen.has(key) || event.type === "started") continue;
    seen.add(key);
    const { text, good } = describe(event);
    place(Date.parse(event.at), el("li", { class: good ? "event" : "event bad" }, el("span", { text })));
  }
  gates(state);

  const facts = Object.entries(FACTS).filter(([key]) => state[key]).flatMap(([key, label]) =>
    [el("dt", { text: label }), el("dd", { text: key.endsWith("_date") || key === "paid_on" ? dayLabel(state[key]) : words(state[key]) })]);
  $("facts").replaceChildren(...facts);
  $("facts").hidden = !facts.length;
  $("record-card").hidden = false;
  $("json").hidden = false;
  $("record").textContent = JSON.stringify(record, null, 2);
  $("export").disabled = false;

  $("sms").hidden = !state.sms_text;
  $("phone-card").hidden = !state.sms_text;
  $("sms-link").hidden = Boolean(preview);
  $("preview-pay").hidden = !preview || !state.sms_text;
  if (state.sms_text) {
    $("sms-text").textContent = state.sms_text.replace(/https?:\/\/\S+\/pay\/\S+/, "the secure link below.");
    if (!preview && state.link_token) $("sms-link").href = `/pay/${encodeURIComponent(state.link_token)}`;
  }
}
