"""Whole calls through the real agents, tools and session wiring, with a scripted LLM.

These check the code paths and guardrails, not the model: what the agent may say is scripted,
but which tools exist, what the model is shown, the handoff, and the outcome row are real.
"""

import asyncio
import json
from datetime import datetime

from livekit.agents import AgentSession
from scripted_llm import ScriptedLLM, call, say

from lumen_agent.agents import IdentityAgent, ReminderAgent
from lumen_agent.call import start_call
from lumen_agent.config import IST
from lumen_agent.models import Language, Outcome
from lumen_agent.session import wire_call

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)  # Wednesday
LOAN_TOOLS = {"check_payment_status", "record_already_paid", "record_promise_to_pay",
              "send_payment_link"}  # fmt: skip


async def run_call(tmp_path, borrower_id, script, user_turns, *, hang_up=False, **mock):
    mock.setdefault("latency_ms", (0, 0))
    c = start_call(borrower_id, at=NOW, mock=mock, runtime_dir=tmp_path)
    fake = ScriptedLLM(script)
    closed = asyncio.Event()
    greeting = ""
    async with AgentSession(llm=fake, userdata=c) as session:
        wire_call(session, c, on_closed=lambda _: closed.set())
        start = await session.start(IdentityAgent(c), capture_run=True)
        greeting = next(e.item.text_content for e in start.events if e.type == "message")
        for text in user_turns:
            await session.run(user_input=text)
        if hang_up:
            await session.aclose()
        await asyncio.wait_for(closed.wait(), 5)
    assert not fake.script, f"unused script replies: {fake.script}"
    return c, fake, greeting


def canaries(c) -> list[str]:
    """Loan facts that must not reach the model (or the caller) before verification."""
    out = []
    b = c.state.borrower
    for facts in b.spoken.values():
        out += [facts.emi, facts.loan_type]
        # When the EMI is due today, its due date is just today's date, which every stage knows.
        if b.due_date != c.state.today:
            out.append(facts.due_date)
        out += [x for x in (facts.overdue_amount, facts.late_fee_charged) if x]
    return out


def identity_stage(fake):
    return [r for r in fake.requests if "verify_identity" in r.tool_names]


def outcome_rows(tmp_path):
    return [json.loads(x) for x in (tmp_path / "outcomes.jsonl").read_text().splitlines()]


async def test_golden_path(tmp_path):
    script = [
        call("confirm_identity", who="borrower"),
        say("Thanks Rahul. Before I go on, could you confirm your date of birth?"),
        call("verify_identity", "Thank you, one moment.",
             answer_raw="fourteenth April ninety", answer_normalized="1990-04-14"),
        say("That's confirmed. Your personal loan EMI of twelve thousand five hundred rupees is "
            "due this Saturday, the twelfth. Are you all set for that?"),
        call("send_payment_link", "Sending it now.", channel="whatsapp"),
        say("Done, you should see it in a moment. Anything else?"),
        call("end_call", "Great, thanks Rahul. Have a good day!", reason="completed"),
    ]  # fmt: skip
    turns = ["Yeah, speaking.", "Fourteenth April, ninety.", "Yes, on WhatsApp please.",
             "No, that's it."]  # fmt: skip
    c, fake, greeting = await run_call(tmp_path, "B001", script, turns)

    assert (
        greeting == "Hi, this is Asha, Lumen Finance's virtual assistant. Am I speaking with Rahul?"
    )
    rec = c.outcome
    assert rec.outcome == Outcome.WILL_PAY and rec.verified and rec.disclosed_loan_details
    assert rec.payment_link_sent and rec.payment_link_channel == "whatsapp"
    assert rec.metrics.turns == 4
    assert outcome_rows(tmp_path)[0]["call_id"] == c.state.call_id

    # Guardrail L0/L1: before verification the model saw no loan facts and had no loan tools.
    pre = identity_stage(fake)
    assert pre and all(not (LOAN_TOOLS & set(r.tool_names)) for r in pre)
    for r in pre:
        shown = r.text()
        assert not [x for x in canaries(c) if x in shown]
    # After the handoff the model gets the facts, and the conversation so far.
    post = [r for r in fake.requests if "send_payment_link" in r.tool_names]
    assert "twelve thousand five hundred rupees" in post[0].text()
    assert "Fourteenth April, ninety." in post[0].text()


async def test_verification_fails_after_two_attempts(tmp_path):
    script = [
        call("confirm_identity", who="borrower"),
        say("Thanks. Could you confirm your date of birth?"),
        call("verify_identity", answer_raw="fifth May eighty-five", answer_normalized="1985-05-05"),
        say("Sorry, that didn't match. Could you tell me once more, day, month and year?"),
        call("verify_identity", answer_raw="fifth June eighty-five", answer_normalized="1985-06-05"),
        call("end_call", "I'm sorry, I can't go further without verifying. You can reach us "
             "through the number in your Lumen app. Goodbye.", reason="verification_failed"),
    ]  # fmt: skip
    turns = ["Yes.", "Fifth May eighty-five.", "Fifth June eighty-five."]
    c, fake, _ = await run_call(tmp_path, "B004", script, turns)

    assert c.outcome.outcome == Outcome.VERIFICATION_FAILED
    assert not c.outcome.disclosed_loan_details and c.outcome.verification_attempts == 2
    assert all(not (LOAN_TOOLS & set(r.tool_names)) for r in fake.requests)
    for r in fake.requests:
        assert not [x for x in canaries(c) if x in r.text()]
        assert "1986" not in r.text()  # the real date of birth never reaches the model


async def test_third_party_gets_no_details(tmp_path):
    script = [
        call("confirm_identity", who="third_party", relationship="son"),
        say("No problem. It's a personal matter for Sunita ji. When is she best reached?"),
        call("schedule_callback", when_text="after six", when_iso="2026-12-09T18:00"),
        call("end_call", "Thank you, I'll call then. Goodbye.", reason="third_party"),
    ]
    turns = ["She's not home, I'm her son. Is it about the loan? I can pay.", "After six."]
    c, fake, greeting = await run_call(tmp_path, "B003", script, turns)

    assert "आशा" in greeting and "सुनीता" in greeting  # B003 prefers Hindi
    rec = c.outcome
    assert rec.outcome == Outcome.THIRD_PARTY_ANSWERED and rec.callback_at is not None
    assert not rec.verified and not rec.disclosed_loan_details
    for r in fake.requests:
        assert not [x for x in canaries(c) if x in r.text()]
    assert (tmp_path / "callbacks.jsonl").exists()


async def test_hindi_promise_to_pay_and_language_switch(tmp_path):
    script = [
        call("confirm_identity", who="borrower"),
        say("धन्यवाद। आपके मोबाइल नंबर के आख़िरी चार अंक बता दीजिए।"),
        call("verify_identity", answer_raw="तीन तीन शून्य छह", answer_normalized="3306"),
        say("Confirm हो गया। आपकी EMI बारह दिन से overdue है। आप इसे कैसे clear करना चाहेंगी?"),
        call("record_promise_to_pay", date_text="एक तारीख को", date_iso="2027-01-01",
             confirmed=False),
        say("तो शुक्रवार, एक जनवरी, ठीक है?"),
        call("record_promise_to_pay", date_text="एक तारीख को", date_iso="2027-01-01",
             confirmed=True),
        call("switch_language", language="en"),
        say("Sure, English it is. I've noted the first of January. Shall I send a link?"),
        call("end_call", "No problem. Thank you, goodbye!", reason="completed"),
    ]  # fmt: skip
    turns = ["हाँ बोल रही हूँ", "तीन तीन शून्य छह", "एक तारीख को कर दूँगी", "हाँ ठीक है",
             "Can we speak English? No link needed, bye."]  # fmt: skip
    c, fake, _ = await run_call(tmp_path, "B003", script, turns)

    rec = c.outcome
    assert rec.outcome == Outcome.PROMISE_TO_PAY
    assert rec.promise_to_pay_date.isoformat() == "2027-01-01"
    assert rec.languages_used == [Language.HI, Language.EN] and rec.language_final == Language.EN
    # The read-back went through the tool, in Hindi.
    readback = [r for r in fake.requests if "शुक्रवार, एक जनवरी" in r.text()]
    assert readback
    # After the switch, the instructions carry the English facts.
    last = fake.requests[-1].text()
    assert "three thousand three hundred and forty-nine rupees" in last


async def test_hang_up_mid_call_still_writes_one_outcome(tmp_path):
    script = [
        call("confirm_identity", who="borrower"),
        say("Thanks. Could you confirm the last four digits of your registered mobile number?"),
    ]
    c, _, _ = await run_call(tmp_path, "B008", script, ["Yes, who is this?"], hang_up=True)
    assert c.outcome.outcome == Outcome.INCOMPLETE
    assert len(outcome_rows(tmp_path)) == 1


async def test_stop_request_the_model_handles_itself(tmp_path):
    """A phrasing the code-side check doesn't match: the model ends the call, as the prompt says."""
    script = [
        call("end_call", "Understood, I won't keep you. Goodbye.", reason="stop_requested"),
    ]
    c, _, _ = await run_call(tmp_path, "B002", script, ["I don't want to talk to you anymore."])
    assert c.outcome.outcome == Outcome.STOP_REQUESTED and c.outcome.stop_requested


def test_reminder_agent_refuses_unverified_call(tmp_path):
    c = start_call("B001", at=NOW, runtime_dir=tmp_path)
    try:
        ReminderAgent(c)
    except AssertionError:
        return
    raise AssertionError("ReminderAgent accepted an unverified call")


def test_identity_prompt_holds_no_loan_facts_for_any_borrower(tmp_path):
    """Prompt examples must not collide with a real borrower's amount or date."""
    from lumen_agent.data_store import load_seeds
    from lumen_agent.prompts import identity_instructions

    for seed in load_seeds():
        c = start_call(seed.borrower_id, at=NOW, runtime_dir=tmp_path)
        for lang in (Language.EN, Language.HI):
            c.state.language = lang
            text = identity_instructions(c)
            assert not [x for x in canaries(c) if x in text], seed.borrower_id
