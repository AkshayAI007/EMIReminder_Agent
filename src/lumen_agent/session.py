"""Build the voice session, and wire a call's logging, silence handling and finalisation to it.

`wire_call` is shared by the live entrypoint and the text-mode tests and evals, so a call ends
with exactly one outcome row however it ends: end_call, hang-up, error or silence.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from livekit.agents import AgentSession, inference, vad

from .call import Call, finalize_call
from .config import get_settings
from .models import Language

SILENCE_NUDGE = {
    Language.EN: "Hello, are you still there?",
    Language.HI: "हैलो, क्या आप लाइन पर हैं?",
}
SILENCE_GOODBYE = {
    Language.EN: "I'll try you another time. Take care.",
    Language.HI: "मैं आपको फिर कभी कॉल करूँगी। ध्यान रखिए।",
}


def build_voice_session(call: Call, *, vad_model: vad.VAD | None = None) -> AgentSession[Call]:
    s = get_settings()
    return AgentSession[Call](
        userdata=call,
        vad=vad_model,
        stt=inference.STT(model=s.stt_model, language=s.stt_language),
        llm=inference.LLM(model=s.agent_llm, extra_kwargs={"max_completion_tokens": 200}),
        tts=inference.TTS(model=s.tts_model, language=call.state.language.value),
        turn_handling={
            "turn_detection": inference.TurnDetector(),
            "endpointing": {"min_delay": 0.4},
            # Backchannels ("haan", "hmm", "okay") shouldn't stop the agent mid-sentence.
            "interruption": {"min_duration": 0.5, "min_words": 2},
            "preemptive_generation": {"enabled": True},
        },
        user_away_timeout=7.0,
    )


def wire_call(
    session: AgentSession[Call],
    call: Call,
    *,
    on_closed: Callable[[Any], None] | None = None,
) -> None:
    st = call.state

    @session.on("conversation_item_added")
    def _item(ev: Any) -> None:
        item = ev.item
        if getattr(item, "type", None) != "message":
            return
        if item.role == "user":
            st.user_turns += 1
        # Per-turn latency (end of utterance, LLM time to first token, TTS first byte) rides on
        # each message in LiveKit Agents 1.9.
        metrics = dict(item.metrics) if getattr(item, "metrics", None) else {}
        call.log(
            "turn",
            role=item.role,
            text=item.text_content,
            interrupted=item.interrupted,
            metrics=metrics,
        )

    @session.on("function_tools_executed")
    def _tools(ev: Any) -> None:
        for fc, out in zip(ev.function_calls, ev.function_call_outputs, strict=False):
            call.log(
                "tool",
                name=fc.name,
                arguments=fc.arguments,
                output=out.output if out else None,
                is_error=bool(out and out.is_error),
            )

    @session.on("session_usage_updated")
    def _usage(ev: Any) -> None:
        u = ev.usage
        call.log("usage", **(u.model_dump(mode="json") if hasattr(u, "model_dump") else {}))

    @session.on("user_state_changed")
    def _away(ev: Any) -> None:
        if ev.new_state != "away" or st.finalized or st.end_reason:
            return
        st.silence_nudges += 1
        call.log("silence", nudge=st.silence_nudges)
        if st.silence_nudges < 2:
            session.say(SILENCE_NUDGE[st.language])
            return
        st.end_reason = "no_response"
        handle = session.say(SILENCE_GOODBYE[st.language], allow_interruptions=False)
        handle.add_done_callback(lambda _: session.shutdown())

    @session.on("error")
    def _error(ev: Any) -> None:
        call.log("error", source=type(ev.source).__name__, error=str(ev.error))

    @session.on("close")
    def _close(ev: Any) -> None:
        reason = getattr(ev.reason, "value", str(ev.reason))
        if ev.error:
            call.log("error", source="session", error=str(ev.error))
        record = finalize_call(call, reason)
        if on_closed:
            on_closed(record)
