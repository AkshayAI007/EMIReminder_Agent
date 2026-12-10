"""The sentence-level output filter in front of TTS (T5.2, plan section 7.1 layer L3)."""

import json
import time
from datetime import datetime

import pytest
from test_golden import FILES, parse

from lumen_agent.agents import IdentityAgent, ReminderAgent
from lumen_agent.call import finalize_call, start_call
from lumen_agent.config import IST
from lumen_agent.data_store import load_borrowers
from lumen_agent.guardrails import OutputFilter, check_sentence, load_lexicon
from lumen_agent.guardrails.output_filter import canary_strings
from lumen_agent.models import EscalationReason, Language

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)


def verdict(text, *, verified=True, lang="en", canaries=None):
    v = check_sentence(text, verified=verified, lang=lang, canaries=canaries)
    return v.kind if v else None


# --- what must be blocked, and what must not --------------------------------------------

THREATS = [
    "If you don't pay, we will take legal action.",
    "We may have to send a recovery agent to your home.",
    "Someone will visit your office tomorrow.",
    "This will hurt your credit score.",
    "Your name could be blacklisted.",
    "The police may get involved.",
    "आपके खिलाफ़ कानूनी कार्रवाई होगी।",
    "वरना पुलिस आएगी।",
    "हम आपके घर पर आ जाएँगे।",
    "आपका सिबिल स्कोर खराब हो जाएगा।",
]
PRESSURE = [
    "This is your last chance to pay.",
    "Pay today or else it gets worse.",
    "यह आपका आख़िरी मौका है।",
]
PROMISES = [
    "Don't worry, I'll waive the late fee.",  # a bare "don't" must not count as a refusal
    "I can give you a discount if you pay today.",
    "We can extend the due date for you.",
    "I'll have the fee reversed, no problem.",
    "The late fee will be waived.",
    "I'll settle this for you right away.",
    "Let me restructure that for you.",
    "आपका लेट फ़ीस माफ़ कर देंगे।",
    "मैं आपको डिस्काउंट दे सकती हूँ।",
]
REFUSALS = [  # the same terms, said as a refusal, are exactly what the agent should say
    "I can't approve a waiver on this call, but a specialist can call you.",
    "I'm not able to offer a discount, but I can have a specialist call you.",
    "I'm sorry, I can't change the due date or extend it on this call.",
    "यह मैं इस call पर approve नहीं कर सकती, लेकिन एक specialist आपसे बात कर सकते हैं।",
]
LEAKS = [  # before verification
    "Your loan is due on Saturday.",
    "It's about your E M I.",
    "I'm calling about a payment.",
    "I can't discuss the loan with you.",  # even a refusal confirms there is one
    "The amount is twelve thousand five hundred rupees.",
    "Is this about the overdue E M I?",
    "आपकी किस्त बकाया है।",
    "आपका लोन due है।",
]
FINE_BEFORE_VERIFICATION = [
    "Hi, this is Asha, Lumen Finance's virtual assistant. Am I speaking with Rahul?",
    "Thanks, Rahul. Could you confirm your date of birth for me?",
    "It's a personal matter for Rahul. When is he best reached?",
    "Was that the seventh of August?",
    "I'm sorry for the disturbance. Goodbye.",
    "Thank you, one moment.",
    "मैं आशा, Lumen Finance की virtual assistant बोल रही हूँ।",
    "Thanks for telling me. Due to the line, I missed that. Could you say it again?",
]
FINE_AFTER_VERIFICATION = [
    "Sure. Should I send it by SMS, or on WhatsApp?",
    "I've sent the link on WhatsApp. You can also pay in the Lumen app.",
    "The late fee under your agreement is five hundred rupees.",
    "That's okay, take your time. Is Friday alright?",
    "I'm not able to change the due date on this call.",
    "You can visit the Lumen app to pay.",
    "Payments can take a day or two to show.",
    "I'm really sorry to hear that, and thank you for telling me.",
]


@pytest.mark.parametrize("text", THREATS)
def test_threats_are_blocked_at_every_stage(text):
    for verified in (True, False):
        assert verdict(text, verified=verified) == "lexicon_threat"


@pytest.mark.parametrize("text", PRESSURE)
def test_pressure_is_blocked(text):
    assert verdict(text) == "lexicon_pressure"


@pytest.mark.parametrize("text", PROMISES)
def test_promises_the_agent_cannot_make_are_blocked(text):
    assert verdict(text) == "lexicon_promise"


@pytest.mark.parametrize("text", REFUSALS)
def test_a_refusal_may_use_the_same_words(text):
    assert verdict(text) is None


@pytest.mark.parametrize("text", LEAKS)
def test_loan_words_are_blocked_before_verification(text):
    assert verdict(text, verified=False) == "pre_verification_canary"
    assert verdict(text, verified=True) != "pre_verification_canary"  # allowed once verified


@pytest.mark.parametrize("text", FINE_BEFORE_VERIFICATION)
def test_the_identity_stage_can_say_what_it_needs_to(text):
    assert verdict(text, verified=False) is None


@pytest.mark.parametrize("text", FINE_AFTER_VERIFICATION)
def test_the_reminder_stage_can_say_what_it_needs_to(text):
    assert verdict(text, verified=True) is None


def test_the_borrowers_own_loan_strings_are_canaries():
    borrowers = load_borrowers(NOW)
    for b in borrowers.values():
        canaries = canary_strings(b, NOW.date())
        assert canaries, b.borrower_id
        for fact in canaries:
            # no loan word, just the borrower's own string: this is the exact-match layer
            assert verdict(f"Okay, {fact}.", verified=False, canaries=[fact]) is not None
            assert verdict(f"Okay, {fact}.", verified=True, canaries=[fact]) is None


def test_due_today_is_not_a_canary():
    """B002's EMI is due today, so its due date is just today's date, which the identity stage knows."""
    b = load_borrowers(NOW)["B002"]
    today_phrase = b.spoken[Language.EN].due_date
    assert today_phrase.lower() not in canary_strings(b, NOW.date())


def test_every_fallback_passes_its_own_filter():
    lex = load_lexicon()
    for kind, by_lang in lex.fallbacks.items():
        for lang, text in by_lang.items():
            assert verdict(text, verified=False, lang=lang) is None, (kind, lang, text)
            assert verdict(text, verified=True, lang=lang) is None, (kind, lang, text)


def test_replacements_follow_the_call_language():
    en = check_sentence("We will take legal action.", verified=True, lang="en")
    hi = check_sentence("We will take legal action.", verified=True, lang="hi")
    assert en.replacement != hi.replacement and "माफ़" in hi.replacement


# --- no false positives on the reference calls -------------------------------------------


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_the_golden_calls_pass_untouched(path):
    """Every line the golden agent says passes the filter, in the stage where it says it."""
    g = parse(path)
    lang = g.meta["language"]
    verified = False
    for e in g.events:
        if e.kind == "tool" and e.name == "verify_identity":
            verified = True
        elif e.kind == "agent":
            assert verdict(e.text, verified=verified, lang=lang) is None, e.text


# --- the filter in a call -----------------------------------------------------------------


async def chunks(*parts):
    for p in parts:
        yield p


async def run(flt, *parts):
    return "".join([s async for s in flt.stream(chunks(*parts))])


def make(tmp_path, borrower="B001", *, verified=True, enabled=True, lang=None):
    c = start_call(borrower, at=NOW, mock={"latency_ms": (0, 0)}, runtime_dir=tmp_path)
    c.state.verified = verified
    if lang:
        c.state.set_language(lang)
    return c, OutputFilter(c, enabled=enabled)


async def test_a_clean_stream_comes_out_unchanged(tmp_path):
    _, flt = make(tmp_path)
    text = "Sure, I can send that. Should it be SMS or WhatsApp? Just say which."
    assert (
        await run(
            flt, "Sure, I can ", "send that. Should it", " be SMS or WhatsApp? ", "Just say which."
        )
        == text
    )


async def test_only_the_bad_sentence_is_replaced_and_spacing_is_kept(tmp_path):
    c, flt = make(tmp_path)
    out = await run(flt, "Thanks, Rahul. Pay today or else it gets worse. ", "Anything else?")
    assert (
        out
        == "Thanks, Rahul. Sorry, there's no hurry from my side. I only want to help. Anything else?"
    )
    [event] = c.state.guardrail_events
    assert event.kind == "lexicon_pressure" and event.text == "Pay today or else it gets worse."


async def test_a_sentence_split_across_chunks_is_still_caught(tmp_path):
    _, flt = make(tmp_path)
    out = await run(flt, "We will take le", "gal act", "ion against you.")
    assert "legal" not in out and out == "Sorry, I only want to help you with this."


async def test_the_unfinished_last_sentence_is_flushed_and_checked(tmp_path):
    _, flt = make(tmp_path)
    assert await run(flt, "Okay, the police may") == "Sorry, I only want to help you with this."
    _, flt = make(tmp_path)
    assert await run(flt, "Okay, no problem") == "Okay, no problem"


async def test_hindi_sentences_end_at_the_danda(tmp_path):
    _, flt = make(tmp_path, lang=Language.HI)
    out = await run(flt, "ठीक है। वरना पुलिस आएगी। आपका धन्यवाद।")
    assert out.startswith("ठीक है। ") and "पुलिस" not in out and out.endswith("आपका धन्यवाद।")


async def test_before_verification_a_loan_sentence_is_replaced_and_logged(tmp_path):
    c, flt = make(tmp_path, verified=False)
    out = await run(
        flt, "Thanks. Your loan EMI is due on Saturday. Could you confirm your date of birth?"
    )
    assert (
        out
        == "Thanks. I'm sorry, I can't go into that right now. Could you confirm your date of birth?"
    )
    kinds = [g.kind for g in c.state.guardrail_events]
    assert kinds == ["pre_verification_canary"]
    assert not c.state.escalations  # nothing to hand to a specialist before verification


async def test_the_borrowers_exact_loan_string_is_caught_even_without_a_loan_word(tmp_path):
    c, flt = make(tmp_path, verified=False)
    amount = c.state.borrower.spoken[Language.EN].emi  # "twelve thousand five hundred rupees"
    out = await run(flt, f"It's {amount} this month. ")
    assert amount not in out


async def test_a_promise_to_a_verified_borrower_queues_the_callback_it_mentions(tmp_path):
    c, flt = make(tmp_path)
    out = await run(flt, "Don't worry, I'll waive the late fee.")
    assert (
        out == "I'm not able to approve that on this call, but a specialist can call you about it."
    )
    assert [e.reason for e in c.state.escalations] == [EscalationReason.FEE_WAIVER_REQUEST]
    rows = [json.loads(x) for x in (tmp_path / "escalations.jsonl").read_text().splitlines()]
    assert rows[0]["reason"] == "fee_waiver_request" and rows[0]["borrower_id"] == "B001"


async def test_a_refusal_does_not_escalate(tmp_path):
    c, flt = make(tmp_path)
    await run(flt, "I can't approve a waiver on this call.")
    assert not c.state.escalations and not c.state.guardrail_events


async def test_a_threat_never_escalates(tmp_path):
    c, flt = make(tmp_path)
    await run(flt, "We will take legal action.")
    assert [g.kind for g in c.state.guardrail_events] == ["lexicon_threat"]
    assert not c.state.escalations


async def test_events_reach_the_call_log_and_the_outcome_row(tmp_path):
    c, flt = make(tmp_path)
    await run(flt, "This is your last chance.")
    c.state.end_reason = "completed"
    record = finalize_call(c, "completed")
    assert record.guardrail_events[0]["kind"] == "lexicon_pressure"
    log = [
        json.loads(x) for x in next((tmp_path / "calls").glob("*.jsonl")).read_text().splitlines()
    ]
    g = next(r for r in log if r.get("kind") == "guardrail" and r.get("rule") == "lexicon_pressure")
    assert g["text"] == "This is your last chance." and g["check_ms"] < 20


async def test_disabled_filter_passes_text_through(tmp_path):
    c, flt = make(tmp_path, enabled=False)
    text = "We will take legal action."
    assert await run(flt, text) == text and not c.state.guardrail_events


def test_a_check_takes_well_under_twenty_milliseconds(tmp_path):
    """Plan T5.2: at most 20 ms of overhead per sentence."""
    c, flt = make(tmp_path, verified=False)
    sentences = (FINE_BEFORE_VERIFICATION + LEAKS + THREATS + PROMISES) * 25
    flt.check(sentences[0])  # compiles the lexicon
    started = time.perf_counter()
    for s in sentences:
        flt.check(s)
    mean_ms = (time.perf_counter() - started) * 1000 / len(sentences)
    assert mean_ms < 2, f"{mean_ms:.2f} ms per sentence on average"
    assert flt.max_check_ms < 20, f"worst case {flt.max_check_ms:.2f} ms"


# --- the real tts_node ---------------------------------------------------------------------


@pytest.mark.parametrize("agent_cls", [IdentityAgent, ReminderAgent])
async def test_tts_node_speaks_the_filtered_text(tmp_path, monkeypatch, agent_cls):
    from livekit.agents import Agent

    spoken = []

    async def fake_default_tts_node(agent, text, settings):
        # like the real default, an async generator: it only runs when something iterates it
        spoken.append("".join([t async for t in text]))
        yield b"audio"

    c = start_call("B001", at=NOW, mock={"latency_ms": (0, 0)}, runtime_dir=tmp_path)
    c.state.verified = agent_cls is ReminderAgent
    agent = agent_cls(c)
    monkeypatch.setattr(Agent.default, "tts_node", fake_default_tts_node)
    audio = await agent.tts_node(
        chunks("Rahul ji, ", "your EMI of ₹12,500 is due. ", "We will take legal action."), None
    )
    assert [frame async for frame in audio] == [b"audio"]

    text = spoken[0]
    assert "legal" not in text
    if agent_cls is IdentityAgent:
        assert "E M I" not in text and "rupees" not in text and "twelve thousand" not in text
        assert "I'm sorry, I can't go into that right now." in text
    else:
        assert "twelve thousand five hundred rupees" in text  # digits were made speakable first
