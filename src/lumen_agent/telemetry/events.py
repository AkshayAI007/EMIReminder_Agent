"""Per-call JSONL event log, and the outcome store."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import get_settings, now
from ..models import OutcomeRecord


def new_call_id(borrower_id: str, at: datetime | None = None) -> str:
    at = at or now()
    return f"c_{at:%Y-%m-%dT%H-%M-%S}_{borrower_id}"


class EventLogger:
    """Writes one JSON object per line to runtime/calls/<call_id>.jsonl.

    Kinds used: turn, tool_call, tool_result, metrics, guardrail, state_change, error.
    """

    def __init__(self, call_id: str, runtime_dir: Path | None = None) -> None:
        self.call_id = call_id
        self.path = (runtime_dir or get_settings().runtime_dir) / "calls" / f"{call_id}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, kind: str, /, **data: Any) -> None:
        row = {"ts": now().isoformat(), "call_id": self.call_id, "kind": kind, **data}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, default=str, ensure_ascii=False) + "\n")


def append_outcome(record: OutcomeRecord, runtime_dir: Path | None = None) -> Path:
    path = (runtime_dir or get_settings().runtime_dir) / "outcomes.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(record.model_dump_json() + "\n")
    return path


def read_outcomes(runtime_dir: Path | None = None) -> list[OutcomeRecord]:
    path = (runtime_dir or get_settings().runtime_dir) / "outcomes.jsonl"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [OutcomeRecord.model_validate_json(line) for line in f if line.strip()]
