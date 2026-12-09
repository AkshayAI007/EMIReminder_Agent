"""A stand-in LLM that plays back scripted replies, so whole calls run in tests without keys.

Each `chat()` call takes the next `Reply` from the script. A reply can carry spoken text, tool
calls, or both. Every request is recorded, so tests can check what the model was shown, for
example that no loan fact reached it before verification.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from livekit.agents import DEFAULT_API_CONNECT_OPTIONS, APIConnectOptions, llm


@dataclass
class Reply:
    text: str = ""
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


def say(text: str) -> Reply:
    return Reply(text=text)


def call(name: str, text: str = "", **args: Any) -> Reply:
    return Reply(text=text, calls=[(name, args)])


@dataclass
class Request:
    chat_ctx: llm.ChatContext
    tool_names: list[str]

    def text(self) -> str:
        """Everything the model was shown: instructions, messages and tool outputs."""
        parts = []
        for item in self.chat_ctx.items:
            if item.type == "message":
                parts.append(item.text_content or "")
            elif item.type == "function_call_output":
                parts.append(str(item.output))
            elif item.type == "function_call":
                parts.append(item.arguments)
        return "\n".join(parts)


class ScriptedLLM(llm.LLM):
    def __init__(self, script: list[Reply]) -> None:
        super().__init__()
        self.script = list(script)
        self.requests: list[Request] = []
        self._n = 0

    @property
    def model(self) -> str:
        return "scripted"

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool] | None = None,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
        **kwargs: Any,
    ) -> llm.LLMStream:
        names = [getattr(getattr(t, "info", None), "name", str(t)) for t in tools or []]
        self.requests.append(Request(chat_ctx.copy(), names))
        reply = self.script.pop(0) if self.script else Reply()
        self._n += 1
        return _Stream(
            self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options,
            reply=reply, n=self._n,
        )  # fmt: skip


class _Stream(llm.LLMStream):
    def __init__(self, owner: ScriptedLLM, *, reply: Reply, n: int, **kwargs: Any) -> None:
        super().__init__(owner, **kwargs)
        self._reply = reply
        self._id = f"scripted-{n}"

    async def _run(self) -> None:
        if self._reply.text:
            self._event_ch.send_nowait(
                llm.ChatChunk(
                    id=self._id,
                    delta=llm.ChoiceDelta(role="assistant", content=self._reply.text),
                )
            )
        if self._reply.calls:
            self._event_ch.send_nowait(
                llm.ChatChunk(
                    id=self._id,
                    delta=llm.ChoiceDelta(
                        role="assistant",
                        tool_calls=[
                            llm.FunctionToolCall(
                                name=name, arguments=json.dumps(args), call_id=f"{self._id}-{i}"
                            )
                            for i, (name, args) in enumerate(self._reply.calls)
                        ],
                    ),
                )
            )
