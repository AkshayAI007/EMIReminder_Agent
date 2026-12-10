"""Shared behaviour for both call stages: language switching, callbacks, hanging up, and the
text cleaner in front of TTS."""

from __future__ import annotations

from collections.abc import AsyncIterable
from typing import Any, Literal

from livekit.agents import NOT_GIVEN, Agent, AgentSession, ModelSettings, RunContext, function_tool

from .. import actions
from ..call import Call
from ..config import get_settings
from ..models import Language
from ..speech.stream import speakable
from ..state import GuardrailEvent


class BaseLumenAgent(Agent):
    def __init__(self, call: Call, *, instructions: str, **kwargs: Any) -> None:
        super().__init__(instructions=instructions, **kwargs)
        self.call = call

    def render_instructions(self) -> str:
        raise NotImplementedError

    # --- TTS: every word passes through the normaliser --------------------------------

    def _flag_unspeakable(self, segment: str) -> None:
        st = self.call.state
        st.guardrail_events.append(
            GuardrailEvent(
                kind="unspeakable_text",
                detail="rewritten before TTS",
                text=segment.strip(),
                at=self.call.now(),
            )
        )
        self.call.log("guardrail", rule="unspeakable_text", text=segment.strip())

    async def tts_node(self, text: AsyncIterable[str], model_settings: ModelSettings):  # type: ignore[override]
        st = self.call.state
        b = st.borrower
        names = {b.first_name: b.first_name_hi} if b.first_name_hi else None
        cleaned = speakable(
            text,
            lambda: st.language.value,
            st.today,
            on_unspeakable=self._flag_unspeakable,
            names=names,
        )
        return Agent.default.tts_node(self, cleaned, model_settings)

    # --- language ---------------------------------------------------------------------

    def apply_voice(self, session: AgentSession) -> None:
        """Point TTS at the call's current language (and voice, once T0.5 picks them)."""
        tts = session.tts
        if tts is None or not hasattr(tts, "update_options"):
            return
        s = get_settings()
        lang = self.call.state.language
        voice = s.tts_voice_hi if lang == Language.HI else s.tts_voice_en
        tts.update_options(language=lang.value, voice=voice or NOT_GIVEN)

    @function_tool
    async def switch_language(
        self, context: RunContext[Call], language: Literal["en", "hi"]
    ) -> str:
        """Switch the language you speak. Call it when the person asks, or has been speaking
        mostly Hindi (or Hinglish) for about two turns. Mirroring Hinglish counts as Hindi.

        Args:
            language: "hi" for Hindi or Hinglish, "en" for English.
        """
        result = actions.switch_language(self.call, language)
        if not result.startswith("Already"):
            self.apply_voice(context.session)
            await self.update_instructions(self.render_instructions())
        return result

    # --- shared tools -----------------------------------------------------------------

    @function_tool
    async def schedule_callback(
        self, context: RunContext[Call], when_text: str, when_iso: str
    ) -> str:
        """Book a callback once the person names a time that suits them. Calling hours are
        nine in the morning to seven in the evening, India time.

        Args:
            when_text: Their words, e.g. "after six this evening".
            when_iso: Your reading of it as YYYY-MM-DDTHH:MM, India time.
        """
        return actions.schedule_callback(self.call, when_text, when_iso)

    @function_tool
    async def end_call(self, context: RunContext[Call], reason: actions.EndReason) -> None:
        """Hang up. Say your goodbye in the same turn; the call ends once it has been spoken.

        Args:
            reason: completed, stop_requested (they asked not to be called), wrong_number,
                third_party, verification_failed, callback_scheduled, no_response or abusive.
        """
        actions.end_call(self.call, reason)
        context.speech_handle.add_done_callback(lambda _: context.session.shutdown())
        return None
