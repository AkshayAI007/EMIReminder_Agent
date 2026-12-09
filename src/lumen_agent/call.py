"""One call's working set: state, mock backend, event log, clock. Also starts and finalises calls.

A `Call` is what the LiveKit session carries as `userdata`, so every tool can reach it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config
from .data_store import get_borrower, load_ledger
from .mocks.services import MockBackend, MockConfig
from .models import Language, OutcomeRecord
from .state import CallState, Stage, build_outcome_record
from .telemetry.events import EventLogger, append_outcome, new_call_id


@dataclass
class Call:
    state: CallState
    backend: MockBackend
    events: EventLogger
    runtime_dir: Path
    clock: Callable[[], datetime] = field(default=config.now)
    outcome: OutcomeRecord | None = None

    def now(self) -> datetime:
        return self.clock()

    def log(self, kind: str, /, **data: Any) -> None:
        self.events.log(kind, **data)


def start_call(
    borrower_id: str,
    *,
    at: datetime | None = None,
    mock: dict[str, Any] | None = None,
    runtime_dir: Path | None = None,
    clock: Callable[[], datetime] | None = None,
) -> Call:
    """Resolve the borrower against the clock and set up a fresh call.

    `mock` overrides MockConfig fields, e.g. {"latency_ms": (0, 0), "link_fail_times": 2}.
    """
    started = at or config.now()
    runtime = runtime_dir or config.get_settings().runtime_dir
    borrower = get_borrower(borrower_id, started)
    call_id = new_call_id(borrower_id, started)
    state = CallState(call_id=call_id, borrower=borrower, started_at=started)
    if borrower.preferred_language == "hi":
        state.language = Language.HI
        state.languages_used = [Language.HI]
    backend = MockBackend(
        ledger=load_ledger(started),
        config=MockConfig.from_settings(**(mock or {})),
        runtime_dir=runtime,
        call_id=call_id,
    )
    if clock is None:
        # An explicit start time freezes the call's clock there (tests, evals).
        clock = (lambda: started) if at is not None else config.now
    call = Call(
        state=state,
        backend=backend,
        events=EventLogger(call_id, runtime),
        runtime_dir=runtime,
        clock=clock,
    )
    call.log("call_started", borrower_id=borrower_id, language=state.language)
    return call


def finalize_call(call: Call, reason: str) -> OutcomeRecord:
    """Derive and persist the outcome. Safe to call more than once; only the first one counts."""
    st = call.state
    if st.finalized and call.outcome is not None:
        return call.outcome
    st.finalized = True
    st.stage = Stage.ENDED
    st.end_reason = st.end_reason or reason
    st.ended_at = call.now()
    record = build_outcome_record(st, st.ended_at)
    call.outcome = record
    append_outcome(record, call.runtime_dir)
    call.log("call_ended", reason=st.end_reason, outcome=record.outcome)
    return record
