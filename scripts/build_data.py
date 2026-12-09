"""Resolve the seed data against 'now', print it, and write data/borrowers.json for inspection.

The agent resolves the seed itself at call time, so this file is only for looking at the data
(and for the dashboard). Freeze the clock with LUMEN_NOW, e.g.:

    LUMEN_NOW=2026-12-09T10:30:00+05:30 uv run python scripts/build_data.py
"""

from __future__ import annotations

import json
import sys

from lumen_agent.config import get_settings, now
from lumen_agent.data_store import load_borrowers, load_ledger
from lumen_agent.models import Language


def main() -> int:
    at = now()
    borrowers = load_borrowers(at)
    ledger = load_ledger(at)
    print(f"now = {at:%A %Y-%m-%d %H:%M %Z}\n")
    for b in borrowers.values():
        en, hi = b.spoken[Language.EN], b.spoken[Language.HI]
        print(
            f"{b.borrower_id}  {b.full_name:<22} {en.loan_type:<22} EMI {b.emi_amount:>7,}  "
            f"due {b.due_date}  overdue {b.days_overdue:>2}d  amount due now {b.overdue_amount:>7,}"
        )
        print(f"      EN: Your {en.loan_type} EMI of {en.emi} {en.status}")
        print(f"      HI: आपके {hi.loan_type} की {hi.emi} की EMI {hi.status}")
    print("\nLedger:")
    for p in ledger:
        print(f"  {p.loan_id}  {p.amount:>7,}  paid {p.paid_on}  via {p.mode}")

    out = get_settings().data_dir / "borrowers.json"
    payload = {"resolved_at": at.isoformat(),
               "borrowers": [b.model_dump(mode="json") for b in borrowers.values()]}  # fmt: skip
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote {out.relative_to(get_settings().data_dir.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
