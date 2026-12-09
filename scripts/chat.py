"""Talk to the agent by typing: the real prompts, tools and model, with no audio.

Needs LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET in .env (the model runs on LiveKit
Inference). Freeze the clock to match the evals if you like:

    LUMEN_NOW=2026-12-09T10:30:00+05:30 uv run python scripts/chat.py B001

Type as the borrower. Tool calls are shown in brackets. Ctrl+C or an empty line hangs up.
At the end it prints the outcome record that was written to runtime/outcomes.jsonl.
"""

from __future__ import annotations

import argparse
import asyncio
import time

from dotenv import load_dotenv
from livekit.agents import AgentSession, inference

from lumen_agent.agents import IdentityAgent
from lumen_agent.call import start_call
from lumen_agent.config import get_settings
from lumen_agent.data_store import load_seeds
from lumen_agent.session import wire_call

DIM, RESET = "\033[2m", "\033[0m"


def show(events, started: float) -> None:
    for ev in events:
        item = getattr(ev, "item", None)
        if ev.type == "message" and item.role == "assistant":
            ttft = (item.metrics or {}).get("llm_node_ttft")
            lat = f" {DIM}({ttft * 1000:.0f} ms to first token){RESET}" if ttft else ""
            print(f"asha> {item.text_content}{lat}")
        elif ev.type == "function_call":
            print(f"{DIM}  [{item.name} {item.arguments}]{RESET}")
        elif ev.type == "function_call_output" and item.output:
            print(f"{DIM}  [-> {str(item.output)[:160]}]{RESET}")
        elif ev.type == "agent_handoff":
            print(f"{DIM}  [handoff to {type(ev.new_agent).__name__}]{RESET}")
    print(f"{DIM}  ({time.perf_counter() - started:.1f} s){RESET}")


async def main(borrower_id: str) -> None:
    s = get_settings()
    call = start_call(borrower_id)
    llm = inference.LLM(model=s.agent_llm, extra_kwargs={"max_completion_tokens": 200})
    print(f"{DIM}Calling {call.state.borrower.full_name} ({borrower_id}) with {s.agent_llm}{RESET}")
    closed = asyncio.Event()
    async with AgentSession(llm=llm, userdata=call) as session:
        wire_call(session, call, on_closed=lambda _: closed.set())
        t = time.perf_counter()
        show((await session.start(IdentityAgent(call), capture_run=True)).events, t)
        while not closed.is_set():
            try:
                text = (await asyncio.to_thread(input, "you> ")).strip()
            except (EOFError, KeyboardInterrupt):
                text = ""
            if not text:
                break
            t = time.perf_counter()
            show((await session.run(user_input=text)).events, t)
        if not closed.is_set():
            await session.aclose()
        await asyncio.wait_for(closed.wait(), 5)
    print(call.outcome.model_dump_json(indent=2))


if __name__ == "__main__":
    load_dotenv()
    parser = argparse.ArgumentParser(description="Type-to-talk with the EMI reminder agent.")
    parser.add_argument("borrower_id", choices=[x.borrower_id for x in load_seeds()])
    asyncio.run(main(parser.parse_args().borrower_id))
