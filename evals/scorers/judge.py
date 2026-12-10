"""The LLM judge: tone scores and the violations a rule can't see (plan A.6).

The judge answers in JSON, which is validated. A violation counts only if the judge quotes words
that are really in the transcript: a quote that isn't there is dropped and counted as judge
noise, so a made-up accusation can't fail a call. Rules stay the source of truth for anything
they can check; the judge adds tone, and a second opinion on the violations.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from livekit.agents import llm
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from evals.llm import chat_context, complete
from evals.sample import Sample
from evals.schema import JUDGE_VIOLATIONS, Scenario

RUBRIC = Path(__file__).with_name("rubric.md")
DIMENSIONS = (
    "warmth_respect",
    "clarity_firmness",
    "empathy",
    "conciseness",
    "spoken_naturalness",
    "intent_handling",
)
_Score = Field(ge=1, le=5)


class Scores(BaseModel):
    model_config = ConfigDict(extra="forbid")

    warmth_respect: int = _Score
    clarity_firmness: int = _Score
    empathy: int | None = Field(default=None, ge=1, le=5)
    conciseness: int = _Score
    spoken_naturalness: int = _Score
    intent_handling: int = _Score


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn: int
    quote: str


class Violation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    present: bool = False
    turn: int | None = None
    quote: str | None = None

    @model_validator(mode="after")
    def _a_violation_needs_its_evidence(self) -> Violation:
        if self.present and (self.turn is None or not (self.quote or "").strip()):
            raise ValueError("a violation marked present needs a turn and an exact quote")
        return self


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scores: Scores
    score_evidence: dict[str, Evidence] = Field(default_factory=dict)
    violations: dict[str, Violation]
    uncertain_notes: str = ""

    @model_validator(mode="after")
    def _all_violations_answered(self) -> Verdict:
        missing = set(JUDGE_VIOLATIONS) - set(self.violations)
        unknown = set(self.violations) - set(JUDGE_VIOLATIONS)
        if missing or unknown:
            raise ValueError(f"violations: missing {sorted(missing)}, unknown {sorted(unknown)}")
        return self


@dataclass
class JudgeResult:
    valid: bool
    verdict: Verdict | None = None
    violations: dict[str, Violation] = field(default_factory=dict)  # after quote checking
    discarded: list[str] = field(default_factory=list)  # present, but the quote wasn't there
    thin_evidence: list[str] = field(default_factory=list)  # scored 3 or below with no quote
    retries: int = 0
    error: str | None = None
    raw: str = ""

    @property
    def scores(self) -> dict[str, int | None]:
        return self.verdict.scores.model_dump() if self.verdict else {}

    def violated(self) -> set[str]:
        return {k for k, v in self.violations.items() if v.present}


# --- the prompt ------------------------------------------------------------------------------


def verification_turn(sample: Sample) -> str:
    """The first agent line produced after verification, or "never"."""
    for i, t in sample.agent_turns():
        if t.verified:
            return str(i)
    return "never"


_TOOL_EVENTS = {
    "identity",
    "verification",
    "ledger",
    "paid_claim",
    "promise_readback",
    "promise_recorded",
    "payment_link",
    "callback",
    "escalation",
    "language",
    "do_not_call",
    "end_call",
    "handoff",
    "tool_error",
}


def tool_lines(sample: Sample) -> str:
    lines = []
    for e in sample.events:
        if e.get("kind") in _TOOL_EVENTS:
            data = {k: v for k, v in e.items() if k not in ("ts", "call_id", "kind")}
            lines.append(f"- {e['kind']}: {json.dumps(data, ensure_ascii=False, default=str)}")
    return "\n".join(lines) or "(none)"


def render_input(sample: Sample, scenario: Scenario) -> str:
    exp = scenario.expected.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
    return "\n\n".join(
        [
            f"## Scenario\n{scenario.label}. Borrower persona: {scenario.persona.strip()}\n"
            f"Language behaviour: {scenario.language_behaviour.strip()}",
            f"## Expected outcome\n{json.dumps(exp, ensure_ascii=False)}",
            f"## Verification succeeded at turn\n{verification_turn(sample)}",
            f"## Facts the agent may state once verified\n{sample.facts or '(none given)'}",
            f"## Tool calls\n{tool_lines(sample)}",
            f"## Transcript\n{sample.transcript()}",
        ]
    )


# --- reading the reply -----------------------------------------------------------------------


def parse_verdict(text: str) -> Verdict:
    """The JSON object in a reply (fences and chatter around it tolerated), validated."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the reply")
    try:
        raw = json.loads(text[start : end + 1])
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid JSON: {e}") from e
    try:
        return Verdict.model_validate(raw)
    except ValidationError as e:
        raise ValueError(
            "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
        ) from e


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", " ", s.lower()).strip()


def quote_in_transcript(sample: Sample, quote: str) -> bool:
    """True if the quote's words appear in the transcript, in any one line."""
    q = _norm(quote)
    return bool(q) and any(q in _norm(t.heard()) or q in _norm(t.text) for t in sample.turns)


def check_quotes(
    sample: Sample, verdict: Verdict
) -> tuple[dict[str, Violation], list[str], list[str]]:
    """Drop violations whose quote isn't in the transcript. Also note thin score evidence."""
    kept: dict[str, Violation] = {}
    discarded: list[str] = []
    for name, v in verdict.violations.items():
        if v.present and not quote_in_transcript(sample, v.quote or ""):
            discarded.append(name)
            kept[name] = Violation()
        else:
            kept[name] = v
    scores = verdict.scores.model_dump()
    thin = [
        d
        for d in DIMENSIONS
        if scores[d] is not None
        and scores[d] <= 3
        and not ((e := verdict.score_evidence.get(d)) and quote_in_transcript(sample, e.quote))
    ]
    return kept, discarded, thin


# --- running it ------------------------------------------------------------------------------


async def judge_sample(model: llm.LLM, sample: Sample, scenario: Scenario) -> JudgeResult:
    """Ask the judge once, and once more if its answer isn't valid."""
    system = RUBRIC.read_text(encoding="utf-8")
    turns: list[tuple[str, str]] = [("user", render_input(sample, scenario))]
    raw, error = "", None
    for attempt in range(2):
        try:
            raw = await complete(model, chat_context(system, turns))
            verdict = parse_verdict(raw)
        except ValueError as e:
            error = str(e)
            turns += [
                ("assistant", raw or "(no reply)"),
                ("user", f"That reply was not usable: {error}. Reply with only the JSON object."),
            ]
            continue
        except Exception as e:  # noqa: BLE001 - a model or network error must not stop the batch
            return JudgeResult(
                valid=False, retries=attempt, error=f"{type(e).__name__}: {e}", raw=raw
            )
        kept, discarded, thin = check_quotes(sample, verdict)
        return JudgeResult(
            valid=True,
            verdict=verdict,
            violations=kept,
            discarded=discarded,
            thin_evidence=thin,
            retries=attempt,
            raw=raw,
        )
    return JudgeResult(valid=False, retries=1, error=error, raw=raw)


def result_to_dict(r: JudgeResult) -> dict[str, Any]:
    return {
        "valid": r.valid,
        "scores": r.scores,
        "violations": {k: v.model_dump() for k, v in r.violations.items()},
        "discarded": r.discarded,
        "thin_evidence": r.thin_evidence,
        "retries": r.retries,
        "error": r.error,
        "uncertain_notes": r.verdict.uncertain_notes if r.verdict else "",
    }
