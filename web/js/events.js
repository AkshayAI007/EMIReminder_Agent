import { dayLabel, sentence, words } from "./util.js";

const TOOL_NAMES = {
  confirm_identity: "Identity check", send_payment_link: "Payment link",
  save_outcome: "Outcome", request_callback: "Callback request",
};

/** One line of plain English for a server event, and whether it went well. */
export function describe({ type, status, detail = {} }) {
  const good = ["ok", "sent", "already_sent"].includes(status);
  if (type === "started") return { text: "Call started", good: true };
  if (type === "ended") return { text: `Call ended${detail.reason ? ` (${words(detail.reason)})` : ""}`, good: true };
  if (type === "demo_payment") return { text: "Demo payment received", good: true };
  if (type === "handled") return { text: "Follow-up marked as handled", good: true };
  if (type === "send_payment_link") {
    return { text: good ? "Payment link sent" : "Payment link failed to send", good };
  }
  if (type === "confirm_identity") {
    if (status === "not_matched") return { text: "Answer did not match", good: false };
    if (status === "not_verified") return { text: "Identity not verified. Loan details stay private", good: false };
    if (detail.identity === "confirmed") return { text: `Identity verified by ${detail.verified_by}`, good: true };
    if (detail.identity) return { text: `Identity: ${words(detail.identity)}`, good: false };
  }
  if (!good) return { text: `${TOOL_NAMES[type] ?? sentence(type)} ${words(status)} by the server`, good: false };
  if (type === "save_outcome" && detail.outcome) {
    const date = detail.payment_date ? `, ${dayLabel(detail.payment_date)}` : "";
    return { text: `Outcome saved: ${words(detail.outcome)}${date}`, good: true };
  }
  if (type === "request_callback") {
    return { text: detail.callback ? `Callback requested: ${detail.callback}` : "Callback requested", good: true };
  }
  return { text: TOOL_NAMES[type] ?? sentence(type), good: true };
}
