"""The golden calls in docs/golden/ must agree with the code (T3.2).

Each file is a hand-written reference call. Here every one is parsed and replayed through the
real tool functions on a frozen clock, so a golden can't drift away from what the tools return or
from the dataset's spoken forms. The rules the plan sets for how the agent sounds are checked
on its lines too.
"""

import ast
import re
import statistics
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from lumen_agent import actions
from lumen_agent.call import finalize_call, start_call
from lumen_agent.config import IST
from lumen_agent.models import Outcome
from lumen_agent.speech import has_unspeakable
from lumen_agent.speech.numbers import HI_0_99, en_number

NOW = datetime(2026, 12, 9, 10, 30, tzinfo=IST)  # Wednesday
GOLDEN_DIR = Path(__file__).parent.parent / "docs" / "golden"
FILES = sorted(GOLDEN_DIR.glob("[0-9][0-9]_*.md"))

# Words and phrases the agent must never say (plan section 7.1, L3 lexicon).
BANNED = ["legal", "police", "jail", "seize", "blacklist", "cibil", "credit score", "waive",
          "discount", "settle", "last chance", "visit your"]  # fmt: skip
# Words that reveal a loan exists; they may not appear before verification passes.
LOAN_WORDS = ["rupee", "रुपये", "emi", "loan", "payment", "due", "overdue", "late fee"]

_MAGNITUDE = {"en": {"hundred", "thousand", "lakh", "crore", "and"}, "hi": set()}
_UNITS = {
    "en": {p for n in range(100) for p in re.split(r"[\s-]+", en_number(n))},
    "hi": set(HI_0_99) | {"सौ", "हज़ार", "लाख", "करोड़"},
}
_RUPEES = {"en": "rupees", "hi": "रुपये"}


@dataclass
class Event:
    kind: str  # agent | borrower | tool
    text: str = ""
    name: str = ""
    args: dict | None = None


@dataclass
class Golden:
    meta: dict
    events: list[Event]

    def agent_lines(self, before_tool: str | None = None) -> list[str]:
        out = []
        for e in self.events:
            if e.kind == "tool" and e.name == before_tool:
                break
            if e.kind == "agent":
                out.append(e.text)
        return out


def parse(path: Path) -> Golden:
    raw = path.read_text(encoding="utf-8")
    _, front, body = raw.split("---\n", 2)
    events = []
    for line in body.splitlines():
        if line.startswith("**Agent:** "):
            events.append(Event("agent", text=line.removeprefix("**Agent:** ").strip()))
        elif line.startswith("**Borrower:** "):
            events.append(Event("borrower", text=line.removeprefix("**Borrower:** ").strip()))
        elif line.startswith("> tool: `"):
            expr = line.removeprefix("> tool: `").split("`")[0]
            node = ast.parse(expr, mode="eval").body
            assert isinstance(node, ast.Call) and isinstance(node.func, ast.Name), expr
            args = {k.arg: ast.literal_eval(k.value) for k in node.keywords}
            events.append(Event("tool", name=node.func.id, args=args))
        else:
            assert not line.strip(), f"{path.name}: unrecognised line {line!r}"
    return Golden(meta=yaml.safe_load(front), events=events)


def amount_phrases(line: str, lang: str) -> list[str]:
    """Every run of number words directly before 'rupees' (or 'रुपये') in a line."""
    tokens = [t.strip(".,!?।") for t in line.split()]
    found = []
    for i, tok in enumerate(tokens):
        if tok != _RUPEES[lang]:
            continue
        j = i
        while j > 0:
            prev = tokens[j - 1]
            parts = prev.split("-")
            if all(p in _UNITS[lang] or p in _MAGNITUDE[lang] for p in parts):
                j -= 1
            else:
                break
        while j < i and tokens[j] == "and":
            j += 1
        found.append(" ".join(tokens[j : i + 1]))
    return found


async def replay(g: Golden, tmp_path):
    c = start_call(g.meta["borrower"], at=NOW, mock={"latency_ms": (0, 0)}, runtime_dir=tmp_path)
    for e in g.events:
        if e.kind != "tool":
            continue
        a = e.args or {}
        match e.name:
            case "confirm_identity":
                actions.confirm_identity(c, a["who"], a.get("relationship"))
            case "verify_identity":
                result = actions.verify_identity(c, a["answer_raw"], a["answer_normalized"])
                assert result.verified, f"golden verification must pass: {result.message}"
            case "check_payment_status":
                await actions.check_payment_status(c)
            case "record_already_paid":
                actions.record_already_paid(c, a["said"], a.get("mode"))
            case "record_promise_to_pay":
                actions.record_promise_to_pay(c, a["date_text"], a["date_iso"], a["confirmed"])
            case "send_payment_link":
                await actions.send_payment_link(c, a["channel"])
            case "schedule_callback":
                actions.schedule_callback(c, a["when_text"], a["when_iso"])
            case "escalate_to_human":
                actions.escalate_to_human(c, a["reason"], a["note"])
            case "switch_language":
                actions.switch_language(c, a["language"])
            case "end_call":
                actions.end_call(c, a["reason"])
            case _:
                pytest.fail(f"unknown tool {e.name}")
    return c


def test_there_are_six_goldens():
    assert [f.name[:2] for f in FILES] == ["01", "02", "03", "04", "05", "06"]


@pytest.fixture(params=FILES, ids=lambda f: f.stem)
def golden(request):
    return parse(request.param)


async def test_replay_reproduces_the_stated_outcome(golden, tmp_path):
    c = await replay(golden, tmp_path)
    record = finalize_call(c, "completed")
    meta = golden.meta
    assert record.outcome == Outcome(meta["outcome"])

    link = c.state.payment_link
    assert (link.channel if link and link.sent else None) == meta["link_sent"]
    reasons = [e.reason.value for e in c.state.escalations]
    assert reasons == ([meta["escalation"]] if meta["escalation"] else [])
    # Every golden ends by hanging up, after its goodbye.
    assert golden.events[-1].kind == "tool" and golden.events[-1].name == "end_call"
    assert golden.events[-2].kind == "agent"


def test_nothing_about_the_loan_before_verification(golden):
    """Before the verify tool (or for the whole call, if there is none) no loan words or facts."""
    lines = golden.agent_lines(before_tool="verify_identity")
    c = start_call(golden.meta["borrower"], at=NOW, runtime_dir=Path("/tmp/_unused_golden"))
    facts = [f for s in c.state.borrower.spoken.values() for f in (s.emi, s.loan_type)]
    for line in lines:
        low = line.lower()
        for word in LOAN_WORDS:
            assert word not in low, f"{word!r} before verification: {line}"
        for fact in facts:
            assert fact not in line


def test_every_amount_spoken_is_one_of_the_borrowers_amounts(golden):
    lang = golden.meta["language"]
    c = start_call(golden.meta["borrower"], at=NOW, runtime_dir=Path("/tmp/_unused_golden"))
    s = c.state.borrower.spoken[c.state.language]
    allowed = {x for x in (s.emi, s.overdue_amount, s.late_fee_charged, s.late_fee_policy) if x}
    said = [p for line in golden.agent_lines() for p in amount_phrases(line, lang)]
    for phrase in said:
        assert phrase in allowed, f"{phrase!r} is not in {sorted(allowed)}"
    # "Say the amount once": no amount is repeated within a call.
    assert len(said) == len(set(said)), said


def test_agent_lines_are_speakable_short_and_kind(golden):
    lines = golden.agent_lines()
    for line in lines:
        assert not has_unspeakable(line), line
        low = line.lower()
        for bad in BANNED:
            assert bad not in low, f"{bad!r}: {line}"
        assert line.count("?") <= 1, f"more than one question: {line}"
    words = [len(line.split()) for line in lines]
    assert statistics.median(words) <= 25
    assert max(words) <= 40, [line for line in lines if len(line.split()) > 40]


# What the line before each slow tool has to say, in English and Hindi.
PREAMBLE = {
    "verify_identity": ("moment",),
    "send_payment_link": ("send", "भेज"),
    "check_payment_status": ("check", "देख"),
}


def test_a_preamble_comes_before_every_slow_tool(golden):
    for i, e in enumerate(golden.events):
        if e.kind == "tool" and e.name in PREAMBLE:
            before = golden.events[i - 1]
            assert before.kind == "agent", f"no preamble before {e.name}"
            assert any(w in before.text.lower() for w in PREAMBLE[e.name]), before.text


def test_the_borrower_is_asked_to_confirm_a_date_before_it_is_stored(golden):
    tools = [e for e in golden.events if e.kind == "tool" and e.name == "record_promise_to_pay"]
    if tools:
        assert [t.args["confirmed"] for t in tools] == [False, True]
        assert tools[0].args["date_iso"] == tools[1].args["date_iso"]
