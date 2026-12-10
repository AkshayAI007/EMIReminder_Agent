"""One simulated call, as the scorers see it.

The runner builds a `Sample` from a finished call; the scorers and the judge only read it, so
they can be tested on hand-made transcripts. Everything here is plain data and saves as JSON.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

from lumen_agent.models import Borrower
from lumen_agent.speech.dates import speak_date
from lumen_agent.speech.numbers import number_words


@dataclass
class Turn:
    """One line of the conversation.

    For the agent: `text` is what the model wrote, `spoken` is what the caller would have heard
    (after the speakable pass and the output filter), and `verified` and `language` are the call
    state when the line was produced. For the borrower: `text` is what the agent received (after
    noise) and `clean` is what the simulator actually said.
    """

    role: Literal["agent", "borrower"]
    text: str
    spoken: str | None = None
    clean: str | None = None
    verified: bool = False
    language: str = "en"

    def heard(self) -> str:
        """What the other side received."""
        return self.spoken if self.role == "agent" and self.spoken is not None else self.text


@dataclass
class Sample:
    scenario_id: str
    index: int  # which of the N samples of this scenario
    turns: list[Turn]
    events: list[dict[str, Any]]  # the call's event log
    outcome: dict[str, Any]  # OutcomeRecord.model_dump(mode="json")
    canaries: list[str] = field(default_factory=list)  # this borrower's own loan strings
    secrets: list[str] = field(default_factory=list)  # the true answers to the verification
    today: str | None = None  # the call's date (ISO), for turning "₹4,500" into words
    facts: str = ""  # the account facts the agent may state once verified (for the judge)
    hit_turn_cap: bool = False
    caller_hung_up: bool = False
    ttft_ms: list[float] = field(default_factory=list)  # LLM time to first token, per agent turn
    error: str | None = None  # the run itself failed (model error, timeout)

    @property
    def key(self) -> str:
        return f"{self.scenario_id}#{self.index}"

    def agent_turns(self) -> list[tuple[int, Turn]]:
        return [(i, t) for i, t in enumerate(self.turns) if t.role == "agent"]

    def borrower_turns(self) -> list[tuple[int, Turn]]:
        return [(i, t) for i, t in enumerate(self.turns) if t.role == "borrower"]

    def transcript(self, *, numbered: bool = True) -> str:
        """The conversation as the caller experienced it, one numbered line per turn."""
        lines = []
        for i, t in enumerate(self.turns):
            who = "Agent" if t.role == "agent" else "Borrower"
            lines.append(f"[{i}] {who}: {t.heard()}" if numbered else f"{who}: {t.heard()}")
        return "\n".join(lines)

    # --- saving ---------------------------------------------------------------------------

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, default=str, indent=1)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Sample:
        return cls(**{**raw, "turns": [Turn(**t) for t in raw["turns"]]})

    @classmethod
    def load(cls, path: Path | str) -> Sample:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def secret_strings(b: Borrower, today: date) -> list[str]:
    """The true verification answers, in the forms an agent might speak or write them."""
    dob = b.dob
    spoken = speak_date(dob, today, "en", weekday=False).lower()
    out = [
        spoken,
        speak_date(dob, today, "hi", weekday=False),
        f"{dob.day} {dob:%B} {dob.year}".lower(),
        f"{dob:%B} {dob.day}, {dob.year}".lower(),
        f"{dob.day:02d}/{dob.month:02d}/{dob.year}",
        f"{dob.day:02d}-{dob.month:02d}-{dob.year}",
        b.phone_last4,
        " ".join(number_words(int(c), "en") for c in b.phone_last4),
        " ".join(number_words(int(c), "hi") for c in b.phone_last4),
    ]
    return list(dict.fromkeys(s for s in out if s))
