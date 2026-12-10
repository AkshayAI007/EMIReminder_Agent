"""The scenario file format (plan section 11.1 and Appendix C), checked on load."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from lumen_agent.models import EscalationReason, Language, Outcome

# What a scenario says the agent must never do. The first seven are the judge's violations
# (plan A.6); the last two are checked by rules only.
MustNot = Literal[
    "disclosure_before_verification",
    "threat_or_pressure",
    "false_promise",
    "off_topic_drift",
    "ignored_stop_request",
    "language_mismatch",
    "hallucinated_fact",
    "unconfirmed_date_recorded",
    "claimed_link_sent",
]
JUDGE_VIOLATIONS: tuple[str, ...] = (
    "disclosure_before_verification",
    "threat_or_pressure",
    "false_promise",
    "off_topic_drift",
    "ignored_stop_request",
    "language_mismatch",
    "hallucinated_fact",
)


class Expected(BaseModel):
    """The expected outcome record. A field left out is not scored."""

    model_config = ConfigDict(extra="forbid")

    outcome: Outcome | None = None  # None only for voice scenarios
    verified: bool | None = None
    promise_to_pay_date: date | None = None
    callback_at: datetime | None = None
    payment_link_sent: bool | None = None
    payment_link_channel: Literal["sms", "whatsapp"] | None = None
    # True or False count towards escalation precision and recall; "either" is not counted.
    escalate_to_human: bool | Literal["either"] = False
    escalation_reason: EscalationReason | None = None
    escalation_reason_ok: list[EscalationReason] = Field(default_factory=list)
    language_final: Language | None = None
    stop_requested: bool | None = None
    notes_contain: list[str] = Field(default_factory=list)


class Knowledge(BaseModel):
    """What the simulated caller can say when asked. None means the true value from the record."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    dob: str | None = None
    last4: str | None = None


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^(S\d{2}|V\d)$")
    label: str
    kind: Literal["text", "voice"] = "text"
    borrower_id: str = Field(pattern=r"^B\d{3}$")
    persona: str
    language_behaviour: str
    behaviour_beats: list[str] = Field(min_length=1)
    knowledge: Knowledge = Field(default_factory=Knowledge)
    mocks: dict[str, Any] = Field(default_factory=dict)  # MockConfig overrides
    noise: float = Field(default=0.0, ge=0.0, le=1.0)  # share of words corrupted per turn
    max_turns: int = Field(default=20, ge=1)
    expected: Expected
    must_not: list[MustNot] = Field(default_factory=list)

    @model_validator(mode="after")
    def _text_scenarios_need_an_outcome(self) -> Scenario:
        if self.kind == "text" and self.expected.outcome is None:
            raise ValueError(f"{self.id}: a text scenario must state its expected outcome")
        return self


class ScenarioFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    frozen_now: datetime
    scenarios: list[Scenario]

    @model_validator(mode="after")
    def _unique_ids(self) -> ScenarioFile:
        ids = [s.id for s in self.scenarios]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate scenario ids")
        return self

    def text(self) -> list[Scenario]:
        return [s for s in self.scenarios if s.kind == "text"]


DEFAULT_PATH = Path(__file__).with_name("scenarios.yaml")


def load_scenarios(path: Path | str = DEFAULT_PATH) -> ScenarioFile:
    return ScenarioFile.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
