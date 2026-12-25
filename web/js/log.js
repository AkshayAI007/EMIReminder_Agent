// The call log, the call drawer and the follow-up queue, all from /api/log.
import { describe } from "./events.js";
import { $, api, calledAt, clock, dayLabel, download, el, initials, length, money, result, sentence, toast } from "./util.js";

let rows = [];
let filter = "all";
let loaded = false;
let onChange = () => {};
let drawerRecord = null;
const timelines = new Map();

const waiting = (row) => row.escalate_to_human && !row.handled_at;
const linkLabel = (row) => ({ sent: "Sent", paid: "Paid", failed: "Failed", sending: "Sending" })[row.link_status] ?? "—";
const promised = (row) => (row.promise_to_pay_date ? dayLabel(row.promise_to_pay_date, { day: "numeric", month: "short" }) : "—");

export async function loadLog() {
  let error = "";
  try {
    rows = (await api("/api/log")).calls;
    loaded = true;
  } catch (failure) {
    error = failure.message;
  }
  for (const node of document.querySelectorAll("[data-log-error]")) {
    node.textContent = error && `${error} ${loaded ? "Showing what was loaded earlier." : ""}`;
    node.hidden = !error;
  }
  draw();
  onChange(rows);
}

function draw() {
  drawStats();
  drawTable();
  drawFollowUps();
  const open = rows.filter(waiting).length;
  $("followup-count").textContent = String(open);
  $("followup-count").hidden = !open;
}

function drawStats() {
  if (!loaded) return;
  const newest = new Map();
  for (const row of rows) if (!newest.has(row.borrower_id)) newest.set(row.borrower_id, row);
  const promises = [...newest.values()].filter((row) => row.outcome === "promise_to_pay");
  const verified = rows.filter((row) => row.verified).length;
  $("stat-calls").textContent = String(rows.length);
  $("stat-verified").textContent = rows.length ? `${verified} of ${rows.length}` : "0";
  $("stat-promised").textContent = money(promises.reduce((sum, row) => sum + row.amount, 0));
  $("stat-promised-note").textContent = `${promises.length} borrower${promises.length === 1 ? "" : "s"}`;
  $("stat-person").textContent = String(rows.filter(waiting).length);
  const groups = [["good", "Resolved"], ["warn", "Needs a person"], ["muted", "Not reached"], ["live", "In progress"]]
    .map(([tone, label]) => ({ tone, label, count: rows.filter((row) => result(row).tone === tone).length }))
    .filter((group) => group.count);
  $("dist").replaceChildren(...groups.map((g) => el("i", { class: g.tone, style: `flex:${g.count}`, title: `${g.label}: ${g.count}` })));
  $("legend").replaceChildren(...groups.map((g) => el("li", { class: g.tone }, el("span", { text: g.label }), el("b", { text: String(g.count) }))));
}

function drawTable() {
  const query = $("search").value.trim().toLowerCase();
  const shown = rows.filter((row) =>
    (filter === "all" || result(row).tone === filter)
    && (!query || `${row.name} ${row.notes} ${result(row).label}`.toLowerCase().includes(query)));
  $("log-body").replaceChildren(...shown.map((row) => {
    const outcome = result(row);
    return el("tr", { onclick: () => openCall(row) },
      el("td", { class: "mono", "data-label": "Called", text: calledAt(row.started_at) }),
      el("td", { "data-label": "Borrower" }, el("div", { class: "person-cell" },
        el("span", { class: "avatar", text: initials(row.name), "aria-hidden": "true" }),
        el("div", {},
          el("button", { type: "button", class: "row-button", text: row.name }),
          el("small", { text: row.notes || sentence(row.loan_type) })))),
      el("td", { class: "right", "data-label": "Amount", text: money(row.amount) }),
      el("td", { "data-label": "Outcome" },
        el("span", { class: `tag ${outcome.tone}`, text: outcome.label }),
        row.handled_at && el("span", { class: "fine", text: " handled" })),
      el("td", { "data-label": "Promised", text: promised(row) }),
      el("td", { "data-label": "Link", text: linkLabel(row) }),
      el("td", { class: "mono right", "data-label": "Length", text: row.seconds === null ? "—" : length(row.seconds) }));
  }));
  $("log-empty").hidden = shown.length > 0;
  $("log-empty").textContent = !loaded
    ? "Calls could not be loaded."
    : rows.length ? "No calls match this filter." : "No calls yet. Start one from the Call screen and it will appear here.";
}

/** What happened on the call, fetched once per follow-up and filled in when it arrives. */
function story(row) {
  const list = el("ol", { class: "story" });
  const fill = (events) => list.replaceChildren(...events.filter((event) => !["started", "handled"].includes(event.type)).map((event) => {
    const { text, good } = describe(event);
    return el("li", { class: good ? "" : "bad" }, el("time", { class: "mono", text: clock(event.at) }), el("span", { text }));
  }));
  const id = row.conversation_id;
  if (timelines.has(id)) fill(timelines.get(id));
  else {
    api(`/api/calls/${encodeURIComponent(id)}`)
      .then((data) => { timelines.set(id, data.events); fill(data.events); })
      .catch(() => list.replaceChildren(el("li", {}, el("span", { text: "Timeline unavailable." }))));
  }
  return list;
}

function ticket(row) {
  const done = Boolean(row.handled_at);
  const why = row.outcome === "dispute" ? "Disputes the amount or loan"
    : row.outcome === "cannot_pay" ? "Cannot pay"
      : row.outcome === "do_not_call" ? "Asked us to stop calling"
        : "Asked for a callback";
  return el("article", { class: "card ticket" },
    el("div", { class: "ticket-who" },
      el("span", { class: "avatar large", text: initials(row.name), "aria-hidden": "true" }),
      el("h3", { text: row.name }),
      el("p", { class: "ticket-amount" }, el("b", { text: money(row.amount) })),
      el("p", { class: "fine", text: `${sentence(row.loan_type)} · ${calledAt(row.started_at)}` })),
    el("div", { class: "ticket-why" },
      el("span", { class: `tag ${done ? "muted" : "warn"}`, text: why }),
      el("p", { class: "quote", text: sentence(row.reason || row.callback || why) }),
      el("dl", { class: "pairs" },
        ...[["About", row.callback], ["Call back", row.callback_time], ["Identity", row.verified ? "Verified" : "Not verified"]]
          .filter(([, value]) => value)
          .flatMap(([label, value]) => [el("dt", { text: label }), el("dd", { text: value })]))),
    el("div", {}, el("h4", { text: "On the call" }), story(row)),
    el("div", { class: "ticket-actions" },
      done
        ? el("span", { class: "fine", text: `Handled ${calledAt(row.handled_at)}` })
        : el("button", { type: "button", class: "button primary", text: "Mark as handled", onclick: (event) => handle(row, event.target) }),
      el("button", { type: "button", class: "button", text: "View call", onclick: () => openCall(row) })));
}

function drawFollowUps() {
  const open = rows.filter(waiting);
  const done = rows.filter((row) => row.handled_at);
  $("followups-open").replaceChildren(...open.map(ticket));
  $("followups-empty").hidden = !loaded || open.length > 0;
  $("followups-done").replaceChildren(...done.map(ticket));
  $("handled-section").hidden = !done.length;
}

async function handle(row, button) {
  button.disabled = true;
  try {
    await api(`/api/calls/${encodeURIComponent(row.conversation_id)}/handled`, undefined, "POST");
    toast(`Follow-up for ${row.name} marked as handled.`);
    await loadLog();
  } catch (error) {
    button.disabled = false;
    toast(error.message);
  }
}

async function openCall(row) {
  const outcome = result(row);
  $("drawer-title").textContent = row.name;
  $("drawer-sub").textContent = `${calledAt(row.started_at)} · ${money(row.amount)} · ${sentence(row.loan_type)}`;
  $("drawer-body").replaceChildren(el("p", { class: "muted", text: "Loading call" }));
  $("drawer").showModal();
  try {
    const data = await api(`/api/calls/${encodeURIComponent(row.conversation_id)}`);
    drawerRecord = { conversation_id: row.conversation_id, ...data.record };
    $("drawer-body").replaceChildren(
      el("p", {}, el("span", { class: `tag ${outcome.tone}`, text: outcome.label })),
      el("p", { class: "drawer-notes", text: data.record.notes || "No notes on this call." }),
      el("h3", { text: "What the server recorded" }),
      el("ol", { class: "timeline" }, ...data.events.map((event) => {
        const { text, good } = describe(event);
        return el("li", { class: good ? "" : "bad" }, el("time", { class: "mono", text: clock(event.at) }), el("span", { text }));
      })),
      el("h3", { text: "Outcome record" }),
      el("pre", { text: JSON.stringify(data.record, null, 2) }),
      el("button", {
        type: "button", class: "button", text: "Download record",
        onclick: () => download(`saavi-${row.conversation_id}.json`, drawerRecord),
      }),
      el("p", { class: "fine", text: "Transcripts are not stored on the server." }));
  } catch (error) {
    $("drawer-body").replaceChildren(el("p", { class: "notice bad", text: error.message }));
  }
}

export function initLog(changed) {
  onChange = changed;
  for (const button of $("filters").children) {
    button.addEventListener("click", () => {
      filter = button.dataset.filter;
      for (const other of $("filters").children) other.setAttribute("aria-pressed", String(other === button));
      drawTable();
    });
  }
  $("search").addEventListener("input", drawTable);
  for (const button of document.querySelectorAll("[data-refresh]")) button.addEventListener("click", loadLog);
}
