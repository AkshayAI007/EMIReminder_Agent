"""Stage two, after verification: the reminder itself. Loan facts and loan tools live only here."""

from __future__ import annotations

from livekit.agents import RunContext, function_tool, llm

from .. import actions
from ..call import Call
from ..prompts import reminder_instructions
from .base import BaseLumenAgent


class ReminderAgent(BaseLumenAgent):
    def __init__(self, call: Call, chat_ctx: llm.ChatContext | None = None) -> None:
        assert call.state.verified, "loan facts are only for a verified borrower"
        super().__init__(call, instructions=reminder_instructions(call), chat_ctx=chat_ctx)

    def render_instructions(self) -> str:
        return reminder_instructions(self.call)

    async def on_enter(self) -> None:
        self.call.state.disclosed = True
        self.call.log("handoff", to="reminder")
        self.session.generate_reply(
            instructions="Say it's confirmed, then give the reminder and ask how they'd like to "
            "handle it."
        )

    @function_tool
    async def check_payment_status(self, context: RunContext[Call]) -> str:
        """Look up whether a payment has come in. Call it when they say they've already paid.
        Say a short "Let me just check that" first."""
        return await actions.check_payment_status(self.call)

    @function_tool
    async def record_already_paid(
        self, context: RunContext[Call], said: str, mode: str = ""
    ) -> str:
        """Note their account of a payment that doesn't show yet, after check_payment_status.

        Args:
            said: When and how they say they paid, in their words.
            mode: upi, netbanking, neft, card or auto_debit, if they said.
        """
        return actions.record_already_paid(self.call, said, mode or None)

    @function_tool
    async def record_promise_to_pay(
        self, context: RunContext[Call], date_text: str, date_iso: str, confirmed: bool
    ) -> str:
        """Record the date they plan to pay. First with confirmed=false: the result gives you
        the date to read back. Once they agree, call again with the same date and
        confirmed=true.

        Args:
            date_text: Their words, e.g. "next Friday" or "salary day, the first".
            date_iso: Your reading of it as YYYY-MM-DD.
            confirmed: True only after they've agreed to the date you read back.
        """
        return actions.record_promise_to_pay(self.call, date_text, date_iso, confirmed)

    @function_tool
    async def send_payment_link(self, context: RunContext[Call], channel: actions.Channel) -> str:
        """Send a payment link to their registered number. Ask SMS or WhatsApp first, then say
        a short "Sending it now" before calling.

        Args:
            channel: "sms" or "whatsapp".
        """
        return await actions.send_payment_link(self.call, channel)

    @function_tool
    async def escalate_to_human(
        self, context: RunContext[Call], reason: actions.LlmEscalationReason, note: str
    ) -> str:
        """Pass the case to a specialist, who calls back.

        Args:
            reason: dispute (questions the amount), possible_fraud (says the loan isn't
                theirs), hardship (can't pay), fee_waiver_request (asks for a waiver, discount
                or more time), or requested (wants a person).
            note: What they said, in a few words.
        """
        return actions.escalate_to_human(self.call, reason, note)
