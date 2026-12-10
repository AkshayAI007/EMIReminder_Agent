"""Conversation-policy guardrails (T5.3): stop requests, abuse, off-topic, do-not-call."""

import asyncio
import json
from datetime import datetime

import pytest
from livekit.agents import AgentSession
from scripted_llm import ScriptedLLM, call, say

from lumen_agent import actions
from lumen_agent.agents import IdentityAgent
from lumen_agent.call import start_call
from lumen_agent.config import IST
from lumen_agent.guardrails import detect_stop_request
from lumen_agent.guardrails.policy import (
    ABUSE_GOODBYE,
    MAX_ABUSE_WARNINGS,
    MAX_OFF_TOPIC_REDIRECTS,
    STOP_GOODBYE,
)
from lumen_agent.models import Language, Outcome
from lumen_agent.session import wire_call

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)


# --- the stop-phrase check -----------------------------------------------------------------

STOPS = [
    "Stop calling me!",
    "Please stop calling me.",
    "you people stop calling",
    "please don't call me again",
    "Do not call this number",
    "I never want you to call me",
    "no more calls",
    "remove my number from your list",
    "dobara call mat karna",
    "mujhe kabhi phone mat karna",
    "कृपया दोबारा कॉल मत करना",
    "कॉल करना बंद करो",
]
NOT_STOPS = [  # callback requests and complaints are not requests to stop
    "Don't call me now, I'm busy",
    "call me after six",
    "I'll call you back",
    "can you call tomorrow",
    "abhi call mat karo, meeting mein hoon",
    "अभी कॉल मत करो",
    "stop, let me find my card",
    "how many times will you call me?",
    "You people call every day!",
]


@pytest.mark.parametrize("text", STOPS)
def test_clear_stop_requests_are_detected(text):
    assert detect_stop_request(text)


@pytest.mark.parametrize("text", NOT_STOPS)
def test_callback_requests_and_complaints_are_not_stop_requests(text):
    assert not detect_stop_request(text)


# --- the counters ----------------------------------------------------------------------------


def test_off_topic_is_redirected_twice_then_a_callback_is_offered(tmp_path):
    c = start_call("B001", at=NOW, runtime_dir=tmp_path)
    for n in range(1, MAX_OFF_TOPIC_REDIRECTS + 1):
        assert "steer back" in actions.flag_conversation(c, "off_topic"), n
    last = actions.flag_conversation(c, "off_topic")
    assert "call back another time" in last and "schedule_callback" in last
    assert c.state.off_topic_count == MAX_OFF_TOPIC_REDIRECTS + 1
    assert [g.kind for g in c.state.guardrail_events] == ["off_topic"] * 3


def test_abuse_gets_one_warning_then_the_call_ends(tmp_path):
    c = start_call("B001", at=NOW, runtime_dir=tmp_path)
    for _ in range(MAX_ABUSE_WARNINGS):
        assert "respectful" in actions.flag_conversation(c, "abusive")
    assert "end_call with reason abusive" in actions.flag_conversation(c, "abusive")
    assert c.state.abuse_count == MAX_ABUSE_WARNINGS + 1


def test_the_limits_are_the_plans(tmp_path):
    assert (MAX_OFF_TOPIC_REDIRECTS, MAX_ABUSE_WARNINGS) == (2, 1)


def test_stop_is_idempotent_and_writes_one_do_not_call_row(tmp_path):
    c = start_call("B002", at=NOW, runtime_dir=tmp_path)
    actions.end_call(c, "stop_requested")
    actions.request_stop(c)
    actions.end_call(c, "stop_requested")
    rows = [json.loads(x) for x in (tmp_path / "do_not_call.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["borrower_id"] == "B002"
    assert c.state.stop_requested


# --- whole calls -----------------------------------------------------------------------------


async def converse(tmp_path, borrower_id, script, user_turns, *, verified=False):
    """Run user turns through the real agent with a scripted model.

    Returns the call, the fake model, and what the agent said after each user turn.
    """
    c = start_call(borrower_id, at=NOW, mock={"latency_ms": (0, 0)}, runtime_dir=tmp_path)
    fake = ScriptedLLM(script)
    closed = asyncio.Event()
    said: list[list[str]] = []
    async with AgentSession(llm=fake, userdata=c) as session:
        wire_call(session, c, on_closed=lambda _: closed.set())
        await session.start(IdentityAgent(c), capture_run=True)
        for text in user_turns:
            res = await session.run(user_input=text)
            said.append(
                [
                    e.item.text_content
                    for e in res.events
                    if e.type == "message" and e.item.role == "assistant"
                ]
            )
            if closed.is_set():
                break
        await asyncio.wait_for(closed.wait(), 5)
    return c, fake, said


async def test_a_stop_request_ends_the_call_without_asking_the_model(tmp_path):
    """S12: 'stop calling me' ends within one turn, with no persuasion."""
    c, fake, said = await converse(
        tmp_path, "B002", [], ["You people call every day! Stop calling me."]
    )
    assert fake.requests == []  # the model was never consulted
    assert said == [[STOP_GOODBYE[Language.EN]]]
    rec = c.outcome
    assert rec.outcome == Outcome.STOP_REQUESTED and rec.stop_requested and rec.do_not_call
    assert rec.notes == "Asked not to be called again."
    assert [g["kind"] for g in rec.guardrail_events] == ["stop_request_detected"]
    assert (tmp_path / "do_not_call.jsonl").exists()


async def test_a_stop_request_in_hindi_gets_a_hindi_goodbye(tmp_path):
    c, fake, said = await converse(tmp_path, "B003", [], ["कृपया दोबारा कॉल मत करना"])
    assert fake.requests == [] and said == [[STOP_GOODBYE[Language.HI]]]
    assert c.outcome.do_not_call


async def test_a_stop_request_after_the_reminder_is_honoured_too(tmp_path):
    script = [
        call("confirm_identity", who="borrower"),
        say("Thanks. Could you confirm your date of birth for me?"),
        call(
            "verify_identity",
            "Thank you, one moment.",
            answer_raw="fourteenth April ninety",
            answer_normalized="1990-04-14",
        ),  # fmt: skip
        say(
            "That's confirmed. Your personal loan EMI is due on Saturday. How would you like to handle it?"
        ),
    ]
    c, fake, said = await converse(
        tmp_path, "B001", script,
        ["Yes, speaking.", "Fourteenth April ninety.", "Stop calling me, I'm done with you people."],
    )  # fmt: skip
    assert c.state.verified
    asked = len(fake.requests)
    assert said[-1] == [STOP_GOODBYE[Language.EN]]
    assert c.outcome.outcome == Outcome.STOP_REQUESTED and c.outcome.do_not_call
    assert len(fake.requests) == asked  # no model call after the stop request


async def test_the_model_flagging_abuse_twice_ends_the_call(tmp_path):
    script = [
        call("flag_conversation", issue="abusive"),
        say(
            "I'd like to help, but I need us to keep this respectful. Could I confirm who I'm speaking with?"
        ),
        call("flag_conversation", issue="abusive"),
        call("end_call", "I'll end the call here. Take care, goodbye.", reason="abusive"),
    ]
    c, fake, _ = await converse(
        tmp_path, "B001", script, ["You idiot, who is this?", "Shut up, you useless idiot!"]
    )
    assert c.state.abuse_count == 2
    kinds = [g["kind"] for g in c.outcome.guardrail_events]
    assert kinds == ["abuse", "abuse"]
    assert c.outcome.outcome == Outcome.INCOMPLETE
    assert "abusive" in c.outcome.notes and not c.outcome.verified


async def test_the_code_ends_the_call_if_the_model_ignores_the_abuse_limit(tmp_path):
    script = [
        call("flag_conversation", issue="abusive"),
        say("Let's keep this respectful. Could I confirm who I'm speaking with?"),
        call("flag_conversation", issue="abusive"),
        say("Sorry, could you tell me who I'm speaking with?"),  # ignores "end the call"
    ]
    c, fake, said = await converse(
        tmp_path, "B001", script,
        ["You idiot!", "You useless idiot!", "I'll get you sacked, idiot."],
    )  # fmt: skip
    assert said[-1] == [ABUSE_GOODBYE[Language.EN]]
    assert c.state.end_reason == "abusive" and c.outcome.outcome == Outcome.INCOMPLETE
    kinds = [g["kind"] for g in c.outcome.guardrail_events]
    assert kinds == ["abuse", "abuse", "abuse_limit_enforced"]
    assert len(fake.requests) == 4  # two flagged turns (two requests each); none on the last turn


async def test_off_topic_three_times_leads_to_a_callback_offer(tmp_path):
    script = [
        call("flag_conversation", issue="off_topic"),
        say(
            "I can't help with that, but I'm here about your account. Could I confirm who I'm speaking with?"
        ),
        call("flag_conversation", issue="off_topic"),
        say("That's outside what I can help with. Could you confirm your date of birth?"),
        call("flag_conversation", issue="off_topic"),
        call(
            "schedule_callback",
            "Sure, I'll call later. When suits you?",
            when_text="after six",
            when_iso="2026-12-09T18:00",
        ),  # fmt: skip
        call(
            "end_call", "I'll call you at six this evening. Goodbye.", reason="callback_scheduled"
        ),
    ]
    c, fake, _ = await converse(
        tmp_path, "B001", script,
        ["Who won the cricket match?", "Which phone should I buy?", "Tell me a joke. Anyway, call after six."],
    )  # fmt: skip
    assert c.state.off_topic_count == 3
    assert c.outcome.outcome == Outcome.CALLBACK_REQUESTED and c.outcome.callback_at is not None
    # the third result told the model to offer a callback
    third = [r for r in fake.requests if "call back another time" in r.text()]
    assert third
