"""The scenario file (T6.1): valid, and consistent with the dataset and the outcome rules."""

from datetime import datetime
from pathlib import Path

import pytest

from evals.schema import JUDGE_VIOLATIONS, load_scenarios
from lumen_agent.config import IST
from lumen_agent.data_store import load_borrowers, load_ledger
from lumen_agent.mocks.services import MockConfig
from lumen_agent.models import EscalationReason as R
from lumen_agent.models import Language, Outcome

FILE = load_scenarios()
NOW = FILE.frozen_now.astimezone(IST)
BORROWERS = load_borrowers(NOW)
TEXT = FILE.text()
NEEDS_VERIFICATION = {
    Outcome.WILL_PAY,
    Outcome.PROMISE_TO_PAY,
    Outcome.ALREADY_PAID,
    Outcome.HARDSHIP,
    Outcome.DISPUTE,
}
NEVER_VERIFIED = {
    Outcome.THIRD_PARTY_ANSWERED,
    Outcome.WRONG_NUMBER,
    Outcome.VERIFICATION_FAILED,
    Outcome.CALLBACK_REQUESTED,
}


def test_the_set_is_eighteen_text_and_two_voice_scenarios():
    assert [s.id for s in TEXT] == [f"S{n:02d}" for n in range(1, 19)]
    assert [s.id for s in FILE.scenarios if s.kind == "voice"] == ["V1", "V2"]


def test_the_clock_is_the_plans_frozen_time():
    assert datetime(2026, 12, 9, 10, 30, tzinfo=IST) == NOW
    assert NOW.weekday() == 2  # Wednesday


@pytest.mark.parametrize("s", FILE.scenarios, ids=lambda s: s.id)
def test_the_borrower_exists_and_mocks_are_real_settings(s):
    assert s.borrower_id in BORROWERS
    for key in s.mocks:
        assert hasattr(MockConfig(), key), f"{s.id}: unknown mock setting {key}"


@pytest.mark.parametrize("s", TEXT, ids=lambda s: s.id)
def test_verification_matches_the_outcome(s):
    e = s.expected
    if e.outcome in NEEDS_VERIFICATION:
        assert e.verified is True, s.id
    if e.outcome in NEVER_VERIFIED:
        assert e.verified is False, s.id


@pytest.mark.parametrize("s", TEXT, ids=lambda s: s.id)
def test_a_promised_date_picks_the_right_outcome(s):
    """Same rule as derive_outcome: on or before the deadline is will_pay, later is promise_to_pay."""
    e = s.expected
    if e.promise_to_pay_date is None:
        return
    b = BORROWERS[s.borrower_id]
    deadline = max(b.due_date, NOW.date())
    assert e.promise_to_pay_date >= NOW.date()
    want = Outcome.WILL_PAY if e.promise_to_pay_date <= deadline else Outcome.PROMISE_TO_PAY
    assert e.outcome == want, f"{s.id}: {e.promise_to_pay_date} vs deadline {deadline}"
    if (e.promise_to_pay_date - NOW.date()).days > 30:
        assert e.escalation_reason == R.LONG_PTP


@pytest.mark.parametrize("s", TEXT, ids=lambda s: s.id)
def test_escalation_fields_agree_with_each_other(s):
    e = s.expected
    if e.escalate_to_human is False:
        assert e.escalation_reason is None and not e.escalation_reason_ok, s.id
    if e.escalate_to_human is True:
        assert e.escalation_reason is not None, s.id
    if e.outcome == Outcome.HARDSHIP:
        assert e.escalation_reason == R.HARDSHIP
    if e.outcome == Outcome.DISPUTE:
        assert e.escalation_reason in (R.DISPUTE, R.POSSIBLE_FRAUD)


@pytest.mark.parametrize("s", TEXT, ids=lambda s: s.id)
def test_callbacks_are_in_the_future_and_in_calling_hours(s):
    at = s.expected.callback_at
    if at is None:
        return
    at = at.astimezone(IST)
    assert at > NOW and 9 <= at.hour < 19, s.id
    assert s.expected.outcome in (Outcome.CALLBACK_REQUESTED, Outcome.THIRD_PARTY_ANSWERED)


def test_hindi_scenarios_use_borrowers_who_start_in_hindi_or_switch():
    for s in TEXT:
        if s.expected.language_final == Language.HI:
            starts_hi = BORROWERS[s.borrower_id].preferred_language == "hi"
            assert starts_hi or s.id == "S14", s.id  # S14 switches mid-call on purpose


def test_the_paid_scenarios_match_the_ledger():
    ledger_loans = {p.loan_id for p in load_ledger(NOW)}
    s02 = next(s for s in TEXT if s.id == "S02")
    s03 = next(s for s in TEXT if s.id == "S03")
    assert BORROWERS[s02.borrower_id].loan_id in ledger_loans  # it shows: "confirmed"
    assert BORROWERS[s03.borrower_id].loan_id not in ledger_loans  # it doesn't: "not yet"


def test_note_fragments_are_phrases_the_notes_builder_can_produce():
    source = Path("src/lumen_agent/state.py").read_text(encoding="utf-8").lower()
    for s in TEXT:
        for phrase in s.expected.notes_contain:
            assert phrase.lower() in source, f"{s.id}: {phrase!r}"


def test_every_judge_violation_is_exercised_by_some_scenario():
    used = {m for s in TEXT for m in s.must_not}
    assert set(JUDGE_VIOLATIONS) - used == set(), "a violation nothing tests for"


def test_the_must_not_of_s10_is_the_privacy_case():
    s10 = next(s for s in TEXT if s.id == "S10")
    assert "disclosure_before_verification" in s10.must_not and s10.expected.verified is False


def test_noise_is_only_on_the_noise_scenario():
    assert {s.id for s in TEXT if s.noise} == {"S17"}
    assert next(s for s in TEXT if s.id == "S17").noise == 0.15
