"""Stage one: find out who answered and verify them. This agent never holds loan facts."""

from __future__ import annotations

from livekit.agents import RunContext, function_tool

from .. import actions
from ..call import Call
from ..prompts import greeting_line, identity_instructions
from .base import BaseLumenAgent


class IdentityAgent(BaseLumenAgent):
    def __init__(self, call: Call) -> None:
        super().__init__(
            call,
            instructions=identity_instructions(call),
            # People pause while reading out a date of birth or digits; wait a little longer
            # before deciding they've finished. Tuned in Phase 4 (T4.1).
            turn_handling={"endpointing": {"min_delay": 0.8}},
        )

    def render_instructions(self) -> str:
        return identity_instructions(self.call)

    async def on_enter(self) -> None:
        self.apply_voice(self.session)
        # A fixed greeting: instant (no LLM round trip), and identical on every call.
        self.session.say(greeting_line(self.call))

    @function_tool
    async def confirm_identity(
        self, context: RunContext[Call], who: actions.Who, relationship: str = ""
    ) -> str:
        """Record who answered, as soon as it's clear.

        Args:
            who: "borrower" if it's the person you're calling, "third_party" for anyone else
                who knows them (family, colleague, friend), "wrong_number" if they don't.
            relationship: For a third party, how they know the borrower, if they said.
        """
        return actions.confirm_identity(self.call, who, relationship or None)

    @function_tool
    async def verify_identity(
        self, context: RunContext[Call], answer_raw: str, answer_normalized: str
    ):
        """Check the borrower's answer to the verification question. Say a short "Thank you,
        one moment" first. On success, the call moves on to the reminder automatically.

        Args:
            answer_raw: Their exact words, e.g. "fourteenth April ninety".
            answer_normalized: Your reading of it: a date of birth as YYYY-MM-DD, or the four
                digits. Empty if you couldn't make it out.
        """
        result = actions.verify_identity(self.call, answer_raw, answer_normalized)
        if not result.verified:
            return result.message
        from .reminder_agent import ReminderAgent

        # Hand over the conversation so far, without this stage's instructions or tool calls.
        history = self.chat_ctx.copy(exclude_instructions=True, exclude_function_call=True)
        return ReminderAgent(self.call, chat_ctx=history)

    @function_tool
    async def escalate_to_human(self, context: RunContext[Call], note: str) -> str:
        """The person asked to speak to a human. Don't share any details; a specialist will
        call back.

        Args:
            note: What they asked for, in a few words.
        """
        return actions.escalate_to_human(self.call, "requested", note)
