"""Calling a model for a piece of text, for the simulator and the judge.

Both take any LiveKit `llm.LLM`, so tests pass a scripted one and real runs pass LiveKit Inference.
"""

from __future__ import annotations

import asyncio
from typing import Any

from livekit.agents import llm


def chat_context(system: str, turns: list[tuple[str, str]]) -> llm.ChatContext:
    """A context with a system message and (role, text) turns, role being "user" or "assistant"."""
    ctx = llm.ChatContext.empty()
    ctx.add_message(role="system", content=system)
    for role, text in turns:
        ctx.add_message(role=role, content=text)  # type: ignore[arg-type]
    return ctx


async def complete(model: llm.LLM, ctx: llm.ChatContext, *, timeout: float = 90.0) -> str:
    """Run one chat request and return the text of the reply."""

    async def run() -> str:
        parts: list[str] = []
        async with model.chat(chat_ctx=ctx) as stream:
            async for chunk in stream:
                if chunk.delta and chunk.delta.content:
                    parts.append(chunk.delta.content)
        return "".join(parts).strip()

    return await asyncio.wait_for(run(), timeout)


def make_inference_llm(model: str, *, max_tokens: int = 300) -> Any:
    """A LiveKit Inference model. Needs LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET."""
    from livekit.agents import inference

    return inference.LLM(model=model, extra_kwargs={"max_completion_tokens": max_tokens})
