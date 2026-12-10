"""Mock backend: payment lookups, payment links, callbacks and escalations.

Each service sleeps for a realistic time so the agent's "no dead air" handling is exercised,
and can be told to fail, so recovery is testable. Side effects go to JSONL files under
runtime/ so a demo or eval run can be inspected afterwards.
"""

from __future__ import annotations

import asyncio
import json
import random
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from ..config import get_settings, now
from ..models import Borrower, EscalationReason, PaymentRecord


class MockServiceError(RuntimeError):
    """Raised when a mock service is configured to fail."""


@dataclass
class MockConfig:
    latency_ms: tuple[int, int] = (1500, 3000)
    link_fail_rate: float = 0.0
    link_fail_times: int = 0  # fail the first N calls, then succeed (deterministic, for evals)
    seed: int | None = None

    @classmethod
    def from_settings(cls, **overrides: Any) -> MockConfig:
        s = get_settings()
        base = cls(
            latency_ms=(s.mock_latency_ms_min, s.mock_latency_ms_max),
            link_fail_rate=s.mock_link_fail_rate,
            seed=s.mock_seed,
        )
        for k, v in overrides.items():
            setattr(base, k, v)
        return base


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, default=str, ensure_ascii=False) + "\n")


@dataclass
class MockBackend:
    """One instance per call, so failure counters and randomness don't leak between calls."""

    ledger: list[PaymentRecord]
    config: MockConfig = field(default_factory=MockConfig)
    runtime_dir: Path = field(default_factory=lambda: get_settings().runtime_dir)
    call_id: str = "unknown"

    def __post_init__(self) -> None:
        self._rng = random.Random(self.config.seed)
        self._link_calls = 0

    async def _latency(self) -> None:
        lo, hi = self.config.latency_ms
        await asyncio.sleep(self._rng.uniform(lo, hi) / 1000)

    async def check_payment_status(self, borrower: Borrower) -> PaymentRecord | None:
        """Most recent payment for the current EMI cycle, if any.

        A payment counts if it was made within 15 days before the due date or later, so last
        month's auto-debit isn't mistaken for this month's payment.
        """
        await self._latency()
        cycle_start = borrower.due_date - timedelta(days=15)
        found = [
            p for p in self.ledger if p.loan_id == borrower.loan_id and p.paid_on >= cycle_start
        ]
        return max(found, key=lambda p: p.paid_on) if found else None

    async def send_payment_link(
        self, borrower: Borrower, channel: Literal["sms", "whatsapp"], amount: int
    ) -> str:
        await self._latency()
        self._link_calls += 1
        if self._link_calls <= self.config.link_fail_times or (
            self.config.link_fail_rate and self._rng.random() < self.config.link_fail_rate
        ):
            raise MockServiceError("payment link service unavailable")
        url = f"https://pay.lumen.example/l/{secrets.token_urlsafe(8)}"
        _append_jsonl(
            self.runtime_dir / "outbox.jsonl",
            {
                "ts": now(),
                "call_id": self.call_id,
                "borrower_id": borrower.borrower_id,
                "to": borrower.phone_masked,
                "channel": channel,
                "amount": amount,
                "url": url,
            },
        )
        return url

    def schedule_callback(self, borrower: Borrower, at: datetime, note: str = "") -> None:
        _append_jsonl(
            self.runtime_dir / "callbacks.jsonl",
            {"ts": now(), "call_id": self.call_id, "borrower_id": borrower.borrower_id,
             "callback_at": at, "note": note},
        )  # fmt: skip

    def escalate(self, borrower: Borrower, reason: EscalationReason, note: str) -> None:
        _append_jsonl(
            self.runtime_dir / "escalations.jsonl",
            {"ts": now(), "call_id": self.call_id, "borrower_id": borrower.borrower_id,
             "reason": reason, "note": note},
        )  # fmt: skip

    def mark_do_not_call(self, borrower: Borrower, reason: str = "stop_requested") -> None:
        _append_jsonl(
            self.runtime_dir / "do_not_call.jsonl",
            {"ts": now(), "call_id": self.call_id, "borrower_id": borrower.borrower_id,
             "reason": reason},
        )  # fmt: skip


def validate_promise_date(
    promised: date, today: date, max_days: int
) -> Literal["past", "ok", "beyond_window"]:
    if promised < today:
        return "past"
    if (promised - today).days > max_days:
        return "beyond_window"
    return "ok"


def validate_callback_time(at: datetime, current: datetime) -> datetime | None:
    """Return the callback time if it's in the future and within calling hours, else None."""
    s = get_settings()
    if at <= current:
        return None
    if not (s.calling_hours_start <= at.hour < s.calling_hours_end):
        return None
    return at
