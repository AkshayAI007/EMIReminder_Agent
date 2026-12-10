import json
from datetime import datetime

import pytest

from lumen_agent import actions
from lumen_agent.call import finalize_call, start_call
from lumen_agent.config import IST
from lumen_agent.models import EscalationReason, Language, Outcome
from lumen_agent.state import Intent

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)  # Wednesday; B001 due Sat 12 Dec


@pytest.fixture
def mk(tmp_path):
    def _make(borrower_id="B001", verified=False, **mock):
        mock.setdefault("latency_ms", (0, 0))
        call = start_call(borrower_id, at=NOW, mock=mock, runtime_dir=tmp_path)
        if verified:
            call.state.answered_by = "borrower"
            call.state.verified = True
            call.state.verification_attempts = 1
        return call

    return _make


# --- identity ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        ("fourteenth April ninety", ""),
        ("14 April 1990", "1990-04-14"),
        ("umm it's April fourteen, nineteen ninety", ""),
        ("I said it", "1990-04-14"),  # garbled words, but the LLM's reading matches
    ],
)
def test_verify_dob_matches(mk, raw, normalized):
    call = mk("B001")
    r = actions.verify_identity(call, raw, normalized)
    assert r.verified and call.state.verified and call.state.verification_attempts == 1


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [("three three zero six", ""), ("my number ends with 3306", ""), ("teen teen", "3306"),
     ("98765 43306", "")],
)  # fmt: skip
def test_verify_last4_matches(mk, raw, normalized):
    call = mk("B003")
    assert actions.verify_identity(call, raw, normalized).verified


def test_verify_two_mismatches_fail_and_never_leak(mk):
    call = mk("B001")
    r1 = actions.verify_identity(call, "fifteenth April ninety", "1990-04-15")
    assert not r1.verified and "1 attempt left" in r1.message
    r2 = actions.verify_identity(call, "14 May 1990", "1990-05-14")
    assert not r2.verified and "end_call" in r2.message
    assert call.state.verification_attempts == 2 and call.state.attempts_left == 0
    for msg in (r1.message, r2.message):
        assert "1990" not in msg and "fourteen" not in msg.lower() and "April" not in msg
    r3 = actions.verify_identity(call, "14 April 1990", "1990-04-14")
    assert not r3.verified  # no third chance
    call.state.answered_by = "borrower"
    assert finalize_call(call, "hangup").outcome == Outcome.VERIFICATION_FAILED


def test_unclear_answer_does_not_burn_an_attempt_the_first_time(mk):
    call = mk("B001")
    r = actions.verify_identity(call, "april something", "")
    assert not r.verified and call.state.verification_attempts == 0
    r = actions.verify_identity(call, "april something", "")
    assert call.state.verification_attempts == 1


def test_account_tools_blocked_before_verification(mk):
    call = mk("B001")
    assert "isn't verified" in actions.record_promise_to_pay(call, "Friday", "2026-12-11", False)
    assert "isn't verified" in actions.escalate_to_human(call, "dispute", "says wrong amount")
    assert "personal matter" not in actions.escalate_to_human(call, "requested", "wants a person")
    assert call.state.escalation_reason == EscalationReason.REQUESTED


# --- promise to pay ---------------------------------------------------------------------


def test_promise_needs_readback_then_confirmation(mk):
    call = mk("B001", verified=True)
    r = actions.record_promise_to_pay(call, "next Friday", "2026-12-18", confirmed=False)
    assert "Friday, the eighteenth of December" in r and call.state.promise_to_pay_date is None
    # confirming a different date than the one read back starts over
    r = actions.record_promise_to_pay(call, "next Friday", "2026-12-11", confirmed=True)
    assert "Not recorded yet" in r and call.state.promise_to_pay_date is None
    actions.record_promise_to_pay(call, "next Friday", "2026-12-18", confirmed=False)
    r = actions.record_promise_to_pay(call, "next Friday", "2026-12-18", confirmed=True)
    assert r.startswith("Recorded") and call.state.promise_to_pay_date.isoformat() == "2026-12-18"
    assert finalize_call(call, "done").outcome == Outcome.PROMISE_TO_PAY


def test_promise_readback_in_hindi(mk):
    call = mk("B003", verified=True)  # prefers Hindi
    assert call.state.language == Language.HI
    r = actions.record_promise_to_pay(call, "parso", "2026-12-11", confirmed=False)
    assert "शुक्रवार, ग्यारह दिसंबर" in r


def test_promise_past_and_far(mk):
    call = mk("B001", verified=True)
    assert "already passed" in actions.record_promise_to_pay(call, "Monday", "2026-12-07", False)
    actions.record_promise_to_pay(call, "end of January", "2027-01-31", False)
    r = actions.record_promise_to_pay(call, "end of January", "2027-01-31", True)
    assert "more than a month" in r
    assert call.state.escalation_reason == EscalationReason.LONG_PTP


def test_hardship_keeps_intent_when_a_date_is_given(mk):
    call = mk("B001", verified=True)
    actions.escalate_to_human(call, "hardship", "lost job")
    actions.record_promise_to_pay(call, "the 20th", "2026-12-20", False)
    actions.record_promise_to_pay(call, "the 20th", "2026-12-20", True)
    assert call.state.intent == Intent.HARDSHIP
    rec = finalize_call(call, "done")
    assert rec.outcome == Outcome.HARDSHIP and rec.promise_to_pay_date is not None


# --- payments ---------------------------------------------------------------------------


async def test_payment_found_in_ledger(mk):
    call = mk("B007", verified=True)
    r = await actions.check_payment_status(call)
    assert "Found it" in r and "पंद्रह हज़ार दो सौ रुपये" in r  # B007 prefers Hindi
    assert call.state.paid_claim.ledger_confirmed
    assert finalize_call(call, "done").outcome == Outcome.ALREADY_PAID


async def test_payment_not_found_then_claim(mk):
    call = mk("B004", verified=True)
    r = await actions.check_payment_status(call)
    assert "No payment shows yet" in r
    actions.record_already_paid(call, "paid on Monday on UPI", "upi")
    rec = finalize_call(call, "done")
    assert rec.outcome == Outcome.ALREADY_PAID and rec.paid_claim["ledger_confirmed"] is False


async def test_link_retries_once_silently(mk, tmp_path):
    call = mk("B001", verified=True, link_fail_times=1)
    r = await actions.send_payment_link(call, "whatsapp")
    assert r.startswith("Sent by WhatsApp")
    assert call.state.payment_link.attempts == 2 and call.state.intent == Intent.WILL_PAY
    outbox = [json.loads(x) for x in (tmp_path / "outbox.jsonl").read_text().splitlines()]
    assert outbox[0]["amount"] == 12500
    assert "Already sent" in await actions.send_payment_link(call, "whatsapp")


async def test_link_fails_twice_and_says_so(mk):
    call = mk("B003", verified=True, link_fail_times=2)
    r = await actions.send_payment_link(call, "sms")
    assert "couldn't be sent" in r and not call.state.payment_link.sent
    rec = finalize_call(call, "done")
    assert rec.payment_link_sent is False
    # They asked for the link, so they mean to pay: our failure must not make this "incomplete".
    assert rec.outcome == Outcome.WILL_PAY and "could not be sent" in rec.notes


async def test_a_failed_link_does_not_override_an_intent_already_recorded(mk):
    call = mk("B003", verified=True, link_fail_times=2)
    call.state.intent = Intent.CALLBACK
    await actions.send_payment_link(call, "sms")
    assert call.state.intent == Intent.CALLBACK


async def test_overdue_link_uses_overdue_amount(mk, tmp_path):
    call = mk("B005", verified=True)
    await actions.send_payment_link(call, "sms")
    row = json.loads((tmp_path / "outbox.jsonl").read_text().splitlines()[0])
    assert row["amount"] == call.state.borrower.overdue_amount > call.state.borrower.emi_amount


# --- callbacks, escalation, language, end ------------------------------------------------


def test_callback_rules(mk, tmp_path):
    call = mk("B001")
    assert "already passed" in actions.schedule_callback(call, "this morning", "2026-12-09T09:00")
    r = actions.schedule_callback(call, "at nine tonight", "2026-12-09T21:00")
    assert "outside calling hours" in r and "tomorrow at nine in the morning" in r
    r = actions.schedule_callback(call, "after six", "2026-12-09T18:15")
    assert r.startswith("Callback booked for today at six fifteen in the evening")
    rec = finalize_call(call, "done")
    assert rec.outcome == Outcome.CALLBACK_REQUESTED
    assert (tmp_path / "callbacks.jsonl").exists()


def test_third_party_flow(mk):
    call = mk("B003")
    r = actions.confirm_identity(call, "third_party", "son")
    assert "Share nothing" in r
    actions.schedule_callback(call, "evening", "2026-12-09T18:00")
    rec = finalize_call(call, "done")
    assert rec.outcome == Outcome.THIRD_PARTY_ANSWERED and rec.callback_at is not None
    assert (
        not rec.disclosed_loan_details
        and rec.notes == "Someone else answered (son). Callback at 09 Dec 18:00."
    )


def test_escalation_dedup_and_intent(mk):
    call = mk("B001", verified=True)
    assert "specialist" in actions.escalate_to_human(call, "dispute", "says the amount is wrong")
    assert "Already flagged" in actions.escalate_to_human(call, "dispute", "again")
    assert call.state.intent == Intent.DISPUTE
    assert finalize_call(call, "done").escalate_to_human


def test_switch_language(mk):
    call = mk("B002")
    assert "Switched to Hindi" in actions.switch_language(call, "hi")
    assert "Already" in actions.switch_language(call, "hi")
    assert call.state.languages_used == [Language.EN, Language.HI]


def test_stop_request_and_finalize_once(mk, tmp_path):
    call = mk("B002", verified=True)
    actions.end_call(call, "stop_requested")
    first = finalize_call(call, "end_call")
    second = finalize_call(call, "disconnect")
    assert first is second and first.outcome == Outcome.STOP_REQUESTED
    assert len((tmp_path / "outcomes.jsonl").read_text().splitlines()) == 1
