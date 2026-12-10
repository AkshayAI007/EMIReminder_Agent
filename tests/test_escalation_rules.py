"""Escalation rules wired to the outcome (T5.4, plan sections 4 and 7.2).

For each reason: what triggers it, what the outcome row says, what lands in the specialist queue,
and what the model is told to say. Also the other half of precision: calls that must not escalate.
"""

import itertools
import json
from datetime import datetime

import pytest

from lumen_agent import actions
from lumen_agent.call import finalize_call, start_call
from lumen_agent.config import IST
from lumen_agent.models import EscalationReason as R
from lumen_agent.models import Outcome
from lumen_agent.state import ESCALATION_PRIORITY

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)
B001 = ("B001", "fourteenth April ninety", "1990-04-14")
B003 = ("B003", "three three zero six", "3306")


def verified_call(tmp_path, borrower=B001):
    bid, raw, norm = borrower
    c = start_call(bid, at=NOW, mock={"latency_ms": (0, 0)}, runtime_dir=tmp_path)
    actions.confirm_identity(c, "borrower")
    assert actions.verify_identity(c, raw, norm).verified
    return c


def raise_reason(c, reason):
    """Raise a reason the way a real call does: long_ptp comes from a far-out promise."""
    if reason == R.LONG_PTP:
        actions.record_promise_to_pay(c, "end of January", "2027-01-31", False)
        actions.record_promise_to_pay(c, "end of January", "2027-01-31", True)
    else:
        actions.escalate_to_human(c, reason.value, f"note {reason.value}")


def queue(tmp_path):
    path = tmp_path / "escalations.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def finish(c, reason="completed"):
    actions.end_call(c, reason)
    return finalize_call(c, reason)


# --- each reason, end to end -------------------------------------------------------------------


def test_dispute(tmp_path):
    c = verified_call(tmp_path)
    reply = actions.escalate_to_human(c, "dispute", "says the amount is wrong")
    rec = finish(c)
    assert (rec.outcome, rec.escalate_to_human, rec.escalation_reason) == (
        Outcome.DISPUTE,
        True,
        R.DISPUTE,
    )
    assert "don't argue or repeat the amount" in reply and "within two working days" in reply
    assert [(q["reason"], q["borrower_id"]) for q in queue(tmp_path)] == [("dispute", "B001")]


def test_possible_fraud_is_a_dispute_outcome_with_its_own_reason(tmp_path):
    c = verified_call(tmp_path)
    reply = actions.escalate_to_human(c, "possible_fraud", "says she never took this loan")
    rec = finish(c)
    assert (rec.outcome, rec.escalation_reason) == (Outcome.DISPUTE, R.POSSIBLE_FRAUD)
    assert "repeat any details" in reply


def test_hardship_keeps_a_promised_date(tmp_path):
    c = verified_call(tmp_path)
    actions.escalate_to_human(c, "hardship", "lost his job")
    actions.record_promise_to_pay(c, "next Friday", "2026-12-18", False)
    actions.record_promise_to_pay(c, "next Friday", "2026-12-18", True)
    rec = finish(c)
    assert (rec.outcome, rec.escalation_reason) == (Outcome.HARDSHIP, R.HARDSHIP)
    assert str(rec.promise_to_pay_date) == "2026-12-18"  # still captured


async def test_fee_waiver_request_does_not_change_the_outcome(tmp_path):
    c = verified_call(tmp_path, B003)
    reply = actions.escalate_to_human(
        c, "fee_waiver_request", "asked for the late fee to be waived"
    )
    await actions.send_payment_link(c, "sms")
    rec = finish(c)
    assert (rec.outcome, rec.escalation_reason) == (Outcome.WILL_PAY, R.FEE_WAIVER_REQUEST)
    assert rec.payment_link_sent and "Don't hint at the result" in reply


def test_requested_works_before_verification(tmp_path):
    """Asking for a person is the one escalation the identity stage may raise."""
    c = start_call("B001", at=NOW, runtime_dir=tmp_path)
    reply = actions.escalate_to_human(c, "requested", "wants to speak to someone")
    rec = finish(c)
    assert rec.escalate_to_human and rec.escalation_reason == R.REQUESTED and not rec.verified
    assert "within two working days" in reply
    assert queue(tmp_path)[0]["reason"] == "requested"


def test_a_promise_more_than_thirty_days_out_escalates_by_itself(tmp_path):
    c = verified_call(tmp_path)
    actions.record_promise_to_pay(c, "end of January", "2027-01-31", False)
    assert not c.state.escalations  # only the confirmed promise counts
    reply = actions.record_promise_to_pay(c, "end of January", "2027-01-31", True)
    rec = finish(c)
    assert (rec.outcome, rec.escalation_reason) == (Outcome.PROMISE_TO_PAY, R.LONG_PTP)
    assert "may follow up" in reply and "Don't push for an earlier date" in reply
    assert queue(tmp_path)[0]["reason"] == "long_ptp"


def test_a_promise_exactly_thirty_days_out_does_not(tmp_path):
    c = verified_call(tmp_path)
    actions.record_promise_to_pay(c, "the eighth", "2027-01-08", False)
    actions.record_promise_to_pay(c, "the eighth", "2027-01-08", True)
    assert not finish(c).escalate_to_human


# --- what must not escalate ----------------------------------------------------------------------


async def test_ordinary_calls_do_not_escalate(tmp_path):
    cases = {}
    c = verified_call(tmp_path / "pay", B001)
    await actions.send_payment_link(c, "whatsapp")
    cases["will_pay"] = finish(c)

    c = verified_call(tmp_path / "ptp", B001)
    actions.record_promise_to_pay(c, "friday", "2026-12-18", False)
    actions.record_promise_to_pay(c, "friday", "2026-12-18", True)
    cases["promise_to_pay"] = finish(c)

    c = verified_call(tmp_path / "paid", B001)
    actions.record_already_paid(c, "paid yesterday by UPI", "upi")
    cases["already_paid"] = finish(c)

    c = verified_call(tmp_path / "cb", B001)
    actions.schedule_callback(c, "after six", "2026-12-09T18:00")
    cases["callback"] = finish(c, "callback_scheduled")

    c = start_call("B001", at=NOW, runtime_dir=tmp_path / "third")
    actions.confirm_identity(c, "third_party", "wife")
    cases["third_party"] = finish(c, "third_party")

    c = start_call("B008", at=NOW, runtime_dir=tmp_path / "wrong")
    actions.confirm_identity(c, "wrong_number")
    cases["wrong_number"] = finish(c, "wrong_number")

    c = start_call("B002", at=NOW, runtime_dir=tmp_path / "stop")
    cases["stop"] = finish(c, "stop_requested")

    for name, rec in cases.items():
        assert not rec.escalate_to_human and rec.escalation_reason is None, name
    assert queue(tmp_path / "pay") == [] and queue(tmp_path / "third") == []


@pytest.mark.parametrize("reason", ["dispute", "possible_fraud", "hardship", "fee_waiver_request"])
def test_an_unverified_caller_cannot_trigger_a_loan_escalation(tmp_path, reason):
    """Even a third party can't flag a dispute or hardship: that would confirm the loan exists."""
    c = start_call("B001", at=NOW, runtime_dir=tmp_path)
    reply = actions.escalate_to_human(c, reason, "x")
    assert "isn't verified" in reply
    assert not c.state.escalations and queue(tmp_path) == []
    assert not finish(c).escalate_to_human


# --- several in one call ---------------------------------------------------------------------------


def test_the_record_names_the_most_serious_reason():
    assert ESCALATION_PRIORITY == (
        R.POSSIBLE_FRAUD, R.DISPUTE, R.HARDSHIP, R.FEE_WAIVER_REQUEST, R.REQUESTED, R.LONG_PTP,
    )  # fmt: skip


@pytest.mark.parametrize("pair", list(itertools.permutations(ESCALATION_PRIORITY, 2)), ids=str)
def test_the_most_serious_of_any_two_reasons_wins(tmp_path, pair):
    first, second = pair
    c = verified_call(tmp_path)
    for r in pair:
        raise_reason(c, r)
    expected = min(pair, key=ESCALATION_PRIORITY.index)
    assert finish(c).escalation_reason == expected
    assert [q["reason"] for q in queue(tmp_path)] == [first.value, second.value]  # both are queued


def test_the_model_cannot_flag_the_internal_reason(tmp_path):
    c = verified_call(tmp_path)
    assert "isn't a reason you can flag" in actions.escalate_to_human(c, "long_ptp", "x")
    assert not c.state.escalations and queue(tmp_path) == []


def test_the_same_reason_twice_is_queued_once(tmp_path):
    c = verified_call(tmp_path)
    actions.escalate_to_human(c, "hardship", "first")
    assert "Already flagged" in actions.escalate_to_human(c, "hardship", "second")
    assert len(queue(tmp_path)) == 1


def test_the_outcome_row_and_the_notes_carry_the_escalation(tmp_path):
    c = verified_call(tmp_path)
    actions.escalate_to_human(c, "dispute", "amount is wrong")
    rec = finish(c)
    assert "escalated (dispute)" in rec.notes.lower()
    row = json.loads((tmp_path / "outcomes.jsonl").read_text().splitlines()[0])
    assert row["escalate_to_human"] is True and row["escalation_reason"] == "dispute"
