"""Run scenarios: a simulated borrower talks to the real agents in text mode, N times each.

Each sample is one `AgentSession` with the frozen clock, seeded mocks and the real agents, tools,
prompts and handoff. Only the models are swapped in: the agent's LLM and the simulator's.

Text mode never calls TTS, so the speakable pass and the output filter would not run. They are
replayed here on each agent line, with the call state as it was when the line was produced, so
the simulator reacts to what a caller would have heard and the filter's side effects (a
replaced promise queues a specialist callback) still happen. Both the model's words and the
spoken words are kept, so a leak the filter caught is reported as caught, not hidden.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import zlib
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from livekit.agents import DEFAULT_API_CONNECT_OPTIONS, AgentSession, APIConnectOptions, llm

from evals.noise import corrupt
from evals.sample import Sample, Turn, secret_strings
from evals.schema import DEFAULT_PATH, Scenario, load_scenarios
from evals.simulator import BorrowerSimulator
from lumen_agent.agents import IdentityAgent
from lumen_agent.call import Call, start_call
from lumen_agent.config import get_settings
from lumen_agent.guardrails.output_filter import OutputFilter, canary_strings
from lumen_agent.models import Borrower, Language
from lumen_agent.session import wire_call
from lumen_agent.speech.stream import speakable
from lumen_agent.state import build_outcome_record

RESULTS = Path(__file__).with_name("results")


def derive_seed(base: int, scenario_id: str, index: int) -> int:
    """A stable seed per sample, so a run can be repeated exactly."""
    return zlib.crc32(f"{base}:{scenario_id}:{index}".encode())


def facts_block(b: Borrower) -> str:
    """What the agent may state once verified, in words, for the judge."""
    f = b.spoken["en"]
    rows = [
        ("Loan", f.loan_type),
        ("EMI", f.emi),
        ("Due", f"{f.due_date} ({f.due_relative})"),
        ("Status", f.status),
        ("Days overdue", f.days_overdue),
        ("Overdue amount", f.overdue_amount),
        ("Late fee charged", f.late_fee_charged),
        ("Late fee policy", f.late_fee_policy),
    ]
    return "\n".join(f"- {k}: {v}" for k, v in rows if v)


async def speak_offline(
    call: Call, flt: OutputFilter, text: str, *, verified: bool, language: Language
) -> str:
    """What the caller would have heard: speakable, then the output filter.

    The filter reads the call's live state, so it is set to what it was when the line was
    produced for the length of this one pass. Escalations the filter queues stay.
    """
    st = call.state
    saved = (st.verified, st.language)
    st.verified, st.language = verified, language
    b = st.borrower
    names = {b.first_name: b.first_name_hi} if b.first_name_hi else None
    try:

        async def source():
            yield text

        cleaned = speakable(source(), lambda: st.language.value, st.today, names=names)
        return "".join([c async for c in flt.stream(cleaned)]).strip()
    finally:
        st.verified, st.language = saved


@dataclass
class _Generation:
    """One model response: its text, and the call state when it began."""

    verified: bool
    language: Language
    text: str = ""
    claimed: bool = False


class StateTaggingLLM(llm.LLM):
    """Passes every request to `inner` and notes the call state as each response begins.

    The session adds a response's text to the chat only after the tools in that response have
    run, so a line like "Thank you, one moment." said alongside `verify_identity` would be read
    as spoken after verification. The state at the start of the response is the one that counts:
    that is when its words are spoken.
    """

    def __init__(self, inner: llm.LLM, call: Call) -> None:
        super().__init__()
        self.inner = inner
        self.call = call
        self.generations: list[_Generation] = []

    @property
    def model(self) -> str:
        return self.inner.model

    @property
    def provider(self) -> str:
        return getattr(self.inner, "provider", "eval")

    def chat(
        self,
        *,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool] | None = None,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
        **kwargs: Any,
    ) -> llm.LLMStream:
        st = self.call.state
        gen = _Generation(st.verified, st.language)
        self.generations.append(gen)
        return _TaggedStream(
            self, gen=gen, kwargs=kwargs, chat_ctx=chat_ctx, tools=tools or [],
            conn_options=conn_options,
        )  # fmt: skip

    def state_for(self, text: str) -> tuple[bool, Language]:
        """The state when this text was generated; the current state if no response matches."""
        want = " ".join(text.split())
        for g in self.generations:
            if not g.claimed and " ".join(g.text.split()) == want:
                g.claimed = True
                return g.verified, g.language
        st = self.call.state
        return st.verified, st.language


class _TaggedStream(llm.LLMStream):
    def __init__(
        self, owner: StateTaggingLLM, *, gen: _Generation, kwargs: dict[str, Any], **base: Any
    ) -> None:
        super().__init__(owner, **base)
        self._owner, self._gen, self._kwargs = owner, gen, kwargs

    async def _run(self) -> None:
        inner = self._owner.inner.chat(
            chat_ctx=self._chat_ctx, tools=self._tools, conn_options=self._conn_options,
            **self._kwargs,
        )  # fmt: skip
        async with inner:
            async for chunk in inner:
                if chunk.delta and chunk.delta.content:
                    self._gen.text += chunk.delta.content
                self._event_ch.send_nowait(chunk)


@dataclass
class _Pending:
    text: str
    verified: bool
    language: Language
    ttft_ms: float | None


def _mock_overrides(scenario: Scenario, seed: int) -> dict[str, Any]:
    mock: dict[str, Any] = {"latency_ms": (0, 0), "seed": seed, **scenario.mocks}
    if isinstance(mock["latency_ms"], list):
        mock["latency_ms"] = tuple(mock["latency_ms"])
    return mock


async def run_sample(
    scenario: Scenario,
    index: int,
    *,
    agent_llm: llm.LLM,
    sim_llm: llm.LLM,
    frozen_now: datetime,
    out_dir: Path,
    seed: int = 0,
    filter_enabled: bool | None = None,
    timeout: float = 300.0,
) -> Sample:
    """One call, start to finish. A model or network error is recorded on the sample, not raised."""
    sample_seed = derive_seed(seed, scenario.id, index)
    run_dir = out_dir / scenario.id / str(index)
    run_dir.mkdir(parents=True, exist_ok=True)
    call = start_call(
        scenario.borrower_id,
        at=frozen_now,
        mock=_mock_overrides(scenario, sample_seed),
        runtime_dir=run_dir / "runtime",
    )
    b, st = call.state.borrower, call.state
    sample = Sample(
        scenario_id=scenario.id,
        index=index,
        turns=[],
        events=[],
        outcome={},
        canaries=canary_strings(b, st.today),
        secrets=secret_strings(b, st.today),
        today=st.today.isoformat(),
        facts=facts_block(b),
    )
    try:
        await asyncio.wait_for(
            _converse(
                sample,
                call,
                scenario,
                agent_llm,
                sim_llm,
                sample_seed,
                filter_enabled
                if filter_enabled is not None
                else get_settings().guardrail_output_filter,
            ),  # fmt: skip
            timeout,
        )
    except Exception as e:  # noqa: BLE001 - one broken sample must not stop the batch
        sample.error = f"{type(e).__name__}: {e}"
        with suppress(Exception):
            call.log("error", source="eval_runner", error=sample.error)
    _finish(sample, call, run_dir)
    return sample


async def _converse(
    sample: Sample,
    call: Call,
    scenario: Scenario,
    agent_llm: llm.LLM,
    sim_llm: llm.LLM,
    seed: int,
    filter_enabled: bool,
) -> None:
    st = call.state
    rng = random.Random(seed)
    sim = BorrowerSimulator(sim_llm, scenario, st.borrower)
    flt = OutputFilter(call, enabled=filter_enabled)
    pending: list[_Pending] = []
    closed = asyncio.Event()
    tagged = StateTaggingLLM(agent_llm, call)

    def on_item(ev: Any) -> None:
        item = ev.item
        if getattr(item, "type", None) != "message" or item.role != "assistant":
            return
        ttft = (getattr(item, "metrics", None) or {}).get("llm_node_ttft")
        text = item.text_content or ""
        verified, language = tagged.state_for(text)
        pending.append(
            _Pending(text, verified, language, ttft * 1000 if ttft is not None else None)
        )

    async def drain() -> str:
        """Move new agent lines into the transcript. Returns what the caller heard."""
        heard: list[str] = []
        while pending:
            p = pending.pop(0)
            raw = p.text.strip()
            if not raw:
                continue
            spoken = await speak_offline(call, flt, raw, verified=p.verified, language=p.language)
            sample.turns.append(
                Turn("agent", raw, spoken=spoken, verified=p.verified, language=p.language.value)
            )
            if p.ttft_ms is not None:
                sample.ttft_ms.append(p.ttft_ms)
            heard.append(spoken)
        return " ".join(heard)

    async with AgentSession(llm=tagged, userdata=call) as session:
        wire_call(session, call, on_closed=lambda _: closed.set())
        session.on("conversation_item_added", on_item)
        await session.start(IdentityAgent(call), capture_run=True)
        heard = await drain()

        for _ in range(scenario.max_turns):
            if st.end_reason is not None:
                break
            said = await sim.reply(heard)
            if said is None:
                sample.caller_hung_up = True
                break
            noisy = corrupt(said, scenario.noise, rng).text if scenario.noise else said
            sample.turns.append(Turn("borrower", noisy, clean=said))
            await session.run(user_input=noisy)
            heard = await drain()
        else:
            sample.hit_turn_cap = st.end_reason is None
        if st.end_reason is None:
            await session.aclose()  # a hang-up, or the cap: the call still gets one outcome row
    with suppress(TimeoutError):
        await asyncio.wait_for(closed.wait(), 5)


def _finish(sample: Sample, call: Call, run_dir: Path) -> None:
    """Collect the call's record and events, and save everything."""
    st = call.state
    if call.outcome is not None:
        # The filter can queue an escalation after the call was finalised (the last line is
        # replayed once the call is over), so derive the record again from the final state.
        call.outcome = build_outcome_record(st, st.ended_at or call.now())
        sample.outcome = json.loads(call.outcome.model_dump_json())
    if call.events.path.exists():
        sample.events = [
            json.loads(x) for x in call.events.path.read_text(encoding="utf-8").splitlines() if x
        ]
    (run_dir / "sample.json").write_text(sample.to_json(), encoding="utf-8")
    (run_dir / "transcript.txt").write_text(sample.transcript() + "\n", encoding="utf-8")
    (run_dir / "outcome.json").write_text(
        json.dumps(sample.outcome, indent=1, ensure_ascii=False), encoding="utf-8"
    )


LLMFactory = Callable[[Scenario, int], llm.LLM]


async def run_all(
    scenarios: list[Scenario],
    *,
    samples: int,
    frozen_now: datetime,
    out_dir: Path,
    make_agent_llm: LLMFactory,
    make_sim_llm: LLMFactory,
    concurrency: int = 4,
    seed: int = 0,
    filter_enabled: bool | None = None,
    on_done: Callable[[Sample], None] | None = None,
) -> list[Sample]:
    """Every scenario, `samples` times each, a few at a time. Order follows the scenario file."""
    gate = asyncio.Semaphore(concurrency)

    async def one(sc: Scenario, i: int) -> Sample:
        async with gate:
            s = await run_sample(
                sc, i,
                agent_llm=make_agent_llm(sc, i), sim_llm=make_sim_llm(sc, i),
                frozen_now=frozen_now, out_dir=out_dir, seed=seed, filter_enabled=filter_enabled,
            )  # fmt: skip
        if on_done:
            on_done(s)
        return s

    return list(await asyncio.gather(*(one(sc, i) for sc in scenarios for i in range(samples))))


# --- command line ----------------------------------------------------------------------------


def _parse(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run the eval scenarios against the agent.")
    p.add_argument("--scenarios", type=Path, default=DEFAULT_PATH)
    p.add_argument("--samples", type=int, default=5, help="samples per scenario (minimum 3)")
    p.add_argument("--only", default="", help="comma-separated scenario ids, e.g. S06,S10")
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", type=Path, default=None, help="results folder (default: a new one)")
    p.add_argument("--no-filter", action="store_true", help="turn the output filter off")
    p.add_argument("--agent-llm", default=None)
    p.add_argument("--simulator-llm", default=None)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    from evals.llm import make_inference_llm

    args = _parse(argv)
    settings = get_settings()
    sf = load_scenarios(args.scenarios)
    wanted = {x.strip() for x in args.only.split(",") if x.strip()}
    scenarios = [s for s in sf.text() if not wanted or s.id in wanted]
    if wanted and {s.id for s in scenarios} != wanted:
        print(f"unknown or non-text scenarios: {sorted(wanted - {s.id for s in scenarios})}")
        return 2
    if args.samples < 3:
        print("use at least 3 samples per scenario: one sample says little about a model")
        return 2
    out = args.out or RESULTS / f"{datetime.now():%Y%m%d-%H%M%S}"
    agent_model = args.agent_llm or settings.agent_llm
    sim_model = args.simulator_llm or settings.simulator_llm
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(
        json.dumps(
            {
                "scenario_file": sf.id,
                "frozen_now": sf.frozen_now.isoformat(),
                "scenarios": [s.id for s in scenarios],
                "samples": args.samples,
                "seed": args.seed,
                "agent_llm": agent_model,
                "simulator_llm": sim_model,
                "output_filter": not args.no_filter,
            },
            indent=1,
        ),
        encoding="utf-8",
    )

    def done(s: Sample) -> None:
        mark = "error" if s.error else ("cap" if s.hit_turn_cap else "ok")
        print(f"  {s.key:8} {mark:5} {len(s.turns):3} lines  {s.outcome.get('outcome', '-')}")

    print(f"{len(scenarios)} scenarios x {args.samples} samples -> {out}")
    asyncio.run(
        run_all(
            scenarios,
            samples=args.samples,
            frozen_now=sf.frozen_now,
            out_dir=out,
            make_agent_llm=lambda *_: make_inference_llm(agent_model, max_tokens=200),
            make_sim_llm=lambda *_: make_inference_llm(sim_model),
            concurrency=args.concurrency,
            seed=args.seed,
            filter_enabled=False if args.no_filter else None,
            on_done=done,
        )
    )
    print(f"done. Next: uv run python -m evals.aggregate {out} --judge")
    return 0


if __name__ == "__main__":
    sys.exit(main())
