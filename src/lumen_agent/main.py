"""Agent worker: one EMI reminder call per LiveKit room.

On the laptop, with LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET in .env:

    uv run python -m lumen_agent.main download-files   # once: VAD and turn-detector models
    uv run python -m lumen_agent.main console          # talk in the terminal
    uv run python -m lumen_agent.main dev              # serve browser calls (scripts/call.py)

Which borrower is called comes from the job metadata ({"borrower_id": "B003"}), else a
"B003" in the room name, else LUMEN_BORROWER_ID, else B001.
"""

from __future__ import annotations

import json
import logging
import os
import re

from dotenv import load_dotenv
from livekit.agents import AgentServer, JobContext, JobProcess, cli
from livekit.plugins import silero

from .agents import IdentityAgent
from .call import finalize_call, start_call
from .session import build_voice_session, wire_call

load_dotenv()
logger = logging.getLogger("lumen")

AGENT_NAME = os.environ.get("LUMEN_AGENT_NAME", "")  # empty: join every new room automatically


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer(setup_fnc=prewarm)


def borrower_id_for(ctx: JobContext) -> str:
    try:
        meta = json.loads(ctx.job.metadata or "{}")
        if isinstance(meta, dict) and meta.get("borrower_id"):
            return str(meta["borrower_id"])
    except (json.JSONDecodeError, AttributeError):
        pass
    m = re.search(r"\b(B\d{3})\b", ctx.room.name or "")
    if m:
        return m.group(1)
    return os.environ.get("LUMEN_BORROWER_ID", "B001")


@server.rtc_session(agent_name=AGENT_NAME)
async def entrypoint(ctx: JobContext) -> None:
    borrower_id = borrower_id_for(ctx)
    call = start_call(borrower_id)
    ctx.log_context_fields = {"call_id": call.state.call_id, "borrower_id": borrower_id}
    logger.info("starting call %s", call.state.call_id)

    session = build_voice_session(call, vad_model=ctx.proc.userdata.get("vad"))

    def on_closed(record: object) -> None:
        # The agent hung up (or the session failed): end the job and close the room, so the
        # browser side is disconnected too.
        if not ctx.is_fake_job():

            async def _close_room() -> None:
                await ctx.delete_room()

            ctx.add_shutdown_callback(_close_room)
        ctx.shutdown(reason=f"call ended: {call.state.end_reason}")

    wire_call(session, call, on_closed=on_closed)

    async def _finalize_on_shutdown() -> None:
        finalize_call(call, "job_shutdown")  # no-op if the session already finalised the call

    ctx.add_shutdown_callback(_finalize_on_shutdown)
    await session.start(agent=IdentityAgent(call), room=ctx.room)


if __name__ == "__main__":
    cli.run_app(server)
