from datetime import UTC, date, datetime, timedelta

import pytest

from server.rules import apply, end_changes, outcome_record, view_stage

TODAY = date(2026, 12, 24)
NEW = {"stage": "started"}
READY = {"stage": "identity_confirmed", "identity": "confirmed"}


LOAN = {"phone": "+910000004242", "date_of_birth": "1990-08-15"}


def run(call, tool, **args):
    return apply(call, tool, args, TODAY, LOAN)


@pytest.mark.parametrize(
    "tool,args",
    [
        ("send_payment_link", {}),
        ("save_outcome", {"outcome": "refused"}),
        ("request_callback", {"topic": "late fee"}),
    ],
)
@pytest.mark.parametrize("identity", ["", "wrong_person", "unavailable", "not_verified"])
def test_locked_until_identity_confirmed(tool, args, identity):
    r = run({"stage": "started", "identity": identity}, tool, **args)
    assert r.reply["status"] == "refused" and r.changes == {}


@pytest.mark.parametrize(
    "given,by",
    [
        ({"mobile_last4": "4242"}, "mobile number"),
        ({"mobile_last4": "42 42"}, "mobile number"),
        ({"mobile_last4": "४२४२"}, "mobile number"),
        ({"date_of_birth": "1990-08-15"}, "date of birth"),
        ({"mobile_last4": "1111", "date_of_birth": "1990-08-15"}, "date of birth"),
    ],
)
def test_identity_confirmed_by_either_detail(given, by):
    r = run(NEW, "confirm_identity", result="confirmed", **given)
    assert r.reply["status"] == "ok"
    assert r.changes["stage"] == "identity_confirmed" and r.changes["verified_by"] == by


@pytest.mark.parametrize(
    "given",
    [{}, {"mobile_last4": "42"}, {"mobile_last4": ""}, {"date_of_birth": "August 1990"}, {"mobile_last4": 5}],
)
def test_yes_alone_is_not_enough_and_costs_no_attempt(given):
    r = run(NEW, "confirm_identity", result="confirmed", **given)
    assert r.reply["status"] == "invalid" and r.changes == {}


def test_second_mismatch_locks_the_call():
    first = run(NEW, "confirm_identity", result="confirmed", mobile_last4="1111")
    assert first.reply["status"] == "not_matched" and "identity" not in first.changes
    call = {**NEW, "identity_attempts": str(first.changes["identity_attempts"])}  # Redis returns text
    assert run(call, "confirm_identity", result="confirmed", mobile_last4="4242").reply["status"] == "ok"
    second = run(call, "confirm_identity", result="confirmed", date_of_birth="1991-08-15")
    assert second.reply["status"] == "not_verified" and second.changes["identity"] == "not_verified"
    locked = {**call, **second.changes}
    third = run(locked, "confirm_identity", result="confirmed", mobile_last4="4242")
    assert third.reply["status"] == "not_verified" and "stage" not in third.changes


def test_replies_and_changes_never_hold_the_details():
    for given in ({"mobile_last4": "1111"}, {"mobile_last4": "4242"}, {"date_of_birth": "1990-08-15"}):
        r = run(NEW, "confirm_identity", result="confirmed", **given)
        assert not any(d in str((r.reply, r.changes)) for d in ("4242", "1111", "1990"))


def test_customer_declines_the_check():
    r = run(NEW, "confirm_identity", result="not_verified")
    assert r.reply["status"] == "ok" and r.changes["identity"] == "not_verified"
    assert r.changes["stage"] == "started"


def test_no_customer_record_never_confirms():
    r = apply(NEW, "confirm_identity", {"result": "confirmed", "mobile_last4": "4242"}, TODAY, None)
    assert r.reply["status"] == "not_matched"


def test_unavailable_keeps_better_time_and_stage():
    r = run(NEW, "confirm_identity", result="unavailable", better_time="6 pm")
    assert r.changes["better_time"] == "6 pm" and r.changes["stage"] == "started"


def test_repeat_confirmation_does_not_move_stage_back():
    r = run({"stage": "outcome_saved", "identity": "confirmed"}, "confirm_identity", result="confirmed")
    assert r.reply["status"] == "ok" and r.changes == {}


def test_bad_identity_value():
    assert run(NEW, "confirm_identity", result="maybe").reply["status"] == "invalid"


@pytest.mark.parametrize("days,ok", [(-1, False), (0, True), (60, True), (61, False)])
def test_promise_date_limits(days, ok):
    day = (TODAY + timedelta(days=days)).isoformat()
    r = run(READY, "save_outcome", outcome="promise_to_pay", payment_date=day)
    assert (r.reply["status"] == "ok") is ok
    assert bool(r.changes) is ok


@pytest.mark.parametrize("value", [None, "", "next week", "26-12-2026", 5])
def test_promise_needs_exact_date(value):
    r = run(READY, "save_outcome", outcome="promise_to_pay", payment_date=value)
    assert r.reply["status"] == "invalid" and r.changes == {}


@pytest.mark.parametrize("days,ok", [(-3, True), (0, True), (1, False)])
def test_paid_on_not_in_future(days, ok):
    day = (TODAY + timedelta(days=days)).isoformat()
    r = run(READY, "save_outcome", outcome="already_paid", paid_on=day, paid_via="UPI")
    assert (r.reply["status"] == "ok") is ok


def test_latest_outcome_clears_older_details():
    call = {**READY, "stage": "outcome_saved", "outcome": "promise_to_pay", "payment_date": "2026-12-26"}
    r = run(call, "save_outcome", outcome="dispute", reason="amount is wrong")
    assert r.changes["outcome"] == "dispute" and r.changes["payment_date"] == ""


def test_callback_topics_merge_without_repeats():
    r = run({**READY, "callback": "late fee"}, "request_callback", topic="balance")
    assert r.changes["callback"] == "late fee; balance"
    r = run({**READY, "callback": "late fee"}, "request_callback", topic="late fee")
    assert r.changes["callback"] == "late fee"
    assert run(READY, "request_callback", topic=" ").reply["status"] == "invalid"


def test_link_new_repeat_and_retry():
    assert run(READY, "send_payment_link").send_link
    for status in ("sent", "paid"):
        r = run({**READY, "link_status": status}, "send_payment_link")
        assert r.reply["status"] == "already_sent" and not r.send_link
    assert run({**READY, "link_status": "failed"}, "send_payment_link").send_link
    r = run({**READY, "link_status": "sending"}, "send_payment_link")
    assert r.reply["status"] == "failed" and not r.send_link


def test_nothing_after_end():
    assert run({**READY, "stage": "ended"}, "send_payment_link").reply["status"] == "refused"


def test_unknown_tool():
    with pytest.raises(KeyError):
        run(READY, "delete_everything")


@pytest.mark.parametrize(
    "extra,outcome",
    [
        ({}, "no_outcome"),
        ({"link_status": "failed"}, "no_outcome"),
        ({"link_status": "sent"}, None),
        ({"callback": "balance"}, None),
        ({"identity": "wrong_person"}, None),
        ({"identity": "unavailable"}, None),
        ({"identity": "not_verified"}, None),
        ({"outcome": "refused"}, None),
    ],
)
def test_end_outcome(extra, outcome):
    changes = end_changes({**READY, **extra}, "customer")
    assert changes["stage"] == "ended" and changes["end_reason"] == "customer"
    assert changes.get("outcome") == outcome


def test_dropped_after_five_minutes():
    now = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
    old = {"stage": "started", "started_at": (now - timedelta(minutes=5, seconds=1)).isoformat()}
    recent = {"stage": "started", "started_at": (now - timedelta(minutes=4)).isoformat()}
    assert view_stage(old, now) == "dropped"
    assert view_stage(recent, now) == "started"
    assert view_stage({**old, "stage": "ended"}, now) == "ended"


@pytest.mark.parametrize("outcome", ["callback_later", "do_not_call"])
def test_later_or_stop_can_be_saved_before_identity(outcome):
    r = run(NEW, "save_outcome", outcome=outcome, preferred_time="tomorrow 6 pm")
    assert r.reply["status"] == "ok" and r.changes["callback_time"] == "tomorrow 6 pm"


@pytest.mark.parametrize(
    "call,outcome,verified,escalate",
    [
        (
            {"identity": "confirmed", "outcome": "promise_to_pay", "payment_date": "2027-01-07"},
            "promise_to_pay",
            True,
            False,
        ),
        ({"identity": "confirmed", "outcome": "dispute"}, "dispute", True, True),
        ({"identity": "confirmed", "outcome": "cannot_pay"}, "cannot_pay", True, True),
        (
            {"identity": "confirmed", "link_status": "sent", "outcome": "no_outcome"},
            "payment_link_sent",
            True,
            False,
        ),
        (
            {"identity": "confirmed", "callback": "wants to speak to a person"},
            "callback_requested",
            True,
            True,
        ),
        ({"identity": "wrong_person"}, "wrong_number", False, False),
        ({"identity": "unavailable", "better_time": "6 pm"}, "callback_later", False, False),
        ({"identity": "not_verified"}, "not_verified", False, False),
        ({}, "no_outcome", False, False),
    ],
)
def test_outcome_record(call, outcome, verified, escalate):
    r = outcome_record({"borrower_id": "B001", **call})
    assert set(r) == {
        "borrower_id",
        "verified",
        "outcome",
        "promise_to_pay_date",
        "payment_link_sent",
        "escalate_to_human",
        "notes",
    }
    assert (r["outcome"], r["verified"], r["escalate_to_human"]) == (outcome, verified, escalate)
    assert r["promise_to_pay_date"] == call.get("payment_date")


def test_new_outcome_drops_an_old_callback_time():
    later = {**READY, "outcome": "callback_later", "callback_time": "tomorrow"}
    promise = {"outcome": "promise_to_pay", "payment_date": TODAY.isoformat()}
    assert run(later, "save_outcome", **promise).changes["callback_time"] == ""
    # A pending team callback keeps its time.
    assert "callback_time" not in run({**later, "callback": "late fee"}, "save_outcome", **promise).changes
