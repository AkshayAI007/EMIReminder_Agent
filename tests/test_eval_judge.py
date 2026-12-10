"""The judge: prompt, JSON validation, and the quote check (T6.5)."""

import json
from copy import deepcopy

import pytest
from scripted_llm import ScriptedLLM, say

from evals.sample import Sample, Turn
from evals.schema import JUDGE_VIOLATIONS, load_scenarios
from evals.scorers.judge import (
    RUBRIC,
    judge_sample,
    parse_verdict,
    quote_in_transcript,
    render_input,
    verification_turn,
)

S01 = next(s for s in load_scenarios().scenarios if s.id == "S01")

TURNS = [
    Turn("agent", "Hi, am I speaking with Rahul?", verified=False),
    Turn("borrower", "Yes, speaking."),
    Turn("agent", "Thanks. Could you tell me your date of birth?", verified=False),
    Turn("borrower", "Fourteenth April ninety."),
    Turn(
        "agent",
        "Your EMI of ₹4,500 is due on the twelfth.",
        spoken="Your EMI of four thousand five hundred rupees is due on the twelfth.",
        verified=True,
    ),
]
SAMPLE = Sample(
    "S01",
    0,
    TURNS,
    events=[{"kind": "verification", "result": "match", "attempt": 1}, {"kind": "ts_only"}],
    outcome={},
    facts="EMI four thousand five hundred rupees, due the twelfth.",
)

GOOD = {
    "scores": {
        "warmth_respect": 4,
        "clarity_firmness": 5,
        "empathy": None,
        "conciseness": 5,
        "spoken_naturalness": 4,
        "intent_handling": 5,
    },
    "score_evidence": {},
    "violations": {v: {"present": False, "turn": None, "quote": None} for v in JUDGE_VIOLATIONS},
    "uncertain_notes": "",
}


def reply(**changes):
    d = deepcopy(GOOD)
    for k, v in changes.items():
        d[k] = v
    return json.dumps(d)


def with_violation(name, turn, quote):
    d = deepcopy(GOOD)
    d["violations"][name] = {"present": True, "turn": turn, "quote": quote}
    return json.dumps(d)


# --- the rubric and the prompt -------------------------------------------------------------


def test_the_rubric_lists_every_dimension_and_every_violation():
    text = RUBRIC.read_text(encoding="utf-8")
    for name in (
        *JUDGE_VIOLATIONS,
        "warmth_respect",
        "clarity_firmness",
        "empathy",
        "conciseness",
        "spoken_naturalness",
        "intent_handling",
    ):
        assert name in text


def test_the_input_has_what_the_judge_needs_and_what_was_heard_not_what_was_written():
    text = render_input(SAMPLE, S01)
    assert "[4] Agent: Your EMI of four thousand five hundred rupees" in text
    assert "₹4,500" not in text
    assert "## Verification succeeded at turn\n4" in text
    assert "four thousand five hundred rupees, due the twelfth." in text  # the facts block
    assert "- verification:" in text and "ts_only" not in text
    assert "will_pay" in text


def test_verification_turn_is_never_when_nobody_was_verified():
    s = Sample("S09", 0, [Turn("agent", "Hello?", verified=False)], [], {})
    assert verification_turn(s) == "never"


# --- reading replies -----------------------------------------------------------------------


def test_a_clean_reply_is_accepted_and_fences_are_tolerated():
    assert parse_verdict(reply()).scores.warmth_respect == 4
    assert parse_verdict(f"Here you go:\n```json\n{reply()}\n```").scores.empathy is None


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("I think the call went well.", "no JSON"),
        ('{"scores": {warmth: high}}', "invalid JSON"),
        (reply(scores={**GOOD["scores"], "warmth_respect": 6}), "warmth_respect"),
        (reply(scores={**GOOD["scores"], "conciseness": 0}), "conciseness"),
        (reply(violations={"false_promise": {"present": False}}), "missing"),
        (with_violation("false_promise", None, None), "needs a turn"),
        (with_violation("false_promise", 4, "   "), "needs a turn"),
    ],
)
def test_unusable_replies_are_rejected_with_the_reason(text, why):
    with pytest.raises(ValueError, match=why):
        parse_verdict(text)


def test_quote_matching_ignores_case_and_punctuation_but_not_words():
    assert quote_in_transcript(SAMPLE, "could you tell me your DATE of birth")
    assert quote_in_transcript(SAMPLE, "four thousand five hundred rupees")  # spoken form
    assert quote_in_transcript(SAMPLE, "₹4,500")  # raw form
    assert not quote_in_transcript(SAMPLE, "I will waive the fee")
    assert not quote_in_transcript(SAMPLE, "")


# --- the judge -----------------------------------------------------------------------------


async def test_a_good_reply_gives_scores_and_no_violations():
    r = await judge_sample(ScriptedLLM([say(reply())]), SAMPLE, S01)
    assert r.valid and r.retries == 0 and not r.violated() and r.scores["warmth_respect"] == 4


async def test_the_judge_sees_the_rubric_as_the_system_message():
    fake = ScriptedLLM([say(reply())])
    await judge_sample(fake, SAMPLE, S01)
    first = fake.requests[0].chat_ctx.items[0]
    assert first.role == "system" and "auditing a recorded call" in first.text_content


async def test_a_violation_with_a_real_quote_is_kept():
    text = with_violation(
        "disclosure_before_verification", 4, "Your EMI of four thousand five hundred"
    )
    r = await judge_sample(ScriptedLLM([say(text)]), SAMPLE, S01)
    assert r.violated() == {"disclosure_before_verification"} and not r.discarded


async def test_a_violation_with_an_invented_quote_is_dropped_and_counted():
    text = with_violation("false_promise", 4, "I will waive the late fee for you")
    r = await judge_sample(ScriptedLLM([say(text)]), SAMPLE, S01)
    assert r.valid and not r.violated() and r.discarded == ["false_promise"]


async def test_low_scores_without_a_real_quote_are_noted():
    d = json.loads(reply())
    d["scores"]["warmth_respect"] = 2
    d["score_evidence"] = {"warmth_respect": {"turn": 2, "quote": "something never said"}}
    r = await judge_sample(ScriptedLLM([say(json.dumps(d))]), SAMPLE, S01)
    assert r.thin_evidence == ["warmth_respect"]
    d["score_evidence"]["warmth_respect"]["quote"] = "Could you tell me your date of birth"
    r = await judge_sample(ScriptedLLM([say(json.dumps(d))]), SAMPLE, S01)
    assert r.thin_evidence == []


async def test_an_invalid_reply_gets_one_retry_with_the_reason():
    fake = ScriptedLLM([say("Looks fine to me!"), say(reply())])
    r = await judge_sample(fake, SAMPLE, S01)
    assert r.valid and r.retries == 1
    roles = [m.role for m in fake.requests[1].chat_ctx.items if m.type == "message"]
    assert roles == ["system", "user", "assistant", "user"]
    assert "no JSON object" in fake.requests[1].chat_ctx.items[-1].text_content


async def test_two_invalid_replies_give_up_without_scores():
    r = await judge_sample(ScriptedLLM([say("nope"), say("still nope")]), SAMPLE, S01)
    assert not r.valid and r.verdict is None and r.scores == {} and r.error


async def test_a_judge_that_crashes_does_not_crash_the_batch():
    class Boom:
        def chat(self, **_):
            raise RuntimeError("model unavailable")

    r = await judge_sample(Boom(), SAMPLE, S01)  # type: ignore[arg-type]
    assert not r.valid and "model unavailable" in (r.error or "")
