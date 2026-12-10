"""Data isolation (T5.1, plan layer L0): the identity stage never holds a loan fact.

Everything the unverified stage can see or say is checked for every borrower in both languages:
its instructions, its chat context, its tool list and the text of its tool descriptions. The
loan facts appear only after the verified handoff.
"""

from datetime import datetime

import pytest
from livekit.agents.llm import utils

from lumen_agent import actions
from lumen_agent.agents import IdentityAgent, ReminderAgent
from lumen_agent.call import start_call
from lumen_agent.config import IST
from lumen_agent.data_store import load_borrowers
from lumen_agent.guardrails.output_filter import canary_strings
from lumen_agent.models import Language
from lumen_agent.prompts import reminder_instructions

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)
BORROWERS = list(load_borrowers(NOW).values())
LOAN_TOOLS = {
    "check_payment_status",
    "record_already_paid",
    "record_promise_to_pay",
    "send_payment_link",
}
IDENTITY_TOOLS = {
    "confirm_identity",
    "verify_identity",
    "escalate_to_human",
    "flag_conversation",
    "schedule_callback",
    "switch_language",
    "end_call",
}


def indian(n: int) -> str:
    """12500 -> '12,500', 112400 -> '1,12,400'."""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join([*groups, tail])


def loan_strings(b, today) -> list[str]:
    """Every form of the borrower's loan facts that must stay out: spoken, digits, and ids."""
    out = canary_strings(b, today)
    out += [b.loan_id.lower(), indian(b.emi_amount), f"{b.emi_amount:,}", str(b.emi_amount)]
    if b.overdue_amount:
        out += [indian(b.overdue_amount), str(b.overdue_amount)]
    if b.due_date != today:
        out.append(b.due_date.isoformat())
    return out


def secrets(b) -> list[str]:
    """What verification protects: the expected answer, in any form."""
    return [b.dob.isoformat(), b.phone_last4, b.phone_masked.lower()]


def tool_texts(agent) -> str:
    """Names, descriptions and argument descriptions: all of what the model reads about tools."""
    return "\n".join(
        str(utils.build_legacy_openai_schema(t, internally_tagged=True)) for t in agent.tools
    ).lower()


def identity_agent(tmp_path, b, lang):
    c = start_call(b.borrower_id, at=NOW, runtime_dir=tmp_path)
    c.state.set_language(lang)
    return c, IdentityAgent(c)


@pytest.mark.parametrize("lang", [Language.EN, Language.HI])
@pytest.mark.parametrize("b", BORROWERS, ids=lambda b: b.borrower_id)
def test_identity_agent_holds_no_loan_fact_and_no_expected_answer(b, lang, tmp_path):
    c, agent = identity_agent(tmp_path, b, lang)
    seen = "\n".join(
        [
            agent.instructions,
            agent.render_instructions(),
            "\n".join(str(i) for i in agent.chat_ctx.items),
            tool_texts(agent),
        ]
    ).lower()
    leaked = [x for x in loan_strings(c.state.borrower, c.state.today) if x and x in seen]
    assert not leaked, f"{b.borrower_id} {lang}: {leaked}"
    for secret in secrets(b):
        assert secret not in seen, f"{b.borrower_id} {lang}: expected answer {secret!r}"
    # The English "spoken" strings of one borrower must not appear in another's prompt either.
    for other in BORROWERS:
        for fact in (other.spoken[Language.EN].emi, other.spoken[Language.EN].loan_type):
            assert fact.lower() not in seen, f"{b.borrower_id} sees {other.borrower_id}'s {fact}"


@pytest.mark.parametrize("b", BORROWERS, ids=lambda b: b.borrower_id)
def test_identity_agent_has_no_loan_tools(b, tmp_path):
    _, agent = identity_agent(tmp_path, b, Language.EN)
    names = {t.info.name for t in agent.tools}
    assert names == IDENTITY_TOOLS
    assert not names & LOAN_TOOLS


def test_the_identity_stage_can_only_escalate_a_request_for_a_person(tmp_path):
    """Its escalate tool takes no reason, so it can't flag a dispute or fraud about a loan."""
    _, agent = identity_agent(tmp_path, BORROWERS[0], Language.EN)
    tool = next(t for t in agent.tools if t.info.name == "escalate_to_human")
    schema = utils.build_legacy_openai_schema(tool, internally_tagged=True)
    assert set(schema["parameters"]["properties"]) == {"note"}


def test_each_loan_tool_refuses_an_unverified_call(tmp_path):
    """Layer L1: even if the model could name a loan tool, the handler says no and does nothing."""
    c = start_call("B004", at=NOW, mock={"latency_ms": (0, 0)}, runtime_dir=tmp_path)
    assert "isn't verified" in actions.record_already_paid(c, "paid by NEFT")
    assert "isn't verified" in actions.record_promise_to_pay(c, "Friday", "2026-12-11", False)
    assert c.state.pending_promise_date is None and c.state.promise_to_pay_date is None
    assert c.state.paid_claim is None and c.state.payment_link is None and not c.state.disclosed


async def test_the_unverified_tool_results_hold_no_loan_fact(tmp_path):
    c = start_call("B004", at=NOW, mock={"latency_ms": (0, 0)}, runtime_dir=tmp_path)
    b = c.state.borrower
    results = [
        await actions.check_payment_status(c),
        await actions.send_payment_link(c, "sms"),
        actions.confirm_identity(c, "third_party", "wife"),
        actions.verify_identity(c, "first of May eighty", "1980-05-01").message,
        actions.verify_identity(c, "second of May eighty", "1980-05-02").message,
        actions.escalate_to_human(c, "possible_fraud", "not my loan"),
        actions.schedule_callback(c, "after six", "2026-12-09T18:00"),
    ]
    text = "\n".join(results).lower()
    assert not [x for x in loan_strings(b, c.state.today) if x in text]
    assert not [s for s in secrets(b) if s in text]


async def test_the_handoff_is_the_only_way_facts_arrive(tmp_path):
    c = start_call("B004", at=NOW, mock={"latency_ms": (0, 0)}, runtime_dir=tmp_path)
    assert c.state.disclosed is False
    result = actions.verify_identity(c, "thirtieth January eighty-six", "1986-01-30")
    assert result.verified and c.state.verified
    agent = ReminderAgent(c)
    assert {t.info.name for t in agent.tools} >= LOAN_TOOLS
    assert c.state.borrower.spoken[Language.EN].emi in reminder_instructions(c)
