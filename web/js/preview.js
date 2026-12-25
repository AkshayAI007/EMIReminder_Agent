// A scripted, silent example. It never touches the voice service, the server or Redis.
import * as session from "./session.js";
import * as wave from "./wave.js";
import { dayLabel, money, wait } from "./util.js";

export async function runPreview(b, stillRunning) {
  const hi = b.language === "Hindi";
  const first = b.name.split(" ")[0];
  const tomorrow = new Date(Date.now() + 86400000).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const state = { stage: "started" };
  const record = {
    mode: "guided_preview", borrower_id: b.borrower_id, verified: false, outcome: null, promise_to_pay_date: null,
    payment_link_sent: false, escalate_to_human: false, notes: "Scripted illustration; no real call or payment.",
  };
  const events = [];
  const snapshot = { preview: true, call: state, events, record };
  const event = (type, detail = {}, status = "ok") => {
    events.push({ type, detail, status, at: new Date().toISOString() });
    session.render(snapshot);
  };
  const speak = (who, message) => {
    session.addLine(who, message);
    wave.burst(who === "Saavi");
  };
  const saavi = (hindi, english) => speak("Saavi", hi ? hindi : english);
  const caller = (hindi, english) => speak("Customer", hi ? hindi : english);

  event("started");
  const steps = [
    () => saavi(`नमस्ते, क्या मेरी बात ${b.variables.customer_name} जी से हो रही है?`, `Hello, am I speaking with ${first}?`),
    () => caller("जी हाँ, बोल रहा हूँ।", "Yes, speaking."),
    () => saavi("पहचान के लिए, आपके registered mobile के आख़िरी चार अंक बता दीजिए।", "To check it is you, could you tell me the last four digits of your registered mobile?"),
    () => caller(b.demo_answers.mobile_last4, b.demo_answers.mobile_last4),
    () => {
      Object.assign(state, { stage: "identity_confirmed", identity: "confirmed", verified_by: "mobile number" });
      record.verified = true;
      event("confirm_identity", { identity: "confirmed", verified_by: "mobile number" });
    },
    () => saavi(
      `धन्यवाद। आपकी ${money(b.amount)} की EMI ${dayLabel(b.due_date)} को ${b.days_overdue ? "देय थी" : "देय है"}। क्या मैं payment link भेज दूँ?`,
      `Thank you. Your Lumen Finance EMI of ${money(b.amount)} ${b.days_overdue ? "was" : "is"} due on ${dayLabel(b.due_date)}. Shall I send a payment link?`),
    () => caller("हाँ, भेज दीजिए। मैं कल payment कर दूँगा।", "Yes please. I will pay tomorrow."),
    () => {
      state.sms_text = `Lumen Finance: a sample payment message for your EMI of ${money(b.amount)}. No money is taken.`;
      state.link_status = "sent";
      record.payment_link_sent = true;
      event("send_payment_link", {}, "sent");
    },
    () => saavi("Link भेज दिया है। क्या आपको message मिला?", "I have sent the link. Did the message reach you?"),
    () => caller("जी, मिल गया। धन्यवाद।", "Yes, got it. Thank you."),
    () => {
      Object.assign(state, { stage: "outcome_saved", outcome: "promise_to_pay", payment_date: tomorrow });
      Object.assign(record, { outcome: "promise_to_pay", promise_to_pay_date: tomorrow });
      event("save_outcome", { outcome: "promise_to_pay", payment_date: tomorrow });
    },
    () => saavi("धन्यवाद, आपका दिन शुभ हो।", "Thank you for your time. Have a good day."),
  ];
  for (const step of steps) {
    await wait(1100);
    if (!stillRunning()) return false;
    step();
  }
  await wait(800);
  if (!stillRunning()) return false;
  state.stage = "ended";
  event("ended");
  return true;
}
