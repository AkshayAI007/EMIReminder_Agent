from datetime import date, datetime, timedelta

import pytest

from lumen_agent.config import IST
from lumen_agent.data_store import get_borrower
from lumen_agent.models import EscalationReason, Language, Outcome
from lumen_agent.state import (
    CallState,
    Intent,
    LinkResult,
    PaidClaim,
    build_notes,
    build_outcome_record,
    derive_outcome,
)

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)  # Wednesday


def make_state(borrower_id: str = "B001", **changes) -> CallState:
    s = CallState(call_id="c_test", borrower=get_borrower(borrower_id, NOW), started_at=NOW)
    s.user_turns = 3
    for k, v in changes.items():
        setattr(s, k, v)
    return s


V = {"answered_by": "borrower", "verified": True, "verification_attempts": 1}


# B001 is due Saturday 2026-12-12. B003 is 12 days overdue.
CASES = [
    (
        "wrong number wins over everything",
        {"answered_by": "wrong_number", "stop_requested": True},
        Outcome.WRONG_NUMBER,
    ),
    (
        "third party",
        {"answered_by": "third_party", "callback_at": NOW + timedelta(hours=7)},
        Outcome.THIRD_PARTY_ANSWERED,
    ),
    (
        "two failed attempts",
        {"answered_by": "borrower", "verification_attempts": 2},
        Outcome.VERIFICATION_FAILED,
    ),
    (
        "one failed attempt then hang-up",
        {"answered_by": "borrower", "verification_attempts": 1},
        Outcome.INCOMPLETE,
    ),
    (
        "stop beats intent",
        {**V, "stop_requested": True, "intent": Intent.WILL_PAY},
        Outcome.STOP_REQUESTED,
    ),
    (
        "stop before verification",
        {"answered_by": "borrower", "stop_requested": True},
        Outcome.STOP_REQUESTED,
    ),
    ("dispute", {**V, "intent": Intent.DISPUTE}, Outcome.DISPUTE),
    (
        "hardship keeps priority over a promise date",
        {**V, "intent": Intent.HARDSHIP, "promise_to_pay_date": date(2026, 12, 20)},
        Outcome.HARDSHIP,
    ),
    ("already paid", {**V, "intent": Intent.ALREADY_PAID}, Outcome.ALREADY_PAID),
    (
        "promise on the due date is will_pay",
        {**V, "intent": Intent.PROMISE_TO_PAY, "promise_to_pay_date": date(2026, 12, 12)},
        Outcome.WILL_PAY,
    ),
    (
        "promise after the due date",
        {**V, "intent": Intent.PROMISE_TO_PAY, "promise_to_pay_date": date(2026, 12, 18)},
        Outcome.PROMISE_TO_PAY,
    ),
    ("will pay, no date", {**V, "intent": Intent.WILL_PAY}, Outcome.WILL_PAY),
    (
        "callback after verification",
        {**V, "intent": Intent.CALLBACK, "callback_at": NOW + timedelta(days=1)},
        Outcome.CALLBACK_REQUESTED,
    ),
    (
        "busy at greeting, callback booked",
        {"answered_by": "borrower", "callback_at": NOW + timedelta(hours=8)},
        Outcome.CALLBACK_REQUESTED,
    ),
    ("nobody spoke", {"user_turns": 0}, Outcome.NO_RESPONSE),
    ("two silence nudges", {"answered_by": "borrower", "silence_nudges": 2}, Outcome.NO_RESPONSE),
    ("verified, then dropped", {**V}, Outcome.INCOMPLETE),
]


@pytest.mark.parametrize(("name", "changes", "expected"), CASES, ids=[c[0] for c in CASES])
def test_derive_outcome(name, changes, expected):
    assert derive_outcome(make_state(**changes)) == expected


def test_overdue_promise_for_today_is_will_pay():
    s = make_state("B003", **V, intent=Intent.PROMISE_TO_PAY, promise_to_pay_date=date(2026, 12, 9))
    assert derive_outcome(s) == Outcome.WILL_PAY
    s.promise_to_pay_date = date(2026, 12, 10)
    assert derive_outcome(s) == Outcome.PROMISE_TO_PAY


def test_escalation_priority_and_dedup():
    s = make_state(**V)
    assert s.add_escalation(EscalationReason.LONG_PTP, "45 days out", NOW)
    assert s.add_escalation(EscalationReason.HARDSHIP, "lost job", NOW)
    assert not s.add_escalation(EscalationReason.HARDSHIP, "again", NOW)
    assert s.escalation_reason == EscalationReason.HARDSHIP
    assert len(s.escalations) == 2


def test_outcome_record_fields():
    s = make_state(
        **V,
        intent=Intent.PROMISE_TO_PAY,
        promise_to_pay_date=date(2026, 12, 18),
        payment_link=LinkResult(channel="whatsapp", sent=True, attempts=1, url="https://x"),
        disclosed=True,
    )
    s.set_language(Language.HI)
    rec = build_outcome_record(s, NOW + timedelta(minutes=2))
    assert rec.outcome == Outcome.PROMISE_TO_PAY
    assert rec.payment_link_sent and rec.payment_link_channel == "whatsapp"
    assert rec.languages_used == [Language.EN, Language.HI]
    assert rec.language_final == Language.HI
    assert rec.metrics.duration_s == 120.0
    assert rec.escalate_to_human is False
    assert "Friday, the eighteenth of December" in rec.notes
    assert "Payment link sent by WhatsApp" in rec.notes


def test_notes_already_paid_and_failed_link():
    s = make_state(
        **V,
        intent=Intent.ALREADY_PAID,
        paid_claim=PaidClaim(said="paid yesterday on UPI", mode="upi", ledger_confirmed=False),
        payment_link=LinkResult(channel="sms", sent=False, attempts=2, error="down"),
    )
    notes = build_notes(s, derive_outcome(s))
    assert notes.startswith("Said they have already paid; not yet in the ledger.")
    assert "Payment link could not be sent" in notes


def test_notes_never_mention_loan_facts_when_unverified():
    s = make_state("B003", answered_by="third_party", third_party_relationship="son")
    notes = build_notes(s, derive_outcome(s))
    assert notes == "Someone else answered (son)."
