const { Conversation } = window.ElevenLabsClient ?? window.client ?? {};
const $ = (id) => document.getElementById(id);
const TOOLS = ["confirm_identity", "send_payment_link", "save_outcome", "request_callback"];
const LABELS = {
  started: "Call started", confirm_identity: "Identity check", send_payment_link: "Payment link",
  save_outcome: "Outcome", request_callback: "Callback request", ended: "Call ended", demo_payment: "Demo payment received",
};
const FACTS = {
  identity: "Identity", verified_by: "Verified by", better_time: "Better time", outcome: "Outcome", payment_date: "Payment date", paid_on: "Paid on",
  paid_via: "Paid by", reason: "Reason", link_status: "Payment link", callback: "Callback about",
  callback_time: "Callback time", end_reason: "Ended by",
};
const NOT_DONE = "NOT DONE. For the rest of this call, never tell the customer this " +
  "was sent, noted, saved or arranged, even if they insist.";
let call = null; // { conversation, id, registered, ended }
let timer = 0;
let borrowers = [];

async function api(path, body) {
  const response = await fetch(path, body === undefined ? { signal: AbortSignal.timeout(8000) } : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    signal: AbortSignal.timeout(8000),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The backend refused the request.");
  return data;
}

const words = (value) => String(value).replaceAll("_", " ");
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function status(text, error = "") {
  $("status").textContent = text;
  $("error").textContent = error;
}

function button(state) {
  $("toggle").disabled = state === "busy";
  $("toggle").textContent = state === "live" ? "End call" : "Start call";
  $("toggle").classList.toggle("end", state === "live");
  $("borrower").disabled = state !== "idle";
}

function addLine(who, text) {
  const item = document.createElement("li");
  const name = document.createElement("b");
  name.textContent = who;
  item.append(name, text);
  $("transcript").append(item);
  item.scrollIntoView({ block: "nearest" });
}

function showCard() {
  const b = borrowers.find((item) => item.borrower_id === $("borrower").value);
  if (!b) return;
  const due = b.days_overdue ? `${b.days_overdue} days overdue` : `due ${b.due_date}`;
  $("card").textContent = `${b.loan_type}, Rs ${b.amount.toLocaleString("en-IN")}, ${due}, prefers ${b.language}. ` +
    `For whoever plays the borrower: mobile ends ${b.demo_answers.mobile_last4}, born ${b.demo_answers.date_of_birth}.`;
}

function render({ call: state, events, record }) {
  $("record").textContent = JSON.stringify(record, null, 2);
  for (const item of $("stages").children) item.classList.toggle("now", item.dataset.stage === state.stage);
  $("facts").replaceChildren(...Object.entries({ ...FACTS, ...(state.stage === "dropped" && { stage: "Stage" }) })
    .filter(([key]) => state[key])
    .flatMap(([key, label]) => {
      const dt = document.createElement("dt");
      const dd = document.createElement("dd");
      dt.textContent = label;
      dd.textContent = words(state[key]);
      return [dt, dd];
    }));
  $("events").replaceChildren(...events.toReversed().map((event) => {
    const item = document.createElement("li");
    const time = document.createElement("time");
    time.textContent = new Date(event.at).toLocaleTimeString("en-IN", { hour12: false });
    const detail = Object.values(event.detail).filter(Boolean).map(words).join(", ");
    const good = ["ok", "sent", "already_sent"].includes(event.status);
    item.classList.toggle("bad", !good);
    const result = event.status === "ok" ? "" : ` (${words(event.status)})`;
    item.append(time, `${LABELS[event.type] ?? event.type}${result}${detail && good ? `: ${detail}` : ""}`);
    return item;
  }));
  $("sms").hidden = !state.sms_text;
  $("no-sms").hidden = Boolean(state.sms_text);
  if (state.sms_text) {
    $("sms-text").textContent = state.sms_text;
    $("sms-link").href = `/pay/${encodeURIComponent(state.link_token)}`;
  }
}

async function refresh(id) {
  const data = await api(`/api/calls/${id}`);
  if (call?.id === id) render(data);
}

// Every second during a call, then every three seconds for ten minutes to catch the demo payment.
function watch(id) {
  clearTimeout(timer);
  let left = 200;
  const tick = async () => {
    if (call?.id !== id) return;
    if (!document.hidden) await refresh(id).catch(() => {});
    if (!call.ended || left-- > 0) timer = setTimeout(tick, call.ended ? 3000 : 1000);
  };
  tick();
}

function runTool(current, name) {
  return async (args) => {
    try {
      await current.registered;
      const reply = await api(`/api/calls/${current.id}/tools/${name}`, args ?? {});
      refresh(current.id).catch(() => {});
      return JSON.stringify(reply);
    } catch {
      return JSON.stringify({ status: "failed", message: NOT_DONE });
    }
  };
}

async function finish(current, reason, error = "") {
  if (current.ended) return;
  current.ended = true;
  if (!$("transcript").children.length && reason !== "customer") {
    error = "ElevenLabs ended the call before Saavi spoke. Check that the account has credits left.";
  }
  button("idle");
  status("Call ended", error);
  if (!current.id) return;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      await api(`/api/calls/${current.id}/end`, { reason });
      return await refresh(current.id);
    } catch {
      await wait(1000);
    }
  }
  if (call === current) status("Call ended", "The end of this call could not be saved. It will show as dropped.");
}

async function start() {
  button("busy");
  status("Connecting");
  $("transcript").replaceChildren();
  const chosen = $("borrower").value;
  let registered;
  const current = { ended: false, registered: new Promise((resolve, reject) => { registered = { resolve, reject }; }) };
  current.registered.catch(() => {});
  call = current;
  try {
    const config = await api("/api/config");
    const { agents } = config;
    const borrower = config.borrowers.find((item) => item.borrower_id === chosen);
    if (!borrower || !agents[borrower.status]) throw new Error("This agent has not been set up.");
    const mic = await navigator.mediaDevices.getUserMedia({ audio: true }).catch(() => {
      throw new Error("Allow the microphone for this page, then try again.");
    });
    mic.getTracks().forEach((track) => track.stop());
    current.conversation = await Conversation.startSession({
      agentId: agents[borrower.status],
      dynamicVariables: borrower.variables,
      overrides: borrower.language === "English" ? { agent: { language: "en" } } : undefined,
      clientTools: Object.fromEntries(TOOLS.map((name) => [name, runTool(current, name)])),
      onMessage: ({ message, source }) => addLine(source === "ai" ? "Saavi" : "Customer", message),
      onModeChange: ({ mode }) => { if (!current.ended) status(mode === "speaking" ? "Saavi is speaking" : "Listening"); },
      onError: (message) => { console.error("Call error", message); },
      onDisconnect: ({ reason } = {}) => finish(current,
        { agent: "agent", user: "customer" }[reason] ?? "error",
        reason === "error" ? "The call was disconnected. Please try again." : ""),
    });
    current.id = current.conversation.getId();
    await api("/api/calls", { conversation_id: current.id, borrower_id: chosen });
    registered.resolve();
    if (current.ended) { // ended while it was being registered
      current.ended = false;
      return await finish(current, "error", "The call was disconnected. Please try again.");
    }
    button("live");
    watch(current.id);
  } catch (error) {
    registered.reject(error);
    current.ended = true;
    await current.conversation?.endSession().catch(() => {});
    button("idle");
    status("Call not started", error.message);
  }
}

$("toggle").addEventListener("click", () => {
  if (call?.conversation && !call.ended) {
    button("busy");
    call.conversation.endSession();
  } else start();
});

addEventListener("pagehide", () => {
  if (!call?.id || call.ended) return;
  const body = new Blob([JSON.stringify({ reason: "tab_closed" })], { type: "application/json" });
  navigator.sendBeacon(`/api/calls/${call.id}/end`, body);
});

$("borrower").addEventListener("change", showCard);
button("busy");
api("/api/config").then((config) => {
  borrowers = config.borrowers;
  $("borrower").replaceChildren(...borrowers.map((b) => new Option(`${b.name} (${b.status})`, b.borrower_id)));
  showCard();
  button("idle");
}).catch((error) => status("Not ready", `${error.message} Reload the page.`));
