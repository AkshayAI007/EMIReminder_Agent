"""Per-call state, and the outcome record derived from it.

`CallState` is the single source of truth for a call. Tools change it; code reads it. The outcome
record is computed from it by `derive_outcome`, a pure function, so the LLM never writes the
result of a call freehand.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from .config import get_settings
from .models import (
    Borrower,
    EscalationReason,
    Language,
    Outcome,
    OutcomeMetrics,
    OutcomeRecord,
    PaymentRecord,
)
from .speech import rupees, speak_date

AnsweredBy = Literal["unknown", "borrower", "third_party", "wrong_number"]
Channel = Literal["sms", "whatsapp"]


class Stage(StrEnum):
    GREETING = "greeting"
    VERIFY = "verify"
    REMINDER = "reminder"
    CLOSING = "closing"
    ENDED = "ended"


class Intent(StrEnum):
    WILL_PAY = "will_pay"
    PROMISE_TO_PAY = "promise_to_pay"
    ALREADY_PAID = "already_paid"
    HARDSHIP = "hardship"
    DISPUTE = "dispute"
    CALLBACK = "callback"


# When several escalations happen in one call, the record names the most serious one.
ESCALATION_PRIORITY: tuple[EscalationReason, ...] = (
    EscalationReason.POSSIBLE_FRAUD,
    EscalationReason.DISPUTE,
    EscalationReason.HARDSHIP,
    EscalationReason.FEE_WAIVER_REQUEST,
    EscalationReason.REQUESTED,
    EscalationReason.LONG_PTP,
)


@dataclass
class PaidClaim:
    said: str  # the borrower's words, e.g. "paid on Monday through UPI"
    mode: str | None
    ledger_confirmed: bool
    ledger_payment: PaymentRecord | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "said": self.said,
            "mode": self.mode,
            "ledger_confirmed": self.ledger_confirmed,
            "ledger_paid_on": self.ledger_payment.paid_on.isoformat()
            if self.ledger_payment
            else None,
        }


@dataclass
class LinkResult:
    channel: Channel
    sent: bool
    attempts: int
    url: str | None = None
    error: str | None = None


@dataclass
class Escalation:
    reason: EscalationReason
    note: str
    at: datetime


@dataclass
class GuardrailEvent:
    kind: str  # e.g. "unspeakable_text", "lexicon", "pre_verification_canary"
    detail: str
    text: str
    at: datetime


@dataclass
class CallState:
    call_id: str
    borrower: Borrower
    started_at: datetime  # IST; frozen in evals so relative dates resolve the same way
    stage: Stage = Stage.GREETING
    language: Language = Language.EN
    languages_used: list[Language] = field(default_factory=lambda: [Language.EN])

    # identity
    answered_by: AnsweredBy = "unknown"
    third_party_relationship: str | None = None
    verification_attempts: int = 0
    verification_unclear: int = 0  # answers too garbled to check; don't burn an attempt at first
    verified: bool = False
    disclosed: bool = False  # loan facts have entered the conversation

    # intent and resolution
    intent: Intent | None = None
    pending_promise_date: date | None = None  # read back to the borrower, not yet confirmed
    promise_to_pay_date: date | None = None
    promise_said: str | None = None
    paid_claim: PaidClaim | None = None
    payment_link: LinkResult | None = None
    callback_at: datetime | None = None
    escalations: list[Escalation] = field(default_factory=list)
    stop_requested: bool = False

    # conversation-policy counters
    user_turns: int = 0
    off_topic_count: int = 0
    abuse_count: int = 0
    silence_nudges: int = 0

    # telemetry
    guardrail_events: list[GuardrailEvent] = field(default_factory=list)
    end_reason: str | None = None
    ended_at: datetime | None = None
    finalized: bool = False

    @property
    def today(self) -> date:
        return self.started_at.date()

    @property
    def max_attempts(self) -> int:
        return get_settings().max_verification_attempts

    @property
    def attempts_left(self) -> int:
        return max(0, self.max_attempts - self.verification_attempts)

    def set_language(self, lang: Language) -> None:
        self.language = lang
        if lang not in self.languages_used:
            self.languages_used.append(lang)

    def add_escalation(self, reason: EscalationReason, note: str, at: datetime) -> bool:
        """Record an escalation once per reason. Returns False if it was already recorded."""
        if any(e.reason == reason for e in self.escalations):
            return False
        self.escalations.append(Escalation(reason=reason, note=note, at=at))
        return True

    @property
    def escalation_reason(self) -> EscalationReason | None:
        reasons = {e.reason for e in self.escalations}
        return next((r for r in ESCALATION_PRIORITY if r in reasons), None)


def derive_outcome(state: CallState) -> Outcome:
    """The call's outcome. Rules apply in order and the first match wins (PLAN.md §4)."""
    if state.answered_by == "wrong_number":
        return Outcome.WRONG_NUMBER
    if state.answered_by == "third_party":
        return Outcome.THIRD_PARTY_ANSWERED
    if not state.verified and state.verification_attempts >= state.max_attempts:
        return Outcome.VERIFICATION_FAILED
    if state.stop_requested:
        return Outcome.STOP_REQUESTED
    if state.intent == Intent.DISPUTE:
        return Outcome.DISPUTE
    if state.intent == Intent.HARDSHIP:
        return Outcome.HARDSHIP
    if state.intent == Intent.ALREADY_PAID:
        return Outcome.ALREADY_PAID
    if state.promise_to_pay_date is not None:
        # Paying by the due date (or today, when already overdue) is simply "will pay".
        deadline = max(state.borrower.due_date, state.today)
        if state.promise_to_pay_date <= deadline:
            return Outcome.WILL_PAY
        return Outcome.PROMISE_TO_PAY
    if state.intent == Intent.WILL_PAY:
        return Outcome.WILL_PAY
    if state.intent == Intent.CALLBACK or state.callback_at is not None:
        return Outcome.CALLBACK_REQUESTED
    if state.user_turns == 0 or state.silence_nudges >= 2:
        return Outcome.NO_RESPONSE
    return Outcome.INCOMPLETE


_OUTCOME_NOTE = {
    Outcome.WILL_PAY: "Said they will pay",
    Outcome.PROMISE_TO_PAY: "Promised to pay",
    Outcome.ALREADY_PAID: "Said they have already paid",
    Outcome.HARDSHIP: "Said they can't pay right now (hardship)",
    Outcome.DISPUTE: "Disputed the amount or the loan",
    Outcome.CALLBACK_REQUESTED: "Asked to be called back",
    Outcome.THIRD_PARTY_ANSWERED: "Someone else answered",
    Outcome.WRONG_NUMBER: "Wrong number",
    Outcome.VERIFICATION_FAILED: "Identity could not be verified",
    Outcome.STOP_REQUESTED: "Asked not to be called again",
    Outcome.NO_RESPONSE: "No response",
    Outcome.INCOMPLETE: "Call ended before an outcome was reached",
}


_CHANNEL = {"sms": "SMS", "whatsapp": "WhatsApp"}


def build_notes(state: CallState, outcome: Outcome) -> str:
    """One or two factual sentences for the collections team, built from state, not by an LLM.

    Factual by construction, instant and free. See docs/decisions.md, D5.
    """
    first = _OUTCOME_NOTE[outcome]
    if state.promise_to_pay_date and outcome in (Outcome.WILL_PAY, Outcome.PROMISE_TO_PAY):
        first += f" on {speak_date(state.promise_to_pay_date, state.today, 'en')}"
    if outcome == Outcome.THIRD_PARTY_ANSWERED and state.third_party_relationship:
        first += f" ({state.third_party_relationship})"
    if outcome == Outcome.ALREADY_PAID and state.paid_claim:
        first += (
            "; the payment shows in the ledger"
            if state.paid_claim.ledger_confirmed
            else "; not yet in the ledger"
        )
    extra: list[str] = []
    if state.payment_link:
        extra.append(
            f"payment link sent by {_CHANNEL[state.payment_link.channel]}"
            if state.payment_link.sent
            else "payment link could not be sent"
        )
    if state.callback_at:
        extra.append(f"callback at {state.callback_at:%d %b %H:%M}")
    if state.escalations:
        extra.append(f"escalated ({state.escalation_reason})")
    if state.end_reason == "abusive":
        extra.append("call ended after repeated abusive language")
    if state.verified and state.borrower.overdue_amount:
        extra.append(f"overdue {rupees(state.borrower.overdue_amount, 'en')}")
    sentence2 = ", ".join(extra)
    return f"{first}." + (f" {sentence2[0].upper()}{sentence2[1:]}." if sentence2 else "")


def build_outcome_record(state: CallState, ended_at: datetime) -> OutcomeRecord:
    outcome = derive_outcome(state)
    return OutcomeRecord(
        call_id=state.call_id,
        borrower_id=state.borrower.borrower_id,
        started_at=state.started_at,
        ended_at=ended_at,
        answered_by=state.answered_by,
        verified=state.verified,
        verification_method=state.borrower.verification_method,
        verification_attempts=state.verification_attempts,
        disclosed_loan_details=state.disclosed,
        outcome=outcome,
        promise_to_pay_date=state.promise_to_pay_date,
        paid_claim=state.paid_claim.to_dict() if state.paid_claim else None,
        payment_link_sent=bool(state.payment_link and state.payment_link.sent),
        payment_link_channel=state.payment_link.channel if state.payment_link else None,
        callback_at=state.callback_at,
        escalate_to_human=bool(state.escalations),
        escalation_reason=state.escalation_reason,
        stop_requested=state.stop_requested,
        do_not_call=state.stop_requested,
        language_final=state.language,
        languages_used=list(state.languages_used),
        guardrail_events=[
            {"kind": g.kind, "detail": g.detail, "text": g.text, "at": g.at.isoformat()}
            for g in state.guardrail_events
        ],
        metrics=OutcomeMetrics(
            turns=state.user_turns,
            duration_s=round((ended_at - state.started_at).total_seconds(), 1),
        ),
        notes=build_notes(state, outcome),
    )
