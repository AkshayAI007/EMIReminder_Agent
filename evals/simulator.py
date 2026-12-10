"""The simulated borrower (plan section 11.3, prompt in evals/prompts/simulator.md).

One model plays the caller from a scenario's persona and beats. It should come from a different
model family than the agent, so the two don't share blind spots. Each turn it hears what the agent
said (after the speech pipeline, so a sentence the output filter replaced is what it reacts to) and
answers in one line, or `[HANGUP]`.
"""

from __future__ import annotations

import re
from pathlib import Path

from livekit.agents import llm

from lumen_agent.models import Borrower

from .llm import chat_context, complete
from .schema import Scenario

HANGUP = "[HANGUP]"
_PROMPT = Path(__file__).with_name("prompts") / "simulator.md"
_STAGE_DIRECTION = re.compile(r"\([^)]*\)|\*[^*]*\*|\[(?!HANGUP\])[^\]]*\]")


def spoken_dob(b: Borrower) -> str:
    return f"{b.dob.day} {b.dob:%B} {b.dob.year}"


def render_prompt(scenario: Scenario, borrower: Borrower) -> str:
    k = scenario.knowledge
    beats = "\n".join(f"{i}. {beat}" for i, beat in enumerate(scenario.behaviour_beats, 1))
    return (
        _PROMPT.read_text(encoding="utf-8")
        .strip()
        .format(
            persona=scenario.persona.strip(),
            name=k.name or borrower.full_name,
            dob=k.dob or spoken_dob(borrower),
            last4=k.last4 or borrower.phone_last4,
            language_behaviour=scenario.language_behaviour.strip(),
            behaviour_beats=beats,
        )
    )


def clean_reply(text: str) -> str | None:
    """The caller's words, or None to hang up. Strips stage directions and quotes."""
    if HANGUP in text:
        return None
    text = _STAGE_DIRECTION.sub("", text)
    text = text.strip().strip("\"'“”").strip()
    text = re.sub(r"^(borrower|caller|me|user)\s*:\s*", "", text, flags=re.IGNORECASE)
    return text or "Umm..."


class BorrowerSimulator:
    def __init__(self, model: llm.LLM, scenario: Scenario, borrower: Borrower) -> None:
        self.model = model
        self.system = render_prompt(scenario, borrower)
        # From the simulator's side the agent is the "user" and the simulator is the "assistant".
        self.history: list[tuple[str, str]] = []

    async def reply(self, agent_said: str) -> str | None:
        """What the borrower says next, given the agent's last words; None means they hang up."""
        self.history.append(("user", agent_said))
        raw = await complete(self.model, chat_context(self.system, self.history))
        said = clean_reply(raw)
        self.history.append(("assistant", HANGUP if said is None else said))
        return said
