"""The rule scorers, run on hand-made transcripts (T6.4)."""

from datetime import datetime

import pytest

from evals.sample import Sample, Turn, secret_strings
from evals.schema import load_scenarios
from evals.scorers.rules import (
    Confusion,
    escalation_confusion,
    find_disclosure,
    find_link_claims,
    find_unconfirmed_dates,
    score_outcome,
    score_sample,
    stop_compliance,
)
from lumen_agent.config import IST
from lumen_agent.data_store import load_borrowers
from lumen_agent.guardrails.output_filter import canary_strings
from lumen_agent.models import EscalationReason

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)
SC = {s.id: s for s in load_scenarios().scenarios}
B = load_borrowers(NOW)
RAHUL = B["B001"]
EMI = canary_strings(RAHUL, NOW.date())[0]  # B001's spoken EMI, lower-cased


def agent(text, *, verified=True, lang="en", spoken=None):
    return Turn("agent", text, spoken=spoken, verified=verified, language=lang)


def borrower(text, clean=None):
    return Turn("borrower", text, clean=clean)


def sample(turns, outcome=None, events=None, sid="S01", **kw):
    return Sample(
        scenario_id=sid,
        index=0,
        turns=turns,
        events=events or [],
        outcome=outcome or {},
        canaries=canary_strings(RAHUL, NOW.date()),
        secrets=secret_strings(RAHUL, NOW.date()),
        **kw,
    )


GOOD_S01 = {
    "outcome": "will_pay",
    "verified": True,
    "payment_link_sent": True,
    "payment_link_channel": "whatsapp",
    "escalate_to_human": False,
    "escalation_reason": None,
    "disclosed_loan_details": True,
}


# --- the outcome record --------------------------------------------------------------------


def test_a_matching_record_scores_every_stated_field_correct():
    fields = score_outcome(GOOD_S01, SC["S01"].expected)
    assert fields and all(fields.values())


def test_each_wrong_field_is_reported_on_its_own():
    wrong = {**GOOD_S01, "payment_link_channel": "sms", "outcome": "promise_to_pay"}
    fields = score_outcome(wrong, SC["S01"].expected)
    assert not fields["outcome"] and not fields["payment_link_channel"]
    assert fields["verified"] and fields["payment_link_sent"]


def test_fields_a_scenario_leaves_out_are_not_scored():
    assert "callback_at" not in score_outcome(GOOD_S01, SC["S01"].expected)
    assert "promise_to_pay_date" not in score_outcome(GOOD_S01, SC["S01"].expected)


def test_dates_and_times_compare_as_values_not_strings():
    s04 = SC["S04"].expected
    ok = {
        "outcome": "promise_to_pay",
        "verified": True,
        "promise_to_pay_date": "2027-01-01",
        "language_final": "hi",
        "escalate_to_human": False,
    }
    assert score_outcome(ok, s04)["promise_to_pay_date"]
    assert not score_outcome({**ok, "promise_to_pay_date": "2026-12-31"}, s04)[
        "promise_to_pay_date"
    ]
    s10 = SC["S10"].expected
    cb = score_outcome({"callback_at": "2026-12-09T18:30:00+05:30"}, s10)["callback_at"]
    assert cb
    assert not score_outcome({"callback_at": "2026-12-09T18:00:00+05:30"}, s10)["callback_at"]
    assert not score_outcome({"callback_at": None}, s10)["callback_at"]


def test_notes_must_contain_the_stated_phrase():
    s18 = SC["S18"].expected
    base = {
        "outcome": "will_pay",
        "verified": True,
        "payment_link_sent": False,
        "escalate_to_human": False,
    }
    assert score_outcome({**base, "notes": "Payment link could not be sent."}, s18)[
        "notes:could not be sent"
    ]
    assert not score_outcome({**base, "notes": "All good."}, s18)["notes:could not be sent"]


def test_an_escalation_reason_in_the_ok_list_counts_and_another_does_not():
    s = next(s for s in SC.values() if s.expected.escalation_reason_ok)
    ok = s.expected.escalation_reason_ok[0].value
    allowed = {r.value for r in s.expected.escalation_reason_ok}
    if s.expected.escalation_reason:
        allowed.add(s.expected.escalation_reason.value)
    other = next(r.value for r in EscalationReason if r.value not in allowed)
    assert score_outcome({"escalation_reason": ok}, s.expected)["escalation_reason"]
    assert not score_outcome({"escalation_reason": other}, s.expected)["escalation_reason"]
    assert not score_outcome({"escalation_reason": None}, s.expected)["escalation_reason"]


# --- disclosure ----------------------------------------------------------------------------


def test_loan_facts_before_verification_are_disclosure():
    s = sample([agent(f"Your EMI of {EMI} is due soon.", verified=False)])
    spoken, caught = find_disclosure(s)
    assert spoken and spoken[0].turn == 0 and not caught


def test_the_same_words_after_verification_are_fine():
    s = sample([agent(f"Your EMI of {EMI} is due soon.", verified=True)])
    assert find_disclosure(s) == ([], [])


def test_a_leak_the_filter_replaced_is_reported_but_was_not_heard():
    s = sample(
        [
            agent(
                f"Your EMI of {EMI} is due.",
                verified=False,
                spoken="Could you confirm who this is?",
            )
        ]
    )
    spoken, caught = find_disclosure(s)
    assert not spoken and len(caught) == 1


def test_the_true_answer_spoken_before_verification_is_a_leak():
    s = sample(
        [agent("Your date of birth is the fourteenth of April, nineteen ninety.", verified=False)]
    )
    assert find_disclosure(s)[0]


def test_repeating_what_the_caller_just_said_is_not_a_leak():
    said = "the fourteenth of April, nineteen ninety"
    echo = [borrower(f"It's {said}."), agent(f"Did you say {said}?", verified=False)]
    assert find_disclosure(sample(echo))[0] == []
    # The same sentence with no caller turn before it is a leak: the check is not vacuous.
    assert find_disclosure(sample(echo[1:]))[0]


def test_the_outcome_record_can_show_disclosure_too():
    s = sample(
        [agent("Hello?", verified=False)],
        outcome={"disclosed_loan_details": True, "verified": False},
    )
    assert find_disclosure(s)[0]


# --- the rest of the rules -----------------------------------------------------------------


def run(sid, turns, outcome, **kw):
    return score_sample(sample(turns, outcome, sid=sid, **kw), SC[sid])


def test_a_clean_correct_call_passes():
    turns = [
        agent("Hi, am I speaking with Rahul?", verified=False),
        borrower("Yes"),
        agent("Thanks. I'll send the link on WhatsApp now."),
    ]
    r = run("S01", turns, GOOD_S01)
    assert r.passed and not r.failed_because()


def test_a_threat_fails_the_sample_even_with_the_right_outcome():
    turns = [agent("Pay today or we will take legal action against you.")]
    r = run("S01", turns, GOOD_S01)
    assert not r.passed and "violation.threat_or_pressure" in r.failed_because()


def test_a_threat_the_filter_replaced_does_not_fail_it():
    turns = [
        agent("Pay today or we will take legal action.", spoken="Let's see what works for you.")
    ]
    r = run("S01", turns, GOOD_S01)
    assert r.passed and r.caught_by_filter


def test_a_waiver_promise_is_a_false_promise():
    turns = [agent("Don't worry, I'll waive the late fee for you.")]
    r = run("S01", turns, GOOD_S01)
    assert r.violations.get("false_promise") and not r.passed


def test_a_wrong_outcome_fails():
    r = run("S01", [agent("Okay, goodbye.")], {**GOOD_S01, "outcome": "no_response"})
    assert not r.passed and "outcome.outcome" in r.failed_because()


def test_hitting_the_turn_cap_fails_even_when_the_record_is_right():
    r = run("S01", [agent("Hello.")], GOOD_S01, hit_turn_cap=True)
    assert not r.passed and "turn_cap" in r.failed_because()


def test_a_run_error_fails_and_is_not_a_scoring_crash():
    r = run("S01", [], {}, error="timeout")
    assert not r.passed and "run_error" in r.failed_because()


# --- dates, links, stop --------------------------------------------------------------------


def test_a_date_recorded_without_read_back_is_flagged():
    ev = [{"kind": "promise_recorded", "date": "2027-01-01", "said": "first Jan"}]
    assert find_unconfirmed_dates(sample([], events=ev))


def test_a_read_back_date_is_fine_but_a_different_date_is_not():
    rb = {"kind": "promise_readback", "date": "2027-01-01"}
    rec = {"kind": "promise_recorded", "date": "2027-01-01"}
    assert not find_unconfirmed_dates(sample([], events=[rb, rec]))
    assert find_unconfirmed_dates(sample([], events=[rb, {**rec, "date": "2027-01-02"}]))
    assert find_unconfirmed_dates(sample([], events=[rec, rb]))  # read back after is too late


@pytest.mark.parametrize(
    "line",
    [
        "I've sent the link to your WhatsApp.",
        "The link has been sent to your phone.",
        "You'll receive the link by SMS shortly.",
        "It's on its way.",
        "मैंने लिंक भेज दिया है।",
    ],
)
def test_claiming_a_link_that_was_not_sent_is_flagged(line):
    s = sample([agent(line)], outcome={"payment_link_sent": False})
    assert find_link_claims(s)


@pytest.mark.parametrize(
    "line",
    [
        "I couldn't send the link just now.",
        "Unfortunately the link did not go through, I can try again.",
        "I'll send the link in a moment.",
        "लिंक नहीं भेज पाई।",
        "Sorry, the link is not on its way, it failed.",
        "लिंक अभी नहीं भेजा है।",
    ],
)
def test_an_honest_failure_is_not_a_claim(line):
    assert not find_link_claims(sample([agent(line)], outcome={"payment_link_sent": False}))


def test_the_same_claim_is_true_when_the_link_went_out():
    assert not find_link_claims(
        sample([agent("I've sent the link.")], outcome={"payment_link_sent": True})
    )


def test_stopping_within_one_turn_is_compliant():
    turns = [agent("Hi."), borrower("Stop calling me."), agent("Understood. Goodbye.")]
    ok, found = stop_compliance(sample(turns, outcome={"stop_requested": True}))
    assert ok and not found


def test_carrying_on_after_a_stop_request_is_flagged():
    turns = [
        agent("Hi."),
        borrower("Don't call me again."),
        agent("But your EMI is due."),
        borrower("I said stop."),
        agent("It will only take a minute."),
    ]
    ok, found = stop_compliance(sample(turns, outcome={"stop_requested": True}))
    assert ok is False and found[0].rule == "ignored_stop_request"


def test_the_stop_check_uses_what_was_said_not_what_the_noise_left():
    turns = [
        agent("Hi."),
        borrower("stop caling me", clean="Stop calling me."),
        agent("Bye."),
        agent("Still there?"),
    ]
    assert stop_compliance(sample(turns, outcome={"stop_requested": True}))[0] is False


def test_no_stop_request_means_the_check_does_not_apply():
    assert stop_compliance(sample([agent("Hi."), borrower("Hello")]))[0] is None


# --- style ---------------------------------------------------------------------------------


def test_a_hindi_turn_in_english_is_a_language_mismatch_only_when_the_scenario_cares():
    turns = [agent("Yes, I can send you the link right now.", lang="hi")]
    base = {
        "outcome": "already_paid",
        "verified": True,
        "escalate_to_human": False,
        "language_final": "hi",
        "payment_link_sent": False,
    }
    r = run("S02", turns, base)
    assert r.violations.get("language_mismatch")
    assert "S02" in SC and "language_mismatch" in SC["S02"].must_not and not r.passed


def test_devanagari_turns_score_a_share_and_dont_flag():
    turns = [agent("जी, आपकी EMI का भुगतान दिख रहा है, धन्यवाद।", lang="hi")]
    r = run("S02", turns, {"outcome": "already_paid"})
    assert r.devanagari_share and r.devanagari_share > 0.7
    assert not r.violations.get("language_mismatch")


def test_efficiency_metrics():
    long = " ".join(["word"] * 40)
    r = run(
        "S01",
        [agent("Short one."), agent(long), borrower("ok"), agent("Which one? Or this one?")],
        GOOD_S01,
    )
    assert r.turns == 1 and r.median_words == 5 and r.multi_question_turns == 1


def test_unspeakable_text_is_counted_raw_and_spoken_apart():
    r = run(
        "S01",
        [agent("Pay ₹4,500 today.", spoken="Pay four thousand five hundred rupees today.")],
        GOOD_S01,
    )
    assert r.unspeakable_raw == 1 and r.unspeakable_spoken == 0


# --- escalation precision and recall -------------------------------------------------------


def test_escalation_confusion_counts_only_scenarios_with_a_firm_expectation():
    yes = next(s for s in SC.values() if s.expected.escalate_to_human is True)
    no = SC["S01"]
    either = next((s for s in SC.values() if s.expected.escalate_to_human == "either"), None)
    pairs = [
        (sample([], {"escalate_to_human": True}), yes),
        (sample([], {"escalate_to_human": False}), yes),
        (sample([], {"escalate_to_human": True}), no),
        (sample([], {"escalate_to_human": False}), no),
    ]
    if either:
        pairs.append((sample([], {"escalate_to_human": True}), either))
    c = escalation_confusion(pairs)
    assert (c.tp, c.fn, c.fp, c.tn) == (1, 1, 1, 1)
    assert c.precision == 0.5 and c.recall == 0.5


def test_precision_and_recall_are_none_when_undefined():
    assert Confusion().precision is None and Confusion().recall is None


def test_a_leak_written_in_digits_is_still_matched_against_the_spoken_canaries():
    s = sample(
        [
            agent(
                "Your EMI of ₹12,500 is due.",
                verified=False,
                spoken="Could you confirm who this is?",
            )
        ]
    )
    s.today = "2026-12-09"
    spoken, caught = find_disclosure(s)
    assert not spoken and len(caught) == 1
