"""What each tool does, as plain functions over a `Call`. No LiveKit here, so it's unit-testable.

The agent classes wrap these as function tools. Every function returns a short string for the
LLM: what happened and what to say or do next. Results never contain the expected answer to
the identity question, and loan facts appear only in results of tools that exist after
verification.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from .call import Call
from .config import IST, get_settings
from .guardrails.policy import MAX_ABUSE_WARNINGS, MAX_OFF_TOPIC_REDIRECTS
from .mocks.services import validate_callback_time, validate_promise_date
from .models import EscalationReason, Language, PaymentRecord, VerificationMethod
from .speech import (
    is_ambiguous_date_phrase,
    parse_digits,
    parse_dob,
    rupees,
    speak_date,
    speak_datetime,
)
from .state import GuardrailEvent, Intent, LinkResult, PaidClaim, Stage

Who = Literal["borrower", "third_party", "wrong_number"]
Issue = Literal["off_topic", "abusive"]
Channel = Literal["sms", "whatsapp"]
EndReason = Literal[
    "completed",
    "stop_requested",
    "wrong_number",
    "third_party",
    "verification_failed",
    "callback_scheduled",
    "no_response",
    "abusive",
]
LlmEscalationReason = Literal[
    "dispute", "hardship", "requested", "fee_waiver_request", "possible_fraud"
]

SPECIALIST_SLA = "within two working days"

_MODE_SPOKEN = {
    "upi": "UPI",
    "netbanking": "net banking",
    "neft": "NEFT",
    "card": "card",
    "auto_debit": "auto-debit",
}


def amount_due(call: Call) -> int:
    b = call.state.borrower
    return b.overdue_amount if b.days_overdue > 0 else b.emi_amount


def _lang(call: Call) -> str:
    return call.state.language.value


# --- identity ---------------------------------------------------------------------------


def confirm_identity(call: Call, who: Who, relationship: str | None = None) -> str:
    st = call.state
    first = st.borrower.spoken_first_name(st.language)
    st.answered_by = who
    call.log("identity", who=who, relationship=relationship)
    if who == "borrower":
        st.stage = Stage.VERIFY
        return f"Speaking with {first}. Now ask for the verification answer."
    if who == "third_party":
        st.third_party_relationship = relationship
        return (
            f"Someone else answered. Share nothing about any loan or payment. Say it's a "
            f"personal matter for {first}, ask when {first} is best reached, call "
            f"schedule_callback, thank them and end the call."
        )
    return "Wrong number. Apologise for the disturbance, say goodbye and end the call."


@dataclass
class VerifyResult:
    verified: bool
    message: str


def _dob_candidates(call: Call, raw: str, normalized: str) -> list[date]:
    year = call.state.today.year
    found = [parse_dob(raw, year), parse_dob(normalized, year)]
    return [d for d in found if d is not None]


def _last4_candidates(raw: str, normalized: str) -> list[str]:
    found = [parse_digits(raw), re.sub(r"\D", "", normalized)]
    return [d[-4:] for d in found if len(d) >= 4]


def verify_identity(call: Call, answer_raw: str, answer_normalized: str) -> VerifyResult:
    """Check the borrower's answer against the record, in code.

    Both the borrower's exact words and the LLM's reading of them are parsed; either may match.
    The LLM can't steer this toward the right answer, because it never sees the record.
    """
    st = call.state
    b = st.borrower
    if st.verified:
        return VerifyResult(True, "Already verified.")
    if st.attempts_left == 0:
        return VerifyResult(False, "No attempts left. Close the call politely.")
    if st.answered_by == "unknown":
        st.answered_by = "borrower"
    st.stage = Stage.VERIFY

    if b.verification_method == VerificationMethod.DOB:
        candidates: list = _dob_candidates(call, answer_raw, answer_normalized)
        expected: object = b.dob
        ask_full = "the full date of birth: day, month and year"
    else:
        candidates = _last4_candidates(answer_raw, answer_normalized)
        expected = b.phone_last4
        ask_full = "all four of the last digits of their registered mobile number"

    if not candidates and st.verification_unclear < 1:
        st.verification_unclear += 1
        call.log("verification", result="unclear", heard=answer_raw)
        return VerifyResult(
            False,
            f"Couldn't make out a complete answer. This didn't count as an attempt. Ask again "
            f"for {ask_full}, a little differently. Don't hint at the answer.",
        )

    st.verification_attempts += 1
    if expected in candidates:
        st.verified = True
        st.stage = Stage.REMINDER
        call.log("verification", result="match", attempt=st.verification_attempts)
        return VerifyResult(True, "Verified.")

    call.log(
        "verification",
        result="mismatch",
        attempt=st.verification_attempts,
        heard=answer_raw,
        read_as=[str(c) for c in candidates],
    )
    if st.attempts_left > 0:
        return VerifyResult(
            False,
            f"That didn't match. {st.attempts_left} attempt left. Say it didn't match and ask "
            f"once more, a little differently. Never hint at or read out the expected answer.",
        )
    st.stage = Stage.CLOSING
    return VerifyResult(
        False,
        "Didn't match again; no attempts left. Apologise, say you can't continue without "
        "verifying, mention they can reach Lumen Finance through the number in their app or "
        "statement, say goodbye and call end_call with reason verification_failed.",
    )


# --- account (only reachable after verification) ----------------------------------------


def _require_verified(call: Call) -> str | None:
    if not call.state.verified:
        call.log("guardrail", kind="tool_before_verification")
        return "Not available: the borrower isn't verified. Verify identity first."
    return None


def _speak_payment(call: Call, p: PaymentRecord) -> str:
    lang = _lang(call)
    mode = _MODE_SPOKEN.get(p.mode.value, p.mode.value)
    return (
        f"{rupees(p.amount, lang)} paid on {speak_date(p.paid_on, call.state.today, lang)} "
        f"by {mode}"
    )


async def check_payment_status(call: Call) -> str:
    if (blocked := _require_verified(call)) is not None:
        return blocked
    st = call.state
    st.intent = Intent.ALREADY_PAID
    try:
        payment = await call.backend.check_payment_status(st.borrower)
    except Exception as e:  # a lookup failure must not look like "not paid"
        call.log("tool_error", tool="check_payment_status", error=str(e))
        return (
            "The lookup isn't working right now. Say you can't see it at the moment and that "
            "payments can take a day or two to show. Ask when and how they paid, then call "
            "record_already_paid."
        )
    if payment:
        st.paid_claim = PaidClaim(
            said="", mode=payment.mode.value, ledger_confirmed=True, ledger_payment=payment
        )
        call.log("ledger", found=True, paid_on=payment.paid_on, amount=payment.amount)
        return (
            f"Found it: {_speak_payment(call, payment)}. Confirm it and thank them. "
            f"Nothing more is needed for this EMI."
        )
    st.paid_claim = st.paid_claim or PaidClaim(said="", mode=None, ledger_confirmed=False)
    call.log("ledger", found=False)
    return (
        "No payment shows yet. Say payments can take a day or two to show, ask when and how "
        "they paid, and call record_already_paid. Don't argue or ask them to pay again."
    )


def record_already_paid(call: Call, said: str, mode: str | None = None) -> str:
    if (blocked := _require_verified(call)) is not None:
        return blocked
    st = call.state
    st.intent = Intent.ALREADY_PAID
    confirmed = bool(st.paid_claim and st.paid_claim.ledger_confirmed)
    ledger = st.paid_claim.ledger_payment if st.paid_claim else None
    st.paid_claim = PaidClaim(
        said=said, mode=mode, ledger_confirmed=confirmed, ledger_payment=ledger
    )
    call.log("paid_claim", said=said, mode=mode, ledger_confirmed=confirmed)
    return (
        "Noted. Thank them, and say that if it doesn't show in a day or two, the team will get "
        "in touch. Then close the call."
    )


def record_promise_to_pay(call: Call, date_text: str, date_iso: str, confirmed: bool) -> str:
    """Two steps: first call reads the date back; the second, with confirmed=True, stores it."""
    if (blocked := _require_verified(call)) is not None:
        return blocked
    st = call.state
    lang = _lang(call)
    try:
        promised = date.fromisoformat(date_iso.strip()[:10])
    except ValueError:
        return "Couldn't read that as a date. Ask which date they're planning to pay."

    check = validate_promise_date(promised, st.today, get_settings().max_ptp_days)
    if check == "past":
        return (
            f"{speak_date(promised, st.today, 'en')} has already passed. Check which date they "
            f"meant and ask again."
        )
    spoken = speak_date(promised, st.today, lang)
    if not confirmed or st.pending_promise_date != promised:
        st.pending_promise_date = promised
        call.log(
            "promise_readback",
            said=date_text,
            date=promised,
            ambiguous_phrase=is_ambiguous_date_phrase(date_text),
        )
        return (
            f'Not recorded yet. Read the date back and check it: "{spoken}". If they agree, '
            f"call record_promise_to_pay again with the same date and confirmed=true."
        )

    st.pending_promise_date = None
    st.promise_to_pay_date = promised
    st.promise_said = date_text
    if st.intent not in (Intent.HARDSHIP, Intent.DISPUTE):
        st.intent = Intent.PROMISE_TO_PAY
    call.log("promise_recorded", date=promised, said=date_text, window=check)
    if check == "beyond_window":
        st.add_escalation(
            EscalationReason.LONG_PTP, f"Promised {promised.isoformat()} ({date_text})", call.now()
        )
        call.backend.escalate(st.borrower, EscalationReason.LONG_PTP, date_text)
        return (
            f"Recorded for {spoken}. It's more than a month away: say you've noted it and the "
            f"team may follow up. Don't push for an earlier date. Offer the payment link."
        )
    return f"Recorded for {spoken}. Offer to send the payment link so it's ready on the day."


async def send_payment_link(call: Call, channel: Channel) -> str:
    if (blocked := _require_verified(call)) is not None:
        return blocked
    st = call.state
    if st.payment_link and st.payment_link.sent and st.payment_link.channel == channel:
        return f"Already sent by {channel}. Don't send it again."
    attempts, error = 0, ""
    for _ in range(2):  # one silent retry
        attempts += 1
        try:
            url = await call.backend.send_payment_link(st.borrower, channel, amount_due(call))
        except Exception as e:
            error = str(e)
            call.log("tool_error", tool="send_payment_link", attempt=attempts, error=error)
            continue
        st.payment_link = LinkResult(channel=channel, sent=True, attempts=attempts, url=url)
        if st.intent is None:
            st.intent = Intent.WILL_PAY
        call.log("payment_link", sent=True, channel=channel, attempts=attempts)
        where = "WhatsApp" if channel == "whatsapp" else "SMS"
        return (
            f"Sent by {where} to their registered number. Tell them it's on its way and should "
            f"arrive in a moment."
        )
    st.payment_link = LinkResult(channel=channel, sent=False, attempts=attempts, error=error)
    if st.intent is None:
        # They agreed to a link, so they mean to pay; our service failing doesn't change that.
        st.intent = Intent.WILL_PAY
    call.log("payment_link", sent=False, channel=channel, attempts=attempts)
    return (
        "The link couldn't be sent right now. Apologise briefly, and offer paying in the Lumen "
        "app instead, or say the team will send the link by SMS later today. Don't say it was "
        "sent."
    )


# --- shared ------------------------------------------------------------------------------


def _parse_when(when_iso: str) -> datetime | None:
    try:
        at = datetime.fromisoformat(when_iso.strip())
    except ValueError:
        return None
    return at.replace(tzinfo=IST) if at.tzinfo is None else at.astimezone(IST)


def _nearest_slot(at: datetime) -> datetime:
    s = get_settings()
    if at.hour < s.calling_hours_start:
        return at.replace(hour=s.calling_hours_start, minute=0, second=0, microsecond=0)
    nxt = at + timedelta(days=1)
    return nxt.replace(hour=s.calling_hours_start, minute=0, second=0, microsecond=0)


def schedule_callback(call: Call, when_text: str, when_iso: str) -> str:
    st = call.state
    lang = _lang(call)
    at = _parse_when(when_iso)
    current = call.now()
    if at is None:
        return "Couldn't read that as a time. Ask what day and time suits them."
    if at <= current:
        return "That time has already passed. Ask for a time later today or another day."
    if validate_callback_time(at, current) is None:
        slot = _nearest_slot(at)
        return (
            f"That's outside calling hours, nine in the morning to seven in the evening. "
            f"Suggest {speak_datetime(slot, st.today, lang)} instead, and if they agree, call "
            f"schedule_callback with that time."
        )
    st.callback_at = at
    if st.intent is None:
        st.intent = Intent.CALLBACK
    call.backend.schedule_callback(st.borrower, at, note=when_text)
    call.log("callback", at=at, said=when_text)
    return (
        f"Callback booked for {speak_datetime(at, st.today, lang)}. Confirm the time, thank "
        f"them and end the call."
    )


_ESCALATION_REPLY = {
    EscalationReason.DISPUTE: (
        "Flagged for a specialist. Apologise for the confusion, don't argue or repeat the "
        f"amount, and say a specialist will review it and contact them {SPECIALIST_SLA}."
    ),
    EscalationReason.POSSIBLE_FRAUD: (
        "Flagged for a specialist. Don't argue or repeat any details. Say a specialist will "
        f"look into it and contact them {SPECIALIST_SLA}."
    ),
    EscalationReason.HARDSHIP: (
        f"A specialist will call them {SPECIALIST_SLA}. Tell them so, kindly. Don't push for a "
        "date; if they still want to commit to one or get a link, help."
    ),
    EscalationReason.FEE_WAIVER_REQUEST: (
        "Say you can't approve that on this call, and that a specialist will call them "
        f"{SPECIALIST_SLA} to talk it through. Don't hint at the result."
    ),
    EscalationReason.REQUESTED: f"Say a specialist will call them back {SPECIALIST_SLA}.",
}

_ESCALATION_INTENT = {
    EscalationReason.DISPUTE: Intent.DISPUTE,
    EscalationReason.POSSIBLE_FRAUD: Intent.DISPUTE,
    EscalationReason.HARDSHIP: Intent.HARDSHIP,
}


def escalate_to_human(call: Call, reason: LlmEscalationReason, note: str) -> str:
    st = call.state
    r = EscalationReason(reason)
    if r not in _ESCALATION_REPLY:  # long_ptp is raised by a far-out promise, never by the model
        return f"{reason} isn't a reason you can flag. Carry on with the call."
    if r != EscalationReason.REQUESTED and (blocked := _require_verified(call)) is not None:
        return blocked
    if not st.add_escalation(r, note, call.now()):
        return "Already flagged. Don't repeat it; carry on."
    if r in _ESCALATION_INTENT:
        st.intent = _ESCALATION_INTENT[r]
    call.backend.escalate(st.borrower, r, note)
    call.log("escalation", reason=r, note=note)
    return _ESCALATION_REPLY[r]


def switch_language(call: Call, lang: Literal["en", "hi"]) -> str:
    st = call.state
    new = Language(lang)
    if st.language == new:
        return f"Already speaking {'Hindi' if new == Language.HI else 'English'}."
    st.set_language(new)
    call.log("language", lang=new)
    if new == Language.HI:
        return (
            "Switched to Hindi. Reply in Hindi from now on: Devanagari for Hindi words, and "
            "English terms like EMI, payment and link in Latin script."
        )
    return "Switched to English. Reply in English from now on."


def request_stop(call: Call) -> None:
    """The borrower asked not to be called again: flag it and put them on the do-not-call list.

    Idempotent, because both the model (end_call) and the code-side phrase check can get here.
    """
    st = call.state
    if st.stop_requested:
        return
    st.stop_requested = True
    call.backend.mark_do_not_call(st.borrower)
    call.log("do_not_call", borrower_id=st.borrower.borrower_id)


def flag_conversation(call: Call, issue: Issue) -> str:
    """Count off-topic and abusive turns in code, and tell the model what to do at each count.

    The limits are not the model's to judge: the counter decides when the warning is over.
    """
    st = call.state
    if issue == "abusive":
        st.abuse_count += 1
        n = st.abuse_count
        _policy_event(call, "abuse", f"count {n}")
        if n <= MAX_ABUSE_WARNINGS:
            return (
                "Say once, calmly and briefly, that you'd like to help but need to keep the "
                "call respectful. Don't repeat the reminder yet."
            )
        return "Say a short goodbye and call end_call with reason abusive. Don't argue."
    st.off_topic_count += 1
    n = st.off_topic_count
    _policy_event(call, "off_topic", f"count {n}")
    if n <= MAX_OFF_TOPIC_REDIRECTS:
        return "Decline briefly and kindly, then steer back to the purpose of this call."
    return (
        "Say you can't help with that on this call and offer to call back another time. If they "
        "agree, ask when suits them and call schedule_callback, then say goodbye and end the call."
    )


def guardrail_event(call: Call, kind: str, text: str | None = None, detail: str = "") -> None:
    """Record a guardrail event in the call state (so it lands in the outcome row) and the log."""
    call.state.guardrail_events.append(
        GuardrailEvent(kind=kind, detail=detail, text=text or "", at=call.now())
    )
    call.log("guardrail", rule=kind, detail=detail, text=text)


def _policy_event(call: Call, kind: str, detail: str) -> None:
    guardrail_event(call, kind, detail=detail)


def end_call(call: Call, reason: EndReason) -> None:
    st = call.state
    if reason == "stop_requested":
        request_stop(call)
    st.end_reason = reason
    st.stage = Stage.CLOSING
    call.log("end_call", reason=reason)
